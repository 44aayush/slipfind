"""Search for matching single and paired calculation slips and estimate luck."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import math
import time

from slipfind.expr import Undefined
from slipfind.slips import Problem, Slip, evaluate_problem, slips
from slipfind.units import UnitError

MAX_PAIR_EVALS = 40_000
MAX_PAIR_SECONDS = 5.0
MAX_PAIR_RESULTS = 3
LUCK_PAIR_THRESHOLD = 0.5
LUCK_WINDOWS = (0.05, 0.2, 1.0, 3.0)


@dataclass(frozen=True)
class Match:
    """A cluster of slips that produce the same matching numerical value."""

    label: str
    value: float
    tier: int
    alternatives: tuple[str, ...] = ()
    problem: Problem | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Report:
    """Diagnosis result from `diagnose`."""

    correct: float
    matches_formula: bool
    singles: list[Match]
    tried: int
    expected_luck: float | None
    pairs: list[Match]
    pairs_tried: int
    pair_expected_luck: float | None
    pairs_skipped_reason: str | None
    pairs_stopped_early: bool = False
    tolerance: float | None = None
    read_as_sigfigs: int | None = None


def tolerance_from_text(number_text: str, factor: float = 1.0) -> float:
    """Return half a unit in the last written digit, scaled by `factor`."""
    s = number_text.strip()
    if s.startswith(("+", "-")):
        s = s[1:]

    exp = 0
    for sep in ("e", "E"):
        if sep in s:
            mantissa, exp_str = s.split(sep, 1)
            try:
                exp = int(exp_str)
            except ValueError as exc:
                raise UnitError(f"Number exponent out of range in '{number_text}'") from exc
            break
    else:
        mantissa = s

    frac_len = len(mantissa.split(".", 1)[1]) if "." in mantissa else 0
    eff_exp = exp - frac_len
    try:
        tol = 0.5 * (10.0 ** eff_exp) * abs(factor)
    except OverflowError as exc:
        raise UnitError(f"Number exponent out of range in '{number_text}'") from exc
    if not math.isfinite(tol):
        raise UnitError(f"Number exponent out of range in '{number_text}'")
    return tol


def tolerances_from_text(
    number_text: str, factor: float = 1.0
) -> list[tuple[float, int | None]]:
    """Return strict tolerance plus looser trailing-zero readings if applicable."""
    strict = tolerance_from_text(number_text, factor)
    readings: list[tuple[float, int | None]] = [(strict, None)]

    s = number_text.strip()
    if s.startswith(("+", "-")):
        s = s[1:]
    if "." in s or "e" in s or "E" in s or not s.endswith("0"):
        return readings

    sig_digits = s.lstrip("0")
    if not sig_digits:
        return readings

    total_len = len(sig_digits)
    trailing_zeros = total_len - len(sig_digits.rstrip("0"))
    for dropped in range(1, trailing_zeros + 1):
        sf = total_len - dropped
        if sf < 2:
            break
        try:
            tol = 0.5 * (10.0 ** dropped) * abs(factor)
        except OverflowError as exc:
            raise UnitError(f"Number exponent out of range in '{number_text}'") from exc
        if not math.isfinite(tol):
            raise UnitError(f"Number exponent out of range in '{number_text}'")
        readings.append((tol, sf))

    return readings


def _is_match(val: float, got: float, tolerance: float) -> bool:
    return abs(val - got) <= tolerance + 1e-9 * abs(got)


def _equals_correct(val: float, correct: float) -> bool:
    if correct == 0.0:
        return abs(val) <= 1e-15
    return math.isclose(val, correct, rel_tol=1e-12, abs_tol=0.0)


def _problem_key(p: Problem) -> tuple[object, ...]:
    input_key = tuple((k, p.inputs[k].value) for k in sorted(p.inputs))
    return (
        p.tree,
        input_key,
        p.trig_scale,
        p.out_scale,
        p.angle_mode,
        p.out_factor,
        p.out_offset,
        p.no_out_offset,
        p.raw_out,
    )


def _value_bucket(v: float) -> str:
    if v == 0.0:
        return "0"
    return f"{v:.9g}"


def _estimate_luck(
    distinct_vals: list[float],
    best_match_val: float | None,
    got: float,
    tolerance: float,
) -> float | None:
    if got == 0.0 or tolerance >= abs(got):
        return None
    if tolerance == 0.0:
        return 0.0

    rel_tol = tolerance / abs(got)
    log_got = math.log(abs(got))
    best_bucket = _value_bucket(best_match_val) if best_match_val is not None else None
    excluded_best = False

    filtered: list[float] = []
    for v in distinct_vals:
        if best_bucket is not None and not excluded_best and _value_bucket(v) == best_bucket:
            excluded_best = True
            continue
        if (got > 0.0 and v <= 0.0) or (got < 0.0 and v >= 0.0):
            continue
        filtered.append(v)

    best_luck = 0.0
    for h in LUCK_WINDOWS:
        if h < rel_tol:
            continue
        count = 0
        for v in filtered:
            if abs(math.log(abs(v)) - log_got) <= h:
                count += 1
        luck = count * rel_tol / h
        if luck > best_luck:
            best_luck = luck
    return best_luck


def _merge_matches(raw_matches: list[tuple[Slip, float]], got: float) -> list[Match]:
    ordered = sorted(
        raw_matches, key=lambda item: (item[0].tier, abs(item[1] - got), item[0].label)
    )
    clusters: list[tuple[Slip, float, list[str]]] = []

    for slip, val in ordered:
        placed = False
        for rep_slip, rep_val, alts in clusters:
            if math.isclose(val, rep_val, rel_tol=1e-9, abs_tol=0.0):
                if slip.label != rep_slip.label and slip.label not in alts:
                    alts.append(slip.label)
                placed = True
                break
        if not placed:
            clusters.append((slip, val, []))

    clusters.sort(key=lambda c: (c[0].tier, abs(c[1] - got)))
    return [
        Match(
            label=rep_slip.label,
            value=rep_val,
            tier=rep_slip.tier,
            alternatives=tuple(alts),
            problem=rep_slip.problem,
        )
        for rep_slip, rep_val, alts in clusters
    ]


def diagnose(
    problem: Problem,
    got_value: float,
    tolerance: float,
    looser: Sequence[tuple[float, int | None]] = (),
) -> Report:
    """Evaluate `problem` and search single (and if needed, paired) slips matching `got_value`."""
    correct = evaluate_problem(problem)
    readings: list[tuple[float, int | None]] = [(tolerance, None), *looser]

    # 1. Strict formula match.
    if _is_match(correct, got_value, tolerance):
        return Report(
            correct=correct,
            matches_formula=True,
            singles=[],
            tried=0,
            expected_luck=None,
            pairs=[],
            pairs_tried=0,
            pair_expected_luck=None,
            pairs_skipped_reason=None,
            tolerance=tolerance,
            read_as_sigfigs=None,
        )

    max_tol = max(tol for tol, _ in readings)
    root_key = _problem_key(problem)
    seen_problems: set[tuple[object, ...]] = {root_key}
    single_slips_t12: list[Slip] = []

    tried = 0
    candidate_singles: list[tuple[Slip, float]] = []
    all_buckets: set[str] = set()
    all_vals: list[float] = []

    for slip in slips(problem):
        key = _problem_key(slip.problem)
        if key in seen_problems:
            continue
        seen_problems.add(key)

        if slip.tier <= 2:
            single_slips_t12.append(slip)

        try:
            val = evaluate_problem(slip.problem)
        except Undefined:
            continue

        if _equals_correct(val, correct):
            continue

        tried += 1
        bucket = _value_bucket(val)
        if bucket not in all_buckets:
            all_buckets.add(bucket)
            all_vals.append(val)
        if _is_match(val, got_value, max_tol):
            candidate_singles.append((slip, val))

    # 2. Strict single slips.
    strict_singles = [
        (s, v) for s, v in candidate_singles if _is_match(v, got_value, tolerance)
    ]
    if strict_singles:
        merged_singles = _merge_matches(strict_singles, got_value)
        best_single_val = merged_singles[0].value
        expected_luck = _estimate_luck(all_vals, best_single_val, got_value, tolerance)
        return Report(
            correct=correct,
            matches_formula=False,
            singles=merged_singles,
            tried=tried,
            expected_luck=expected_luck,
            pairs=[],
            pairs_tried=0,
            pair_expected_luck=None,
            pairs_skipped_reason=None,
            tolerance=tolerance,
            read_as_sigfigs=None,
        )

    # 3. Looser formula match.
    for tol, sf in looser:
        if _is_match(correct, got_value, tol):
            return Report(
                correct=correct,
                matches_formula=True,
                singles=[],
                tried=tried,
                expected_luck=None,
                pairs=[],
                pairs_tried=0,
                pair_expected_luck=None,
                pairs_skipped_reason=None,
                tolerance=tol,
                read_as_sigfigs=sf,
            )

    # 4. Looser single slips.
    for tol, sf in looser:
        matched_singles = [
            (s, v) for s, v in candidate_singles if _is_match(v, got_value, tol)
        ]
        if matched_singles:
            merged_singles = _merge_matches(matched_singles, got_value)
            best_single_val = merged_singles[0].value
            expected_luck = _estimate_luck(all_vals, best_single_val, got_value, tol)
            return Report(
                correct=correct,
                matches_formula=False,
                singles=merged_singles,
                tried=tried,
                expected_luck=expected_luck,
                pairs=[],
                pairs_tried=0,
                pair_expected_luck=None,
                pairs_skipped_reason=None,
                tolerance=tol,
                read_as_sigfigs=sf,
            )

    expected_luck = _estimate_luck(all_vals, None, got_value, tolerance)

    if got_value == 0.0 or tolerance >= abs(got_value):
        return Report(
            correct=correct,
            matches_formula=False,
            singles=[],
            tried=tried,
            expected_luck=None,
            pairs=[],
            pairs_tried=0,
            pair_expected_luck=None,
            pairs_skipped_reason=(
                "Too few digits to judge luck, so pairs are not shown. "
                "Give more digits if you have them."
            ),
            tolerance=tolerance,
            read_as_sigfigs=None,
        )

    valid_pair_readings = [(tol, sf) for tol, sf in readings if tol < abs(got_value)]
    max_pair_tol = max(tol for tol, _ in valid_pair_readings)

    # Search pairs of tier 1 & 2 slips once when no single slip matches.
    start_time = time.monotonic()
    eval_count = 0
    pairs_tried = 0
    pairs_stopped_early = False
    candidate_pairs: list[tuple[Slip, float]] = []
    pair_all_buckets: set[str] = set()
    pair_all_vals: list[float] = []

    for s1 in single_slips_t12:
        if eval_count >= MAX_PAIR_EVALS or time.monotonic() - start_time >= MAX_PAIR_SECONDS:
            pairs_stopped_early = True
            break
        for s2 in slips(s1.problem):
            if s2.tier > 2:
                continue
            key = _problem_key(s2.problem)
            if key in seen_problems:
                continue
            seen_problems.add(key)

            if eval_count >= MAX_PAIR_EVALS or time.monotonic() - start_time >= MAX_PAIR_SECONDS:
                pairs_stopped_early = True
                break
            eval_count += 1

            try:
                val = evaluate_problem(s2.problem)
            except Undefined:
                continue

            if _equals_correct(val, correct):
                continue

            pairs_tried += 1
            bucket = _value_bucket(val)
            if bucket not in pair_all_buckets:
                pair_all_buckets.add(bucket)
                pair_all_vals.append(val)
            if _is_match(val, got_value, max_pair_tol):
                pair_slip = Slip(
                    label=f"{s1.label}; {s2.label}",
                    problem=s2.problem,
                    tier=s1.tier + s2.tier,
                )
                candidate_pairs.append((pair_slip, val))

    # (c) Pairs, strict first then looser, with luck > 0.5 suppression applied per reading.
    strict_pair_luck: float | None = None
    strict_skipped_reason: str | None = None

    for tol, sf in valid_pair_readings:
        matched_pairs = [
            (s, v) for s, v in candidate_pairs if _is_match(v, got_value, tol)
        ]
        merged_pairs = _merge_matches(matched_pairs, got_value)[:MAX_PAIR_RESULTS]
        best_pair_val = merged_pairs[0].value if merged_pairs else None
        pair_luck = _estimate_luck(pair_all_vals, best_pair_val, got_value, tol)

        if sf is None:
            strict_pair_luck = pair_luck
            if pair_luck is not None and pair_luck > LUCK_PAIR_THRESHOLD:
                luck_str = f"{pair_luck:.0f}" if pair_luck >= 100.0 else f"{pair_luck:.2g}"
                strict_skipped_reason = (
                    f"Tried {pairs_tried} pairs; about {luck_str} would match by luck, "
                    "so pairs are not shown. Give more digits if you have them."
                )
                break

        if merged_pairs and (pair_luck is None or pair_luck <= LUCK_PAIR_THRESHOLD):
            return Report(
                correct=correct,
                matches_formula=False,
                singles=[],
                tried=tried,
                expected_luck=expected_luck,
                pairs=merged_pairs,
                pairs_tried=pairs_tried,
                pair_expected_luck=pair_luck,
                pairs_skipped_reason=None,
                pairs_stopped_early=pairs_stopped_early,
                tolerance=tol,
                read_as_sigfigs=sf,
            )

    return Report(
        correct=correct,
        matches_formula=False,
        singles=[],
        tried=tried,
        expected_luck=expected_luck,
        pairs=[],
        pairs_tried=pairs_tried,
        pair_expected_luck=strict_pair_luck,
        pairs_skipped_reason=strict_skipped_reason,
        pairs_stopped_early=pairs_stopped_early,
        tolerance=tolerance,
        read_as_sigfigs=None,
    )
