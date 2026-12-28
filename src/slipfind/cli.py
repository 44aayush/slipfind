"""Command-line interface for slipfind."""

from __future__ import annotations

import keyword
import math
import sys
import unicodedata

from slipfind import __version__
from slipfind.expr import (
    INV_TRIG_FUNCS,
    Call,
    FormulaError,
    Undefined,
    names_in_expr,
    parse_expr,
    required_vars,
)
from slipfind.search import Match, Report, diagnose, tolerance_from_text
from slipfind.slips import Problem
from slipfind.units import Quantity, UnitError, parse_quantity

DEFAULT_TOP_MATCHES = 5

_HELP_TEXT = """Usage: slipfind FORMULA NAME=VALUE... --got NUMBER[unit] [--all]

Options:
  --got NUMBER[unit]  Student answer to diagnose
  --all               Show all matching slips (default: top 5)
  --version           Show version and exit
  -h, --help          Show this help message and exit
"""


class _UsageError(ValueError):
    """Raised for invalid CLI arguments or inputs."""


def _is_valid_var_name(name: str) -> bool:
    if name == "lambda":
        return True
    return name.isidentifier() and not keyword.iskeyword(name)


def _parse_args(argv: list[str]) -> tuple[str, dict[str, str], str, bool]:
    formula: str | None = None
    raw_assignments: list[str] = []
    got_text: str | None = None
    show_all = False

    i = 0
    end_of_options = False
    while i < len(argv):
        arg = argv[i]
        if not end_of_options and arg == "--":
            end_of_options = True
            i += 1
            continue
        if not end_of_options and arg in ("-h", "--help"):
            print(_HELP_TEXT, end="")
            raise SystemExit(0)
        if not end_of_options and arg == "--version":
            print(f"slipfind {__version__}")
            raise SystemExit(0)
        if not end_of_options and arg == "--all":
            show_all = True
            i += 1
            continue
        if not end_of_options and arg == "--got":
            if i + 1 >= len(argv):
                raise _UsageError("--got requires a value")
            if got_text is not None:
                raise _UsageError("--got specified more than once")
            got_text = argv[i + 1]
            i += 2
            continue
        if not end_of_options and arg.startswith("--got="):
            if got_text is not None:
                raise _UsageError("--got specified more than once")
            got_text = arg[len("--got=") :]
            i += 1
            continue
        if not end_of_options and arg.startswith("--"):
            raise _UsageError(f"unknown option: {arg}")
        if not end_of_options and arg.startswith("-") and formula is not None and "=" not in arg:
            raise _UsageError(f"unknown option: {arg}")

        if formula is None:
            formula = arg
        else:
            raw_assignments.append(arg)
        i += 1

    if formula is None:
        raise _UsageError("missing FORMULA")
    if got_text is None:
        raise _UsageError("--got is required")

    assignments: dict[str, str] = {}
    for item in raw_assignments:
        if "=" not in item:
            raise _UsageError(f"expected NAME=VALUE, got '{item}'")
        raw_name, val_str = item.split("=", 1)
        name = unicodedata.normalize("NFKC", raw_name)
        if not _is_valid_var_name(name):
            raise _UsageError(f"invalid variable name '{raw_name}'")
        if name in assignments:
            raise _UsageError(f"duplicate input '{name}'")
        assignments[name] = val_str

    return formula, assignments, got_text, show_all


def _fmt_si(si_val: float, got: Quantity) -> str:
    if got.unit is not None:
        disp = (si_val - got.offset) / got.factor
        return f"{disp:.6g} {got.unit}"
    return f"{si_val:.6g}"


def _fmt_luck(luck: float) -> str:
    if luck < 0.01:
        return "less than 0.01"
    if luck >= 100.0:
        return f"about {luck:.0f}"
    return f"about {luck:.2g}"


def _print_matches(matches: list[Match], got: Quantity, show_all: bool) -> None:
    shown = matches if show_all else matches[:DEFAULT_TOP_MATCHES]
    for idx, m in enumerate(shown, start=1):
        print(f"  {idx}. {m.label}  ({_fmt_si(m.value, got)})")
        if m.alternatives:
            alts = "; ".join(m.alternatives[:3])
            print(f"     same number: {alts}")
    if not show_all and len(matches) > DEFAULT_TOP_MATCHES:
        extra = len(matches) - DEFAULT_TOP_MATCHES
        print(f"  ... {extra} more (pass --all to show all)")


def _check_ambiguous_unit_note(q: Quantity, raw_text: str) -> str | None:
    stripped = raw_text.strip()
    if q.dim == "charge" and q.unit == "C" and stripped.endswith("C"):
        return f"Note: read {stripped} as coulombs; write {q.number_text}degC for Celsius"
    if q.dim == "capacitance" and q.unit == "F" and stripped.endswith("F"):
        return f"Note: read {stripped} as farads; write {q.number_text}degF for Fahrenheit"
    return None


def _print_report(
    report: Report,
    got: Quantity,
    tolerance: float,
    show_all: bool,
    is_angle: bool,
) -> int:
    got_disp = f"{got.number_text} {got.unit}" if got.unit is not None else got.number_text
    print(f"Formula gives  {_fmt_si(report.correct, got)}")
    print(f"You got        {got_disp}")
    print()

    if got.unit is None and is_angle:
        deg_val = report.correct * 180.0 / math.pi
        if math.isfinite(deg_val) and abs(deg_val - got.value) <= tolerance + 1e-9 * abs(got.value):
            print("Your number is the formula's answer in degrees; the formula itself gives radians.")
            print("Write --got with deg to compare them directly.")
            return 0

    if report.matches_formula:
        print("Your number matches the formula.")
        return 0

    if report.singles:
        noun = "slip gives" if len(report.singles) == 1 else "slips give"
        print(f"{len(report.singles)} {noun} your number:")
        _print_matches(report.singles, got, show_all)
        print()
        if report.expected_luck is None:
            print(f"Tried {report.tried} slips.")
            print("Too few digits to judge luck: treat these as hints.")
        else:
            print(
                f"Tried {report.tried} slips. Expect {_fmt_luck(report.expected_luck)} to match by luck."
            )
            if report.expected_luck > 0.5:
                print(
                    "That is high: treat these as hints, and give more digits if you have them."
                )
        return 0

    print("No single slip gives your number.")
    if report.pairs:
        print()
        noun = "pair of slips gives" if len(report.pairs) == 1 else "pairs of slips give"
        print(f"{len(report.pairs)} {noun} your number:")
        _print_matches(report.pairs, got, show_all=True)
        print()
        if report.pairs_stopped_early:
            print("Pair search stopped early.")
        if report.pair_expected_luck is None:
            print(f"Tried {report.pairs_tried} pairs.")
            print("Too few digits to judge luck: treat these as hints.")
        else:
            print(
                f"Tried {report.pairs_tried} pairs. "
                f"Expect {_fmt_luck(report.pair_expected_luck)} to match by luck."
            )
        return 0

    if report.pairs_stopped_early:
        print("Pair search stopped early.")
    if report.pairs_skipped_reason:
        print(report.pairs_skipped_reason)
    else:
        print(f"Tried {report.tried} single slips and {report.pairs_tried} pairs.")
    print("The slip may be in the formula itself, or one slipfind does not know.")
    return 1


def main(argv: list[str] | None = None) -> int:
    """CLI entry point returning exit status 0 (found/match), 1 (none), or 2 (error)."""
    args = sys.argv[1:] if argv is None else argv
    try:
        formula, raw_assignments, got_text, show_all = _parse_args(args)
        tree = parse_expr(formula)

        used_names = names_in_expr(tree)
        req_names = required_vars(tree)

        missing = sorted(req_names - set(raw_assignments))
        if missing:
            raise _UsageError(f"missing input(s): {', '.join(missing)}")

        extra = sorted(set(raw_assignments) - used_names)
        if extra:
            raise _UsageError(f"input(s) not in formula: {', '.join(extra)}")

        inputs: dict[str, Quantity] = {}
        unit_notes: list[str] = []
        for name, val_str in raw_assignments.items():
            try:
                q = parse_quantity(val_str)
            except UnitError as exc:
                raise _UsageError(f"{name}: {exc}") from exc
            inputs[name] = q
            note = _check_ambiguous_unit_note(q, val_str)
            if note is not None:
                unit_notes.append(note)

        try:
            got = parse_quantity(got_text)
        except UnitError as exc:
            raise _UsageError(f"--got: {exc}") from exc

        got_note = _check_ambiguous_unit_note(got, got_text)
        if got_note is not None:
            unit_notes.append(got_note)

        for note in unit_notes:
            print(note)

        tolerance = tolerance_from_text(got.number_text, got.factor)
        problem = Problem(
            tree=tree,
            inputs=inputs,
            out_unit=got.unit,
            out_factor=got.factor,
            out_offset=got.offset,
            out_dim=got.dim,
        )
        try:
            report = diagnose(problem, got.value, tolerance)
        except Undefined as exc:
            raise _UsageError("the formula has no finite value with these inputs") from exc
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    except (_UsageError, FormulaError, UnitError) as exc:
        print(f"slipfind: {exc}", file=sys.stderr)
        return 2

    is_angle = isinstance(tree, Call) and tree.func in INV_TRIG_FUNCS
    return _print_report(report, got, tolerance, show_all, is_angle)
