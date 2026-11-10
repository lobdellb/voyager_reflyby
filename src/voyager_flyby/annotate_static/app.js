"use strict";

/*
 * Jump-correction annotation tool (turn 31; since turn 40 it works through the
 * ORB solve's pinning review: frames with few links, loose groups, pins that
 * fight their links).
 *
 * All geometry (the predicted limb ellipse, the current frame's candidate
 * placement) is computed server-side -- this file only draws what the
 * backend returns and tracks the in-progress edit state, per the project's
 * own preference that logic-heavy work stay on the backend
 * (turns/31/brief.md §J). There is no client-side geometry math at all,
 * on purpose: a hand-derived canvas transform could silently get a
 * rotation sign backwards with no way to catch it (KI-33).
 *
 * The prior (red) panel image is static -- it is the predecessor's own
 * saved position, unaffected by edits to the current frame. The current
 * (green) image and the blue predicted-limb ellipse both move live as the
 * edit state changes: every settled edit re-fetches `/ellipse` and
 * `/current.png` together (a few hundred ms round trip; see `refreshLive`
 * for how rapid key-repeat is coalesced so this never backs up).
 */

const state = {
  kind: "all",
  group: [],
  groupIndex: 0,
  meta: null, // last /api/frame/<pid> response
  editState: { canvas_drow: 0, canvas_dcol: 0, rotation_delta_deg: 0, scale_factor: 1 },
  autoRefined: false,
  priorImg: null,
  currentImg: null,
  stepFactor: 1, // multiplies BASE_STEP_PX/_DEG/_SCALE; halved/doubled by "_"/"="
};

const el = (id) => document.getElementById(id);
const overlayCanvas = el("overlay");
const ellipseCanvas = el("ellipse-view");

function setStatus(msg, isError) {
  const s = el("status");
  s.textContent = msg;
  s.className = isError ? "error" : "";
}

async function fetchJSON(url, opts) {
  const resp = await fetch(url, opts);
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(body.error || `${resp.status} ${resp.statusText}`);
  }
  return body;
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = url;
  });
}

// --------------------------------------------------------------------------
// drawing
// --------------------------------------------------------------------------

function drawOverlay() {
  const ctx = overlayCanvas.getContext("2d");
  ctx.globalCompositeOperation = "source-over";
  ctx.fillStyle = "black";
  ctx.fillRect(0, 0, overlayCanvas.width, overlayCanvas.height);
  ctx.globalCompositeOperation = "lighter";
  if (state.priorImg) {
    ctx.drawImage(state.priorImg, 0, 0, overlayCanvas.width, overlayCanvas.height);
  }
  if (state.currentImg) {
    ctx.drawImage(state.currentImg, 0, 0, overlayCanvas.width, overlayCanvas.height);
  }
  ctx.globalCompositeOperation = "source-over";
}

function drawEllipseView(points) {
  const ctx = ellipseCanvas.getContext("2d");
  ctx.fillStyle = "black";
  ctx.fillRect(0, 0, ellipseCanvas.width, ellipseCanvas.height);
  if (state.currentImg) {
    ctx.drawImage(state.currentImg, 0, 0, ellipseCanvas.width, ellipseCanvas.height);
  }
  if (!points || !points.length) return;
  const canvasSize = (state.meta && state.meta.canvas_size) || 2000;
  const scale = ellipseCanvas.width / canvasSize;
  ctx.strokeStyle = "#4df0ff";
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach(([x, y], i) => {
    const px = x * scale;
    const py = y * scale;
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  });
  ctx.closePath();
  ctx.stroke();
}

function updateReadouts() {
  const g = state.group;
  el("group-readout").textContent = `${g.length} frame(s) [${state.kind}]`;
  if (!g.length) {
    el("frame-readout").textContent = "-";
    el("state-readout").textContent = "-";
    return;
  }
  const row = g[state.groupIndex];
  const m = state.meta;
  el("frame-readout").textContent =
    `${state.groupIndex + 1}/${g.length}  ${row.product_id}` +
    (m
      ? `  frame#${m.frame_number}  links=${m.good_links ?? "n/a"}` +
        (m.review_kind ? `  [${m.review_kind}] ${m.review_note || ""}` : "")
      : "") +
    (row.has_override ? "  ✓saved" : "") +
    (row.marked_bad ? "  ✗MARKED BAD" : "");
  el("mark-bad").textContent = row.marked_bad ? "unmark bad" : "mark bad & next";
  el("mark-bad").classList.toggle("marked", Boolean(row.marked_bad));
  const e = state.editState;
  el("state-readout").textContent =
    `drow=${e.canvas_drow.toFixed(1)}  dcol=${e.canvas_dcol.toFixed(1)}  ` +
    `rot=${e.rotation_delta_deg.toFixed(2)}deg  scale=${e.scale_factor.toFixed(3)}  ` +
    `step=${state.stepFactor.toFixed(3)}x` +
    (state.autoRefined ? "  [auto-refined]" : "");
}

function fmt(x) {
  return x === null || x === undefined ? "n/a" : Number(x).toFixed(1);
}

// --------------------------------------------------------------------------
// data loading
// --------------------------------------------------------------------------

// Coalesces rapid edits (held-down arrow keys repeat far faster than a
// round trip) into at most one in-flight request pair: a key press while a
// request is outstanding just marks `live.dirty` and returns immediately,
// rather than firing another request -- the loop below re-fires once, with
// whatever the *latest* edit state is, after the in-flight one resolves.
// Without this, a held key floods the server with a backlog that keeps
// draining long after the key is released.
const live = { inFlight: false, dirty: false };

async function refreshLive() {
  if (!state.group.length) return;
  if (live.inFlight) {
    live.dirty = true;
    return;
  }
  live.inFlight = true;
  try {
    do {
      live.dirty = false;
      const pid = state.group[state.groupIndex].product_id;
      const params = new URLSearchParams(state.editState);
      const [ellipseResult, currentImg] = await Promise.all([
        fetchJSON(`/api/frame/${pid}/ellipse?${params}`),
        loadImage(`/api/frame/${pid}/current.png?${params}`),
      ]);
      state.currentImg = currentImg;
      drawOverlay();
      drawEllipseView(ellipseResult.points);
    } while (live.dirty);
  } finally {
    live.inFlight = false;
  }
}

async function loadGroup() {
  state.kind = el("kind").value;
  const { frames } = await fetchJSON(`/api/group?kind=${encodeURIComponent(state.kind)}`);
  state.group = el("hide-annotated").checked
    ? frames.filter((f) => !f.has_override && !f.marked_bad)
    : frames;
  state.groupIndex = 0;
  if (!frames.length) {
    setStatus("no frames of this kind", true);
  } else if (!state.group.length) {
    setStatus("no unannotated frames of this kind", true);
  }
  await loadFrame();
}

async function loadFrame() {
  if (!state.group.length) {
    updateReadouts();
    return;
  }
  const pid = state.group[state.groupIndex].product_id;
  setStatus(`loading ${pid}...`, false);
  try {
    const meta = await fetchJSON(`/api/frame/${pid}`);
    state.meta = meta;
    state.editState = { ...meta.edit_state };
    state.autoRefined = false;

    state.priorImg = meta.prior_product_id
      ? await loadImage(`/api/frame/${pid}/prior.png?t=${Date.now()}`)
      : null;

    await refreshLive();
    updateReadouts();
    setStatus(`${pid} loaded`, false);
  } catch (err) {
    setStatus(String(err), true);
  }
}

// --------------------------------------------------------------------------
// editing
// --------------------------------------------------------------------------

const BASE_STEP_PX = 1.0;
const BASE_STEP_DEG = 0.25;
const BASE_STEP_SCALE = 1.002;
const MIN_STEP_FACTOR = 1 / 64;
const MAX_STEP_FACTOR = 64;

function adjust(field, delta, multiply) {
  if (multiply) {
    state.editState[field] *= delta;
  } else {
    state.editState[field] += delta;
  }
  state.autoRefined = false;
  updateReadouts();
  refreshLive();
}

document.addEventListener("keydown", (ev) => {
  if (!state.group.length) return;
  const key = ev.key;
  if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(key)) {
    ev.preventDefault();
  }
  if (key === "-") {
    state.stepFactor = Math.max(state.stepFactor / 2, MIN_STEP_FACTOR);
    updateReadouts();
    return;
  }
  if (key === "=") {
    state.stepFactor = Math.min(state.stepFactor * 2, MAX_STEP_FACTOR);
    updateReadouts();
    return;
  }
  const stepPx = BASE_STEP_PX * state.stepFactor;
  const stepDeg = BASE_STEP_DEG * state.stepFactor;
  // Scale's step is multiplicative, so "step size" scales it in log-space
  // (exponentiating the base step) rather than linearly -- that keeps "_"
  // and "=" meaning the same thing ("half/double how big one nudge is")
  // across translate, rotate, and scale alike.
  const stepScale = Math.pow(BASE_STEP_SCALE, state.stepFactor);
  if (ev.shiftKey) {
    // Shift+Right/Up should visibly turn the disk clockwise/grow it; the
    // backend's rotation/zoom convention needs the opposite-signed delta
    // to produce that on screen for rotation (not for scale, which was
    // already correct).
    if (key === "ArrowLeft") adjust("rotation_delta_deg", stepDeg, false);
    else if (key === "ArrowRight") adjust("rotation_delta_deg", -stepDeg, false);
    else if (key === "ArrowUp") adjust("scale_factor", stepScale, true);
    else if (key === "ArrowDown") adjust("scale_factor", 1 / stepScale, true);
  } else {
    // Same reasoning as rotation above: the backend's canvas_drow/dcol
    // convention needs the opposite-signed delta from the arrow direction
    // to make the green disk visibly follow the key you pressed.
    if (key === "ArrowLeft") adjust("canvas_dcol", stepPx, false);
    else if (key === "ArrowRight") adjust("canvas_dcol", -stepPx, false);
    else if (key === "ArrowUp") adjust("canvas_drow", stepPx, false);
    else if (key === "ArrowDown") adjust("canvas_drow", -stepPx, false);
    else if (key === "b" || key === "B") toggleBad();
    else if (key === "r" || key === "R") {
      state.editState = { ...state.meta.edit_state };
      state.autoRefined = false;
      updateReadouts();
      refreshLive();
    }
  }
});

// --------------------------------------------------------------------------
// mouse drag-to-pan (either panel; fine-tune afterward with the keyboard)
// --------------------------------------------------------------------------

function canvasDataScale(canvas) {
  const canvasSize = (state.meta && state.meta.canvas_size) || 2000;
  const rect = canvas.getBoundingClientRect();
  return canvasSize / rect.width;
}

function attachDrag(canvas) {
  let dragging = false;
  let startX = 0;
  let startY = 0;
  let startDrow = 0;
  let startDcol = 0;

  canvas.addEventListener("mousedown", (ev) => {
    if (!state.group.length) return;
    dragging = true;
    startX = ev.clientX;
    startY = ev.clientY;
    startDrow = state.editState.canvas_drow;
    startDcol = state.editState.canvas_dcol;
    ev.preventDefault();
  });

  window.addEventListener("mousemove", (ev) => {
    if (!dragging) return;
    const scale = canvasDataScale(canvas);
    // Same sign convention as the arrow keys: the content should follow
    // the drag direction, which is the opposite sign of the raw
    // canvas_drow/dcol delta (see the keydown handler's comment).
    state.editState.canvas_dcol = startDcol - (ev.clientX - startX) * scale;
    state.editState.canvas_drow = startDrow - (ev.clientY - startY) * scale;
    state.autoRefined = false;
    updateReadouts();
    refreshLive();
  });

  window.addEventListener("mouseup", () => {
    dragging = false;
  });
}

attachDrag(overlayCanvas);
attachDrag(ellipseCanvas);

// Each image is the largest square that fits its half of the space between the
// header and the footer. Dragging reads the on-screen size, so it follows.
function fitCanvases() {
  for (const canvas of [overlayCanvas, ellipseCanvas]) {
    const section = canvas.parentElement;
    const heading = section.querySelector("h2");
    const side = Math.min(section.clientWidth, section.clientHeight - heading.offsetHeight);
    const px = `${Math.max(Math.floor(side), 100)}px`;
    canvas.style.width = px;
    canvas.style.height = px;
  }
}
new ResizeObserver(fitCanvases).observe(document.querySelector("main"));
fitCanvases();

el("auto-register").addEventListener("click", async () => {
  if (!state.group.length) return;
  const pid = state.group[state.groupIndex].product_id;
  setStatus("auto-registering...", false);
  try {
    const res = await fetchJSON(`/api/frame/${pid}/auto-register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        canvas_drow: state.editState.canvas_drow,
        canvas_dcol: state.editState.canvas_dcol,
      }),
    });
    state.editState.canvas_drow = res.canvas_drow;
    state.editState.canvas_dcol = res.canvas_dcol;
    state.autoRefined = true;
    updateReadouts();
    await refreshLive();
    setStatus(`auto-register: agreement=${res.agreement.toFixed(3)} ok=${res.ok}`, !res.ok);
  } catch (err) {
    setStatus(String(err), true);
  }
});

el("save").addEventListener("click", async () => {
  if (!state.group.length) return;
  const pid = state.group[state.groupIndex].product_id;
  setStatus("saving...", false);
  try {
    await fetchJSON(`/api/frame/${pid}/save`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...state.editState, auto_refined: state.autoRefined }),
    });
    await advanceAfter("has_override", "saved");
  } catch (err) {
    setStatus(String(err), true);
  }
});

// After a save or a mark: flag the row and move on. With "hide annotated" the
// frame no longer belongs in the list -- drop it rather than advancing past it,
// so the next frame slides into the same index instead of being skipped.
async function advanceAfter(flag, what) {
  let reachedEnd = false;
  if (el("hide-annotated").checked) {
    state.group.splice(state.groupIndex, 1);
    if (state.groupIndex >= state.group.length) {
      state.groupIndex = Math.max(state.group.length - 1, 0);
      reachedEnd = true;
    }
  } else {
    state.group[state.groupIndex][flag] = true;
    if (state.groupIndex < state.group.length - 1) state.groupIndex += 1;
    else reachedEnd = true;
  }
  if (state.group.length && !reachedEnd) {
    await loadFrame();
  } else {
    if (!state.group.length) state.meta = null;
    updateReadouts();
    setStatus(`${what} (end of group)`, false);
  }
}

// Mark the frame bad and move on; on a frame already marked, clear the mark and stay.
async function toggleBad() {
  if (!state.group.length) return;
  const row = state.group[state.groupIndex];
  const bad = !row.marked_bad;
  try {
    await fetchJSON(`/api/frame/${row.product_id}/bad`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ bad }),
    });
    if (bad) {
      await advanceAfter("marked_bad", "marked bad");
    } else {
      row.marked_bad = false;
      updateReadouts();
      setStatus(`${row.product_id} unmarked`, false);
    }
  } catch (err) {
    setStatus(String(err), true);
  }
}

el("mark-bad").addEventListener("click", () => toggleBad());

el("prev").addEventListener("click", () => {
  if (state.groupIndex > 0) {
    state.groupIndex -= 1;
    loadFrame();
  }
});

el("next").addEventListener("click", () => {
  if (state.groupIndex < state.group.length - 1) {
    state.groupIndex += 1;
    loadFrame();
  }
});

el("reload-group").addEventListener("click", () => loadGroup());
el("kind").addEventListener("change", () => loadGroup());
el("hide-annotated").addEventListener("change", () => loadGroup());

loadGroup();
