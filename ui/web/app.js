"use strict";
/* EMSO dashboard. All processing happens in Python (api.py); this file only
   shows results. Python is reached through window.pywebview.api.* */

const S = {
  areas: [], geojson: null, settings: {}, sdrDriverOk: false,
  capture: null, selectedPeak: null, analysis: null,
  live: { polling: null, signals: [] }, mode: null,
};
const $ = (id) => document.getElementById(id);

/* ---------------- helpers ---------------- */
async function call(name, ...args) {
  const res = await window.pywebview.api[name](...args);
  if (!res || res.ok === false) {
    const msg = (res && res.error) || `Call ${name} failed`;
    toast(msg, true);
    throw new Error(msg);
  }
  return res;
}
function toast(msg, isError = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toast._h);
  toast._h = setTimeout(() => (t.hidden = true), isError ? 9000 : 4000);
}
function busy(on, text = "Working…") { $("busy").hidden = !on; $("busyText").textContent = text; }
const fmtMHz = (hz) => (hz / 1e6).toFixed(4) + " MHz";
const fmtKHz = (hz) => (hz / 1e3).toFixed(1) + " kHz";
function fmtDist(m) { return m >= 1000 ? (m / 1000).toFixed(m >= 10000 ? 1 : 2) + " km" : Math.round(m) + " m"; }
const fmtCoord = (lat, lon) => `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
const areaName = (id) => (S.areas.find((a) => a.id === id) || {}).name || id;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function num(v) { if (v === "" || v === null || v === undefined) return null; const n = Number(v); return Number.isFinite(n) ? n : null; }
function setDot(id, level) { $(id).className = "dot" + (level ? " " + level : ""); }
function statusBox(level, label, text) {
  const icon = { good: "✓", warning: "!", critical: "✕", info: "i" }[level];
  return `<div class="status ${level}"><span class="icon" aria-hidden="true">${icon}</span>
          <div><strong>${esc(label)}</strong><br>${esc(text)}</div></div>`;
}

/* ---------------- start-up ---------------- */
window.addEventListener("pywebviewready", init);

async function init() {
  const r = await call("init");
  S.areas = r.areas; S.geojson = r.areas_geojson; S.settings = r.settings; S.sdrDriverOk = r.sdr.driver_ok;

  setDot("sdrDot", r.sdr.driver_ok ? "good" : "warning");
  $("sdrText").textContent = r.sdr.driver_ok ? "SDR: ready" : "SDR: not connected";
  $("sdrChip").title = r.sdr.message;
  $("menuLiveSub").textContent = r.sdr.driver_ok ? r.sdr.message : "No SDR right now — " + r.sdr.message.split(".")[0];

  initMap();
  wireUi();
  pollModel(r.model_ready);
  pollReceiver();
  setInterval(pollReceiver, 3000);
  if (S.settings.gps && S.settings.gps.port) call("gps_connect", S.settings.gps.port, S.settings.gps.baud).catch(() => {});
}

async function pollModel(ready) {
  if (!ready) {
    setDot("modelDot", "warning"); $("modelText").textContent = "AI model: training…";
    while (!(await call("model_status")).ready) await new Promise((r) => setTimeout(r, 700));
  }
  setDot("modelDot", "good"); $("modelText").textContent = "AI model: ready";
}

const fmtAcc = (m) => (m == null ? "" : ` ±${m >= 1000 ? (m / 1000).toFixed(1) + " km" : Math.round(m) + " m"}`);

async function pollReceiver() {
  const r = await call("receiver_status");
  S.receiver = r;
  const chip = $("rxChip");
  if (r.lat === null) {
    const w = r.windows || {};
    setDot("rxDot", w.error ? "critical" : "warning");
    $("rxText").textContent = w.enabled && !w.error ? "Receiver: locating…" : "Receiver: position not set";
    chip.title = w.error || "Click to set the receiver position";
  } else {
    // green = GPS module or a fix good enough to locate with; amber = too coarse; grey = typed in
    setDot("rxDot", r.coarse ? "warning" : (r.source === "manual" ? "" : "good"));
    $("rxText").textContent = `Receiver: ${fmtCoord(r.lat, r.lon)}${fmtAcc(r.accuracy_m)}` +
      (r.area ? ` · ${areaName(r.area)}` : "");
    chip.title = `Source: ${r.source_text}${fmtAcc(r.accuracy_m)}` +
      (r.coarse ? " — too coarse to locate a transmitter reliably" : "");
  }
  updateHereMarker(r);
  if (!$("rxDialog").open) return;
  renderWinlocState(r.windows);
}

function renderWinlocState(w) {
  if (!w) return;
  let t;
  if (!w.available) t = "Not available on this computer.";
  else if (w.error) t = "⚠ " + w.error;
  else if (w.fix) t = `${fmtCoord(w.fix.lat, w.fix.lon)}${fmtAcc(w.fix.accuracy_m)} · ${w.fix.source_text}` +
    (w.coarse ? " · too coarse for locating" : "") + ` · ${Math.round(w.fix_age_s)} s ago`;
  else t = w.enabled ? "Waiting for a fix…" : "Off";
  $("winlocState").textContent = t;
}

/* ---------------- UI wiring ---------------- */
function wireUi() {
  const menu = $("analyseMenu");
  $("analyseBtn").addEventListener("click", (e) => {
    e.stopPropagation(); menu.hidden = !menu.hidden; $("analyseBtn").setAttribute("aria-expanded", String(!menu.hidden));
  });
  document.addEventListener("click", () => { menu.hidden = true; });
  $("menuFile").addEventListener("click", startFileFlow);
  $("menuLive").addEventListener("click", startLiveFlow);
  $("liveStopBtn").addEventListener("click", stopLive);
  $("rxChip").addEventListener("click", openRxDialog);
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  window.addEventListener("resize", drawSpectrum);
}

function showTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $("tab-spectrum").hidden = name !== "spectrum";
  $("tab-map").hidden = name !== "map";
  if (name === "map") setTimeout(() => { S.map.invalidateSize(); applyView(); }, 30);
  else drawSpectrum();
}

function formToObj(form) { return Object.fromEntries(new FormData(form).entries()); }
function dialogResult(dlg) {
  return new Promise((resolve) => {
    dlg.addEventListener("close", () => resolve(dlg.returnValue), { once: true });
    dlg.showModal();
  });
}

/* ---------------- 2. From uploaded file ---------------- */
async function startFileFlow() {
  stopLive();
  const { path } = await call("pick_file");
  if (!path) return;
  const info = await call("inspect_file", path);
  const f = $("fileForm");
  f.reset();
  const m = info.meta;
  const set = (name, v) => { if (v !== undefined && v !== null) f.elements[name].value = v; };
  $("fileInfo").textContent = `${info.name} · ${(info.size_bytes / 1e6).toFixed(1)} MB`;
  set("datatype", m.datatype || info.guess.datatype);
  // Only ever prefill from THIS file's own metadata. Prefilling from the previous
  // file put a demo file's 446.05 MHz onto an unrelated recording.
  set("sample_rate_hz", m.sample_rate_hz);
  set("center_freq_mhz", m.center_freq_hz != null ? m.center_freq_hz / 1e6 : null);
  set("gain_db", m.gain_db); set("rx_lat", m.rx_lat); set("rx_lon", m.rx_lon);
  set("bearing_deg", m.bearing_deg); set("bearing_unc_deg", m.bearing_unc_deg);
  const cal = m.calibration || {};
  set("cal_ref_power_dbfs", cal.ref_power_dbfs); set("cal_ref_distance_m", cal.ref_distance_m);
  set("cal_path_loss_exponent", cal.path_loss_exponent);

  const note = $("metaNote");
  if (m.meta_file) {
    note.hidden = false; note.className = "note";
    note.textContent = "Details loaded from the file's SigMF metadata. Check them, then analyse.";
  } else {
    note.hidden = false; note.className = "note warn";
    note.textContent = "This file has no metadata — a raw IQ file holds only samples. Enter how it was " +
      "recorded. Fill in the receiver position ONLY if you know where this file was recorded (your current " +
      "position is wrong for a downloaded file). Without it, signals are still detected, classified and " +
      "demodulated, but not placed on the map.";
  }
  f.elements.save_meta.checked = !m.meta_file;
  let usedRx = null;
  $("useRxBtn").onclick = () => {
    if (S.receiver && S.receiver.lat !== null) {
      set("rx_lat", S.receiver.lat); set("rx_lon", S.receiver.lon);
      usedRx = { ...S.receiver };
      toast(`Receiver position from ${S.receiver.source_text}${fmtAcc(S.receiver.accuracy_m)}.`);
    } else toast("No receiver position yet — open the Receiver button and click “Locate now”.", true);
  };
  $("useCalBtn").onclick = () => {
    const c = S.settings.calibration;
    if (!c) return toast("No saved calibration yet — make one from a signal at a known distance.", true);
    set("cal_ref_power_dbfs", c.ref_power_dbfs); set("cal_ref_distance_m", c.ref_distance_m);
    set("cal_path_loss_exponent", c.path_loss_exponent);
  };

  if ((await dialogResult($("fileDialog"))) !== "ok") return;
  const v = formToObj(f);
  const params = {
    datatype: v.datatype, sample_rate_hz: num(v.sample_rate_hz),
    center_freq_hz: num(v.center_freq_mhz) !== null ? num(v.center_freq_mhz) * 1e6 : null,
    gain_db: num(v.gain_db), rx_lat: num(v.rx_lat), rx_lon: num(v.rx_lon),
    bearing_deg: num(v.bearing_deg), bearing_unc_deg: num(v.bearing_unc_deg),
  };
  if (usedRx && params.rx_lat === usedRx.lat && params.rx_lon === usedRx.lon) {
    params.rx_pos_source = usedRx.source_text; params.rx_pos_accuracy_m = usedRx.accuracy_m;
  }
  if (num(v.cal_ref_power_dbfs) !== null && num(v.cal_ref_distance_m) !== null) {
    params.calibration = { ref_power_dbfs: num(v.cal_ref_power_dbfs), ref_distance_m: num(v.cal_ref_distance_m),
      path_loss_exponent: num(v.cal_path_loss_exponent) ?? 2.7 };
    if (params.gain_db !== null) params.calibration.gain_db = params.gain_db;
  }
  busy(true, "Reading capture and detecting signals…");
  try { showCapture(await call("load_capture", info.path, params, !!v.save_meta)); }
  finally { busy(false); }
}

/* ---------------- 1. Live from SDR ---------------- */
async function startLiveFlow() {
  const st = await call("sdr_status");
  const note = $("liveDriverNote");
  note.className = "note" + (st.driver_ok ? "" : " warn");
  note.textContent = st.message;
  $("liveStartBtn").disabled = !st.driver_ok;
  const bands = (S.settings.sdr && S.settings.sdr.bands) || [];
  $("bandList").innerHTML = bands.map((b, i) =>
    `<label class="band-row"><input type="checkbox" data-i="${i}" ${b.on ? "checked" : ""}> ${esc(b.name)}
     <span class="muted small">${(b.start_hz / 1e6).toFixed(3)}–${(b.stop_hz / 1e6).toFixed(3)} MHz</span></label>`).join("");
  $("liveForm").elements.gain_db.value = (S.settings.sdr && S.settings.sdr.gain_db) ?? 30;
  if ((await dialogResult($("liveDialog"))) !== "ok") return;
  const chosen = bands.map((b, i) => ({ ...b, on: $("bandList").querySelector(`[data-i="${i}"]`).checked }));
  const gain = num($("liveForm").elements.gain_db.value);
  await call("sdr_start", chosen, gain);
  S.settings.sdr = { bands: chosen, gain_db: gain };
  S.mode = "live"; S.capture = null; clearAnalysis();
  $("liveControls").hidden = false;
  $("sourceLabel").textContent = "Live scan · click a signal to record and analyse it";
  $("chartTitle").textContent = "Spectrum"; $("chartEmpty").hidden = false;
  $("chartEmpty").textContent = "Live scan running — pick a signal on the left to record and analyse it.";
  drawSpectrum();
  clearInterval(S.live.polling);
  S.live.polling = setInterval(pollLive, 1000);
  pollLive();
}

async function pollLive() {
  const st = await call("sdr_status");
  const where = st.current_hz ? ` · tuned ${fmtMHz(st.current_hz)}` : "";
  $("liveState").textContent = st.error ? "SDR error: " + st.error : `${st.state}${where} · gain ${st.gain_db} dB`;
  if (st.state === "idle" && st.error) { clearInterval(S.live.polling); }
  S.live.signals = st.signals;
  if (S.mode !== "live") return;
  const list = $("signalList");
  $("signalsEmpty").hidden = st.signals.length > 0;
  if (!st.signals.length) $("signalsEmpty").textContent = "Listening… no transmissions above the noise floor yet.";
  list.innerHTML = st.signals.map((s) => `
    <li class="signal" data-freq="${s.freq_hz}" role="option">
      <div class="freq">${fmtMHz(s.freq_hz)}<span class="tag">${s.age_s < 3 ? "on air" : Math.round(s.age_s) + " s ago"}</span></div>
      <div class="meta">${s.power_dbfs.toFixed(1)} dBFS · SNR ${s.snr_db.toFixed(1)} dB · seen ${s.hits}×</div>
    </li>`).join("");
  list.querySelectorAll(".signal").forEach((el) => el.addEventListener("click", () => recordLive(Number(el.dataset.freq))));
}

async function stopLive() {
  clearInterval(S.live.polling);
  $("liveControls").hidden = true;
  if (S.mode === "live") await call("sdr_stop").catch(() => {});
}

async function recordLive(freq) {
  $("recordFreq").textContent = fmtMHz(freq);
  const f = $("recordForm");
  if ((await dialogResult($("recordDialog"))) !== "ok") return;
  const v = formToObj(f);
  clearInterval(S.live.polling);
  busy(true, `Recording ${fmtMHz(freq)} for ${v.seconds} s…`);
  try {
    const cap = await call("sdr_record", freq, num(v.seconds) || 5, num(v.bearing_deg), num(v.bearing_unc_deg));
    $("liveControls").hidden = true;
    showCapture(cap);
    const best = cap.peaks.reduce((a, p) => (!a || Math.abs(p.freq_hz - freq) < Math.abs(a.freq_hz - freq) ? p : a), null);
    if (best) selectPeak(best.id);
  } finally { busy(false); }
}

/* ---------------- capture → signal list ---------------- */
function showCapture(cap) {
  S.mode = "capture"; S.capture = cap; S.selectedPeak = null; clearAnalysis();
  const i = cap.info;
  $("sourceLabel").textContent = `${cap.source === "live" ? "Live recording" : "File"}: ${cap.file} · ` +
    `${fmtMHz(cap.params.center_freq_hz)} · ${i.analysed_seconds.toFixed(1)} s` +
    (i.total_seconds > i.analysed_seconds + 0.5 ? ` of ${i.total_seconds.toFixed(0)} s` : "");
  const list = $("signalList");
  $("signalsEmpty").hidden = cap.peaks.length > 0;
  $("signalsEmpty").textContent = "No signal rose above this capture's own noise floor.";
  list.innerHTML = cap.peaks.map((p) => `
    <li class="signal" data-id="${p.id}" role="option">
      <div class="freq">${fmtMHz(p.freq_hz)}</div>
      <div class="meta">${p.power_dbfs.toFixed(1)} dBFS · SNR ${p.snr_db.toFixed(1)} dB · ${fmtKHz(p.bandwidth_hz)} wide</div>
      <div class="meta">on air ${p.on_air_s.toFixed(1)} s (${Math.round(p.duty_cycle * 100)}% of capture)</div>
    </li>`).join("");
  list.querySelectorAll(".signal").forEach((el) => el.addEventListener("click", () => selectPeak(Number(el.dataset.id))));
  $("chartTitle").textContent = `Spectrum · ${cap.file}`;
  $("chartEmpty").hidden = true;
  showTab("spectrum");
  drawSpectrum();
}

/* ---------------- analysis ---------------- */
function clearAnalysis() {
  S.analysis = null;
  $("analysisBody").hidden = true; $("analysisEmpty").hidden = false;
  if (S.resultLayer) S.resultLayer.clearLayers();
  $("mapBanner").hidden = true;
}

async function selectPeak(id) {
  S.selectedPeak = id;
  document.querySelectorAll("#signalList .signal").forEach((el) => el.classList.toggle("selected", Number(el.dataset.id) === id));
  drawSpectrum();
  busy(true, "Classifying, demodulating and locating…");
  try {
    const a = await call("analyse", S.capture.capture_id, id);
    S.analysis = a;
    renderAnalysis(a);
    renderMapResult(a.location);
  } finally { busy(false); }
}

const CLASS_TEXT = { NBFM: "FM voice (NBFM)", AM: "AM voice", NOISE: "Noise / no transmission", UNKNOWN: "Unknown" };

function renderAnalysis(a) {
  const p = a.peak, c = a.classification, loc = a.location, cap = a.capture;
  let h = "";
  if (cap.synthetic) h += `<div class="synthetic-flag">${statusBox("warning", "Synthetic test capture",
    "This file was generated to test the pipeline, not received over the air.")}</div>`;
  h += `<div class="a-title">${fmtMHz(p.freq_hz)}</div>
        <div class="a-sub">${esc(cap.file)}${cap.datetime ? " · recorded " + esc(cap.datetime) : ""}</div>`;

  const votes = Object.entries(c.votes).map(([k, v]) => `${CLASS_TEXT[k] || k}: ${v}`).join(" · ");
  h += `<div class="section"><h4>AI/ML classification</h4>
        <div class="hero">${esc(CLASS_TEXT[c.label] || c.label)}</div>
        <div class="hero-sub">${Math.round(c.confidence * 100)}% of ${c.windows} analysis windows agree</div>
        <div class="bar" aria-hidden="true"><span style="width:${Math.round(c.confidence * 100)}%"></span></div>
        <div class="small muted" style="margin-top:6px">${esc(votes)} · ${esc(c.model)}</div></div>`;

  h += `<div class="section"><h4>Content</h4><div class="small">${esc(a.content)}</div>
        ${a.audio_wav_b64 ? `<audio controls src="data:audio/wav;base64,${a.audio_wav_b64}"></audio>
        <div class="small muted">${a.audio_seconds.toFixed(1)} s of demodulated audio</div>` : ""}</div>`;

  h += `<div class="section"><h4>Signal measurements</h4><dl class="kv">
        <dt>Received power</dt><dd>${p.power_dbfs.toFixed(1)} dBFS</dd>
        <dt>Signal-to-noise</dt><dd>${p.snr_db.toFixed(1)} dB</dd>
        <dt>Occupied bandwidth (−10 dB)</dt><dd>${fmtKHz(p.bandwidth_hz)}</dd>
        <dt>On air</dt><dd>${p.on_air_s.toFixed(1)} s (${Math.round(p.duty_cycle * 100)}%)</dd>
        <dt>First heard</dt><dd>${p.first_seen_s.toFixed(1)} s into capture</dd>
        </dl></div>`;

  h += `<div class="section"><h4>Distance from receiver</h4>`;
  if (loc.distance) {
    const d = loc.distance;
    h += `<div class="hero">≈ ${fmtDist(d.distance_m)}</div>
          <div class="hero-sub">likely between ${fmtDist(d.min_m)} and ${fmtDist(d.max_m)}</div>
          <div class="small muted" style="margin-top:6px">Log-distance path loss, n = ${d.path_loss_exponent},
          reference ${d.ref_power_dbfs.toFixed(1)} dBFS at ${d.ref_distance_m} m, ±${d.shadowing_db} dB shadowing.</div>`;
  } else {
    h += statusBox("info", "Not available", loc.status === "no_receiver" ? loc.message :
      "No calibration for this receiver/gain, so distance can't be computed honestly.");
  }
  h += `</div>`;

  h += `<div class="section"><h4>Transmitter position</h4>`;
  if (loc.status === "point") {
    h += statusBox("good", loc.area ? `Located · in ${areaName(loc.area)}` : "Located", loc.message);
    h += `<dl class="kv" style="margin-top:10px">
          <dt>Estimated position</dt><dd>${fmtCoord(loc.estimate.lat, loc.estimate.lon)}</dd>
          <dt>Bearing from receiver</dt><dd>${loc.estimate.bearing_deg.toFixed(0)}° ± ${loc.estimate.bearing_unc_deg}°</dd>
          <dt>Receiver</dt><dd>${fmtCoord(loc.receiver.lat, loc.receiver.lon)}${fmtAcc(cap.rx_pos_accuracy_m)}</dd>
          ${cap.rx_pos_source ? `<dt>Receiver position from</dt><dd>${esc(cap.rx_pos_source)}</dd>` : ""}</dl>`;
  } else if (loc.status === "ring") {
    h += statusBox("info", "Direction unknown" + (loc.area ? ` · ${areaName(loc.area)}` : ""), loc.message);
  } else {
    h += statusBox("info", "Not located", loc.message);
  }
  if (["point", "ring"].includes(loc.status)) h += `<div class="row" style="margin-top:10px"><button class="btn small" id="showMapBtn">Show on map</button></div>`;
  h += `</div>`;

  if (a.warnings.length) h += `<div class="section"><h4>Warnings</h4>${a.warnings.map((w) => statusBox("warning", "Check", w)).join("")}</div>`;

  h += `<div class="section"><h4>Calibration</h4><div class="small muted">Was this transmitter at a distance you measured?
        Use it to calibrate distance for this receiver.</div>
        <div class="row" style="margin-top:8px"><button class="btn ghost small" id="calBtn">Use as calibration…</button></div></div>`;

  $("analysisBody").innerHTML = h;
  $("analysisBody").hidden = false; $("analysisEmpty").hidden = true;
  const smb = $("showMapBtn"); if (smb) smb.onclick = () => showTab("map");
  $("calBtn").onclick = calibrateFromSelected;
}

async function calibrateFromSelected() {
  if ((await dialogResult($("calDialog"))) !== "ok") return;
  const v = formToObj($("calForm"));
  const r = await call("calibrate_from_peak", S.capture.capture_id, S.selectedPeak, num(v.distance), num(v.exponent) ?? 2.7);
  S.settings.calibration = r.calibration;
  toast(`Calibration saved: ${r.calibration.ref_power_dbfs.toFixed(1)} dBFS at ${r.calibration.ref_distance_m} m.`);
}

/* ---------------- map ---------------- */
function initMap() {
  S.map = L.map("map", { zoomControl: true, attributionControl: true }).setView([-2.2, 29.6], 8);
  const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "© OpenStreetMap contributors" });
  const sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 19, attribution: "Imagery © Esri" });
  osm.addTo(S.map);
  // One world map. The 5 named areas are an optional overlay (off by default):
  // they only label where a result falls, they never restrict what is shown.
  S.areaLayer = L.geoJSON(S.geojson, {
    style: { color: "#8a96a8", weight: 1.5, dashArray: "4 4", fillOpacity: 0 },
    onEachFeature: (f, layer) => layer.bindTooltip(f.properties.name, { sticky: true, className: "lbl" }) });
  L.control.layers({ "Street map": osm, "Satellite": sat }, { "Named areas (Rubavu, Rusizi…)": S.areaLayer },
    { position: "topright" }).addTo(S.map);
  S.map.on("overlayadd", (e) => { if (e.layer === S.areaLayer) S.map.attributionControl.addAttribution(AREA_ATTR); });
  S.map.on("overlayremove", (e) => { if (e.layer === S.areaLayer) S.map.attributionControl.removeAttribution(AREA_ATTR); });
  S.hereLayer = L.layerGroup().addTo(S.map);
  S.resultLayer = L.layerGroup().addTo(S.map);

  const MyPos = L.Control.extend({
    options: { position: "topleft" },
    onAdd() {
      const b = L.DomUtil.create("button", "map-btn");
      b.type = "button"; b.title = "Centre the map on my position"; b.textContent = "◎ My position";
      L.DomEvent.disableClickPropagation(b);
      b.onclick = () => centreOnMe(true);
      return b;
    },
  });
  new MyPos().addTo(S.map);
}
const AREA_ATTR = "Area boundaries: geoBoundaries (Open Data Rwanda, OCHA DRC)";

/* "You are here": the receiver's live position (GPS module / Windows / typed). */
function updateHereMarker(r) {
  if (!S.hereLayer) return;
  S.hereLayer.clearLayers();
  if (r.lat === null) return;
  if (r.accuracy_m) L.circle([r.lat, r.lon], { radius: r.accuracy_m, color: "#e6ebf2", weight: 1,
    fillColor: "#e6ebf2", fillOpacity: 0.08, interactive: false }).addTo(S.hereLayer);
  L.circleMarker([r.lat, r.lon], { radius: 7, color: "#0d141f", weight: 2, fillColor: "#0aac23", fillOpacity: 1 })
    .bindTooltip(`You are here${fmtAcc(r.accuracy_m)} · ${esc(r.source_text)}`, { direction: "bottom", offset: [0, 8], className: "lbl" })
    .addTo(S.hereLayer);
  if (!S.centredOnce && !S.analysis) centreOnMe(false);   // first fix: jump straight to where we are
}

function centreOnMe(manual) {
  const r = S.receiver;
  if (!r || r.lat === null) {
    if (manual) toast("No position yet — open the Receiver button and click “Locate now”.", true);
    return;
  }
  S.centredOnce = true;
  const radius = Math.max(r.accuracy_m || 0, 300);
  setView(L.latLng(r.lat, r.lon).toBounds(radius * 4), [20, 20]);
}
/* Leaflet can't fit bounds while its tab is hidden (zero size), so remember
   the wanted view and apply it whenever the map is visible. */
function setView(bounds, padding) {
  S.view = { bounds, padding };
  if (!$("tab-map").hidden) applyView();
}
function applyView() {
  if (S.view) S.map.fitBounds(S.view.bounds, { padding: S.view.padding });
}

function banner(level, label, text) {
  const b = $("mapBanner");
  b.className = "map-banner " + level; b.hidden = false;
  b.innerHTML = statusBox(level, label, text).replace('class="status', 'style="background:none;padding:0" class="status');
}

function renderMapResult(loc) {
  S.resultLayer.clearLayers();
  const rx = loc.receiver;
  const rxMarker = () => L.circleMarker([rx.lat, rx.lon], { radius: 7, color: "#0d141f", weight: 2, fillColor: "#e6ebf2", fillOpacity: 1 })
    .bindTooltip("Receiver (recording)", { permanent: true, direction: "bottom", offset: [0, 8], className: "lbl" }).addTo(S.resultLayer);

  if (loc.status === "point") {
    const e = loc.estimate, d = loc.distance;
    L.polygon(loc.uncertainty_polygon, { color: "#338ced", weight: 1, fillOpacity: 0.15, dashArray: "3 3" })
      .bindTooltip(`Likely area: ${fmtDist(d.min_m)}–${fmtDist(d.max_m)}, ±${e.bearing_unc_deg}°`, { sticky: true, className: "lbl" })
      .addTo(S.resultLayer);
    L.polyline([[rx.lat, rx.lon], [e.lat, e.lon]], { color: "#e6ebf2", weight: 2, dashArray: "6 6" })
      .bindTooltip(`≈ ${fmtDist(d.distance_m)}`, { permanent: true, direction: "center", className: "lbl" }).addTo(S.resultLayer);
    rxMarker();
    L.circleMarker([e.lat, e.lon], { radius: 9, color: "#0d141f", weight: 2, fillColor: "#338ced", fillOpacity: 1 })
      .bindTooltip(`Transmitter ≈ ${fmtCoord(e.lat, e.lon)}`, { permanent: true, direction: "top", offset: [0, -10], className: "lbl" })
      .addTo(S.resultLayer);
    setView(L.latLngBounds(loc.uncertainty_polygon).extend([rx.lat, rx.lon]), [60, 60]);
    banner("good", loc.area ? `Located · in ${areaName(loc.area)}` : "Located",
      `${fmtCoord(e.lat, e.lon)} · ≈ ${fmtDist(d.distance_m)} from receiver at ${e.bearing_deg.toFixed(0)}°`);
  } else if (loc.status === "ring") {
    const d = loc.distance;
    L.circle([rx.lat, rx.lon], { radius: d.max_m, color: "#338ced", weight: 1, fillOpacity: 0.08, dashArray: "3 3" }).addTo(S.resultLayer);
    L.circle([rx.lat, rx.lon], { radius: d.min_m, color: "#338ced", weight: 1, fill: false, dashArray: "3 3" }).addTo(S.resultLayer);
    L.circle([rx.lat, rx.lon], { radius: d.distance_m, color: "#338ced", weight: 2, fill: false })
      .bindTooltip(`≈ ${fmtDist(d.distance_m)} from receiver`, { sticky: true, className: "lbl" }).addTo(S.resultLayer);
    rxMarker();
    setView(L.latLng(rx.lat, rx.lon).toBounds(d.max_m * 2.2), [20, 20]);
    banner("info", "Direction unknown", loc.message);
  } else {
    if (rx) rxMarker();
    banner("info", "Not located", loc.message);
  }
}

/* ---------------- receiver dialog ---------------- */
async function openRxDialog() {
  const f = $("rxForm");
  const fillPorts = async () => {
    const { ports } = await call("gps_ports");
    $("gpsPort").innerHTML = ports.length
      ? ports.map((p) => `<option value="${esc(p.device)}">${esc(p.device)} — ${esc(p.description)}</option>`).join("")
      : `<option value="">No serial ports found</option>`;
    if (S.settings.gps && S.settings.gps.port) $("gpsPort").value = S.settings.gps.port;
  };
  await fillPorts();
  const g = S.receiver && S.receiver.gps;
  $("gpsState").textContent = g && g.connected ? (g.fix ? `Fix: ${fmtCoord(g.fix.lat, g.fix.lon)}` : "Connected, waiting for fix…")
    : (g && g.error ? "Error: " + g.error : "Not connected");
  const r = S.settings.receiver || {};
  f.elements.lat.value = r.lat ?? ""; f.elements.lon.value = r.lon ?? "";
  const wl = (S.receiver && S.receiver.windows) || {};
  $("winlocEnabled").checked = !!wl.enabled;
  renderWinlocState(wl);
  $("winlocEnabled").onchange = async (e) => {
    renderWinlocState(await call("winloc_enable", e.target.checked));
    pollReceiver();
  };
  $("winlocNowBtn").onclick = async () => {
    $("winlocState").textContent = "Asking Windows for a position…";
    $("winlocNowBtn").disabled = true;
    try {
      if (!$("winlocEnabled").checked) { $("winlocEnabled").checked = true; await call("winloc_enable", true); }
      renderWinlocState(await call("winloc_refresh"));
      pollReceiver();
    } finally { $("winlocNowBtn").disabled = false; }
  };
  f.elements.baud.value = (S.settings.gps && S.settings.gps.port && S.settings.gps.baud) || 115200;
  $("gpsRefreshBtn").onclick = fillPorts;
  $("gpsConnectBtn").onclick = async () => {
    const port = $("gpsPort").value;
    if (!port) return toast("Plug in the GPS module first.", true);
    const st = await call("gps_connect", port, num(f.elements.baud.value) || 115200);
    S.settings.gps = { port, baud: num(f.elements.baud.value) || 115200 };
    $("gpsState").textContent = st.connected ? "Connected, waiting for fix…" : "Could not connect";
  };
  if ((await dialogResult($("rxDialog"))) !== "ok") return;
  const lat = num(f.elements.lat.value), lon = num(f.elements.lon.value);
  S.settings = (await call("save_settings", { receiver: { lat, lon } })).settings;
  pollReceiver();
}

/* ---------------- spectrum chart (canvas) ---------------- */
const C = { padL: 58, padR: 16, padT: 16, padB: 38 };

function drawSpectrum() {
  const cv = $("spectrum"), wrap = $("chartWrap");
  if (!cv || $("tab-spectrum").hidden) return;
  const dpr = window.devicePixelRatio || 1;
  const W = wrap.clientWidth, H = wrap.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const sp = S.capture && S.capture.spectrum;
  if (!sp) { S.chart = null; return; }

  const xs = sp.freq_hz, ys = sp.maxhold_dbfs, fl = sp.floor_dbfs;
  const x0 = xs[0], x1 = xs[xs.length - 1];
  const yMin = Math.floor((Math.min(...fl) - 6) / 10) * 10;
  const yMax = Math.ceil((Math.max(...ys) + 4) / 10) * 10;
  const pw = W - C.padL - C.padR, ph = H - C.padT - C.padB;
  const X = (f) => C.padL + ((f - x0) / (x1 - x0)) * pw;
  const Y = (v) => C.padT + (1 - (v - yMin) / (yMax - yMin)) * ph;
  S.chart = { X, Y, x0, x1, pw, ph, yMin, yMax };

  // grid + axes (recessive)
  g.font = "11px Segoe UI"; g.fillStyle = "#8a96a8"; g.strokeStyle = "#223047"; g.lineWidth = 1;
  const yStep = (yMax - yMin) > 60 ? 20 : 10;
  for (let v = yMin; v <= yMax; v += yStep) {
    g.beginPath(); g.moveTo(C.padL, Y(v) + 0.5); g.lineTo(W - C.padR, Y(v) + 0.5); g.stroke();
    g.textAlign = "right"; g.textBaseline = "middle"; g.fillText(String(v), C.padL - 8, Y(v));
  }
  const span = x1 - x0, raw = span / 8, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  g.textAlign = "center"; g.textBaseline = "top";
  for (let f = Math.ceil(x0 / step) * step; f <= x1; f += step) {
    g.beginPath(); g.moveTo(X(f) + 0.5, C.padT); g.lineTo(X(f) + 0.5, H - C.padB); g.stroke();
    g.fillText((f / 1e6).toFixed(step < 1e4 ? 4 : 3), X(f), H - C.padB + 6);
  }
  g.save(); g.translate(14, C.padT + ph / 2); g.rotate(-Math.PI / 2); g.textAlign = "center";
  g.fillText("Level (dBFS)", 0, 0); g.restore();
  g.textAlign = "center"; g.fillText("Frequency (MHz)", C.padL + pw / 2, H - 16);

  // reference lines: noise floor and detection threshold
  const refLine = (vals, dash, label, below) => {
    g.setLineDash(dash); g.strokeStyle = "#8a96a8"; g.lineWidth = 1; g.beginPath();
    vals.forEach((v, i) => (i ? g.lineTo(X(xs[i]), Y(v)) : g.moveTo(X(xs[i]), Y(v)))); g.stroke(); g.setLineDash([]);
    g.fillStyle = "#a9b6c8"; g.textAlign = "right"; g.textBaseline = below ? "top" : "bottom";
    g.fillText(label, W - C.padR - 2, Y(vals[vals.length - 1]) + (below ? 4 : -3));
  };
  refLine(fl, [4, 4], "noise floor", true);
  refLine(fl.map((v) => v + sp.threshold_db), [1, 3], `detection threshold (+${sp.threshold_db} dB)`, false);

  // the series: max-hold level
  g.strokeStyle = "#338ced"; g.lineWidth = 2; g.lineJoin = "round"; g.beginPath();
  ys.forEach((v, i) => (i ? g.lineTo(X(xs[i]), Y(v)) : g.moveTo(X(xs[i]), Y(v)))); g.stroke();

  // peak markers (>= 8px, 2px surface ring); label only the selected one
  S.capture.peaks.forEach((p) => {
    const sel = p.id === S.selectedPeak, r = sel ? 6 : 4.5;
    g.beginPath(); g.arc(X(p.freq_hz), Y(p.peak_dbfs), r + 2, 0, 2 * Math.PI); g.fillStyle = "#141d2b"; g.fill();
    g.beginPath(); g.arc(X(p.freq_hz), Y(p.peak_dbfs), r, 0, 2 * Math.PI); g.fillStyle = sel ? "#e6ebf2" : "#338ced"; g.fill();
    if (sel) {
      g.fillStyle = "#e6ebf2"; g.textAlign = "center"; g.textBaseline = "bottom"; g.font = "600 12px Segoe UI";
      g.fillText(fmtMHz(p.freq_hz), X(p.freq_hz), Y(p.peak_dbfs) - 10); g.font = "11px Segoe UI";
    }
  });
  if (S.hoverX != null) drawHover(g, S.hoverX);
}

function nearestPeak(mx, my) {
  if (!S.chart || !S.capture) return null;
  let best = null, bd = 14;
  S.capture.peaks.forEach((p) => {
    const d = Math.hypot(S.chart.X(p.freq_hz) - mx, S.chart.Y(p.peak_dbfs) - my);
    if (d < bd) { bd = d; best = p; }
  });
  return best;
}

function drawHover(g, mx) {
  const c = S.chart; const H = $("chartWrap").clientHeight;
  g.strokeStyle = "#a9b6c8"; g.lineWidth = 1; g.beginPath();
  g.moveTo(mx + 0.5, C.padT); g.lineTo(mx + 0.5, H - C.padB); g.stroke();
}

(function wireChartHover() {
  const wrap = $("chartWrap"), tip = $("chartTip");
  wrap.addEventListener("mousemove", (e) => {
    if (!S.chart) return;
    const r = wrap.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const c = S.chart;
    if (mx < C.padL || mx > C.padL + c.pw) { S.hoverX = null; tip.hidden = true; drawSpectrum(); return; }
    S.hoverX = mx; drawSpectrum();
    const sp = S.capture.spectrum;
    const f = c.x0 + ((mx - C.padL) / c.pw) * (c.x1 - c.x0);
    let i = Math.round(((f - c.x0) / (c.x1 - c.x0)) * (sp.freq_hz.length - 1));
    i = Math.max(0, Math.min(sp.freq_hz.length - 1, i));
    const pk = nearestPeak(mx, my);
    wrap.style.cursor = pk ? "pointer" : "crosshair";
    tip.innerHTML = pk
      ? `<strong>${fmtMHz(pk.freq_hz)}</strong><br>${pk.power_dbfs.toFixed(1)} dBFS · SNR ${pk.snr_db.toFixed(1)} dB<br><span class="muted">click to analyse</span>`
      : `${fmtMHz(sp.freq_hz[i])}<br>level ${sp.maxhold_dbfs[i].toFixed(1)} dBFS<br><span class="muted">floor ${sp.floor_dbfs[i].toFixed(1)} dBFS</span>`;
    tip.hidden = false;
    const tx = mx + 14 + tip.offsetWidth > wrap.clientWidth ? mx - tip.offsetWidth - 14 : mx + 14;
    tip.style.left = tx + "px"; tip.style.top = Math.max(4, my - 20) + "px";
  });
  wrap.addEventListener("mouseleave", () => { S.hoverX = null; tip.hidden = true; drawSpectrum(); });
  wrap.addEventListener("click", (e) => {
    const r = wrap.getBoundingClientRect();
    const pk = nearestPeak(e.clientX - r.left, e.clientY - r.top);
    if (pk) selectPeak(pk.id);
  });
})();
