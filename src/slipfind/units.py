"""Quantity and unit parsing for slipfind."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re


class UnitError(ValueError):
    """Raised when a quantity or unit cannot be parsed."""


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


_EXACT_UNITS: dict[str, tuple[float, float, str | None]] = {
    "min": (60.0, 0.0, "time"),
    "h": (3600.0, 0.0, "time"),
    "in": (0.0254, 0.0, "length"),
    "ft": (0.3048, 0.0, "length"),
    "mi": (1609.344, 0.0, "length"),
    "lb": (0.45359237, 0.0, "mass"),
    "bar": (1e5, 0.0, "pressure"),
    "mbar": (100.0, 0.0, "pressure"),
    "atm": (101325.0, 0.0, "pressure"),
    "psi": (6894.757293168361, 0.0, "pressure"),
    "mmHg": (133.322387415, 0.0, "pressure"),
    "barg": (1e5, 101325.0, "pressure"),
    "psig": (6894.757293168361, 101325.0, "pressure"),
    "kPag": (1e3, 101325.0, "pressure"),
    "MPag": (1e6, 101325.0, "pressure"),
    "rpm": (2.0 * math.pi / 60.0, 0.0, "angular_velocity"),
    "kmh": (1000.0 / 3600.0, 0.0, "speed"),
    "km/h": (1000.0 / 3600.0, 0.0, "speed"),
    "mph": (1609.344 / 3600.0, 0.0, "speed"),
    "m/s": (1.0, 0.0, "speed"),
    "m/s^2": (1.0, 0.0, "acceleration"),
    "m/s\u00b2": (1.0, 0.0, "acceleration"),
    "kg/m^3": (1.0, 0.0, "density"),
    "kg/m\u00b3": (1.0, 0.0, "density"),
    "g/cm^3": (1000.0, 0.0, "density"),
    "g/cm\u00b3": (1000.0, 0.0, "density"),
    "N/m": (1.0, 0.0, "stiffness"),
    "N*m": (1.0, 0.0, "torque"),
    "Pa*s": (1.0, 0.0, "viscosity"),
    "m^2": (1.0, 0.0, "area"),
    "m\u00b2": (1.0, 0.0, "area"),
    "cm^2": (1e-4, 0.0, "area"),
    "cm\u00b2": (1e-4, 0.0, "area"),
    "mm^2": (1e-6, 0.0, "area"),
    "mm\u00b2": (1e-6, 0.0, "area"),
    "m^3": (1.0, 0.0, "volume"),
    "m\u00b3": (1.0, 0.0, "volume"),
    "cm^3": (1e-6, 0.0, "volume"),
    "cm\u00b3": (1e-6, 0.0, "volume"),
    "mm^3": (1e-9, 0.0, "volume"),
    "mm\u00b3": (1e-9, 0.0, "volume"),
    "rad": (1.0, 0.0, "angle"),
    "deg": (math.pi / 180.0, 0.0, "angle"),
    "\u00b0": (math.pi / 180.0, 0.0, "angle"),
    "%": (0.01, 0.0, None),
    "K": (1.0, 0.0, "temperature"),
    "degC": (1.0, 273.15, "temperature"),
    "\u00b0C": (1.0, 273.15, "temperature"),
    "degF": (5.0 / 9.0, 273.15 - 32.0 * 5.0 / 9.0, "temperature"),
    "\u00b0F": (5.0 / 9.0, 273.15 - 32.0 * 5.0 / 9.0, "temperature"),
}

_SI_BASES: dict[str, tuple[float, str]] = {
    "m": (1.0, "length"),
    "g": (1e-3, "mass"),
    "s": (1.0, "time"),
    "N": (1.0, "force"),
    "Pa": (1.0, "pressure"),
    "J": (1.0, "energy"),
    "W": (1.0, "power"),
    "V": (1.0, "voltage"),
    "A": (1.0, "current"),
    "ohm": (1.0, "resistance"),
    "\u03a9": (1.0, "resistance"),
    "\u2126": (1.0, "resistance"),
    "F": (1.0, "capacitance"),
    "H": (1.0, "inductance"),
    "Hz": (1.0, "frequency"),
    "C": (1.0, "charge"),
    "T": (1.0, "magnetic_flux_density"),
    "L": (1e-3, "volume"),
    "eV": (1.602176634e-19, "energy"),
}

_PREFIXES: dict[str, float] = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "\u00b5": 1e-6,
    "\u03bc": 1e-6,
    "m": 1e-3,
    "c": 1e-2,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
}

# Exponent requires at least one digit so "5eV" parses as number "5" and unit "eV".
_QTY_RE = re.compile(
    r"^([+\-\u2212]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-\u2212]?\d+)?)\s*(.*)$"
)
_NONFINITE_RE = re.compile(r"^[+\-\u2212]?(?:inf(?:inity)?|nan)\b", re.IGNORECASE)


def _lookup_unit(unit: str) -> tuple[float, float, str | None] | None:
    if unit in _EXACT_UNITS:
        return _EXACT_UNITS[unit]
    if unit in _SI_BASES:
        base_factor, dim = _SI_BASES[unit]
        return (base_factor, 0.0, dim)
    if len(unit) >= 2 and unit[0] in _PREFIXES:
        prefix = unit[0]
        base = unit[1:]
        if base in _SI_BASES:
            if prefix == "c" and base != "m":
                return None
            if base == "L" and prefix != "m":
                return None
            base_factor, dim = _SI_BASES[base]
            return (_PREFIXES[prefix] * base_factor, 0.0, dim)
    return None


def parse_quantity(text: str) -> Quantity:
    """Parse a string like '2.5kg', '-24.2', or '25degC' into a Quantity."""
    stripped = text.strip()
    if not stripped:
        raise UnitError("Expected a number, got empty string")

    match = _QTY_RE.match(stripped)
    if match is None:
        if _NONFINITE_RE.match(stripped):
            raise UnitError(f"Non-finite number in '{stripped}'")
        raise UnitError(f"Expected a leading number in '{stripped}'")

    number_text = match.group(1).replace("\u2212", "-")
    unit_text = match.group(2).strip()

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

    unit_info = _lookup_unit(unit_text)
    if unit_info is None:
        raise UnitError(f"Unknown unit '{unit_text}' in '{stripped}'")

    factor, offset, dim = unit_info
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
    )
