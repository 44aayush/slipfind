"""Quantity and unit parsing for slipfind."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
import re

# str.isdigit() is also true for superscripts such as "²".
_DIGITS = "0123456789"

MAX_QTY_LEN = 200
MAX_UNIT_LEN = 200
MAX_UNIT_DEPTH = 10
MAX_UNIT_POWER = 12


class UnitError(ValueError):
    """Raised when a quantity or unit cannot be parsed."""


@dataclass(frozen=True)
class PowerSlip:
    """Describes a wrong power conversion (e.g. cm^2 converted with 100 instead of 10,000)."""

    atom: str
    power: int
    wrong_factor: float
    wrong_ratio: str
    right_ratio: str
    tier: int = 1


@dataclass(frozen=True)
class Quantity:
    """A parsed numeric quantity with optional unit and SI conversion metadata."""

    raw: float
    unit: str | None
    value: float
    dim: str | None
    offset: float
    factor: float
    number_text: str
    power_slips: tuple[PowerSlip, ...] = ()
    farads_in_compound: bool = False


_DimVec = tuple[Fraction, Fraction, Fraction, Fraction, Fraction, Fraction, Fraction]
_ZERO_DIM: _DimVec = (
    Fraction(0),
    Fraction(0),
    Fraction(0),
    Fraction(0),
    Fraction(0),
    Fraction(0),
    Fraction(0),
)
_DIM_LABELS = ("L", "M", "T", "I", "Theta", "N", "A")


def _vec(
    L: int = 0,
    M: int = 0,
    T: int = 0,
    I: int = 0,
    Theta: int = 0,
    N: int = 0,
    A: int = 0,
) -> _DimVec:
    return (
        Fraction(L),
        Fraction(M),
        Fraction(T),
        Fraction(I),
        Fraction(Theta),
        Fraction(N),
        Fraction(A),
    )


def _add_dim(a: _DimVec, b: _DimVec, scale: Fraction) -> _DimVec:
    return (
        a[0] + b[0] * scale,
        a[1] + b[1] * scale,
        a[2] + b[2] * scale,
        a[3] + b[3] * scale,
        a[4] + b[4] * scale,
        a[5] + b[5] * scale,
        a[6] + b[6] * scale,
    )


_DIM_NAMES: dict[_DimVec, str] = {
    _vec(L=1): "length",
    _vec(M=1): "mass",
    _vec(T=1): "time",
    _vec(I=1): "current",
    _vec(Theta=1): "temperature",
    _vec(N=1): "amount",
    _vec(A=1): "angle",
    _vec(L=2): "area",
    _vec(L=3): "volume",
    _vec(L=1, T=-1): "speed",
    _vec(L=1, T=-2): "acceleration",
    _vec(L=-3, M=1): "density",
    _vec(M=1, T=-2): "stiffness",
    _vec(L=-1, M=1, T=-1): "viscosity",
    _vec(L=-1, M=1, T=-2): "pressure",
    _vec(L=1, M=1, T=-2): "force",
    _vec(L=2, M=1, T=-2): "energy",
    _vec(L=2, M=1, T=-3): "power",
    _vec(L=2, M=1, T=-3, I=-1): "voltage",
    _vec(L=2, M=1, T=-3, I=-2): "resistance",
    _vec(L=-2, M=-1, T=4, I=2): "capacitance",
    _vec(L=2, M=1, T=-2, I=-2): "inductance",
    _vec(T=-1): "frequency",
    _vec(T=1, I=1): "charge",
    _vec(M=1, T=-2, I=-1): "magnetic_flux_density",
    _vec(T=-1, A=1): "angular_velocity",
    _vec(L=3, T=-1): "volume_flow",
    _vec(L=-2, M=-1, T=3, I=2): "conductance",
    _vec(L=2, M=1, T=-2, I=-1): "magnetic_flux",
}


def _canonical_dim(vec: _DimVec) -> str | None:
    if vec == _ZERO_DIM:
        return None
    if vec in _DIM_NAMES:
        return _DIM_NAMES[vec]
    parts: list[str] = []
    for label, exp in zip(_DIM_LABELS, vec):
        if exp == 0:
            continue
        if exp == 1:
            parts.append(label)
        elif exp.denominator == 1:
            parts.append(f"{label}^{exp.numerator}")
        else:
            parts.append(f"{label}^({exp.numerator}/{exp.denominator})")
    return "*".join(parts)


_LBF_FRAC = Fraction("0.45359237") * Fraction("9.80665")
_IN_FRAC = Fraction("0.0254")
_PSI_FRAC = _LBF_FRAC / (_IN_FRAC ** 2)
_DEG_F_OFFSET = 273.15 - 32.0 * 5.0 / 9.0

# Standalone offset units keep their offset; inside compounds, gauge pressure is
# rejected and offset temperatures represent differences (offset 0).
_STANDALONE_OFFSET_UNITS: dict[str, tuple[float, float, str]] = {
    "barg": (1e5, 101325.0, "pressure"),
    "psig": (float(_PSI_FRAC), 101325.0, "pressure"),
    "kPag": (1e3, 101325.0, "pressure"),
    "MPag": (1e6, 101325.0, "pressure"),
    "degC": (1.0, 273.15, "temperature"),
    "\u00b0C": (1.0, 273.15, "temperature"),
    "degF": (5.0 / 9.0, _DEG_F_OFFSET, "temperature"),
    "\u00b0F": (5.0 / 9.0, _DEG_F_OFFSET, "temperature"),
}

_GAUGE_PRESSURES = frozenset({"barg", "psig", "kPag", "MPag"})

_COMPOUND_TEMP_DIFF: dict[str, tuple[Fraction, _DimVec]] = {
    "degC": (Fraction(1), _vec(Theta=1)),
    "\u00b0C": (Fraction(1), _vec(Theta=1)),
    "degF": (Fraction(5, 9), _vec(Theta=1)),
    "\u00b0F": (Fraction(5, 9), _vec(Theta=1)),
}

_EXACT_ATOMS: dict[str, tuple[Fraction, _DimVec]] = {
    "min": (Fraction(60), _vec(T=1)),
    "h": (Fraction(3600), _vec(T=1)),
    "hr": (Fraction(3600), _vec(T=1)),
    "sec": (Fraction(1), _vec(T=1)),
    "day": (Fraction(86400), _vec(T=1)),
    "in": (_IN_FRAC, _vec(L=1)),
    "ft": (Fraction("0.3048"), _vec(L=1)),
    "yd": (Fraction("0.9144"), _vec(L=1)),
    "mi": (Fraction("1609.344"), _vec(L=1)),
    "lb": (Fraction("0.45359237"), _vec(M=1)),
    "lbs": (Fraction("0.45359237"), _vec(M=1)),
    "tonne": (Fraction(1000), _vec(M=1)),
    "lbf": (_LBF_FRAC, _vec(L=1, M=1, T=-2)),
    "kip": (Fraction(1000) * _LBF_FRAC, _vec(L=1, M=1, T=-2)),
    "bar": (Fraction(10**5), _vec(L=-1, M=1, T=-2)),
    "mbar": (Fraction(100), _vec(L=-1, M=1, T=-2)),
    "atm": (Fraction(101325), _vec(L=-1, M=1, T=-2)),
    "Torr": (Fraction(101325, 760), _vec(L=-1, M=1, T=-2)),
    "psi": (_PSI_FRAC, _vec(L=-1, M=1, T=-2)),
    "ksi": (Fraction(1000) * _PSI_FRAC, _vec(L=-1, M=1, T=-2)),
    "mmHg": (Fraction("133.322387415"), _vec(L=-1, M=1, T=-2)),
    "rpm": (Fraction(2) * Fraction(math.pi) / Fraction(60), _vec(T=-1, A=1)),
    "kmh": (Fraction(1000, 3600), _vec(L=1, T=-1)),
    "mph": (Fraction("1609.344") / Fraction(3600), _vec(L=1, T=-1)),
    "hp": (Fraction("745.6998715822702"), _vec(L=2, M=1, T=-3)),
    "cal": (Fraction("4.184"), _vec(L=2, M=1, T=-2)),
    "kcal": (Fraction("4184"), _vec(L=2, M=1, T=-2)),
    "gal": (Fraction("3.785411784e-3"), _vec(L=3)),
    "rad": (Fraction(1), _vec(A=1)),
    "deg": (Fraction(math.pi) / Fraction(180), _vec(A=1)),
    "\u00b0": (Fraction(math.pi) / Fraction(180), _vec(A=1)),
    "rev": (Fraction(2) * Fraction(math.pi), _vec(A=1)),
    "%": (Fraction(1, 100), _ZERO_DIM),
    "K": (Fraction(1), _vec(Theta=1)),
    "ohms": (Fraction(1), _vec(L=2, M=1, T=-3, I=-2)),
    "Nm": (Fraction(1), _vec(L=2, M=1, T=-2)),
    "kNm": (Fraction(1000), _vec(L=2, M=1, T=-2)),
    "MNm": (Fraction(10**6), _vec(L=2, M=1, T=-2)),
    "Nmm": (Fraction(1, 1000), _vec(L=2, M=1, T=-2)),
}

_TORQUE_ALIASES = frozenset({"Nm", "kNm", "MNm", "Nmm"})

_SI_BASES: dict[str, tuple[Fraction, _DimVec]] = {
    "m": (Fraction(1), _vec(L=1)),
    "g": (Fraction(1, 1000), _vec(M=1)),
    "s": (Fraction(1), _vec(T=1)),
    "N": (Fraction(1), _vec(L=1, M=1, T=-2)),
    "Pa": (Fraction(1), _vec(L=-1, M=1, T=-2)),
    "J": (Fraction(1), _vec(L=2, M=1, T=-2)),
    "W": (Fraction(1), _vec(L=2, M=1, T=-3)),
    "V": (Fraction(1), _vec(L=2, M=1, T=-3, I=-1)),
    "A": (Fraction(1), _vec(I=1)),
    "ohm": (Fraction(1), _vec(L=2, M=1, T=-3, I=-2)),
    "\u03a9": (Fraction(1), _vec(L=2, M=1, T=-3, I=-2)),
    "\u2126": (Fraction(1), _vec(L=2, M=1, T=-3, I=-2)),
    "F": (Fraction(1), _vec(L=-2, M=-1, T=4, I=2)),
    "H": (Fraction(1), _vec(L=2, M=1, T=-2, I=-2)),
    "Hz": (Fraction(1), _vec(T=-1)),
    "C": (Fraction(1), _vec(T=1, I=1)),
    "T": (Fraction(1), _vec(M=1, T=-2, I=-1)),
    "L": (Fraction(1, 1000), _vec(L=3)),
    "l": (Fraction(1, 1000), _vec(L=3)),
    "eV": (Fraction("1.602176634e-19"), _vec(L=2, M=1, T=-2)),
    "S": (Fraction(1), _vec(L=-2, M=-1, T=3, I=2)),
    "Wb": (Fraction(1), _vec(L=2, M=1, T=-2, I=-1)),
}

_RESTRICTED_BASES: dict[str, tuple[Fraction, _DimVec, frozenset[str]]] = {
    "mol": (
        Fraction(1),
        _vec(N=1),
        frozenset({"m", "u", "\u00b5", "\u03bc", "n", "p", "k"}),
    ),
    "Wh": (
        Fraction(3600),
        _vec(L=2, M=1, T=-2),
        frozenset({"k", "M", "G"}),
    ),
    "Ah": (
        Fraction(3600),
        _vec(T=1, I=1),
        frozenset({"m"}),
    ),
}

_L_PREFIXES = frozenset({"m", "u", "\u00b5", "\u03bc"})

_PREFIXES: dict[str, Fraction] = {
    "p": Fraction(1, 10**12),
    "n": Fraction(1, 10**9),
    "u": Fraction(1, 10**6),
    "\u00b5": Fraction(1, 10**6),
    "\u03bc": Fraction(1, 10**6),
    "m": Fraction(1, 10**3),
    "c": Fraction(1, 10**2),
    "k": Fraction(10**3),
    "M": Fraction(10**6),
    "G": Fraction(10**9),
}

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

_MUL_CHARS = frozenset({"*", "\u00b7", "\u0387", "\u22c5"})
_TORQUE_SPLIT: dict[str, tuple[str, str]] = {
    "Nm": ("N", "m"),
    "kNm": ("kN", "m"),
    "MNm": ("MN", "m"),
    "Nmm": ("N", "mm"),
}
_SPACE_TEMP_RE = re.compile(r"(?:(?<![A-Za-z])deg|\u00b0)\s+([CF])(?![A-Za-z])")
_PAREN_OFFSET_TEMP_RE = re.compile(r"^\(\s*(degC|\u00b0C|degF|\u00b0F)\s*\)$")
_PLAIN_INT_RATIO_RE = re.compile(r"^[+-]?\d+/[+-]?\d+$")
_PLAIN_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")

_QTY_RE = re.compile(
    r"^([+\-\u2212]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-\u2212]?\d+)?)\s*(.*)$"
)
# Student scientific notation: 1.2x10^-3, 1.2×10^3, 1.2*10^3, 1.2×10⁻³
_SCI_NOTATION_RE = re.compile(
    r"^([+\-\u2212]?(?:\d+(?:\.\d*)?|\.\d+))\s*[xX\u00d7\*]\s*10\s*"
    r"(?:(?:\^|\*\*)\s*([+\-\u2212]?\d+)|([\u207a\u207b]?[\u2070\u00b9\u00b2\u00b3\u2074-\u2079]+))\s*(.*)$"
)
_COMMA_NUM_RE = re.compile(r"^[+\-\u2212]?\d[\d,]*(?:\.\d*)?(?:[eE][+\-\u2212]?\d+)?")
_NONFINITE_RE = re.compile(r"^[+\-\u2212]?(?:inf(?:inity)?|nan)\b", re.IGNORECASE)


def _decode_superscripts(text: str) -> str:
    return "".join(_SUPERSCRIPT_MAP[ch] for ch in text)


def _all_valid_atoms() -> list[str]:
    atoms = list(_EXACT_ATOMS) + list(_STANDALONE_OFFSET_UNITS) + list(_SI_BASES) + list(_RESTRICTED_BASES)
    for prefix in _PREFIXES:
        for base in _SI_BASES:
            if prefix == "c" and base != "m":
                continue
            if base in ("L", "l") and prefix not in _L_PREFIXES:
                continue
            atoms.append(prefix + base)
        for base, (_, _, allowed) in _RESTRICTED_BASES.items():
            if prefix in allowed:
                atoms.append(prefix + base)
    return atoms


_ALL_VALID_ATOMS: tuple[str, ...] = tuple(_all_valid_atoms())


def is_known_unit_atom(name: str) -> bool:
    """Return True if `name` is a recognized single unit atom."""
    return name in _STANDALONE_OFFSET_UNITS or _lookup_atom(name) is not None


def _suggest_unit(atom: str) -> str | None:
    if atom == "M":
        return "write mol/L for molarity"
    low = atom.lower()
    matches = [cand for cand in _ALL_VALID_ATOMS if cand.lower() == low]
    if not matches:
        return None
    if len(matches) > 1 and atom:
        exact_prefix = [cand for cand in matches if cand[0] == atom[0]]
        if exact_prefix:
            matches = exact_prefix
    if len(matches) == 1:
        return f"did you mean '{matches[0]}'?"
    # Deduplicate while preserving order
    seen: list[str] = []
    for cand in matches:
        if cand not in seen:
            seen.append(cand)
    if len(seen) == 1:
        return f"did you mean '{seen[0]}'?"
    return f"did you mean '{seen[0]}' or '{seen[1]}'?"


def _lookup_atom(atom: str) -> tuple[Fraction, _DimVec] | None:
    if atom in _EXACT_ATOMS:
        return _EXACT_ATOMS[atom]
    if atom in _COMPOUND_TEMP_DIFF:
        return _COMPOUND_TEMP_DIFF[atom]
    if atom in _SI_BASES:
        return _SI_BASES[atom]
    if atom in _RESTRICTED_BASES:
        fac, dim, _ = _RESTRICTED_BASES[atom]
        return (fac, dim)
    if len(atom) >= 2 and atom[0] in _PREFIXES:
        prefix = atom[0]
        base = atom[1:]
        if base in _SI_BASES:
            if prefix == "c" and base != "m":
                return None
            if base in ("L", "l") and prefix not in _L_PREFIXES:
                return None
            base_factor, dim = _SI_BASES[base]
            return (_PREFIXES[prefix] * base_factor, dim)
        if base in _RESTRICTED_BASES:
            base_factor, dim, allowed = _RESTRICTED_BASES[base]
            if prefix in allowed:
                return (_PREFIXES[prefix] * base_factor, dim)
    return None


@dataclass(frozen=True)
class _AtomOcc:
    atom: str
    factor: Fraction
    dim_vec: _DimVec
    power: Fraction


@dataclass(frozen=True)
class _Token:
    kind: str  # WORD, ONE, POW, MUL, DIV, LPAREN, RPAREN
    text: str
    start: int
    end: int
    power: Fraction = Fraction(1)


def _parse_exponent(text: str, pos: int, full_unit: str) -> tuple[Fraction, int]:
    n = len(text)
    if pos >= n:
        raise UnitError(f"Expected exponent in '{full_unit}'")

    if text[pos] == "(":
        close = text.find(")", pos + 1)
        if close == -1:
            raise UnitError(f"Unclosed '(' in exponent of '{full_unit}'")
        inner = text[pos + 1 : close].strip().replace("\u2212", "-")
        if not inner:
            raise UnitError(f"Empty exponent '()' in '{full_unit}'")
        inner = re.sub(r"\s*/\s*", "/", inner)
        if len(inner) > 8 or (
            not _PLAIN_DECIMAL_RE.fullmatch(inner)
            and not _PLAIN_INT_RATIO_RE.fullmatch(inner)
        ):
            raise UnitError(f"Invalid exponent '({inner})' in '{full_unit}'")
        try:
            if "/" in inner:
                num_s, den_s = inner.split("/", 1)
                exp = Fraction(num_s) / Fraction(den_s)
            else:
                exp = Fraction(inner)
        except (ValueError, ZeroDivisionError) as exc:
            raise UnitError(f"Invalid exponent '({inner})' in '{full_unit}'") from exc
        end = close + 1
    else:
        m = re.match(r"([+\-\u2212]?(?:\d+(?:\.\d*)?|\.\d+))", text[pos:])
        if m is None:
            raise UnitError(f"Invalid exponent in '{full_unit}'")
        raw_exp = m.group(1).replace("\u2212", "-")
        if len(raw_exp) > 8:
            raise UnitError(
                f"Unit exponent '{raw_exp}' is too long in '{full_unit}'; write a fraction such as (1/3)"
            )
        try:
            exp = Fraction(raw_exp)
        except ValueError as exc:
            raise UnitError(f"Invalid exponent '{raw_exp}' in '{full_unit}'") from exc
        end = pos + m.end()

    if exp == 0 or abs(exp) > MAX_UNIT_POWER:
        raise UnitError(
            f"Unit exponent must be nonzero with |power| <= {MAX_UNIT_POWER} in '{full_unit}'"
        )
    return exp, end


def _tokenize_unit(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if ch.isspace():
            ws_start = i
            while i < n and text[i].isspace():
                i += 1
            # Whitespace acts as MUL only between adjacent factors (handled later or emitted if needed).
            if tokens and tokens[-1].kind in ("WORD", "POW", "RPAREN") and i < n:
                nxt = text[i]
                if nxt not in (")", "/") and nxt not in _MUL_CHARS and nxt not in ("^", "*"):
                    tokens.append(_Token("MUL", " ", ws_start, i))
            continue

        if ch == "(":
            tokens.append(_Token("LPAREN", "(", i, i + 1))
            i += 1
            continue

        if ch == ")":
            tokens.append(_Token("RPAREN", ")", i, i + 1))
            i += 1
            continue

        if ch == "/":
            tokens.append(_Token("DIV", "/", i, i + 1))
            i += 1
            continue

        if ch in _MUL_CHARS:
            if ch == "*" and i + 1 < n and text[i + 1] == "*":
                exp, end = _parse_exponent(text, i + 2, text)
                tokens.append(_Token("POW", text[i:end], i, end, power=exp))
                i = end
            else:
                tokens.append(_Token("MUL", ch, i, i + 1))
                i += 1
            continue

        if ch == "^":
            exp, end = _parse_exponent(text, i + 1, text)
            tokens.append(_Token("POW", text[i:end], i, end, power=exp))
            i = end
            continue

        if ch in _SUPERSCRIPT_MAP:
            sup_start = i
            while i < n and text[i] in _SUPERSCRIPT_MAP:
                i += 1
            decoded = _decode_superscripts(text[sup_start:i])
            if not re.fullmatch(r"[+-]?\d+", decoded):
                raise UnitError(f"Invalid superscript exponent in '{text}'")
            exp = Fraction(int(decoded))
            if exp == 0 or abs(exp) > MAX_UNIT_POWER:
                raise UnitError(
                    f"Unit exponent must be nonzero with |power| <= {MAX_UNIT_POWER} in '{text}'"
                )
            tokens.append(_Token("POW", text[sup_start:i], sup_start, i, power=exp))
            continue

        if ch == "1" and (not tokens or tokens[-1].kind == "LPAREN"):
            j = i + 1
            while j < n and text[j].isspace():
                j += 1
            if j < n and text[j] == "/":
                tokens.append(_Token("ONE", "1", i, i + 1))
                i += 1
                continue
            raise UnitError(f"Unexpected '1' in unit '{text}'")

        if ch.isalpha() or ch in ("\u00b0", "%"):
            word_start = i
            i += 1
            if ch not in ("\u00b0", "%"):
                while i < n and text[i].isalpha():
                    i += 1
            word = text[word_start:i]
            tokens.append(_Token("WORD", word, word_start, i))
            # Bare trailing integer directly after letters (m2, mm4, s2, kg/m3).
            if i < n and text[i] in _DIGITS and ch not in ("\u00b0", "%"):
                num_start = i
                while i < n and text[i] in _DIGITS:
                    i += 1
                exp = Fraction(int(text[num_start:i]))
                if exp == 0 or abs(exp) > MAX_UNIT_POWER:
                    raise UnitError(
                        f"Unit exponent must be nonzero with |power| <= {MAX_UNIT_POWER} in '{text}'"
                    )
                tokens.append(_Token("POW", text[num_start:i], num_start, i, power=exp))
            continue

        raise UnitError(f"Unexpected character '{ch}' in unit '{text}'")

    return tokens


class _UnitParser:
    def __init__(self, text: str, tokens: list[_Token]) -> None:
        self.text = text
        self.tokens = tokens
        self.pos = 0

    def _peek(self) -> _Token | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def parse_expr(
        self, level_start_char: int, depth: int = 0
    ) -> list[_AtomOcc]:
        if depth > MAX_UNIT_DEPTH:
            raise UnitError(f"Unit brackets nested too deeply in '{self.text}'")

        tok = self._peek()
        if tok is None:
            raise UnitError(f"Empty unit expression in '{self.text}'")

        occs: list[_AtomOcc] = []
        seen_div = False
        last_div_char = -1
        mul_spans_after_div: list[tuple[int, int]] = []

        if tok.kind == "DIV":
            seen_div = True
            last_div_char = tok.start
            self.pos += 1
            occs.extend(self._parse_factor(Fraction(-1), depth))
        elif tok.kind == "ONE":
            self.pos += 1
            div_tok = self._peek()
            if div_tok is None or div_tok.kind != "DIV":
                raise UnitError(f"Expected '/' after '1' in '{self.text}'")
            seen_div = True
            last_div_char = div_tok.start
            self.pos += 1
            occs.extend(self._parse_factor(Fraction(-1), depth))
        else:
            occs.extend(self._parse_factor(Fraction(1), depth))

        while True:
            op = self._peek()
            if op is None or op.kind == "RPAREN":
                break
            if op.kind == "DIV":
                seen_div = True
                last_div_char = op.start
                mul_spans_after_div.clear()
                self.pos += 1
                occs.extend(self._parse_factor(Fraction(-1), depth))
            elif op.kind == "MUL":
                if seen_div:
                    mul_spans_after_div.append((op.start, op.end))
                    # Consume the rest of this level to construct accurate fix suggestions.
                    end_char = self._skip_to_level_end()
                    self._raise_ambiguous(
                        level_start_char, last_div_char, end_char, mul_spans_after_div
                    )
                self.pos += 1
                occs.extend(self._parse_factor(Fraction(1), depth))
            else:
                raise UnitError(f"Unexpected '{op.text}' in unit '{self.text}'")

        return occs

    def _skip_to_level_end(self) -> int:
        depth = 0
        end_char = len(self.text)
        while self.pos < len(self.tokens):
            tok = self.tokens[self.pos]
            if tok.kind == "LPAREN":
                depth += 1
            elif tok.kind == "RPAREN":
                if depth == 0:
                    return tok.start
                depth -= 1
            end_char = tok.end
            self.pos += 1
        return end_char

    def _raise_ambiguous(
        self,
        level_start: int,
        div_char: int,
        level_end: int,
        _mul_spans: list[tuple[int, int]],
    ) -> None:
        prefix = self.text[level_start : div_char + 1]
        rhs = self.text[div_char + 1 : level_end].strip()
        # Replace top-level multiply operators/whitespace inside rhs cleanly.
        rhs_mul = _replace_top_level_mul(rhs, "*")
        rhs_div = _replace_top_level_mul(rhs, "/")
        raise UnitError(
            f"'{self.text}' is ambiguous; write {prefix}({rhs_mul}) or {prefix}{rhs_div}"
        )

    def _parse_factor(self, sign: Fraction, depth: int) -> list[_AtomOcc]:
        tok = self._peek()
        if tok is None:
            raise UnitError(f"Expected unit after operator in '{self.text}'")

        if tok.kind == "LPAREN":
            self.pos += 1
            inner = self.parse_expr(tok.end, depth + 1)
            close = self._peek()
            if close is None or close.kind != "RPAREN":
                raise UnitError(f"Unclosed '(' in unit '{self.text}'")
            self.pos += 1
            power = Fraction(1)
            nxt = self._peek()
            if nxt is not None and nxt.kind == "POW":
                power = nxt.power
                self.pos += 1
            scale = sign * power
            return [
                _AtomOcc(o.atom, o.factor, o.dim_vec, o.power * scale)
                for o in inner
            ]

        if tok.kind == "WORD":
            self.pos += 1
            atom = tok.text
            if atom in _GAUGE_PRESSURES:
                raise UnitError(
                    f"Gauge pressure unit '{atom}' cannot be used in a compound unit '{self.text}'"
                )
            info = _lookup_atom(atom)
            if info is None:
                hint = _suggest_unit(atom)
                if hint:
                    raise UnitError(f"Unknown unit '{atom}' in '{self.text}'; {hint}")
                raise UnitError(f"Unknown unit '{atom}' in '{self.text}'")

            power = Fraction(1)
            nxt = self._peek()
            if nxt is not None and nxt.kind == "POW":
                power = nxt.power
                self.pos += 1
                after = self._peek()
                if after is not None and after.kind == "POW":
                    raise UnitError(f"Repeated exponent on '{atom}' in '{self.text}'")
                if atom == "ms" and power < 0:
                    n = "" if power == -1 else f"^{-power}" if power.denominator == 1 else f"^({-power})"
                    raise UnitError(
                        f"'{atom}' with a negative power in '{self.text}' is ambiguous; "
                        f"write m/s{n} for metres and seconds, or 1/ms{n} for milliseconds"
                    )
                if atom in _TORQUE_SPLIT and power != 1:
                    f_part, l_part = _TORQUE_SPLIT[atom]
                    p_str = str(power.numerator) if power.denominator == 1 else f"({power})"
                    raise UnitError(
                        f"'{self.text}' is ambiguous; write {f_part}*{l_part}^{p_str} or ({f_part}*{l_part})^{p_str}"
                    )

            return [_AtomOcc(atom, info[0], info[1], sign * power)]

        raise UnitError(f"Expected unit near '{tok.text}' in '{self.text}'")


def _replace_top_level_mul(rhs: str, sep: str) -> str:
    out: list[str] = []
    depth = 0
    i = 0
    n = len(rhs)
    while i < n:
        ch = rhs[i]
        if ch == "(":
            depth += 1
            out.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            out.append(ch)
        elif depth == 0 and ch in _MUL_CHARS:
            out.append(sep)
        elif depth == 0 and ch.isspace():
            while i + 1 < n and rhs[i + 1].isspace():
                i += 1
            if out and out[-1] not in ("(", "/", sep) and i + 1 < n and rhs[i + 1] not in (")", "/"):
                out.append(sep)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _power_of_ten_exp(f: Fraction) -> int | None:
    if f <= 0:
        return None
    if f == 1:
        return 0
    if f.denominator == 1:
        n = f.numerator
        exp = 0
        while n % 10 == 0:
            n //= 10
            exp += 1
        return exp if n == 1 else None
    if f.numerator == 1:
        d = f.denominator
        exp = 0
        while d % 10 == 0:
            d //= 10
            exp -= 1
        return exp if d == 1 else None
    return None


def _compute_power_slips(
    occs: list[_AtomOcc], total_factor_frac: Fraction | None, total_factor_float: float
) -> tuple[PowerSlip, ...]:
    slips_out: list[PowerSlip] = []
    for occ in occs:
        if occ.power.denominator != 1:
            continue
        p = occ.power.numerator
        abs_p = abs(p)
        if abs_p < 2 or occ.factor == 1:
            continue

        sign = 1 if p > 0 else -1
        pow10_exp = _power_of_ten_exp(occ.factor)

        for k in range(1, abs_p):
            tier = 1 if k == 1 else 2
            wrong_exp = sign * k
            try:
                if total_factor_frac is not None:
                    wrong_frac = (
                        total_factor_frac
                        / (occ.factor ** p)
                        * (occ.factor ** wrong_exp)
                    )
                    wrong_val = float(wrong_frac)
                else:
                    right_part = float(occ.factor) ** p
                    wrong_part = float(occ.factor) ** wrong_exp
                    wrong_val = total_factor_float / right_part * wrong_part
            except (OverflowError, ZeroDivisionError):
                continue

            if not math.isfinite(wrong_val) or wrong_val == 0.0:
                continue
            if math.isclose(wrong_val, total_factor_float, rel_tol=1e-12, abs_tol=0.0):
                continue

            if pow10_exp is not None:
                step_wrong = 10 ** (abs(pow10_exp) * k)
                step_right = 10 ** (abs(pow10_exp) * abs_p)
                wrong_ratio = f"{step_wrong:,}"
                right_ratio = f"{step_right:,}"
            else:
                f_str = f"{float(occ.factor):g}"
                wrong_ratio = f_str if k == 1 else f"{f_str}^{k}"
                right_ratio = f"{f_str}^{abs_p}"

            slips_out.append(
                PowerSlip(
                    atom=occ.atom,
                    power=p,
                    wrong_factor=wrong_val,
                    wrong_ratio=wrong_ratio,
                    right_ratio=right_ratio,
                    tier=tier,
                )
            )
    return tuple(slips_out)


def _is_torque_compound(occs: list[_AtomOcc]) -> bool:
    if len(occs) == 1 and occs[0].atom in _TORQUE_ALIASES and occs[0].power == 1:
        return True
    if len(occs) == 2 and occs[0].power == 1 and occs[1].power == 1:
        d0 = _DIM_NAMES.get(occs[0].dim_vec)
        d1 = _DIM_NAMES.get(occs[1].dim_vec)
        if {d0, d1} == {"force", "length"}:
            return True
    return False


def _normalize_unit_text(unit_text: str) -> str:
    return _SPACE_TEMP_RE.sub(
        lambda m: f"{'deg' if m.group(0).startswith('deg') else '\u00b0'}{m.group(1)}",
        unit_text,
    )


def _check_lb_as_force(
    occs: list[_AtomOcc], dim_vec: _DimVec, raw_unit_text: str
) -> None:
    lb_power = sum((o.power for o in occs if o.atom in ("lb", "lbs")), Fraction(0))
    if lb_power != 1 or len(occs) < 2:
        return
    other_dim = _add_dim(dim_vec, _vec(M=1), Fraction(-1))
    if other_dim == _vec(L=-2):
        len_atoms = [o.atom for o in occs if o.atom not in ("lb", "lbs")]
        if "in" in len_atoms:
            raise UnitError(
                f"lb is mass, not force in '{raw_unit_text}'; write psi or lbf/in^2"
            )
        len_name = len_atoms[0] if len_atoms else "in"
        raise UnitError(
            f"lb is mass, not force in '{raw_unit_text}'; write lbf/{len_name}^2 (or psi / lbf/in^2)"
        )
    if other_dim == _vec(L=1):
        len_atoms = [o.atom for o in occs if o.atom not in ("lb", "lbs")]
        if "ft" in len_atoms:
            raise UnitError(
                f"lb is mass, not force in '{raw_unit_text}'; write lbf*ft"
            )
        len_name = len_atoms[0] if len_atoms else "ft"
        raise UnitError(
            f"lb is mass, not force in '{raw_unit_text}'; write lbf*{len_name} (or lbf*ft)"
        )


def _parse_unit_expr(
    unit_text: str,
) -> tuple[float, float, str | None, tuple[PowerSlip, ...], bool]:
    if len(unit_text) > MAX_UNIT_LEN:
        raise UnitError(f"Unit expression is too long in '{unit_text}'")

    norm_text = _normalize_unit_text(unit_text)
    paren_temp = _PAREN_OFFSET_TEMP_RE.match(norm_text)
    if paren_temp is not None:
        norm_text = paren_temp.group(1)

    if norm_text in _STANDALONE_OFFSET_UNITS:
        factor, offset, dim = _STANDALONE_OFFSET_UNITS[norm_text]
        return factor, offset, dim, (), False

    tokens = _tokenize_unit(norm_text)
    parser = _UnitParser(norm_text, tokens)
    occs = parser.parse_expr(0, 0)
    if parser.pos != len(tokens):
        bad = tokens[parser.pos]
        raise UnitError(f"Unexpected '{bad.text}' in unit '{unit_text}'")
    for occ in occs:
        if occ.power == 0 or abs(occ.power) > MAX_UNIT_POWER:
            raise UnitError(
                f"Unit exponent must be nonzero with |power| <= {MAX_UNIT_POWER} in '{unit_text}'"
            )

    dim_vec = _ZERO_DIM
    all_int_powers = True
    for occ in occs:
        dim_vec = _add_dim(dim_vec, occ.dim_vec, occ.power)
        if occ.power.denominator != 1:
            all_int_powers = False

    _check_lb_as_force(occs, dim_vec, unit_text)

    total_frac: Fraction | None = None
    try:
        if all_int_powers:
            acc = Fraction(1)
            for occ in occs:
                acc *= occ.factor ** occ.power.numerator
            total_frac = acc
            total_float = float(acc)
        else:
            acc_f = 1.0
            for occ in occs:
                acc_f *= float(occ.factor) ** float(occ.power)
            total_float = acc_f
    except (OverflowError, ZeroDivisionError, ValueError) as exc:
        raise UnitError(f"Unit conversion factor overflow/underflow in '{unit_text}'") from exc

    if not math.isfinite(total_float) or total_float == 0.0:
        raise UnitError(f"Unit conversion factor overflow/underflow in '{unit_text}'")

    if _is_torque_compound(occs):
        dim = "torque"
    else:
        dim = _canonical_dim(dim_vec)

    power_slips = _compute_power_slips(occs, total_frac, total_float)

    denom_occs = [o for o in occs if o.power < 0]
    farads_in_compound = len(denom_occs) >= 2 and any(
        o.atom == "F" and o.power == -1 for o in denom_occs
    )

    return total_float, 0.0, dim, power_slips, farads_in_compound


def _split_number_and_unit(stripped: str) -> tuple[str, str]:
    sci_match = _SCI_NOTATION_RE.match(stripped)
    if sci_match is not None:
        mantissa = sci_match.group(1).replace("\u2212", "-")
        if sci_match.group(2) is not None:
            exp_str = sci_match.group(2).replace("\u2212", "-")
        else:
            exp_str = _decode_superscripts(sci_match.group(3))
        if not re.fullmatch(r"[+-]?\d+", exp_str):
            raise UnitError(f"Invalid exponent in '{stripped}'")
        number_text = f"{mantissa}e{exp_str}"
        unit_text = sci_match.group(4).strip()
        return number_text, unit_text

    comma_match = _COMMA_NUM_RE.match(stripped)
    if comma_match is not None and "," in comma_match.group(0):
        raise UnitError(
            f"Number '{comma_match.group(0)}' contains a comma; write it without commas"
        )

    match = _QTY_RE.match(stripped)
    if match is None:
        if _NONFINITE_RE.match(stripped):
            raise UnitError(f"Non-finite number in '{stripped}'")
        raise UnitError(f"Expected a leading number in '{stripped}'")

    number_text = match.group(1).replace("\u2212", "-")
    unit_text = match.group(2).strip()
    return number_text, unit_text


def parse_quantity(text: str) -> Quantity:
    """Parse a string like '2.5kg', '-24.2', or '25degC' into a Quantity."""
    if len(text) > MAX_QTY_LEN:
        raise UnitError(f"Quantity is too long ({len(text)} chars; maximum is {MAX_QTY_LEN})")
    stripped = text.strip()
    if not stripped:
        raise UnitError("Expected a number, got empty string")

    number_text, unit_text = _split_number_and_unit(stripped)

    try:
        raw = float(number_text)
    except ValueError as exc:
        raise UnitError(f"Invalid number '{number_text}' in '{stripped}'") from exc

    if not math.isfinite(raw):
        raise UnitError(f"Non-finite number '{number_text}' in '{stripped}'")

    if not unit_text:
        return Quantity(
            raw=raw,
            unit=None,
            value=raw,
            dim=None,
            offset=0.0,
            factor=1.0,
            number_text=number_text,
        )

    factor, offset, dim, power_slips, farads_in_compound = _parse_unit_expr(unit_text)
    value = raw * factor + offset
    if not math.isfinite(value):
        raise UnitError(f"Non-finite converted value for '{stripped}'")

    return Quantity(
        raw=raw,
        unit=unit_text,
        value=value,
        dim=dim,
        offset=offset,
        factor=factor,
        number_text=number_text,
        power_slips=power_slips,
        farads_in_compound=farads_in_compound,
    )
