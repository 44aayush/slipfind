import { loadPyodide } from "./pyodide/pyodide.mjs";

let pyodide = null;
let inspectFn = null;
let solveFn = null;
let initPromise = null;

async function ensureReady() {
  if (pyodide) {
    return;
  }
  if (!initPromise) {
    initPromise = (async () => {
      pyodide = await loadPyodide({ indexURL: "./pyodide/" });
      const resp = await fetch("./slipfind.zip");
      if (!resp.ok) {
        throw new Error(`Could not load slipfind.zip (${resp.status})`);
      }
      const zipBuffer = await resp.arrayBuffer();
      pyodide.unpackArchive(zipBuffer, "zip");
      pyodide.runPython(`
import json
import sys
if "/home/pyodide" not in sys.path:
    sys.path.insert(0, "/home/pyodide")
from slipfind.api import inspect_formula, solve_json

def _web_inspect_json(formula):
    return json.dumps(inspect_formula(formula))

def _web_solve_json(payload):
    return solve_json(payload)
`);
      inspectFn = pyodide.globals.get("_web_inspect_json");
      solveFn = pyodide.globals.get("_web_solve_json");
    })();
  }
  await initPromise;
}

// Pyodide does not reject when its own download is cut off: it waits forever
// and only an unhandled rejection shows that something went wrong.
self.addEventListener("unhandledrejection", (event) => {
  if (inspectFn) {
    return;
  }
  event.preventDefault();
  self.postMessage({
    type: "init-error",
    error: event.reason instanceof Error ? event.reason.message : String(event.reason),
  });
});

ensureReady()
  .then(() => {
    self.postMessage({ type: "ready" });
  })
  .catch((err) => {
    self.postMessage({
      type: "init-error",
      error: err instanceof Error ? err.message : String(err),
    });
  });

self.onmessage = async (event) => {
  const { id, type, payload } = event.data;
  try {
    await ensureReady();
    if (type === "inspect") {
      const jsonStr = inspectFn(payload.formula);
      self.postMessage({ id, ok: true, result: JSON.parse(jsonStr) });
    } else if (type === "solve") {
      const jsonStr = solveFn(JSON.stringify(payload));
      self.postMessage({ id, ok: true, result: JSON.parse(jsonStr) });
    } else {
      self.postMessage({ id, ok: false, error: `Unknown request type: ${type}` });
    }
  } catch (err) {
    self.postMessage({
      id,
      ok: false,
      error: err instanceof Error ? err.message : String(err),
    });
  }
};
