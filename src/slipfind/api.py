"""Shared high-level API for CLI and web (Pyodide) frontends."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
import json
import keyword
import math
import unicodedata

from slipfind.expr import (
    INV_TRIG_FUNCS,
    Call,
    FormulaError,
    ParsedFormula,
    Undefined,
    names_in_expr,
    parse_formula,
    render,
    required_vars_in_order,
)
from slipfind.search import Match, Report, diagnose, tolerances_from_text
from slipfind.slips import Problem
from slipfind.units import Quantity, UnitError, is_known_unit_atom, parse_quantity
from slipfind.worked import right_tree, symbolic_tree, worked_tree


class InputError(ValueError):
    """Raised when user-supplied formula, input, or answer is invalid."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Solution:
    """Complete diagnosis output for a formula, inputs, and student answer."""

    parsed: ParsedFormula
    quantities: dict[str, Quantity]
    got: Quantity
    tolerance: float
    report: Report
    notes: list[str]
    is_angle: bool
    matches_degrees: bool
    looser_sigfigs: tuple[int, ...] = ()
    problem: Problem | None = None


def is_valid_var_name(name: str) -> bool:
    """Return True if `name` is a valid variable identifier in slipfind formulas."""
    if name == "lambda":
        return True
    return name.isidentifier() and not keyword.iskeyword(name)


def format_luck(luck: float) -> str:
    """Format an expected-luck estimate into human-readable text."""
    if luck < 0.01:
        return "less than 0.01"
    if luck >= 100.0:
        return f"about {luck:.0f}"
    return f"about {luck:.2g}"


def _check_ambiguous_unit_note(q: Quantity, raw_text: str) -> str | None:
    stripped = raw_text.strip()
    if q.dim == "charge" and q.unit == "C" and stripped.endswith("C"):
        return f"Note: read {stripped} as coulombs; write {q.number_text}degC for Celsius"
    if q.dim == "capacitance" and q.unit == "F" and stripped.endswith("F"):
        return f"Note: read {stripped} as farads; write {q.number_text}degF for Fahrenheit"
    if q.farads_in_compound:
        return f"Note: read F in {stripped} as farads; write degF for Fahrenheit"
    return None


def solve(formula: str, inputs: Mapping[str, str], got: str) -> Solution:
    """Parse inputs, evaluate `formula`, and diagnose `got` against known slips."""
    try:
        parsed = parse_formula(formula)
    except FormulaError as exc:
        raise InputError("formula", str(exc)) from exc

    norm_inputs: dict[str, str] = {}
    norm_to_raw: dict[str, str] = {}
    for raw_name, val_str in inputs.items():
        name = unicodedata.normalize("NFKC", raw_name)
        if not is_valid_var_name(name):
            raise InputError(f"input:{raw_name}", f"invalid variable name '{raw_name}'")
        if name in norm_inputs:
            raise InputError(f"input:{raw_name}", f"duplicate input '{name}'")
        norm_inputs[name] = val_str
        norm_to_raw[name] = raw_name

    used_names = names_in_expr(parsed.tree)
    req_order = required_vars_in_order(parsed.tree)

    missing_in_order = [name for name in req_order if name not in norm_inputs]
    if missing_in_order:
        missing_sorted = sorted(missing_in_order)
        unit_like = [m for m in missing_sorted if is_known_unit_atom(m)]
        if unit_like:
            hint = (
                f"; '{unit_like[0]}' looks like a unit — give units with the input values instead"
            )
            field = "formula"
        else:
            hint = ""
            field = f"input:{missing_in_order[0]}"
        raise InputError(field, f"missing input(s): {', '.join(missing_sorted)}{hint}")

    extra = sorted(set(norm_inputs) - used_names)
    if extra:
        first_extra_raw = next(
            raw_name
            for raw_name in inputs
            if unicodedata.normalize("NFKC", raw_name) not in used_names
        )
        raise InputError(
            f"input:{first_extra_raw}", f"input(s) not in formula: {', '.join(extra)}"
        )

    quantities: dict[str, Quantity] = {}
    notes: list[str] = []
    for name, val_str in norm_inputs.items():
        raw_name = norm_to_raw[name]
        try:
            q = parse_quantity(val_str)
        except UnitError as exc:
            raise InputError(f"input:{raw_name}", f"{name}: {exc}") from exc
        quantities[name] = q
        note = _check_ambiguous_unit_note(q, val_str)
        if note is not None:
            notes.append(note)

    try:
        got_q = parse_quantity(got)
    except UnitError as exc:
        raise InputError("got", str(exc)) from exc

    got_note = _check_ambiguous_unit_note(got_q, got)
    if got_note is not None:
        notes.append(got_note)

    try:
        readings = tolerances_from_text(got_q.number_text, got_q.factor)
    except UnitError as exc:
        raise InputError("got", str(exc)) from exc

    strict_tol = readings[0][0]
    looser = tuple(readings[1:])
    looser_sigfigs = tuple(sf for _, sf in looser if sf is not None)

    problem = Problem(
        tree=parsed.tree,
        inputs=quantities,
        out_unit=got_q.unit,
        out_factor=got_q.factor,
        out_offset=got_q.offset,
        out_dim=got_q.dim,
        out_power_slips=got_q.power_slips,
    )

    try:
        report = diagnose(problem, got_q.value, strict_tol, looser=looser)
    except Undefined as exc:
        raise InputError(
            "formula", "the formula has no finite value with these inputs"
        ) from exc

    disp_correct = _display_val(report.correct, got_q)
    if not math.isfinite(disp_correct):
        raise InputError("got", "the unit is out of range for this answer")

    is_angle = isinstance(parsed.tree, Call) and parsed.tree.func in INV_TRIG_FUNCS
    matches_degrees = False
    if got_q.unit is None and is_angle:
        deg_val = report.correct * 180.0 / math.pi
        if math.isfinite(deg_val) and not (
            report.matches_formula and report.read_as_sigfigs is None
        ):
            for tol, sf in readings:
                if abs(deg_val - got_q.value) <= tol + 1e-9 * abs(got_q.value):
                    has_strict_single = bool(report.singles and report.read_as_sigfigs is None)
                    if (
                        sf is None
                        or (
                            not has_strict_single
                            and (
                                (not report.matches_formula and not report.singles and not report.pairs)
                                or (
                                    report.read_as_sigfigs is not None
                                    and not report.matches_formula
                                    and (report.tolerance is None or tol <= report.tolerance)
                                )
                            )
                        )
                    ):
                        matches_degrees = True
                        report = replace(report, tolerance=tol, read_as_sigfigs=sf)
                        break

    used_tol = report.tolerance if report.tolerance is not None else strict_tol
    return Solution(
        parsed=parsed,
        quantities=quantities,
        got=got_q,
        tolerance=used_tol,
        report=report,
        notes=notes,
        is_angle=is_angle,
        matches_degrees=matches_degrees,
        looser_sigfigs=looser_sigfigs,
        problem=problem,
    )


def inspect_formula(formula: str) -> dict[str, object]:
    """Parse `formula` and return required variable names, rendering, and target."""
    if not isinstance(formula, str):
        return {"ok": False, "error": "Formula must be a string"}
    try:
        parsed = parse_formula(formula)
    except FormulaError as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "names": required_vars_in_order(parsed.tree),
        "read_as": render(parsed.tree),
        "target": parsed.target,
        "tree": symbolic_tree(parsed.tree),
    }


def _display_val(si_val: float, got: Quantity) -> float:
    if got.unit is not None:
        return (si_val - got.offset) / got.factor
    return si_val


def solve_json(payload: str) -> str:
    """Run `solve` on a JSON payload and return a JSON result string without raising."""
    try:
        data = json.loads(payload)
    except Exception as exc:
        return json.dumps(
            {"ok": False, "field": "formula", "error": f"Invalid JSON: {exc}"}
        )

    if not isinstance(data, dict):
        return json.dumps(
            {"ok": False, "field": "formula", "error": "Expected a JSON object"}
        )

    formula = data.get("formula")
    if not isinstance(formula, str):
        return json.dumps(
            {"ok": False, "field": "formula", "error": "Missing or invalid 'formula'"}
        )

    raw_inputs = data.get("inputs", {})
    if not isinstance(raw_inputs, dict):
        return json.dumps(
            {"ok": False, "field": "formula", "error": "Invalid 'inputs' mapping"}
        )
    inputs: dict[str, str] = {}
    for k, v in raw_inputs.items():
        if not isinstance(k, str) or not isinstance(v, str):
            return json.dumps(
                {
                    "ok": False,
                    "field": f"input:{k}",
                    "error": f"Input '{k}' must be a string",
                }
            )
        inputs[k] = v

    got = data.get("got")
    if not isinstance(got, str):
        return json.dumps(
            {"ok": False, "field": "got", "error": "Missing or invalid 'got'"}
        )

    try:
        sol = solve(formula, inputs, got)
    except InputError as exc:
        return json.dumps({"ok": False, "field": exc.field, "error": exc.message})
    except Exception as exc:
        return json.dumps(
            {"ok": False, "field": "formula", "error": f"internal error: {exc}"}
        )

    report = sol.report
    got_q = sol.got
    raw_matches: list[Match] = []
    if sol.matches_degrees:
        verdict = "matches_degrees"
        luck: float | None = None
    elif report.matches_formula:
        verdict = "matches"
        luck = None
    elif report.singles:
        verdict = "slip"
        raw_matches = report.singles
        luck = report.expected_luck
    elif report.pairs:
        verdict = "pair"
        raw_matches = report.pairs
        luck = report.pair_expected_luck
    else:
        verdict = "none"
        luck = (
            report.pair_expected_luck
            if report.pair_expected_luck is not None
            else report.expected_luck
        )

    if luck is not None and not math.isfinite(luck):
        luck = None
    luck_text = format_luck(luck) if luck is not None else None

    correct_disp = _display_val(report.correct, got_q)
    right_node = right_tree(sol.problem) if sol.problem is not None else None
    right_sym = symbolic_tree(sol.parsed.tree)
    matches_json = []
    for m in raw_matches:
        m_val = _display_val(m.value, got_q)
        worked_node = (
            worked_tree(sol.problem, m.problem)
            if sol.problem is not None and m.problem is not None
            else None
        )
        matches_json.append(
            {
                "label": m.label,
                "value": m_val if math.isfinite(m_val) else None,
                "alternatives": list(m.alternatives),
                "tier": m.tier,
                "worked": worked_node,
            }
        )

    out = {
        "ok": True,
        "verdict": verdict,
        "read_as": sol.parsed.read_as,
        "correct": f"{correct_disp:.6g}",
        "got": got_q.number_text,
        "unit": got_q.unit,
        "right": right_node,
        "right_symbolic": right_sym,
        "matches": matches_json,
        "tried": report.tried,
        "pairs_tried": report.pairs_tried,
        "luck": luck,
        "luck_text": luck_text,
        "read_as_sigfigs": report.read_as_sigfigs,
        "notes": sol.notes,
        "skipped_reason": report.pairs_skipped_reason,
        "stopped_early": report.pairs_stopped_early,
    }
    return json.dumps(out, allow_nan=False)
