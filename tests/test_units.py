"""Tests for slipfind.units."""

import math
import pytest

from slipfind.units import UnitError, parse_quantity


def test_unitless_numbers() -> None:
    q = parse_quantity("42")
    assert q.raw == 42.0
    assert q.value == 42.0
    assert q.unit is None
    assert q.dim is None
    assert q.factor == 1.0
    assert q.offset == 0.0
    assert q.number_text == "42"

    q_sci = parse_quantity(" -1.2e3 ")
    assert q_sci.raw == -1200.0
    assert q_sci.value == -1200.0
    assert q_sci.number_text == "-1.2e3"


def test_e_does_not_eat_units() -> None:
    q = parse_quantity("5eV")
    assert q.raw == 5.0
    assert q.unit == "eV"
    assert q.dim == "energy"
    assert q.number_text == "5"
    assert math.isclose(q.value, 5.0 * 1.602176634e-19, rel_tol=1e-12)

    q_keV = parse_quantity("2.5 keV")
    assert q_keV.raw == 2.5
    assert q_keV.unit == "keV"
    assert math.isclose(q_keV.value, 2.5e3 * 1.602176634e-19, rel_tol=1e-12)


def test_si_prefixes_and_restrictions() -> None:
    assert math.isclose(parse_quantity("50mm").value, 0.05)
    assert math.isclose(parse_quantity("12cm").value, 0.12)
    assert math.isclose(parse_quantity("2.5kg").value, 2.5)
    assert math.isclose(parse_quantity("500g").value, 0.5)
    assert math.isclose(parse_quantity("10uF").value, 1e-5)
    assert math.isclose(parse_quantity("10\u00b5F").value, 1e-5)
    assert math.isclose(parse_quantity("10\u03bcF").value, 1e-5)
    assert math.isclose(parse_quantity("100ohm").value, 100.0)
    assert math.isclose(parse_quantity("10k\u03a9").value, 1e4)
    assert math.isclose(parse_quantity("2.4GHz").value, 2.4e9)
    assert math.isclose(parse_quantity("500mL").value, 5e-4)
    assert math.isclose(parse_quantity("2L").value, 2e-3)

    # 'c' only allowed with 'm'; 'L' only allows 'm' prefix
    with pytest.raises(UnitError):
        parse_quantity("5cs")
    with pytest.raises(UnitError):
        parse_quantity("5cL")
    with pytest.raises(UnitError):
        parse_quantity("5kL")


def test_exact_extras_and_mechanics_units() -> None:
    q_min = parse_quantity("3min")
    assert q_min.unit == "min"
    assert q_min.dim == "time"
    assert q_min.value == 180.0

    q_ft = parse_quantity("6ft")
    assert q_ft.unit == "ft"
    assert q_ft.dim == "length"
    assert math.isclose(q_ft.value, 6.0 * 0.3048)

    assert math.isclose(parse_quantity("10in").value, 0.254)
    assert math.isclose(parse_quantity("2mi").value, 2.0 * 1609.344)
    assert math.isclose(parse_quantity("10lb").value, 4.5359237)
    assert math.isclose(parse_quantity("60rpm").value, 2.0 * math.pi)
    assert parse_quantity("60rpm").dim == "angular_velocity"

    # Exact psi conversion: 1 lbf/in^2 = 0.45359237 * 9.80665 / 0.0254^2
    expected_psi = 10.0 * 0.45359237 * 9.80665 / (0.0254 ** 2)
    assert math.isclose(parse_quantity("10psi").value, expected_psi, rel_tol=1e-12)

    assert math.isclose(parse_quantity("36km/h").value, 10.0)
    assert math.isclose(parse_quantity("36kmh").value, 10.0)
    assert math.isclose(parse_quantity("60mph").value, 60.0 * 1609.344 / 3600.0)
    assert math.isclose(parse_quantity("5m/s").value, 5.0)
    assert math.isclose(parse_quantity("9.81m/s^2").value, 9.81)
    assert math.isclose(parse_quantity("9.81m/s\u00b2").value, 9.81)
    assert parse_quantity("9.81m/s^2").dim == "acceleration"
    assert math.isclose(parse_quantity("1000kg/m^3").value, 1000.0)
    assert math.isclose(parse_quantity("1000kg/m\u00b3").value, 1000.0)
    assert math.isclose(parse_quantity("1.2g/cm^3").value, 1200.0)
    assert math.isclose(parse_quantity("1.2g/cm\u00b3").value, 1200.0)
    assert parse_quantity("1.2g/cm^3").dim == "density"
    assert math.isclose(parse_quantity("50N/m").value, 50.0)
    assert parse_quantity("50N/m").dim == "stiffness"
    assert math.isclose(parse_quantity("12N*m").value, 12.0)
    assert parse_quantity("12N*m").dim == "torque"
    assert math.isclose(parse_quantity("0.001Pa*s").value, 0.001)
    assert parse_quantity("0.001Pa*s").dim == "viscosity"

    assert math.isclose(parse_quantity("10cm^2").value, 1e-3)
    assert math.isclose(parse_quantity("10cm\u00b2").value, 1e-3)
    assert math.isclose(parse_quantity("10mm^3").value, 1e-8)
    assert math.isclose(parse_quantity("10mm\u00b3").value, 1e-8)
    assert math.isclose(parse_quantity("30deg").value, math.pi / 6.0)
    assert math.isclose(parse_quantity("30\u00b0").value, math.pi / 6.0)
    assert math.isclose(parse_quantity("25%").value, 0.25)
    assert parse_quantity("25%").dim is None


def test_offset_units_temperature_and_gauge_pressure() -> None:
    q_c = parse_quantity("25degC")
    assert q_c.raw == 25.0
    assert math.isclose(q_c.value, 298.15)
    assert q_c.dim == "temperature"

    q_c_sym = parse_quantity("0\u00b0C")
    assert math.isclose(q_c_sym.value, 273.15)

    q_f = parse_quantity("212degF")
    assert math.isclose(q_f.value, 373.15)
    assert math.isclose(parse_quantity("-40\u00b0F").value, 233.15)

    q_k = parse_quantity("300K")
    assert q_k.value == 300.0
    assert q_k.dim == "temperature"

    q_barg = parse_quantity("2barg")
    assert q_barg.raw == 2.0
    assert q_barg.factor == 1e5
    assert q_barg.offset == 101325.0
    assert math.isclose(q_barg.value, 301325.0)
    assert q_barg.dim == "pressure"

    assert math.isclose(parse_quantity("100kPag").value, 201325.0)
    assert math.isclose(parse_quantity("1MPag").value, 1101325.0)
    assert math.isclose(parse_quantity("0psig").value, 101325.0)
    assert math.isclose(parse_quantity("1atm").value, 101325.0)
    assert math.isclose(parse_quantity("760mmHg").value, 760.0 * 133.322387415)


def test_coulombs_farads_and_errors() -> None:
    q_c = parse_quantity("25C")
    assert q_c.unit == "C"
    assert q_c.dim == "charge"
    assert q_c.value == 25.0

    q_f = parse_quantity("77F")
    assert q_f.unit == "F"
    assert q_f.dim == "capacitance"
    assert q_f.value == 77.0

    for bad in ("", "abc", "10foo", "inf", "nan", "1e500m"):
        with pytest.raises(UnitError):
            parse_quantity(bad)


def test_compound_units_and_new_atoms() -> None:
    # Exact powers with Fraction
    assert parse_quantity("10cm^2").factor == 1e-4
    assert parse_quantity("10mm^3").factor == 1e-9
    assert parse_quantity("10mm^4").factor == 1e-12
    assert parse_quantity("10mm4").factor == 1e-12
    assert parse_quantity("10m2").dim == "area"
    assert parse_quantity("10s2").factor == 1.0
    assert parse_quantity("10kg/m3").dim == "density"

    # Compound separators, brackets, leading 1/ and /
    assert math.isclose(parse_quantity("100 W/(m^2*K)").value, 100.0)
    assert math.isclose(parse_quantity("100 W/m^2/K").value, 100.0)
    assert math.isclose(parse_quantity("100 W/(m²·K)").value, 100.0)
    assert math.isclose(parse_quantity("100 W/(m²⋅K)").value, 100.0)
    assert math.isclose(parse_quantity("5 1/s").value, 5.0)
    assert parse_quantity("5 1/s").dim == parse_quantity("5 Hz").dim == "frequency"
    assert math.isclose(parse_quantity("12e-6 /K").value, 12e-6)

    # Fractional powers
    assert math.isclose(parse_quantity("4 m^0.5").factor, 1.0)
    assert math.isclose(parse_quantity("4 cm^(1/2)").factor, 0.1)
    assert parse_quantity("4 m^0.5").dim == parse_quantity("4 m^(1/2)").dim
    assert parse_quantity("4 m**2").dim == "area"
    assert parse_quantity("4 s⁻¹").dim == "frequency"
    assert parse_quantity("4 m⁴").factor == 1.0

    # New atoms and prefixes
    assert parse_quantity("2 mol").dim == "amount"
    for p, fac in [("m", 1e-3), ("u", 1e-6), ("\u00b5", 1e-6), ("\u03bc", 1e-6), ("n", 1e-9), ("p", 1e-12), ("k", 1e3)]:
        assert math.isclose(parse_quantity(f"3 {p}mol").value, 3.0 * fac)
    with pytest.raises(UnitError):
        parse_quantity("3 cmol")

    assert math.isclose(parse_quantity("1 lbf").value, 0.45359237 * 9.80665)
    assert math.isclose(parse_quantity("1 kip").value, 1000.0 * 0.45359237 * 9.80665)
    assert math.isclose(parse_quantity("1 ksi").value, 1000.0 * parse_quantity("1 psi").value)
    assert parse_quantity("1 hp").value == 745.6998715822702
    assert math.isclose(parse_quantity("2 kWh").value, 7.2e6)
    assert math.isclose(parse_quantity("2 MWh").value, 7.2e9)
    assert math.isclose(parse_quantity("2 GWh").value, 7.2e12)
    assert math.isclose(parse_quantity("2000 mAh").value, 7200.0)
    assert math.isclose(parse_quantity("1 cal").value, 4.184)
    assert math.isclose(parse_quantity("1 kcal").value, 4184.0)
    assert parse_quantity("1 day").value == 86400.0
    assert parse_quantity("1 yd").value == 0.9144
    assert parse_quantity("1 gal").value == 3.785411784e-3
    assert parse_quantity("1 tonne").value == 1000.0
    assert math.isclose(parse_quantity("1 rev").value, 2.0 * math.pi)
    assert parse_quantity("5 S").dim == "conductance"
    assert parse_quantity("5 s").dim == "time"
    assert parse_quantity("5 Wb").dim == "magnetic_flux"
    assert math.isclose(parse_quantity("760 Torr").value, 101325.0)
    assert math.isclose(parse_quantity("2 l").value, 2e-3)
    assert math.isclose(parse_quantity("500 ml").value, 5e-4)
    assert math.isclose(parse_quantity("50 uL").value, 5e-8)
    assert math.isclose(parse_quantity("50 \u00b5L").value, 5e-8)
    assert math.isclose(parse_quantity("50 \u03bcL").value, 5e-8)
    with pytest.raises(UnitError):
        parse_quantity("5 kl")

    # Aliases and torque vs energy
    for u, fac in [("Nm", 1.0), ("kNm", 1e3), ("MNm", 1e6), ("Nmm", 1e-3), ("N*m", 1.0), ("kN*m", 1e3), ("lbf*ft", 0.45359237 * 9.80665 * 0.3048)]:
        q = parse_quantity(f"5 {u}")
        assert q.dim == "torque"
        assert math.isclose(q.factor, fac)
    assert parse_quantity("5 J").dim == "energy"
    assert parse_quantity("5 lbs").dim == "mass"
    assert parse_quantity("5 sec").dim == "time"
    assert parse_quantity("2 hr").value == 7200.0
    assert parse_quantity("10 ohms").dim == "resistance"

    # Volume flow and angular velocity vs frequency
    assert parse_quantity("60 L/min").dim == "volume_flow"
    assert parse_quantity("1 m^3/s").dim == "volume_flow"
    assert math.isclose(parse_quantity("60 L/min").value, 1e-3)
    assert parse_quantity("10 rad/s").dim == "angular_velocity"
    assert parse_quantity("10 rev/min").dim == "angular_velocity"

    # Offset units in compounds
    q_cp = parse_quantity("4184 J/(kg*degC)")
    assert q_cp.offset == 0.0
    assert q_cp.factor == 1.0 and q_cp.offset == 0.0 and q_cp.value == 4184.0
    q_inv_f = parse_quantity("1 1/degF")
    assert q_inv_f.offset == 0.0
    assert math.isclose(q_inv_f.factor, 1.8)
    assert parse_quantity("100 J/(kg*F)").farads_in_compound is True

    for bad_gauge in ("2 barg/s", "10 psig*m", "5 kPag/m", "1 MPag/s"):
        with pytest.raises(UnitError):
            parse_quantity(bad_gauge)

    # Ambiguous division-then-multiply
    for ambig in ("10 J/kg*K", "10 W/m^2 K", "10 W/m²·K"):
        with pytest.raises(UnitError, match="ambiguous"):
            parse_quantity(ambig)

    # Power limits and overflow/underflow
    for bad_pow in ("10 m^0", "10 m^13", "10 m^-13", "10 m0", "10 m13", "10 peV^12", "10 peV^-12"):
        with pytest.raises(UnitError):
            parse_quantity(bad_pow)

    # Helpful unknown unit messages
    with pytest.raises(UnitError, match="did you mean 'kN'"):
        parse_quantity("10 KN")
    with pytest.raises(UnitError, match="mol/L"):
        parse_quantity("2 M")

    # Student scientific notation and comma rejection
    q1 = parse_quantity("1.2x10^-3 m")
    assert q1.number_text == "1.2e-3"
    assert math.isclose(q1.value, 1.2e-3)
    q2 = parse_quantity("1.2\u00d710^3")
    assert q2.number_text == "1.2e3"
    assert q2.value == 1200.0
    q3 = parse_quantity("1.2*10^3Pa")
    assert q3.number_text == "1.2e3"
    assert q3.unit == "Pa"
    q4 = parse_quantity("1.2\u00d710\u207b\u00b3")
    assert q4.number_text == "1.2e-3"
    assert math.isclose(q4.value, 1.2e-3)

    with pytest.raises(UnitError, match="without commas"):
        parse_quantity("34,900")
    with pytest.raises(UnitError, match="without commas"):
        parse_quantity("34,900 kg")

    # Power slips attached to Quantity
    q_cm2 = parse_quantity("500 cm^2")
    assert len(q_cm2.power_slips) == 1
    assert q_cm2.power_slips[0].wrong_factor == 0.01
    assert q_cm2.power_slips[0].wrong_ratio == "100"
    assert q_cm2.power_slips[0].right_ratio == "10,000"
    assert parse_quantity("10 kg/m^3").power_slips == ()
