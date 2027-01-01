"""Tests for new features: compound units, power slips, trailing zeros, encoding, formulas, and api."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys

import pytest

from slipfind.api import InputError, inspect_formula, solve, solve_json
from slipfind.cli import main
from slipfind.expr import FormulaError, parse_formula
from slipfind.units import UnitError, parse_quantity
from slipfind.worked import symbolic_tree


def _run(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_five_compound_unit_examples_cli(capsys) -> None:
    # 1. Beam deflection: F*L^3/(3*E*I) with I in mm^4 and E in GPa
    # F=10kN, L=2m, E=200GPa, I=5e7 mm^4 -> 2.66667 mm
    code, out, err = _run(
        capsys,
        ["F*L^3/(3*E*I)", "F=10kN", "L=2m", "E=200GPa", "I=50000000mm^4", "--got", "2.66667mm"],
    )
    assert code == 0 and err == ""
    assert "Your number matches the formula." in out

    # Beam deflection with I converted with 1000 instead of 10^12
    code_s, out_s, _ = _run(
        capsys,
        ["F*L^3/(3*E*I)", "F=10kN", "L=2m", "E=200GPa", "I=50000000mm^4", "--got", "2.66667e-12"],
    )
    assert code_s == 0
    assert "I: converted mm^4 with 1,000 instead of 1,000,000,000,000" in out_s

    # 2. Bending moment in kN*m
    code_bm, out_bm, _ = _run(
        capsys,
        ["M/L", "M=12kN*m", "L=3m", "--got", "4N"],
    )
    assert code_bm == 0
    assert "M: left in kN*m, not converted" in out_bm

    # 3. Heat flux in W/m^2
    code_hf, out_hf, _ = _run(
        capsys,
        ["q*A", "q=500W/m^2", "A=200cm^2", "--got", "1000W"],
    )
    assert code_hf == 0
    assert "A: converted cm^2 with 100 instead of 10,000" in out_hf

    # 4. Flow rate in L/min
    code_fr, out_fr, _ = _run(
        capsys,
        ["Q/A", "Q=60L/min", "A=0.005m^2", "--got", "12000m/s"],
    )
    assert code_fr == 0
    assert "Q: left in L/min, not converted" in out_fr

    # 5. Moles in mol / mmol
    code_mol, out_mol, _ = _run(
        capsys,
        ["n*R*T/V", "n=500mmol", "R=8.314", "T=300K", "V=0.01m^3", "--got", "124.71MPa"],
    )
    assert code_mol == 0
    assert "n: left in mmol, not converted" in out_mol


def test_cm2_power_slip_input_and_answer_cli(capsys) -> None:
    # Input cm^2 converted with 100 instead of 10,000
    code_in, out_in, _ = _run(
        capsys,
        ["F/A", "F=100N", "A=50cm^2", "--got", "200Pa"],
    )
    assert code_in == 0
    assert "1. A: converted cm^2 with 100 instead of 10,000" in out_in

    # Answer cm^2 converted with 100 instead of 10,000 beats generic Tier 3 factor of 0.01/100
    code_ans, out_ans, _ = _run(
        capsys,
        ["a*b", "a=0.5m", "b=0.1m", "--got", "5cm^2"],
    )
    assert code_ans == 0
    lines = [ln for ln in out_ans.splitlines() if ln.strip().startswith("1.")]
    assert lines and "answer: converted to cm^2 with 100 instead of 10,000" in lines[0]
    assert "1. answer off by" not in out_ans


def test_trailing_zeros_gas_law_cli(capsys) -> None:
    # n=1.4, R=8.314, T=30degC, V=0.01 -> unconverted Celsius gives 34918.8, rounding to 34900 (3 sig figs)
    code1, out1, _ = _run(
        capsys,
        ["n*R*T/V", "n=1.4", "R=8.314", "T=30degC", "V=0.01", "--got", "34900"],
    )
    assert code1 == 0
    assert "Read 34900 as rounded to 3 significant figures. If the zeros are exact, write 34900. with a decimal point." in out1
    assert "T: left in degC, not converted to K" in out1

    code2, out2, _ = _run(
        capsys,
        ["n*R*T/V", "n=1.4", "R=8.314", "T=30degC", "V=0.01", "--got", "3.49e4"],
    )
    assert code2 == 0
    assert "T: left in degC, not converted to K" in out2
    assert "Read 3.49e4 as rounded" not in out2

    # Trailing decimal point keeps zeros exact -> the 3-digit reading is not used
    code3, out3, _ = _run(
        capsys,
        ["n*R*T/V", "n=1.4", "R=8.314", "T=30degC", "V=0.01", "--got", "34900."],
    )
    assert code3 in (0, 1)
    assert "No single slip gives your number." in out3
    assert "as rounded to" not in out3

    # Unmatched number with trailing zeros reports looser sigfigs tried
    code4, out4, _ = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "71200"],
    )
    assert code4 == 1
    assert "rounded to 4 or 3 significant figures" in out4


def test_encoding_subprocess_cp1252_and_internal_error(
    capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "cp1252"
    env["PYTHONPATH"] = str(repo_root / "src")
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "slipfind",
            "m*g*sin(\u03b8)",
            "m=2.5kg",
            "g=9.81",
            "\u03b8=30deg",
            "--got",
            "-24.2",
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="cp1252",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0
    assert "Traceback" not in proc.stderr
    assert "calculator was in radian mode" in proc.stdout

    # Help documents exit codes
    code_h, out_h, _ = _run(capsys, ["--help"])
    assert code_h == 0
    for code_num in ("0", "1", "2", "3"):
        assert code_num in out_h

    # Internal error exits 3 with single-line message
    def _boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("slipfind.cli.solve", _boom)
    code_err, _, err = _run(capsys, ["a+b", "a=1", "b=2", "--got", "3"])
    assert code_err == 3
    assert err.strip() == "slipfind: internal error: boom"


def test_friendly_formulas_and_notes_cli(capsys) -> None:
    code, out, _ = _run(capsys, ["F=m*a", "m=2kg", "a=3m/s^2", "--got", "6"])
    assert code == 0
    assert "Read formula as  m*a" in out
    assert "Your number matches the formula." in out

    code2, out2, _ = _run(capsys, ["2x", "x=5", "--got", "10"])
    assert code2 == 0
    assert "Read formula as  2*x" in out2

    # Missing input that is a known unit atom gives a hint
    code3, _, err3 = _run(capsys, ["5kg*9.81", "--got", "49"])
    assert code3 == 2
    assert "give units with the input values instead" in err3

    # Farads note in compound denominator with 2+ atoms
    code4, out4, _ = _run(
        capsys,
        ["m*c*dT", "m=2kg", "c=4184 J/(kg*F)", "dT=10K", "--got", "83680"],
    )
    assert code4 == 0
    assert "farads" in out4 and "degF" in out4


def test_api_solve_inspect_and_json() -> None:
    info = inspect_formula("F = 2 m v^2")
    assert info == {
        "ok": True,
        "names": ["m", "v"],
        "read_as": "2*m*v^2",
        "target": "F",
        "tree": symbolic_tree(parse_formula("2*m*v^2").tree),
    }
    bad_info = inspect_formula("1/2x")
    assert bad_info["ok"] is False
    assert "ambiguous" in str(bad_info["error"])

    with pytest.raises(InputError) as exc_f:
        solve("1/2x", {"x": "2"}, "1")
    assert exc_f.value.field == "formula"

    with pytest.raises(InputError) as exc_in:
        solve("m*v", {"m": "2foo", "v": "3"}, "6")
    assert exc_in.value.field == "input:m"

    with pytest.raises(InputError) as exc_got:
        solve("m*v", {"m": "2", "v": "3"}, "bad")
    assert exc_got.value.field == "got"

    # solve_json verdicts
    res_slip = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "m*g*sin(theta)",
                    "inputs": {"m": "2.5kg", "g": "9.81", "theta": "30deg"},
                    "got": "-24.2",
                }
            )
        )
    )
    assert res_slip["ok"] is True
    assert res_slip["verdict"] == "slip"
    assert res_slip["correct"] == "12.2625"
    assert res_slip["got"] == "-24.2"
    assert res_slip["unit"] is None
    assert res_slip["matches"][0]["label"] == "calculator was in radian mode"
    assert isinstance(res_slip["luck"], float)

    res_match = json.loads(
        solve_json(json.dumps({"formula": "2x", "inputs": {"x": "3"}, "got": "6"}))
    )
    assert res_match["verdict"] == "matches"
    assert res_match["read_as"] == "2*x"

    res_deg = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "asin(n1*sin(t1)/n2)",
                    "inputs": {"n1": "1.0", "n2": "1.5", "t1": "30deg"},
                    "got": "19.47",
                }
            )
        )
    )
    assert res_deg["verdict"] == "matches_degrees"

    res_pair = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "F*sin(theta)/(pi*d^2/4)",
                    "inputs": {"F": "12.5kN", "theta": "35deg", "d": "18mm"},
                    "got": "-84.13MPa",
                }
            )
        )
    )
    assert res_pair["verdict"] == "pair"
    assert res_pair["unit"] == "MPa"

    res_none = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "m*g*sin(theta)",
                    "inputs": {"m": "2.5kg", "g": "9.81", "theta": "30deg"},
                    "got": "7.12345",
                }
            )
        )
    )
    assert res_none["verdict"] == "none"

    # Bad JSON / types never raise
    for bad_payload in ("not json", "[]", json.dumps({"formula": 123, "got": "1"})):
        parsed = json.loads(solve_json(bad_payload))
        assert parsed["ok"] is False


def test_readme_examples_exact_output(capsys) -> None:
    c1, o1, e1 = _run(
        capsys,
        ["m*g*sin(theta)", "m=2.5kg", "g=9.81", "theta=30deg", "--got", "-24.2"],
    )
    assert c1 == 0 and e1 == ""
    assert o1 == (
        "Formula gives  12.2625\n"
        "You got        -24.2\n"
        "\n"
        "1 slip gives your number:\n"
        "  1. calculator was in radian mode  (-24.2315)\n"
        "\n"
        "Tried 37 slips. Expect about 0.01 to match by luck.\n"
    )

    c2, o2, e2 = _run(
        capsys,
        ["1/(1/R1+1/R2)", "R1=100ohm", "R2=220ohm", "--got", "0.0145"],
    )
    assert c2 == 0 and e2 == ""
    assert o2 == (
        "Formula gives  68.75\n"
        "You got        0.0145\n"
        "\n"
        "1 slip gives your number:\n"
        "  1. forgot the final reciprocal (computed 1/R1+1/R2 instead of 1/(1/R1+1/R2))  (0.0145455)\n"
        "     same number: typed 1/1/R1+1/R2 instead of 1/(1/R1+1/R2); flipped fraction 1/(1/R1+1/R2) upside down; multiplied instead of divided in 1/(1/R1+1/R2)\n"
        "\n"
        "Tried 40 slips. Expect less than 0.01 to match by luck.\n"
    )

    c3, o3, e3 = _run(
        capsys,
        ["F*sin(theta)/(pi*d^2/4)", "F=12.5kN", "theta=35deg", "d=18mm", "--got", "-84.13MPa"],
    )
    assert c3 == 0 and e3 == ""
    assert o3 == (
        "Formula gives  28.1752 MPa\n"
        "You got        -84.13 MPa\n"
        "\n"
        "No single slip gives your number.\n"
        "\n"
        "1 pair of slips gives your number:\n"
        "  1. calculator was in radian mode; d: used the radius where the diameter belongs (halved)  (-84.1326 MPa)\n"
        "\n"
        "Tried 983 pairs. Expect less than 0.01 to match by luck.\n"
    )


def test_random_garbage_strings_only_raise_expected_errors() -> None:
    rng = random.Random(42)
    alphabet = (
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        " +-*/^()[]{},.=<>!:#'\"_@\\`\t\n\u00b2\u00b3\u2074\u207b\u00b9"
        "\u00d7\u00b7\u22c5\u00f7\u2212\u03c0\u221a\u03b8\u00b5\u00b0"
    )
    # A leading superscript once sent the ambiguity check into an endless loop.
    for start in ("²", "²x/2x", "⁻¹(a)/2x"):
        with pytest.raises(FormulaError):
            parse_formula(start)
    for _ in range(500):
        length = rng.randint(0, 40)
        s = "".join(rng.choice(alphabet) for _ in range(length))
        try:
            parse_formula(s)
        except FormulaError:
            pass
        try:
            parse_quantity(s)
        except UnitError:
            pass


def test_feedback_items_1_to_9(capsys) -> None:
    # 1. Middle dot U+00B7 and Greek ano teleia U+0387 multiply instead of joining identifiers
    i1 = inspect_formula("F = m\u00b7a")
    assert i1["ok"] is True
    assert i1["names"] == ["m", "a"]
    assert i1["target"] == "F"
    assert i1["read_as"] == "m*a"

    i2 = inspect_formula("n\u00b7R\u00b7T/V")
    assert i2["ok"] is True and i2["names"] == ["n", "R", "T", "V"]

    i3 = inspect_formula("F = m\u0387a")
    assert i3["ok"] is True and i3["names"] == ["m", "a"]

    # 2. number×10^n must not bind tighter than operator before it
    sol_pow = solve("pi*r^2\u00d710^-6", {"r": "3"}, "2.8e-5")
    assert math.isclose(sol_pow.report.correct, math.pi * 9.0 * 1e-6, rel_tol=1e-12)
    assert f"{sol_pow.report.correct:.6g}" == "2.82743e-05"

    sol_pow2 = solve("pi*r**2\u00d710^-6", {"r": "3"}, "2.8e-5")
    assert math.isclose(sol_pow2.report.correct, math.pi * 9.0 * 1e-6, rel_tol=1e-12)

    pf_frac_exp = parse_formula("2\u00d710^3.5")
    assert math.isclose(
        solve("2\u00d710^3.5", {}, "6324").report.correct,
        2.0 * (10.0 ** 3.5),
        rel_tol=1e-12,
    )
    assert pf_frac_exp.tree is not None

    with pytest.raises(FormulaError, match="a/\\(2\\*10\\^3\\)"):
        parse_formula("a/2\u00d710^3")

    # 3. Unit spellings: ms^-1, deg C / deg F / (degC), kNm^2, lb as force
    for bad_ms in ("10 ms^-1", "10 ms^-2", "10 ms\u207b\u00b9"):
        with pytest.raises(UnitError, match="1/ms"):
            parse_quantity(bad_ms)
    assert parse_quantity("10 1/ms").value == 10000.0

    for c_str in ("25 deg C", "25 \u00b0 C", "25 (degC)"):
        qc = parse_quantity(c_str)
        assert qc.dim == "temperature"
        assert math.isclose(qc.value, 298.15)
        assert qc.offset == 273.15

    for f_str in ("77 deg F", "77 \u00b0 F"):
        qf = parse_quantity(f_str)
        assert qf.dim == "temperature"
        assert math.isclose(qf.value, 298.15)

    q_cp = parse_quantity("4184 J/(kg*deg C)")
    assert q_cp.offset == 0.0 and q_cp.factor == 1.0 and q_cp.value == 4184.0

    for bad_trq in ("5 kNm^2", "5 kNm^-2", "5 kNm2", "5 Nm^2", "5 MNm^2", "5 Nmm^2"):
        with pytest.raises(UnitError, match="ambiguous"):
            parse_quantity(bad_trq)

    with pytest.raises(UnitError, match="psi"):
        parse_quantity("10 lb/in^2")
    with pytest.raises(UnitError, match="lbf"):
        parse_quantity("10 lb/ft^2")
    for bad_lb in ("10 ft lb", "10 lb*ft", "10 in lb"):
        with pytest.raises(UnitError, match="lbf\\*ft"):
            parse_quantity(bad_lb)
    assert parse_quantity("10 lb/ft^3").dim == "density"
    assert parse_quantity("10 lb/s").value == 10.0 * 0.45359237

    # 4. Reading order: strict single slips beat looser formula match
    code_g, out_g, _ = _run(capsys, ["m*g", "m=100kg", "g=9.81", "--got", "1000"])
    assert code_g == 0
    assert "used g = 10" in out_g
    assert "matches the formula" not in out_g

    # 5. Ambiguous divisors & caret/power ambiguities
    for ambig in (
        "1/x^(2) y",
        "a/b^-2 c",
        "1/-2x",
        "1/sin(x)^2 y",
        "1/\u221a(x)^2 y",
        "e^k(t-5)",
        "e**2x",
    ):
        with pytest.raises(FormulaError, match="ambiguous"):
            parse_formula(ambig)
    assert parse_formula("x^2(y+1)").read_as == "x^2*(y+1)"
    for ambig in ("N/6.02×10^(23)", "N/6.02·10^23", "N/6.02 ⋅ 10²³", "N/6.02x10^( -3 )"):
        with pytest.raises(FormulaError, match="ambiguous"):
            parse_formula(ambig)
    for doubled in ("a··b", "a××b", "a*×b"):
        with pytest.raises(FormulaError, match="Two operators"):
            parse_formula(doubled)
    assert parse_quantity("5 m^(1 / 2)").value == 5.0
    with pytest.raises(UnitError, match=r"m/s\^2"):
        parse_quantity("9.81 ms^-2")

    # 6. Long/exponential unit power does not hang
    with pytest.raises(UnitError):
        parse_quantity("5 m^(1e10000000)")

    # 7. solve() error fields and 200-char parse_quantity cap
    with pytest.raises(InputError) as exc_miss:
        solve("a+b+c", {"a": "1"}, "5")
    assert exc_miss.value.field == "input:b"
    assert "b" in exc_miss.value.message and "c" in exc_miss.value.message

    with pytest.raises(InputError) as exc_extra:
        solve("a+b", {"a": "1", "b": "2", "x": "3"}, "3")
    assert exc_extra.value.field == "input:x"

    with pytest.raises(InputError) as exc_hint:
        solve("5kg*g", {"g": "9.81"}, "49")
    assert exc_hint.value.field == "formula"

    with pytest.raises(InputError) as exc_mu:
        solve("\u00b5*N", {"\u00b5": "bad", "N": "10"}, "3")
    assert exc_mu.value.field == "input:\u00b5"

    huge_num = "1e-" + "9" * 5000
    with pytest.raises(UnitError):
        parse_quantity(huge_num)
    with pytest.raises(InputError) as exc_huge_in:
        solve("x", {"x": huge_num}, "1")
    assert exc_huge_in.value.field == "input:x"
    with pytest.raises(InputError) as exc_huge_got:
        solve("x", {"x": "1"}, huge_num)
    assert exc_huge_got.value.field == "got"

    # 8. Broken pipe (--help | true) and /dev/full exit codes
    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root / "src")

    p_pipe = subprocess.Popen(
        [sys.executable, "-m", "slipfind", "--help"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    assert p_pipe.stdout is not None
    p_pipe.stdout.close()
    rc_pipe = p_pipe.wait()
    err_pipe = p_pipe.stderr.read().decode("utf-8", errors="replace") if p_pipe.stderr else ""
    assert rc_pipe == 0
    assert err_pipe == ""

    dev_full = Path("/dev/full")
    if dev_full.exists():
        for cli_args in (["--help"], ["a+b", "a=1", "b=2", "--got", "3"]):
            with open(dev_full, "wb") as full_out:
                proc_full = subprocess.run(
                    [sys.executable, "-m", "slipfind", *cli_args],
                    stdout=full_out,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                    check=False,
                )
            assert proc_full.returncode == 3
            assert "Traceback" not in proc_full.stderr
            assert proc_full.stderr.count("\n") == 1
            assert proc_full.stderr.startswith("slipfind: internal error:")

    # 9. Displayed value overflow raises InputError on got
    with pytest.raises(InputError) as exc_range:
        solve("a", {"a": "1e300"}, "1e-300mm^12")
    assert exc_range.value.field == "got"
    assert "out of range" in exc_range.value.message

    res_range = json.loads(
        solve_json(json.dumps({"formula": "a", "inputs": {"a": "1e300"}, "got": "1e-300mm^12"}))
    )
    assert res_range["ok"] is False
    assert res_range["field"] == "got"
    assert "out of range" in res_range["error"]
