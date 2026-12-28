"""Formula parsing, AST representation, rendering, and evaluation."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
import math
import re
from typing import Union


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

MAX_FORMULA_LEN = 1000
MAX_FORMULA_NODES = 200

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

TRIG_FUNCS = frozenset({"sin", "cos", "tan"})
INV_TRIG_FUNCS = frozenset({"asin", "acos", "atan"})

_LAMBDA_WORD_RE = re.compile(r"\blambda\b")
_RADIX_LITERAL_RE = re.compile(r"(?<![.\w])0[xXoObB]")


def _choose_lambda_sentinel(text: str) -> str:
    sentinel = "_slipfind_lambda_"
    while sentinel in text:
        sentinel += "_"
    return sentinel


def _preprocess(text: str) -> tuple[str, str]:
    if "#" in text:
        raise FormulaError("Comments ('#') are not allowed in formulas")
    if _RADIX_LITERAL_RE.search(text):
        raise FormulaError("Hex, octal, and binary integer literals are not allowed")

    s = (
        text.replace("\u2212", "-")
        .replace("\u00d7", "*")
        .replace("\u00b7", "*")
        .replace("\u00f7", "/")
        .replace("^", "**")
        .replace("\u00b2", "**2")
        .replace("\u00b3", "**3")
    )
    sentinel = _choose_lambda_sentinel(s)
    s = _LAMBDA_WORD_RE.sub(sentinel, s)
    return s, sentinel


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


def parse_expr(text: str) -> Expr:
    """Parse a mathematical formula into a restricted expression tree."""
    if len(text) > MAX_FORMULA_LEN:
        raise FormulaError(
            f"Formula is too long ({len(text)} chars; maximum is {MAX_FORMULA_LEN})"
        )
    if not text.strip():
        raise FormulaError("Formula cannot be empty")

    preprocessed, sentinel = _preprocess(text)
    try:
        tree = ast.parse(preprocessed, mode="eval")
        return _from_ast(tree, sentinel, [0])
    except FormulaError:
        raise
    except SyntaxError as exc:
        raise FormulaError(f"Invalid formula syntax: {exc.msg}") from exc
    except (RecursionError, MemoryError) as exc:
        raise FormulaError("Formula is too deeply nested") from exc


def names_in_expr(tree: Expr) -> set[str]:
    """Return all variable/constant names referenced in the expression."""
    names: set[str] = set()
    stack: list[Expr] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, Var):
            names.add(node.name)
        elif isinstance(node, (UnaryNeg, Call, Round)):
            stack.append(node.operand if isinstance(node, UnaryNeg) else node.arg)
        elif isinstance(node, BinOp):
            stack.append(node.left)
            stack.append(node.right)
    return names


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
