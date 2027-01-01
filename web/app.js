import { EXAMPLES } from "./examples.js";
import * as engine from "./engine.js";
import { renderMathML } from "./mathml.js";

const form = document.getElementById("slip-form");
const formulaInput = document.getElementById("formula-input");
const formulaPreview = document.getElementById("formula-preview");
const formulaError = document.getElementById("formula-error");
const inputsContainer = document.getElementById("inputs-container");
const gotInput = document.getElementById("got-input");
const gotError = document.getElementById("got-error");
const submitBtn = document.getElementById("submit-btn");
const examplesContainer = document.getElementById("examples-container");
const insertKeysContainer = document.getElementById("insert-keys");

const resultPanel = document.getElementById("result-panel");
const resultStatus = document.getElementById("result-status");
const resultBody = document.getElementById("result-body");

const SUPERSCRIPTS = {
  "-": "⁻", 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹",
};

const rememberedInputs = new Map();
const inputElements = new Map();
// Values an example filled in. They leave with the example's formula.
const exampleInputs = new Map();
let exampleGot = "";

let currentNames = [];
let hasDisplayedResult = false;
let isExampleDisplayed = false;
let inspectTimer = null;
let errorTimer = null;
let pendingFormulaError = "";
let pairTimer = null;
let activeSolveGen = 0;

function formatDisplayNum(val) {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "";
  }
  if (val === 0) {
    return "0";
  }
  const rounded = Number(val.toPrecision(6));
  const abs = Math.abs(rounded);
  if (abs >= 1e6 || abs < 1e-4) {
    const [digits, exp] = rounded.toExponential(5).split("e");
    const power = String(Number(exp)).replace(/[-\d]/g, (c) => SUPERSCRIPTS[c]);
    return minus(`${Number(digits)} × 10${power}`);
  }
  return minus(String(rounded));
}

function minus(text) {
  return text.replace(/^-/, "−");
}

function toSentence(text) {
  if (!text) return "";
  // "d: used the radius…" starts with an input name, which keeps its case.
  if (/^[^\s:]+:/.test(text) && !text.startsWith("answer:")) return text;
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function clearElement(el) {
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
}

function setFieldError(inputEl, errorEl, message) {
  if (message) {
    errorEl.textContent = message;
    errorEl.hidden = false;
    inputEl.setAttribute("aria-invalid", "true");
  } else {
    errorEl.textContent = "";
    errorEl.hidden = true;
    inputEl.removeAttribute("aria-invalid");
  }
}

function clearAllFieldErrors() {
  pendingFormulaError = "";
  clearTimeout(errorTimer);
  setFieldError(formulaInput, formulaError, "");
  setFieldError(gotInput, gotError, "");
  for (const [, entry] of inputElements) {
    setFieldError(entry.input, entry.error, "");
  }
}

function snapshotInputValues() {
  for (const [name, entry] of inputElements) {
    rememberedInputs.set(name, entry.input.value);
  }
}

function forgetExampleValues() {
  for (const [name, value] of exampleInputs) {
    if (rememberedInputs.get(name) === value) {
      rememberedInputs.delete(name);
    }
  }
  if (exampleGot && gotInput.value === exampleGot) {
    gotInput.value = "";
  }
  exampleInputs.clear();
  exampleGot = "";
}

function setBusy(on) {
  if (on) {
    resultPanel.setAttribute("aria-busy", "true");
  } else {
    resultPanel.removeAttribute("aria-busy");
  }
  submitBtn.textContent = on ? "Checking…" : "Find the slip";
}

function readProblem() {
  const inputs = Object.create(null);
  for (const name of currentNames) {
    inputs[name] = inputElements.get(name).input.value;
  }
  return { formula: formulaInput.value, inputs, got: gotInput.value };
}

function rebuildInputRows(names) {
  clearElement(inputsContainer);
  inputElements.clear();
  currentNames = [...names];

  for (const name of names) {
    const row = document.createElement("div");
    row.className = "field field-var";

    const safeId = `var-${encodeURIComponent(name).replace(/%/g, "_")}`;
    const errId = `${safeId}-err`;

    const label = document.createElement("label");
    label.htmlFor = safeId;
    label.className = "var-label";
    label.textContent = name;

    const input = document.createElement("input");
    input.type = "text";
    input.id = safeId;
    input.name = `input:${name}`;
    input.autocomplete = "off";
    input.setAttribute("autocapitalize", "none");
    input.spellcheck = false;
    input.setAttribute("aria-describedby", errId);

    if (rememberedInputs.has(name)) {
      input.value = rememberedInputs.get(name);
    } else if (name === "g") {
      input.value = "9.81m/s^2";
      rememberedInputs.set(name, input.value);
    }

    const err = document.createElement("p");
    err.id = errId;
    err.className = "field-error";
    err.hidden = true;

    input.addEventListener("input", () => {
      rememberedInputs.set(name, input.value);
      setFieldError(input, err, "");
      markResultStale();
    });

    row.append(label, input, err);
    inputsContainer.append(row);
    inputElements.set(name, { input, error: err });
  }
}

function renderPreview(tree, target = null) {
  clearElement(formulaPreview);
  if (tree) {
    formulaPreview.append(renderMathML(tree, { display: "inline", target }));
    formulaPreview.hidden = false;
  } else {
    formulaPreview.hidden = true;
  }
}

function markResultStale() {
  if (!hasDisplayedResult) {
    return;
  }
  isExampleDisplayed = false;
  resultPanel.dataset.stale = "true";
  renderStatusMessage("You changed the problem. Press Find the slip to check again.");
}

function renderStatusMessage(text, { showRetry = false, isError = false } = {}) {
  clearElement(resultStatus);
  if (!text) {
    resultStatus.hidden = true;
    return;
  }
  resultStatus.hidden = false;
  resultStatus.dataset.kind = isError ? "error" : "info";

  const p = document.createElement("p");
  p.className = "status-text";
  p.textContent = text;
  resultStatus.append(p);

  if (showRetry) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-secondary retry-btn";
    btn.textContent = "Try again";
    btn.addEventListener("click", () => {
      submitBtn.focus();
      form.requestSubmit();
    });
    resultStatus.append(btn);
  }
}

function renderFailure(err) {
  setBusy(false);
  // An earlier result must not stand under an error as if it answered this check.
  clearElement(resultBody);
  hasDisplayedResult = false;
  isExampleDisplayed = false;
  delete resultPanel.dataset.stale;
  renderStatusMessage(err instanceof Error ? err.message : String(err), {
    showRetry: err?.code !== "NO_WASM" && err?.name !== "SolveTimeoutError",
    isError: true,
  });
  scrollResultOnNarrow();
}

// True when some sin, cos or tan has no degree sign or inverse function inside it.
function hasBareAngle(node) {
  if (!node || typeof node !== "object") {
    return false;
  }
  if (node.t === "call" && ["sin", "cos", "tan"].includes(node.f) && !/"suffix":"°"|"t":"deg"|"f":"a(sin|cos|tan)"/.test(JSON.stringify(node.a))) {
    return true;
  }
  return hasBareAngle(node.a) || hasBareAngle(node.b);
}

function chanceSentence(data) {
  const isPair = data.verdict === "pair";
  const count = isPair ? data.pairs_tried : data.tried;
  const noun = isPair ? "pairs" : "slips";
  const luck = data.luck;

  if (luck === null || luck === undefined) {
    return "Too few digits to judge chance. Treat this as a hint.";
  }
  if (luck < 0.1) {
    return `${count} ${noun} tried. This match is unlikely to be chance.`;
  }
  if (luck <= 0.5) {
    return `${count} ${noun} tried. This could be chance, so check it by hand.`;
  }
  const x = luck >= 100 ? String(Math.round(luck)) : String(Number(luck.toPrecision(2)));
  return `${count} ${noun} tried and about ${x} would match by chance. Treat this as a hint and give more digits if you can.`;
}

function appendWorkingLine(container, labelText, nodeTree, valueText, unit, ariaLabel, wrote = "") {
  const block = document.createElement("div");
  block.className = "working-row";

  const label = document.createElement("p");
  label.className = "working-label";
  label.textContent = labelText;

  const box = document.createElement("div");
  box.className = "math-scroll";

  const inner = document.createElement("div");
  inner.className = "working-eq";
  if (nodeTree) {
    inner.append(renderMathML(nodeTree, { display: "block" }));
  }
  const eqVal = document.createElement("span");
  eqVal.className = "working-val";
  const fullVal = unit ? `${valueText} ${unit}` : valueText;
  eqVal.textContent = `= ${fullVal}`;
  inner.append(eqVal);

  box.append(inner);
  block.append(label, box);
  if (wrote) {
    const p = document.createElement("p");
    p.className = "you-wrote";
    p.textContent = `You wrote ${wrote}`;
    block.append(p);
  }
  container.append(block);
  scrollBoxes.observe(box);
  box.dataset.label = ariaLabel;
}

// A box is a keyboard stop only while its expression is wider than the screen.
const scrollBoxes = new ResizeObserver((entries) => {
  for (const { target } of entries) {
    if (target.scrollWidth > target.clientWidth + 1) {
      target.tabIndex = 0;
      target.setAttribute("role", "region");
      target.setAttribute("aria-label", target.dataset.label);
    } else {
      target.removeAttribute("tabindex");
      target.removeAttribute("role");
      target.removeAttribute("aria-label");
    }
  }
});

function appendNotes(container, data) {
  if (data.read_as_sigfigs !== null && data.read_as_sigfigs !== undefined) {
    const p = document.createElement("p");
    p.className = "result-note";
    p.textContent = `Read ${data.got} as rounded to ${data.read_as_sigfigs} significant figures. If the zeros are exact, write ${data.got}. with a decimal point.`;
    container.append(p);
  }
  if (Array.isArray(data.notes)) {
    for (const note of data.notes) {
      const p = document.createElement("p");
      p.className = "result-note";
      p.textContent = note;
      container.append(p);
    }
  }
}

function appendOtherMatches(container, matches, unit) {
  const first = matches[0];
  const items = [];
  const firstVal = formatDisplayNum(first.value);
  const firstSuffix = unit ? `${firstVal} ${unit}` : firstVal;

  for (const alt of first.alternatives || []) {
    items.push(`${toSentence(alt)} (${firstSuffix})`);
  }
  for (const m of matches.slice(1)) {
    const mv = formatDisplayNum(m.value);
    const ms = unit ? `${mv} ${unit}` : mv;
    items.push(`${toSentence(m.label)} (${ms})`);
  }

  if (items.length === 0) {
    return;
  }

  const sub = document.createElement("h3");
  sub.className = "others-heading";
  sub.textContent = "Other slips that fit what you wrote";

  const ul = document.createElement("ul");
  ul.className = "others-list";
  for (const text of items) {
    const li = document.createElement("li");
    li.textContent = text;
    ul.append(li);
  }
  container.append(sub, ul);
}

function renderResult(data, { isExample = false, exampleTitle = "" } = {}) {
  hasDisplayedResult = true;
  scrollBoxes.disconnect();
  isExampleDisplayed = isExample;
  delete resultPanel.dataset.stale;

  if (isExample) {
    resultPanel.dataset.exampleTitle = exampleTitle;
    renderStatusMessage(exampleTitle ? `Example: ${exampleTitle}` : "Example");
  } else {
    delete resultPanel.dataset.exampleTitle;
    renderStatusMessage("");
  }

  clearElement(resultBody);

  const unit = data.unit || "";
  const verdict = data.verdict;
  const correct = formatDisplayNum(Number(data.correct));
  const wrote = minus(unit ? `${data.got} ${unit}` : data.got);
  const weak = data.luck === null || data.luck === undefined || data.luck > 0.5;
  const didLabel = weak ? "What would give your number" : "What you did";
  const appendChance = (className) => {
    const p = document.createElement("p");
    p.className = className;
    p.textContent = chanceSentence(data);
    resultBody.append(p);
  };

  if (verdict === "slip" && data.matches && data.matches.length > 0) {
    const first = data.matches[0];
    const h2 = document.createElement("h2");
    h2.className = "result-headline";
    // "forgot sqrt in … (used …)": the bracket says what was worked out instead.
    const [, title, detail] = /^(.*?)(?: \(((?:used|computed) .*)\))?$/.exec(first.label);
    h2.textContent = toSentence(title);
    resultBody.append(h2);
    if (detail) {
      const p = document.createElement("p");
      p.className = "result-detail";
      p.textContent = toSentence(detail);
      resultBody.append(p);
    }

    if (weak) {
      appendChance("result-chance");
    }
    appendWorkingLine(
      resultBody,
      "Should be",
      data.right,
      correct,
      unit,
      "Should be expression"
    );
    appendWorkingLine(
      resultBody,
      didLabel,
      first.worked,
      formatDisplayNum(first.value),
      unit,
      `${didLabel} expression`,
      wrote
    );

    if (!weak) {
      appendChance("result-chance");
    }

    appendNotes(resultBody, data);
    appendOtherMatches(resultBody, data.matches, unit);
    return;
  }

  if (verdict === "pair" && data.matches && data.matches.length > 0) {
    const first = data.matches[0];
    const h2 = document.createElement("h2");
    h2.className = "result-headline";
    h2.textContent = "Two slips together";
    resultBody.append(h2);

    const parts = first.label.split("; ");
    const pairList = document.createElement("ul");
    pairList.className = "pair-list";
    for (const part of parts) {
      const li = document.createElement("li");
      li.textContent = toSentence(part);
      pairList.append(li);
    }
    resultBody.append(pairList);

    if (weak) {
      appendChance("result-chance");
    }
    appendWorkingLine(
      resultBody,
      "Should be",
      data.right,
      correct,
      unit,
      "Should be expression"
    );
    appendWorkingLine(
      resultBody,
      didLabel,
      first.worked,
      formatDisplayNum(first.value),
      unit,
      `${didLabel} expression`,
      wrote
    );

    if (data.stopped_early) {
      const stopped = document.createElement("p");
      stopped.className = "result-note";
      stopped.textContent = "Pair search stopped early.";
      resultBody.append(stopped);
    }

    if (!weak) {
      appendChance("result-chance");
    }

    appendNotes(resultBody, data);
    appendOtherMatches(resultBody, data.matches, unit);
    return;
  }

  if (verdict === "matches") {
    const h2 = document.createElement("h2");
    h2.className = "result-headline";
    h2.textContent = "Your number matches the formula";
    resultBody.append(h2);

    const p = document.createElement("p");
    p.className = "result-copy";
    p.textContent = "If the answer key disagrees, check the formula and the inputs.";
    const givenInRadians = currentNames.some((name) => /rad\s*$/.test(inputElements.get(name).input.value));
    if (hasBareAngle(data.right) && !givenInRadians) {
      p.textContent += " A bare number inside sin, cos or tan is read as radians, so write 30deg for degrees.";
    }
    resultBody.append(p);

    appendWorkingLine(
      resultBody,
      "Formula gives",
      data.right,
      correct,
      unit,
      "Formula expression"
    );
    appendNotes(resultBody, data);
    return;
  }

  if (verdict === "matches_degrees") {
    const h2 = document.createElement("h2");
    h2.className = "result-headline";
    h2.textContent = "Your number is the formula's answer in degrees";
    resultBody.append(h2);

    const exp = document.createElement("p");
    exp.className = "result-copy";
    exp.textContent =
      "The formula itself gives radians. Write your answer with deg to compare them directly.";
    resultBody.append(exp);

    appendWorkingLine(
      resultBody,
      "Formula gives",
      data.right,
      correct,
      unit || "rad",
      "Formula expression"
    );
    appendNotes(resultBody, data);
    return;
  }

  // verdict === "none"
  const h2 = document.createElement("h2");
  h2.className = "result-headline";
  h2.textContent = "No common slip gives that number";
  resultBody.append(h2);

  const tryHeading = document.createElement("p");
  tryHeading.className = "result-copy";
  tryHeading.textContent = "Things to check:";
  resultBody.append(tryHeading);

  const ul = document.createElement("ul");
  ul.className = "none-list";
  for (const tip of [
    "Check the formula is the right one",
    "Check each input was copied correctly",
    ...(unit ? [] : ["Write the unit with your answer, such as 84MPa. Without one it is read in SI"]),
  ]) {
    const li = document.createElement("li");
    li.textContent = tip;
    ul.append(li);
  }
  resultBody.append(ul);

  appendWorkingLine(
    resultBody,
    "Formula gives",
    data.right,
    correct,
    unit,
    "Formula expression",
    wrote
  );

  if (data.stopped_early) {
    const p = document.createElement("p");
    p.className = "result-note";
    p.textContent = "Pair search stopped early.";
    resultBody.append(p);
  }
  if (data.skipped_reason) {
    const p = document.createElement("p");
    p.className = "result-note";
    p.textContent = toSentence(data.skipped_reason);
    resultBody.append(p);
  }
  appendNotes(resultBody, data);
}

function loadExample(ex) {
  clearAllFieldErrors();
  activeSolveGen++;
  clearTimeout(pairTimer);
  clearTimeout(inspectTimer);
  setBusy(false);

  formulaInput.value = ex.formula;
  rememberedInputs.clear();
  exampleInputs.clear();
  exampleGot = ex.got;
  for (const [k, v] of Object.entries(ex.inputs)) {
    rememberedInputs.set(k, v);
    exampleInputs.set(k, v);
  }
  rebuildInputRows(ex.inspected.names);
  gotInput.value = ex.got;

  renderPreview(ex.inspected.tree, ex.inspected.target);
  renderResult(ex.result, { isExample: true, exampleTitle: ex.title });
}

function renderExamplesButtons() {
  for (const ex of EXAMPLES) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "example-btn";
    btn.textContent = ex.title;
    btn.addEventListener("click", () => {
      loadExample(ex);
    });
    examplesContainer.append(btn);
  }
}

async function runInspectNow(formulaText, { immediateError = false } = {}) {
  if (!formulaText.trim()) {
    renderPreview(null);
    pendingFormulaError = "";
    clearTimeout(errorTimer);
    if (immediateError) {
      setFieldError(formulaInput, formulaError, "Enter the formula you used.");
    } else {
      setFieldError(formulaInput, formulaError, "");
    }
    return;
  }

  if (!engine.isReady()) {
    return;
  }

  let res;
  try {
    res = await engine.inspect(formulaText);
  } catch {
    return;
  }

  // Ignore stale inspect if user kept typing
  if (formulaInput.value !== formulaText) {
    return;
  }

  if (res.ok) {
    pendingFormulaError = "";
    clearTimeout(errorTimer);
    setFieldError(formulaInput, formulaError, "");
    renderPreview(res.tree, res.target);
    const sameNames =
      res.names.length === currentNames.length &&
      res.names.every((n, i) => n === currentNames[i]);
    if (!sameNames) {
      snapshotInputValues();
      forgetExampleValues();
      rebuildInputRows(res.names);
    }
  } else {
    renderPreview(null);
    pendingFormulaError = res.error || "Could not understand formula";
    clearTimeout(errorTimer);
    if (immediateError || document.activeElement !== formulaInput) {
      setFieldError(formulaInput, formulaError, pendingFormulaError);
    } else {
      errorTimer = setTimeout(() => {
        if (pendingFormulaError && formulaInput.value === formulaText) {
          setFieldError(formulaInput, formulaError, pendingFormulaError);
        }
      }, 700);
    }
  }
}

function scheduleInspect() {
  clearTimeout(inspectTimer);
  clearTimeout(errorTimer);
  pendingFormulaError = "";
  setFieldError(formulaInput, formulaError, "");

  const val = formulaInput.value;
  inspectTimer = setTimeout(() => {
    runInspectNow(val);
  }, 250);
}

function setupInsertKeys() {
  insertKeysContainer.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-insert]");
    if (!btn) return;
    const glyph = btn.dataset.insert;
    const start = formulaInput.selectionStart ?? formulaInput.value.length;
    const end = formulaInput.selectionEnd ?? formulaInput.value.length;
    const before = formulaInput.value.slice(0, start);
    const after = formulaInput.value.slice(end);
    formulaInput.value = before + glyph + after;
    const pos = start + glyph.length;
    formulaInput.focus();
    formulaInput.setSelectionRange(pos, pos);
    markResultStale();
    scheduleInspect();
  });
}

function focusFieldError(field, message) {
  if (field === "formula") {
    setFieldError(formulaInput, formulaError, message);
    formulaInput.focus();
    return;
  }
  if (field === "got") {
    setFieldError(gotInput, gotError, message);
    gotInput.focus();
    return;
  }
  if (field && field.startsWith("input:")) {
    const varName = field.slice("input:".length);
    const entry = inputElements.get(varName);
    if (entry) {
      setFieldError(entry.input, entry.error, message);
      entry.input.focus();
      return;
    }
  }
  setFieldError(formulaInput, formulaError, message);
  formulaInput.focus();
}

function scrollResultOnNarrow() {
  if (!window.matchMedia("(max-width: 959px)").matches) {
    return;
  }
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  resultPanel.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
}

function firstEmptyField() {
  if (formulaInput.getAttribute("aria-invalid") === "true") {
    return ["formula", formulaError.textContent];
  }
  for (const name of currentNames) {
    if (!inputElements.get(name).input.value.trim()) {
      return [`input:${name}`, `Enter a value for ${name}, with its unit if it has one.`];
    }
  }
  if (!gotInput.value.trim()) {
    return ["got", "Enter the number you got."];
  }
  return null;
}

function renderIdleStatus() {
  if (isExampleDisplayed) {
    renderStatusMessage(`Example: ${resultPanel.dataset.exampleTitle}`);
  } else if (hasDisplayedResult) {
    markResultStale();
  } else {
    renderStatusMessage("");
  }
}

async function handleSubmit(event) {
  event.preventDefault();
  clearAllFieldErrors();

  const gen = ++activeSolveGen;
  clearTimeout(pairTimer);

  clearTimeout(inspectTimer);

  if (!formulaInput.value.trim()) {
    setBusy(false);
    renderIdleStatus();
    renderPreview(null);
    focusFieldError("formula", "Enter the formula you used.");
    return;
  }

  setBusy(true);
  if (!engine.isReady()) {
    renderStatusMessage("Getting the checker ready. This happens once and takes a few seconds.");
    try {
      await engine.preload();
    } catch (err) {
      if (gen === activeSolveGen) renderFailure(err);
      return;
    }
    if (gen !== activeSolveGen) return;
  }

  // The rows may lag behind the formula if it was edited a moment ago.
  clearTimeout(inspectTimer);
  await runInspectNow(formulaInput.value, { immediateError: true });
  if (gen !== activeSolveGen) return;
  const problem = firstEmptyField();
  if (problem) {
    setBusy(false);
    renderIdleStatus();
    focusFieldError(...problem);
    return;
  }

  const problemSent = readProblem();

  let res;
  try {
    res = await engine.solve(
      problemSent,
      {
        onStartSolving: () => {
          if (gen !== activeSolveGen) return;
          if (!hasDisplayedResult) {
            renderStatusMessage("Checking…");
          }
          pairTimer = setTimeout(() => {
            if (gen === activeSolveGen) {
              renderStatusMessage("Checking pairs of slips…");
            }
          }, 600);
        },
      }
    );
  } catch (err) {
    clearTimeout(pairTimer);
    if (err?.name === "SupersededError" || gen !== activeSolveGen) {
      return;
    }
    renderFailure(err);
    return;
  }

  clearTimeout(pairTimer);
  if (gen !== activeSolveGen) {
    return;
  }
  setBusy(false);

  if (!res.ok) {
    renderIdleStatus();
    focusFieldError(res.field, res.error);
    return;
  }

  renderResult(res, { isExample: false });
  if (JSON.stringify(readProblem()) !== JSON.stringify(problemSent)) {
    markResultStale(); // edited while the check was running
  }
  scrollResultOnNarrow();
}

function init() {
  renderExamplesButtons();
  setupInsertKeys();

  if (EXAMPLES.length > 0) {
    loadExample(EXAMPLES[0]);
  }

  formulaInput.addEventListener("input", () => {
    markResultStale();
    scheduleInspect();
  });

  formulaInput.addEventListener("blur", () => {
    clearTimeout(inspectTimer);
    if (pendingFormulaError) {
      setFieldError(formulaInput, formulaError, pendingFormulaError);
    } else if (engine.isReady()) {
      runInspectNow(formulaInput.value, { immediateError: true });
    }
  });

  gotInput.addEventListener("input", () => {
    setFieldError(gotInput, gotError, "");
    markResultStale();
  });

  form.addEventListener("submit", handleSubmit);

  // Leaving the formula can add rows and move the button away from the pointer
  // before the click lands. Submitting reads the formula itself.
  submitBtn.addEventListener("mousedown", (event) => {
    event.preventDefault();
    clearTimeout(inspectTimer);
  });

  const startPreload = () => {
    engine
      .preload()
      .then(() => runInspectNow(formulaInput.value))
      .catch(() => {
        // If user hasn't submitted yet, keep first paint clean; submit surfaces load error.
      });
  };

  if ("requestIdleCallback" in window) {
    window.requestIdleCallback(startPreload, { timeout: 1500 });
  } else {
    window.setTimeout(startPreload, 50);
  }
}

init();
