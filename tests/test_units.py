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
