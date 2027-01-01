"""Command-line interface for slipfind."""

from __future__ import annotations

import errno
import os
import sys
import unicodedata

from slipfind import __version__
from slipfind.api import InputError, Solution, format_luck, is_valid_var_name, solve
from slipfind.search import Match
from slipfind.units import Quantity

DEFAULT_TOP_MATCHES = 5

_HELP_TEXT = """Usage: slipfind FORMULA NAME=VALUE... --got NUMBER[unit] [--all]

Options:
  --got NUMBER[unit]  Student answer to diagnose
  --all               Show all matching slips (default: top 5)
  --version           Show version and exit
  -h, --help          Show this help message and exit

Exit codes:
  0  Slip found or number matches
  1  No slip found
  2  Input problem
  3  Internal error
"""


class _UsageError(ValueError):
    """Raised for invalid CLI arguments or inputs."""


def _configure_streams() -> None:
    has_io_encoding = bool(os.environ.get("PYTHONIOENCODING"))
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            is_tty = bool(stream.isatty())
        except Exception:
            is_tty = False
        try:
            if not is_tty and not has_io_encoding:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            else:
                reconfigure(errors="backslashreplace")
        except Exception:
            pass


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
        if not is_valid_var_name(name):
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


def _print_solution(sol: Solution, show_all: bool) -> int:
    report = sol.report
    got = sol.got

    for note in sol.notes:
        print(note)

    if sol.parsed.read_as is not None:
        print(f"Read formula as  {sol.parsed.read_as}")

    got_disp = f"{got.number_text} {got.unit}" if got.unit is not None else got.number_text
    print(f"Formula gives  {_fmt_si(report.correct, got)}")
    print(f"You got        {got_disp}")
    print()

    if report.read_as_sigfigs is not None:
        print(
            f"Read {got.number_text} as rounded to {report.read_as_sigfigs} significant figures. "
            f"If the zeros are exact, write {got.number_text}. with a decimal point."
        )

    if sol.matches_degrees:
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
                f"Tried {report.tried} slips. Expect {format_luck(report.expected_luck)} to match by luck."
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
                f"Expect {format_luck(report.pair_expected_luck)} to match by luck."
            )
        return 0

    if report.pairs_stopped_early:
        print("Pair search stopped early.")
    if report.pairs_skipped_reason:
        print(report.pairs_skipped_reason)
    else:
        print(f"Tried {report.tried} single slips and {report.pairs_tried} pairs.")
    if sol.looser_sigfigs:
        sf_list = " or ".join(str(sf) for sf in sol.looser_sigfigs)
        print(f"Also tried {got.number_text} as rounded to {sf_list} significant figures.")
    print("The slip may be in the formula itself, or one slipfind does not know.")
    return 1


def _silence_stdout() -> None:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except Exception:
        pass


def _internal_error(exc: Exception) -> int:
    try:
        print(f"slipfind: internal error: {exc}", file=sys.stderr)
    except Exception:
        pass
    return 3


def main(argv: list[str] | None = None) -> int:
    """CLI entry point returning 0 (found/match), 1 (none), 2 (input error), or 3 (internal)."""
    _configure_streams()
    args = sys.argv[1:] if argv is None else argv
    code = 0
    try:
        try:
            formula, raw_assignments, got_text, show_all = _parse_args(args)
            sol = solve(formula, raw_assignments, got_text)
            code = _print_solution(sol, show_all)
            if sys.stdout is not None:
                sys.stdout.flush()
            return code
        except SystemExit as exc:
            if sys.stdout is not None:
                sys.stdout.flush()
            return int(exc.code) if isinstance(exc.code, int) else 0
    except OSError as exc:
        _silence_stdout()
        # Windows reports a closed pipe as EINVAL.
        if isinstance(exc, BrokenPipeError) or (
            sys.platform == "win32" and exc.errno == errno.EINVAL
        ):
            return code
        return _internal_error(exc)
    except _UsageError as exc:
        print(f"slipfind: {exc}", file=sys.stderr)
        return 2
    except InputError as exc:
        msg = f"--got: {exc.message}" if exc.field == "got" else exc.message
        print(f"slipfind: {msg}", file=sys.stderr)
        return 2
    except Exception as exc:
        _silence_stdout()
        return _internal_error(exc)
