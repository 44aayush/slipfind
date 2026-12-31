"""Tests for slipfind.search including tolerance, luck, merging, pairs, and limits."""

import math
import time
import pytest

from slipfind.expr import parse_expr
import slipfind.search as search_mod
from slipfind.search import diagnose, tolerance_from_text
from slipfind.slips import Problem, evaluate_problem, slips
from slipfind.units import UnitError, parse_quantity


def _independent_luck(
    problem: Problem, got: float, tol: float, best_match_val: float | None
) -> float | None:
    if got == 0.0 or tol >= abs(got):
        return None
    if tol == 0.0:
        return 0.0

    correct = evaluate_problem(problem)
    seen = {
        (
            problem.tree,
            tuple((k, problem.inputs[k].value) for k in sorted(problem.inputs)),
            problem.trig_scale,
            problem.out_scale,
            problem.angle_mode,
            problem.out_factor,
            problem.out_offset,
            problem.no_out_offset,
        )
    }
    vals_by_bucket: dict[str, float] = {}
    for s in slips(problem):
        k = (
            s.problem.tree,
            tuple((n, s.problem.inputs[n].value) for n in sorted(s.problem.inputs)),
            s.problem.trig_scale,
            s.problem.out_scale,
            s.problem.angle_mode,
            s.problem.out_factor,
            s.problem.out_offset,
            s.problem.no_out_offset,
        )
        if k in seen:
            continue
        seen.add(k)
        try:
            v = evaluate_problem(s.problem)
        except Exception:
            continue
        if math.isclose(v, correct, rel_tol=1e-12, abs_tol=0.0):
            continue
        b = "0" if v == 0.0 else f"{v:.9g}"
        vals_by_bucket.setdefault(b, v)

    vals = list(vals_by_bucket.values())
    if best_match_val is not None:
        best_b = "0" if best_match_val == 0.0 else f"{best_match_val:.9g}"
        vals = [v for b, v in vals_by_bucket.items() if b != best_b]

    rel_tol = tol / abs(got)
    log_got = math.log(abs(got))
    best = 0.0
    for h in (0.05, 0.2, 1.0, 3.0):
        if h < rel_tol:
            continue
        cnt = sum(
            1
            for v in vals
            if ((got > 0 and v > 0) or (got < 0 and v < 0))
            and abs(math.log(abs(v)) - log_got) <= h
        )
        best = max(best, cnt * rel_tol / h)
    return best


def test_tolerance_from_text_and_overflow() -> None:
    assert math.isclose(tolerance_from_text("24.2"), 0.05)
    assert math.isclose(tolerance_from_text("24.20"), 0.005)
    assert math.isclose(tolerance_from_text("24"), 0.5)
    assert math.isclose(tolerance_from_text("1200"), 0.5)
    assert math.isclose(tolerance_from_text("1.2e3"), 50.0)
    assert math.isclose(tolerance_from_text("-24.2", 1000.0), 50.0)
    assert math.isclose(tolerance_from_text("0.001e310"), 0.5e307)

    with pytest.raises(UnitError):
        tolerance_from_text("0e400")


def test_luck_formula_exact_and_low_digit_cases() -> None:
    tree = parse_expr("m*v")
    inputs = {"m": parse_quantity("2kg"), "v": parse_quantity("3m/s")}
    p = Problem(tree=tree, inputs=inputs)

    # Finding 4: low-digit answer m*v with got=0.1 has high luck (not < 0.01)
    rep_low = diagnose(p, 0.1, tolerance_from_text("0.1"))
    expected = _independent_luck(
        p, 0.1, 0.05, rep_low.singles[0].value if rep_low.singles else None
    )
    assert rep_low.expected_luck is not None and expected is not None
    assert math.isclose(rep_low.expected_luck, expected, rel_tol=1e-12)
    assert rep_low.expected_luck >= 0.5

    # Normal case also matches exact independent luck calculation
    tree2 = parse_expr("m*g*sin(theta)")
    p2 = Problem(
        tree=tree2,
        inputs={
            "m": parse_quantity("2.5kg"),
            "g": parse_quantity("9.81"),
            "theta": parse_quantity("30deg"),
        },
    )
    rep2 = diagnose(p2, -24.2, 0.05)
    expected2 = _independent_luck(p2, -24.2, 0.05, rep2.singles[0].value)
    assert rep2.expected_luck is not None and expected2 is not None
    assert math.isclose(rep2.expected_luck, expected2, rel_tol=1e-12)

    # Extreme scale difference: no math.log(0) ValueError (Finding 9)
    p3 = Problem(
        tree=parse_expr("a*b"),
        inputs={"a": parse_quantity("1e-30"), "b": parse_quantity("2")},
    )
    rep3 = diagnose(p3, 1e300, tolerance_from_text("1e300"))
    assert rep3.expected_luck is None or rep3.expected_luck >= 0.0

    # Zero tolerance, got==0, and tolerance>=|got|
    rad_val = 2.5 * 9.81 * math.sin(30.0)
    rep_zero_tol = diagnose(p2, rad_val, 0.0)
    assert rep_zero_tol.singles[0].label == "calculator was in radian mode"
    assert rep_zero_tol.expected_luck == 0.0

    rep_zero_got = diagnose(p2, 0.0, 0.05)
    assert rep_zero_got.expected_luck is None
    assert rep_zero_got.singles  # tiny scaled answers round to zero
    assert rep_zero_got.pairs == []

    p_big = Problem(
        tree=parse_expr("a*b"),
        inputs={"a": parse_quantity("2e5"), "b": parse_quantity("1e5")},
    )
    rep_wide_tol = diagnose(p_big, 0.2, 0.5)
    assert rep_wide_tol.singles == []
    assert rep_wide_tol.expected_luck is None
    assert rep_wide_tol.pairs == []
    assert rep_wide_tol.pairs_skipped_reason is not None


def test_merging_and_small_scale_separation() -> None:
    # Parallel resistors: 3 distinct slips give the same value and merge into 1 Match
    p = Problem(
        tree=parse_expr("1/(1/R1+1/R2)"),
        inputs={"R1": parse_quantity("100ohm"), "R2": parse_quantity("220ohm")},
    )
    rep = diagnose(p, 0.0145, 0.00005)
    assert len(rep.singles) == 1
    assert len(rep.singles[0].alternatives) >= 2

    # Finding 8: photon-scale values must NOT merge at abs_tol=1e-15
    p_small = Problem(
        tree=parse_expr("h*c/lambda-W"),
        inputs={
            "h": parse_quantity("6.626e-34"),
            "c": parse_quantity("3e8"),
            "lambda": parse_quantity("500nm"),
            "W": parse_quantity("1.9eV"),
        },
    )
    rep_small = diagnose(p_small, 4e-19, 0.5e-19)
    assert len(rep_small.singles) >= 2
    for m in rep_small.singles:
        for alt in m.alternatives:
            # Alternatives must only be slips that produce the exact same value (rel 1e-9)
            assert alt != m.label


def test_pairs_suppression_and_early_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    # Low precision unrelated number suppresses pairs due to high luck
    p = Problem(
        tree=parse_expr("pi*d^2/4*sin(theta)"),
        inputs={"d": parse_quantity("50mm"), "theta": parse_quantity("30deg")},
    )
    rep_sup = diagnose(p, 0.0007, 0.00005)
    assert rep_sup.pairs == []
    assert rep_sup.pair_expected_luck is not None
    assert rep_sup.pair_expected_luck > 0.5
    assert rep_sup.pairs_skipped_reason is not None

    # Pair cap / time limit sets pairs_stopped_early
    monkeypatch.setattr(search_mod, "MAX_PAIR_EVALS", 5)
    rep_cap = diagnose(p, 0.1234567, 5e-8)
    assert rep_cap.pairs_stopped_early is True


def test_acceptance_8_input_pairs_performance() -> None:
    formula = "(m1*v1^2/2 + m2*v2^2/2) * sin(theta) / (pi*d^2/4) + n*R*T/V"
    tree = parse_expr(formula)
    inputs = {
        "m1": parse_quantity("1.5kg"),
        "v1": parse_quantity("4.2m/s"),
        "m2": parse_quantity("2.3kg"),
        "v2": parse_quantity("3.1m/s"),
        "theta": parse_quantity("35deg"),
        "d": parse_quantity("50mm"),
        "n": parse_quantity("0.2"),
        "R": parse_quantity("8.314"),
        "T": parse_quantity("25degC"),
        "V": parse_quantity("0.01m^3"),
    }
    p = Problem(tree=tree, inputs=inputs)
    t0 = time.monotonic()
    rep = diagnose(p, 123456.789, 0.0005)
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0
    assert rep.tried > 0


def test_tolerances_from_text_and_looser_diagnose() -> None:
    from slipfind.search import tolerances_from_text

    assert tolerances_from_text("34900") == [(0.5, None), (5.0, 4), (50.0, 3)]
    assert tolerances_from_text("1000") == [(0.5, None), (5.0, 3), (50.0, 2)]
    assert tolerances_from_text("300") == [(0.5, None), (5.0, 2)]
    assert tolerances_from_text("20") == [(0.5, None)]
    assert tolerances_from_text("34900.") == [(0.5, None)]
    assert tolerances_from_text("3.49e4") == [(50.0, None)]

    # Strict reading takes precedence over looser reading
    p = Problem(
        tree=parse_expr("n*R*T/V"),
        inputs={
            "n": parse_quantity("1.4"),
            "R": parse_quantity("8.314"),
            "T": parse_quantity("30degC"),
            "V": parse_quantity("0.01"),
        },
    )
    tols = tolerances_from_text("34900")
    rep = diagnose(p, 34900.0, tols[0][0], looser=tols[1:])
    assert rep.singles[0].label == "T: left in degC, not converted to K"
    assert rep.read_as_sigfigs == 3
    assert rep.tolerance == 50.0
    assert rep.expected_luck is not None
