"""Formula parsing, AST representation, rendering, and evaluation."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
import keyword
import math
import re
from typing import Union
import unicodedata


class FormulaError(ValueError):
    """Raised when a formula string is invalid or uses unsupported syntax."""


class Undefined(ArithmeticError):
    """Raised when formula evaluation encounters a math error or non-finite value."""


@dataclass(frozen=True)
class Num:
    value: float


@dataclass(frozen=True)
class Var:
    name: str


@dataclass(frozen=True)
class UnaryNeg:
    operand: Expr


@dataclass(frozen=True)
class BinOp:
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Call:
    func: str
    arg: Expr


@dataclass(frozen=True)
class Round:
    """Internal node for intermediate significant-figure rounding slips."""

    arg: Expr
    sigfigs: int


Expr = Union[Num, Var, UnaryNeg, BinOp, Call, Round]


@dataclass(frozen=True)
class ParsedFormula:
    """Result of parsing a user formula, with optional normalized rendering and target."""

    tree: Expr
    read_as: str | None
    target: str | None


# str.isdigit() is also true for superscripts such as "²".
_DIGITS = "0123456789"

MAX_FORMULA_LEN = 1000
MAX_FORMULA_NODES = 200
MAX_FORMULA_DEPTH = 100

_FUNC_ALIASES: dict[str, str] = {
    "arcsin": "asin",
    "arccos": "acos",
    "arctan": "atan",
}

_ALLOWED_FUNCS = frozenset(
    {
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "atan",
        "sinh",
        "cosh",
        "tanh",
        "sqrt",
        "exp",
        "ln",
        "log10",
        "log2",
        "abs",
    }
)

_KNOWN_FUNCS = _ALLOWED_FUNCS | frozenset(_FUNC_ALIASES) | frozenset({"log"})
_INV_FUNC_NAMES = {
    "sin": "asin",
    "cos": "acos",
    "tan": "atan",
    "sinh": "asinh",
    "cosh": "acosh",
    "tanh": "atanh",
}

TRIG_FUNCS = frozenset({"sin", "cos", "tan"})
INV_TRIG_FUNCS = frozenset({"asin", "acos", "atan"})

_RADIX_LITERAL_RE = re.compile(r"(?<![.\w])0[xXoObB]")
_DIGIT_COMMA_RE = re.compile(r"\d,\d")
_SCI_TAIL_RE = re.compile(
    r"^\s*(?:x|\u00d7)\s*10\s*"
    r"(?:(?:\^|\*\*)\s*([+\-\u2212]?\d+)|([\u207a\u207b]?[\u2070\u00b9\u00b2\u00b3\u2074-\u2079]+))"
)
# After a "/", every way of writing "times ten to the n" can be misread.
_SCI_DIVISOR_TAIL_RE = re.compile(
    r"^\s*[x×·⋅·]\s*10\s*"
    r"(?:(?:\^|\*\*)\s*([+\-−]?\d+|\(\s*[+\-−]?\d+\s*\))|([⁺⁻]?[⁰¹²³⁴-⁹]+))"
)

_SUPERSCRIPT_MAP: dict[str, str] = {
    "\u2070": "0",
    "\u00b9": "1",
    "\u00b2": "2",
    "\u00b3": "3",
    "\u2074": "4",
    "\u2075": "5",
    "\u2076": "6",
    "\u2077": "7",
    "\u2078": "8",
    "\u2079": "9",
    "\u207a": "+",
    "\u207b": "-",
}

_OP_GLYPHS: dict[str, str] = {
    "\u2212": "-",
    "\u00d7": "*",
    "\u00b7": "*",
    "\u0387": "*",
    "\u22c5": "*",
    "\u00f7": "/",
}
_IDENT_BREAK_CHARS = frozenset({"\u03c0", "\u00b7", "\u0387"})


@dataclass(frozen=True)
class _Tok:
    kind: str  # NUM, NAME, SUP, OP, LPAREN, RPAREN, COMMA, DOT, OTHER
    text: str
    raw_text: str
    start: int
    end: int
    space_before: bool
    is_pi_glyph: bool = False


def _choose_lambda_sentinel(text: str) -> str:
    sentinel = "_slipfind_lambda_"
    while sentinel in text:
        sentinel += "_"
    return sentinel


def _is_kw(tok: _Tok) -> bool:
    return tok.kind == "NAME" and keyword.iskeyword(tok.text) and tok.text != "lambda"


def _is_greek_name(name: str) -> bool:
    return bool(name) and all("GREEK" in unicodedata.name(ch, "") for ch in name)


def _allows_paren_mul(name: str) -> bool:
    if len(name) == 1:
        return True
    if any(ch in _DIGITS or ch == "_" for ch in name):
        return True
    if name in ("pi", "lambda"):
        return True
    return _is_greek_name(name)


def _check_brackets(text: str) -> None:
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing_to_open = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for ch in text:
        if ch in pairs:
            stack.append(ch)
            if len(stack) > MAX_FORMULA_DEPTH:
                raise FormulaError("Formula is too deeply nested")
        elif ch in closing_to_open:
            expected_open = closing_to_open[ch]
            if not stack:
                raise FormulaError(f"Unmatched '{ch}' (missing '{expected_open}')")
            top = stack.pop()
            if top != expected_open:
                raise FormulaError(
                    f"Mismatched bracket: expected '{pairs[top]}' before '{ch}'"
                )
    if stack:
        top = stack[-1]
        raise FormulaError(f"Unclosed '{top}' (missing '{pairs[top]}')")


def _scan_number(
    text: str, start: int, tokens: list[_Tok]
) -> tuple[list[_Tok], int, bool]:
    n = len(text)
    i = start
    if text[i] in _DIGITS:
        i += 1
        while i < n and (text[i] in _DIGITS or (text[i] == "_" and i + 1 < n and text[i + 1] in _DIGITS)):
            i += 1
        if i < n and text[i] == ".":
            if i + 1 < n and text[i + 1] in _DIGITS:
                i += 1
                while i < n and (text[i] in _DIGITS or (text[i] == "_" and i + 1 < n and text[i + 1] in _DIGITS)):
                    i += 1
            elif i + 1 >= n or (not text[i + 1].isalpha() and text[i + 1] != "_"):
                i += 1
            elif text[i + 1] in ("e", "E"):
                k = i + 2
                if k < n and text[k] in ("+", "-", "\u2212"):
                    k += 1
                if k < n and text[k] in _DIGITS:
                    i += 1
    else:
        # Leading dot like .5
        i += 1
        while i < n and (text[i] in _DIGITS or (text[i] == "_" and i + 1 < n and text[i + 1] in _DIGITS)):
            i += 1

    base_num = text[start:i]

    # Standard e/E scientific notation only when followed by an exponent digit.
    if i < n and text[i] in ("e", "E"):
        j = i + 1
        if j < n and text[j] in ("+", "-", "\u2212"):
            j += 1
        if j < n and text[j] in _DIGITS:
            j += 1
            while j < n and (text[j] in _DIGITS or (text[j] == "_" and j + 1 < n and text[j + 1] in _DIGITS)):
                j += 1
            lit = text[start:j].replace("\u2212", "-")
            return [_Tok("NUM", lit, text[start:j], start, j, False)], j, False

    # Student notation: number×10^n, number x10^n, number×10⁻³.
    after_div = len(tokens) >= 2 and tokens[-1].kind == "OP" and tokens[-1].text == "/"
    m = (_SCI_DIVISOR_TAIL_RE if after_div else _SCI_TAIL_RE).match(text[i:])
    if m is not None:
        sci_end = i + m.end()
        if m.group(1) is not None:
            exp_str = m.group(1).strip("()").strip().replace("\u2212", "-")
        else:
            exp_str = "".join(_SUPERSCRIPT_MAP[c] for c in m.group(2))
        if not re.fullmatch(r"[+\-]?\d+", exp_str):
            raise FormulaError(f"Invalid scientific notation exponent near '{text[start:sci_end]}'")

        prev_tok = tokens[-1] if tokens else None
        prev2_tok = tokens[-2] if len(tokens) >= 2 else None
        in_pow_exp = prev_tok is not None and (
            prev_tok.kind == "SUP"
            or (prev_tok.kind == "OP" and prev_tok.text in ("^", "**"))
            or (
                prev_tok.kind == "OP"
                and prev_tok.text in ("+", "-")
                and prev2_tok is not None
                and prev2_tok.kind == "OP"
                and prev2_tok.text in ("^", "**")
            )
        )
        continues = sci_end < n and (text[sci_end] == "." or text[sci_end] in _DIGITS or text[sci_end] == "_")

        if after_div:
            sci_end_full = sci_end
            if sci_end_full < n and text[sci_end_full] == ".":
                sci_end_full += 1
                while sci_end_full < n and text[sci_end_full] in _DIGITS:
                    sci_end_full += 1
            left_start = _factor_start(tokens, len(tokens) - 2)
            left_txt = text[tokens[left_start].start : tokens[-2].end]
            ten_pos = text.find("10", i)
            sci_rhs = text[ten_pos:sci_end_full]
            snippet = text[tokens[left_start].start : sci_end_full]
            raise FormulaError(
                f"'{snippet}' is ambiguous: write {left_txt}/({base_num}*{sci_rhs}) or ({left_txt}/{base_num})*{sci_rhs}"
            )

        if in_pow_exp or continues:
            # Emit as normal product instead of folding into one literal.
            op_pos = i
            while op_pos < sci_end and text[op_pos].isspace():
                op_pos += 1
            ten_pos = text.find("10", op_pos + 1)
            if text[op_pos] == "\u00d7":
                return [_Tok("NUM", base_num, base_num, start, i, False)], i, False
            return (
                [
                    _Tok("NUM", base_num, base_num, start, i, False),
                    _Tok("OP", "*", text[op_pos], op_pos, op_pos + 1, op_pos > i),
                ],
                ten_pos,
                True,
            )

        return [_Tok("NUM", f"{base_num}e{exp_str}", text[start:sci_end], start, sci_end, False)], sci_end, True

    return [_Tok("NUM", base_num, base_num, start, i, False)], i, False


def _tokenize(text: str) -> tuple[list[_Tok], bool]:
    tokens: list[_Tok] = []
    meaning_changed = False
    n = len(text)
    i = 0
    space_before = False

    while i < n:
        ch = text[i]
        if ch.isspace():
            space_before = True
            i += 1
            continue

        if ch in ("(", "[", "{"):
            tokens.append(_Tok("LPAREN", ch, ch, i, i + 1, space_before))
            space_before = False
            i += 1
            continue

        if ch in (")", "]", "}"):
            tokens.append(_Tok("RPAREN", ch, ch, i, i + 1, space_before))
            space_before = False
            i += 1
            continue

        if ch == ",":
            tokens.append(_Tok("COMMA", ",", ",", i, i + 1, space_before))
            space_before = False
            i += 1
            continue

        if ch in _DIGITS or (ch == "." and i + 1 < n and text[i + 1] in _DIGITS):
            scanned, end, sci_changed = _scan_number(text, i, tokens)
            if sci_changed:
                meaning_changed = True
            first = scanned[0]
            tokens.append(
                _Tok(first.kind, first.text, first.raw_text, first.start, first.end, space_before)
            )
            tokens.extend(scanned[1:])
            space_before = False
            i = end
            continue

        if ch == ".":
            tokens.append(_Tok("DOT", ".", ".", i, i + 1, space_before))
            space_before = False
            i += 1
            continue

        if ch in _SUPERSCRIPT_MAP:
            sup_start = i
            while i < n and text[i] in _SUPERSCRIPT_MAP:
                i += 1
            decoded = "".join(_SUPERSCRIPT_MAP[c] for c in text[sup_start:i])
            if not re.fullmatch(r"[+\-]?\d+", decoded):
                raise FormulaError(f"Invalid superscript exponent '{text[sup_start:i]}'")
            if sup_start < i and any(c not in ("\u00b2", "\u00b3") for c in text[sup_start:i]):
                meaning_changed = True
            tokens.append(_Tok("SUP", decoded, text[sup_start:i], sup_start, i, space_before))
            space_before = False
            continue

        if ch == "\u221a":
            j = i + 1
            while j < n and text[j].isspace():
                j += 1
            if j >= n or text[j] != "(":
                raise FormulaError("Use brackets with square root: write sqrt(...)")
            tokens.append(_Tok("NAME", "sqrt", "\u221a", i, i + 1, space_before))
            meaning_changed = True
            space_before = False
            i += 1
            continue

        if ch == "\u03c0":
            tokens.append(_Tok("NAME", "pi", "\u03c0", i, i + 1, space_before, is_pi_glyph=True))
            meaning_changed = True
            space_before = False
            i += 1
            continue

        if ch in _OP_GLYPHS:
            mapped = _OP_GLYPHS[ch]
            tokens.append(_Tok("OP", mapped, ch, i, i + 1, space_before))
            space_before = False
            i += 1
            continue

        if ch.isidentifier():
            ident_start = i
            i += 1
            while i < n and text[i] not in _IDENT_BREAK_CHARS and text[ident_start : i + 1].isidentifier():
                i += 1
            raw_ident = text[ident_start:i]
            norm_ident = unicodedata.normalize("NFKC", raw_ident)
            tokens.append(_Tok("NAME", norm_ident, raw_ident, ident_start, i, space_before))
            space_before = False
            continue

        # Multi-char operators
        two = text[i : i + 2]
        if two in ("**", "//", "==", "<=", ">=", "!=", ":="):
            tokens.append(_Tok("OP", two, two, i, i + 2, space_before))
            space_before = False
            i += 2
            continue

        if ch in ("+", "-", "*", "/", "^", "=", "%", "<", ">"):
            tokens.append(_Tok("OP", ch, ch, i, i + 1, space_before))
            space_before = False
            i += 1
            continue

        raise FormulaError(f"Unsupported character '{ch}' in formula")

    return tokens, meaning_changed


def _find_matching_lparen(tokens: list[_Tok], rparen_idx: int) -> int:
    depth = 0
    for j in range(rparen_idx, -1, -1):
        if tokens[j].kind == "RPAREN":
            depth += 1
        elif tokens[j].kind == "LPAREN":
            depth -= 1
            if depth == 0:
                return j
    return rparen_idx


def _find_matching_rparen(tokens: list[_Tok], lparen_idx: int) -> int:
    depth = 0
    for j in range(lparen_idx, len(tokens)):
        if tokens[j].kind == "LPAREN":
            depth += 1
        elif tokens[j].kind == "RPAREN":
            depth -= 1
            if depth == 0:
                return j
    return lparen_idx


def _atom_start(tokens: list[_Tok], idx: int) -> int:
    if idx < 0:
        return 0
    if tokens[idx].kind == "RPAREN":
        lp = _find_matching_lparen(tokens, idx)
        if lp > 0 and tokens[lp - 1].kind == "NAME" and tokens[lp - 1].text in _KNOWN_FUNCS:
            return lp - 1
        return lp
    return idx


def _factor_start(tokens: list[_Tok], idx: int) -> int:
    cur = idx
    while cur >= 0:
        if tokens[cur].kind == "SUP":
            if cur == 0:  # nothing before it to raise to a power
                break
            cur = _atom_start(tokens, cur - 1)
            continue
        atom_s = _atom_start(tokens, cur)
        pow_check = atom_s - 1
        while pow_check >= 1 and tokens[pow_check].kind == "OP" and tokens[pow_check].text in ("+", "-"):
            if tokens[pow_check - 1].kind == "OP" and tokens[pow_check - 1].text in ("^", "**"):
                pow_check -= 1
                break
            pow_check -= 1
        else:
            pow_check = atom_s - 1
        if pow_check >= 1 and tokens[pow_check].kind == "OP" and tokens[pow_check].text in ("^", "**"):
            cur = pow_check - 1
            continue
        cur = atom_s
        break
    while cur >= 1 and tokens[cur - 1].kind == "OP" and tokens[cur - 1].text in ("+", "-"):
        if cur - 1 == 0 or tokens[cur - 2].kind in ("OP", "LPAREN", "COMMA"):
            cur -= 1
        else:
            break
    return cur


def _should_insert_mul(prev: _Tok, curr: _Tok) -> bool:
    if _is_kw(prev) or _is_kw(curr):
        return False
    if prev.kind == "NUM":
        return curr.kind == "NAME" or (curr.kind == "LPAREN" and curr.text == "(")
    if prev.kind == "RPAREN" and prev.text == ")":
        return curr.kind == "NAME" or (curr.kind == "LPAREN" and curr.text == "(")
    if prev.kind == "SUP":
        return curr.kind == "NAME" or (curr.kind == "LPAREN" and curr.text == "(")
    if prev.kind == "NAME":
        if curr.kind == "LPAREN" and curr.text == "(":
            return prev.text not in _KNOWN_FUNCS
        if curr.kind == "NAME":
            return curr.space_before or prev.is_pi_glyph
    return False


def _validate_and_insert_mul(
    tokens: list[_Tok], text: str, lambda_sentinel: str
) -> tuple[str, bool]:
    n = len(tokens)
    meaning_changed = False

    # Validate function calls, unknown functions, and caret-exponent ambiguity.
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < n else None
        prev = tokens[i - 1] if i > 0 else None

        if tok.kind == "OP":
            if tok.text in ("*", "/") and prev is not None and prev.kind == "OP" and prev.text == "*":
                raise FormulaError(f"Two operators in a row near '{prev.raw_text}{tok.raw_text}'")
            if tok.text == "//":
                raise FormulaError("Integer division '//' is not supported")
            if tok.text == "%":
                raise FormulaError("Modulo '%' is not supported")
            if tok.text == ":=":
                raise FormulaError("Assignment expressions (':=') are not allowed")

        if tok.kind == "NAME" and tok.text in _KNOWN_FUNCS and (prev is None or prev.kind != "DOT"):
            if nxt is not None and nxt.kind == "LPAREN" and nxt.text == "(":
                pass
            elif nxt is not None and (
                nxt.kind == "SUP" or (nxt.kind == "OP" and nxt.text in ("^", "**"))
            ):
                # e.g. sin^2(x), sin^-1(x), sin⁻¹(x)
                is_neg_one = False
                pow_desc = nxt.text
                if nxt.kind == "SUP":
                    is_neg_one = nxt.text == "-1"
                    pow_desc = nxt.text
                    bad_call = f"{tok.text}{nxt.raw_text}(x)"
                elif i + 2 < n:
                    t2 = tokens[i + 2]
                    bad_call = f"{tok.text}{nxt.raw_text}{t2.raw_text}(x)"
                    if t2.kind == "NUM":
                        pow_desc = t2.raw_text
                    elif t2.kind == "OP" and t2.text == "-" and i + 3 < n and tokens[i + 3].kind == "NUM":
                        is_neg_one = tokens[i + 3].text == "1"
                        pow_desc = f"-{tokens[i + 3].raw_text}"
                        bad_call = f"{tok.text}{nxt.raw_text}-{tokens[i + 3].raw_text}(x)"
                    elif t2.kind == "LPAREN" and i + 4 < n and tokens[i + 3].text == "-" and tokens[i + 4].text == "1":
                        is_neg_one = True
                        bad_call = f"{tok.text}{nxt.raw_text}(-1)(x)"
                else:
                    bad_call = f"{tok.text}{nxt.raw_text}(x)"
                if is_neg_one and tok.text in _INV_FUNC_NAMES:
                    inv = _INV_FUNC_NAMES[tok.text]
                    raise FormulaError(
                        f"Write inverse {tok.text} as {inv}(...) instead of '{bad_call}'"
                    )
                if is_neg_one:
                    raise FormulaError(
                        f"Write ({tok.text}(x))^(-1) instead of '{bad_call}'"
                    )
                raise FormulaError(
                    f"Write ({tok.text}(x))^{pow_desc} instead of '{bad_call}'"
                )
            elif nxt is not None and nxt.kind in ("NUM", "NAME"):
                raise FormulaError(
                    f"Use brackets for function calls: write {tok.text}({nxt.raw_text}) instead of '{tok.text} {nxt.raw_text}'"
                )
            else:
                raise FormulaError(f"Function '{tok.text}' must be followed by '(...)'")

        if (
            tok.kind == "NAME"
            and tok.text not in _KNOWN_FUNCS
            and not _is_kw(tok)
            and (prev is None or prev.kind != "DOT")
            and nxt is not None
            and nxt.kind == "LPAREN"
            and nxt.text == "("
            and not _allows_paren_mul(tok.text)
        ):
            low = tok.text.lower()
            func_match = next((fn for fn in sorted(_KNOWN_FUNCS) if fn.lower() == low), None)
            if func_match is not None:
                raise FormulaError(
                    f"Unknown function '{tok.text}'; did you mean '{func_match}'? (for multiplication write {tok.text}*(...))"
                )
            raise FormulaError(
                f"Unknown function '{tok.text}'; for multiplication write {tok.text}*(...)"
            )

        # Caret / ** exponent directly followed by a name or '(' with no space:
        # e^2x, x^2y, e**2x, e^k(t-5), e^2(t-5) (while x^2(y+1) stays a product).
        if tok.kind == "OP" and tok.text in ("^", "**") and prev is not None and nxt is not None:
            base_start = _atom_start(tokens, i - 1)
            base_txt = text[tokens[base_start].start : prev.end]
            op_txt = tok.raw_text
            if (
                nxt.kind == "NUM"
                and i + 2 < n
                and not tokens[i + 2].space_before
                and (
                    (tokens[i + 2].kind == "NAME" and not _is_kw(tokens[i + 2]))
                    or (
                        tokens[i + 2].kind == "LPAREN"
                        and tokens[i + 2].text == "("
                        and base_txt == "e"
                    )
                )
            ):
                rhs_end_idx = (
                    _find_matching_rparen(tokens, i + 2)
                    if tokens[i + 2].kind == "LPAREN"
                    else i + 2
                )
                rhs_txt = text[tokens[i + 2].start : tokens[rhs_end_idx].end]
                snippet = f"{base_txt}{op_txt}{nxt.raw_text}{rhs_txt}"
                raise FormulaError(
                    f"'{snippet}' is ambiguous: write {base_txt}{op_txt}({nxt.raw_text}*{rhs_txt}) or ({base_txt}{op_txt}{nxt.raw_text})*{rhs_txt}"
                )
            if (
                nxt.kind == "NAME"
                and nxt.text not in _KNOWN_FUNCS
                and not _is_kw(nxt)
                and i + 2 < n
                and tokens[i + 2].kind == "LPAREN"
                and tokens[i + 2].text == "("
                and not tokens[i + 2].space_before
            ):
                rhs_end_idx = _find_matching_rparen(tokens, i + 2)
                rhs_txt = text[tokens[i + 2].start : tokens[rhs_end_idx].end]
                snippet = f"{base_txt}{op_txt}{nxt.raw_text}{rhs_txt}"
                raise FormulaError(
                    f"'{snippet}' is ambiguous: write {base_txt}{op_txt}({nxt.raw_text}*{rhs_txt}) or ({base_txt}{op_txt}{nxt.raw_text})*{rhs_txt}"
                )
            if (
                nxt.kind == "OP"
                and nxt.text in ("+", "-")
                and i + 2 < n
                and tokens[i + 2].kind in ("NUM", "NAME")
                and i + 3 < n
                and not tokens[i + 3].space_before
            ):
                exp_tok = tokens[i + 2]
                t3 = tokens[i + 3]
                is_ambig = (
                    (exp_tok.kind == "NUM" and t3.kind == "NAME" and not _is_kw(t3))
                    or (
                        exp_tok.kind == "NAME"
                        and exp_tok.text not in _KNOWN_FUNCS
                        and not _is_kw(exp_tok)
                        and t3.kind == "LPAREN"
                        and t3.text == "("
                    )
                    or (
                        exp_tok.kind == "NUM"
                        and t3.kind == "LPAREN"
                        and t3.text == "("
                        and base_txt == "e"
                    )
                )
                if is_ambig:
                    rhs_end_idx = (
                        _find_matching_rparen(tokens, i + 3)
                        if t3.kind == "LPAREN"
                        else i + 3
                    )
                    rhs_txt = text[t3.start : tokens[rhs_end_idx].end]
                    snippet = f"{base_txt}{op_txt}{nxt.raw_text}{exp_tok.raw_text}{rhs_txt}"
                    raise FormulaError(
                        f"'{snippet}' is ambiguous: write {base_txt}{op_txt}({nxt.raw_text}{exp_tok.raw_text}*{rhs_txt}) or ({base_txt}{op_txt}({nxt.raw_text}{exp_tok.raw_text}))*{rhs_txt}"
                    )

    out_parts: list[str] = []
    for i, tok in enumerate(tokens):
        if i > 0:
            prev = tokens[i - 1]
            if prev.kind == "NUM" and tok.kind == "NUM":
                raise FormulaError(
                    f"Missing operator between '{prev.raw_text}' and '{tok.raw_text}'"
                )

            if _should_insert_mul(prev, tok):
                # Check if left factor of implicit product is directly a divisor.
                f_start = _factor_start(tokens, i - 1)
                div_idx = f_start - 1
                if div_idx >= 1 and tokens[div_idx].kind == "OP" and tokens[div_idx].text == "/":
                    is_plain_num_fraction = (
                        prev.kind == "NUM"
                        and f_start == i - 1
                        and tokens[div_idx - 1].kind == "NUM"
                        and tok.space_before
                        and (
                            div_idx < 2
                            or tokens[div_idx - 2].kind != "OP"
                            or tokens[div_idx - 2].text not in ("/", "^", "**")
                        )
                    )
                    if not is_plain_num_fraction:
                        num_start = _factor_start(tokens, div_idx - 1)
                        rhs_end_idx = (
                            _find_matching_rparen(tokens, i)
                            if tok.kind == "LPAREN"
                            else i
                        )
                        left_txt = text[tokens[num_start].start : tokens[div_idx - 1].end]
                        den_txt = text[tokens[f_start].start : prev.end]
                        rhs_txt = text[tok.start : tokens[rhs_end_idx].end]
                        snippet = text[tokens[num_start].start : tokens[rhs_end_idx].end]
                        raise FormulaError(
                            f"'{snippet}' is ambiguous: write {left_txt}/({den_txt}*{rhs_txt}) or ({left_txt}/{den_txt})*{rhs_txt}"
                        )

                out_parts.append("*")
                meaning_changed = True
            elif tok.space_before:
                out_parts.append(" ")

        if tok.kind == "NAME":
            out_parts.append(lambda_sentinel if tok.text == "lambda" else tok.text)
        elif tok.kind == "OP":
            out_parts.append("**" if tok.text == "^" else tok.text)
        elif tok.kind == "SUP":
            if tok.text.startswith("-"):
                out_parts.append(f"**({tok.text})")
            else:
                out_parts.append(f"**{tok.text}")
        else:
            out_parts.append(tok.text)

    return "".join(out_parts), meaning_changed


def _split_equation(text: str, tokens: list[_Tok]) -> tuple[str | None, str]:
    depth = 0
    top_eqs: list[int] = []
    inner_eqs = 0
    for idx, tok in enumerate(tokens):
        if tok.kind == "LPAREN":
            depth += 1
        elif tok.kind == "RPAREN":
            depth = max(0, depth - 1)
        elif tok.kind == "OP" and tok.text == "=":
            if depth == 0:
                top_eqs.append(idx)
            else:
                inner_eqs += 1

    if len(top_eqs) >= 2 or (len(top_eqs) == 1 and inner_eqs > 0):
        raise FormulaError(
            "Write the formula solved for the quantity you worked out, e.g. 'P = n*R*T/V'"
        )
    if not top_eqs:
        return None, text

    eq_tok = tokens[top_eqs[0]]
    lhs_tokens = tokens[: top_eqs[0]]
    rhs_tokens = tokens[top_eqs[0] + 1 :]
    if not lhs_tokens or not rhs_tokens:
        raise FormulaError(
            "Write the formula solved for the quantity you worked out, e.g. 'P = n*R*T/V'"
        )

    def _lone_target(side: list[_Tok]) -> str | None:
        if len(side) == 1 and side[0].kind == "NAME":
            name = side[0].text
            if not _is_kw(side[0]) and name not in _KNOWN_FUNCS and name not in ("pi", "e"):
                return name
        return None

    lhs_name = _lone_target(lhs_tokens)
    rhs_name = _lone_target(rhs_tokens)

    if lhs_name is not None:
        return lhs_name, text[eq_tok.end :]
    if rhs_name is not None:
        return rhs_name, text[: eq_tok.start]
    raise FormulaError(
        "Write the formula solved for the quantity you worked out, e.g. 'P = n*R*T/V'"
    )


def _friendly_syntax_error(exc: SyntaxError, preprocessed: str, tokens: list[_Tok]) -> FormulaError:
    for i, tok in enumerate(tokens):
        if tok.kind == "LPAREN" and i + 1 < len(tokens) and tokens[i + 1].kind == "RPAREN":
            if i == 0 or tokens[i - 1].kind != "NAME":
                return FormulaError(f"Empty brackets '{tok.raw_text}{tokens[i + 1].raw_text}' in formula")
            return FormulaError(f"Missing argument in '{tokens[i - 1].raw_text}()'")

    if tokens:
        first = tokens[0]
        if first.kind == "OP" and first.text in ("*", "/", "^", "**"):
            return FormulaError(f"Unexpected '{first.raw_text}' at start of formula")
        last = tokens[-1]
        if last.kind == "OP":
            return FormulaError(f"Unexpected end of formula after '{last.raw_text}'")

    offset = exc.offset or 1
    pos = max(0, min(len(preprocessed) - 1, offset - 1))
    snippet = preprocessed[pos : pos + 12].strip()
    if snippet:
        return FormulaError(f"Could not understand formula near '{snippet}'")
    return FormulaError("Could not understand formula syntax")


def _from_ast(node: ast.AST, lambda_sentinel: str, node_count: list[int]) -> Expr:
    node_count[0] += 1
    if node_count[0] > MAX_FORMULA_NODES:
        raise FormulaError(
            f"Formula is too complex (exceeds {MAX_FORMULA_NODES} nodes)"
        )

    if isinstance(node, ast.Expression):
        return _from_ast(node.body, lambda_sentinel, node_count)

    if isinstance(node, ast.Constant):
        val = node.value
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise FormulaError(f"Unsupported literal in formula: {val!r}")
        try:
            fval = float(val)
        except (OverflowError, ValueError) as exc:
            raise FormulaError(f"Numeric literal is too large: {val!r}") from exc
        if not math.isfinite(fval):
            raise FormulaError(f"Non-finite numeric literal: {val!r}")
        return Num(fval)

    if isinstance(node, ast.Name):
        name = "lambda" if node.id == lambda_sentinel else node.id
        return Var(name)

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub):
            return UnaryNeg(_from_ast(node.operand, lambda_sentinel, node_count))
        if isinstance(node.op, ast.UAdd):
            return _from_ast(node.operand, lambda_sentinel, node_count)
        raise FormulaError(f"Unsupported unary operator: {type(node.op).__name__}")

    if isinstance(node, ast.BinOp):
        op_map: dict[type[ast.operator], str] = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
            ast.Div: "/",
            ast.Pow: "**",
        }
        op_str = op_map.get(type(node.op))
        if op_str is None:
            raise FormulaError(f"Unsupported operator: {type(node.op).__name__}")
        return BinOp(
            op_str,
            _from_ast(node.left, lambda_sentinel, node_count),
            _from_ast(node.right, lambda_sentinel, node_count),
        )

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise FormulaError("Only named function calls are allowed")
        raw_name = "lambda" if node.func.id == lambda_sentinel else node.func.id
        if raw_name == "log":
            raise FormulaError(
                "'log' is ambiguous; write 'ln(...)' for natural log or 'log10(...)' for base-10 log"
            )
        func_name = _FUNC_ALIASES.get(raw_name, raw_name)
        if func_name not in _ALLOWED_FUNCS:
            raise FormulaError(f"Unknown function '{raw_name}'")
        if node.keywords:
            raise FormulaError("Keyword arguments are not supported in function calls")
        if any(isinstance(a, ast.Starred) for a in node.args):
            raise FormulaError("Starred arguments are not supported in function calls")
        if len(node.args) != 1:
            raise FormulaError(
                f"Function '{raw_name}' takes 1 argument, got {len(node.args)}"
            )
        return Call(func_name, _from_ast(node.args[0], lambda_sentinel, node_count))

    disallowed_names = {
        ast.Attribute: "Attribute access (like a.b) is not allowed",
        ast.Subscript: "Subscripts (like a[0]) are not allowed",
        ast.Compare: "Comparisons are not allowed",
        ast.BoolOp: "Boolean operators are not allowed",
        ast.IfExp: "Conditional expressions are not allowed",
        ast.Lambda: "Lambda expressions are not allowed",
        ast.List: "Lists are not allowed",
        ast.Tuple: "Tuples are not allowed",
        ast.Dict: "Dicts are not allowed",
        ast.Set: "Sets are not allowed",
    }
    msg = disallowed_names.get(type(node))
    if msg is not None:
        raise FormulaError(msg)
    raise FormulaError(f"Unsupported syntax in formula: {type(node).__name__}")


def parse_formula(text: str) -> ParsedFormula:
    """Parse a student formula (including equations and implicit multiplication)."""
    if len(text) > MAX_FORMULA_LEN:
        raise FormulaError(
            f"Formula is too long ({len(text)} chars; maximum is {MAX_FORMULA_LEN})"
        )
    if not text.strip():
        raise FormulaError("Formula cannot be empty")
    if "#" in text:
        raise FormulaError("Comments ('#') are not allowed in formulas")
    if _RADIX_LITERAL_RE.search(text):
        raise FormulaError("Hex, octal, and binary integer literals are not allowed")
    if "'" in text or '"' in text:
        raise FormulaError("String literals are not allowed in formulas")
    if _DIGIT_COMMA_RE.search(text):
        raise FormulaError("Use a decimal point ('.') instead of a comma in numbers")

    _check_brackets(text)
    full_tokens, full_changed = _tokenize(text)
    target, expr_text = _split_equation(text, full_tokens)

    if target is not None:
        tokens, expr_changed = _tokenize(expr_text)
        meaning_changed = True or expr_changed
    else:
        tokens = full_tokens
        meaning_changed = full_changed

    sentinel = _choose_lambda_sentinel(expr_text)
    preprocessed, mul_changed = _validate_and_insert_mul(tokens, expr_text, sentinel)
    meaning_changed = meaning_changed or mul_changed

    try:
        ast_tree = ast.parse(preprocessed, mode="eval")
        tree = _from_ast(ast_tree, sentinel, [0])
    except FormulaError:
        raise
    except (SyntaxError, IndentationError) as exc:
        raise _friendly_syntax_error(exc, preprocessed, tokens) from exc
    except ValueError as exc:
        raise FormulaError(f"Invalid literal in formula: {exc}") from exc
    except (RecursionError, MemoryError) as exc:
        raise FormulaError("Formula is too deeply nested") from exc

    if target is not None and target in names_in_expr(tree):
        raise FormulaError(
            "Write the formula solved for the quantity you worked out, e.g. 'P = n*R*T/V'"
        )

    read_as = render(tree) if meaning_changed else None
    return ParsedFormula(tree=tree, read_as=read_as, target=target)


def parse_expr(text: str) -> Expr:
    """Parse a mathematical formula into a restricted expression tree."""
    return parse_formula(text).tree


def names_in_order(tree: Expr) -> list[str]:
    """Return all variable/constant names in order of first left-to-right appearance."""
    seen: set[str] = set()
    ordered: list[str] = []
    stack: list[Expr] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, Var):
            if node.name not in seen:
                seen.add(node.name)
                ordered.append(node.name)
        elif isinstance(node, UnaryNeg):
            stack.append(node.operand)
        elif isinstance(node, (Call, Round)):
            stack.append(node.arg)
        elif isinstance(node, BinOp):
            stack.append(node.right)
            stack.append(node.left)
    return ordered


def required_vars_in_order(tree: Expr) -> list[str]:
    """Return required variable names (excluding pi and e) in order of first appearance."""
    return [name for name in names_in_order(tree) if name not in ("pi", "e")]


def names_in_expr(tree: Expr) -> set[str]:
    """Return all variable/constant names referenced in the expression."""
    return set(names_in_order(tree))


def required_vars(tree: Expr) -> set[str]:
    """Return variable names required from the user (excluding built-in pi and e)."""
    return names_in_expr(tree) - {"pi", "e"}


def round_sig(value: float, sigfigs: int) -> float:
    """Round a finite float to `sigfigs` significant figures."""
    if value == 0.0 or not math.isfinite(value):
        return value
    return float(f"{value:.{sigfigs}g}")


def _eval_node(
    node: Expr,
    env: Mapping[str, float],
    trig_scale: float,
    angle_mode: str | None,
    deg_env: Mapping[str, float] | None,
    out_is_deg: bool,
    in_forward_trig: bool,
) -> float:
    if isinstance(node, Num):
        return node.value

    if isinstance(node, Var):
        if in_forward_trig and deg_env and node.name in deg_env:
            val = float(deg_env[node.name]) * (1.0 if angle_mode else math.pi / 180.0)
            if not math.isfinite(val):
                raise Undefined(f"Non-finite input for '{node.name}'")
            return val
        if node.name in env:
            val = float(env[node.name])
            if not math.isfinite(val):
                raise Undefined(f"Non-finite input for '{node.name}'")
            return val
        if node.name == "pi":
            return math.pi
        if node.name == "e":
            return math.e
        raise FormulaError(f"Missing variable '{node.name}'")

    if isinstance(node, UnaryNeg):
        return -_eval_node(
            node.operand, env, trig_scale, angle_mode, deg_env, out_is_deg, in_forward_trig
        )

    if isinstance(node, Round):
        return round_sig(
            _eval_node(
                node.arg, env, trig_scale, angle_mode, deg_env, out_is_deg, in_forward_trig
            ),
            node.sigfigs,
        )

    if isinstance(node, BinOp):
        left = _eval_node(
            node.left, env, trig_scale, angle_mode, deg_env, out_is_deg, in_forward_trig
        )
        right = _eval_node(
            node.right, env, trig_scale, angle_mode, deg_env, out_is_deg, in_forward_trig
        )
        op = node.op
        if op == "+":
            res = left + right
        elif op == "-":
            res = left - right
        elif op == "*":
            res = left * right
        elif op == "/":
            res = left / right
        elif op == "**":
            res = left ** right
        else:
            raise FormulaError(f"Unknown operator '{op}'")
        if isinstance(res, complex) or not math.isfinite(res):
            raise Undefined("Expression result is complex or non-finite")
        return float(res)

    if isinstance(node, Call):
        fn = node.func
        if fn in TRIG_FUNCS:
            arg = _eval_node(
                node.arg, env, trig_scale, angle_mode, deg_env, out_is_deg, True
            )
            if angle_mode == "rad":
                scaled = arg
            elif angle_mode == "deg":
                scaled = arg * (math.pi / 180.0)
            else:
                scaled = arg * trig_scale
            if fn == "sin":
                res = math.sin(scaled)
            elif fn == "cos":
                res = math.cos(scaled)
            else:
                res = math.tan(scaled)
        elif fn in INV_TRIG_FUNCS:
            arg = _eval_node(
                node.arg, env, trig_scale, angle_mode, deg_env, out_is_deg, False
            )
            if fn == "asin":
                rad_res = math.asin(arg)
            elif fn == "acos":
                rad_res = math.acos(arg)
            else:
                rad_res = math.atan(arg)
            if angle_mode == "rad":
                res = (
                    rad_res * (math.pi / 180.0)
                    if (out_is_deg and not in_forward_trig)
                    else rad_res
                )
            elif angle_mode == "deg":
                res = rad_res if (out_is_deg and not in_forward_trig) else rad_res * (180.0 / math.pi)
            else:
                res = rad_res / trig_scale
        else:
            arg = _eval_node(
                node.arg, env, trig_scale, angle_mode, deg_env, out_is_deg, in_forward_trig
            )
            if fn == "sinh":
                res = math.sinh(arg)
            elif fn == "cosh":
                res = math.cosh(arg)
            elif fn == "tanh":
                res = math.tanh(arg)
            elif fn == "sqrt":
                res = math.sqrt(arg)
            elif fn == "exp":
                res = math.exp(arg)
            elif fn == "ln":
                res = math.log(arg)
            elif fn == "log10":
                res = math.log10(arg)
            elif fn == "log2":
                res = math.log2(arg)
            elif fn == "abs":
                res = abs(arg)
            else:
                raise FormulaError(f"Unknown function '{fn}'")
        if not math.isfinite(res):
            raise Undefined(f"{fn} produced non-finite result")
        return float(res)

    raise FormulaError(f"Unsupported AST node: {type(node).__name__}")


def evaluate(
    tree: Expr,
    env: Mapping[str, float],
    trig_scale: float = 1.0,
    *,
    angle_mode: str | None = None,
    deg_env: Mapping[str, float] | None = None,
    out_is_deg: bool = False,
) -> float:
    """Evaluate a restricted expression tree in float arithmetic."""
    try:
        res = _eval_node(
            tree, env, trig_scale, angle_mode, deg_env, out_is_deg, False
        )
    except FormulaError:
        raise
    except (ZeroDivisionError, OverflowError, ValueError, TypeError, RecursionError, MemoryError) as exc:
        raise Undefined(str(exc)) from exc
    if isinstance(res, complex) or not math.isfinite(res):
        raise Undefined("Expression result is complex or non-finite")
    return float(res)


def _unwrap_round(node: Expr) -> Expr:
    while isinstance(node, Round):
        node = node.arg
    return node


def _is_neg(node: Expr) -> bool:
    unwrapped = _unwrap_round(node)
    return isinstance(unwrapped, UnaryNeg) or (
        isinstance(unwrapped, Num) and unwrapped.value < 0.0
    )


def _fmt_num(value: float) -> str:
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


def _render_node(node: Expr) -> str:
    if isinstance(node, Num):
        return _fmt_num(node.value)
    if isinstance(node, Var):
        return node.name
    if isinstance(node, Round):
        return _render_node(node.arg)
    if isinstance(node, Call):
        return f"{node.func}({_render_node(node.arg)})"
    if isinstance(node, UnaryNeg):
        inner = _unwrap_round(node.operand)
        s = _render_node(node.operand)
        if (isinstance(inner, BinOp) and inner.op in ("+", "-")) or _is_neg(inner):
            return f"-({s})"
        return f"-{s}"
    if isinstance(node, BinOp):
        op = node.op
        left = _unwrap_round(node.left)
        right = _unwrap_round(node.right)
        ls = _render_node(node.left)
        rs = _render_node(node.right)

        if op == "+":
            if _is_neg(right):
                rs = f"({rs})"
            return f"{ls}+{rs}"

        if op == "-":
            if (isinstance(right, BinOp) and right.op in ("+", "-")) or _is_neg(right):
                rs = f"({rs})"
            return f"{ls}-{rs}"

        if op == "*":
            if isinstance(left, BinOp) and left.op in ("+", "-"):
                ls = f"({ls})"
            if (isinstance(right, BinOp) and right.op in ("+", "-")) or _is_neg(right):
                rs = f"({rs})"
            return f"{ls}*{rs}"

        if op == "/":
            if isinstance(left, BinOp) and left.op in ("+", "-"):
                ls = f"({ls})"
            if (isinstance(right, BinOp) and right.op in ("+", "-", "*", "/")) or _is_neg(right):
                rs = f"({rs})"
            return f"{ls}/{rs}"

        if op == "**":
            if (isinstance(left, BinOp) and left.op in ("+", "-", "*", "/", "**")) or _is_neg(left):
                ls = f"({ls})"
            if (isinstance(right, BinOp) and right.op in ("+", "-", "*", "/")) or _is_neg(right):
                rs = f"({rs})"
            return f"{ls}^{rs}"

    raise FormulaError(f"Cannot render node {type(node).__name__}")


def render(tree: Expr) -> str:
    """Render an expression tree back with ^, lambda, and minimal brackets."""
    try:
        return _render_node(tree)
    except RecursionError as exc:
        raise FormulaError("Formula is too deeply nested") from exc
