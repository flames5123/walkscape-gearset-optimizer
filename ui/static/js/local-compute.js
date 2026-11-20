/*
 * Shared client-side (Pyodide) compute helper (FAC: local_optimization).
 *
 * runLocalCompute(task, payload) routes work to a persistent Web Worker that
 * runs the WalkScape Python locally. A SEPARATE worker instance is used per
 * task type so module state never mixes (optimize purges optimizer modules;
 * crafting-tree relies on cached game data) — mirroring the server, which runs
 * optimize in a subprocess but the crafting tree in-process.
 *
 * All Python stdout/stderr from the worker is re-emitted here via
 * console.log/console.error ([local-opt] / [local-tree]) so it flows through
 * debug-console.js and is captured in bug reports. The result is delivered via
 * the worker's {type:'result'} message, independent of the log stream.
 *
 * Tasks:
 *   'optimize'           payload: { requestData }
 *   'crafting-tree-calc' payload: { nodes, global_settings, session_data }
 */

// Cache-bust the Worker script URL. `new Worker(url)` fetches its script via
// the HTTP cache independently of the JS module graph; without a version query
// a stale worker script can keep running even after a deploy (observed: the
// goals-report worker-recycle fix was deployed + served no-store, yet Firefox
// kept executing the OLD worker, so the OOM persisted). Bump WORKER_BUILD
// whenever optimize-local-worker.js changes to force a fresh fetch.
const WORKER_BUILD = 'pyodide-314-1';
const WORKER_URL = "/static/js/optimize-local-worker.js?b=" + WORKER_BUILD;
const _workers = {}; // task -> Worker (one persistent instance each)

// POST JSON with retry/backoff across transient server outages (deploy 502/503
// /504 or a dropped connection for ~20-30s). The local goals-report finalize
// MUST survive a server blip: if it doesn't land, the run stays 'running' in
// the DB, the Optimize button stays disabled, and the user can't start a new
// run until the orphan-resume sweeper eventually reconciles it. Retrying keeps
// the run-completion reliable across a deploy.
async function _postJsonWithRetry(url, bodyObj, { retries = 8, baseDelayMs = 2000 } = {}) {
  let lastErr = null;
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const r = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(bodyObj),
      });
      if (r.ok || ![429, 500, 502, 503, 504].includes(r.status)) return r;
      lastErr = new Error('HTTP ' + r.status);
    } catch (e) {
      lastErr = e;
    }
    if (attempt < retries) {
      const delay = Math.min(baseDelayMs * Math.pow(1.5, attempt), 10000);
      await new Promise((res) => setTimeout(res, delay));
    }
  }
  throw lastErr || new Error('_postJsonWithRetry: exhausted retries');
}

const LOG_TAG = {
  "optimize": "[local-opt]",
  "crafting-tree-calc": "[local-tree]",
  "crafting-tree-optimize": "[local-tree-opt]",
  "travel-optimize": "[local-travel]",
  "fastest-craft": "[local-fc]",
};

function _newWorker() {
  return new Worker(WORKER_URL, { type: "module" });
}

function _getWorker(task) {
  if (!_workers[task]) {
    _workers[task] = _newWorker();
  }
  return _workers[task];
}

// Ref-counted beforeunload guard. While any local compute is in flight, warn
// the user before they reload/close (a reload kills the worker and loses the
// in-progress run). Ref-counted so concurrent runs don't disarm prematurely.
let _guardCount = 0;
function _beforeUnload(e) {
  e.preventDefault();
  e.returnValue = ''; // required for the native "Leave site?" prompt
  return '';
}
export function armUnloadGuard() {
  if (_guardCount === 0) window.addEventListener('beforeunload', _beforeUnload);
  _guardCount++;
}
export function disarmUnloadGuard() {
  _guardCount = Math.max(0, _guardCount - 1);
  if (_guardCount === 0) window.removeEventListener('beforeunload', _beforeUnload);
}

// --- Leave-page -> server handoff (goals report) -----------------------------
// When the user navigates away / closes the tab while a LOCAL goals-report run
// is in flight AND has "Finish on server if I leave the page" enabled, beacon
// the server to finish the run (it has the cached jobs + completed scopes in
// the DB; a --resume worker runs only the remainder). Uses `pagehide` (real
// unload) + sendBeacon, which is the iOS-reliable pattern — NOT
// visibilitychange, so a mere tab-switch (worker keeps running) doesn't hand
// off. In-app SPA navigation doesn't fire pagehide, so it's unaffected too.
let _activeLocalGoalsRun = null; // { run_id, session_uuid }
let _leaveHandoffBeaconed = false;
function _maybeFinishOnServerBeacon() {
  if (_leaveHandoffBeaconed) return;
  const run = _activeLocalGoalsRun;
  if (!run || !run.run_id || !run.session_uuid) return;
  if (!(window.settingsModal && window.settingsModal.finishOnServerOnLeave)) return;
  _leaveHandoffBeaconed = true;
  try {
    const blob = new Blob(
      [JSON.stringify({ run_id: run.run_id, session_uuid: run.session_uuid })],
      { type: 'application/json' });
    navigator.sendBeacon('/api/stats-report/finish-on-server', blob);
    console.log('[local-goals] page leaving — handed run off to the server to finish');
  } catch (e) { /* best-effort */ }
}
if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', _maybeFinishOnServerBeacon);
}

export function runLocalCompute(task, payload, opts) {
  return new Promise((resolve, reject) => {
    const worker = _getWorker(task);
    const tag = LOG_TAG[task] || "[local]";
    const reqId = task + "_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8);

    let settled = false;
    const settle = (fn, arg) => {
      if (settled) return;
      settled = true;
      worker.removeEventListener("message", onMessage);
      disarmUnloadGuard();
      fn(arg);
    };

    const onMessage = (ev) => {
      const m = ev.data || {};
      if (m.type === "log") {
        // Route worker Python output to the page console (bug-report capture).
        if (m.stream === "stderr") console.error(tag, m.line);
        else console.log(tag, m.line);
        return;
      }
      if (m.type === "ready") {
        console.log(tag, "Pyodide ready");
        return;
      }
      if (m.id && m.id !== reqId) return; // a different request's message
      if (m.type === "progress") {
        if (opts && typeof opts.onProgress === "function") {
          try { opts.onProgress(m.done, m.total); } catch (e) { /* non-fatal */ }
        }
        return;
      }
      if (m.type === "result") {
        settle(resolve, m.result);
      } else if (m.type === "error") {
        settle(reject, new Error(m.error || "unknown local compute error"));
      }
    };

    worker.addEventListener("message", onMessage);
    worker.onerror = (e) => {
      settle(reject, new Error("local compute worker crashed: " + (e.message || e.filename || "unknown")));
    };

    armUnloadGuard();
    worker.postMessage(Object.assign({ id: reqId, task }, payload));
  });
}

/**
 * Run a crafting-tree OPTIMIZE locally (FAC: local_optimization). Runs the
 * shared core in a Pyodide worker (same logic as the server), then POSTs the
 * resulting task snapshot (completed_nodes + final_nodes + status) to
 * /api/crafting-tree/optimize-local-result so the existing optimize-status
 * poll picks it up. The unload guard is armed for the run (runLocalCompute).
 *
 * payload: { optimization_id, session_uuid, nodes, global_settings,
 *            session_data, ui_config, node_ids, depth_optimize }
 */
export async function runCraftingTreeOptimizeLocal(payload) {
  const result = await runLocalCompute('crafting-tree-optimize', { payload });
  try {
    await fetch('/api/crafting-tree/optimize-local-result', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_uuid: payload.session_uuid,
        optimization_id: payload.optimization_id,
        status: result.status || 'complete',
        completed_nodes: result.completed_nodes || [],
        pending: result.pending || 0,
        total: result.total || 0,
        final_nodes: result.final_nodes,
      }),
    });
  } catch (e) {
    console.error('[local-tree-opt] result POST failed:', e);
    throw e;
  }
  return result;
}

/**
 * Run Steps per Recipe (Fastest Craft) locally in Pyodide (FAC:
 * local_optimization). Computes every selected item across variants x qualities
 * on-device using the SAME exact B&B solver + cross-item reuse the server uses,
 * then POSTs the computed details to /api/fastest-craft/local-result so the
 * SERVER applies the DB-bound layer (persist + owned_counts banked +
 * base-dominance bitmap). onProgress(done, total) drives the goals progress bar
 * from the per-cell callback — no 0/0, no 3s server poll.
 *
 * payload: { session_uuid, selected_ids:[chip ids]|null, session_data, ui_config }
 * returns: { items:[...], count } (the computed payload, pre-persist)
 */
export async function runFastestCraftLocal(payload, onProgress) {
  const result = await runLocalCompute('fastest-craft', { payload }, { onProgress });
  try {
    const r = await _postJsonWithRetry('/api/fastest-craft/local-result', {
      session_uuid: payload.session_uuid,
      items: (result && result.items) || [],
    });
    if (!r.ok) throw new Error('local-result POST HTTP ' + r.status);
  } catch (e) {
    console.error('[local-fc] result POST failed:', e);
    throw e;
  }
  return result;
}

// --- Subtree-parallel crafting-tree optimize ---------------------------------
// Crafting-tree nodes are DEPENDENT (a parent consumes its children's optimized
// metrics), so we can't shard all nodes like the goals report. But the target's
// independent BRANCHES (each direct child of the root + its descendants) ARE
// disjoint, so we optimize each branch in parallel on its own worker — scoped
// via the `node_ids` the shared core already honors — then merge and run one
// final pass for the root. The server core + worker are reused UNCHANGED; this
// is purely a client-side coordinator (mirrors how the goals report shards
// independent units across the pool).
//
// Falls back to the single-worker path for trees with <2 branches, an unusual
// shape, or if any branch fails — so correctness never depends on the split.

const _ctOptPool = []; // persistent pool of crafting-tree-optimize workers
function _getCtOptWorkers(n) {
  while (_ctOptPool.length < n) _ctOptPool.push(_newWorker());
  return _ctOptPool.slice(0, n);
}

// Run ONE crafting-tree-optimize task on a SPECIFIC worker (so branches run
// concurrently on different workers). Resolves with the worker's result
// {status, completed_nodes, final_nodes, pending, total}.
function _ctOptimizeOnWorker(worker, payload) {
  return new Promise((resolve, reject) => {
    const tag = '[local-tree-opt]';
    const reqId = 'cto_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
    const onMessage = (ev) => {
      const m = ev.data || {};
      if (m.type === 'log') { (m.stream === 'stderr' ? console.error : console.log)(tag, m.line); return; }
      if (m.type === 'ready') { return; }
      if (m.id && m.id !== reqId) return;
      if (m.type === 'result') { worker.removeEventListener('message', onMessage); resolve(m.result); }
      else if (m.type === 'error') { worker.removeEventListener('message', onMessage); reject(new Error(m.error || 'ct optimize error')); }
    };
    worker.addEventListener('message', onMessage);
    worker.onerror = (e) => { worker.removeEventListener('message', onMessage); reject(new Error('ct worker crashed: ' + ((e && (e.message || e.filename)) || 'unknown'))); };
    worker.postMessage({ id: reqId, task: 'crafting-tree-optimize', payload });
  });
}

// Partition nodes into the root, its independent branches (each a root-child +
// all descendants), and the root-chain (everything not in a branch). Returns
// null when the shape isn't safely parallelizable (≠1 root, or <2 branches).
function _partitionTree(nodes) {
  const byId = {};
  for (const n of nodes) byId[n.node_id] = n;
  const childrenOf = {};
  const roots = [];
  for (const n of nodes) {
    const pid = n.parent_id;
    if (pid && byId[pid]) (childrenOf[pid] = childrenOf[pid] || []).push(n.node_id);
    else roots.push(n.node_id);
  }
  if (roots.length !== 1) return null;
  const rootId = roots[0];
  const rootChildren = childrenOf[rootId] || [];
  if (rootChildren.length < 2) return null; // linear/narrow tree — no parallelism win
  const branches = rootChildren.map((childId) => {
    const ids = [];
    const stack = [childId];
    while (stack.length) {
      const id = stack.pop();
      ids.push(id);
      for (const c of (childrenOf[id] || [])) stack.push(c);
    }
    return ids;
  });
  const branchSet = new Set(branches.flat());
  const rootChain = nodes.map((n) => n.node_id).filter((id) => !branchSet.has(id));
  return { rootId, branches, rootChain };
}

// Extract a branch's (possibly Best(auto)-restructured) subtree from a worker
// result by walking parent_id from the branch root in the RESULT — so spliced
// nodes / changed node_ids are captured correctly.
function _subtreeNodes(resultNodes, branchRootId) {
  const byId = {}; const childrenOf = {};
  for (const n of resultNodes) {
    byId[n.node_id] = n;
    const p = n.parent_id;
    if (p) (childrenOf[p] = childrenOf[p] || []).push(n.node_id);
  }
  const out = []; const stack = [branchRootId];
  while (stack.length) {
    const id = stack.pop();
    const n = byId[id];
    if (!n) continue;
    out.push(n);
    for (const c of (childrenOf[id] || [])) stack.push(c);
  }
  return out;
}

/**
 * Subtree-parallel crafting-tree optimize. Same external contract as
 * runCraftingTreeOptimizeLocal (POSTs the final snapshot to the ingest
 * endpoint), but optimizes independent branches concurrently. Falls back to the
 * single-worker path when the tree can't be safely split or a branch fails.
 */
export async function runCraftingTreeOptimizeLocalParallel(payload) {
  const tag = '[local-tree-opt]';
  const part = _partitionTree(payload.nodes || []);
  if (!part) {
    return runCraftingTreeOptimizeLocal(payload); // <2 branches / unusual shape
  }
  const n = Math.min(part.branches.length, computeLocalWorkerCount(localCorePct(), _localCores()));
  console.log(tag, `subtree-parallel: ${part.branches.length} branches across ${n} worker(s)`);
  armUnloadGuard();
  try {
    const workers = _getCtOptWorkers(n);
    const branchResults = await Promise.all(part.branches.map((branchIds, i) =>
      _ctOptimizeOnWorker(workers[i % workers.length], Object.assign({}, payload, { node_ids: branchIds }))
        .catch((e) => { console.error(tag, 'branch', i, 'failed:', e); return null; })
    ));
    if (branchResults.some((r) => !r || !r.final_nodes)) {
      // A branch failed — abandon the split and run the whole tree single-worker
      // so the result is never partial.
      console.warn(tag, 'a branch failed — falling back to single-worker run');
      return runCraftingTreeOptimizeLocal(payload);
    }

    // Merge: start from the original nodes, replace each branch's subtree with
    // its worker's (possibly restructured) subtree.
    const masterById = {};
    for (const node of payload.nodes) masterById[node.node_id] = node;
    let completed = [];
    for (let i = 0; i < part.branches.length; i++) {
      const res = branchResults[i];
      const branchRootId = part.branches[i][0];
      const sub = _subtreeNodes(res.final_nodes, branchRootId);
      for (const oldId of part.branches[i]) delete masterById[oldId];
      for (const node of sub) masterById[node.node_id] = node;
      if (res.completed_nodes) completed = completed.concat(res.completed_nodes);
    }
    const mergedNodes = Object.values(masterById);

    // Final pass: optimize the root-chain against the merged tree (the core
    // recalcs so the root sees the branches' fresh child metrics).
    const finalRes = await _ctOptimizeOnWorker(workers[0],
      Object.assign({}, payload, { nodes: mergedNodes, node_ids: part.rootChain }));
    const finalNodes = (finalRes && finalRes.final_nodes) || mergedNodes;
    if (finalRes && finalRes.completed_nodes) completed = completed.concat(finalRes.completed_nodes);

    await fetch('/api/crafting-tree/optimize-local-result', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_uuid: payload.session_uuid,
        optimization_id: payload.optimization_id,
        status: 'complete',
        completed_nodes: completed,
        pending: 0,
        total: completed.length,
        final_nodes: finalNodes,
      }),
    });
    return { status: 'complete', completed_nodes: completed, final_nodes: finalNodes };
  } finally {
    disarmUnloadGuard();
  }
}

/**
 * Run a column-3 travel gearset optimization locally (FAC: local_optimization).
 * Runs the UNMODIFIED ui.travel_optimize_worker.main() in a Pyodide worker, then
 * POSTs the resulting response dict to /api/travel/optimize/local-result so the
 * server persists the named gearset + marks the task complete (identical DB
 * outcome to the server subprocess path). The unload guard is armed for the run.
 *
 * @param {Object} payload { task_key, request_data } from the server's
 *        run_local response to /api/travel/optimize.
 * @returns the worker's result dict (gearset_export, stats, alternatives, ...).
 */
export async function runTravelOptimizeLocal(payload) {
  const result = await runLocalCompute('travel-optimize', { requestData: payload.request_data });
  await _postJsonWithRetry('/api/travel/optimize/local-result', {
    task_key: payload.task_key,
    result,
  });
  return result;
}

/** True when the local_optimization FAC is on AND the user enabled the toggle. */
export function isLocalComputeEnabled() {
  return !!(
    window._featureFlags && window._featureFlags.local_optimization &&
    window.settingsModal && window.settingsModal.runLocalOptimization
  );
}

/**
 * Run a goals-report (stats report) run locally, ACROSS MULTIPLE Pyodide
 * workers in parallel.
 *
 * The server runs the goals report SERIALLY (STATS_REPORT_WORKER_CONCURRENCY=1,
 * lock-serialized), and Pyodide's WASM penalty (~3-5x) roughly cancels a fast
 * laptop's per-core advantage — so a single local worker is no faster than the
 * server. The win that is available locally and NOT on the serial server is
 * PARALLELISM: run N workers across the user's cores, each computing a shard of
 * the jobs (job i -> worker i % N). ~10 jobs across ~5 workers ≈ ~5x.
 *
 * Each shard worker builds the identical job list and runs only its indices,
 * POSTing its own scopes to /api/stats-report/local-scope. This coordinator
 * aggregates per-shard progress into a single global count (relayed to
 * onProgress, which the page renders via the statsReportLocalProgress event)
 * and finalizes the run EXACTLY ONCE after every shard has drained its POSTs.
 *
 * payload: { run_params, session, completed?, jobCountHint? }
 */
const _srPool = [];         // persistent pool of stats-report shard workers

// Percentage of logical CPU cores to run local optimization on. Lives in
// localStorage so it's readable synchronously here (outside the settings
// modal, which writes it). Default 50%. There is NO hard cap any more — the
// percentage IS the bound (100% = every core). NOTE: each worker is a full
// Pyodide instance (~hundreds of MB), so a high percentage on a many-core
// device can exhaust memory (earlier a fixed 6 workers OOMed). The default 50%
// keeps headroom; higher is the user's explicit choice.
export function localCorePct() {
  let pct = 50;
  try {
    const v = parseInt(localStorage.getItem('localCoresPct') || '50', 10);
    if (Number.isFinite(v) && v > 0) pct = v;
  } catch (_) { /* non-fatal */ }
  return Math.min(100, Math.max(1, pct));
}

// cores × pct, rounded, clamped to [1, cores]. Shared by the worker-pool sizing
// here AND the settings "cores that will be used" readout so they always match.
export function computeLocalWorkerCount(pct, cores) {
  const c = (cores && cores > 0) ? cores : 4;
  const p = Math.min(100, Math.max(1, pct || 50));
  return Math.max(1, Math.min(c, Math.round(c * p / 100)));
}

function _localCores() {
  return (typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 4;
}

function _statsWorkerCount(jobCountHint) {
  // Cores to use = chosen percentage of this device's cores (no cap), but never
  // more workers than there are jobs to run.
  let n = computeLocalWorkerCount(localCorePct(), _localCores());
  if (jobCountHint && jobCountHint > 0) n = Math.min(n, jobCountHint);
  return Math.max(1, n);
}

function _getStatsWorkers(n) {
  while (_srPool.length < n) _srPool.push(_newWorker());
  return _srPool.slice(0, n);
}

// Boot a single worker to the point its Pyodide runtime + bundle are loaded,
// resolving on the worker's 'ready' (or a 'warmup' result). Cold boots fetch
// the force-cache bundle zip; when N cold workers fetch it SIMULTANEOUSLY the
// browser aborts the duplicate in-flight cache writes and the losers throw
// "The operation was aborted." (observed: FC-only runs fanned out to 3 cold
// workers, 2 died instantly, their shard's items were silently never solved).
// The normal-report path never hits this because planStatsAssignment boots
// workers[0] alone first. Prewarming serializes the first cold boot so the
// bundle is cached before the rest fetch it. Resolves (never rejects) so a
// warmup failure degrades to the fan-out attempting anyway.
function _prewarmWorker(worker, label) {
  return new Promise((resolve) => {
    const subId = 'warmup_' + (label || '0') + '_' + Math.random().toString(36).slice(2, 8);
    let settled = false;
    const done = () => { if (settled) return; settled = true; clearTimeout(wd); worker.removeEventListener('message', onMessage); resolve(); };
    const wd = setTimeout(done, 120000); // generous: cold Pyodide boot + bundle
    function onMessage(ev) {
      const m = ev.data || {};
      if (m.type === 'log') return;
      if (m.type === 'ready') { done(); return; }
      if (m.id && m.id === subId) done();
    }
    worker.addEventListener('message', onMessage);
    worker.onerror = () => done();
    try { worker.postMessage({ id: subId, task: 'warmup' }); } catch (_) { done(); }
  });
}

/**
 * Terminate ALL in-flight local-compute Pyodide workers (task singletons +
 * crafting-tree-optimize pool + stats-report shard pool) and clear the pools.
 *
 * Used when a goals-report run reaches a terminal/abort state so the browser's
 * Pyodide workers stop grinding immediately instead of continuing to churn CPU
 * after the UI has given up (bug: a local Steps-per-Recipe run kept logging
 * [local-fc] EXACT solves for minutes after an error toast fired). The next
 * local run lazily re-creates fresh workers via the _get* helpers, so clearing
 * the pools here is safe. Best-effort: a failed terminate never throws.
 */
export function terminateLocalComputeWorkers() {
  let n = 0;
  for (const task of Object.keys(_workers)) {
    try { _workers[task].terminate(); n++; } catch (_) { /* ignore */ }
    delete _workers[task];
  }
  while (_ctOptPool.length) {
    try { _ctOptPool.pop().terminate(); n++; } catch (_) { /* ignore */ }
  }
  while (_srPool.length) {
    try { _srPool.pop().terminate(); n++; } catch (_) { /* ignore */ }
  }
  try { console.log('[local-compute] terminated ' + n + ' worker(s) on abort/terminal'); } catch (_) { /* ignore */ }
  return n;
}

export function runStatsReportLocal(payload, onProgress) {
  const tag = '[local-goals]';
  console.log(tag, 'coordinator build ' + WORKER_BUILD);
  const baseId = 'sr_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
  const runId = (payload && payload.run_params && payload.run_params.run_id) || null;

  // Browser-side diagnostics (per-shard [local-timing] lines + the LPT cost
  // balance) collected across all passes and relayed ONCE to the server at the
  // end, so they land in server_logs / bug reports (docker logs; the page
  // console is not captured). Best-effort — never blocks or fails the run.
  const relayLines = [];
  const relayClientLog = (lines) => {
    if (!lines || !lines.length) return Promise.resolve();
    return _postJsonWithRetry('/api/stats-report/client-log',
      { run_id: runId, lines: lines.slice(0, 200) }, { retries: 2, baseDelayMs: 500 })
      .catch(() => { /* diagnostics are best-effort */ });
  };

  // Jobs a worker runs before it's recycled (terminate + respawn) to reset its
  // Pyodide WASM heap. The recipe optimizer accreted memory across jobs in one
  // interpreter and threw MemoryError after ~150 jobs, storing metric 0 for the
  // rest. Recycling is the hard guarantee a long shard never exhausts the heap.
  const SR_RECYCLE_CHUNK = 15;
  const SR_MAX_CHUNKS = 60; // safety bound vs a pathological non-OOM job looping

  // ── Per-category parallelism policy ─────────────────────────────────────
  // chests_recipes re-optimizes EACH recipe across every crafting service (the
  // kitchens/looms), so one job allocates far more than the per-activity
  // categories. At the default 3-wide parallelism those concurrent WASM heaps
  // exhausted device memory and the heavy recipes threw MemoryError -> stored
  // metric 0 (skipped) and the run hung on "Finishing" retrying them (bug
  // 46fadf03). Fix: run each category GROUP as its own sharded pass with its
  // own worker count + recycle chunk, so ONLY the heavy category loses
  // parallelism; the light categories keep full speed. Tunable per category.
  // 2026-07-06: even 2-wide OOMed (bug 7091473e) once "include consumables"
  // folds the consumable into the recipe search slot (bigger combo space), so
  // chests_recipes is now fully serial (1 worker) with a small recycle chunk.
  const SR_CATEGORY_WORKER_CAP = { chests_recipes: 1 };     // default: defaultWorkers
  // chests_recipes previously used a tiny recycle chunk (4) to bound the GREEDY
  // optimizer's per-interpreter memory growth. The exact optimizer is
  // memory-light, and chunk=4 * SR_MAX_CHUNKS(60) = a 240-job HARD CAP that
  // silently dropped recipes past 240 (e.g. 9 of 249 never ran until a manual
  // rerun). Match the default chunk so the cap (60*15=900) clears the full set.
  const SR_CATEGORY_RECYCLE_CHUNK = { chests_recipes: 15 };  // default: SR_RECYCLE_CHUNK
  const defaultWorkers = _statsWorkerCount(payload && payload.jobCountHint);

  // Partition the run's categories into groups sharing a worker cap; same-cap
  // categories run together in one pass. Higher-parallelism (light) groups run
  // first; the throttled heavy group runs LAST, alone, for max memory headroom.
  const _allCatsRaw = (payload && payload.run_params && payload.run_params.categories) || [];
  // fastest_craft is NOT a sharded job category — it has no per-scope jobs in
  // _sr_build (building 0 jobs made its pass finish in 0.0s and POST
  // /local-complete before the real compute ran). It runs as a dedicated FC
  // PHASE after the regular passes (mirroring the server's monolithic
  // run_fastest_craft_category), inside THIS shared path, before finalize.
  const _hasFC = _allCatsRaw.indexOf('fastest_craft') !== -1;
  // XP per Recipe is also not a sharded job category: it runs as its own
  // phase after Steps per Recipe (its trees build on the FC result), fanned
  // across the same worker pool, one (item, variant) unit per task.
  const _xpSkills = (((payload && payload.run_params && payload.run_params.skills_by_category) || {}).xp_per_recipe) || [];
  const _hasXP = _allCatsRaw.indexOf('xp_per_recipe') !== -1 && _xpSkills.length > 0;
  const _allCats = _allCatsRaw.filter((c) => c !== 'fastest_craft' && c !== 'xp_per_recipe');
  const _capOf = (c) => Math.max(1, Math.min(SR_CATEGORY_WORKER_CAP[c] || defaultWorkers, defaultWorkers));
  const _chunkOf = (c) => SR_CATEGORY_RECYCLE_CHUNK[c] || SR_RECYCLE_CHUNK;
  const _groupMap = new Map();
  for (const c of _allCats) {
    const cap = _capOf(c);
    const g = _groupMap.get(cap) || { cats: [], chunk: SR_RECYCLE_CHUNK };
    g.cats.push(c);
    g.chunk = Math.min(g.chunk, _chunkOf(c));
    _groupMap.set(cap, g);
  }
  let _groups = [..._groupMap.entries()].map(([cap, g]) => ({ workers: cap, cats: g.cats, chunk: g.chunk }));
  if (!_groups.length) _groups = [{ workers: defaultWorkers, cats: _allCats, chunk: SR_RECYCLE_CHUNK }];
  _groups.sort((a, b) => b.workers - a.workers);

  // Free pooled workers beyond what a pass needs, so a throttled pass actually
  // reclaims the memory the wider prior pass held (idle Pyodide workers keep
  // hundreds of MB resident). Preserves warm reuse when the pool already fits.
  const _resetStatsPoolTo = (want) => {
    while (_srPool.length > want) { try { _srPool.pop().terminate(); } catch (_) { /* ignore */ } }
  };

  // ── Cumulative progress across all category passes ──────────────────────
  let globalTotal = 0;   // full job count across ALL categories (summed per pass)
  let doneBase = 0;      // jobs attempted in prior (finished) passes
  let perShardDone = []; // current pass, per shard
  let passTotalSeen = 0; // current pass's own reported global_total
  // FC denominator RESERVE: the fastest_craft phase's planned cells
  // (fc_todo + target_items_missing), fetched ONCE up front (async body below)
  // and folded into the denominator from the FIRST tick, so the count never
  // JUMPS when the FC phase starts and never GROWS mid-run.
  let _fcReserve = 0;      // fixed FC cell count added to every emit's total
  let _chestDone = 0;      // chest activities /plan already solved server-side;
                           // added to BOTH done and total so they show as done.
  let _fcPlanEarly = null; // the /plan response, reused by the FC phase
  // The goals report's OWN pet/consumable options live in run_params, not the
  // global ui_config. Forward them to /plan so server-side chest generation
  // solves with the SAME settings (pets, consumables, "ignore < N owned").
  const _fcPlanOpts = (rp) => {
    const o = {}; rp = rp || {};
    ['include_pets', 'include_consumables', 'use_pet_ability',
     'include_fine_consumables', 'consumable_min_owned_enabled',
     'consumable_min_owned', 'consumable_min_owned_operator',
     'consumable_use_hidden'].forEach((k) => { if (rp[k] !== undefined) o[k] = rp[k]; });
    // Job-board "Find & rerun steps for you" scopes the FC solve to the board's
    // own goal craft refs; /plan intersects its candidate set with them so the
    // local run's todo_refs (-> fcPayload.only_refs) cover only those items.
    if (Array.isArray(rp.fastest_craft_refs) && rp.fastest_craft_refs.length) {
      o.fastest_craft_refs = rp.fastest_craft_refs;
    }
    return o;
  };
  // Every progress emit goes through _report, which adds the XP per Recipe
  // units (reserved up front) on top of the regular + FC counts.
  let _xpReserve = 0, _xpDone = 0, _lastD = 0, _lastT = 0;
  const _report = (d, t) => {
    _lastD = d; _lastT = t;
    if (onProgress) onProgress(d + _xpDone, t + _xpReserve);
  };
  const emit = () => {
    if (!onProgress) return;
    let done = doneBase + perShardDone.reduce((a, b) => a + b, 0);
    if (globalTotal > 0) done = Math.min(done, globalTotal);
    try { _report(done + _chestDone, globalTotal + _fcReserve + _chestDone); } catch (e) { /* ignore */ }
  };

  console.log(tag, 'running locally: ' + _groups.map(g => g.cats.join('+') + '@' + g.workers + 'w/c' + g.chunk).join(', '));
  // Track this run so the pagehide handler can hand it off to the server if
  // the user leaves with "Finish on server if I leave" enabled.
  _activeLocalGoalsRun = { run_id: runId, session_uuid: (payload && payload.run_params && payload.run_params.session_uuid) || null };
  _leaveHandoffBeaconed = false;
  armUnloadGuard();

  // Pass-scoped mutable bindings that runChunk/runShard close over. The driver
  // reassigns them before each category pass. Passes run sequentially (awaited),
  // so only one pass is ever in flight — the shared bindings are safe.
  let n = defaultWorkers;
  let workers = [];
  let srChunk = SR_RECYCLE_CHUNK;
  let passParams = payload.run_params;
  let completedIn = (payload.completed || []);
  let passId = '';
  let passAssignment = null;   // Option 2: authoritative LPT map for this pass

  // Run ONE chunk (up to srChunk jobs) of shard k on `worker`, with the
  // jobs already finished by this shard passed as `completed` so _sr_build skips
  // them. Resolves with the chunk's totals + remaining + completed_idents.
  const runChunk = (worker, k, completedForShard, chunkBase) => new Promise((resolve) => {
    const subId = baseId + passId + '_s' + k + '_c' + completedForShard.length;
    // Inactivity watchdog: a worker that OOMs WHILE serializing its result
    // (MemoryError in json.dumps) can die without ever posting 'result' or
    // 'error' and without firing worker.onerror -- the chunk Promise then
    // never resolves, the shard hangs, and the whole run sits at
    // "finishing..." forever (prod bug). Any message (log/progress/result)
    // re-arms the timer; if the worker goes silent for WATCHDOG_MS we
    // terminate it and resolve with an error so the shard/run can proceed.
    const WATCHDOG_MS = 120000;
    let settled = false;
    let wd = null;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      clearTimeout(wd);
      worker.removeEventListener('message', onMessage);
      resolve(val);
    };
    const arm = () => {
      clearTimeout(wd);
      wd = setTimeout(() => {
        console.error(tag, 'shard ' + k + ' watchdog: no activity for ' + (WATCHDOG_MS / 1000) + 's — terminating wedged worker');
        try { worker.terminate(); } catch (_) { /* ignore */ }
        finish({ ok: 0, failed: 0, done: 0, remaining: 0, completed_idents: [], error: 'worker timeout' });
      }, WATCHDOG_MS);
    };
    function onMessage(ev) {
      arm(); // any message proves the worker is still alive
      const m = ev.data || {};
      if (m.type === 'log') {
        if (m.stream === 'stderr') console.error(tag, m.line);
        else console.log(tag, m.line);
        // Capture per-shard timing for the server-side relay (bug reports).
        if (m.line && m.line.indexOf('[local-timing]') >= 0) relayLines.push(m.line);
        return;
      }
      if (m.type === 'ready') { console.log(tag, 'Pyodide ready'); return; }
      if (m.id && m.id !== subId) return; // another shard's / chunk's message
      if (m.type === 'progress') {
        if (typeof m.global_total === 'number' && m.global_total > passTotalSeen) {
          globalTotal += (m.global_total - passTotalSeen);
          passTotalSeen = m.global_total;
        }
        perShardDone[k] = chunkBase + (m.done || 0);
        emit();
        return;
      }
      if (m.type === 'result') {
        const r = m.result || {};
        finish({ ok: r.ok || 0, failed: r.failed || 0, done: r.done || 0,
                 remaining: r.remaining || 0, completed_idents: r.completed_idents || [] });
      } else if (m.type === 'error') {
        console.error(tag, 'shard ' + k + ' failed:', m.error);
        finish({ ok: 0, failed: 0, done: 0, remaining: 0, completed_idents: [], error: m.error || 'shard error' });
      }
    }
    worker.addEventListener('message', onMessage);
    worker.onerror = (e) => {
      console.error(tag, 'shard ' + k + ' worker crashed:', (e && (e.message || e.filename)) || 'unknown');
      finish({ ok: 0, failed: 0, done: 0, remaining: 0, completed_idents: [], error: 'worker crashed' });
    };
    arm();
    worker.postMessage({
      id: subId,
      task: 'stats-report',
      shard_index: k,
      shard_count: n,
      max_jobs: srChunk,
      run_params: passParams,
      session: payload.session,
      assignment: passAssignment,
      completed: completedIn.concat(completedForShard),
    });
  });

  // Drive shard k across recycle chunks. After each chunk the heap-bloated
  // worker is terminated and replaced with a fresh one (which re-builds and
  // skips the completed jobs), so no single interpreter runs more than
  // SR_RECYCLE_CHUNK jobs.
  const runShard = async (k) => {
    let worker = workers[k];
    let shardCompleted = [];   // idents this shard has finished (drives resume-skip)
    let baseDone = 0;          // attempts across prior chunks (for progress base)
    let okTot = 0, failedTot = 0, lastErr = null, consecutiveErr = 0;
    for (let chunk = 0; chunk < SR_MAX_CHUNKS; chunk++) {
      const res = await runChunk(worker, k, shardCompleted, baseDone);
      okTot += res.ok || 0;
      failedTot += res.failed || 0;
      baseDone += res.done || 0;
      if (Array.isArray(res.completed_idents) && res.completed_idents.length) {
        shardCompleted = shardCompleted.concat(res.completed_idents);
      }
      perShardDone[k] = baseDone;
      emit();
      if (res.error) {
        lastErr = res.error;
        consecutiveErr += 1;
        // The wedged/crashed worker was already terminated (watchdog/onerror).
        // Recycle once and continue so the shard's remaining jobs still run,
        // but give up after 2 straight failures so a deterministically-wedging
        // job (e.g. a too-large result that OOMs json.dumps) can't stall the
        // whole run -- better to finalize and let the next run self-heal it.
        if (consecutiveErr >= 2) break;
      } else {
        consecutiveErr = 0;
        // A chunk that OOMed leaves failed jobs (no scope POSTed), so their
        // stale 0 rows persist. Those jobs are NOT in shardCompleted, so a
        // fresh worker re-runs them on a clean heap and overwrites the 0s.
        const retryFailed = (res.failed || 0) > 0;
        if (!res.remaining && !retryFailed) break;
      }
      try { worker.terminate(); } catch (_) { /* ignore */ }
      worker = _newWorker();
      _srPool[k] = worker; // keep the pool pointing at the live worker
      console.log(tag, 'shard ' + k + ' recycled after chunk ' + chunk + ' (' + shardCompleted.length + ' done, ' + (res.remaining || 0) + ' remaining, ' + (res.failed || 0) + ' to retry' + (res.error ? ', err=' + res.error : '') + ')');
    }
    return { ok: okTot, failed: failedTot, done: baseDone, error: lastErr, completed: shardCompleted };
  };

  // Phase 1 of Option 2: compute the authoritative LPT shard assignment ONCE on
  // a single worker and return {unit_key_str: shard_index}. Every shard then
  // filters against this SAME map (broadcast via runChunk's `assignment`), so
  // there is no per-worker cost recompute to diverge (the 166/156 bug). On any
  // failure/timeout we resolve null and the workers fall back to the crc32
  // split (also gap-free), so balancing degrades gracefully — never correctness.
  const planStatsAssignment = (worker, shardCount, params, completed) => new Promise((resolve) => {
    const subId = baseId + passId + '_plan';
    let settled = false;
    const done = (v) => { if (settled) return; settled = true; clearTimeout(wd); worker.removeEventListener('message', onMessage); resolve(v); };
    const wd = setTimeout(() => { console.error(tag, 'plan watchdog timeout — crc32 fallback'); done(null); }, 120000);
    function onMessage(ev) {
      const m = ev.data || {};
      if (m.type === 'log') { if (m.stream === 'stderr') console.error(tag, m.line); else console.log(tag, m.line); return; }
      if (m.type === 'ready') return;
      if (m.id && m.id !== subId) return;
      if (m.type === 'result') { const r = m.result || {}; done(r && r.assignment ? r : null); }
      else if (m.type === 'error') { console.error(tag, 'plan failed — crc32 fallback:', m.error); done(null); }
    }
    worker.addEventListener('message', onMessage);
    worker.onerror = (e) => { console.error(tag, 'plan worker crashed — crc32 fallback:', (e && (e.message || e.filename)) || 'unknown'); done(null); };
    worker.postMessage({
      id: subId,
      task: 'stats-report-plan',
      shard_count: shardCount,
      run_params: params,
      session: payload.session,
      completed: completed,
    });
  });

  // FC PHASE (fc-preopt Step 5): shard Steps per Recipe across the SAME worker
  // pool the normal reports use (~half the cores). FC items are independent —
  // each worker runs run_fastest_craft with its (shard_index, shard_count) and
  // solves its round-robin slice of the item list; the union is identical to a
  // serial run (verified byte-identical). Each shard streams its own per-cell
  // progress and incremental persists; we merge items at the end. ~N× faster
  // wall on a multi-item run. Long watchdog (30 min) per shard.
  const runFcShard = (worker, k, N, fcPayload, onAnyProgress, onTiGenerated) => new Promise((resolve) => {
    const subId = baseId + '_fc' + k;
    let settled = false;
    const finish = (v) => { if (settled) return; settled = true; clearTimeout(wd); worker.removeEventListener('message', onMessage); resolve(v); };
    const wd = setTimeout(() => { console.error(tag, 'fc shard ' + k + ' watchdog timeout (30m)'); finish(null); }, 1800000);
    function onMessage(ev) {
      const m = ev.data || {};
      if (m.type === 'log') { if (m.stream === 'stderr') console.error(tag, m.line); else console.log(tag, m.line); return; }
      if (m.type === 'ready') return;
      if (m.id && m.id !== subId) return;
      if (m.type === 'progress') { try { onAnyProgress && onAnyProgress(k, m.done, m.total); } catch (_) { /* ignore */ } return; }
      if (m.type === 'fc-item') {
        try {
          const parsed = JSON.parse(m.item || '{}');
          const _it = parsed && parsed.item;
          if (_it) {
            _postJsonWithRetry('/api/fastest-craft/local-result', {
              session_uuid: fcPayload.session_uuid, items: [_it],
              gather_scope_keys: parsed.gather_scope_keys || [],
            }).then(async (r) => {
                try { const j = await r.json(); if (onTiGenerated) onTiGenerated((j && j.generated_target_items) || 0); } catch (_) { /* ignore body */ }
              })
              .catch((e) => console.error(tag, 'fc-item incremental POST failed:', e));
          }
        } catch (e) { console.error(tag, 'fc-item parse failed:', e); }
        return;
      }
      if (m.type === 'result') { finish(m.result || null); }
      else if (m.type === 'error') { console.error(tag, 'fc shard ' + k + ' error:', m.error); finish(null); }
    }
    worker.addEventListener('message', onMessage);
    worker.onerror = (e) => { console.error(tag, 'fc shard ' + k + ' worker crashed:', (e && (e.message || e.filename)) || 'unknown'); finish(null); };
    worker.postMessage({ id: subId, task: 'fastest-craft',
      payload: Object.assign({}, fcPayload, { shard_index: k, shard_count: N }) });
  });

  // One request/response to a worker (fc-enum / fc-base / fc-quality).
  const _fcWorkerCall = (worker, task, payload) => new Promise((resolve, reject) => {
    const subId = baseId + '_qs_' + Math.random().toString(36).slice(2, 8);
    let settled = false; let wd = null;
    const fin = (fn) => { if (settled) return; settled = true; clearTimeout(wd); worker.removeEventListener('message', onMsg); fn(); };
    const arm = () => { clearTimeout(wd); wd = setTimeout(() => fin(() => reject(new Error('fc worker timeout'))), 1800000); };
    function onMsg(ev) {
      arm();
      const m = ev.data || {};
      if (m.type === 'log') { if (m.stream === 'stderr') console.error(tag, m.line); else console.log(tag, m.line); return; }
      if (m.type === 'ready') return;
      if (m.id && m.id !== subId) return;
      if (m.type === 'result') { fin(() => resolve(m.result)); }
      else if (m.type === 'error') { fin(() => reject(new Error(m.error || 'fc worker error'))); }
    }
    worker.addEventListener('message', onMsg);
    worker.onerror = () => fin(() => reject(new Error('fc worker crash')));
    arm();
    worker.postMessage({ id: subId, task, payload });
  });

  // Run jobs across the pool, one job per worker at a time (classic pool-map).
  // Returns the first error seen (null if all ok).
  const _fcPoolMap = async (workers, jobs, onResult) => {
    let idx = 0; let firstErr = null;
    const runWorker = async (w) => {
      while (true) {
        const myIdx = idx++;
        if (myIdx >= jobs.length) return;
        const job = jobs[myIdx];
        try { onResult(job, await _fcWorkerCall(w, job.task, job.payload)); }
        catch (e) { if (!firstErr) firstErr = e; }
      }
    };
    await Promise.all(workers.map((w) => runWorker(w)));
    return firstErr;
  };

  // QUALITY-SPLIT craft scheduler: solve each (item,variant) BASE once (wave 1),
  // then fan every per-quality TAIL across the pool (wave 2) reusing the base's
  // nodes+cum. Base-once avoids the re-solve waste of sharding whole items by
  // quality; the tail wave fills all cores (~1200%). Returns true on success;
  // false on ANY error/incompleteness so the caller falls back to runFcPhase
  // (the per-item sharded path) — a bug here can never corrupt results, only
  // cost a re-solve. Persists per item via /local-result (idempotent upsert).
  const runFcPhaseQualitySplit = async (fcPayload, onFcProgress) => {
    const pool = _getStatsWorkers(_statsWorkerCount());
    if (!pool || !pool.length) return false;
    try {
      await _prewarmWorker(pool[0], 'q0');
      if (pool.length > 1) await Promise.all(pool.slice(1).map((w, i) => _prewarmWorker(w, 'q' + (i + 1))));
    } catch (_) { return false; }
    let units;
    try {
      units = await _fcWorkerCall(pool[0], 'fc-enum', {
        only_refs: fcPayload.only_refs || null,
        selected_ids: fcPayload.selected_ids || null, expand: true });
    } catch (e) { console.error(tag, 'fc-enum failed:', e); return false; }
    if (!Array.isArray(units) || !units.length) return false;
    const total = units.reduce((a, u) => a + (u.is_item ? (u.variant === 'fine' ? 5 : 6) : 1), 0);
    let done = 0;
    const emit = () => { try { onFcProgress && onFcProgress(done, total); } catch (_) { /* ignore */ } };
    const perItem = {};
    const _pi = (ref, recipe) => perItem[ref] || (perItem[ref] = { recipe_name: recipe, details: {}, gk: new Set() });
    const _put = (ref, variant, quality, detail) => {
      const d = _pi(ref).details; (d[variant] || (d[variant] = {}))[quality] = detail; done++; emit();
    };
    // Wave 1: bases.
    const baseJobs = units.map((u) => ({ task: 'fc-base', unit: u, payload: {
      output_ref: u.ref, variant: u.variant,
      session_data: fcPayload.session_data, ui_config: fcPayload.ui_config,
      gather_reuse: fcPayload.gather_reuse || null, fast: !!fcPayload.fast } }));
    const bases = new Map();
    let err = await _fcPoolMap(pool, baseJobs, (job, res) => {
      const u = job.unit; bases.set(u.ref + '::' + u.variant, res || {});
      const pi = _pi(u.ref, u.recipe_name);
      (res && res.gather_scope_keys || []).forEach((k) => pi.gk.add(k));
      if (res && res.emit_base && res.detail != null) _put(u.ref, u.variant, 'Normal', res.detail);
    });
    if (err) { console.error(tag, 'fc base wave error:', err); return false; }
    // Wave 2: per-quality tails off each base's nodes+cum.
    const tailJobs = [];
    for (const u of units) {
      if (!u.is_item) continue;
      const base = bases.get(u.ref + '::' + u.variant);
      if (!base || !base.nodes) return false;
      for (const q of (u.tail_qualities || [])) {
        tailJobs.push({ task: 'fc-quality', unit: u, quality: q, payload: {
          output_ref: u.ref, variant: u.variant, quality: q,
          nodes: base.nodes, cum: base.cum,
          session_data: fcPayload.session_data, ui_config: fcPayload.ui_config,
          gather_reuse: fcPayload.gather_reuse || null, fast: !!fcPayload.fast } });
      }
    }
    err = await _fcPoolMap(pool, tailJobs, (job, res) => {
      if (res && res.detail != null) _put(job.unit.ref, job.unit.variant, job.quality, res.detail);
    });
    if (err) { console.error(tag, 'fc tail wave error:', err); return false; }
    // Persist per item (idempotent upsert). _recipe_name from the enum unit.
    for (const ref of Object.keys(perItem)) {
      const pi = perItem[ref];
      if (!Object.keys(pi.details).length) continue;
      try {
        await _postJsonWithRetry('/api/fastest-craft/local-result', {
          session_uuid: fcPayload.session_uuid,
          items: [{ output_ref: ref, recipe_name: pi.recipe_name, details: pi.details }],
          gather_scope_keys: Array.from(pi.gk) });
      } catch (e) { console.error(tag, 'fc quality-split persist failed ' + ref + ':', e); }
    }
    try { relayLines.push('[fc-qsplit] units=' + units.length + ' cells=' + done + '/' + total + ' across ' + pool.length + ' worker(s)'); } catch (_) { /* noop */ }
    if (done < total) { console.warn(tag, 'fc quality-split incomplete ' + done + '/' + total + ' -> fallback'); return false; }
    return true;
  };

  // OVERLAP PIPELINE: gathers fan ACROSS ALL CORES (one sharded stats-report
  // pass, every activity spread over the pool — same as the fast two-phase
  // path), and crafts overlap the gather tail: each worker, the instant it
  // finishes its gather shard, starts pulling craft work, and a craft is
  // released as soon as the material it pulls is FULLY solved. Per-slug
  // completion is detected by polling /gather-progress (persisted row count)
  // against /plan's slug_counts, so a craft pins a slug only once its MIN steps
  // is final — never a too-high partial. A full-gather barrier marks every
  // remaining slug satisfied when the pass ends, so the scheduler can never
  // deadlock. Returns true on full success; false on ANY error/incompleteness
  // -> two-phase fallback (identical server state). octx = {rp, runId, session,
  // slugCounts}.
  const runFcPipelineOverlap = async (fcPayload, candidateKeys, octx, onFcProgress, onTiProgress) => {
    const pool = _getStatsWorkers(_statsWorkerCount());
    if (!pool || !pool.length) return false;
    const expected = octx.slugCounts || {};
    if (!Object.keys(expected).length) { console.warn(tag, 'overlap: no slug_counts -> two-phase'); return false; }
    try {
      await _prewarmWorker(pool[0], 'o0');
      if (pool.length > 1) await Promise.all(pool.slice(1).map((w, i) => _prewarmWorker(w, 'o' + (i + 1))));
    } catch (_) { return false; }

    // Work units (each carries its per-ref gather_keys closure).
    let units;
    try {
      units = await _fcWorkerCall(pool[0], 'fc-enum', {
        only_refs: fcPayload.only_refs || null,
        selected_ids: fcPayload.selected_ids || null, expand: true });
    } catch (e) { console.error(tag, 'fc-enum (overlap) failed:', e); return false; }
    if (!Array.isArray(units) || !units.length) return false;
    if (!units.every((u) => Array.isArray(u.gather_keys))) {
      console.warn(tag, 'overlap: units lack gather_keys (stale bundle) -> two-phase'); return false;
    }

    // canonical target_items::group::slug::NONE::NONE -> reuse key group_lower::slug
    const _reuseKey = (k) => { const p = String(k).split('::'); return (p[1] || '').toLowerCase() + '::' + (p[2] || ''); };

    // craft bookkeeping
    const perItem = {};
    const _pi = (ref, recipe) => perItem[ref] || (perItem[ref] = { recipe_name: recipe, details: {}, gk: new Set() });
    const craftTotal = units.reduce((a, u) => a + (u.is_item ? (u.variant === 'fine' ? 5 : 6) : 1), 0);
    let _craftDone = 0;
    const _emitCraft = () => { try { onFcProgress && onFcProgress(_craftDone, craftTotal); } catch (_) { /* ignore */ } };
    // Incremental persistence: items whose details changed since the last flush.
    // Flushed to the server at intervals (below) so a mid-run refresh/cancel
    // KEEPS the crafts solved so far — every other goals-report category already
    // posts back incrementally; the overlap pipeline used to persist only at the
    // very end, so a 5-min run that was refreshed/cancelled stored NOTHING.
    const _dirty = new Set();
    const _put = (ref, variant, quality, detail) => {
      const d = _pi(ref).details; (d[variant] || (d[variant] = {}))[quality] = detail; _dirty.add(ref); _craftDone++; _emitCraft();
    };
    const _flushRefs = async (refs) => {
      for (const ref of refs) {
        const pi = perItem[ref];
        if (!pi || !Object.keys(pi.details).length) continue;
        try {
          await _postJsonWithRetry('/api/fastest-craft/local-result', {
            session_uuid: fcPayload.session_uuid,
            items: [{ output_ref: ref, recipe_name: pi.recipe_name, details: pi.details }],
            gather_scope_keys: Array.from(pi.gk) });
        } catch (e) { console.error(tag, 'overlap incremental persist failed ' + ref + ':', e); }
      }
    };
    const _flushDirty = async () => {
      if (!_dirty.size) return;
      const refs = Array.from(_dirty); _dirty.clear();
      await _flushRefs(refs);
    };
    let _tiAbs = 0;
    const _setTi = (abs) => { if (abs > _tiAbs) { _tiAbs = abs; try { onTiProgress && onTiProgress(_tiAbs); } catch (_) { /* ignore */ } } };

    const satisfied = new Set();   // reuse keys whose slug is fully solved
    const baseState = new Map();
    const baseBlock = new Map();
    for (const u of units) {
      const id = u.ref + '::' + u.variant;
      baseState.set(id, 'todo');
      const blk = new Set();
      for (const k of (u.gather_keys || [])) { const rk = _reuseKey(k); if (expected[rk] !== undefined) blk.add(rk); }
      baseBlock.set(id, blk);
    }
    const bases = new Map();

    // gather_reuse pin cache, refreshed when new slugs finalize.
    let gatherReuse = fcPayload.gather_reuse ? Object.assign({}, fcPayload.gather_reuse) : {};
    let reuseDirty = true;
    const refreshReuse = async () => {
      if (!reuseDirty) return;
      try {
        const r = await fetch('/api/fastest-craft/gather-reuse').then((x) => (x.ok ? x.json() : null));
        if (r && r.ok && r.gather_reuse) { gatherReuse = r.gather_reuse; reuseDirty = false; }
      } catch (_) { /* keep stale cache */ }
    };

    // scheduler signals
    let anyErr = false;
    let waiters = [];
    const signal = () => { const ws = waiters; waiters = []; ws.forEach((w) => w()); };
    const waitTick = () => new Promise((res) => { waiters.push(res); });
    const markSatisfied = (rk) => { if (!satisfied.has(rk)) { satisfied.add(rk); reuseDirty = true; return true; } return false; };

    // ---- GATHER PASS: one sharded stats-report pass across ALL workers ----
    const _slugs = Array.from(new Set(candidateKeys.map((k) => { const p = String(k).split('::'); return (p[2] || '').replace(/_\(fine\)$/, ''); }).filter(Boolean)));
    const _groups = Array.from(new Set(candidateKeys.map((k) => String(k).split('::')[1]).filter(Boolean)));
    if (!_slugs.length || !_groups.length) return false;
    const _gParams = Object.assign({}, octx.rp, {
      categories: ['target_items'],
      target_categories: _groups, target_item_groups: _groups, target_item_slugs: _slugs,
      target_item_slug: null, include_fine: true, run_id: octx.runId, fc_gather_tag: true,
    });
    let _gAssign = null;
    try { const _gpl = await planStatsAssignment(pool[0], pool.length, _gParams, []); _gAssign = (_gpl && _gpl.assignment) ? _gpl.assignment : null; } catch (_) { _gAssign = null; }
    const _shardDone = new Array(pool.length).fill(0);
    const runGatherShard = (worker, k) => new Promise((resolve) => {
      const subId = baseId + '_ovs' + k;
      const WD = 180000; let settled = false; let wd = null;
      const fin = (err) => { if (settled) return; settled = true; clearTimeout(wd); worker.removeEventListener('message', onMsg); if (err) anyErr = true; resolve(); };
      const arm = () => { clearTimeout(wd); wd = setTimeout(() => { try { worker.terminate(); } catch (_) { /* ignore */ } fin('timeout'); }, WD); };
      function onMsg(ev) {
        arm(); const m = ev.data || {};
        if (m.type === 'log') { if (m.stream === 'stderr') console.error(tag, m.line); else console.log(tag, m.line); return; }
        if (m.type === 'ready') return;
        if (m.id && m.id !== subId) return;
        if (m.type === 'progress') { _shardDone[k] = m.done || 0; _setTi(_shardDone.reduce((a, b) => a + b, 0)); return; }
        if (m.type === 'result') { fin(null); }
        else if (m.type === 'error') { console.error(tag, 'overlap gather shard ' + k + ':', m.error); fin(m.error || 'error'); }
      }
      worker.addEventListener('message', onMsg);
      worker.onerror = () => fin('crash');
      arm();
      worker.postMessage({ id: subId, task: 'stats-report', shard_index: k, shard_count: pool.length, max_jobs: 0, run_params: _gParams, session: octx.session, assignment: _gAssign, completed: [] });
    });

    // ---- CRAFT dispatch + ready-queue ----
    const tailQueue = [];
    const runBaseJob = async (worker, u) => {
      await refreshReuse();
      return (await _fcWorkerCall(worker, 'fc-base', {
        output_ref: u.ref, variant: u.variant, session_data: fcPayload.session_data,
        ui_config: fcPayload.ui_config, gather_reuse: gatherReuse, fast: !!fcPayload.fast })) || {};
    };
    const runTailJob = async (worker, job) => (await _fcWorkerCall(worker, 'fc-quality', {
      output_ref: job.u.ref, variant: job.u.variant, quality: job.quality,
      nodes: job.base.nodes, cum: job.base.cum, session_data: fcPayload.session_data,
      ui_config: fcPayload.ui_config, gather_reuse: gatherReuse, fast: !!fcPayload.fast })) || {};
    const baseReady = (u) => {
      const id = u.ref + '::' + u.variant;
      if (baseState.get(id) !== 'todo') return false;
      for (const k of baseBlock.get(id)) if (!satisfied.has(k)) return false;
      return true;
    };
    const nextReadyBase = () => { for (const u of units) if (baseReady(u)) return u; return null; };
    const allBasesDone = () => { for (const s of baseState.values()) if (s !== 'done') return false; return true; };

    let gatherPassDone = false;
    const expectedKeys = Object.keys(expected);

    const craftLoop = async (worker) => {
      while (true) {
        if (anyErr) return;
        if (tailQueue.length) {
          const job = tailQueue.shift();
          let res; try { res = await runTailJob(worker, job); } catch (e) { console.error(tag, 'overlap tail:', e); anyErr = true; signal(); return; }
          if (res && res.detail != null) _put(job.u.ref, job.u.variant, job.quality, res.detail);
          signal(); continue;
        }
        const u = nextReadyBase();
        if (u) {
          const id = u.ref + '::' + u.variant;
          baseState.set(id, 'running');
          let res; try { res = await runBaseJob(worker, u); } catch (e) { console.error(tag, 'overlap base:', e); anyErr = true; signal(); return; }
          baseState.set(id, 'done'); bases.set(id, res);
          const pi = _pi(u.ref, u.recipe_name);
          (res.gather_scope_keys || []).forEach((k) => pi.gk.add(k));
          if (res.emit_base && res.detail != null) _put(u.ref, u.variant, 'Normal', res.detail);
          if (u.is_item) { if (!res.nodes) { anyErr = true; signal(); return; } for (const q of (u.tail_qualities || [])) tailQueue.push({ u, quality: q, base: res }); }
          signal(); continue;
        }
        if (allBasesDone() && !tailQueue.length) return;
        // Barrier: once the gather pass ends, every remaining slug is as solved
        // as it will get -> finalize all so any still-blocked craft can run.
        if (gatherPassDone) { let g = 0; for (const rk of expectedKeys) if (markSatisfied(rk)) g += 1; if (g) { signal(); continue; } }
        await waitTick();
      }
    };

    // ---- POLL /gather-progress -> finalize slugs early (before the barrier) ----
    const pollLoop = async () => {
      while (!gatherPassDone && !anyErr) {
        await new Promise((r) => setTimeout(r, 400));
        try {
          const r = await fetch('/api/fastest-craft/gather-progress').then((x) => (x.ok ? x.json() : null));
          if (r && r.ok && r.counts) {
            let gained = 0;
            for (const rk of expectedKeys) if (!satisfied.has(rk) && (r.counts[rk] || 0) >= expected[rk]) { if (markSatisfied(rk)) gained += 1; }
            if (gained) signal();
          }
        } catch (_) { /* poll best-effort */ }
      }
    };
    const poll = pollLoop();

    // each worker: run its gather shard, then join the craft pull-loop.
    let shardsLeft = pool.length;
    const workerJob = async (worker, k) => {
      await runGatherShard(worker, k);
      shardsLeft -= 1;
      if (shardsLeft === 0) gatherPassDone = true;
      signal();
      await craftLoop(worker);
    };
    // Flush completed crafts to the server every few seconds while the pass
    // runs, so a refresh/cancel keeps everything solved up to that point.
    const _flushTimer = setInterval(() => { _flushDirty().catch(() => {}); }, 3000);
    try { await Promise.all(pool.map((w, k) => workerJob(w, k))); }
    catch (e) { console.error(tag, 'overlap scheduler threw:', e); anyErr = true; }
    gatherPassDone = true; signal();
    try { await poll; } catch (_) { /* ignore */ }
    clearInterval(_flushTimer);
    try { await _flushDirty(); } catch (_) { /* best-effort final incremental flush */ }
    if (anyErr) return false;
    if (_craftDone < craftTotal) { console.warn(tag, 'overlap incomplete ' + _craftDone + '/' + craftTotal + ' -> fallback'); return false; }

    // snap the gather (TI) portion to its full expected total.
    { let _tot = 0; for (const rk of expectedKeys) _tot += expected[rk]; _setTi(_tot); }

    // persist crafts per item (idempotent upsert), same shape as quality-split.
    for (const ref of Object.keys(perItem)) {
      const pi = perItem[ref];
      if (!Object.keys(pi.details).length) continue;
      try {
        await _postJsonWithRetry('/api/fastest-craft/local-result', {
          session_uuid: fcPayload.session_uuid,
          items: [{ output_ref: ref, recipe_name: pi.recipe_name, details: pi.details }],
          gather_scope_keys: Array.from(pi.gk) });
      } catch (e) { console.error(tag, 'overlap persist failed ' + ref + ':', e); }
    }
    try { relayLines.push('[fc-overlap] units=' + units.length + ' gather-slugs=' + _slugs.length + ' shards=' + pool.length + ' cells=' + _craftDone + '/' + craftTotal); } catch (_) { /* noop */ }
    return true;
  };

  const runFcPhase = async (fcPayload, onFcProgress, onTiGenerated) => {
    const N = _statsWorkerCount();          // same sizing/caps as the normal reports
    const fcWorkers = _getStatsWorkers(N);
    const shardDone = new Array(N).fill(0);
    const shardTotal = new Array(N).fill(0);
    const onAnyProgress = (k, d, t) => {
      shardDone[k] = d; shardTotal[k] = t;
      try {
        onFcProgress && onFcProgress(
          shardDone.reduce((a, b) => a + b, 0),
          shardTotal.reduce((a, b) => a + b, 0));
      } catch (_) { /* ignore */ }
    };
    // Prewarm BEFORE fan-out so cold workers don't race on the force-cache
    // bundle fetch (see _prewarmWorker). Boot worker 0 alone first to prime the
    // HTTP cache, then warm the rest concurrently off that cache.
    if (fcWorkers.length) {
      await _prewarmWorker(fcWorkers[0], '0');
      if (fcWorkers.length > 1) {
        await Promise.all(fcWorkers.slice(1).map((w, i) => _prewarmWorker(w, String(i + 1))));
      }
    }
    console.log(tag, 'fastest-craft: sharding across ' + N + ' worker(s)');
    const results = await Promise.all(
      fcWorkers.map((w, k) => runFcShard(w, k, N, fcPayload, onAnyProgress, onTiGenerated)));
    const items = [];
    const gatherKeys = new Set();
    let count = 0;
    for (const r of results) {
      if (r && Array.isArray(r.items)) items.push(...r.items);
      if (r && typeof r.count === 'number') count += r.count;
      if (r && Array.isArray(r.gather_scope_keys)) {
        for (const g of r.gather_scope_keys) gatherKeys.add(g);
      }
    }
    return { items: items, count: count, gather_scope_keys: Array.from(gatherKeys) };
  };

  // Run each category group as its own sharded pass (sequentially), threading
  // completed idents forward so later passes skip finished scopes. Only the
  // throttled (heavy) group runs at reduced parallelism. Finalize EXACTLY ONCE.
  return (async () => {
    let ok = 0, failed = 0, done = 0;
    let completedAll = (payload.completed || []).slice();
    // Reserve the fastest_craft cell count in the denominator BEFORE the
    // regular passes emit, so the bar shows the full fixed total from 0/N
    // instead of jumping when the FC phase starts. ONE /plan call, reused by
    // the FC phase below. On failure the reserve stays 0 (degrades to the old
    // behaviour rather than breaking).
    if (_hasFC) {
      try {
        const _rp0 = payload.run_params || {};
        const _pr0 = await _postJsonWithRetry('/api/fastest-craft/plan',
          Object.assign({ categories: _rp0.fastest_craft_categories || [] },
            _fcPlanOpts(_rp0)));
        if (_pr0 && _pr0.ok) {
          _fcPlanEarly = await _pr0.json();
          // target_items_missing counts the gathers the crafts need. When the
          // run ALSO selected the target_items category, the regular passes
          // already solve those gathers and count them in globalTotal — so
          // adding target_items_missing here DOUBLE-COUNTS them (58 -> 90). Only
          // reserve the FC gathers when target_items is NOT a selected category
          // (an FC-only run must solve its own gathers).
          const _tiSel = Array.isArray(_rp0.categories)
            && _rp0.categories.indexOf('target_items') !== -1;
          _fcReserve = ((_fcPlanEarly && _fcPlanEarly.fc_todo_cells) || 0)
            + (_tiSel ? 0 : ((_fcPlanEarly && _fcPlanEarly.target_items_missing) || 0));
          // Chest activities /plan just solved server-side are already done, so
          // credit them in both done and total (e.g. 11 -> 35 when it solved 24).
          _chestDone = (_fcPlanEarly && _fcPlanEarly.chests_generated) || 0;
          try { emit(); } catch (_) { /* ignore */ }
        }
      } catch (e) { console.error(tag, 'early fastest_craft /plan failed (count may jump):', e); }
    }
    // XP per Recipe: list the missing/stale units now and reserve them in the
    // denominator, so the bar shows the full total from the first tick.
    let _xpUnits = [];
    let _xpShapes = null;
    if (_hasXP) {
      try {
        const _xr = await _postJsonWithRetry('/api/xp-per-recipe/plan', { skills: _xpSkills });
        const _xj = (_xr && _xr.ok) ? await _xr.json() : null;
        _xpUnits = (_xj && Array.isArray(_xj.units)) ? _xj.units : [];
        _xpShapes = (_xj && _xj.shapes) || null;
        _xpReserve = _xpUnits.length;
        try { emit(); } catch (_) { /* ignore */ }
      } catch (e) { console.error(tag, 'xp_per_recipe /plan failed (skipping XP):', e); _xpUnits = []; }
    }
    for (let gi = 0; gi < _groups.length; gi++) {
      const g = _groups[gi];
      const cats = (g.cats || []).filter(Boolean);
      if (!cats.length) continue;
      // Bind the pass-scoped state that runChunk/runShard close over.
      n = Math.max(1, Math.min(g.workers, defaultWorkers));
      _resetStatsPoolTo(n);            // free wider prior pass's idle workers
      workers = _getStatsWorkers(n);
      srChunk = g.chunk;
      passParams = Object.assign({}, payload.run_params, { categories: cats });
      completedIn = completedAll;
      passId = '_p' + gi;
      perShardDone = new Array(n).fill(0);
      passTotalSeen = 0;
      // Phase 1: authoritative LPT assignment for THIS pass (its categories +
      // its worker count), computed once and broadcast to every shard. n==1
      // needs no plan (single worker keeps the whole list).
      passAssignment = null;
      if (n > 1) {
        const plan = await planStatsAssignment(workers[0], n, passParams, completedIn);
        passAssignment = plan && plan.assignment ? plan.assignment : null;
        const balMsg = 'pass ' + gi + ' [' + cats.join('+') + '] LPT: ' + (plan
          ? ('loads=' + JSON.stringify(plan.loads) + ' units/shard=' + JSON.stringify(plan.unit_counts) + ' (n=' + n + ')')
          : 'unavailable -> crc32 fallback');
        console.log(tag, balMsg);
        relayLines.push('[LPT] ' + balMsg);
      }
      console.log(tag, 'pass ' + gi + ': ' + cats.join('+') + ' across ' + n + ' worker(s), chunk=' + srChunk);
      const results = await Promise.all(workers.map((w, k) => runShard(k)));
      ok += results.reduce((a, r) => a + (r.ok || 0), 0);
      failed += results.reduce((a, r) => a + (r.failed || 0), 0);
      const passAttempts = results.reduce((a, r) => a + (r.done || 0), 0);
      done += passAttempts;
      doneBase += passAttempts;        // roll into the cumulative progress base
      const passCompleted = results.reduce((a, r) => a.concat(r.completed || []), []);
      if (passCompleted.length) completedAll = completedAll.concat(passCompleted);
    }
    // FC PHASE (fastest_craft): runs AFTER the regular sharded passes, inside
    // this shared path, BEFORE finalize. Progress is cumulative — FC's cells
    // extend the regular denominator so the bar climbs through FC instead of
    // sitting at 0/N. Results are POSTed to the server for DB persistence
    // (fastest_craft_results). Only then is the run finalized.
    if (_hasFC) {
      const rp = payload.run_params || {};
      const sess = payload.session || {};
      const _regDone = doneBase;        // regular jobs attempted
      const _regTotal = globalTotal;    // regular job denominator
      const _sessUuid = rp.session_uuid || sess.uuid || '';
      const _selIds = rp.fastest_craft_categories || [];
      // Start-time cross-run reuse plan (Phase 6): decide FRESH (reuse stored)
      // vs TODO (solve = stale/missing) + the honest, non-growing denominator
      // (fc_todo_cells + target_items_missing) server-side — Pyodide can't, it
      // has no DB and the stale detector isn't bundled. On failure, fall back to
      // solving everything (no only_refs), preserving pre-Phase-6 behavior.
      // Reuse the plan fetched up front for the denominator reserve — do NOT
      // refetch: a second /plan returns a SMALLER todo set (cells solved since)
      // and would shrink the denominator mid-run. Fetch only if the early one
      // failed.
      let _plan = _fcPlanEarly;
      if (!_plan) {
        try {
          const _pr = await _postJsonWithRetry('/api/fastest-craft/plan',
            Object.assign({ categories: _selIds }, _fcPlanOpts(rp)));
          if (_pr && _pr.ok) _plan = await _pr.json();
        } catch (e) { console.error(tag, 'fastest_craft /plan failed, solving all:', e); }
        // Early plan failed: this refetch is the one that generated the chests.
        if (!_chestDone && _plan) { _chestDone = _plan.chests_generated || 0; try { emit(); } catch (_) {} }
      }
      // Zero the FC gather count when target_items is a selected category —
      // the regular passes own (and already counted) those gathers, so adding
      // them here double-counts the denominator (matches the up-front reserve).
      const _tiSelPhase = Array.isArray(rp.categories)
        && rp.categories.indexOf('target_items') !== -1;
      const _tiMissing = _tiSelPhase ? 0 : ((_plan && _plan.target_items_missing) || 0);
      const _fcTotPlanned = _plan ? (_plan.fc_todo_cells || 0) : null;
      // Thread the goals report's SELECTED pet / consumable options onto
      // fcPayload.ui_config so FC solves exactly what every other panel on the
      // report does. The report's pet/consumable + Consumable Options choices
      // live in run_params (rp), NOT in the session's global ui_config — so
      // overlay them here. _fc_settings reads optimize_pets/optimize_consumables/
      // use_pet_ability off ui_config and optimize_tree_exact's _build_gear_pools
      // reads the five consumable sub-options straight off the same ui_config.
      const _fcUi = Object.assign({}, sess.ui_config || {}, {
        optimize_pets: !!rp.include_pets,
        optimize_consumables: !!rp.include_consumables,
        use_pet_ability: rp.use_pet_ability !== false,
      });
      if (rp.include_fine_consumables !== undefined)
        _fcUi.include_fine_consumables = rp.include_fine_consumables !== false;
      if (rp.consumable_min_owned_enabled !== undefined)
        _fcUi.consumable_min_owned_enabled = !!rp.consumable_min_owned_enabled;
      if (rp.consumable_min_owned !== undefined)
        _fcUi.consumable_min_owned = rp.consumable_min_owned;
      if (rp.consumable_min_owned_operator !== undefined)
        _fcUi.consumable_min_owned_operator = rp.consumable_min_owned_operator;
      if (rp.consumable_use_hidden !== undefined)
        _fcUi.consumable_use_hidden = !!rp.consumable_use_hidden;
      // Chest-leaf reuse: pull the saved best-chest-farming number per chest so
      // the worker (which can't read the DB or import the chest optimizer) pins
      // its chest leaves to the SAME number the chest report shows, instead of
      // re-solving with throughput gear. Best-effort — on failure the worker
      // falls back to its own chest solve.
      try {
        const _cr = await fetch('/api/fastest-craft/chest-reuse').then((x) => (x.ok ? x.json() : null));
        if (_cr && _cr.ok && _cr.chest_reuse && Object.keys(_cr.chest_reuse).length) {
          _fcUi._fc_chest_reuse = _cr.chest_reuse;
        }
      } catch (e) { console.error(tag, 'fastest_craft chest-reuse fetch failed (worker will re-solve):', e); }
      const fcPayload = {
        session_uuid: _sessUuid,
        selected_ids: _selIds,
        session_data: sess.character_config || {},
        ui_config: _fcUi,
      };
      // Solve ONLY the todo cells when the plan succeeded; fresh cells are
      // already in storage and shown by the final /results refresh.
      if (_plan && Array.isArray(_plan.todo_refs)) fcPayload.only_refs = _plan.todo_refs;
      // Honest cumulative bar: regular + FC-todo cells + target-items-missing.
      // Declared BEFORE the gather phase so its progress drives the bar too.
      let _fcDone = 0, _fcTot = _fcTotPlanned || 0, _tiDone = 0;
      const _emitFc = () => {
        // Include _chestDone on BOTH sides, same as the regular emit(). The
        // chests were solved server-side and already counted during the early
        // phase; without this the FC-phase emit drops them and the bar regresses
        // from 35 to 11 (final "24/35" instead of "35/35").
        try { _report(_regDone + _fcDone + _tiDone + _chestDone, _regTotal + _fcTot + _tiMissing + _chestDone); } catch (_) { /* ignore */ }
      };
      // Paint the counter IMMEDIATELY (0/58) the instant /plan returns, so the
      // user never sees a silent "Starting…". Before this, the first progress
      // emit was AFTER the first gather batch (~22s), so the bar sat on
      // "Starting…" that whole time even though /plan itself is ~185ms.
      _emitFc();
      // GATHERS FIRST (streamed): the FC-needed gathers used to be solved inside
      // /plan, which blocked ~50s with no progress. Now /plan returns instantly
      // and we solve the gathers HERE, ONE KEY AT A TIME, BEFORE the craft phase
      // — so the bar climbs through the gather solve (a single key still solves
      // all of that item's drop activities, so a multi-activity item like wood
      // scrap can take a while, but the bar moves after each key instead of
      // waiting for a batch of 4). The craft phase then pins the just-solved
      // gathers via /gather-reuse. Best-effort: a key error just leaves that
      // gather for FC's own solve (unchanged fallback).
      let _candKeys = (_plan && Array.isArray(_plan.candidate_keys)) ? _plan.candidate_keys : [];
      // Drop gathers the regular target-items pass ALREADY solved. That pass
      // runs BEFORE this FC phase, so any gather the user ALSO selected as a
      // target item is already stored. Without this, the FC gather pass
      // re-solves them and polls /gather-progress for minutes (the co-selected
      // dup: "toolboxes alone = 15s, toolboxes + their target items = 5min").
      // Toolboxes-alone has no prior pass, so nothing is dropped (unchanged).
      try {
        const _rr = await fetch('/api/fastest-craft/gather-reuse').then((x) => (x.ok ? x.json() : null));
        const _have = (_rr && _rr.ok && _rr.gather_reuse) ? _rr.gather_reuse : null;
        if (_have && _candKeys.length) {
          const _before = _candKeys.length;
          _candKeys = _candKeys.filter((k) => {
            const p = String(k).split('::');
            const rk = (p[1] || '').toLowerCase() + '::' + (p[2] || '');
            return !(rk in _have);   // keep only gathers NOT already solved
          });
          if (_candKeys.length !== _before) {
            console.log(tag, 'fastest_craft: skipped ' + (_before - _candKeys.length)
              + ' gather(s) already solved by the target-items pass');
          }
        }
      } catch (_) { /* keep the full candidate list on any error */ }
      // ===== OVERLAP PIPELINE (preferred) =====
      // Try the dependency-aware gather->craft pipeline first: one pool, no
      // wall — each craft is released the moment ITS gathers finish, so crafts
      // run through the slow gather tail instead of idling behind it. On ANY
      // failure/incompleteness _ranOverlap stays false and the proven
      // two-phase path below runs instead (a clean re-solve, same server
      // state). Gathers now fan ACROSS ALL CORES (sharded pass) AND crafts
      // overlap the gather tail (released per-slug as each material fully
      // solves). Kill-switch: window._FC_OVERLAP = false.
      let _fcResult = null;
      let _ranOverlap = false;
      if (_candKeys.length && (typeof window === 'undefined' || window._FC_OVERLAP !== false)) {
        try {
          _ranOverlap = await runFcPipelineOverlap(
            fcPayload, _candKeys,
            { rp, runId, session: payload.session, slugCounts: (_plan && _plan.slug_counts) || {} },
            (cd, ct) => { _fcDone = cd || 0; if (_fcTotPlanned === null) _fcTot = ct || 0; _emitFc(); },
            (tiAbs) => { _tiDone = Math.min(tiAbs || 0, _tiMissing); _emitFc(); });
        } catch (e) { console.error(tag, 'fc overlap threw; two-phase fallback:', e); _ranOverlap = false; }
      }
      if (_ranOverlap) {
        _fcResult = { items: [], gather_scope_keys: [] };
        console.log(tag, 'fastest_craft: overlap pipeline ran');
      }
      if (!_ranOverlap) {
      // FALLBACK (proven path): solve gathers one key at a time on the SERVER
      // endpoint. Single-core (one Python process), but always correct. Used
      // when the parallel pool pass below is unavailable or errors.
      const _runGatherServerLoop = async () => {
        for (let i = 0; i < _candKeys.length; i += 1) {
          const _batch = _candKeys.slice(i, i + 1);
          const _bt0 = (typeof performance !== 'undefined' ? performance.now() : Date.now());
          try {
            const _gp = await _postJsonWithRetry('/api/fastest-craft/generate-gathers', { keys: _batch });
            const _gj = await _gp.json();
            const _n = (_gj && _gj.generated) || 0;
            if (_n) { _tiDone = Math.min(_tiDone + _n, _tiMissing); _emitFc(); }
            const _ms = Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - _bt0);
            try { relayLines.push('[fc-gather] ' + _batch.join(',') + ' -> +' + _n + ' in ' + _ms + 'ms'); } catch (_) { /* noop */ }
          } catch (e) { console.error(tag, 'fastest_craft gather key failed (FC will self-solve):', e); }
        }
      };
      // PARALLEL gather pool: solve the FC-needed gathers as a scoped
      // target_items pass across the SAME Pyodide worker pool the crafts use —
      // true multi-core (Web Workers each have their own Python, no shared GIL),
      // so the gather phase finally uses all cores instead of one. Reuses the
      // proven stats-report worker task + /local-scope persistence;
      // build_target_items_jobs already narrows to target_item_slugs. On ANY
      // error it returns false and we fall back to the server loop, so a bug
      // here can never leave a gather unsolved (crafts also self-solve as a
      // final backstop).
      const _runGatherPool = async () => {
        const _slugs = Array.from(new Set(_candKeys.map((k) => {
          const p = String(k).split('::'); return (p[2] || '').replace(/_\(fine\)$/, '');
        }).filter(Boolean)));
        // Candidate GROUPS (parts[1]): 'log','other','plank', etc. Needed to
        // actually scope the solve — see _gParams below.
        const _candGroups = Array.from(new Set(_candKeys.map((k) => String(k).split('::')[1]).filter(Boolean)));
        if (!_slugs.length || !_candGroups.length) return false;
        const _pool = _getStatsWorkers(_statsWorkerCount());
        if (!_pool || !_pool.length) return false;
        try {
          await _prewarmWorker(_pool[0], 'g0');
          if (_pool.length > 1) await Promise.all(_pool.slice(1).map((w, i) => _prewarmWorker(w, 'g' + (i + 1))));
        } catch (_) { return false; }
        const _gParams = Object.assign({}, rp, {
          categories: ['target_items'],
          // SCOPE to exactly the candidate gathers (else the pass solves the
          // WHOLE target-items catalog — the 72-weird-items bug):
          //  • target_categories  -> driver drops every non-candidate GROUP.
          //  • target_item_groups -> marks those groups "governed" so the
          //                          narrowing block runs (it is a no-op unless
          //                          BOTH groups AND slugs are set).
          //  • target_item_slugs  -> keep only these item leaves within them
          //                          (base slugs; the narrowing strips _(fine)
          //                          and matches base, include_fine adds fine).
          target_categories: _candGroups,
          target_item_groups: _candGroups,
          target_item_slugs: _slugs,
          target_item_slug: null,
          include_fine: true, run_id: runId, fc_gather_tag: true,
        });
        // LPT-balance the gather shards (same planner the normal passes use):
        // compute an authoritative assignment on one worker and broadcast it,
        // so a slow item (e.g. trash's many activities) is spread across workers
        // instead of piling on one shard while the rest idle (the 900->100%
        // ramp-down). null => crc32 fallback split (also gap-free), so a planner
        // failure degrades to the old behaviour, never to a wrong result.
        let _gAssign = null;
        try {
          const _gpl = await planStatsAssignment(_pool[0], _pool.length, _gParams, []);
          _gAssign = (_gpl && _gpl.assignment) ? _gpl.assignment : null;
        } catch (_) { _gAssign = null; }
        const _shardDone = new Array(_pool.length).fill(0);
        let _anyErr = false;
        const _runShardOnce = (worker, k) => new Promise((resolve) => {
          const subId = baseId + '_fcgath_s' + k;
          const WD = 180000; let settled = false; let wd = null;
          const fin = (err) => {
            if (settled) return; settled = true; clearTimeout(wd);
            worker.removeEventListener('message', onMsg);
            if (err) _anyErr = true;
            resolve();
          };
          const arm = () => { clearTimeout(wd); wd = setTimeout(() => { try { worker.terminate(); } catch (_) { /* ignore */ } fin('timeout'); }, WD); };
          function onMsg(ev) {
            arm();
            const m = ev.data || {};
            if (m.type === 'log') { if (m.stream === 'stderr') console.error(tag, m.line); else console.log(tag, m.line); return; }
            if (m.type === 'ready') return;
            if (m.id && m.id !== subId) return;
            if (m.type === 'progress') { _shardDone[k] = m.done || 0; _tiDone = Math.min(_shardDone.reduce((a, b) => a + b, 0), _tiMissing); _emitFc(); return; }
            if (m.type === 'result') { fin(null); }
            else if (m.type === 'error') { console.error(tag, 'fc gather shard ' + k + ':', m.error); fin(m.error || 'error'); }
          }
          worker.addEventListener('message', onMsg);
          worker.onerror = () => { console.error(tag, 'fc gather shard ' + k + ' crashed'); fin('crash'); };
          arm();
          worker.postMessage({
            id: subId, task: 'stats-report',
            shard_index: k, shard_count: _pool.length, max_jobs: 0,
            run_params: _gParams, session: payload.session,
            assignment: _gAssign, completed: [],
          });
        });
        const _gt0 = (typeof performance !== 'undefined' ? performance.now() : Date.now());
        await Promise.all(_pool.map((w, k) => _runShardOnce(w, k)));
        const _gms = Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - _gt0);
        try { relayLines.push('[fc-gather-pool] ' + _slugs.length + ' item(s) across ' + _pool.length + ' worker(s) in ' + _gms + 'ms err=' + _anyErr); } catch (_) { /* noop */ }
        return !_anyErr;
      };
      if (_candKeys.length) {
        let _pooled = false;
        try { _pooled = await _runGatherPool(); }
        catch (e) { console.error(tag, 'fc gather pool threw; server fallback:', e); _pooled = false; }
        if (!_pooled) {
          console.log(tag, 'fastest_craft gathers: pool unavailable/errored -> server loop');
          await _runGatherServerLoop();
        } else {
          console.log(tag, 'fastest_craft gathers: solved across the worker pool');
        }
        _emitFc();
      }
      // fc-preopt A: fetch the native target-items gather-steps map so FC pins
      // its gather leaves to the SAME number the Fastest Target Items report
      // shows (the two gather formulas otherwise diverge). Now populated by the
      // gather phase above. Best-effort — on failure FC falls back to its own
      // gather solve, unchanged.
      try {
        const _gr = await fetch('/api/fastest-craft/gather-reuse').then(r => (r.ok ? r.json() : null));
        if (_gr && _gr.ok && _gr.gather_reuse && Object.keys(_gr.gather_reuse).length) {
          fcPayload.gather_reuse = _gr.gather_reuse;
        }
      } catch (e) { console.error(tag, 'fastest_craft gather-reuse fetch failed (using own solve):', e); }
      console.log(tag, 'fastest_craft phase: ' + (_plan
        ? ('plan todo=' + (_plan.todo_refs || []).length + ' fresh=' + (_plan.fresh_refs || []).length
           + ' denom=' + _plan.denominator + ' (fc=' + (_plan.fc_todo_cells || 0) + ' + ti=' + _tiMissing + ')')
        : 'no plan — solving all (chips=' + (_selIds.length || 'all') + ')'));
      // Try the base-once + tails-fanned quality split first (fills all cores,
      // no base re-solve waste). On ANY failure/incompleteness fall back to the
      // proven per-item sharded runFcPhase — the quality split persists per item
      // idempotently, so a fallback re-solve just overwrites with the same rows.
      let _qsOk = false;
      try {
        _qsOk = await runFcPhaseQualitySplit(fcPayload,
          (fcDone, fcTotal) => { _fcDone = fcDone || 0; if (_fcTotPlanned === null) _fcTot = fcTotal || 0; _emitFc(); });
      } catch (e) { console.error(tag, 'fc quality-split threw; falling back:', e); _qsOk = false; }
      if (_qsOk) {
        _fcResult = { items: [], gather_scope_keys: [] };  // already persisted per item
        console.log(tag, 'fastest_craft: quality-split scheduler ran');
      } else {
        try {
          _fcResult = await runFcPhase(fcPayload,
            (fcDone, fcTotal) => { _fcDone = fcDone || 0; if (_fcTotPlanned === null) _fcTot = fcTotal || 0; _emitFc(); },
            (generated) => { _tiDone = Math.min(_tiDone + (generated || 0), _tiMissing); _emitFc(); });
        } catch (e) {
          console.error(tag, 'fastest_craft phase threw:', e);
        }
      }
      }  // end two-phase fallback (!_ranOverlap)
      const _fcItems = (_fcResult && _fcResult.items) || [];
      // Drive end-of-run generation from the plan's static ALL-routes candidate
      // set when available, so every reused target item is copy-forwarded into
      // this run and displayed; fall back to the solve's evaluated gather keys.
      const _planCands = (_plan && Array.isArray(_plan.candidate_keys)) ? _plan.candidate_keys : null;
      const _fcGatherKeys = _planCands || (_fcResult && _fcResult.gather_scope_keys) || [];
      if (_fcItems.length || _planCands) {
        try {
          const _r = await _postJsonWithRetry('/api/fastest-craft/local-result',
            { session_uuid: _sessUuid, items: _fcItems, gather_scope_keys: _fcGatherKeys });
          try { await _r.json(); } catch (_) { /* ignore body */ }
          console.log(tag, 'fastest_craft phase: persisted ' + _fcItems.length + ' item(s)');
        } catch (e) {
          console.error(tag, 'fastest-craft local-result POST failed:', e);
        }
      } else {
        console.log(tag, 'fastest_craft phase: no items produced');
      }
      // Snap the TI portion to full once generation is done (copy-forwards and
      // leaf-memo vs static-candidate differences make the running tally
      // approximate; the plan's target_items_missing is the budget).
      _tiDone = _tiMissing; _emitFc();
    }
    // XP PHASE (xp_per_recipe): after Steps per Recipe, fan every planned
    // (item, variant) unit across the worker pool. Each result is POSTed to
    // the server, which adds the stale bitmaps and stores the row.
    if (_hasXP && _xpUnits.length) {
      const rp = payload.run_params || {};
      const sess = payload.session || {};
      const _xpUi = Object.assign({}, sess.ui_config || {}, {
        optimize_pets: !!rp.include_pets,
        optimize_consumables: !!rp.include_consumables,
        use_pet_ability: rp.use_pet_ability !== false,
      });
      ['include_fine_consumables', 'consumable_min_owned_enabled', 'consumable_min_owned',
       'consumable_min_owned_operator', 'consumable_use_hidden'].forEach((k) => {
        if (rp[k] !== undefined) _xpUi[k] = rp[k];
      });
      let _xpGather = null;
      try {
        // Target Items rows for every gather these trees use (dedups server-side).
        await _postJsonWithRetry('/api/xp-per-recipe/generate-gathers', {
          refs: Array.from(new Set(_xpUnits.map((u) => u.ref))), run_id: runId || '' });
      } catch (e) { console.error(tag, 'xp_per_recipe generate-gathers failed (workers will self-solve):', e); }
      try {
        const _cr = await fetch('/api/fastest-craft/chest-reuse').then((x) => (x.ok ? x.json() : null));
        if (_cr && _cr.ok && _cr.chest_reuse && Object.keys(_cr.chest_reuse).length) _xpUi._fc_chest_reuse = _cr.chest_reuse;
        const _gr = await fetch('/api/fastest-craft/gather-reuse').then((x) => (x.ok ? x.json() : null));
        if (_gr && _gr.ok && _gr.gather_reuse && Object.keys(_gr.gather_reuse).length) _xpGather = _gr.gather_reuse;
      } catch (e) { console.error(tag, 'xp_per_recipe reuse fetch failed (workers will self-solve):', e); }
      const pool = _getStatsWorkers(_statsWorkerCount());
      let _xpOk = 0;
      if (pool && pool.length) {
        try {
          await _prewarmWorker(pool[0], 'x0');
          if (pool.length > 1) await Promise.all(pool.slice(1).map((w, i) => _prewarmWorker(w, 'x' + (i + 1))));
        } catch (_) { /* workers boot lazily on first task */ }
        const _xpJobs = _xpUnits.map((u) => ({ task: 'xp-unit', unit: u, payload: {
          ref: u.ref, variant: u.variant, run_id: runId || '', session_data: sess.character_config || {},
          ui_config: _xpUi, gather_reuse: _xpGather, saved_shapes: _xpShapes } }));
        const _xpPosts = [];
        const _xpErr = await _fcPoolMap(pool, _xpJobs, (job, res) => {
          _xpDone += 1; _xpOk += 1;
          try { _report(_lastD, _lastT); } catch (_) { /* ignore */ }
          const u = job.unit;
          _xpPosts.push(_postJsonWithRetry('/api/xp-per-recipe/local-result', {
            include_pets: !!rp.include_pets, include_consumables: !!rp.include_consumables,
            use_pet_ability: rp.use_pet_ability !== false,
            units: [{ ref: u.ref, variant: u.variant, recipe_name: u.recipe_name,
                      detail: (res && res.detail) || null,
                      subtree_scope_keys: (res && res.subtree_scope_keys) || [],
                      shapes: (res && res.shapes) || null }],
          }).catch((e) => console.error(tag, 'xp-unit POST failed ' + u.ref + ':', e)));
        });
        if (_xpErr) console.error(tag, 'xp_per_recipe: some units failed:', _xpErr);
        await Promise.all(_xpPosts);
      }
      // Failed units stay unsolved (still flagged stale); snap the bar to done.
      _xpDone = _xpReserve;
      try { _report(_lastD, _lastT); } catch (_) { /* ignore */ }
      try { relayLines.push('[xp-per-recipe] ' + _xpOk + '/' + _xpUnits.length + ' unit(s) across ' + ((pool && pool.length) || 0) + ' worker(s)'); } catch (_) { /* noop */ }
    }
    // Relay the collected browser-side diagnostics to the server so they land
    // in server_logs / bug reports (one POST for the whole run).
    try { await relayClientLog(relayLines); } catch (_) { /* best-effort */ }
    // Finalize ONCE, after every pass has drained its scope POSTs: compute the
    // inventory fingerprint + flip the run to complete (the server worker's
    // final step). Done here (not in the workers) so it runs exactly once.
    if (runId) {
      try {
        await _postJsonWithRetry('/api/stats-report/local-complete', { run_id: runId });
      } catch (e) { /* non-fatal — orphan-resume reconciles */ }
    }
    return { done, ok, failed };
  })().finally(() => { _activeLocalGoalsRun = null; disarmUnloadGuard(); });
}

/**
 * On page load, resume an in-progress client-side goals-report run if one
 * survived a reload (still in the server's in-memory cache). Runs only the
 * remaining (not-yet-completed) jobs. Safe no-op when the FAC/toggle is off or
 * nothing is resumable. Fire-and-forget.
 */
export async function maybeResumeLocalGoalsReport(onProgress) {
  // Gate on the FAC only (not the toggle): an in-progress LOCAL run should
  // resume regardless of the user's current new-run preference. The server's
  // resume-info endpoint is FAC-gated and only flags genuine local runs.
  if (!(window._featureFlags && window._featureFlags.local_optimization)) return false;
  // If the user enabled "Finish on server if I leave", an interrupted run was
  // (or will be) handed off to the server — don't start a competing LOCAL
  // resume here. The existing /status poll surfaces the server's progress.
  if (window.settingsModal && window.settingsModal.finishOnServerOnLeave) return false;
  let info;
  try {
    const resp = await fetch('/api/stats-report/local-resume-info', { cache: 'no-store' });
    if (!resp.ok) return false;
    info = await resp.json();
  } catch (e) {
    return false;
  }
  if (!info || !info.resumable || !info.run_params) return false;
  // Don't silently resume — prompt the user (Continue in browser / Finish on
  // server / Dismiss). The continue-local-run-popup component listens for this
  // and calls resumeLocalGoalsReportNow() or the finish-on-server endpoint.
  try {
    window.dispatchEvent(new CustomEvent('goalsReportResumePrompt', { detail: { info } }));
  } catch (e) { /* ignore */ }
  return true;
}

/**
 * Resume an interrupted local goals-report run in the browser (the "Continue
 * in browser" choice from the return prompt). Kept separate from
 * maybeResumeLocalGoalsReport so the popup can trigger it on demand.
 */
export function resumeLocalGoalsReportNow(info) {
  if (!info || !info.run_params) return;
  const alreadyDone = (info.completed || []).length;
  console.log('[local-goals] resuming run', info.run_id,
    '(' + alreadyDone + ' scopes already done)');
  runStatsReportLocal(
    { run_params: info.run_params, session: info.session, completed: info.completed || [] },
    (done, total) => {
      // runStatsReportLocal reports `done` over the REMAINDER it actually
      // runs (the already-completed scopes are filtered out of the worker's
      // job list), but `total` is the FULL job count. Report ABSOLUTE
      // progress (alreadyDone + done) so the progress bar starts at the
      // resume point and climbs to total — otherwise the page's
      // monotonic-max kept the bar pinned at the already-completed count
      // (e.g. stuck at 48) until the relative `done` slowly caught up.
      try { window.dispatchEvent(new CustomEvent('statsReportLocalProgress', { detail: { done: alreadyDone + done, total } })); }
      catch (e) { /* ignore */ }
    }
  ).catch((e) => console.error('[local-goals] resume failed:', e));
}

/**
 * Hard-reset all in-browser goals-report local-run state. Called from the
 * goals-report Reset button so a Reset truly clears the LOCAL (Pyodide)
 * optimization too — not just the server rows. Without this, the persistent
 * shard-worker pool kept grinding the previous run's job list and a later
 * "Continue locally" resumed the prior browser session's work (user-reported:
 * "reset then continue locally starts from what the last session was doing").
 *
 * Terminates the shard worker pool (killing any in-flight browser computation),
 * clears the active-run handoff tracking, and disarms the unload guard.
 */
export function resetLocalGoalsReport() {
  try {
    for (const w of _srPool) {
      try { w.terminate(); } catch (_) { /* ignore */ }
    }
    _srPool.length = 0;
  } catch (_) { /* ignore */ }
  _activeLocalGoalsRun = null;
  _leaveHandoffBeaconed = false;
  // Best-effort: ensure the beforeunload guard isn't left armed by an
  // abandoned run. Reset the ref-count and remove the listener.
  try {
    _guardCount = 0;
    window.removeEventListener('beforeunload', _beforeUnload);
  } catch (_) { /* ignore */ }
}
