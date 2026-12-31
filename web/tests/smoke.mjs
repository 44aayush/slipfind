import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const siteDir = path.join(repoRoot, "_site");
const pyodideDir = path.join(repoRoot, "node_modules/pyodide");
const pyodideEntry = path.join(pyodideDir, "pyodide.mjs");
const zipPath = path.join(siteDir, "slipfind.zip");
const examplesPath = path.join(siteDir, "examples.json");

for (const required of [pyodideEntry, zipPath, examplesPath]) {
  if (!fs.existsSync(required)) {
    console.error(`Missing required file: ${required}`);
    process.exit(1);
  }
}

const { loadPyodide } = await import(pathToFileURL(pyodideEntry).href);
const pyodide = await loadPyodide({ indexURL: pyodideDir + path.sep });

const zipBytes = new Uint8Array(fs.readFileSync(zipPath));
pyodide.unpackArchive(zipBytes, "zip");
pyodide.runPython(`
import sys
if "/home/pyodide" not in sys.path:
    sys.path.insert(0, "/home/pyodide")
from slipfind.api import solve_json
`);
const solveJson = pyodide.globals.get("solve_json");

const examples = JSON.parse(fs.readFileSync(examplesPath, "utf-8"));
if (!Array.isArray(examples) || examples.length === 0) {
  console.error("examples.json is empty or invalid");
  process.exit(1);
}

let failures = 0;
for (const ex of examples) {
  const payload = JSON.stringify({
    formula: ex.formula,
    inputs: ex.inputs,
    got: ex.got,
  });
  const actual = JSON.parse(solveJson(payload));
  const expected = ex.result;

  const actualLabel = actual.matches?.[0]?.label ?? null;
  const expectedLabel = expected.matches?.[0]?.label ?? null;

  if (
    actual.ok !== true ||
    actual.verdict !== expected.verdict ||
    actualLabel !== expectedLabel ||
    actual.correct !== expected.correct
  ) {
    console.error(
      `MISMATCH for ${ex.id}: expected verdict=${expected.verdict}, label=${expectedLabel}, correct=${expected.correct}; ` +
        `got ok=${actual.ok}, verdict=${actual.verdict}, label=${actualLabel}, correct=${actual.correct}`
    );
    failures++;
  } else {
    console.log(`OK ${ex.id}: ${actual.verdict} — ${actualLabel}`);
  }
}

if (failures > 0) {
  process.exit(1);
}
console.log(`Smoke check passed (${examples.length} examples).`);
