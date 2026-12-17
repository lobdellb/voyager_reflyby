// The grey dwell still tuning tool's page (turn 46). It does no tone maths: every
// picture and histogram comes from the server, which renders with tone.py, the
// module the films use. dn.bin (raw DN) is read only for the hover readout.
"use strict";

const $ = (id) => document.getElementById(id);
let curves = {};    // name -> spec from /api/curves
let stills = [];    // the menu, from /api/stills
let cur = null;     // the still on screen: /api/still/<pid>
let st = null;      // the edit: {untuned, curve, black, white, params}
let saved = "";     // snapshot() as last loaded or saved
let dn = null;      // Float32Array of raw DN, row-major
let seq = 0;        // drops responses to superseded requests
let timer = null;

const api = (path) => `/api/still/${encodeURIComponent(cur.product_id)}${path}`;

function neutralParams(curve) {
  return Object.fromEntries(curves[curve].params.map((p) => [p.name, p.neutral]));
}

function toneOf(s) {
  if (s.untuned) return null;
  return { curve: s.curve, black: s.black, white: s.white, params: { ...s.params } };
}

function query(s) {
  const t = toneOf(s);
  if (!t) return "";
  const q = new URLSearchParams({ curve: t.curve, black: t.black, white: t.white });
  for (const [k, v] of Object.entries(t.params)) q.set(`p_${k}`, v);
  return `?${q}`;
}

function snapshot() {
  return JSON.stringify({ tone: toneOf(st), selected: $("selected").checked });
}

function setStatus(text, isError = false) {
  $("status").textContent = text;
  $("status").className = isError ? "error" : "";
}

function markDirty() {
  $("dirty").textContent = snapshot() === saved ? "" : "● unsaved";
}

// --------------------------------------------------------------------------
// controls
// --------------------------------------------------------------------------

function buildParams() {
  const box = $("params");
  box.innerHTML = "";
  for (const p of curves[st.curve].params) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    const value = document.createElement("span");
    Object.assign(input, { type: "range", min: p.min, max: p.max, step: p.step });
    input.value = st.params[p.name];
    value.textContent = Number(st.params[p.name]).toFixed(2);
    input.addEventListener("input", () => {
      change(() => { st.params[p.name] = Number(input.value); });
      value.textContent = Number(input.value).toFixed(2);
    });
    input.addEventListener("change", () => input.blur());  // give the keys back
    label.append(`${p.label} `, input, " ", value);
    box.append(label);
  }
}

function showControls() {
  $("curve").value = st.curve;
  $("black").value = st.black;
  $("white").value = st.white;
  $("capR").textContent = st.untuned ? "tuned (untuned: same as the original)" : "tuned";
  markDirty();
}

function change(fn) {
  fn();
  st.untuned = false;
  showControls();
  schedule();
}

function setPoints(black, white) {
  black = Math.round(black);
  white = Math.round(white);
  if (!(black < white)) return;  // the points never cross
  change(() => { st.black = black; st.white = white; });
}

function step(shift) {
  return Math.max(1, Math.round((st.white - st.black) / 255)) * (shift ? 10 : 1);
}

// --------------------------------------------------------------------------
// rendering
// --------------------------------------------------------------------------

function schedule() {
  clearTimeout(timer);
  timer = setTimeout(refresh, 120);
}

async function refresh() {
  const my = ++seq;
  const q = query(st);
  const r = await fetch(api(`/stats${q}`));
  const body = await r.json();
  if (my !== seq) return;
  if (!r.ok) { setStatus(body.error, true); return; }
  setStatus("");
  $("imgR").src = api(`/render.png${q}`);
  drawBefore(body);
  drawAfter(body.after);
}

function scaleCounts(c) {
  return $("logCounts").checked ? Math.log1p(c) : c;
}

function drawBefore(h) {
  const cv = $("histBefore");
  const ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height, top = 8;
  ctx.clearRect(0, 0, W, H);
  const e0 = h.edges[0], e1 = h.edges[h.edges.length - 1];
  const xOf = (v) => ((v - e0) / (e1 - e0)) * W;
  const ys = h.counts.map(scaleCounts);
  const ymax = Math.max(...ys, 1);
  ctx.fillStyle = "#888";
  ys.forEach((y, i) => {
    const x0 = xOf(h.edges[i]), x1 = xOf(h.edges[i + 1]);
    const hh = (y / ymax) * (H - top);
    ctx.fillRect(x0, H - hh, Math.max(1, x1 - x0 - 0.5), hh);
  });
  if (h.curve_dn.length) {
    ctx.strokeStyle = "#ff5d5d";
    ctx.lineWidth = 2;
    ctx.beginPath();
    h.curve_dn.forEach((d, i) => {
      const x = xOf(d), y = H - h.curve_y[i] * (H - top);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
  for (const [v, colour] of [[h.black, "#4ea3ff"], [h.white, "#f6a33b"]]) {
    ctx.strokeStyle = colour;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(xOf(v), 0);
    ctx.lineTo(xOf(v), H);
    ctx.stroke();
  }
  ctx.fillStyle = "#aaa";
  ctx.font = "20px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  ctx.fillText(Math.round(e0), 4, 4);
  ctx.textAlign = "right";
  ctx.fillText(Math.round(e1), W - 4, 4);
}

function drawAfter(counts) {
  const cv = $("histAfter");
  const ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height, top = 8;
  ctx.clearRect(0, 0, W, H);
  const ys = counts.map(scaleCounts);
  const ymax = Math.max(...ys, 1);
  const bw = W / 256;
  ctx.fillStyle = "#888";
  ys.forEach((y, i) => {
    const hh = (y / ymax) * (H - top);
    ctx.fillRect(i * bw, H - hh, Math.max(1, bw - 0.5), hh);
  });
}

// --------------------------------------------------------------------------
// stills
// --------------------------------------------------------------------------

function optionText(s) {
  return `${s.tuned ? "✓" : " "}${s.selected ? "●" : " "} ${s.product_id.split("_")[0]} ${s.time.slice(0, 16)} ${s.filter}`;
}

// With "show only selected" ticked, the menu, ←/→ and the count go through the
// stills selected as saved. The still on screen stays in the menu even if it is
// not selected, so deselecting it does not pull it out from under you.
function visible(s) {
  return !$("onlySelected").checked || s.selected;
}

function fillMenu() {
  const sel = $("still");
  sel.innerHTML = "";
  for (const s of stills) {
    if (!visible(s) && s.product_id !== cur?.product_id) continue;
    const o = document.createElement("option");
    o.value = s.product_id;
    o.textContent = optionText(s);
    sel.append(o);
  }
  if (cur) sel.value = cur.product_id;
  const shown = stills.filter(visible);
  const k = shown.findIndex((s) => s.product_id === cur?.product_id);
  $("count").textContent = `image ${k >= 0 ? k + 1 : "–"} / ${shown.length}`;
}

async function loadStill(pid) {
  const r = await fetch(`/api/still/${encodeURIComponent(pid)}`);
  const data = await r.json();
  if (!r.ok) { setStatus(data.error, true); return; }
  cur = data;
  const d = data.default_points;
  if (data.tone) {
    const t = data.tone;
    st = {
      untuned: false,
      curve: t.curve,
      black: t.black ?? d.black,
      white: t.white ?? d.white,
      params: { ...neutralParams(t.curve), ...(t.params || {}) },
    };
  } else {
    st = { untuned: true, curve: "linear", black: d.black, white: d.white, params: {} };
  }
  fillMenu();
  $("selected").checked = data.selected;
  $("info").textContent = [data.product_id, data.time, `${data.camera} ${data.filter}`,
    `${data.exposure}s`, data.note].filter(Boolean).join("   ");
  saved = snapshot();
  buildParams();
  showControls();
  $("imgL").src = api("/render.png");
  $("imgRalt").src = api("/render.png");
  dn = null;
  fetch(api("/dn.bin")).then((x) => x.arrayBuffer()).then((b) => {
    if (cur && cur.product_id === pid) dn = new Float32Array(b);
  });
  refresh();
}

function leaveOk() {
  return snapshot() === saved || confirm("This still has unsaved changes. Leave it anyway?");
}

function go(delta) {
  const i = stills.findIndex((s) => s.product_id === cur.product_id);
  for (let j = i + delta; j >= 0 && j < stills.length; j += delta) {
    if (!visible(stills[j])) continue;
    if (leaveOk()) loadStill(stills[j].product_id);
    return;
  }
}

async function save() {
  const body = { tone: toneOf(st), selected: $("selected").checked };
  const r = await fetch(api("/save"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok) { setStatus(data.error, true); return; }
  saved = JSON.stringify(body);
  const k = stills.findIndex((s) => s.product_id === data.product_id);
  if (k >= 0) stills[k] = data;
  fillMenu();
  markDirty();
  setStatus("saved");
}

// --------------------------------------------------------------------------
// wiring
// --------------------------------------------------------------------------

function readout(e) {
  if (!cur || !dn) return;
  const r = e.target.getBoundingClientRect();
  const [h, w] = cur.shape;
  const col = Math.floor(((e.clientX - r.left) / r.width) * w);
  const row = Math.floor(((e.clientY - r.top) / r.height) * h);
  if (row < 0 || col < 0 || row >= h || col >= w) return;
  $("readout").textContent = `row ${row}  col ${col}  DN ${dn[row * w + col]}`;
}

function syncScroll(from, to) {
  from.addEventListener("scroll", () => {
    if (to.scrollTop !== from.scrollTop) to.scrollTop = from.scrollTop;
    if (to.scrollLeft !== from.scrollLeft) to.scrollLeft = from.scrollLeft;
  });
}

function onKey(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    save();
    return;
  }
  const tag = e.target.tagName;
  if (tag === "INPUT" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey || !st) return;
  const k = e.key.toLowerCase();
  if (k === "a") setPoints(st.black + step(e.shiftKey), st.white);
  else if (k === "z") setPoints(st.black - step(e.shiftKey), st.white);
  else if (k === "s") setPoints(st.black, st.white + step(e.shiftKey));
  else if (k === "x") setPoints(st.black, st.white - step(e.shiftKey));
  else if (k === " ") {
    e.preventDefault();
    $("imgR").hidden = !$("imgR").hidden;
    $("imgRalt").hidden = !$("imgRalt").hidden;
  } else if (k === "1") $("panes").classList.toggle("zoom");
  else if (k === "l") { $("logCounts").checked = !$("logCounts").checked; refresh(); }
  else if (e.key === "ArrowLeft") go(-1);
  else if (e.key === "ArrowRight") go(1);
  else return;
  e.preventDefault();
}

async function main() {
  for (const c of await (await fetch("/api/curves")).json()) curves[c.name] = c;
  for (const name of Object.keys(curves)) {
    const o = document.createElement("option");
    o.value = name;
    o.textContent = curves[name].label;
    $("curve").append(o);
  }
  stills = await (await fetch("/api/stills")).json();
  fillMenu();

  $("still").addEventListener("change", (e) => {
    const pid = e.target.value;
    e.target.blur();
    if (leaveOk()) loadStill(pid); else $("still").value = cur.product_id;
  });
  $("curve").addEventListener("change", (e) => {
    e.target.blur();
    change(() => { st.curve = e.target.value; st.params = neutralParams(st.curve); });
    buildParams();
  });
  for (const id of ["black", "white"]) {
    $(id).addEventListener("change", (e) => {
      e.target.blur();
      const v = Number(e.target.value);
      if (id === "black") setPoints(v, st.white); else setPoints(st.black, v);
      showControls();  // puts back a value that would have crossed the other point
    });
  }
  $("resetPoints").addEventListener("click", () => setPoints(cur.default_points.black, cur.default_points.white));
  $("untune").addEventListener("click", () => {
    const d = cur.default_points;
    st = { untuned: true, curve: "linear", black: d.black, white: d.white, params: {} };
    buildParams();
    showControls();
    schedule();
  });
  $("selected").addEventListener("change", (e) => { e.target.blur(); markDirty(); });
  $("onlySelected").addEventListener("change", (e) => {
    e.target.blur();
    if (e.target.checked && !stills.some((s) => s.selected)) {
      e.target.checked = false;
      setStatus("no still is selected yet", true);
    }
    fillMenu();
  });
  $("save").addEventListener("click", save);
  $("logCounts").addEventListener("change", (e) => { e.target.blur(); refresh(); });
  for (const id of ["imgL", "imgR", "imgRalt"]) $(id).addEventListener("mousemove", readout);
  syncScroll($("paneL"), $("paneR"));
  syncScroll($("paneR"), $("paneL"));
  document.addEventListener("keydown", onKey);
  // A clicked button keeps focus, and Space (blink) would press it again.
  document.addEventListener("click", (e) => { if (e.target.tagName === "BUTTON") e.target.blur(); });
  window.addEventListener("beforeunload", (e) => {
    if (snapshot() !== saved) { e.preventDefault(); e.returnValue = ""; }
  });

  if (stills.length) loadStill(stills[0].product_id);
  else setStatus("the tuning file lists no stills", true);
}

main();
