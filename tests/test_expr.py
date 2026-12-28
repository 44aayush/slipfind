"""Tests for slipfind.expr."""

import math
import pytest

from slipfind.expr import (
    BinOp,
    FormulaError,
    Round,
    Undefined,
    Var,
    evaluate,
    names_in_expr,
    parse_expr,
    render,
    required_vars,
)


def test_parse_preprocess_and_render() -> None:
    tree = parse_expr("a/(b*c) + x\u00b2 - y\u00b3 \u00d7 2 \u00f7 z \u2212 1")
    rendered = render(tree)
    assert rendered == "a/(b*c)+x^2-y^3*2/z-1"

    assert render(parse_expr("V/(R1+R2)")) == "V/(R1+R2)"
    assert render(parse_expr("(a+b)*c")) == "(a+b)*c"
    assert render(parse_expr("(-a)^2")) == "(-a)^2"
    assert render(parse_expr("-a^2")) == "-a^2"
    assert render(parse_expr("x^(a/b)")) == "x^(a/b)"
    assert render(parse_expr("a-(b+c)")) == "a-(b+c)"
    assert render(parse_expr("a-(b-c)")) == "a-(b-c)"
    assert render(parse_expr("-(a+b)")) == "-(a+b)"
    assert render(parse_expr("a-(-b)")) == "a-(-b)"
    assert render(parse_expr("(a^b)^c")) == "(a^b)^c"
    assert render(parse_expr("a^(b^c)")) == "a^b^c"

    # Full literal precision is preserved
    assert render(parse_expr("F/(96485.3329*n)")) == "F/(96485.3329*n)"

    # Round wrappers do not strip required brackets
    rounded_pow = BinOp("**", Round(BinOp("+", Var("a"), Var("b")), 2), Var("c"))
    assert render(rounded_pow) == "(a+b)^c"
    rounded_sub = BinOp("-", Var("a"), Round(BinOp("+", Var("b"), Var("c")), 2))
    assert render(rounded_sub) == "a-(b+c)"


@pytest.mark.parametrize(
    "formula",
    [
        "a-(b+c)",
        "a-(b-c)",
        "-(a+b)*c",
        "(-a)^2",
        "-a^2",
        "(a^b)^c",
        "a^(b^c)",
        "a/(b*c)",
        "a/(b/c)",
        "V/(R1*C+R2)",
        "sin(a+b)^2",
        "F/(96485.3329*n)",
    ],
)
def test_render_round_trip(formula: str) -> None:
    env = {
        "a": 2.3,
        "b": 1.7,
        "c": 0.9,
        "V": 12.3,
        "R1": 4.1,
        "C": 3.3,
        "R2": 2.7,
        "F": 5.0,
        "n": 3.0,
    }
    t1 = parse_expr(formula)
    t2 = parse_expr(render(t1))
    assert math.isclose(evaluate(t1, env), evaluate(t2, env), rel_tol=1e-12)


def test_lambda_and_constants() -> None:
    tree = parse_expr("2*pi*lambda + e")
    assert names_in_expr(tree) == {"pi", "lambda", "e"}
    assert required_vars(tree) == {"lambda"}
    assert render(tree) == "2*pi*lambda+e"
    val = evaluate(tree, {"lambda": 3.0})
    assert math.isclose(val, 2.0 * math.pi * 3.0 + math.e)

    # User-supplied pi or e overrides built-in constants
    assert math.isclose(evaluate(tree, {"lambda": 1.0, "pi": 3.0, "e": 2.0}), 8.0)


def test_functions_and_angle_modes() -> None:
    assert math.isclose(evaluate(parse_expr("arcsin(0.5)"), {}), math.asin(0.5))
    assert math.isclose(evaluate(parse_expr("arccos(0.5)"), {}), math.acos(0.5))
    assert math.isclose(evaluate(parse_expr("arctan(1)"), {}), math.atan(1.0))
    assert math.isclose(evaluate(parse_expr("ln(e)"), {}), 1.0)
    assert math.isclose(evaluate(parse_expr("log10(100)"), {}), 2.0)
    assert math.isclose(evaluate(parse_expr("log2(8)"), {}), 3.0)
    assert math.isclose(evaluate(parse_expr("sinh(0) + cosh(0) + tanh(0)"), {}), 1.0)
    assert math.isclose(evaluate(parse_expr("abs(-3.5) + sqrt(4) + exp(0)"), {}), 6.5)

    # Mixed degree and radian angles (Finding 1)
    tree = parse_expr("A*cos(w*t)*sin(theta)")
    env = {"A": 2.0, "w": 3.0, "t": 0.5, "theta": math.pi / 6.0}
    deg_env = {"theta": 30.0}
    rad_val = evaluate(tree, env, angle_mode="rad", deg_env=deg_env)
    assert math.isclose(rad_val, 2.0 * math.cos(1.5) * math.sin(30.0))
    deg_val = evaluate(tree, env, angle_mode="deg", deg_env=deg_env)
    assert math.isclose(
        deg_val, 2.0 * math.cos(1.5 * math.pi / 180.0) * math.sin(math.pi / 6.0)
    )

    # Degree input outside trig keeps SI value
    arc_tree = parse_expr("theta*r + sin(theta)")
    arc_env = {"theta": math.pi / 6.0, "r": 2.0}
    assert math.isclose(
        evaluate(arc_tree, arc_env, angle_mode="rad", deg_env={"theta": 30.0}),
        (math.pi / 6.0) * 2.0 + math.sin(30.0),
    )

    # Inverse trig in degree mode cancels inside forward trig
    roundtrip = evaluate(parse_expr("sin(asin(0.5))"), {}, angle_mode="deg", out_is_deg=False)
    assert math.isclose(roundtrip, 0.5)


def test_rejected_syntax_and_node_limits() -> None:
    with pytest.raises(FormulaError, match="ln"):
        parse_expr("log(10)")

    bad_formulas = [
        "",
        "   ",
        "__import__('os')",
        "a.b",
        "(1).__class__",
        "a[0]",
        "'hello'",
        "sin(x=1)",
        "a < b",
        "a and b",
        "[1, 2]",
        "sin(1, 2)",
        "foo(1)",
        "a // b",
        "a % b",
        "0x10",
        "0b10",
        "0o10",
        "a # comment",
        "x" * 1001,
        "+".join(["x"] * 120),  # > 200 AST nodes
        "1" + "-" * 300 + "x",  # nested unary minus > 200 nodes, no RecursionError
    ]
    for bad in bad_formulas:
        with pytest.raises(FormulaError):
            parse_expr(bad)


def test_undefined_and_overflow() -> None:
    with pytest.raises(Undefined):
        evaluate(parse_expr("1/0"), {})
    with pytest.raises(Undefined):
        evaluate(parse_expr("sqrt(-1)"), {})
    with pytest.raises(Undefined):
        evaluate(parse_expr("(-2)^0.5"), {})
    with pytest.raises(Undefined):
        evaluate(parse_expr("ln(0)"), {})
    with pytest.raises(Undefined):
        evaluate(parse_expr("9^9^9^9"), {})
