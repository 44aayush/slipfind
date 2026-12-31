const MATHML_NS = "http://www.w3.org/1998/Math/MathML";

function mEl(tag, attrs = null, text = null) {
  const el = document.createElementNS(MATHML_NS, tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== null && v !== undefined) {
        el.setAttribute(k, String(v));
      }
    }
  }
  if (text !== null) {
    el.textContent = text;
  }
  return el;
}

const GREEK = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", zeta: "ζ", eta: "η",
  theta: "θ", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ",
  sigma: "σ", tau: "τ", phi: "φ", chi: "χ", psi: "ψ", omega: "ω",
  Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Sigma: "Σ", Phi: "Φ", Psi: "Ψ", Omega: "Ω",
};

// R1 and T_in read as a letter with a subscript, theta as θ.
function renderName(name) {
  const m = /^([^\d_]+)_?([^_]+)$/.exec(name);
  const split = m && (Object.hasOwn(GREEK, m[1]) || [...m[1]].length === 1) && (/^\d+$/.test(m[2]) || name.includes("_"));
  const symbol = (s) => mEl("mi", null, Object.hasOwn(GREEK, s) ? GREEK[s] : s);
  if (!split) {
    return symbol(name);
  }
  const sub = mEl("msub");
  sub.append(symbol(m[1]), /^\d+$/.test(m[2]) ? mEl("mn", null, m[2]) : mEl("mi", { mathvariant: "normal" }, m[2]));
  return sub;
}

function isNegNum(node) {
  return node && node.t === "num" && typeof node.text === "string" && node.text.startsWith("-");
}

function wrapParens(inner) {
  const row = mEl("mrow");
  row.append(mEl("mo", null, "("), inner, mEl("mo", null, ")"));
  return row;
}

function renderNum(node) {
  const rawText = String(node.text ?? "0");
  const isNeg = rawText.startsWith("-");
  const digits = isNeg ? rawText.slice(1) : rawText;

  let base;
  if (isNeg) {
    base = mEl("mrow");
    base.append(mEl("mo", null, "−"), mEl("mn", null, digits));
  } else {
    base = mEl("mn", null, digits);
  }

  let out = base;
  if (node.exp !== null && node.exp !== undefined) {
    const expNum = Number(node.exp);
    let expEl;
    if (expNum < 0) {
      expEl = mEl("mrow");
      expEl.append(mEl("mo", null, "−"), mEl("mn", null, String(Math.abs(expNum))));
    } else {
      expEl = mEl("mn", null, String(expNum));
    }
    const sup = mEl("msup");
    sup.append(mEl("mn", null, "10"), expEl);
    if (digits === "1" && !isNeg) {
      out = sup;
    } else {
      out = mEl("mrow");
      out.append(base, mEl("mo", null, "×"), sup);
    }
  }

  if (node.suffix === "°") {
    const row = mEl("mrow");
    row.append(out, mEl("mo", null, "°"));
    return row;
  }
  if (node.suffix === " rad") {
    const row = mEl("mrow");
    row.append(out, mEl("mspace", { width: "0.167em" }), mEl("mi", { mathvariant: "normal" }, "rad"));
    return row;
  }
  return out;
}

function renderNode(node) {
  if (!node || typeof node !== "object") {
    return mEl("mrow");
  }

  let el;
  switch (node.t) {
    case "num":
      el = renderNum(node);
      break;

    case "var": {
      el = renderName(String(node.name));
      break;
    }

    case "neg": {
      let inner = renderNode(node.a);
      if (
        node.a.t === "add" ||
        node.a.t === "sub" ||
        node.a.t === "neg" ||
        isNegNum(node.a)
      ) {
        inner = wrapParens(inner);
      }
      el = mEl("mrow");
      el.append(mEl("mo", null, "−"), inner);
      break;
    }

    case "deg": {
      let inner = renderNode(node.a);
      if (node.a.t !== "num" && node.a.t !== "var") {
        inner = wrapParens(inner);
      }
      el = mEl("mrow");
      el.append(inner, mEl("mo", null, "°"));
      break;
    }

    case "add": {
      const left = renderNode(node.a);
      let right = renderNode(node.b);
      if (node.b.t === "neg" || isNegNum(node.b)) {
        right = wrapParens(right);
      }
      el = mEl("mrow");
      el.append(left, mEl("mo", null, "+"), right);
      break;
    }

    case "sub": {
      const left = renderNode(node.a);
      let right = renderNode(node.b);
      if (
        node.b.t === "add" ||
        node.b.t === "sub" ||
        node.b.t === "neg" ||
        isNegNum(node.b)
      ) {
        right = wrapParens(right);
      }
      el = mEl("mrow");
      el.append(left, mEl("mo", null, "−"), right);
      break;
    }

    case "mul": {
      let left = renderNode(node.a);
      let right = renderNode(node.b);
      if (node.a.t === "add" || node.a.t === "sub") {
        left = wrapParens(left);
      }
      if (
        node.b.t === "add" ||
        node.b.t === "sub" ||
        node.b.t === "neg" ||
        isNegNum(node.b)
      ) {
        right = wrapParens(right);
      }
      el = mEl("mrow");
      el.append(left, mEl("mo", null, "×"), right);
      break;
    }

    case "div": {
      el = mEl("mfrac");
      el.append(renderNode(node.a), renderNode(node.b));
      break;
    }

    case "pow": {
      let base = renderNode(node.a);
      if (
        node.a.t === "add" ||
        node.a.t === "sub" ||
        node.a.t === "mul" ||
        node.a.t === "div" ||
        node.a.t === "pow" ||
        node.a.t === "neg" ||
        node.a.t === "deg" ||
        isNegNum(node.a) ||
        (node.a.t === "num" && (node.a.exp !== null || node.a.suffix))
      ) {
        base = wrapParens(base);
      }
      el = mEl("msup");
      el.append(base, renderNode(node.b));
      break;
    }

    case "call": {
      const arg = renderNode(node.a);
      if (node.f === "sqrt") {
        el = mEl("msqrt");
        el.append(arg);
      } else if (node.f === "abs") {
        el = mEl("mrow");
        el.append(mEl("mo", null, "|"), arg, mEl("mo", null, "|"));
      } else {
        el = mEl("mrow");
        const fn = mEl("mi", { mathvariant: "normal" }, String(node.f));
        const app = mEl("mo", null, "\u2061");
        el.append(fn, app, wrapParens(arg));
      }
      break;
    }

    default:
      el = mEl("mrow");
  }

  if (node.changed) {
    const slip = mEl("mrow", { class: "slip" });
    const sr = mEl("mtext", { class: "sr-only" }, "changed: ");
    slip.append(sr, el);
    return slip;
  }
  return el;
}

/**
 * Convert a JSON expression node tree into a MathML DOM element.
 */
export function renderMathML(node, { display = "block", target = null } = {}) {
  const math = mEl("math", { display, displaystyle: "true" });
  const body = renderNode(node);
  if (target) {
    const eq = mEl("mrow");
    eq.append(renderName(target), mEl("mo", null, "="), body);
    math.append(eq);
  } else {
    math.append(body);
  }
  return math;
}
