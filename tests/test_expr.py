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


def test_parse_formula_equations_and_implicit_mul() -> None:
    from slipfind.expr import names_in_order, parse_formula

    # Plain formula keeps read_as None
    pf_plain = parse_formula("m*g*sin(theta)")
    assert pf_plain.read_as is None
    assert pf_plain.target is None
    assert names_in_order(pf_plain.tree) == ["m", "g", "theta"]

    # Equations
    pf_eq1 = parse_formula("F = m*a")
    assert pf_eq1.target == "F"
    assert pf_eq1.read_as == "m*a"
    pf_eq2 = parse_formula("m*a = F")
    assert pf_eq2.target == "F"
    assert pf_eq2.read_as == "m*a"

    for bad_eq in ("F = F*m", "P*V = n*R*T", "a = b = c", "x == 1", "x <= 1", "x >= 1", "x := 1"):
        with pytest.raises(FormulaError):
            parse_formula(bad_eq)

    # Implicit multiplication
    assert parse_formula("2x").read_as == "2*x"
    assert parse_formula("2 pi r").read_as == "2*pi*r"
    assert parse_formula("2(x+1)").read_as == "2*(x+1)"
    assert parse_formula("(a+b)(c+d)").read_as == "(a+b)*(c+d)"
    assert parse_formula("(a+b)x").read_as == "(a+b)*x"
    assert parse_formula("sin(x)cos(x)").read_as == "sin(x)*cos(x)"
    assert parse_formula("m g h").read_as == "m*g*h"
    assert parse_formula("m(v+1)").read_as == "m*(v+1)"
    assert parse_formula("R1(a+b)").read_as == "R1*(a+b)"
    assert parse_formula("pi(a+b)").read_as == "pi*(a+b)"
    assert parse_formula("lambda(a+b)").read_as == "lambda*(a+b)"
    assert parse_formula("\u03b8(a+b)").read_as == "\u03b8*(a+b)"

    # Number forms: 1_000, .5, 2., 2e3, 2e, 2j, sci notation
    assert evaluate(parse_expr("1_000 + .5 + 2."), {}) == 1002.5
    assert evaluate(parse_expr("2e3"), {}) == 2000.0
    assert parse_formula("2e").read_as == "2*e"
    assert parse_formula("2j").read_as == "2*j"
    pf_sci = parse_formula("1.2\u00d710\u207b\u00b3*x")
    assert pf_sci.read_as is not None
    assert math.isclose(evaluate(pf_sci.tree, {"x": 1000.0}), 1.2)
    assert math.isclose(evaluate(parse_expr("1.2x10^3"), {}), 1200.0)

    # Unicode pi, sqrt, dot, superscripts
    assert parse_formula("2\u03c0r").read_as == "2*pi*r"
    assert parse_formula("\u221a(a+b)").read_as == "sqrt(a+b)"
    assert evaluate(parse_expr("a\u22c5b"), {"a": 3.0, "b": 4.0}) == 12.0
    assert evaluate(parse_expr("x\u2074"), {"x": 2.0}) == 16.0
    assert evaluate(parse_expr("s\u207b\u00b9"), {"s": 4.0}) == 0.25

    # Valid non-ambiguous division/powers with products
    assert parse_formula("1/2 m v^2").read_as == "1/2*m*v^2"
    assert parse_formula("4/3 pi r^3").read_as == "4/3*pi*r^3"
    assert parse_formula("v^2 sin(theta)").read_as == "v^2*sin(theta)"
    assert parse_formula("x\u00b2y").read_as == "x^2*y"
    assert parse_formula("x^2(y+1)").read_as == "x^2*(y+1)"

    # Ambiguous cases must raise FormulaError showing both readings
    for ambig in ("1/2x", "a/b c", "a/2(b+c)", "1/2/3 x", "x^1/2 y", "e^2x", "x^2y"):
        with pytest.raises(FormulaError, match="ambiguous"):
            parse_formula(ambig)

    # Function errors
    with pytest.raises(FormulaError, match="foo\\*\\("):
        parse_formula("foo(x)")
    with pytest.raises(FormulaError, match="sin"):
        parse_formula("Sin(x)")
    with pytest.raises(FormulaError, match="sin\\(30\\)"):
        parse_formula("sin 30")
    with pytest.raises(FormulaError, match="sin\\(theta\\)"):
        parse_formula("sin theta")
    with pytest.raises(FormulaError, match="sin\\(x\\)\\)\\^2"):
        parse_formula("sin^2(x)")
    with pytest.raises(FormulaError, match="asin"):
        parse_formula("sin^-1(x)")

    # Friendly errors for comma, brackets, keywords, syntax
    with pytest.raises(FormulaError, match="decimal point"):
        parse_formula("3,5 + x")
    with pytest.raises(FormulaError, match="missing '\\)'"):
        parse_formula("sin(x + 1")
    with pytest.raises(FormulaError, match="missing '\\('"):
        parse_formula("x + 1)")
    with pytest.raises(FormulaError):
        parse_formula("x if y else z")
    with pytest.raises(FormulaError) as exc_info:
        parse_formula("2 + * 3")
    assert "invalid syntax" not in str(exc_info.value).lower()
