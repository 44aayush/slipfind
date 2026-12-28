"""End-to-end CLI, acceptance tests, and regression tests."""

import re
import math
import time
import pytest

from slipfind.cli import main
import slipfind.search as search_mod


def _run(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_acceptance_01_radian_mode(capsys) -> None:
    code, out, err = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "-24.2"],
    )
    assert code == 0
    assert err == ""
    assert "Formula gives  12.2625" in out
    assert "You got        -24.2" in out
    assert "1. calculator was in radian mode" in out


def test_acceptance_02_diameter_doubled(capsys) -> None:
    expected = math.pi * (0.1 ** 2) / 4.0 * 2.0
    got_str = f"{expected:.6g}"
    code, out, _ = _run(
        capsys,
        ["pi*d^2/4*v", "d=50mm", "v=2m/s", "--got", got_str],
    )
    assert code == 0
    first_match_line = [ln for ln in out.splitlines() if ln.strip().startswith("1.")][0]
    assert "d: doubled" in first_match_line
    assert f"({expected:.6g})" in first_match_line


def test_acceptance_03_celsius_not_kelvin(capsys) -> None:
    wrong = 1.0 * 8.314 * 25.0 / 0.01
    code, out, _ = _run(
        capsys,
        ["n*R*T/V", "n=1", "R=8.314", "T=25degC", "V=0.01", "--got", f"{wrong:.6g}"],
    )
    assert code == 0
    assert "T: left in degC, not converted to K" in out


def test_acceptance_04_forgot_final_reciprocal(capsys) -> None:
    code, out, _ = _run(
        capsys,
        ["1/(1/R1+1/R2)", "R1=100ohm", "R2=220ohm", "--got", "0.0145"],
    )
    assert code == 0
    assert "forgot the final reciprocal" in out
    assert "same number:" in out


def test_acceptance_05_brackets_lost(capsys) -> None:
    code, out, _ = _run(
        capsys,
        ["V/(R1+R2)", "V=12", "R1=4", "R2=2", "--got", "5.00"],
    )
    assert code == 0
    assert "You got        5.00" in out
    assert "V/R1+R2" in out


def test_acceptance_06_degree_mode(capsys) -> None:
    wrong = 5.0 * math.sin((2.0 * math.pi * 50.0 * 0.005) * math.pi / 180.0)
    code, out, _ = _run(
        capsys,
        ["A*sin(2*pi*f*t)", "A=5", "f=50Hz", "t=0.005s", "--got", f"{wrong:.6g}"],
    )
    assert code == 0
    assert "calculator was in degree mode" in out


def test_acceptance_07_kinetic_energy_square_and_half(capsys) -> None:
    m, v = 3.0, 4.0
    no_square = 0.5 * m * v
    code1, out1, _ = _run(
        capsys,
        ["0.5*m*v^2", "m=3kg", "v=4m/s", "--got", f"{no_square:.6g}"],
    )
    assert code1 == 0
    assert "dropped power in v^2 (used v)" in out1

    no_half = m * (v ** 2)
    code2, out2, _ = _run(
        capsys,
        ["0.5*m*v^2", "m=3kg", "v=4m/s", "--got", f"{no_half:.6g}"],
    )
    assert code2 == 0
    assert "dropped factor 0.5" in out2


def test_acceptance_08_gauge_pressure_as_bar(capsys) -> None:
    wrong = 200000.0 * 0.01 / (8.314 * 300.0)
    code, out, _ = _run(
        capsys,
        ["p*V/(R*T)", "p=2barg", "V=0.01m^3", "R=8.314", "T=300K", "--got", f"{wrong:.6g}"],
    )
    assert code == 0
    assert "used gauge pressure, not absolute" in out


def test_acceptance_09_correct_answer_rounded(capsys) -> None:
    code, out, _ = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "12.26"],
    )
    assert code == 0
    assert "Your number matches the formula." in out


def test_acceptance_10_unrelated_number(capsys) -> None:
    code, out, _ = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "7.12345"],
    )
    assert code == 1
    assert "No single slip gives your number." in out


def test_acceptance_11_pair_found_with_6_digits(capsys) -> None:
    wrong = math.pi * (0.025 ** 2) / 4.0 * math.sin(30.0)
    got_str = f"{wrong:.6g}"
    code, out, _ = _run(
        capsys,
        ["pi*d^2/4*sin(theta)", "d=50mm", "theta=30deg", "--got", got_str],
    )
    assert code == 0
    assert "No single slip gives your number." in out
    assert "calculator was in radian mode" in out
    assert "halved" in out


def test_acceptance_12_lambda_unicode_and_rejected_syntax(capsys) -> None:
    val = (3.0 ** 2) + (2.0 ** 3)
    code, out, _ = _run(
        capsys,
        ["lambda\u00b2 + x**3", "lambda=3", "x=2", "--got", f"{val:g}"],
    )
    assert code == 0
    assert "Your number matches the formula." in out

    for bad in ("__import__('os')", "a.b", "(1).__class__", "0x10", "a # b"):
        code_bad, _, err_bad = _run(capsys, [bad, "--got", "1"])
        assert code_bad == 2
        assert err_bad.startswith("slipfind:")
        assert "Traceback" not in err_bad


def test_acceptance_13_overflow_exits_2_quickly(capsys) -> None:
    t0 = time.monotonic()
    code, _, err = _run(capsys, ["9^9^9^9", "--got", "1"])
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0
    assert code == 2
    assert "the formula has no finite value with these inputs" in err


def test_acceptance_14_low_digit_luck_larger_than_5_digits(capsys) -> None:
    _, out_low, _ = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "-24"],
    )
    _, out_high, _ = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "-24.231"],
    )
    assert "less than 0.01" in out_high
    assert "less than 0.01" not in out_low


def test_regressions_findings_1_to_13(capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    # Finding 1: mixed degree and radian angles in radian and degree modes
    c1, o1, _ = _run(
        capsys,
        ["A*cos(w*t)*sin(theta)", "A=2", "w=3", "t=0.5", "theta=30deg", "--got", "-0.139781"],
    )
    assert c1 == 0 and "calculator was in radian mode" in o1

    c1d, o1d, _ = _run(
        capsys,
        ["A*cos(w*t)*sin(theta)", "A=2", "w=3", "t=0.5", "theta=30deg", "--got", "0.999657"],
    )
    assert c1d == 0 and "calculator was in degree mode" in o1d

    # Finding 2: offset units in --got
    c2a, o2a, _ = _run(capsys, ["p1*V1/V2", "p1=2barg", "V1=3", "V2=2", "--got", "3.0barg"])
    assert c2a == 0 and "used gauge pressure, not absolute" in o2a
    assert "You got        3.0 barg" in o2a

    c2b, o2b, _ = _run(capsys, ["T1*V2/V1", "T1=25degC", "V2=3.3", "V1=2.1", "--got", "39.3degC"])
    assert c2b == 0 and "T1: left in degC, not converted to K" in o2b

    c2c, o2c, _ = _run(capsys, ["T", "T=-5degC", "--got", "5degC"])
    assert c2c == 0 and "wrong sign on the answer" in o2c

    # Finding 3: F warning for farads
    c3, o3, _ = _run(capsys, ["n*R*T/p", "n=1.3", "R=8.314", "T=77F", "p=100kPa", "--got", "0.0083"])
    assert c3 == 0 and "read 77F as farads; write 77degF" in o3

    # Finding 4: high-luck warning and --got 0 message
    c4a, o4a, _ = _run(capsys, ["m*v", "m=2kg", "v=3m/s", "--got", "0.1"])
    assert c4a == 0
    assert "less than 0.01" not in o4a
    assert "That is high: treat these as hints, and give more digits if you have them." in o4a

    c4b, o4b, _ = _run(capsys, ["a*b", "a=1", "b=2", "--got", "0"])
    assert c4b == 0
    assert "Too few digits to judge luck: treat these as hints." in o4b

    # Finding 5: no unit conversions excludes degree-in-trig
    c5, o5, _ = _run(capsys, ["m*g*L*sin(theta)", "m=500g", "g=9.81", "L=20cm", "theta=30deg", "--got", "49050"])
    assert c5 == 0 and "1. no unit conversions at all" in o5

    # Finding 6: swap does not create bogus unconverted ohm slip
    c6, o6, _ = _run(capsys, ["V*R1/(R1+2*R2)", "V=5.3", "R1=12ohm", "R2=34ohm", "--got", "1.766667"])
    assert c6 == 1

    # Finding 7: 5 newly added common slips
    assert _run(capsys, ["n*R*T/V", "n=1.3", "R=8.314", "T=300K", "V=0.024", "--got", "3242.46"])[0] == 0
    assert _run(capsys, ["V/(R1*C+R2)", "V=12.3", "R1=4.1", "C=3.3", "R2=2.7", "--got", "12.6"])[0] == 0
    assert _run(capsys, ["(a/b)^2", "a=3.7", "b=2.3", "--got", "0.699433"])[0] == 0
    assert _run(capsys, ["4/3*pi*r^3", "r=1.7", "--got", "5.14488"])[0] == 0
    assert _run(capsys, ["sqrt(a)*sqrt(b)", "a=2", "b=3", "--got", "2.4393"])[0] == 0

    # Finding 9: 0e400, 0.001e310, 1e-30/1e300, deep AST exit cleanly with no traceback
    for bad_args in (
        ["a+b", "a=1", "b=2", "--got", "0e400"],
        ["+".join(["x"] * 120), "x=1.7", "--got", "3.2112"],
        ["1" + "-" * 300 + "x", "x=1", "--got", "2"],
    ):
        cb, _, eb = _run(capsys, bad_args)
        assert cb == 2 and eb.startswith("slipfind:") and "Traceback" not in eb

    # 0.001e310 is a finite number (1e307), so it is searched normally.
    c9a, _, e9a = _run(capsys, ["a+b", "a=1", "b=2", "--got", "0.001e310"])
    assert c9a == 1 and e9a == ""

    c9b, _, e9b = _run(capsys, ["a*b", "a=1e-30", "b=2", "--got", "1e300"])
    assert c9b == 1 and e9b == ""

    # Finding 10: pair search stopped early message
    monkeypatch.setattr(search_mod, "MAX_PAIR_EVALS", 5)
    c10, o10, _ = _run(capsys, ["pi*d^2/4*sin(theta)", "d=50mm", "theta=30deg", "--got", "0.1234567"])
    assert c10 == 1 and "Pair search stopped early." in o10

    # Finding 11: full literal precision in rendered label
    c11, o11, _ = _run(capsys, ["F/(96485.3329*n)", "F=5", "n=3", "--got", "0.00015546404"])
    assert c11 == 0 and "96485.3329" in o11

    # Finding 12: NFKC normalization for micro sign
    c12, o12, _ = _run(capsys, ["\u00b5*N", "\u00b5=0.3", "N=10", "--got", "3"])
    assert c12 == 0 and "Your number matches the formula." in o12

    # Finding 13: inverse trig in degrees without unit prints note and exits 0
    c13, o13, _ = _run(capsys, ["asin(n1*sin(t1)/n2)", "n1=1.0", "n2=1.5", "t1=30deg", "--got", "19.47"])
    assert c13 == 0 and "the formula's answer in degrees; the formula itself gives radians" in o13
    assert "slip" not in o13

    c13_no, o13_no, _ = _run(capsys, ["asin(0.5)", "--got", "10"])
    assert "answer in degrees" not in o13_no


def test_cli_top5_all_offset_units_and_errors(capsys) -> None:
    # Top 5 limit vs --all
    # a*b with a=10, b=10 -> many slips or use a formula with >5 matches on wide tolerance
    code_5, out_5, _ = _run(capsys, ["a*b", "a=1", "b=2", "--got", "0"])
    assert code_5 == 0
    numbered_5 = re.findall(r"^  \d+\. ", out_5, flags=re.M)
    assert len(numbered_5) == 5
    assert "pass --all to show all" in out_5

    code_all, out_all, _ = _run(capsys, ["a*b", "a=1", "b=2", "--got", "0", "--all"])
    assert code_all == 0
    numbered_all = re.findall(r"^  \d+\. ", out_all, flags=re.M)
    assert len(numbered_all) > 5

    # Offset unit printed with offset properly applied (Formula gives != You got)
    code_c, out_c, _ = _run(capsys, ["T1 + 10", "T1=15degC", "--got", "61degC"])
    assert code_c == 0
    assert "Formula gives  25 degC" in out_c
    assert "You got        61 degC" in out_c

    # Negative --got with unit without '='
    code_kn, out_kn, _ = _run(
        capsys,
        ["m*g*sin(theta)", "m=2500kg", "g=9.81", "theta=30deg", "--got", "-24.2kN"],
    )
    assert code_kn == 0
    assert "Formula gives  12.2625 kN" in out_kn
    assert "You got        -24.2 kN" in out_kn

    # Coulombs note
    code_q, out_q, _ = _run(capsys, ["Q/t", "Q=25C", "t=5s", "--got", "5"])
    assert code_q == 0 and "read 25C as coulombs; write 25degC for Celsius" in out_q

    # --version
    code_v, out_v, _ = _run(capsys, ["--version"])
    assert code_v == 0 and "0.1.0" in out_v

    # Missing, extra, duplicate inputs
    code_m, _, err_m = _run(capsys, ["a+b+c", "a=1", "--got", "2"])
    assert code_m == 2 and "b" in err_m and "c" in err_m

    code_e, _, err_e = _run(capsys, ["a+b", "a=1", "b=2", "z=3", "--got", "3"])
    assert code_e == 2 and "z" in err_e

    code_d, _, err_d = _run(capsys, ["a+b", "a=1", "a=2", "b=3", "--got", "4"])
    assert code_d == 2 and "duplicate" in err_d.lower()


# Each case: formula, inputs, --got, text that must appear, exit code.
_VARIANTS = [
    ("p1*V1/V2", "p1=2barg V1=3 V2=2", "3.0barg", "1. p1: used gauge pressure", 0),
    ("p1*V1/V2", "p1=2barg V1=3 V2=2", "290kPag", "No single slip", 1),
    # Offsets are dropped from the answer only if it is the same kind of quantity.
    ("p*V/(n*R)", "p=2barg V=0.0123 n=1.02 R=8.314", "16.9348degC", "1. p: used gauge pressure", 0),
    ("n*R*T/V", "n=1.3 R=8.314 T=85degC V=0.00214", "3.27973barg", "1. T: left in degC", 0),
    ("p1*T2/T1", "p1=2.1barg T1=25degC T2=80degC", "42.9645barg", "1. T1: left in degC", 0),
    ("T1*V2/V1", "T1=77degF V2=3.3 V1=2.1", "121degF", "1. T1: left in degF", 0),
    ("T1*V2/V1", "T1=77degF V2=3.3 V1=2.1", "217.8degF", "No single slip", 1),
    ("p1*T2/T1", "p1=2.3barg T1=27degC T2=94degC", "31.28barg", "p1: used gauge pressure, not absolute; T1: left in degC", 0),
    ("T1*V2/V1", "T1=77degF V2=3.3 V1=2.1", "102.7degF", "1. T1: converted to degC instead of K", 0),
    ("T1*V2/V1", "T1=77degF V2=3.3 V1=2.1", "70.71degF", "No single slip", 1),
    # An angle used both inside and outside a sine.
    ("r^2/2*(theta-sin(theta))", "r=2 theta=60deg", "118.268", "1. theta: used degrees where", 0),
    ("r^2/2*(theta-sin(theta))", "r=20cm theta=60deg", "11826.8", "1. no unit conversions at all", 0),
    # Not angles, so not "the answer in degrees".
    ("2*r*acos(1-h/r)", "r=0.5 h=0.2", "53.13", "1. calculator was in degree mode", 0),
    # Degree mode is right for atan(...) when the answer is wanted in degrees.
    ("atan(m*cos(asin(x)))", "m=1.3 x=0.6", "46.1233deg", "matches the formula", 0),
    ("atan(m*cos(asin(x)))", "m=1.3 x=0.6", "0.8050deg", "1. calculator was in radian mode", 0),
]


@pytest.mark.parametrize("formula,inputs,got,text,exit_code", _VARIANTS)
def test_mixed_quantity_and_angle_variants(
    capsys, formula: str, inputs: str, got: str, text: str, exit_code: int
) -> None:
    code, out, _ = _run(capsys, [formula, *inputs.split(), "--got", got])
    assert text in out
    assert code == exit_code


def test_no_false_degree_mode_for_nested_inverse_trig(capsys) -> None:
    _, out, _ = _run(capsys, ["atan(m*cos(asin(x)))", "m=1.3", "x=0.6", "--got", "52.4297deg"])
    assert "degree mode" not in out
    _, out, _ = _run(capsys, ["cos(asin(x))", "x=0.5", "--got", "49.62"])
    assert "answer in degrees" not in out
