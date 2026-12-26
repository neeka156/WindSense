// WindSense analysis services panels: sensor residual alarms (ARR + CUSUM), icing warning,
// live trends, wind fusion, lost energy by cause, thermal twin and fleet drift.
// Reads window.WINDSENSE_ANALYSIS (analysis.js) and window.WINDSENSE_SERIES (series.js), both made by build_data.py,
// and follows the replay clock and selected turbine through window.WS (set up in index.html).
(function () {
  "use strict";
  const WS = window.WS, A = window.WINDSENSE_ANALYSIS, S = window.WINDSENSE_SERIES;
  const $ = (id) => document.getElementById(id);
  const PANELS = ["arrPanel", "icePanel", "trendPanel", "fusionPanel", "lossPanel", "healthPanel"];
  if (!WS || !A || !S) {
    for (const p of PANELS) if ($(p)) $(p).innerHTML = '<p class="empty">The analysis data could not be loaded. Check that analysis.js and series.js are next to index.html, then reload.</p>';
    return;
  }
  const esc = WS.esc, fmtInt = WS.fmtInt;
  const T0 = Date.parse(A.t0), SLOT = 600e3, HOUR = 3600e3;
  const STEP = S.step_h * HOUR;
  const C = ["#338ced", "#e76624", "#00a888", "#d28e05"]; // dataviz categorical slots 1-4 (dark), validated on the panel colour
  const INK = "#e3edf4";
  const fmtD = (ms) => new Date(ms).toISOString().slice(0, 10);
  const fmtDT = (ms) => new Date(ms).toISOString().slice(0, 16).replace("T", " ");
  const dayLabel = (ms) => new Date(ms).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  const pct = (v, d = 0) => (v == null ? "—" : (v * 100).toFixed(d) + "%");
  const num = (v, d = 1) => (v == null || !isFinite(v) ? "—" : v.toFixed(d));
  const MWh = (kwh) => (kwh / 1000).toLocaleString("en-GB", { maximumFractionDigits: kwh < 10000 ? 1 : 0 }) + " MWh";

  /* ------------------------------------------------------------ period lookups */
  function mkPer(flat) {
    flat = flat || [];
    const n = flat.length / 2, s = new Int32Array(n), e = new Int32Array(n);
    for (let i = 0; i < n; i++) { s[i] = flat[2 * i]; e[i] = flat[2 * i] + flat[2 * i + 1]; }
    return { s, e };
  }
  function lastStart(p, slot) {
    let lo = 0, hi = p.s.length - 1, k = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (p.s[m] <= slot) { k = m; lo = m + 1; } else hi = m - 1; }
    return k;
  }
  function activeAt(p, slot) { if (!p || !p.s.length) return false; const k = lastStart(p, slot); return k >= 0 && p.e[k] > slot; }
  function overlapping(p, a, b) { // periods overlapping [a, b) in slots
    const out = []; if (!p || !p.s.length) return out;
    let k = Math.max(0, lastStart(p, a));
    while (k > 0 && p.e[k - 1] > a) k--;
    for (; k < p.s.length && p.s[k] < b; k++) if (p.e[k] > a) out.push([p.s[k], p.e[k]]);
    return out;
  }
  const slotOf = (ms) => Math.floor((ms - T0) / SLOT);
  const msOf = (slot) => T0 + slot * SLOT;

  const RES = ["speed_ratio", "speed_dup", "pitch_ab", "pitch_ac", "pitch_bc", "power_elec", "current_12", "current_13", "wind_dup", "wind_nbr", "power_nbr"];
  const RES_INFO = {
    speed_ratio: ["Gear speed ratio", "generator speed vs rotor speed"],
    speed_dup: ["Speed sensors", "generator speed vs gearbox speed sensor"],
    pitch_ab: ["Pitch A–B", "blade A pitch angle vs blade B"],
    pitch_ac: ["Pitch A–C", "blade A pitch angle vs blade C"],
    pitch_bc: ["Pitch B–C", "blade B pitch angle vs blade C"],
    power_elec: ["Electrical power", "active power vs voltage × current"],
    current_12: ["Current L1–L2", "phase current L1 vs L2"],
    current_13: ["Current L1–L3", "phase current L1 vs L3"],
    wind_dup: ["Anemometers", "anemometer 1 vs anemometer 2"],
    wind_nbr: ["Wind vs neighbours", "wind speed vs other turbines"],
    power_nbr: ["Power vs neighbours", "power vs other turbines"],
  };
  const FAULT_NAMES = {
    pitch_A_stuck: "pitch angle sensor stuck",
    "gen_speed_x0.95": "generator speed sensor reading 5% low",
    "power_x1.10": "power transducer reading 10% high",
    "anemometer1_x0.90": "anemometer reading 10% low",
    "current_L1_x1.10": "phase current sensor reading 10% high",
  };
  const arrPer = {}, icePer = {}, iceEps = {}, stops = {};
  for (const [k, flat] of Object.entries(A.arr_periods)) { const [t, r] = k.split("|"); (arrPer[t] ||= {})[r] = mkPer(flat); }
  for (const [t, flat] of Object.entries(A.icing_alarms)) icePer[t] = mkPer(flat);
  for (const e of A.icing_episodes) (iceEps[e.t] ||= []).push({ s: Date.parse(e.s), e: Date.parse(e.e), m: e.m });
  for (const [t, flat] of Object.entries(A.stops)) { const a = []; for (let i = 0; i < flat.length; i += 3) a.push([flat[i], flat[i] + flat[i + 1], flat[i + 2]]); stops[t] = a; }
  const arrAlarming = (t, slot) => RES.filter((r) => activeAt((arrPer[t] || {})[r], slot));
  const iceWarn = (t, slot) => activeAt(icePer[t], slot);
  const iceLogged = (t, ms) => (iceEps[t] || []).find((e) => e.s <= ms && e.e > ms);

  /* ------------------------------------------------------------ series decoding */
  const canInflate = typeof DecompressionStream === "function";
  async function inflate(b64) {
    const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const buf = await new Response(new Blob([bin]).stream().pipeThrough(new DecompressionStream("deflate"))).arrayBuffer();
    return new Uint8Array(buf);
  }
  function unpack(u8, n, channels) {
    const out = {}; let k = 0;
    for (const [name, [lo, step]] of Object.entries(channels)) {
      const a = new Float32Array(n);
      for (let i = 0; i < n; i++) { const q = u8[k * n + i]; a[i] = q === 255 ? NaN : lo + q * step; }
      out[name] = a; k++;
    }
    return out;
  }
  const seriesCache = {}; let weather = null;
  function loadSeries(t) {
    if (!canInflate) return Promise.reject(new Error("no DecompressionStream"));
    return (seriesCache[t] ||= inflate(S.turbines[t]).then((u8) => unpack(u8, S.n, S.channels)));
  }
  function loadWeather() {
    if (!canInflate) return Promise.reject(new Error("no DecompressionStream"));
    return (weather ||= inflate(S.weather.data).then((u8) => unpack(u8, S.weather.n, S.weather.channels)));
  }

  /* ------------------------------------------------------------ SVG charts (dataviz: 2px lines, recessive grid, crosshair + tooltip) */
  function niceTicks(lo, hi, n) {
    const span = hi - lo || 1, raw = span / (n || 4), mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const st = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw);
    const a = Math.floor(lo / st) * st, b = Math.ceil(hi / st) * st, out = [];
    for (let v = a; v <= b + st * 1e-6; v += st) out.push(+v.toFixed(10));
    return out;
  }
  const groups = {};
  function chart(host, o) {
    const W = Math.max(260, host.clientWidth || 600), H = o.h || 120, L = 44, R = o.labels ? 104 : 12, T = 8, B = 20;
    const pw = W - L - R, ph = H - T - B, n = o.xs.length;
    const x0 = o.xs[0], x1 = o.xs[n - 1];
    const X = (ms) => L + ((ms - x0) / (x1 - x0)) * pw;
    let lo = Infinity, hi = -Infinity;
    if (o.stack) { lo = 0; hi = 1; } else for (const s of o.series) for (const v of s.vals) if (v === v) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (!isFinite(lo)) { host.innerHTML = `<div class="nodata" style="height:${H}px">${o.empty || "No data in this window"}</div>`; return; }
    if (o.zero) lo = Math.min(lo, 0);
    if (o.ref != null) { lo = Math.min(lo, o.ref); hi = Math.max(hi, o.ref); }
    if (hi - lo < (o.minSpan || 1)) { const m = (hi + lo) / 2; lo = m - (o.minSpan || 1) / 2; hi = m + (o.minSpan || 1) / 2; }
    const ticks = niceTicks(lo, hi, 3); lo = ticks[0]; hi = ticks[ticks.length - 1];
    const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * ph;
    let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true">`;
    for (const sh of o.shade || []) {
      const a = Math.max(X(sh[0]), L), b = Math.min(X(sh[1]), L + pw);
      if (b > a) s += `<rect class="sh ${sh[2]}" x="${a.toFixed(1)}" y="${T}" width="${(b - a).toFixed(1)}" height="${ph}"/>`;
    }
    for (const t of ticks) s += `<line class="gl" x1="${L}" x2="${L + pw}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}"/><text class="yt" x="${L - 6}" y="${(Y(t) + 3.5).toFixed(1)}" text-anchor="end">${o.stack ? Math.round(t * 100) + "%" : +t.toFixed(2)}</text>`;
    if (o.ref != null) s += `<line class="ref" x1="${L}" x2="${L + pw}" y1="${Y(o.ref)}" y2="${Y(o.ref)}"/>`;
    const dayMs = 86400e3, pxPerDay = (dayMs / (x1 - x0)) * pw, every = pxPerDay > 70 ? 1 : pxPerDay > 34 ? 2 : 7;
    for (let d = Math.ceil(x0 / dayMs) * dayMs; d <= x1; d += dayMs) {
      const k = Math.round(d / dayMs); if (k % every) continue;
      s += `<line class="xt" x1="${X(d).toFixed(1)}" x2="${X(d).toFixed(1)}" y1="${T + ph}" y2="${T + ph + 4}"/><text class="xl" x="${X(d).toFixed(1)}" y="${H - 4}" text-anchor="middle">${dayLabel(d)}</text>`;
    }
    s += `<line class="base" x1="${L}" x2="${L + pw}" y1="${T + ph}" y2="${T + ph}"/>`;
    if (o.stack) {
      const cum = new Float64Array(n);
      o.series.forEach((sr) => {
        let top = "", bot = "", started = false;
        const segs = [];
        let cur = [];
        for (let i = 0; i < n; i++) {
          const v = sr.vals[i];
          if (v === v) cur.push([i, cum[i], cum[i] + v]); else if (cur.length) { segs.push(cur); cur = []; }
        }
        if (cur.length) segs.push(cur);
        for (const sg of segs) {
          top = sg.map(([i, , b]) => `${X(o.xs[i]).toFixed(1)},${Y(Math.min(1, b)).toFixed(1)}`).join(" L");
          bot = sg.slice().reverse().map(([i, a]) => `${X(o.xs[i]).toFixed(1)},${Y(Math.min(1, a)).toFixed(1)}`).join(" L");
          s += `<path class="area" d="M${top} L${bot} Z" fill="${sr.color}"/>`;
          started = true;
        }
        for (let i = 0; i < n; i++) if (sr.vals[i] === sr.vals[i]) cum[i] += sr.vals[i];
        return started;
      });
    } else {
      for (const sr of o.series) {
        let d = "", pen = false;
        for (let i = 0; i < n; i++) {
          const v = sr.vals[i];
          if (v === v) { d += (pen ? "L" : "M") + X(o.xs[i]).toFixed(1) + "," + Y(v).toFixed(1); pen = true; } else pen = false;
        }
        s += `<path class="ln" d="${d}" stroke="${sr.color}" stroke-width="${sr.width || 2}"${sr.dash ? ` stroke-dasharray="${sr.dash}"` : ""}/>`;
      }
    }
    if (o.now != null && o.now >= x0 && o.now <= x1) s += `<line class="nowl" x1="${X(o.now).toFixed(1)}" x2="${X(o.now).toFixed(1)}" y1="${T - 2}" y2="${T + ph}"/>`;
    if (o.labels) { // direct labels at the right end, nudged apart
      const lab = o.series.map((sr) => {
        let i = n - 1; while (i >= 0 && !(sr.vals[i] === sr.vals[i])) i--;
        return i < 0 ? null : { y: o.stack ? null : Y(sr.vals[i]), sr };
      }).filter((l) => l && l.y != null).sort((a, b) => a.y - b.y);
      for (let i = 1; i < lab.length; i++) if (lab[i].y - lab[i - 1].y < 12) lab[i].y = lab[i - 1].y + 12;
      for (const l of lab) s += `<rect x="${L + pw + 6}" y="${(l.y - 4).toFixed(1)}" width="8" height="${l.sr.width > 2 ? 3 : 2}" fill="${l.sr.color}"/><text class="dl" x="${L + pw + 18}" y="${(l.y + 3.5).toFixed(1)}">${esc(l.sr.name)}</text>`;
    }
    s += `<line class="xh" x1="0" x2="0" y1="${T}" y2="${T + ph}" style="display:none"/><g class="dots"></g><rect class="hit" x="${L}" y="${T}" width="${pw}" height="${ph}" fill="transparent"/></svg><div class="ctip"></div>`;
    host.innerHTML = s;
    const svg = host.querySelector("svg"), xh = svg.querySelector(".xh"), dots = svg.querySelector(".dots"), tip = host.querySelector(".ctip");
    const api = {
      show(i) {
        if (i == null || i < 0 || i >= n) { xh.style.display = "none"; dots.innerHTML = ""; tip.classList.remove("show"); return; }
        const xx = X(o.xs[i]);
        xh.setAttribute("x1", xx); xh.setAttribute("x2", xx); xh.style.display = "";
        let cum = 0, dd = "", rows = "";
        for (const sr of o.series) {
          const v = sr.vals[i];
          if (o.stack) { if (v === v) cum += v; }
          else if (v === v) dd += `<circle cx="${xx.toFixed(1)}" cy="${Y(v).toFixed(1)}" r="4" fill="${sr.color}" stroke="var(--panel)" stroke-width="2"/>`;
          rows += `<div><i style="background:${sr.color}"></i>${esc(sr.name)}<b>${v === v ? (o.stack ? Math.round(v * 100) + "%" : (o.fmt || ((x) => x.toFixed(1)))(v)) : "—"}</b></div>`;
        }
        dots.innerHTML = dd;
        tip.innerHTML = `<div class="tt">${fmtDT(o.xs[i])} UTC</div>${rows}`;
        tip.style.left = Math.min(W - 190, Math.max(0, xx + 10)) + "px";
        tip.classList.add("show");
      },
    };
    const g = (groups[o.group || host.id] ||= new Set());
    for (const c of [...g]) if (!document.body.contains(c.host)) g.delete(c);
    g.add({ host, api });
    const hit = svg.querySelector(".hit");
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect(), mx = ev.clientX - r.left;
      const i = Math.round(((mx - L) / pw) * (n - 1));
      for (const c of g) if (c.host === host) c.api.show(i); else c.api.show(i, true);
      for (const c of g) if (c.host !== host) c.host.querySelector(".ctip")?.classList.remove("show");
    });
    hit.addEventListener("mouseleave", () => { for (const c of g) c.api.show(null); });
  }

  /* ------------------------------------------------------------ skeletons */
  const src = (t) => `<p class="src" hidden><b>Source:</b> ${t}</p>`; // moved into the panel's (i) button below
  $("arrPanel").innerHTML = `
    <div class="phead"><h2>Sensor fault alarms · analytical redundancy + CUSUM</h2><span id="arrBadge" class="pill sm"></span></div>
    <div class="minis">
      <div class="mini"><b id="arrHead1">—</b><span id="arrHead1l"></span></div>
      <div class="mini"><b id="arrHead2">—</b><span>median lead before the controller logged it</span></div>
      <div class="mini"><b id="arrFpr">—</b><span id="arrFprL"></span></div>
    </div>
    <div class="resgrid" id="arrRes"></div>
    <div class="pointer" id="arrPoint"></div>
    <h3 class="h3" id="arrEvT">Logged sensor events</h3>
    <div class="evlist" id="arrEv"></div>
    ${src("results_arr/alarm_periods.csv, real_event_validation.csv, false_positive_rate.csv, signature_matrix.csv (arr_scada.py). 11 residuals fitted on 2019, tested on 2020 to June 2021; alarms in 2019 are in sample.")}`;
  $("icePanel").innerHTML = `
    <div class="phead"><h2>Icing warning · SCADA + weather</h2><span id="iceBadge" class="pill sm"></span></div>
    <div class="facts3" id="iceWx"></div>
    <h3 class="h3">Air temperature around the replay time (ERA5, °C)</h3>
    <div class="chartbox" id="iceChart"></div>
    <div class="keys small"><span class="key"><span class="swb icew"></span>Model warning</span><span class="key"><span class="swb icel"></span>Icing logged by the controller</span><span class="key"><span class="swl ref"></span>0 °C</span></div>
    <div class="minis" id="iceModel"></div>
    <div class="doubt" id="iceDoubt"></div>
    ${src("results_icing/icing_alarm_periods.csv, icing_episodes.csv, model_comparison.csv, weather_raw.json (icing_detection.py; weather is Open-Meteo ERA5, hourly). The fused model was trained on Nov 2020 to Jan 2021, so warnings there are in sample; earlier winters have no icing logs to check against.")}`;
  $("trendPanel").innerHTML = `
    <div class="phead"><h2><span id="trTitle">Live trends</span></h2>
      <div class="seg" role="group" aria-label="Trend window" id="trWin">
        <button type="button" data-h="24">±24 h</button><button type="button" data-h="48" aria-pressed="true">±48 h</button><button type="button" data-h="168">±7 days</button>
      </div></div>
    <h3 class="h3">Power and setpoint, kW</h3><div class="chartbox" id="trPower"></div>
    <h3 class="h3">Wind speed, m/s</h3><div class="chartbox" id="trWind"></div>
    <h3 class="h3">Temperatures, °C</h3><div class="chartbox" id="trTemp"></div>
    <div class="keys small"><span class="key"><span class="swb stop"></span>Stopped (logged or unlogged)</span><span class="key"><span class="swb curt"></span>Curtailed</span><span class="key"><span class="swl now"></span>Replay time</span></div>
    ${src("10-minute SCADA from the pipeline cache (results_all/cache, scada_pipeline.py), averaged to 2 hours; stops and curtailment from results_all/events.csv. Generator temperature is the stator winding.")}`;
  $("fusionPanel").innerHTML = `
    <div class="phead"><h2>Wind fusion · trust in each source</h2><span class="sub" id="fuNote"></span></div>
    <h3 class="h3">Wind speed from each source and the fused estimate, m/s</h3><div class="chartbox" id="fuWind"></div>
    <h3 class="h3">Trust weight of each source</h3><div class="chartbox" id="fuTrust"></div>
    <div class="ftable" id="fuTable"></div>
    <h3 class="h3" id="fuEpT">Logged anemometer and icing events</h3>
    <div class="evlist" id="fuEp"></div>
    ${src("results_fusion/fusion_series_2h.csv.gz, typical_trust_weights.csv, source_noise_sd.csv, logged_episodes.csv (wind_fusion.py, adaptive Kalman filter). Calibrated on 2019, shown for its test period, 2020 to June 2021.")}`;
  $("lossPanel").innerHTML = `
    <div class="phead"><h2><span id="lossTitle">Lost energy by cause</span></h2>
      <div class="seg" role="group" aria-label="Loss scope" id="lossScope"><button type="button" data-s="t" aria-pressed="true">Turbine</button><button type="button" data-s="farm">Farm</button></div></div>
    <div class="lossrows" id="lossRows"></div>
    <div class="note2" id="lossWeather"></div>
    <div class="flag" id="lossFlag"></div>
    ${src("results_all/lost_energy_by_cause.csv and events.csv (scada_pipeline.py). Every 10-minute interval gets one cause from the log and SCADA; whole period, Jan 2019 to Jun 2021.")}`;
  $("healthPanel").innerHTML = `
    <div class="phead"><h2><span id="hlTitle">Thermal twin and fleet drift</span></h2><span class="sub" id="hlSub"></span></div>
    <h3 class="h3">Thermal twin alarms</h3>
    <div class="evlist" id="twinList"></div>
    <h3 class="h3">Fleet drift trends (q &lt; 0.05)</h3>
    <div class="evlist" id="driftList"></div>
    <div class="note2" id="driftFleet"></div>
    ${src("results_all_twin/twin_alarms.csv (thermal_twin.py: Kalman twin and plain model per bearing and stator); results_all/fleet_drift.csv (scada_pipeline.py: weekly indicators against the fleet, Kendall trend test, q = false discovery rate).")}`;

  // each panel's source note becomes an (i) button beside its title
  for (const id of PANELS) {
    const p = $(id), note = p.querySelector(".src"), h2 = p.querySelector(".phead h2");
    if (!note || !h2) continue;
    const name = h2.textContent.split("·")[0].trim().toLowerCase();
    h2.insertAdjacentHTML("beforeend", ` <span class="info"><button type="button" class="info-btn" aria-label="Data source for ${esc(name)}" aria-expanded="false">i</button><span class="info-pop" role="tooltip">${note.innerHTML}</span></span>`);
    note.remove();
  }

  /* ------------------------------------------------------------ static summaries */
  const H = A.arr_headline;
  $("arrHead1").textContent = `${H.detected} / ${H.with_data}`;
  $("arrHead1l").textContent = `"${H.message}" warnings flagged (fleet, with residual data)`;
  $("arrHead2").textContent = num(H.median_lead_h) + " h";
  const fprAll = Object.values(A.arr_fpr).map((f) => f.any).sort((a, b) => a - b);
  const fprMed = fprAll.length % 2 ? fprAll[(fprAll.length - 1) / 2] : (fprAll[fprAll.length / 2 - 1] + fprAll[fprAll.length / 2]) / 2;

  const M = Object.fromEntries(A.icing_models.map((m) => [m.model, m]));
  const fz = M["SCADA + weather fusion"], so = M["SCADA only"];
  $("iceModel").innerHTML = `
    <div class="mini"><b>${Math.round(fz.episode_recall * fz.episodes)} / ${fz.episodes}</b><span>test episodes (Feb–Apr 2021) warned of by the fused model</span></div>
    <div class="mini"><b>${num(fz.median_warning_h)} h</b><span>median warning before the log</span></div>
    <div class="mini"><b>${num(fz.false_alarms_per_turbine_week)}</b><span>false alarms per turbine week (SCADA only: ${Math.round(so.episode_recall * so.episodes)} / ${so.episodes}, ${num(so.false_alarms_per_turbine_week)})</span></div>`;
  const IL = A.icing_labels;
  const tb = Object.entries(IL.test_by_turbine).map(([t, n]) => `T${t}: ${n}`).join(", ");
  $("iceDoubt").innerHTML = `<b>The icing labels are doubtful.</b> No icing was logged in 2019 or 2020; the ${IL.train_episodes} training episodes fall on ${IL.train_days} days, and the ${IL.test_episodes} test episodes are ${tb}. The test mostly measures one turbine's recurring icing logs (results_icing/icing_report.md).`;

  const WSPL = A.weather_split, CD = A.curtail_dec2020;
  $("lossWeather").innerHTML = `Weather stops, farm: ${MWh(WSPL.maxwind_msg_kwh)} in stops logged as "Max. wind speed" and ${MWh(WSPL.icing_msg_kwh)} in stops with an icing message, of ${MWh(WSPL.total_kwh)} (events.csv, which merges intervals into events, so its total differs slightly from the bar).`;
  const msgs = Object.entries(CD.messages).slice(0, 3).map(([m, n]) => `"${esc(m)}" (${n})`).join(", ");
  $("lossFlag").innerHTML = `<div><span class="flagic" aria-hidden="true"></span><b>Mostly unlogged curtailment, ${dayLabel(Date.parse(CD.start))} to ${dayLabel(Date.parse(CD.end))} 2020.</b>
      All ${CD.turbines} turbines had their setpoint held low: ${MWh(CD.kwh)} lost. ${CD.events - CD.events_with_message} of ${CD.events} loss intervals carry no log message at all (${MWh(CD.kwh_no_message)}); the rest carry ${msgs}.</div>
      <button type="button" class="btn sm" id="lossJump">Jump to 4 Dec 2020</button>`;
  $("lossJump").addEventListener("click", () => { WS.setPlaying(false); WS.seek(Date.UTC(2020, 11, 4, 12)); document.getElementById("trendPanel").scrollIntoView({ behavior: "smooth", block: "start" }); });

  const DR = { power_ratio: "Power ratio (power vs own power curve)", pitch_motor_current_spread: "Pitch motor current spread between blades", wind_sensor_gap: "Gap between the two anemometers",
    gear_ratio: "Gear ratio (generator vs rotor speed)", gen_bearing_delta: "Generator bearing temperature difference", current_imbalance: "Phase current imbalance",
    tower_y_std: "Tower acceleration Y, standard deviation", tower_x_std: "Tower acceleration X, standard deviation", voltage_imbalance: "Phase voltage imbalance",
    drive_acc: "Drive train acceleration", pitch_spread: "Pitch angle spread", yaw_error_abs: "Yaw error" };
  const top2 = A.drift.slice().sort((a, b) => Math.abs(b.change) - Math.abs(a.change)).slice(0, 2);
  $("driftFleet").innerHTML = `Fleet wide: ${A.drift.length} significant trends. Largest: ${top2.map((d) => `T${d.t} ${DR[d.ind] ? DR[d.ind].split(" (")[0].toLowerCase() : d.ind} ${d.change < 0 ? "falling" : "rising"} (${d.change > 0 ? "+" : ""}${num(d.change)} noise units)`).join("; ")}.`;
  const NODE = { gearbox_bearing_front: "Gearbox bearing, front", gearbox_bearing_rear: "Gearbox bearing, rear", gen_bearing_front: "Generator bearing, front", gen_bearing_rear: "Generator bearing, rear", stator: "Generator stator" };
  const METHOD = { ekf: "Kalman twin", plain: "plain model" };

  /* ------------------------------------------------------------ interactions */
  let winH = 48, lossScope = "t";
  $("trWin").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    winH = Number(b.dataset.h);
    $("trWin").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    update(true);
  });
  $("lossScope").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    lossScope = b.dataset.s;
    $("lossScope").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    renderLoss(WS.sel());
  });
  for (const id of ["arrEv", "fuEp", "twinList"]) $(id).addEventListener("click", (e) => {
    const b = e.target.closest("[data-seek]"); if (!b) return;
    WS.setPlaying(false); WS.seek(Number(b.dataset.seek));
  });

  /* ------------------------------------------------------------ timeline lanes */
  WS.addLane("Sensor alarm (ARR)", (g, x, y, h, w, a, b) => {
    const t = WS.sel(), per = arrPer[t] || {};
    g.fillStyle = "#fbb315";
    for (const r of RES) for (const [s, e] of overlapping(per[r], slotOf(a), slotOf(b) + 1)) {
      const xa = x(msOf(s)), xb = x(msOf(e)); g.fillRect(xa, y, Math.max(1, xb - xa), h);
    }
  });
  WS.addLane("Icing: warning / logged", (g, x, y, h, w, a, b) => {
    const t = WS.sel();
    g.fillStyle = "rgba(251,179,21,.45)";
    for (const [s, e] of overlapping(icePer[t], slotOf(a), slotOf(b) + 1)) { const xa = x(msOf(s)); g.fillRect(xa, y + 2, Math.max(1, x(msOf(e)) - xa), h - 4); }
    g.fillStyle = "#fbb315";
    for (const ep of iceEps[t] || []) { const xa = x(ep.s); g.fillRect(xa - 1, y - 1, Math.max(3, x(ep.e) - xa), h + 2); }
  });

  /* ------------------------------------------------------------ panel renderers */
  function badge(id, kind, text) {
    const el = $(id); el.className = "pill sm " + kind;
    el.innerHTML = `<span class="ico ${kind === "warn" ? "warn" : kind === "fault" ? "fault" : ""}"></span>${esc(text)}`;
  }

  function scrollToNow(list) { // keep the first event after the replay time in view
    const f = list.querySelector(".evrow.future");
    list.scrollTop = f ? Math.max(0, f.offsetTop - list.offsetTop - 70) : list.scrollHeight;
  }
  function renderArr(t, slot, nowMs) {
    const on = arrAlarming(t, slot), F = A.arr_fpr[t] || {};
    badge("arrBadge", on.length ? "warn" : "", on.length ? `${on.length} residual${on.length > 1 ? "s" : ""} alarming` : "No residual alarming");
    $("arrFpr").textContent = pct(F.any, 1);
    $("arrFprL").textContent = `of healthy 2020–21 time with any residual alarming on T${t} (fleet median ${pct(fprMed, 1)})`;
    $("arrRes").innerHTML = RES.map((r) => {
      const a = on.includes(r), [nm, what] = RES_INFO[r];
      return `<div class="res ${a ? "on" : ""}" title="${nm}: ${what}"><span class="ico ${a ? "warn" : "idle"}"></span><div><b>${nm}</b></div><span class="rs">${a ? "Alarm" : "Quiet"}<small>FPR ${pct(F[r], 1)}</small></span></div>`;
    }).join("");
    let pt;
    if (!on.length) pt = `No residual is alarming at ${fmtDT(nowMs)}, so no sensor is suspected.`;
    else {
      const v = RES.map((r) => (on.includes(r) ? 1 : 0)), nv = Math.sqrt(on.length);
      let best = null;
      for (const [f, row] of Object.entries(A.arr_signature)) {
        const w = RES.map((r) => row[r] || 0), nw = Math.sqrt(w.reduce((a, b) => a + b * b, 0));
        const cos = w.reduce((a, b, i) => a + b * v[i], 0) / (nv * nw || 1);
        if (!best || cos > best.cos) best = { f, cos };
      }
      const names = on.map((r) => RES_INFO[r][0]).join(", ");
      // isolation by structure: two alarming pitch residuals share one blade, which is the suspect
      const pr = on.filter((r) => r.startsWith("pitch_")).map((r) => r.slice(6).toUpperCase());
      const blade = pr.length === 2 ? [...pr[0]].find((c) => pr[1].includes(c)) : null;
      const bladeTxt = blade ? ` Both alarming pitch residuals involve blade ${blade}, so blade ${blade}'s pitch sensor is the suspect.` : "";
      pt = best.cos >= 0.5
        ? `<b>Points to: ${esc(FAULT_NAMES[best.f] || best.f)}.</b> Alarming: ${esc(names)}. The pattern matches that injected fault's signature (similarity ${best.cos.toFixed(2)}).${bladeTxt}`
        : `Alarming: ${esc(names)}. The pattern does not match any tested sensor fault well (best: ${esc(FAULT_NAMES[best.f] || best.f)}, similarity ${best.cos.toFixed(2)}).${bladeTxt}`;
    }
    $("arrPoint").innerHTML = pt;
    const evs = A.arr_events.filter((e) => e.t === t).sort((a, b) => (a.s < b.s ? -1 : 1));
    $("arrEvT").textContent = `Logged sensor events on T${t}, 2020–21 (${evs.length})`;
    $("arrEv").innerHTML = evs.length ? evs.map((e) => {
      const ms = Date.parse(e.s), future = ms > nowMs;
      const res = e.cov <= 0.3 ? `<span class="tag na">too little data</span>` : e.det ? `<span class="tag ok">flagged ${num(e.lead)} h before</span>` : `<span class="tag no">not flagged</span>`;
      return `<button type="button" class="evrow ${future ? "future" : ""}" data-seek="${ms - 30 * 60e3}"><span class="d">${fmtD(ms)}</span><span class="m">${esc(e.m)}<small>${esc(e.st)} · ${e.g.replace("_", " ")} · residual data ${pct(e.cov)}</small></span>${res}</button>`;
    }).join("") : `<p class="empty">No anemometer, pitch measurement or speed sensor events logged for T${t} in 2020–21.</p>`;
    scrollToNow($("arrEv"));
  }

  function renderIce(t, nowMs, wx) {
    const slot = slotOf(nowMs), logged = iceLogged(t, nowMs), warn = iceWarn(t, slot);
    badge("iceBadge", logged || warn ? "warn" : "", logged ? "Icing logged by controller" : warn ? "Icing warning on" : "No icing warning");
    let temp = NaN, rh = NaN, wind = NaN;
    if (wx) { const i = Math.floor((nowMs - T0) / HOUR); temp = wx.temperature_2m[i]; rh = wx.relative_humidity_2m[i]; wind = wx.wind_speed_100m[i]; }
    const nTurb = Object.keys(A.loss_by_cause).filter((x) => iceWarn(x, slot)).length;
    $("iceWx").innerHTML = `
      <div class="fact"><span class="l">Air temperature</span><span class="v">${num(temp)} °C</span>${temp < 1 ? '<span class="chip">below 1 °C</span>' : ""}</div>
      <div class="fact"><span class="l">Relative humidity</span><span class="v">${num(rh, 0)} %</span></div>
      <div class="fact"><span class="l">Wind at 100 m</span><span class="v">${num(wind)} m/s</span></div>
      <div class="fact wide"><span class="l">Turbines with a model warning now</span><span class="v">${nTurb} of ${Object.keys(A.loss_by_cause).length}</span></div>`;
  }

  function windowIdx(nowMs) {
    const c = Math.round((nowMs - T0) / STEP), half = Math.round((winH * HOUR) / STEP);
    const i0 = Math.max(0, c - half), i1 = Math.min(S.n - 1, c + half), xs = [];
    for (let i = i0; i <= i1; i++) xs.push(T0 + i * STEP);
    return { i0, i1, xs };
  }
  function shadeFor(t, a, b) {
    const out = [];
    for (const [s, e, c] of stops[t] || []) {
      const sm = msOf(s), em = msOf(e);
      if (em < a || sm > b) continue;
      out.push([sm, em, c >= 8 ? "curt" : "stop"]);
    }
    return out;
  }

  function renderTrends(t, nowMs, ser) {
    $("trTitle").textContent = `Live trends · T${t}`;
    const { i0, i1, xs } = windowIdx(nowMs), sl = (a) => Array.from(a.subarray(i0, i1 + 1));
    const shade = shadeFor(t, xs[0], xs[xs.length - 1]);
    const common = { xs, now: nowMs, shade, group: "trend", h: 118 };
    chart($("trPower"), { ...common, zero: true, labels: true, fmt: (v) => Math.round(v) + " kW",
      series: [{ name: "Power", color: C[0], vals: sl(ser.power) }, { name: "Setpoint", color: INK, vals: sl(ser.setpoint), dash: "4 3", width: 1.5 }] });
    chart($("trWind"), { ...common, zero: true, labels: true, fmt: (v) => v.toFixed(1) + " m/s", series: [{ name: "Wind", color: C[0], vals: sl(ser.wind) }] });
    chart($("trTemp"), { ...common, labels: true, h: 140, fmt: (v) => v.toFixed(0) + " °C", series: [
      { name: "Gear oil", color: C[0], vals: sl(ser.t_gear_oil) }, { name: "Generator", color: C[1], vals: sl(ser.t_stator) },
      { name: "Transformer", color: C[2], vals: sl(ser.t_transformer) }, { name: "Nacelle", color: C[3], vals: sl(ser.t_nacelle) }] });
  }

  function renderIceChart(t, nowMs, wx) {
    const c = Math.floor((nowMs - T0) / HOUR), half = winH, i0 = Math.max(0, c - half), i1 = Math.min(S.weather.n - 1, c + half), xs = [];
    for (let i = i0; i <= i1; i++) xs.push(T0 + i * HOUR);
    const shade = [];
    for (const [s, e] of overlapping(icePer[t], slotOf(xs[0]), slotOf(xs[xs.length - 1]) + 1)) shade.push([msOf(s), msOf(e), "icew"]);
    for (const ep of iceEps[t] || []) if (ep.e >= xs[0] && ep.s <= xs[xs.length - 1]) shade.push([ep.s, ep.e, "icel"]);
    chart($("iceChart"), { xs, now: nowMs, shade, ref: 0, h: 104, group: "ice", fmt: (v) => v.toFixed(1) + " °C",
      series: [{ name: "Air temperature", color: C[0], vals: Array.from(wx.temperature_2m.subarray(i0, i1 + 1)) }] });
  }

  const SRC = [["anem1", "Anemometer 1"], ["anem2", "Anemometer 2"], ["neighbour", "Neighbours"], ["virtual", "Power curve inverse"]];
  const SHORT = { anem1: "Anem. 1", anem2: "Anem. 2", neighbour: "Neighbours", virtual: "Power curve" };
  function renderFusion(t, nowMs, ser) {
    const before = nowMs < Date.UTC(2020, 0, 1);
    $("fuNote").textContent = before ? "Shown from 2020 (test period)" : `T${t}`;
    const { i0, i1, xs } = windowIdx(nowMs), sl = (a) => Array.from(a.subarray(i0, i1 + 1));
    const shade = shadeFor(t, xs[0], xs[xs.length - 1]);
    const empty = before ? "Fusion is shown for 2020 to June 2021, its test period. Move the replay into 2020 or later." : "No fused estimate in this window";
    chart($("fuWind"), { xs, now: nowMs, shade, group: "trend", h: 130, labels: true, zero: true, empty, fmt: (v) => v.toFixed(1) + " m/s",
      series: [...SRC.map(([k, nm], j) => ({ name: SHORT[k], color: C[j], vals: sl(ser[k]), width: 1.5 })), { name: "Fused", color: INK, vals: sl(ser.fused), width: 2.5 }] });
    chart($("fuTrust"), { xs, now: nowMs, group: "trend", h: 104, stack: true, labels: false, empty,
      series: SRC.map(([k, nm], j) => ({ name: nm, color: C[j], vals: sl(ser["w_" + k]) })) });
    const i = Math.round((nowMs - T0) / STEP), tw = A.fusion_weights[t] || {}, sd = A.fusion_noise[t] || {};
    $("fuTable").innerHTML = `<table class="tbl"><thead><tr><th>Source</th><th>Wind now</th><th>Trust now</th><th>Typical trust</th><th>Noise sd</th></tr></thead><tbody>${SRC.map(([k, nm], j) => {
      const w = ser["w_" + k][i], typ = tw[k], v = ser[k][i], low = w === w && v === v && typ && w < typ / 3; // only a source that reads a value can lose trust
      return `<tr class="${low ? "lowtrust" : ""}"><td><i class="sw" style="background:${C[j]}"></i>${nm}</td><td>${num(ser[k][i])} m/s</td><td><b>${w === w ? Math.round(w * 100) + "%" : "—"}</b>${low ? ' <span class="tag no">trust cut</span>' : ""}</td><td>${typ != null ? Math.round(typ * 100) + "%" : "—"}</td><td>${num(sd[k], 2)} m/s</td></tr>`;
    }).join("")}<tr><td><i class="sw" style="background:${INK}"></i>Fused</td><td><b>${num(ser.fused[i])} m/s</b></td><td colspan="3" class="muted">2-hour means; trust sums to about 100%</td></tr></tbody></table>`;
    const eps = A.fusion_episodes.filter((e) => e.t === t).sort((a, b) => (a.s < b.s ? -1 : 1));
    $("fuEpT").textContent = `Logged anemometer and icing events on T${t} (${eps.length}), mean trust 2 h before to 10 h after`;
    $("fuEp").innerHTML = eps.length ? eps.map((e) => {
      const ms = Date.parse(e.s);
      return `<button type="button" class="evrow ${ms > nowMs ? "future" : ""}" data-seek="${ms + 2 * HOUR}"><span class="d">${fmtD(ms)}</span><span class="m">${esc(e.m)}</span><span class="wbar" title="Mean trust: anemometer 1 ${Math.round(e.w[0] * 100)}%, anemometer 2 ${Math.round(e.w[1] * 100)}%, neighbours ${Math.round(e.w[2] * 100)}%, power curve inverse ${Math.round(e.w[3] * 100)}%">${e.w.map((w, j) => `<i style="width:${Math.max(0, w * 100)}%;background:${C[j]}"></i>`).join("")}</span></button>`;
    }).join("") : `<p class="empty">No logged anemometer or icing events for T${t} in 2020–21.</p>`;
    scrollToNow($("fuEp"));
  }

  const LOSS_NAMES = { stop_weather: "Weather stops (high wind, icing)", stop_fault: "Fault stops", curtailed_farmwide: "Farm-wide curtailment", stop_maintenance: "Maintenance stops",
    restart_ramp: "Restart ramps", stop_routine: "Routine stops (tests)", underperf_unknown: "Underperformance, cause unknown", stop_grid: "Grid stops", curtailed: "Curtailment, one turbine",
    stop_sensor: "Sensor stops", derated: "Derated", underperf_wind_sensor: "Underperformance, wind sensor", stop_other: "Other stops", underperf_icing_suspect: "Underperformance, icing suspected",
    unlogged_stop: "Unlogged stops", underperf_yaw_misalignment: "Yaw misalignment", high_wind: "High wind" };
  function renderLoss(t) {
    const agg = {};
    for (const [tt, m] of Object.entries(A.loss_by_cause)) {
      if (lossScope === "t" && tt !== t) continue;
      for (const [c, [h, k]] of Object.entries(m)) { const a = (agg[c] ||= [0, 0]); a[0] += h || 0; a[1] += k || 0; }
    }
    const rows = Object.entries(agg).filter(([, [, k]]) => k > 0).sort((a, b) => b[1][1] - a[1][1]);
    const tot = rows.reduce((s, [, [, k]]) => s + k, 0), max = rows.length ? rows[0][1][1] : 1;
    $("lossTitle").textContent = `Lost energy by cause · ${lossScope === "t" ? "T" + t : "farm"} · ${MWh(tot)}`;
    $("lossRows").innerHTML = `<div class="lrow head"><span>Cause</span><span class="r">Hours</span><span></span><span class="r">Lost</span><span class="r">Share</span></div>` +
      rows.map(([c, [h, k]]) => `<div class="lrow ${c === "curtailed_farmwide" ? "hl" : ""}"><span>${LOSS_NAMES[c] || c}${c === "curtailed_farmwide" ? ' <span class="flagic sm" title="Includes the unlogged December 2020 curtailment"></span>' : ""}</span><span class="r">${fmtInt(h)}</span>
        <span class="track"><i style="width:${(k / max) * 100}%"></i></span><span class="r">${MWh(k)}</span><span class="r">${pct(k / tot, 1)}</span></div>`).join("");
  }

  function renderHealth(t, nowMs) {
    $("hlTitle").textContent = `Thermal twin and fleet drift · T${t}`;
    const day = fmtD(nowMs);
    const al = A.twin_alarms.filter((a) => a.t === t).sort((a, b) => (a.s < b.s ? -1 : 1));
    const act = al.filter((a) => a.s <= day && a.e >= day);
    $("hlSub").textContent = `${act.length} twin alarm${act.length === 1 ? "" : "s"} active on ${day}`;
    const order = [...act, ...al.filter((a) => !act.includes(a))];
    $("twinList").innerHTML = al.length ? order.map((a) => {
      const on = act.includes(a);
      return `<button type="button" class="evrow ${on ? "act" : a.s > day ? "future" : ""}" data-seek="${Date.parse(a.s + "T12:00:00Z")}"><span class="ico ${on ? "warn" : "idle"}"></span><span class="m">${NODE[a.node] || a.node}<small>${METHOD[a.method] || a.method} · ${a.s} to ${a.e}</small></span><span class="tag ${on ? "warnt" : "na"}">${on ? "active · " : ""}${a.days} day${a.days === 1 ? "" : "s"}</span></button>`;
    }).join("") : `<p class="empty">No thermal twin alarms for T${t}.</p>`;
    const dr = A.drift.filter((d) => d.t === t);
    $("driftList").innerHTML = dr.length ? dr.map((d) => `<div class="evrow static"><span class="arrow ${d.change < 0 ? "dn" : "up"}" aria-hidden="true">${d.change < 0 ? "↓" : "↑"}</span><span class="m">${DR[d.ind] || d.ind}<small>${d.change < 0 ? "falling" : "rising"} relative to the fleet · Kendall τ ${num(d.tau, 2)} · q ${d.q}</small></span><span class="tag na">${d.change > 0 ? "+" : ""}${num(d.change)} noise units</span></div>`).join("")
      : `<p class="empty">No significant drift trend for T${t} (q &lt; 0.05).</p>`;
  }

  function renderFleetFlags(slot, nowMs) {
    document.querySelectorAll(".unit").forEach((el) => {
      const t = el.dataset.t, f = el.querySelector(".uflags");
      if (!f) return;
      const a = arrAlarming(t, slot).length, i = iceWarn(t, slot) || iceLogged(t, nowMs);
      f.innerHTML = (a ? `<span class="fl" title="${a} sensor residual${a > 1 ? "s" : ""} alarming">ARR</span>` : "") + (i ? '<span class="fl" title="Icing warning or icing logged">ICE</span>' : "");
    });
  }

  /* ------------------------------------------------------------ update loop */
  let lastKey = "", pending = null, lastRun = 0;
  function update(force) {
    const t = WS.sel(), nowMs = WS.now(), slot = slotOf(nowMs);
    const key = `${t}|${Math.floor(nowMs / HOUR)}|${winH}`;
    if (!force && key === lastKey) return;
    if (!force && WS.playing() && performance.now() - lastRun < 250) { clearTimeout(pending); pending = setTimeout(() => update(true), 260); return; }
    lastKey = key; lastRun = performance.now();
    renderArr(t, slot, nowMs);
    renderIce(t, nowMs, weather && weather.then ? null : weather);
    renderLoss(t);
    renderHealth(t, nowMs);
    renderFleetFlags(slot, nowMs);
    const fail = (e) => { for (const id of ["trPower", "trWind", "trTemp", "fuWind", "fuTrust", "iceChart"]) $(id).innerHTML = `<div class="nodata">This browser cannot unpack the trend data (it needs DecompressionStream: Chrome 80, Safari 16.4 or Firefox 113 and later). ${esc(e.message)}</div>`; };
    loadSeries(t).then((ser) => { if (WS.sel() !== t) return; renderTrends(t, nowMs, ser); renderFusion(t, nowMs, ser); }).catch(fail);
    loadWeather().then((wx) => { renderIce(t, nowMs, wx); renderIceChart(t, nowMs, wx); }).catch(fail);
  }
  WS.onRender((force) => update(force));
  window.addEventListener("resize", () => update(true));
  WS.whenReady(() => { WS.redrawStrip(); update(true); });
})();
