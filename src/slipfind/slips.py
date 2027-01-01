"""Slip generation and problem representation."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
import math
import re

from slipfind.expr import (
    INV_TRIG_FUNCS,
    TRIG_FUNCS,
    BinOp,
    Call,
    Expr,
    Num,
    Round,
    UnaryNeg,
    Undefined,
    Var,
    evaluate,
    names_in_expr,
    render,
)
from slipfind.units import PowerSlip, Quantity

_RADIUS_DIAMETER_RE = re.compile(r"^(?:r|d|D|radius|diameter|dia|rad)(?:[0-9]+|_.*)?$")
_STEM_RE = re.compile(r"^([^\W\d_]+?)(?:[0-9].*|_.*)?$")

_ALL_TRIG = TRIG_FUNCS | INV_TRIG_FUNCS


@dataclass(frozen=True)
class Problem:
    """A formula evaluation problem with input quantities and mode/scale state."""

    tree: Expr
    inputs: Mapping[str, Quantity]
    trig_scale: float = 1.0
    out_scale: float = 1.0
    out_unit: str | None = None
    angle_mode: str | None = None
    out_factor: float = 1.0
    out_offset: float = 0.0
    # Student never added the offset, so never subtracted it from the answer either.
    no_out_offset: bool = False
    out_dim: str | None = None
    # The bare result is read directly in the --got unit.
    raw_out: bool = False
    out_power_slips: tuple[PowerSlip, ...] = ()


@dataclass(frozen=True)
class Slip:
    """A candidate student slip with plain-English label, mutated Problem, and tier (1-3)."""

    label: str
    problem: Problem
    tier: int


def evaluate_problem(p: Problem) -> float:
    """Evaluate a Problem in SI units (mapping no-offset slips to the --got SI frame)."""
    env = {name: q.value for name, q in p.inputs.items()}
    deg_env = {
        name: q.raw for name, q in p.inputs.items() if q.unit in ("deg", "\u00b0")
    }
    out_is_deg = p.out_unit in ("deg", "\u00b0")
    raw_res = evaluate(
        p.tree,
        env,
        trig_scale=p.trig_scale,
        angle_mode=p.angle_mode,
        deg_env=deg_env,
        out_is_deg=out_is_deg,
    )
    if p.out_offset == 0.0:
        res = raw_res * p.out_scale
    elif p.no_out_offset:
        disp = (raw_res if p.raw_out else raw_res / p.out_factor) * p.out_scale
        # A Celsius result never raised to K is still converted properly to degF.
        celsius = p.out_dim == "temperature" and not p.raw_out
        res = disp * p.out_factor + (273.15 if celsius else p.out_offset)
    else:
        disp = ((raw_res - p.out_offset) / p.out_factor) * p.out_scale
        res = disp * p.out_factor + p.out_offset
    if not math.isfinite(res):
        raise Undefined("Scaled result is not finite")
    return res


def _var_stem(name: str) -> str | None:
    match = _STEM_RE.match(name)
    return match.group(1) if match else None


def _is_const_expr(node: Expr, inputs: Mapping[str, Quantity]) -> bool:
    for name in names_in_expr(node):
        if name in inputs or name not in ("pi", "e"):
            return False
    return True


def _const_value_is_one(node: Expr) -> bool:
    try:
        return math.isclose(evaluate(node, {}), 1.0, rel_tol=1e-12, abs_tol=0.0)
    except Undefined:
        return False


def _flatten_mul(node: Expr) -> list[Expr]:
    if isinstance(node, BinOp) and node.op == "*":
        return _flatten_mul(node.left) + _flatten_mul(node.right)
    return [node]


def _push_div_left(denom: Expr, numerator: Expr) -> Expr:
    if isinstance(denom, BinOp) and denom.op in ("+", "-"):
        return BinOp(denom.op, _push_div_left(denom.left, numerator), denom.right)
    if isinstance(denom, BinOp) and denom.op == "*":
        factors = _flatten_mul(denom)
        rebuilt: Expr = BinOp("/", numerator, factors[0])
        for f in factors[1:]:
            rebuilt = BinOp("*", rebuilt, f)
        return rebuilt
    if isinstance(denom, BinOp) and denom.op == "/":
        return BinOp("/", _push_div_left(denom.left, numerator), denom.right)
    return BinOp("/", numerator, denom)


def _is_even_int(node: Expr) -> bool:
    return isinstance(node, Num) and node.value.is_integer() and int(node.value) % 2 == 0


def _vars_inside_trig(node: Expr, in_trig: bool = False) -> set[str]:
    if isinstance(node, Var):
        return {node.name} if in_trig else set()
    if isinstance(node, Num):
        return set()
    if isinstance(node, UnaryNeg):
        return _vars_inside_trig(node.operand, in_trig)
    if isinstance(node, Round):
        return _vars_inside_trig(node.arg, in_trig)
    if isinstance(node, Call):
        child_in_trig = in_trig or (node.func in TRIG_FUNCS)
        return _vars_inside_trig(node.arg, child_in_trig)
    if isinstance(node, BinOp):
        return _vars_inside_trig(node.left, in_trig) | _vars_inside_trig(
            node.right, in_trig
        )
    return set()


def _vars_outside_trig(node: Expr, in_trig: bool = False) -> set[str]:
    if isinstance(node, Var):
        return set() if in_trig else {node.name}
    if isinstance(node, Num):
        return set()
    if isinstance(node, UnaryNeg):
        return _vars_outside_trig(node.operand, in_trig)
    if isinstance(node, Round):
        return _vars_outside_trig(node.arg, in_trig)
    if isinstance(node, Call):
        child_in_trig = in_trig or (node.func in TRIG_FUNCS)
        return _vars_outside_trig(node.arg, child_in_trig)
    if isinstance(node, BinOp):
        return _vars_outside_trig(node.left, in_trig) | _vars_outside_trig(
            node.right, in_trig
        )
    return set()


def _collect_funcs(node: Expr) -> set[str]:
    funcs: set[str] = set()
    stack: list[Expr] = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Call):
            funcs.add(cur.func)
            stack.append(cur.arg)
        elif isinstance(cur, UnaryNeg):
            stack.append(cur.operand)
        elif isinstance(cur, Round):
            stack.append(cur.arg)
        elif isinstance(cur, BinOp):
            stack.append(cur.left)
            stack.append(cur.right)
    return funcs


def _replace_var(node: Expr, target: str, replacement: Expr) -> Expr:
    if isinstance(node, Var):
        return replacement if node.name == target else node
    if isinstance(node, Num):
        return node
    if isinstance(node, UnaryNeg):
        return UnaryNeg(_replace_var(node.operand, target, replacement))
    if isinstance(node, Round):
        return Round(_replace_var(node.arg, target, replacement), node.sigfigs)
    if isinstance(node, Call):
        return Call(node.func, _replace_var(node.arg, target, replacement))
    if isinstance(node, BinOp):
        return BinOp(
            node.op,
            _replace_var(node.left, target, replacement),
            _replace_var(node.right, target, replacement),
        )
    return node


def _round_all_intermediates(node: Expr, sigfigs: int, is_root: bool = True) -> Expr:
    if isinstance(node, (Num, Var)):
        return node
    if isinstance(node, Round):
        return Round(_round_all_intermediates(node.arg, sigfigs, False), node.sigfigs)
    if isinstance(node, UnaryNeg):
        inner = UnaryNeg(_round_all_intermediates(node.operand, sigfigs, False))
        return inner if is_root else Round(inner, sigfigs)
    if isinstance(node, Call):
        inner = Call(node.func, _round_all_intermediates(node.arg, sigfigs, False))
        return inner if is_root else Round(inner, sigfigs)
    if isinstance(node, BinOp):
        inner = BinOp(
            node.op,
            _round_all_intermediates(node.left, sigfigs, False),
            _round_all_intermediates(node.right, sigfigs, False),
        )
        return inner if is_root else Round(inner, sigfigs)
    return node


def _has_proper_subexpr(node: Expr) -> bool:
    if isinstance(node, (Num, Var)):
        return False
    if isinstance(node, (UnaryNeg, Call, Round)):
        child = node.operand if isinstance(node, UnaryNeg) else node.arg
        return isinstance(child, (UnaryNeg, BinOp, Call))
    if isinstance(node, BinOp):
        return isinstance(node.left, (UnaryNeg, BinOp, Call)) or isinstance(
            node.right, (UnaryNeg, BinOp, Call)
        )
    return False


def _node_edits(
    node: Expr, is_root: bool, p: Problem, inside_round: bool = False
) -> Iterator[tuple[Expr, str, int]]:
    inputs = p.inputs

    # --- Tier 1: brackets lost, dropped power, forgot sqrt, forgot final reciprocal ---
    if isinstance(node, BinOp):
        op, left, right = node.op, node.left, node.right

        if op == "/":
            if is_root and isinstance(left, Num) and left.value == 1.0:
                yield (
                    right,
                    f"forgot the final reciprocal (computed {render(right)} instead of {render(node)})",
                    1,
                )
            if isinstance(right, BinOp) and right.op == "*":
                factors = _flatten_mul(right)
                rebuilt: Expr = BinOp("/", left, factors[0])
                for f in factors[1:]:
                    rebuilt = BinOp("*", rebuilt, f)
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            if isinstance(right, BinOp) and right.op in ("+", "-"):
                rebuilt = _push_div_left(right, left)
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            if isinstance(left, BinOp) and left.op in ("+", "-"):
                rebuilt = BinOp(left.op, left.left, BinOp("/", left.right, right))
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)

        elif op == "*":
            if isinstance(left, BinOp) and left.op in ("+", "-"):
                rebuilt = BinOp(left.op, left.left, BinOp("*", left.right, right))
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            if isinstance(right, BinOp) and right.op in ("+", "-"):
                rebuilt = BinOp(right.op, BinOp("*", left, right.left), right.right)
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)

        elif op == "**":
            if isinstance(right, BinOp) and right.op == "/":
                rebuilt = BinOp("/", BinOp("**", left, right.left), right.right)
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            if isinstance(left, BinOp) and left.op == "*":
                rebuilt = BinOp("*", left.left, BinOp("**", left.right, right))
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            if isinstance(left, BinOp) and left.op == "/":
                rebuilt = BinOp("/", left.left, BinOp("**", left.right, right))
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            if isinstance(left, UnaryNeg) and _is_even_int(right):
                rebuilt = UnaryNeg(BinOp("**", left.operand, right))
                yield (rebuilt, f"typed {render(rebuilt)} instead of {render(node)}", 1)
            elif (
                isinstance(left, Var)
                and left.name in inputs
                and inputs[left.name].value < 0.0
                and _is_even_int(right)
            ):
                rebuilt = UnaryNeg(BinOp("**", left, right))
                yield (
                    rebuilt,
                    f"lost brackets around negative {left.name} in {render(node)}",
                    1,
                )

            yield (left, f"dropped power in {render(node)} (used {render(left)})", 1)

    elif isinstance(node, Call) and node.func == "sqrt":
        yield (
            node.arg,
            f"forgot sqrt in {render(node)} (used {render(node.arg)})",
            1,
        )

    # --- Tier 2: operator/function swaps, constants, rounding single subexpr ---
    if isinstance(node, BinOp):
        op, left, right = node.op, node.left, node.right
        if op == "+":
            rebuilt = BinOp("-", left, right)
            yield (rebuilt, f"used {render(rebuilt)} instead of {render(node)}", 2)
        elif op == "-":
            rebuilt = BinOp("+", left, right)
            yield (rebuilt, f"used {render(rebuilt)} instead of {render(node)}", 2)
        elif op == "**" and isinstance(right, Num) and right.value == 2.0:
            rebuilt = BinOp("*", Num(2.0), left)
            yield (rebuilt, f"computed {render(rebuilt)} instead of {render(node)}", 2)
        elif op == "*":
            if _is_const_expr(left, inputs) and not _const_value_is_one(left):
                yield (right, f"dropped factor {render(left)} in {render(node)}", 2)
            if _is_const_expr(right, inputs) and not _const_value_is_one(right):
                yield (left, f"dropped factor {render(right)} in {render(node)}", 2)
            rebuilt = BinOp("/", left, right)
            yield (rebuilt, f"divided instead of multiplied in {render(node)}", 2)
        elif op == "/":
            if _is_const_expr(right, inputs) and not _const_value_is_one(right):
                yield (left, f"dropped divisor {render(right)} in {render(node)}", 2)
            if (
                _is_const_expr(left, inputs)
                and not _const_value_is_one(left)
                and _is_const_expr(right, inputs)
            ):
                yield (
                    BinOp("/", Num(1.0), right),
                    f"dropped factor {render(left)} in {render(node)}",
                    2,
                )
            rebuilt = BinOp("*", left, right)
            yield (rebuilt, f"multiplied instead of divided in {render(node)}", 2)
            flipped = BinOp("/", right, left)
            yield (flipped, f"flipped fraction {render(node)} upside down", 2)

    elif isinstance(node, UnaryNeg):
        yield (node.operand, f"dropped minus sign in {render(node)}", 2)

    elif isinstance(node, Call):
        fn, arg = node.func, node.arg
        if fn == "sin":
            yield (Call("cos", arg), f"used cos instead of sin in {render(node)}", 2)
        elif fn == "cos":
            yield (Call("sin", arg), f"used sin instead of cos in {render(node)}", 2)
        elif fn == "tan":
            yield (
                BinOp("/", Num(1.0), node),
                f"inverted tan in {render(node)} (used 1/{render(node)})",
                2,
            )
        elif fn == "ln":
            yield (Call("log10", arg), f"used log10 instead of ln in {render(node)}", 2)
        elif fn == "log10":
            yield (Call("ln", arg), f"used ln instead of log10 in {render(node)}", 2)

    if not is_root and not inside_round and isinstance(node, (UnaryNeg, BinOp, Call)):
        sub_str = render(node)
        for sig in (1, 2, 3):
            noun = "sig fig" if sig == 1 else "sig figs"
            yield (Round(node, sig), f"rounded {sub_str} to {sig} {noun}", 2)

    # --- Tier 3: dropped non-constant factor, divisor, or term ---
    if isinstance(node, BinOp):
        op, left, right = node.op, node.left, node.right
        if op == "*":
            if not _is_const_expr(right, inputs):
                yield (left, f"dropped factor {render(right)} in {render(node)}", 3)
            if not _is_const_expr(left, inputs):
                yield (right, f"dropped factor {render(left)} in {render(node)}", 3)
        elif op == "/":
            if not _is_const_expr(right, inputs):
                yield (left, f"dropped divisor {render(right)} in {render(node)}", 3)
        elif op == "+":
            yield (left, f"dropped term {render(right)} in {render(node)}", 3)
            yield (right, f"dropped term {render(left)} in {render(node)}", 3)
        elif op == "-":
            yield (left, f"dropped term -{render(right)} in {render(node)}", 3)
            yield (UnaryNeg(right), f"dropped term {render(left)} in {render(node)}", 3)


def _iter_tree_slips(
    node: Expr, is_root: bool, p: Problem, inside_round: bool = False
) -> Iterator[tuple[Expr, str, int]]:
    yield from _node_edits(node, is_root, p, inside_round)

    if isinstance(node, UnaryNeg):
        for child_edit, label, tier in _iter_tree_slips(node.operand, False, p, False):
            yield (UnaryNeg(child_edit), label, tier)
    elif isinstance(node, Call):
        for child_edit, label, tier in _iter_tree_slips(node.arg, False, p, False):
            yield (Call(node.func, child_edit), label, tier)
    elif isinstance(node, Round):
        for child_edit, label, tier in _iter_tree_slips(node.arg, False, p, True):
            yield (Round(child_edit, node.sigfigs), label, tier)
    elif isinstance(node, BinOp):
        for child_edit, label, tier in _iter_tree_slips(node.left, False, p, False):
            yield (BinOp(node.op, child_edit, node.right), label, tier)
        for child_edit, label, tier in _iter_tree_slips(node.right, False, p, False):
            yield (BinOp(node.op, node.left, child_edit), label, tier)


def _transposed_digit_variants(number_text: str) -> Iterator[tuple[str, float]]:
    sign = ""
    rest = number_text
    if rest.startswith(("+", "-")):
        sign = rest[0]
        rest = rest[1:]
    exp_part = ""
    for sep in ("e", "E"):
        if sep in rest:
            mantissa, exp_tail = rest.split(sep, 1)
            exp_part = sep + exp_tail
            break
    else:
        mantissa = rest

    digit_indices = [idx for idx, ch in enumerate(mantissa) if ch.isdigit()]
    for i in range(len(digit_indices) - 1):
        idx1 = digit_indices[i]
        idx2 = digit_indices[i + 1]
        if mantissa[idx1] == mantissa[idx2]:
            continue
        chars = list(mantissa)
        chars[idx1], chars[idx2] = chars[idx2], chars[idx1]
        new_text = f"{sign}{''.join(chars)}{exp_part}"
        try:
            new_raw = float(new_text)
        except ValueError:
            continue
        if math.isfinite(new_raw):
            yield (new_text, new_raw)


def _replace_input(p: Problem, name: str, new_q: Quantity, *, no_out_offset: bool | None = None) -> Problem:
    new_inputs = dict(p.inputs)
    new_inputs[name] = new_q
    if no_out_offset is None:
        return replace(p, inputs=new_inputs)
    return replace(p, inputs=new_inputs, no_out_offset=no_out_offset)


def slips(p: Problem) -> Iterator[Slip]:
    """Yield relevant candidate Slip objects for Problem `p`."""
    funcs = _collect_funcs(p.tree)
    has_trig = bool(funcs & _ALL_TRIG)
    has_inv_trig = bool(funcs & INV_TRIG_FUNCS)

    # 1. Trig mode slips (Tier 1)
    if p.angle_mode is None and p.trig_scale == 1.0 and has_trig:
        inside_trig = _vars_inside_trig(p.tree)
        has_deg_in_trig = any(
            name in inside_trig and q.unit in ("deg", "\u00b0")
            for name, q in p.inputs.items()
        )
        if has_deg_in_trig or (has_inv_trig and p.out_unit in ("deg", "\u00b0")):
            yield Slip(
                "calculator was in radian mode",
                replace(p, angle_mode="rad"),
                1,
            )
        yield Slip(
            "calculator was in degree mode",
            replace(p, angle_mode="deg"),
            1,
        )

    # 2. Input unit conversion slips (Tier 1)
    outside_trig = _vars_outside_trig(p.tree)
    unconverted_names: list[str] = []
    for name, q in p.inputs.items():
        if q.unit is None or (q.raw == q.value and not q.power_slips):
            continue
        if q.unit in ("deg", "\u00b0"):
            if name in outside_trig:
                unconverted_names.append(name)
                yield Slip(
                    f"{name}: used degrees where radians are needed",
                    _replace_input(p, name, replace(q, value=q.raw, power_slips=())),
                    1,
                )
        elif q.dim == "temperature":
            unconverted_names.append(name)
            same_kind = p.out_offset != 0.0 and q.offset != 0.0 and q.dim == p.out_dim
            mark_no_offset = p.no_out_offset or same_kind
            left_raw = _replace_input(
                p,
                name,
                replace(q, value=q.raw, power_slips=()),
                no_out_offset=mark_no_offset,
            )
            yield Slip(
                f"{name}: left in {q.unit}, not converted to K",
                replace(left_raw, raw_out=p.raw_out or same_kind),
                1,
            )
            if q.dim == "temperature" and q.offset != 0.0 and q.factor < 0.9:
                c_val = (q.raw - 32.0) * 5.0 / 9.0
                yield Slip(
                    f"{name}: converted to degC instead of K",
                    _replace_input(
                        p,
                        name,
                        replace(q, value=c_val, power_slips=()),
                        no_out_offset=mark_no_offset,
                    ),
                    1,
                )
        elif q.unit in ("barg", "psig", "kPag", "MPag"):
            unconverted_names.append(name)
            same_kind = p.out_offset != 0.0 and q.dim == p.out_dim
            mark_no_offset = p.no_out_offset or same_kind
            yield Slip(
                f"{name}: used gauge pressure, not absolute",
                _replace_input(
                    p,
                    name,
                    replace(q, value=q.raw * q.factor, power_slips=()),
                    no_out_offset=mark_no_offset,
                ),
                1,
            )
            # With matching units this is the same mistake as the gauge slip above.
            same_as_gauge = mark_no_offset and q.factor == p.out_factor
            if q.factor != 1.0 and not same_as_gauge:
                yield Slip(
                    f"{name}: left in {q.unit}, not converted",
                    replace(
                        _replace_input(
                            p,
                            name,
                            replace(q, value=q.raw, power_slips=()),
                            no_out_offset=mark_no_offset,
                        ),
                        raw_out=p.raw_out or same_kind,
                    ),
                    1,
                )
        else:
            if q.raw != q.value:
                unconverted_names.append(name)
                yield Slip(
                    f"{name}: left in {q.unit}, not converted",
                    _replace_input(p, name, replace(q, value=q.raw, power_slips=())),
                    1,
                )
            for ps in q.power_slips:
                new_val = q.raw * ps.wrong_factor
                if math.isfinite(new_val) and not math.isclose(
                    new_val, q.value, rel_tol=1e-12, abs_tol=0.0
                ):
                    yield Slip(
                        f"{name}: converted {ps.atom}^{abs(ps.power)} with {ps.wrong_ratio} instead of {ps.right_ratio}",
                        _replace_input(
                            p,
                            name,
                            replace(q, value=new_val, power_slips=()),
                        ),
                        ps.tier,
                    )

    if len(unconverted_names) >= 2:
        new_inputs = dict(p.inputs)
        any_offset = any(
            new_inputs[name].offset != 0.0 and new_inputs[name].dim == p.out_dim
            for name in unconverted_names
        )
        for name in unconverted_names:
            q = new_inputs[name]
            new_inputs[name] = replace(q, value=q.raw, power_slips=())
        mark_no_offset = p.no_out_offset or (p.out_offset != 0.0 and any_offset)
        yield Slip(
            "no unit conversions at all",
            replace(
                p,
                inputs=new_inputs,
                no_out_offset=mark_no_offset,
                raw_out=mark_no_offset,
            ),
            1,
        )

    # 3. Halved / doubled radius-diameter slips (Tier 1)
    for name, q in p.inputs.items():
        if q.dim == "length" or _RADIUS_DIAMETER_RE.fullmatch(name):
            lower = name.lower()
            if lower.startswith("d"):
                half_label = f"{name}: used the radius where the diameter belongs (halved)"
            else:
                half_label = f"{name}: halved (radius vs diameter)"
            yield Slip(
                half_label,
                _replace_input(
                    p, name, replace(q, raw=q.raw * 0.5, value=q.value * 0.5)
                ),
                1,
            )
            if lower.startswith("r"):
                dbl_label = f"{name}: used the diameter where the radius belongs (doubled)"
            else:
                dbl_label = f"{name}: doubled (diameter vs radius)"
            yield Slip(
                dbl_label,
                _replace_input(
                    p, name, replace(q, raw=q.raw * 2.0, value=q.value * 2.0)
                ),
                1,
            )

    # 4. Tree edits (Tier 1, 2, and 3)
    for new_tree, label, tier in _iter_tree_slips(p.tree, True, p):
        yield Slip(label, replace(p, tree=new_tree), tier)

    # 5. Swapped same-dimension / same-stem inputs (Tier 2)
    sorted_names = sorted(p.inputs)
    for i, n1 in enumerate(sorted_names):
        q1 = p.inputs[n1]
        s1 = _var_stem(n1)
        for n2 in sorted_names[i + 1 :]:
            q2 = p.inputs[n2]
            if q1.value == q2.value:
                continue
            s2 = _var_stem(n2)
            same_dim = q1.dim is not None and q1.dim == q2.dim
            same_stem = s1 is not None and s1 == s2
            if same_dim or same_stem:
                new_inputs = dict(p.inputs)
                new_inputs[n1] = q2
                new_inputs[n2] = q1
                yield Slip(
                    f"swapped {n1} and {n2}",
                    replace(p, inputs=new_inputs),
                    2,
                )

    # 6. g and pi approximations (Tier 2)
    if "g" in p.inputs:
        g_q = p.inputs["g"]
        if 9.7 <= g_q.value <= 10.1:
            for g_approx in (9.8, 9.81, 10.0):
                if abs(g_q.value - g_approx) > 1e-12:
                    yield Slip(
                        f"used g = {g_approx:g}",
                        _replace_input(p, "g", replace(g_q, value=g_approx)),
                        2,
                    )

    if "pi" in names_in_expr(p.tree) and "pi" not in p.inputs:
        for pi_label, pi_val in (("3.14", 3.14), ("22/7", 22.0 / 7.0)):
            yield Slip(
                f"used pi = {pi_label}",
                replace(p, tree=_replace_var(p.tree, "pi", Num(pi_val))),
                2,
            )

    # 7. Intermediate rounding of whole tree (Tier 2)
    if _has_proper_subexpr(p.tree) and not isinstance(p.tree, Round):
        for sig in (2, 3):
            yield Slip(
                f"rounded every intermediate result to {sig} sig figs",
                replace(p, tree=_round_all_intermediates(p.tree, sig, True)),
                2,
            )

    # 8. Answer sign flip (Tier 2)
    if p.out_scale > 0.0:
        yield Slip(
            "wrong sign on the answer",
            replace(p, out_scale=-p.out_scale),
            2,
        )

    # 9. Answer scale factors (Tier 1/2 power slips, then generic Tier 2 & Tier 3)
    if p.out_scale == 1.0:
        if p.out_offset == 0.0:
            for ps in p.out_power_slips:
                scale = p.out_factor / ps.wrong_factor
                if math.isfinite(scale) and scale != 0.0:
                    yield Slip(
                        f"answer: converted to {ps.atom}^{abs(ps.power)} with {ps.wrong_ratio} instead of {ps.right_ratio}",
                        replace(p, out_scale=scale, out_power_slips=()),
                        ps.tier,
                    )

        tier2_scales = (
            (1e3, "answer off by a factor of 1000 (10^3)"),
            (1e-3, "answer off by a factor of 0.001 (10^-3)"),
            (1e6, "answer off by a factor of 10^6"),
            (1e-6, "answer off by a factor of 10^-6"),
            (60.0, "answer off by a factor of 60 (minutes vs seconds or hours)"),
            (1.0 / 60.0, "answer off by a factor of 1/60 (minutes vs seconds or hours)"),
            (3600.0, "answer off by a factor of 3600 (hours vs seconds)"),
            (1.0 / 3600.0, "answer off by a factor of 1/3600 (hours vs seconds)"),
        )
        for factor, label in tier2_scales:
            yield Slip(label, replace(p, out_scale=factor), 2)

        tier3_scales = (
            (10.0, "answer off by a factor of 10"),
            (0.1, "answer off by a factor of 0.1"),
            (100.0, "answer off by a factor of 100"),
            (0.01, "answer off by a factor of 0.01"),
        )
        for factor, label in tier3_scales:
            yield Slip(label, replace(p, out_scale=factor), 3)

    # 10. Transposed digits and decimal point off in inputs (Tier 3)
    for name, q in p.inputs.items():
        for new_text, new_raw in _transposed_digit_variants(q.number_text):
            if new_raw == q.raw:
                continue
            new_val = new_raw * q.factor + q.offset
            if math.isfinite(new_val):
                yield Slip(
                    f"{name}: transposed digits ({q.number_text} entered as {new_text})",
                    _replace_input(
                        p,
                        name,
                        replace(q, raw=new_raw, value=new_val, number_text=new_text),
                    ),
                    3,
                )

        if q.raw != 0.0:
            for mult in (10.0, 0.1):
                new_raw = q.raw * mult
                new_val = new_raw * q.factor + q.offset
                if math.isfinite(new_val):
                    yield Slip(
                        f"{name}: decimal point one place off ({q.raw:g} as {new_raw:g})",
                        _replace_input(
                            p, name, replace(q, raw=new_raw, value=new_val)
                        ),
                        3,
                    )
