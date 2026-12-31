"""Tests for slipfind.slips covering every slip kind and regressions."""

import math
import pytest

from slipfind.expr import parse_expr
from slipfind.slips import Problem, evaluate_problem, slips
from slipfind.units import parse_quantity


def _eval_slips(
    formula: str,
    raw_inputs: dict[str, str],
    out_unit: str | None = None,
    out_factor: float = 1.0,
    out_offset: float = 0.0,
    out_dim: str | None = None,
) -> list[tuple[int, str, float]]:
    tree = parse_expr(formula)
    inputs = {k: parse_quantity(v) for k, v in raw_inputs.items()}
    p = Problem(
        tree=tree,
        inputs=inputs,
        out_unit=out_unit,
        out_factor=out_factor,
        out_offset=out_offset,
        out_dim=out_dim,
    )
    out: list[tuple[int, str, float]] = []
    for s in slips(p):
        try:
            out.append((s.tier, s.label, evaluate_problem(s.problem)))
        except Exception:
            continue
    return out


# Table-driven test: one entry per slip kind with independently computed value and unique label fragment.
_SLIP_CASES: list[tuple[str, dict[str, str], float, str, int, str | None]] = [
    # Tier 1
    ("A*cos(w*t)*sin(theta)", {"A": "2", "w": "3", "t": "0.5", "theta": "30deg"}, 2.0 * math.cos(1.5) * math.sin(30.0), "calculator was in radian mode", 1, None),
    ("A*cos(w*t)*sin(theta)", {"A": "2", "w": "3", "t": "0.5", "theta": "30deg"}, 2.0 * math.cos(1.5 * math.pi / 180.0) * math.sin(math.pi / 6.0), "calculator was in degree mode", 1, None),
    ("r*theta", {"r": "2m", "theta": "30deg"}, 60.0, "used degrees where radians are needed", 1, None),
    ("n*R*T/V", {"n": "1", "R": "8.314", "T": "25degC", "V": "0.01"}, 8.314 * 25.0 / 0.01, "T: left in degC, not converted to K", 1, None),
    ("T + 1", {"T": "77degF"}, 26.0, "T: converted to degC instead of K", 1, None),
    ("p*V/(R*T)", {"p": "2barg", "V": "0.01m^3", "R": "8.314", "T": "300K"}, 200000.0 * 0.01 / (8.314 * 300.0), "p: used gauge pressure, not absolute", 1, None),
    ("m*g*L*sin(theta)", {"m": "500g", "g": "9.81", "L": "20cm", "theta": "30deg"}, 500.0 * 9.81 * 20.0 * 0.5, "no unit conversions at all", 1, None),
    ("pi*d^2/4*v", {"d": "50mm", "v": "2m/s"}, math.pi * (0.025 ** 2) / 4.0 * 2.0, "used the radius where the diameter belongs (halved)", 1, None),
    ("pi*r^2*v", {"r": "50mm", "v": "2m/s"}, math.pi * (0.1 ** 2) * 2.0, "used the diameter where the radius belongs (doubled)", 1, None),
    ("a/(b*c)", {"a": "12", "b": "2", "c": "3"}, 12.0 / 2.0 * 3.0, "typed a/b*c instead of a/(b*c)", 1, None),
    ("V/(R1*C+R2)", {"V": "12.3", "R1": "4.1", "C": "3.3", "R2": "2.7"}, 12.3 / 4.1 * 3.3 + 2.7, "typed V/R1*C+R2 instead of V/(R1*C+R2)", 1, None),
    ("(a+b)*c", {"a": "2", "b": "3", "c": "4"}, 2.0 + 3.0 * 4.0, "typed a+b*c instead of (a+b)*c", 1, None),
    ("(a+b)/c", {"a": "2", "b": "4", "c": "2"}, 2.0 + 4.0 / 2.0, "typed a+b/c instead of (a+b)/c", 1, None),
    ("x^(a/b)", {"x": "4", "a": "3", "b": "2"}, (4.0 ** 3.0) / 2.0, "typed x^a/b instead of x^(a/b)", 1, None),
    ("(a*b)^n", {"a": "2", "b": "3", "n": "2"}, 2.0 * (3.0 ** 2.0), "typed a*b^n instead of (a*b)^n", 1, None),
    ("(a/b)^2", {"a": "3.7", "b": "2.3"}, 3.7 / (2.3 ** 2), "typed a/b^2 instead of (a/b)^2", 1, None),
    ("(-a)^2", {"a": "3"}, -(3.0 ** 2.0), "typed -a^2 instead of (-a)^2", 1, None),
    ("0.5*m*v^2", {"m": "3kg", "v": "4m/s"}, 0.5 * 3.0 * 4.0, "dropped power in v^2 (used v)", 1, None),
    ("sqrt(a)+b", {"a": "9", "b": "1"}, 9.0 + 1.0, "forgot sqrt in sqrt(a)", 1, None),
    ("1/(1/R1+1/R2)", {"R1": "100ohm", "R2": "220ohm"}, 1.0 / 100.0 + 1.0 / 220.0, "forgot the final reciprocal", 1, None),
    # Tier 2
    ("a+b", {"a": "7", "b": "3"}, 4.0, "used a-b instead of a+b", 2, None),
    ("-a+b", {"a": "7", "b": "3"}, 10.0, "dropped minus sign in -a", 2, None),
    ("a*sin(x)", {"a": "2", "x": "1.1"}, 2.0 * math.cos(1.1), "used cos instead of sin", 2, None),
    ("a*tan(x)", {"a": "2", "x": "0.7"}, 2.0 / math.tan(0.7), "inverted tan in tan(x)", 2, None),
    ("a*ln(x)", {"a": "2", "x": "5"}, 2.0 * math.log10(5.0), "used log10 instead of ln", 2, None),
    ("m*v^2", {"m": "3", "v": "5"}, 3.0 * (2.0 * 5.0), "computed 2*v instead of v^2", 2, None),
    ("4/3*pi*r^3", {"r": "1.7"}, (1.0 / 3.0) * math.pi * (1.7 ** 3), "dropped factor 4 in 4/3", 2, None),
    ("pi*d^2/4*v", {"d": "0.5", "v": "2"}, math.pi * (0.5 ** 2) * 2.0, "dropped divisor 4 in pi*d^2/4", 2, None),
    ("a/b", {"a": "10", "b": "2"}, 20.0, "multiplied instead of divided in a/b", 2, None),
    ("a*b", {"a": "10", "b": "4"}, 2.5, "divided instead of multiplied in a*b", 2, None),
    ("a/b+c", {"a": "2", "b": "5", "c": "1"}, 5.0 / 2.0 + 1.0, "flipped fraction a/b upside down", 2, None),
    ("2*a1+5*a2", {"a1": "3", "a2": "11"}, 2.0 * 11.0 + 5.0 * 3.0, "swapped a1 and a2", 2, None),
    ("m*g", {"m": "2", "g": "9.80665"}, 2.0 * 9.81, "used g = 9.81", 2, None),
    ("2*pi*r", {"r": "10"}, 2.0 * 3.14 * 10.0, "used pi = 3.14", 2, None),
    ("sqrt(a)*sqrt(b)", {"a": "2", "b": "3"}, 1.41 * 1.73, "rounded every intermediate result to 3 sig figs", 2, None),
    ("sqrt(a)+b", {"a": "2", "b": "1"}, 1.4 + 1.0, "rounded sqrt(a) to 2 sig figs", 2, None),
    ("a*b", {"a": "3", "b": "4"}, -12.0, "wrong sign on the answer", 2, None),
    ("a*b", {"a": "3", "b": "4"}, 12.0 * 3600.0, "answer off by a factor of 3600", 2, None),
    # Tier 3
    ("a*b", {"a": "3", "b": "4"}, 120.0, "answer off by a factor of 10", 3, None),
    ("n*R*T/V", {"n": "1.3", "R": "8.314", "T": "300K", "V": "0.024"}, 1.3 * 8.314 * 300.0, "dropped divisor V", 3, None),
    ("a*b+c", {"a": "3", "b": "4", "c": "5"}, 3.0 + 5.0, "dropped factor b in a*b", 3, None),
    ("a+b", {"a": "3", "b": "5"}, 3.0, "dropped term b in a+b", 3, None),
    ("a*b", {"a": "23", "b": "4"}, 32.0 * 4.0, "transposed digits (23 entered as 32)", 3, None),
    ("a*b", {"a": "23", "b": "4"}, 2.3 * 4.0, "decimal point one place off (23 as 2.3)", 3, None),
]


@pytest.mark.parametrize(
    "formula,raw_inputs,expected_val,label_frag,expected_tier,out_unit",
    _SLIP_CASES,
)
def test_every_slip_kind_table(
    formula: str,
    raw_inputs: dict[str, str],
    expected_val: float,
    label_frag: str,
    expected_tier: int,
    out_unit: str | None,
) -> None:
    res = _eval_slips(formula, raw_inputs, out_unit=out_unit)
    matches = [
        (tier, lbl, val)
        for tier, lbl, val in res
        if label_frag in lbl and math.isclose(val, expected_val, rel_tol=1e-9)
    ]
    assert matches, f"No slip matching {label_frag!r} -> {expected_val} for {formula}"
    assert any(tier == expected_tier for tier, _, _ in matches)


def test_swap_exchanges_whole_quantity_and_unicode_stems() -> None:
    # Finding 6: swapping R1 and R2 does not leave R1's old raw/unit on R2's value
    res = _eval_slips("V*R1/(R1+2*R2)", {"V": "5.3", "R1": "12ohm", "R2": "34ohm"})
    assert not any(
        "swapped" in lbl and "not converted" in lbl for _, lbl, _ in res
    )
    assert any(
        "swapped R1 and R2" in lbl and math.isclose(val, 5.3 * 34.0 / (34.0 + 24.0))
        for _, lbl, val in res
    )

    # Finding 12: Greek letter stems like θ1 and θ2 are swappable
    greek_res = _eval_slips("2*θ1 + θ2", {"θ1": "10", "θ2": "25"})
    assert any(
        "swapped θ1 and θ2" in lbl and math.isclose(val, 60.0)
        for _, lbl, val in greek_res
    )


def test_offset_slips_with_offset_out_unit() -> None:
    # Finding 2: gauge pressure with --got 3.0barg
    g = parse_quantity("3.0barg")
    res_g = _eval_slips(
        "p1*V1/V2",
        {"p1": "2barg", "V1": "3", "V2": "2"},
        out_unit=g.unit,
        out_factor=g.factor,
        out_offset=g.offset,
        out_dim=g.dim,
    )
    assert any(
        "used gauge pressure, not absolute" in lbl
        and math.isclose(val, g.value, rel_tol=1e-9)
        for _, lbl, val in res_g
    )

    # Finding 2: Celsius left unconverted with --got 39.3degC
    c = parse_quantity("39.3degC")
    res_c = _eval_slips(
        "T1*V2/V1",
        {"T1": "25degC", "V2": "3.3", "V1": "2.1"},
        out_unit=c.unit,
        out_factor=c.factor,
        out_offset=c.offset,
        out_dim=c.dim,
    )
    expected_si = (25.0 * 3.3 / 2.1) + 273.15
    assert any(
        "T1: left in degC, not converted to K" in lbl
        and math.isclose(val, expected_si, rel_tol=1e-9)
        for _, lbl, val in res_c
    )

    # Finding 2: wrong sign acts on displayed temperature (-5degC -> +5degC)
    s = parse_quantity("5degC")
    res_s = _eval_slips(
        "T",
        {"T": "-5degC"},
        out_unit=s.unit,
        out_factor=s.factor,
        out_offset=s.offset,
        out_dim=s.dim,
    )
    assert any(
        "wrong sign on the answer" in lbl and math.isclose(val, s.value, rel_tol=1e-9)
        for _, lbl, val in res_s
    )


def test_halved_doubled_only_for_length_or_radius_names() -> None:
    res = _eval_slips("m*g*d", {"m": "2.5kg", "g": "9.81", "d": "50mm"})
    assert any("d:" in lbl and "halved" in lbl for _, lbl, _ in res)
    assert not any(
        lbl.startswith("m:") and ("halved" in lbl or "doubled" in lbl)
        for _, lbl, _ in res
    )
    assert not any(
        lbl.startswith("g:") and ("halved" in lbl or "doubled" in lbl)
        for _, lbl, _ in res
    )


def test_power_slips_input_answer_and_pair_guard() -> None:
    # Input power slip: cm^2 converted with 100 instead of 10,000
    res_in = _eval_slips("F/A", {"F": "100N", "A": "50cm^2"})
    assert any(
        tier == 1
        and "A: converted cm^2 with 100 instead of 10,000" in lbl
        and math.isclose(val, 200.0, rel_tol=1e-9)
        for tier, lbl, val in res_in
    )

    # Non-decimal unit: ft^2 converted with 0.3048 instead of 0.3048^2
    res_ft = _eval_slips("F/A", {"F": "100N", "A": "2ft^2"})
    assert any(
        tier == 1
        and "A: converted ft^2 with 0.3048 instead of 0.3048^2" in lbl
        and math.isclose(val, 100.0 / (2.0 * 0.3048), rel_tol=1e-9)
        for tier, lbl, val in res_ft
    )

    # Compound unit: g/cm^3 -> rho: converted cm^3 with 100 instead of 1,000,000 (Tier 1)
    # and 10,000 instead of 1,000,000 (Tier 2)
    res_rho = _eval_slips("rho*V", {"rho": "1.2g/cm^3", "V": "2m^3"})
    assert any(
        tier == 1
        and "rho: converted cm^3 with 100 instead of 1,000,000" in lbl
        and math.isclose(val, 0.24, rel_tol=1e-9)
        for tier, lbl, val in res_rho
    )
    assert any(
        tier == 2
        and "rho: converted cm^3 with 10,000 instead of 1,000,000" in lbl
        and math.isclose(val, 24.0, rel_tol=1e-9)
        for tier, lbl, val in res_rho
    )

    # Answer power slip on --got cm^2
    got = parse_quantity("5cm^2")
    p = Problem(
        tree=parse_expr("a*b"),
        inputs={"a": parse_quantity("0.5m"), "b": parse_quantity("0.1m")},
        out_unit=got.unit,
        out_factor=got.factor,
        out_offset=got.offset,
        out_dim=got.dim,
        out_power_slips=got.power_slips,
    )
    ans_slips = [(s.tier, s.label, evaluate_problem(s.problem)) for s in slips(p)]
    assert any(
        tier == 1
        and lbl == "answer: converted to cm^2 with 100 instead of 10,000"
        and math.isclose(val, got.value, rel_tol=1e-9)
        for tier, lbl, val in ans_slips
    )

    # Once an input is left unconverted, pair search must not offer power slips on it.
    p_a = Problem(tree=parse_expr("F/A"), inputs={"F": parse_quantity("100N"), "A": parse_quantity("50cm^2")})
    left_a = [s for s in slips(p_a) if s.label == "A: left in cm^2, not converted"][0]
    assert not any("converted cm^2" in s2.label for s2 in slips(left_a.problem))
