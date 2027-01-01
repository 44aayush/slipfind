const HARD_STOP_MS = 60_000;
const LOAD_FAILED = "The checker could not be downloaded. Check your connection, then try again.";

let worker = null;
let ready = false;
let readyPromise = null;
let nextId = 1;
let activeSolveId = 0;
const pending = new Map();

export function hasWebAssembly() {
  return (
    typeof WebAssembly === "object" &&
    typeof WebAssembly.instantiate === "function"
  );
}

export function isReady() {
  return ready;
}

function rejectAllPending(err) {
  for (const [, entry] of pending) {
    if (entry.timeoutId) {
      clearTimeout(entry.timeoutId);
    }
    entry.reject(err);
  }
  pending.clear();
}

function resetWorker() {
  if (worker) {
    worker.terminate();
    worker = null;
  }
  ready = false;
  readyPromise = null;
}

export function preload() {
  if (ready) {
    return Promise.resolve();
  }
  if (readyPromise) {
    return readyPromise;
  }

  if (!hasWebAssembly()) {
    const err = new Error(
      "WebAssembly is not available in this browser. Open this page in a current version of Firefox, Chrome, Edge, or Safari."
    );
    err.code = "NO_WASM";
    return Promise.reject(err);
  }

  readyPromise = new Promise((resolve, reject) => {
    let settled = false;
    try {
      worker = new Worker("./worker.js", { type: "module" });
    } catch (err) {
            readyPromise = null;
      reject(err instanceof Error ? err : new Error(String(err)));
      return;
    }

    worker.onmessage = (event) => {
      const msg = event.data;
      if (msg.type === "ready") {
        ready = true;
        if (!settled) {
          settled = true;
          resolve();
        }
        return;
      }
      if (msg.type === "init-error") {
        const err = new Error(LOAD_FAILED);
        err.cause = msg.error;
        resetWorker();
        if (!settled) {
          settled = true;
          reject(err);
        }
        return;
      }

      const entry = pending.get(msg.id);
      if (!entry) {
        return;
      }
      pending.delete(msg.id);
      if (entry.timeoutId) {
        clearTimeout(entry.timeoutId);
      }
      if (msg.ok) {
        entry.resolve(msg.result);
      } else {
        entry.reject(new Error(msg.error || "Worker request failed."));
      }
    };

    worker.onerror = (event) => {
      const err = new Error(ready ? "The checker stopped. Try again." : LOAD_FAILED);
      err.cause = event.message;
      resetWorker();
      rejectAllPending(err);
      if (!settled) {
        settled = true;
        reject(err);
      }
    };
  });

  return readyPromise;
}

export async function inspect(formula) {
  await preload();
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject, timeoutId: null });
    worker.postMessage({ id, type: "inspect", payload: { formula } });
  });
}

export async function solve(payload, { onStartSolving } = {}) {
  const mySolveToken = ++activeSolveId;

  // Cancel any earlier pending solve calls.
  for (const [id, entry] of pending) {
    if (entry.isSolve) {
      pending.delete(id);
      if (entry.timeoutId) {
        clearTimeout(entry.timeoutId);
      }
      const err = new Error("Superseded by a newer check.");
      err.name = "SupersededError";
      entry.reject(err);
    }
  }

  await preload();

  if (mySolveToken !== activeSolveId) {
    const err = new Error("Superseded by a newer check.");
    err.name = "SupersededError";
    throw err;
  }

  onStartSolving?.();

  const id = nextId++;
  return new Promise((resolve, reject) => {
    const timeoutId = setTimeout(() => {
      if (!pending.has(id)) {
        return;
      }
      pending.delete(id);
      resetWorker();
      preload().catch(() => {});
      const err = new Error(
        "The check took longer than 60 seconds and was stopped. The checker has been restarted."
      );
      err.name = "SolveTimeoutError";
      reject(err);
    }, HARD_STOP_MS);

    pending.set(id, { resolve, reject, timeoutId, isSolve: true });
    worker.postMessage({ id, type: "solve", payload });
  });
}
