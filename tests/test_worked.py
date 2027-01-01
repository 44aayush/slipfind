"""Tests for slipfind.worked, Match.problem, inspect_formula tree, and solve_json worked output."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

from slipfind.api import inspect_formula, solve_json
from slipfind.expr import parse_expr, parse_formula
from slipfind.search import Match
from slipfind.slips import Problem, evaluate_problem, slips
from slipfind.units import parse_quantity
from slipfind.worked import is_angle, right_tree, symbolic_tree, worked_tree


def _eval_worked(node: dict[str, Any]) -> float:
    """Independent small evaluator for JSON worked/right node trees."""
    t = node["t"]
    if t == "num":
        val = float(node["text"])
        if node["exp"] is not None:
            val *= 10.0 ** node["exp"]
        if node["suffix"] == "°":
            val *= math.pi / 180.0
        return val
    if t == "var":
        if node["name"] == "pi":
            return math.pi
        if node["name"] == "e":
            return math.e
        raise AssertionError(f"Unexpected symbolic var {node['name']!r}")
    if t == "neg":
        return -_eval_worked(node["a"])
    if t == "deg":
        return _eval_worked(node["a"]) * math.pi / 180.0
    if t == "add":
        return _eval_worked(node["a"]) + _eval_worked(node["b"])
    if t == "sub":
        return _eval_worked(node["a"]) - _eval_worked(node["b"])
    if t == "mul":
        return _eval_worked(node["a"]) * _eval_worked(node["b"])
    if t == "div":
        return _eval_worked(node["a"]) / _eval_worked(node["b"])
    if t == "pow":
        return _eval_worked(node["a"]) ** _eval_worked(node["b"])
    if t == "call":
        arg = _eval_worked(node["a"])
        fn = node["f"]
        ops = {
            "sin": math.sin,
            "cos": math.cos,
            "tan": math.tan,
            "asin": math.asin,
            "acos": math.acos,
            "atan": math.atan,
            "sinh": math.sinh,
            "cosh": math.cosh,
            "tanh": math.tanh,
            "sqrt": math.sqrt,
            "exp": math.exp,
            "ln": math.log,
            "log10": math.log10,
            "log2": math.log2,
            "abs": abs,
        }
        return ops[fn](arg)
    raise AssertionError(f"Unknown node type {t!r}")


def _any_changed(node: dict[str, Any]) -> bool:
    if node.get("changed"):
        return True
    for key in ("a", "b"):
        if key in node and _any_changed(node[key]):
            return True
    return False


def _collect_changed(node: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if node.get("changed"):
        out.append(node)
        return out
    for key in ("a", "b"):
        if key in node:
            out.extend(_collect_changed(node[key]))
    return out


_BROAD_PROBLEMS: list[tuple[str, dict[str, str], str | None]] = [
    ("m*g*sin(theta)", {"m": "2.5kg", "g": "9.81m/s^2", "theta": "30deg"}, None),
    ("A*cos(w*t)*sin(theta)", {"A": "2", "w": "3", "t": "0.5", "theta": "30deg"}, None),
    ("r*theta + sin(theta)", {"r": "2m", "theta": "30deg"}, None),
    ("A*sin(2*pi*f*t)", {"A": "5", "f": "50Hz", "t": "0.005s"}, None),
    ("V/(R1+R2)", {"V": "12V", "R1": "100ohm", "R2": "220ohm"}, None),
    ("1/(1/R1+1/R2)", {"R1": "100ohm", "R2": "220ohm"}, None),
    ("F/A", {"F": "1.2kN", "A": "8cm^2"}, "MPa"),
    ("n*R*T/V", {"n": "1.4", "R": "8.314", "T": "30degC", "V": "0.01m^3"}, "kPa"),
    ("0.5*m*v^2", {"m": "3kg", "v": "4m/s"}, "J"),
    ("4/3*pi*r^3", {"r": "1.7m"}, None),
    ("pi*d^2/4*v", {"d": "50mm", "v": "2m/s"}, None),
    ("sqrt(a)*sqrt(b) + ln(c) + exp(-d)", {"a": "2", "b": "3", "c": "5", "d": "0.4"}, None),
    ("(-a)^2 + abs(b - c)", {"a": "3", "b": "1.5", "c": "4.2"}, None),
    ("x^2 + (-y)^2", {"x": "-3", "y": "2"}, None),
    ("2*r*acos(1-h/r)", {"r": "0.5", "h": "0.2"}, None),
    ("atan(m*cos(asin(x)))", {"m": "1.3", "x": "0.6"}, "deg"),
    ("asin(n1*sin(t1)/n2)", {"n1": "1.0", "n2": "1.5", "t1": "30deg"}, "deg"),
    ("h*c/lambda - W", {"h": "6.626e-34", "c": "3e8", "lambda": "500nm", "W": "1.9eV"}, None),
    ("1e7*a + 1e-6*b + e", {"a": "2.3", "b": "4.5"}, None),
    ("s/r", {"s": "2m", "r": "1m"}, "deg"),
    ("a + b", {"a": "30deg", "b": "45deg"}, "deg"),
    ("2*asin(x)", {"x": "0.5"}, "deg"),
    ("T*L/(G*J)", {"T": "50N*m", "L": "2m", "G": "80GPa", "J": "5e-8m^4"}, "deg"),
    ("pi*d^2/4", {"d": "5cm"}, "cm^2"),
    ("F*L^3/(3*E*I)", {"F": "10kN", "L": "2m", "E": "200GPa", "I": "5e7mm^4"}, "mm"),
    ("T1*V2/V1", {"T1": "30degC", "V1": "2L", "V2": "3L"}, "degC"),
    ("T1*V2/V1", {"T1": "30degC", "V1": "2L", "V2": "3L"}, "degF"),
    ("T1*V2/V1", {"T1": "77degF", "V1": "2L", "V2": "3L"}, "degF"),
    ("T1*V2/V1", {"T1": "303.15K", "V1": "2L", "V2": "3L"}, "degC"),
    ("p1*V1/V2", {"p1": "2.5barg", "V1": "3L", "V2": "2L"}, "barg"),
    ("p1*V1/V2", {"p1": "30psig", "V1": "3L", "V2": "2L"}, "kPag"),
]


def _shown(p: Problem, si_value: float) -> float:
    """What the worked line must evaluate to: the number printed, or the angle itself."""
    if p.out_unit in ("deg", "°") and is_angle(p.tree):
        return si_value
    return (si_value - p.out_offset) / p.out_factor


@pytest.mark.parametrize("formula,raw_inputs,out_unit_str", _BROAD_PROBLEMS)
def test_worked_evaluator_reproduces_every_slip(
    formula: str, raw_inputs: dict[str, str], out_unit_str: str | None
) -> None:
    tree = parse_expr(formula)
    inputs = {k: parse_quantity(v) for k, v in raw_inputs.items()}
    if out_unit_str is not None:
        gq = parse_quantity("1" + out_unit_str)
        p = Problem(
            tree=tree,
            inputs=inputs,
            out_unit=gq.unit,
            out_factor=gq.factor,
            out_offset=gq.offset,
            out_dim=gq.dim,
            out_power_slips=gq.power_slips,
        )
    else:
        p = Problem(tree=tree, inputs=inputs)

    offset_size = 1e-5 * abs(p.out_offset / p.out_factor) + 1e-12
    r_tree = right_tree(p)
    r_val = _shown(p, evaluate_problem(p))
    assert math.isclose(_eval_worked(r_tree), r_val, rel_tol=1e-4, abs_tol=offset_size)

    count = 0
    for slip in slips(p):
        try:
            expected_val = _shown(slip.problem, evaluate_problem(slip.problem))
        except Exception:
            continue
        count += 1
        w_tree = worked_tree(p, slip.problem)
        got_val = _eval_worked(w_tree)
        if not math.isclose(evaluate_problem(slip.problem), evaluate_problem(p), rel_tol=1e-9):
            assert _any_changed(w_tree), slip.label
        assert math.isclose(got_val, expected_val, rel_tol=1e-4, abs_tol=offset_size), (
            f"Mismatch for formula={formula!r}, slip={slip.label!r}: "
            f"eval(worked)={got_val}, expected={expected_val}"
        )
    assert count > 0


def test_match_problem_default_and_excluded_from_eq_repr() -> None:
    m1 = Match("radian mode", -24.2, 1)
    assert m1.problem is None
    p = Problem(tree=parse_expr("x"), inputs={"x": parse_quantity("1")})
    m2 = Match("radian mode", -24.2, 1, problem=p)
    assert m1 == m2
    assert repr(m1) == repr(m2)


def test_trig_degree_and_radian_worked_nodes() -> None:
    payload = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "m*g*sin(theta)",
                    "inputs": {"m": "2.5kg", "g": "9.81m/s^2", "theta": "30deg"},
                    "got": "-24.2",
                }
            )
        )
    )
    assert payload["ok"] is True
    assert payload["verdict"] == "slip"
    right = payload["right"]
    worked = payload["matches"][0]["worked"]

    # Right has 30° inside sin, worked has 30 rad marked changed
    assert right["b"]["a"]["suffix"] == "°"
    assert not _any_changed(right)

    changed = _collect_changed(worked)
    assert len(changed) == 1
    assert changed[0]["t"] == "num"
    assert changed[0]["text"] == "30"
    assert changed[0]["suffix"] == " rad"
    assert changed[0]["changed"] is True

    # Degree mode wraps radian argument in {"t": "deg", "a": ...}
    deg_payload = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "A*sin(2*pi*f*t)",
                    "inputs": {"A": "5", "f": "50Hz", "t": "0.005s"},
                    "got": "0.137",
                }
            )
        )
    )
    assert deg_payload["verdict"] == "slip"
    deg_worked = deg_payload["matches"][0]["worked"]
    deg_changed = _collect_changed(deg_worked)
    assert len(deg_changed) == 1
    assert deg_changed[0]["t"] == "deg"
    assert deg_changed[0]["changed"] is True


def test_round_out_scale_pi_and_no_diff_rules() -> None:
    # Round node shows as rounded number, changed
    r_payload = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "sqrt(a)*b",
                    "inputs": {"a": "2", "b": "100"},
                    "got": "140.",
                }
            )
        )
    )
    assert r_payload["verdict"] == "slip"
    r_changed = _collect_changed(r_payload["matches"][0]["worked"])
    assert len(r_changed) == 1
    assert r_changed[0] == {"t": "num", "text": "1.4", "exp": None, "suffix": "", "changed": True}

    # out_scale: *1000, /60, neg
    p = Problem(tree=parse_expr("a*b"), inputs={"a": parse_quantity("3"), "b": parse_quantity("4")})

    # Identical problem -> nothing changed
    assert not _any_changed(worked_tree(p, p))

    # out_scale = 1000 -> mul at top, changed
    mul_slip = [s for s in slips(p) if "factor of 1000" in s.label][0]
    w_mul = worked_tree(p, mul_slip.problem)
    assert w_mul["t"] == "mul" and w_mul["changed"] is True and w_mul["b"]["text"] == "1000"

    # out_scale = 1/60 -> div at top, changed
    div_slip = [s for s in slips(p) if "factor of 1/60" in s.label][0]
    w_div = worked_tree(p, div_slip.problem)
    assert w_div["t"] == "div" and w_div["changed"] is True and w_div["b"]["text"] == "60"

    # out_scale = -1 -> neg at top, changed
    neg_slip = [s for s in slips(p) if "wrong sign" in s.label][0]
    w_neg = worked_tree(p, neg_slip.problem)
    assert w_neg["t"] == "neg" and w_neg["changed"] is True

    # pi stays var named pi unless replaced
    p_pi = Problem(tree=parse_expr("2*pi*r"), inputs={"r": parse_quantity("10")})
    rt_pi = right_tree(p_pi)
    assert rt_pi["a"]["b"] == {"t": "var", "name": "pi"}
    pi_slip = [s for s in slips(p_pi) if "pi = 3.14" in s.label][0]
    w_pi = worked_tree(p_pi, pi_slip.problem)
    pi_changed = _collect_changed(w_pi)
    assert len(pi_changed) == 1
    assert pi_changed[0] == {"t": "num", "text": "3.14", "exp": None, "suffix": "", "changed": True}


def _solve(formula: str, inputs: dict[str, str], got: str) -> dict[str, Any]:
    return json.loads(solve_json(json.dumps({"formula": formula, "inputs": inputs, "got": got})))


def test_worked_line_equals_the_value_shown() -> None:
    gas = {"T1": "30degC", "V1": "2L", "V2": "3L"}
    for formula, inputs, got in (
        ("T1*V2/V1", gas, "-181.6degC"),
        ("T1*V2/V1", gas, "18.1575degC"),
        ("p1*V1/V2", {"p1": "2.5barg", "V1": "3L", "V2": "2L"}, "-4.257barg"),
        ("pi*d^2/4", {"d": "5cm"}, "0.19635cm^2"),
        ("s/r", {"s": "2m", "r": "1m"}, "57.3deg"),
    ):
        res = _solve(formula, inputs, got)
        assert res["verdict"] == "slip", (formula, got)
        assert math.isclose(_eval_worked(res["right"]), float(res["correct"]), rel_tol=1e-4)
        for match in res["matches"]:
            assert math.isclose(_eval_worked(match["worked"]), match["value"], rel_tol=1e-4)


def test_close_numbers_keep_their_digits() -> None:
    masses = {"m1": "140.907650", "m2": "140.907596", "c": "931.5"}
    res = _solve("(m1-m2)*c", masses, "-0.0503")
    assert res["verdict"] == "slip"
    assert math.isclose(_eval_worked(res["right"]), 0.050301, rel_tol=1e-4)
    assert _any_changed(res["matches"][0]["worked"])

    res = _solve("c/f", {"c": "299792458", "f": "100"}, "2997924.85")
    assert "transposed digits" in res["matches"][0]["label"]
    changed = _collect_changed(res["matches"][0]["worked"])
    assert [(n["text"], n["exp"]) for n in changed] == [("299792485", None)]


def test_num_formatting_thresholds_and_inspect_tree() -> None:
    p = Problem(
        tree=parse_expr("a + b + c + d"),
        inputs={
            "a": parse_quantity("1e6"),
            "b": parse_quantity("999999"),
            "c": parse_quantity("0.0001"),
            "d": parse_quantity("9.99e-5"),
        },
    )
    rt = right_tree(p)
    # a = 1e6 -> exp=6; b = 999999 -> exp=None; c = 0.0001 -> exp=None; d = 9.99e-5 -> exp=-5
    a_node = rt["a"]["a"]["a"]
    b_node = rt["a"]["a"]["b"]
    c_node = rt["a"]["b"]
    d_node = rt["b"]
    assert a_node == {"t": "num", "text": "1", "exp": 6, "suffix": ""}
    assert b_node == {"t": "num", "text": "999999", "exp": None, "suffix": ""}
    assert c_node == {"t": "num", "text": "0.0001", "exp": None, "suffix": ""}
    assert d_node == {"t": "num", "text": "9.99", "exp": -5, "suffix": ""}

    insp = inspect_formula("P = n*R*T/V")
    assert insp["ok"] is True
    assert insp["target"] == "P"
    assert insp["tree"] == symbolic_tree(parse_formula("P = n*R*T/V").tree)

    sol = json.loads(
        solve_json(
            json.dumps(
                {
                    "formula": "P = n*R*T/V",
                    "inputs": {"n": "1.4", "R": "8.314", "T": "30degC", "V": "0.01"},
                    "got": "34900",
                }
            )
        )
    )
    assert sol["right_symbolic"] == insp["tree"]
    assert sol["read_as_sigfigs"] == 3
    assert sol["verdict"] == "slip"
    assert sol["matches"][0]["label"] == "T: left in degC, not converted to K"


def test_four_web_examples_give_intended_slips() -> None:
    examples = [
        (
            "m*g*sin(theta)",
            {"m": "2.5kg", "g": "9.81m/s^2", "theta": "30deg"},
            "-24.2",
            "calculator was in radian mode",
        ),
        (
            "n*R*T/V",
            {"n": "1.4mol", "R": "8.314J/(mol*K)", "T": "30degC", "V": "0.01m^3"},
            "34900Pa",
            "T: left in degC, not converted to K",
        ),
        (
            "F/A",
            {"F": "1.2kN", "A": "8cm^2"},
            "15000",
            "A: converted cm^2 with 100 instead of 10,000",
        ),
        (
            "V/(R1+R2)",
            {"V": "12V", "R1": "100ohm", "R2": "220ohm"},
            "220.12",
            "typed V/R1+R2 instead of V/(R1+R2)",
        ),
    ]
    for formula, inputs, got, expected_label in examples:
        res = json.loads(solve_json(json.dumps({"formula": formula, "inputs": inputs, "got": got})))
        assert res["ok"] is True
        assert res["verdict"] == "slip"
        assert res["matches"][0]["label"] == expected_label
