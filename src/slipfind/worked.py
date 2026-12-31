"""Build JSON expression trees for formula previews and worked-slip diffs."""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

from slipfind.expr import (
    INV_TRIG_FUNCS,
    TRIG_FUNCS,
    BinOp,
    Call,
    Expr,
    FormulaError,
    Num,
    Round,
    UnaryNeg,
    Var,
    _eval_node,
    round_sig,
)
from slipfind.slips import Problem

_BINOP_TYPES: dict[str, str] = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "/": "div",
    "**": "pow",
}


def _digit_count(text: str) -> int:
    """Digits needed to write a number, e.g. 3 for '0.0145' and 1 for '1000.0'."""
    mantissa = text.lower().split("e", 1)[0]
    return len("".join(ch for ch in mantissa if "0" <= ch <= "9").strip("0"))


def format_num(value: float, typed_digits: int = 0) -> tuple[str, int | None]:
    """Format a finite float, returning (mantissa_text, exp|None).

    Short numbers are shown in full. Others get 6 significant figures, or as many
    as the student typed, so that two close inputs do not end up looking equal.
    """
    if value == 0.0:
        return "0", None
    digits = max(6, min(typed_digits, 15))
    exact = _digit_count(repr(value))
    if exact <= max(9, digits):
        digits = max(digits, exact)
    s = f"{value:.{digits}g}"
    if "e" in s or "E" in s:
        mant, exp_str = s.lower().split("e", 1)
        return mant, int(exp_str)
    return s, None


def _num_node(value: float, suffix: str = "", typed_digits: int = 0) -> dict[str, Any]:
    text, exp = format_num(value, typed_digits)
    return {"t": "num", "text": text, "exp": exp, "suffix": suffix}


def _value_node(value: float, suffix: str = "", typed_digits: int = 0) -> dict[str, Any]:
    """A number node that also carries its exact value ("v") until the trees are compared."""
    return {**_num_node(value, suffix, typed_digits), "v": value}


def _without_values(node: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _without_values(val) if isinstance(val, dict) else val
        for key, val in node.items()
        if key != "v"
    }


def _constant_digits(value: float) -> int:
    """A constant such as 299792458 is shown as typed; 22/7 worked out is not."""
    digits = _digit_count(repr(value))
    return digits if digits <= 12 else 0


def symbolic_tree(node: Expr) -> dict[str, Any]:
    """Return a plain JSON node tree preserving variable names for formula preview."""
    if isinstance(node, Num):
        return _num_node(node.value, typed_digits=_constant_digits(node.value))
    if isinstance(node, Var):
        return {"t": "var", "name": node.name}
    if isinstance(node, UnaryNeg):
        return {"t": "neg", "a": symbolic_tree(node.operand)}
    if isinstance(node, BinOp):
        op_type = _BINOP_TYPES.get(node.op)
        if op_type is None:
            raise FormulaError(f"Unsupported operator '{node.op}'")
        return {
            "t": op_type,
            "a": symbolic_tree(node.left),
            "b": symbolic_tree(node.right),
        }
    if isinstance(node, Call):
        return {"t": "call", "f": node.func, "a": symbolic_tree(node.arg)}
    if isinstance(node, Round):
        return symbolic_tree(node.arg)
    raise FormulaError(f"Unsupported AST node: {type(node).__name__}")


def _contains_deg_var(node: Expr, deg_env: Mapping[str, float]) -> bool:
    if isinstance(node, Var):
        return node.name in deg_env
    if isinstance(node, Num):
        return False
    if isinstance(node, UnaryNeg):
        return _contains_deg_var(node.operand, deg_env)
    if isinstance(node, Round):
        return _contains_deg_var(node.arg, deg_env)
    if isinstance(node, Call):
        if node.func in TRIG_FUNCS or node.func in INV_TRIG_FUNCS:
            return False
        return _contains_deg_var(node.arg, deg_env)
    if isinstance(node, BinOp):
        return _contains_deg_var(node.left, deg_env) or _contains_deg_var(
            node.right, deg_env
        )
    return False


def _build_value_tree(
    node: Expr,
    p: Problem,
    env: Mapping[str, float],
    deg_env: Mapping[str, float],
    out_is_deg: bool,
    in_forward_trig: bool,
    plain_deg_vars: bool,
) -> dict[str, Any]:
    if isinstance(node, Num):
        return _value_node(node.value, typed_digits=_constant_digits(node.value))

    if isinstance(node, Var):
        typed = _digit_count(p.inputs[node.name].number_text) if node.name in p.inputs else 0
        if in_forward_trig and node.name in deg_env:
            raw_deg = float(deg_env[node.name])
            if plain_deg_vars:
                return _value_node(raw_deg, typed_digits=typed)
            suffix = " rad" if p.angle_mode == "rad" else "°"
            return _value_node(raw_deg, suffix, typed)
        if node.name in env:
            return _value_node(float(env[node.name]), typed_digits=typed)
        if node.name in ("pi", "e"):
            return {"t": "var", "name": node.name}
        raise FormulaError(f"Missing variable '{node.name}'")

    if isinstance(node, Round):
        raw_val = _eval_node(
            node.arg,
            env,
            p.trig_scale,
            p.angle_mode,
            deg_env,
            out_is_deg,
            in_forward_trig,
        )
        return _value_node(round_sig(raw_val, node.sigfigs))

    if isinstance(node, UnaryNeg):
        return {
            "t": "neg",
            "a": _build_value_tree(
                node.operand,
                p,
                env,
                deg_env,
                out_is_deg,
                in_forward_trig,
                plain_deg_vars,
            ),
        }

    if isinstance(node, BinOp):
        op_type = _BINOP_TYPES.get(node.op)
        if op_type is None:
            raise FormulaError(f"Unsupported operator '{node.op}'")
        return {
            "t": op_type,
            "a": _build_value_tree(
                node.left,
                p,
                env,
                deg_env,
                out_is_deg,
                in_forward_trig,
                plain_deg_vars,
            ),
            "b": _build_value_tree(
                node.right,
                p,
                env,
                deg_env,
                out_is_deg,
                in_forward_trig,
                plain_deg_vars,
            ),
        }

    if isinstance(node, Call):
        fn = node.func
        if fn in TRIG_FUNCS:
            if p.angle_mode == "deg":
                if isinstance(node.arg, Var) and node.arg.name in deg_env:
                    arg_node = _build_value_tree(
                        node.arg, p, env, deg_env, out_is_deg, True, False
                    )
                else:
                    use_plain = _contains_deg_var(node.arg, deg_env)
                    inner = _build_value_tree(
                        node.arg, p, env, deg_env, out_is_deg, True, use_plain
                    )
                    arg_node = {"t": "deg", "a": inner}
            else:
                arg_node = _build_value_tree(
                    node.arg, p, env, deg_env, out_is_deg, True, False
                )
            return {"t": "call", "f": fn, "a": arg_node}

        if fn in INV_TRIG_FUNCS:
            arg_node = _build_value_tree(
                node.arg, p, env, deg_env, out_is_deg, False, False
            )
            call_node: dict[str, Any] = {"t": "call", "f": fn, "a": arg_node}
            if p.angle_mode == "rad" and out_is_deg and not in_forward_trig:
                return {"t": "deg", "a": call_node}
            if p.angle_mode == "deg" and not (out_is_deg and not in_forward_trig):
                return {
                    "t": "mul",
                    "a": call_node,
                    "b": {
                        "t": "div",
                        "a": _value_node(180.0),
                        "b": {"t": "var", "name": "pi"},
                    },
                }
            return call_node

        arg_node = _build_value_tree(
            node.arg,
            p,
            env,
            deg_env,
            out_is_deg,
            in_forward_trig,
            plain_deg_vars,
        )
        return {"t": "call", "f": fn, "a": arg_node}

    raise FormulaError(f"Unsupported AST node: {type(node).__name__}")


def _problem_value_tree(p: Problem) -> dict[str, Any]:
    env = {name: q.value for name, q in p.inputs.items()}
    deg_env = {name: q.raw for name, q in p.inputs.items() if q.unit in ("deg", "°")}
    out_is_deg = p.out_unit in ("deg", "°")
    return _build_value_tree(p.tree, p, env, deg_env, out_is_deg, False, False)


def right_tree(p: Problem) -> dict[str, Any]:
    """Build the value-substituted JSON node tree for the unslipped Problem.

    Like worked_tree, it evaluates to the number shown in the answer's own unit.
    """
    return _without_values(_in_answer_unit(_problem_value_tree(p), p))


def _diff_nodes(right_node: dict[str, Any], slipped_node: dict[str, Any]) -> dict[str, Any]:
    rt = right_node["t"]
    st = slipped_node["t"]
    if rt != st:
        return {**slipped_node, "changed": True}

    if st == "num":
        if right_node["suffix"] == slipped_node["suffix"] and math.isclose(
            right_node["v"], slipped_node["v"], rel_tol=1e-12, abs_tol=0.0
        ):
            return dict(slipped_node)
        return {**slipped_node, "changed": True}

    if st == "var":
        if right_node["name"] == slipped_node["name"]:
            return dict(slipped_node)
        return {**slipped_node, "changed": True}

    if st in ("neg", "deg"):
        return {"t": st, "a": _diff_nodes(right_node["a"], slipped_node["a"])}

    if st == "call":
        if right_node["f"] != slipped_node["f"]:
            return {**slipped_node, "changed": True}
        return {
            "t": "call",
            "f": slipped_node["f"],
            "a": _diff_nodes(right_node["a"], slipped_node["a"]),
        }

    return {
        "t": st,
        "a": _diff_nodes(right_node["a"], slipped_node["a"]),
        "b": _diff_nodes(right_node["b"], slipped_node["b"]),
    }


def _apply_out_scale(inner: dict[str, Any], out_scale: float) -> dict[str, Any]:
    if out_scale == 1.0:
        return inner
    neg = out_scale < 0.0
    abs_scale = abs(out_scale)
    if abs_scale == 1.0:
        return {"t": "neg", "a": inner, "changed": True}
    if abs_scale < 1.0:
        inv = 1.0 / abs_scale
        rounded_inv = round(inv)
        if rounded_inv >= 2 and math.isclose(inv, rounded_inv, rel_tol=1e-9, abs_tol=0.0):
            scaled: dict[str, Any] = {
                "t": "div",
                "a": inner,
                "b": _value_node(float(rounded_inv)),
            }
        else:
            scaled = {"t": "mul", "a": inner, "b": _value_node(abs_scale)}
    else:
        scaled = {"t": "mul", "a": inner, "b": _value_node(abs_scale)}
    if neg:
        return {"t": "neg", "a": scaled, "changed": True}
    return {**scaled, "changed": True}


def is_angle(node: Expr) -> bool:
    """True when the expression reads as an angle: asin(0.5) = 30 deg holds as it stands,
    while s/r = 2 needs converting before it can be called 114.6 deg."""
    if isinstance(node, Call):
        return node.func in INV_TRIG_FUNCS
    if isinstance(node, UnaryNeg):
        return is_angle(node.operand)
    if isinstance(node, Round):
        return False
    if isinstance(node, BinOp):
        if node.op in ("+", "-"):
            return is_angle(node.left) and is_angle(node.right)
        if node.op == "*":
            return (isinstance(node.left, Num) and is_angle(node.right)) or (
                is_angle(node.left) and isinstance(node.right, Num)
            )
        if node.op == "/":
            return is_angle(node.left) and isinstance(node.right, Num)
    return False


def _in_answer_unit(inner: dict[str, Any], p: Problem) -> dict[str, Any]:
    """Turn an SI expression into the answer's unit, mirroring evaluate_problem."""
    if p.out_unit in ("deg", "°") and is_angle(p.tree):
        return _apply_out_scale(inner, p.out_scale)
    node = inner
    left_as_is = p.no_out_offset and p.raw_out
    if p.out_offset != 0.0 and not p.no_out_offset:
        node = {"t": "sub", "a": node, "b": _value_node(p.out_offset)}
    if p.out_factor != 1.0 and not (p.out_offset != 0.0 and left_as_is):
        node = {"t": "mul", "a": node, "b": _value_node(1.0 / p.out_factor)}
    node = _apply_out_scale(node, p.out_scale)
    if p.no_out_offset and p.out_dim == "temperature" and not p.raw_out:
        shift = (273.15 - p.out_offset) / p.out_factor
        if p.out_offset != 0.0 and abs(shift) > 1e-9:
            node = {"t": "add", "a": node, "b": _value_node(shift)}
    return node


def _any_changed(node: dict[str, Any]) -> bool:
    return bool(node.get("changed")) or any(
        _any_changed(child) for child in node.values() if isinstance(child, dict)
    )


def worked_tree(right: Problem, slipped: Problem) -> dict[str, Any]:
    """Build the slipped expression, marking the nodes that differ from the right one."""
    inner = _diff_nodes(_problem_value_tree(right), _problem_value_tree(slipped))
    node = _in_answer_unit(inner, slipped)
    if not _any_changed(node) and (right.no_out_offset, right.raw_out) != (
        slipped.no_out_offset,
        slipped.raw_out,
    ):
        node = {**node, "changed": True}
    return _without_values(node)
