// Replay viewer (ADR-0014): loads output.csv + trace.jsonl and draws the building, cars, doors
// and waiting people. Rendering never touches the simulation; positions are display-only floats.
(function () {
  "use strict";
  const L = window.ElevLib;
  const TEXT = window.ElevText;
  const $ = (id) => document.getElementById(id);
  const canvas = $("view");
  const ctx = canvas.getContext("2d");
  const chart = $("chart");
  const cctx = chart.getContext("2d");
  const params = new URLSearchParams(location.search);
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const C = {
    ink: "#E8F1F2", ink2: "#93A4AE", muted: "#5C6B74", accent: "#2DD4BF", accent2: "#22D3EE",
    wait: "#F5B544", bad: "#F2626B", good: "#4ADE80", neutral: "#64748B",
    glass: "rgba(148,197,214,0.08)", glassLine: "rgba(148,197,214,0.18)",
  };
  const TONE = { fresh: C.accent, long: C.wait, late: C.bad };

  let lang = params.get("lang") || localStorage.getItem("liftwise.lang") || "he";
  if (!TEXT[lang]) lang = "he";
  let T = TEXT[lang];

  const run = {
    rows: [], times: [], intervals: [], decisions: new Map(), header: null, cars: [], floors: [],
    endMs: 0, strategy: "", bins: [], series: [], outages: [], callsByFloor: {}, example: null,
  };
  const data = { base: null, compare: null, evidence: null };
  const play = { t: 0, playing: false, speed: 5, last: 0 };
  const ui = { sel: null, tab: "why", layers: false, hits: [], dirty: true, whyKey: "", logKey: "", hover: null };

  // ---------- text ----------
  function lookup(key) {
    return key.split(".").reduce((o, k) => (o ? o[k] : undefined), T);
  }

  function applyText() {
    document.documentElement.lang = T.lang;
    document.documentElement.dir = T.dir;
    document.title = T.title;
    for (const el of document.querySelectorAll("[data-t]")) el.textContent = lookup(el.dataset.t);
    $("lang").textContent = T.other;
    $("play").setAttribute("aria-label", play.playing ? T.pause : T.play);
    renderMethods();
    renderSpeed();
    renderLegends();
    renderStatic();
    ui.whyKey = "";
    ui.logKey = "";
    ui.dirty = true;
  }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  const s1 = (ms) => (ms / 1000).toFixed(1);
  function clock(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }
  const floorName = (f) => T.floor(f);
  const methodName = (s) => T.methods[s] || s;

  function message(text) {
    $("message").textContent = text || "";
  }

  // ---------- loading ----------
  function load(files) {
    let csv = null;
    let trace = null;
    try {
      for (const f of files) {
        if (f.text.startsWith("request_id,")) csv = L.parseCsv(f.text);
        else if (f.text.startsWith("{")) trace = L.parseTrace(f.text);
        else if (f.name.endsWith(".json")) continue;
        else throw new Error(`${f.name}: neither output.csv nor trace.jsonl`);
      }
    } catch (err) {
      message(String(err.message || err));
      return;
    }
    if (!trace) {
      message(T.needTrace);
      return;
    }
    run.header = trace.header;
    run.strategy = trace.header.strategy;
    run.cars = L.buildCars(trace.header, trace.records);
    run.rows = csv || [];
    run.times = L.passengerTimes(run.rows);
    run.intervals = L.passengerIntervals(run.rows);
    run.decisions = L.decisionIndex(trace.records);
    run.endMs = L.runEndMs(run.rows, trace.records);
    const all = run.cars.flatMap((c) => c.floors);
    const lo = Math.min(...all);
    const hi = Math.max(...all);
    run.floors = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
    run.bins = L.callsPerBin(run.times, run.endMs, 60000);
    run.series = L.waitingSeries(run.intervals, run.endMs, 5000);
    run.outages = L.outages(run.cars);
    run.callsByFloor = {};
    for (const p of run.times) run.callsByFloor[p.src] = (run.callsByFloor[p.src] || 0) + 1;
    run.example = pickExample();
    $("slider").max = String(run.endMs);
    $("slider").disabled = false;
    $("play").disabled = false;
    message("");
    renderMethods();
    renderStatic();
    seek(Math.min(play.t, run.endMs));
    maybeTour();
  }

  // The decision that best shows the idea: the closest car was passed over at the highest cost.
  function pickExample() {
    let best = null;
    for (const d of run.decisions.values()) {
      if (!d.candidates.length || !("own_time_ms" in d.candidates[0])) continue;
      const x = L.explainDecision(d);
      if (!x.first || !x.chosen || x.first.id === x.chosen.id) continue;
      if (!best || x.first.delay_ms > best.first.delay_ms) best = x;
    }
    return best;
  }

  async function fetchText(url) {
    const res = await fetch(url);
    return res.ok ? res.text() : null;
  }

  async function fetchRun(dir) {
    message(T.loading);
    const base = dir.replace(/\/?$/, "/");
    const files = [];
    for (const name of ["output.csv", "trace.jsonl"]) {
      try {
        const text = await fetchText(base + name);
        if (text !== null) files.push({ name, text });
      } catch (err) {
        /* file:// or offline: reported below */
      }
    }
    if (!files.length) message(T.notFound(base));
    else load(files);
  }

  async function fetchJson(url) {
    try {
      const text = await fetchText(url);
      return text ? JSON.parse(text) : null;
    } catch (err) {
      return null;
    }
  }

  async function openDemo(dir) {
    data.base = dir.replace(/\/$/, "");
    const [compare, evidence] = await Promise.all([fetchJson(`${data.base}/compare.json`), fetchJson("evidence.json")]);
    data.compare = compare;
    data.evidence = evidence;
    const m = params.get("m");
    const entry = compare && compare.runs.find((r) => r.strategy === m);
    await fetchRun(entry && entry.dir ? `${data.base}/${entry.dir}` : data.base);
  }

  async function switchMethod(strategy) {
    if (!data.compare || strategy === run.strategy) return;
    const entry = data.compare.runs.find((r) => r.strategy === strategy);
    if (!entry) return;
    const keep = play.playing;
    setPlaying(false);
    await fetchRun(entry.dir ? `${data.base}/${entry.dir}` : data.base);
    const url = new URL(location.href);
    if (strategy === data.compare.proposed) url.searchParams.delete("m");
    else url.searchParams.set("m", strategy);
    history.replaceState(null, "", url);
    if (keep) setPlaying(true);
  }

  function comparable() {
    return data.compare && run.header && run.header.requests_sha256 === data.compare.requests_sha256;
  }

  // ---------- playback ----------
  function seek(t) {
    play.t = Math.max(0, Math.min(run.endMs, t));
    $("slider").value = String(Math.round(play.t));
    ui.dirty = true;
  }

  function setPlaying(on) {
    play.playing = on && run.cars.length > 0;
    $("play-icon").setAttribute("d", play.playing ? "M7 5h4v14H7zM13 5h4v14h-4z" : "M8 5v14l11-7z");
    $("play").setAttribute("aria-label", play.playing ? T.pause : T.play);
    if (play.playing && play.t >= run.endMs) seek(0);
    play.last = performance.now();
  }

  function frame(now) {
    if (play.playing) {
      seek(play.t + (now - play.last) * play.speed);
      if (play.t >= run.endMs) setPlaying(false);
    }
    play.last = now;
    if (run.cars.length && (ui.dirty || play.playing || (ui.sel && !reduced))) {
      drawScene(now);
      drawChart();
      live();
      ui.dirty = false;
    }
    requestAnimationFrame(frame);
  }

  // ---------- header controls ----------
  function renderMethods() {
    const nav = $("methods");
    nav.innerHTML = "";
    nav.hidden = !comparable();
    if (nav.hidden) return;
    for (const r of data.compare.runs) {
      const b = el("button", "", methodName(r.strategy));
      b.type = "button";
      b.setAttribute("aria-pressed", String(r.strategy === run.strategy));
      b.addEventListener("click", () => switchMethod(r.strategy));
      nav.append(b);
    }
  }

  function renderSpeed() {
    const seg = $("speed");
    seg.innerHTML = "";
    seg.setAttribute("aria-label", T.speed);
    for (const v of [1, 5, 20]) {
      const b = el("button", "", `${v}x`);
      b.type = "button";
      b.setAttribute("aria-pressed", String(play.speed === v));
      b.addEventListener("click", () => {
        play.speed = v;
        renderSpeed();
      });
      seg.append(b);
    }
  }

  function renderLegends() {
    const items = [
      ["dot", C.accent, T.legend.fresh], ["dot", C.wait, T.legend.long], ["dot", C.bad, T.legend.late],
      ["pill", C.accent, T.legend.moving], ["pill", C.good, T.legend.open], ["pill out", null, T.legend.out],
    ];
    const ul = $("legend");
    ul.innerHTML = "";
    for (const [cls, color, label] of items) {
      const li = el("li");
      const sw = el("i", cls);
      if (color) sw.style.background = color;
      li.append(sw, label);
      ul.append(li);
    }
    const cl = $("chart-legend");
    cl.innerHTML = "";
    for (const [cls, color, label] of [["pill", C.accent, T.calls], ["pill", C.wait, T.waitingLine], ["dot", C.bad, T.outage]]) {
      const li = el("li");
      const sw = el("i", cls);
      sw.style.background = color;
      if (cls === "pill") sw.style.height = cls === "pill" && color === C.wait ? "2px" : "8px";
      li.append(sw, label);
      cl.append(li);
    }
  }

  // ---------- metrics, log, clock ----------
  function countUp(node, value, digits) {
    const from = node._v === undefined ? 0 : node._v;
    node._v = value;
    if (reduced || from === value) {
      node.textContent = value.toFixed(digits);
      return;
    }
    const start = performance.now();
    const step = (now) => {
      if (node._v !== value) return;
      const k = Math.min(1, (now - start) / 400);
      const e = 1 - Math.pow(1 - k, 3);
      node.textContent = (from + (value - from) * e).toFixed(digits);
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function compareRow(strategy) {
    return data.compare ? data.compare.runs.find((r) => r.strategy === strategy) : null;
  }

  function renderStatic() {
    if (!run.header) return;
    const total = L.mean(run.times.map((p) => p.total_ms)) / 1000;
    const wait = L.mean(run.times.map((p) => p.wait_ms)) / 1000;
    countUp($("m-total"), total, 1);
    countUp($("m-wait"), wait, 1);
    $("metrics").classList.toggle("theirs", comparable() && run.strategy !== data.compare.proposed);
    $("m-total-sub").textContent = "";
    $("m-wait-sub").textContent = "";
    if (comparable()) {
      const proposed = data.compare.proposed;
      if (run.strategy === proposed) {
        const worst = data.compare.runs.filter((r) => r.strategy !== proposed)
          .reduce((a, b) => (!a || b.total_s.mean > a.total_s.mean ? b : a), null);
        if (worst) {
          $("m-total-sub").textContent = T.heroVs(worst.total_s.mean.toFixed(1), methodName(worst.strategy));
          $("m-wait-sub").textContent = T.heroVs(worst.wait_s.mean.toFixed(1), methodName(worst.strategy));
        }
      } else {
        const ours = compareRow(proposed);
        $("m-total-sub").textContent = T.heroOurs(ours.total_s.mean.toFixed(1));
        $("m-wait-sub").textContent = T.heroOurs(ours.wait_s.mean.toFixed(1));
      }
    }
    const ev = data.evidence && data.evidence.experiment;
    if (ev) {
      const w = Math.min(...ev.versus.map((v) => v.won));
      $("m-wins").textContent = `${w}/${ev.cells}`;
      $("m-wins-sub").textContent = T.winsSub(w, ev.cells);
    }
    const n = run.times.length;
    $("scene-sub").textContent = T.sceneSub(run.floors.length, run.cars.length, n);
    renderCompare();
    renderBoard();
    ui.whyKey = "";
  }

  function live() {
    const waiting = run.intervals.filter((w) => w.from <= play.t && play.t < w.to).length;
    const arrived = run.times.filter((p) => p.dropoff_ms <= play.t).length;
    const node = $("m-now");
    if (node._v !== waiting) countUp(node, waiting, 0);
    $("m-now-sub").textContent = T.arrived(arrived, run.times.length);
    $("clock").textContent = `${clock(play.t)} / ${clock(run.endMs)}`;
    renderLog();
    renderWhy();
  }

  function rowsUpTo(t) {
    let lo = 0;
    let hi = run.rows.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (run.rows[mid].time_ms <= t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  function renderLog() {
    const k = rowsUpTo(play.t);
    const key = `${k}:${lang}`;
    if (key === ui.logKey) return;
    ui.logKey = key;
    const ol = $("log");
    ol.innerHTML = "";
    if (!k) {
      ol.append(el("li", "", T.logEmpty));
      return;
    }
    for (let i = k - 1; i >= Math.max(0, k - 5); i--) {
      const r = run.rows[i];
      const id = r.request_id.replace(/-retry\d+$/, "");
      const li = el("li");
      const time = el("span", "mono", clock(r.time_ms));
      let text;
      if (r.event === "ASSIGN") {
        li.className = "call";
        text = T.logCall(id, floorName(r.src), floorName(r.dst), r.elevator_id);
      } else if (r.event === "PICKUP") {
        li.className = "pick";
        text = T.logPickup(id, r.elevator_id, floorName(r.floor));
      } else {
        li.className = "drop";
        text = T.logDrop(id, r.elevator_id, floorName(r.floor));
      }
      const body = el("span");
      const parts = text.split(id);
      body.append(parts[0], el("b", "", id), parts.slice(1).join(id));
      li.append(time, body);
      li.addEventListener("click", () => select({ kind: "p", id }));
      ol.append(li);
    }
  }

  // ---------- the "why" panel ----------
  function passengerDecision(base) {
    let best = null;
    for (const w of run.intervals) {
      if (w.base !== base || w.from > play.t) continue;
      const d = run.decisions.get(w.id);
      if (d && (!best || d.t_ms > best.t_ms)) best = d;
    }
    return best || run.decisions.get(base) || null;
  }

  function carDecision(carId) {
    let best = null;
    for (const d of run.decisions.values()) {
      if (d.chosen === carId && d.t_ms <= play.t && (!best || d.t_ms > best.t_ms)) best = d;
    }
    return best;
  }

  function renderWhy() {
    const pane = $("pane-why");
    const sel = ui.sel;
    let key = `${lang}|${run.strategy}|none`;
    let decision = null;
    let carLine = null;
    if (sel && sel.kind === "p") {
      decision = passengerDecision(sel.id);
      key = `${lang}|${run.strategy}|p|${sel.id}|${decision ? decision.request_id : ""}`;
    } else if (sel && sel.kind === "car") {
      const car = run.cars.find((c) => c.id === sel.id);
      const s = L.carStateAt(car, play.t);
      decision = carDecision(sel.id);
      const target = s.mode === "moving" ? carTarget(car) : null;
      const where = s.mode === "out" ? T.carOut : target !== null ? T.carMoving(floorName(target)) : floorName(Math.round(s.floor));
      carLine = T.whyCar(car.id, where, s.persons, car.capacity);
      key = `${lang}|${run.strategy}|c|${carLine}|${decision ? decision.request_id : ""}`;
    }
    if (key === ui.whyKey) return;
    ui.whyKey = key;
    pane.innerHTML = "";
    if (!sel) {
      const box = el("div", "empty");
      box.innerHTML = GHOST;
      box.append(el("p", "", T.whyEmpty));
      if (run.example) {
        const b = el("button", "primary", T.whyExample);
        b.type = "button";
        b.addEventListener("click", () => {
          setPlaying(false);
          seek(run.example.t_ms + 1);
          select({ kind: "p", id: run.example.request_id.replace(/-retry\d+$/, "") });
        });
        box.append(b);
      }
      pane.append(box);
      return;
    }
    if (carLine) pane.append(el("p", "kicker mono", carLine));
    if (!decision) {
      pane.append(el("p", "lead", T.carNone));
      return;
    }
    if (carLine) pane.append(el("p", "kicker", T.carLast));
    explain(pane, decision);
  }

  function carTarget(car) {
    let target = null;
    for (const e of car.events) {
      if (e.t_ms > play.t) break;
      if (e.event === "depart" || e.event === "retarget") target = e.to_floor;
      if (e.event === "arrive") target = null;
    }
    return target;
  }

  function explain(pane, d) {
    const p = run.times.find((x) => x.id === d.request_id.replace(/-retry\d+$/, ""));
    const row = run.rows.find((r) => r.request_id === d.request_id && r.event === "ASSIGN");
    const src = row ? row.src : p ? p.src : 0;
    const dst = row ? row.dst : p ? p.dst : 0;
    pane.append(el("p", "kicker", ""));
    pane.lastChild.append(el("span", "mono", T.whyHead(d.request_id, floorName(src), floorName(dst), clock(d.t_ms))));
    const hasTimes = d.candidates.length > 0 && "own_time_ms" in d.candidates[0];
    const x = hasTimes ? L.explainDecision(d) : null;
    let lead;
    let more = "";
    if (run.strategy !== (data.compare ? data.compare.proposed : "marginal_cost")) {
      lead = T.whyOther(methodName(run.strategy), d.chosen);
      more = `${methodName(run.strategy)}: ${T.rule[run.strategy] || ""}`;
    } else if (!x) {
      lead = T.whyChosen(d.chosen);
    } else if (x.tie) {
      lead = T.whyTie(d.chosen);
    } else if (x.first && x.first.id !== x.chosen.id) {
      lead = T.whyChosen(d.chosen);
      more = `${T.whyFirst(x.first.id, s1(x.first.delay_ms))} ${T.whySaved(s1(x.saved_ms))}`;
    } else {
      lead = T.whyBoth(d.chosen);
      if (x.saved_ms > 0) more = T.whySaved(s1(x.saved_ms));
    }
    if (x && x.relaxed) more = `${more} ${T.whyRelaxed}`.trim();
    pane.append(el("p", "lead", lead), el("p", "", more));
    if (!x) return;

    const bars = el("div", "bars");
    const max = Math.max(...x.rows.filter((r) => r.eligible).map((r) => r.cost_ms), 1);
    for (const r of x.rows) {
      const b = el("div", `bar${r.chosen ? " chosen" : ""}${r.eligible ? "" : " off"}`);
      const id = el("span", "id", r.chosen ? `✓ ${r.id}` : r.id);
      const track = el("span", "track");
      const fill = el("i");
      fill.style.width = r.eligible ? `${(100 * r.cost_ms) / max}%` : "0";
      track.append(fill);
      b.append(id, track, el("span", "v", r.eligible ? `${s1(r.cost_ms)} ${T.s}` : T.unavailable));
      bars.append(b);
    }
    pane.append(bars, el("p", "caption", T.barsCaption));

    const det = el("details", "tech");
    det.append(el("summary", "", T.tech));
    const tbl = el("table", "tbl");
    const head = el("tr");
    for (const c of T.techCols) head.append(el("th", "", c));
    tbl.append(head);
    for (const r of x.rows) {
      const tr = el("tr", r.chosen ? "ours" : "");
      tr.append(el("td", "mono", r.id));
      for (const v of [r.pickup_ms - d.t_ms, r.own_ms, r.delay_ms, r.cost_ms]) {
        tr.append(el("td", "n", r.eligible ? s1(v) : "–"));
      }
      tbl.append(tr);
    }
    det.append(tbl, el("p", "note", T.techNote));
    pane.append(det);
  }

  // ---------- comparison ----------
  function renderCompare() {
    const pane = $("pane-compare");
    pane.innerHTML = "";
    if (!comparable()) return;
    const cmp = data.compare;
    const limit = L.nonStopMs(run.times, run.cars) / 1000;
    const runs = [...cmp.runs].sort((a, b) => a.total_s.mean - b.total_s.mean);
    const max = Math.max(...runs.map((r) => r.total_s.mean));
    const head0 = el("div", "card-head");
    const open = el("button", "ghost", T.cmpOpen);
    open.type = "button";
    open.addEventListener("click", openModal);
    head0.append(el("p", "kicker", T.cmpTitle), open);
    pane.append(head0);
    const tbl = el("table", "tbl");
    const head = el("tr");
    for (const c of [...T.cmpCols, ""]) head.append(el("th", "", c));
    tbl.append(head);
    const addRow = (cls, name, tag, total, wait) => {
      const tr = el("tr", cls);
      const td = el("td", "", name);
      if (tag) td.append(el("em", "tag", tag));
      const bar = el("div", "mini");
      const fill = el("i");
      fill.style.width = `${(100 * total) / max}%`;
      bar.append(fill);
      const bt = el("td");
      bt.style.width = "34%";
      bt.append(bar);
      tr.append(td, el("td", "n", `${total.toFixed(1)} ${T.s}`), el("td", "n", wait === null ? "0.0" : `${wait.toFixed(1)} ${T.s}`), bt);
      tbl.append(tr);
      return tr;
    };
    for (const r of runs) {
      const cls = [r.strategy === cmp.proposed ? "ours" : "", r.strategy === run.strategy ? "sel" : ""].join(" ").trim();
      const tr = addRow(cls, methodName(r.strategy), r.strategy === cmp.proposed ? T.ours : "", r.total_s.mean, r.wait_s.mean);
      tr.style.cursor = "pointer";
      tr.addEventListener("click", () => switchMethod(r.strategy));
    }
    addRow("limit", T.limit, "", limit, null);
    pane.append(tbl, el("p", "note", T.limitNote));

    const ev = data.evidence && data.evidence.experiment;
    if (ev) {
      const wins = el("div", "wins");
      for (const v of ev.versus) {
        const w = el("div", "win");
        w.append(el("b", "", `${v.won}/${ev.cells}`), el("span", "", T.cmpWins(v.won, ev.cells, methodName(v.strategy))));
        wins.append(w);
      }
      pane.append(wins);
    }
  }

  function sci(p) {
    if (p >= 0.001) return p.toFixed(3);
    const e = Math.floor(Math.log10(p));
    const sup = String(e).replace(/-/g, "⁻").replace(/\d/g, (d) => "⁰¹²³⁴⁵⁶⁷⁸⁹"[d]);
    return `${(p / Math.pow(10, e)).toFixed(1)}×10${sup}`;
  }

  function openModal() {
    const body = $("modal-body");
    body.innerHTML = "";
    const cmp = data.compare;
    const tbl = el("table", "tbl");
    const head = el("tr");
    for (const c of T.cmpFullCols) head.append(el("th", "", c));
    tbl.append(head);
    for (const r of [...cmp.runs].sort((a, b) => a.total_s.mean - b.total_s.mean)) {
      const tr = el("tr", r.strategy === cmp.proposed ? "ours" : "");
      const td = el("td", "", methodName(r.strategy));
      if (r.strategy === cmp.proposed) td.append(el("em", "tag", T.ours));
      tr.append(td);
      for (const v of [r.total_s.mean, r.total_s.p95, r.wait_s.mean]) tr.append(el("td", "n", `${v.toFixed(1)} ${T.s}`));
      tr.append(el("td", "n", String(r.delivered)));
      tbl.append(tr);
    }
    const lim = el("tr", "limit");
    lim.append(el("td", "", T.limit), el("td", "n", `${(L.nonStopMs(run.times, run.cars) / 1000).toFixed(1)} ${T.s}`), el("td", "n", "–"), el("td", "n", `0.0 ${T.s}`), el("td", "n", "–"));
    tbl.append(lim);
    body.append(tbl, el("p", "note", T.limitNote));
    const ev = data.evidence && data.evidence.experiment;
    if (ev) {
      const wins = el("div", "wins");
      for (const v of ev.versus) {
        const w = el("div", "win");
        const txt = el("span", "", T.cmpWins(v.won, ev.cells, methodName(v.strategy)));
        const pv = el("small", "note", ` · ${T.cmpP} `);
        const num = el("bdi", "", `p = ${sci(v.p_value)}`);
        num.dir = "ltr";
        pv.append(num);
        txt.append(pv);
        w.append(el("b", "", `${v.won}/${ev.cells}`), txt);
        wins.append(w);
      }
      body.append(wins, el("p", "note", T.cmpWinsNote));
    }
    $("modal").hidden = false;
    $("modal-close").focus();
  }

  // ---------- board ----------
  function renderBoard() {
    const pane = $("pane-board");
    pane.innerHTML = "";
    pane.append(el("p", "lead", T.boardTitle), el("p", "", T.boardLead));
    const board = data.evidence && data.evidence.board;
    if (!board) return;
    const kinds = {};
    for (const t of board) {
      const k = t.target.startsWith("tcp:") ? "tcp" : t.target;
      const g = (kinds[k] = kinds[k] || { answered: 0, compared: 0, mismatches: 0, compute: null });
      g.answered += t.answered;
      g.compared += t.compared;
      g.mismatches += t.mismatches;
      if (t.compute_us) g.compute = t.compute_us.median;
    }
    const answered = Object.values(kinds).reduce((a, g) => a + g.answered, 0);
    const diff = Object.values(kinds).reduce((a, g) => a + g.mismatches, 0);
    const tiles = el("div", "tiles");
    const tile = (cls, v, label) => {
      const t = el("div", `tile ${cls}`);
      t.append(el("b", "", v), el("span", "", label));
      tiles.append(t);
    };
    tile("", answered.toLocaleString(lang === "he" ? "he-IL" : "en-US"), T.boardSame);
    tile("good", String(diff), T.boardDiff);
    if (kinds.tcp && kinds.tcp.compute) tile("", T.boardMs((kinds.tcp.compute / 1000).toFixed(1)), T.boardCompute);
    pane.append(tiles);
    const rows = el("div", "rows");
    for (const k of ["loopback", "host", "mock", "tcp"]) {
      const g = kinds[k];
      if (!g) continue;
      const r = el("div", "row");
      const name = el("span", "", T.boardRows[k]);
      if (g.answered < g.compared) name.append(el("small", "", T.boardTimeouts(g.compared - g.answered)));
      r.append(name, el("span", "ok", `✓ ${T.boardAnswered(g.answered.toLocaleString(), g.compared.toLocaleString())}`));
      rows.append(r);
    }
    pane.append(rows);
    if (kinds.tcp && kinds.tcp.answered < kinds.tcp.compared) pane.append(el("p", "note", T.boardNote));
  }

  // ---------- scene ----------
  function sizeCanvas(cv, c2) {
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth;
    const h = cv.clientHeight;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
    }
    c2.setTransform(dpr, 0, 0, dpr, 0, 0);
    c2.clearRect(0, 0, w, h);
    return [w, h];
  }

  function rr(c, x, y, w, h, r) {
    c.beginPath();
    c.roundRect(x, y, w, h, Math.min(r, h / 2, w / 2));
  }

  function hash(a, b) {
    let h = (a * 374761393 + b * 668265263) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  }

  function drawScene(now) {
    const [W, H] = sizeCanvas(canvas, ctx);
    ui.hits = [];
    const rtl = T.dir === "rtl";
    const n = run.floors.length;
    const top = 30;
    const bottom = 14;
    const rowH = (H - top - bottom) / n;
    const lo = run.floors[0];
    const hi = run.floors[n - 1];
    const yOf = (f) => top + (hi - f) * rowH; // top edge of a floor row
    // Logical layout from the reading side: numbers, waiting zone, call lamps, shafts, offices.
    const numW = 34;
    const waitW = Math.max(70, Math.min(124, W * 0.13));
    const lampW = 16;
    const facadeMin = 90;
    const sw = Math.max(30, Math.min(70, (W - 16 - numW - waitW - lampW - facadeMin - 26) / run.cars.length));
    const u0 = 10;
    const uWait = u0 + numW + 6;
    const uLamp = uWait + waitW;
    const uShaft = uLamp + lampW;
    const uFacade = uShaft + sw * run.cars.length + 6;
    const uEnd = W - 30;
    const X = (u, w = 0) => (rtl ? W - u - w : u);
    const sel = ui.sel;
    const focusCar = sel && sel.kind === "car" ? sel.id : sel && sel.kind === "p" ? selectedCar() : null;
    const pulse = reduced ? 0.5 : (Math.sin(now / 318) + 1) / 2;

    // tower body with a side face for depth
    const towerX = X(uWait - 4, uEnd - uWait + 4);
    const towerW = uEnd - uWait + 4;
    const depth = 18;
    ctx.fillStyle = "rgba(148,197,214,0.035)";
    ctx.beginPath();
    const farX = rtl ? towerX : towerX + towerW;
    const dx = rtl ? -depth : depth;
    ctx.moveTo(farX, top - 6);
    ctx.lineTo(farX + dx, top - 6 - depth * 0.6);
    ctx.lineTo(farX + dx, H - bottom - depth * 0.6);
    ctx.lineTo(farX, H - bottom);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "rgba(148,197,214,0.06)";
    ctx.beginPath();
    ctx.moveTo(towerX, top - 6);
    ctx.lineTo(towerX + towerW, top - 6);
    ctx.lineTo(towerX + towerW + (rtl ? 0 : dx), top - 6 - depth * 0.6);
    ctx.lineTo(towerX + (rtl ? dx : 0), top - 6 - depth * 0.6);
    ctx.closePath();
    ctx.fill();
    const body = ctx.createLinearGradient(0, top, 0, H);
    body.addColorStop(0, "rgba(45,212,191,0.06)");
    body.addColorStop(1, "rgba(148,197,214,0.025)");
    ctx.fillStyle = body;
    rr(ctx, towerX, top - 6, towerW, H - bottom - top + 6, 6);
    ctx.fill();
    ctx.strokeStyle = C.glassLine;
    ctx.lineWidth = 1;
    ctx.stroke();

    // floor slabs, numbers, lit offices, load layer
    const fW = uEnd - uFacade - 8;
    const cols = Math.max(1, Math.floor(fW / 22));
    const winW = fW / cols - 6;
    const maxCalls = Math.max(1, ...Object.values(run.callsByFloor));
    const epoch = Math.floor(play.t / 45000);
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (const f of run.floors) {
      const y = yOf(f);
      ctx.fillStyle = "rgba(148,197,214,0.12)";
      ctx.fillRect(towerX, y + rowH - 1, towerW, 1);
      const cx = X(u0 + numW / 2);
      ctx.strokeStyle = "rgba(148,197,214,0.22)";
      ctx.beginPath();
      ctx.arc(cx, y + rowH / 2, Math.min(10, rowH / 2 - 1), 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = C.ink2;
      ctx.font = `500 ${rowH < 20 ? 10 : 12}px Rubik, system-ui, sans-serif`;
      ctx.fillText(f === 0 ? T.lobby[0] : String(f), cx, y + rowH / 2 + 0.5);
      for (let c = 0; c < cols; c++) {
        const lit = hash(f * 31 + c, epoch + (c % 3)) < 0.3;
        const warm = hash(c, f) < 0.6;
        ctx.fillStyle = lit ? (warm ? "rgba(245,181,68,0.16)" : "rgba(45,212,191,0.12)") : "rgba(255,255,255,0.018)";
        rr(ctx, X(uFacade + 4 + c * (winW + 6), winW), y + rowH * 0.22, winW, rowH * 0.56, 2);
        ctx.fill();
      }
      if (ui.layers) {
        const k = run.callsByFloor[f] || 0;
        if (k) {
          const w = (fW * k) / maxCalls;
          const g = ctx.createLinearGradient(X(uFacade, 0), 0, X(uFacade + w, 0), 0);
          g.addColorStop(0, "rgba(245,181,68,0.45)");
          g.addColorStop(1, "rgba(245,181,68,0.08)");
          ctx.fillStyle = g;
          rr(ctx, X(uFacade + 2, w), y + rowH * 0.18, w, rowH * 0.64, 3);
          ctx.fill();
          ctx.fillStyle = C.ink;
          ctx.font = "500 11px 'JetBrains Mono', monospace";
          ctx.textAlign = rtl ? "right" : "left";
          ctx.fillText(String(k), X(uFacade + 8), y + rowH / 2);
          ctx.textAlign = "center";
        }
      }
    }

    // shafts
    run.cars.forEach((car, i) => {
      const x = X(uShaft + i * sw + 3, sw - 6);
      ctx.globalAlpha = focusCar && focusCar !== car.id ? 0.35 : 1;
      ctx.fillStyle = C.glass;
      rr(ctx, x, top - 2, sw - 6, n * rowH + 2, 8);
      ctx.fill();
      ctx.strokeStyle = C.glassLine;
      ctx.stroke();
      for (const f of run.floors) {
        if (!car.floors.includes(f)) {
          ctx.fillStyle = "rgba(0,0,0,0.3)";
          ctx.fillRect(x, yOf(f), sw - 6, rowH);
        }
      }
      ctx.fillStyle = C.ink2;
      ctx.font = "500 11px 'JetBrains Mono', monospace";
      ctx.fillText(car.id, x + (sw - 6) / 2, top - 16);
      ctx.globalAlpha = 1;
    });

    // waiting people and call lamps
    const waiting = {};
    for (const w of run.intervals) {
      if (w.from <= play.t && play.t < w.to) (waiting[w.floor] = waiting[w.floor] || []).push(w);
    }
    const fit = Math.max(1, Math.floor((waitW - 12) / 11));
    for (const f of run.floors) {
      const list = (waiting[f] || []).sort((a, b) => a.call - b.call);
      const y = yOf(f) + rowH / 2;
      const up = list.some((w) => w.dst > f);
      const down = list.some((w) => w.dst < f);
      const lx = X(uLamp + lampW / 2);
      for (const [on, dir] of [[up, -1], [down, 1]]) {
        const yy = y + dir * 4;
        ctx.fillStyle = on ? C.accent : "rgba(148,197,214,0.14)";
        ctx.beginPath();
        ctx.moveTo(lx, yy + dir * 3);
        ctx.lineTo(lx - 3.5, yy - dir * 2);
        ctx.lineTo(lx + 3.5, yy - dir * 2);
        ctx.closePath();
        ctx.fill();
      }
      list.slice(0, fit).forEach((w, j) => {
        const cx = X(uLamp - 8 - j * 11);
        const chosen = sel && sel.kind === "p" && sel.id === w.base;
        const mine = focusCar && w.car === focusCar;
        ctx.globalAlpha = sel && !chosen && !mine ? 0.35 : 1;
        const color = TONE[L.waitTone(play.t - w.call)];
        ctx.fillStyle = color;
        ctx.shadowColor = color;
        ctx.shadowBlur = 6;
        ctx.beginPath();
        ctx.arc(cx, y, 4, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;
        ctx.globalAlpha = 1;
        if (chosen) halo(cx, y, 9 + pulse * 4, pulse);
        ui.hits.push({ kind: "p", id: w.base, x: cx - 7, y: y - 8, w: 14, h: 16 });
      });
      if (list.length > fit) {
        ctx.fillStyle = C.ink2;
        ctx.font = "500 10px 'JetBrains Mono', monospace";
        ctx.fillText(`+${list.length - fit}`, X(uLamp - 8 - fit * 11 + 2), y);
      }
    }

    // path of the selected passenger: from where they are to their destination
    if (sel && sel.kind === "p") drawPath(X, uShaft, sw, yOf, rowH);

    // cars
    run.cars.forEach((car, i) => {
      const s = L.carStateAt(car, play.t);
      const prev = L.carStateAt(car, Math.max(0, play.t - 200));
      const w = sw - 12;
      const h = Math.max(10, rowH - 4);
      const x = X(uShaft + i * sw + 6, w);
      const y = yOf(s.floor) + (rowH - h) / 2;
      const faded = sel && focusCar !== car.id;
      ctx.globalAlpha = faded ? 0.35 : 1;
      const color = s.mode === "moving" ? C.accent : s.mode === "out" ? C.bad : s.mode === "idle" ? C.neutral : C.good;
      if (s.mode === "moving") {
        const dir = Math.sign(s.floor - prev.floor) || 1;
        const len = rowH * 1.8;
        const ty = dir > 0 ? y + h : y - len;
        const g = ctx.createLinearGradient(0, dir > 0 ? y + h : y, 0, dir > 0 ? y + h + len : y - len);
        g.addColorStop(0, "rgba(45,212,191,0.32)");
        g.addColorStop(1, "rgba(45,212,191,0)");
        ctx.fillStyle = g;
        rr(ctx, x + 3, ty, w - 6, len, 3);
        ctx.fill();
      }
      ctx.shadowColor = color;
      ctx.shadowBlur = s.mode === "moving" ? 16 : 6;
      const bodyG = ctx.createLinearGradient(0, y, 0, y + h);
      bodyG.addColorStop(0, "#22343e");
      bodyG.addColorStop(1, "#16232b");
      ctx.fillStyle = bodyG;
      rr(ctx, x, y, w, h, 6);
      ctx.fill();
      ctx.shadowBlur = 0;
      if (s.door > 0) {
        const inner = w - 6;
        ctx.fillStyle = "rgba(232,241,242,0.55)";
        rr(ctx, x + 3, y + 4, inner, h - 6, 2);
        ctx.fill();
        const half = (inner / 2) * (1 - s.door);
        ctx.fillStyle = "#1c2c35";
        ctx.fillRect(x + 3, y + 4, half, h - 6);
        ctx.fillRect(x + 3 + inner - half, y + 4, half, h - 6);
      }
      ctx.strokeStyle = s.mode === "out" ? C.bad : "rgba(255,255,255,0.18)";
      ctx.setLineDash(s.mode === "out" ? [3, 2] : []);
      rr(ctx, x, y, w, h, 6);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = color;
      rr(ctx, x + 4, y + 1.5, w - 8, 2.5, 1.25);
      ctx.fill();
      if (w >= 30 && h >= 14) {
        ctx.fillStyle = s.door > 0.5 ? "#071318" : C.ink;
        ctx.font = `500 ${h >= 18 ? 10 : 9}px 'JetBrains Mono', monospace`;
        ctx.fillText(`${s.persons}/${car.capacity}`, x + w / 2, y + h / 2 + 2);
      }
      if (s.mode === "out") wrench(x + w / 2, y - 9);
      ctx.globalAlpha = 1;
      if (focusCar === car.id) {
        ctx.strokeStyle = `rgba(45,212,191,${0.35 + 0.5 * pulse})`;
        ctx.lineWidth = 2;
        rr(ctx, x - 3 - pulse * 2, y - 3 - pulse * 2, w + 6 + pulse * 4, h + 6 + pulse * 4, 9);
        ctx.stroke();
        ctx.lineWidth = 1;
      }
      ui.hits.push({ kind: "car", id: car.id, x: X(uShaft + i * sw, sw), y, w: sw, h });
    });
  }

  function selectedCar() {
    const base = ui.sel.id;
    let car = null;
    for (const w of run.intervals) if (w.base === base && w.from <= play.t) car = w.car;
    const p = run.times.find((x) => x.id === base);
    if (p && p.pickup_ms <= play.t) car = p.car;
    return car;
  }

  function drawPath(X, uShaft, sw, yOf, rowH) {
    const base = ui.sel.id;
    const p = run.times.find((x) => x.id === base);
    const car = selectedCar();
    const i = run.cars.findIndex((c) => c.id === car);
    if (!p || i < 0 || play.t >= p.dropoff_ms) return;
    const cx = X(uShaft + i * sw + sw / 2);
    const riding = play.t >= p.pickup_ms;
    const fromY = riding ? yOf(L.carStateAt(run.cars[i], play.t).floor) + rowH / 2 : yOf(p.src) + rowH / 2;
    const toY = yOf(p.dst) + rowH / 2;
    ctx.strokeStyle = "rgba(45,212,191,0.85)";
    ctx.setLineDash([4, 4]);
    ctx.lineDashOffset = reduced ? 0 : -performance.now() / 60;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    if (!riding) {
      const px = X(uShaft - 22);
      ctx.moveTo(px, fromY);
      ctx.lineTo(cx, fromY);
    } else {
      ctx.moveTo(cx, fromY);
    }
    ctx.lineTo(cx, toY);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.lineWidth = 1;
    ctx.strokeStyle = C.accent;
    ctx.beginPath();
    ctx.arc(cx, toY, 7, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = C.accent;
    ctx.beginPath();
    ctx.arc(cx, toY, 2.5, 0, Math.PI * 2);
    ctx.fill();
  }

  function halo(x, y, r, a) {
    ctx.strokeStyle = `rgba(45,212,191,${0.3 + 0.6 * (1 - a)})`;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.stroke();
    ctx.lineWidth = 1;
  }

  function wrench(x, y) {
    ctx.strokeStyle = C.bad;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(x - 2.5, y - 2.5, 3, Math.PI * 0.15, Math.PI * 1.85);
    ctx.moveTo(x - 0.5, y - 0.5);
    ctx.lineTo(x + 4, y + 4);
    ctx.stroke();
    ctx.lineWidth = 1;
  }

  // ---------- timeline ----------
  function drawChart() {
    const [W, H] = sizeCanvas(chart, cctx);
    const rtl = T.dir === "rtl";
    const axis = 14;
    const plotH = H - axis - 6;
    const end = Math.max(1, run.endMs);
    const X = (t) => (rtl ? W - (t / end) * W : (t / end) * W);
    const binMs = 60000;
    const maxBin = Math.max(1, ...run.bins);
    run.bins.forEach((k, i) => {
      const t0 = i * binMs;
      const t1 = Math.min(end, t0 + binMs);
      const x0 = X(t0);
      const x1 = X(t1);
      const left = Math.min(x0, x1) + 2;
      const width = Math.abs(x1 - x0) - 4;
      const h = (plotH * k) / maxBin;
      const y = 6 + plotH - h;
      cctx.fillStyle = "rgba(100,116,139,0.35)";
      rr(cctx, left, y, width, h, 4);
      cctx.fill();
      if (play.t > t0) {
        const done = Math.min(1, (play.t - t0) / (t1 - t0));
        const dw = width * done;
        cctx.save();
        cctx.beginPath();
        cctx.rect(rtl ? left + width - dw : left, 0, dw, H);
        cctx.clip();
        const g = cctx.createLinearGradient(0, y, 0, y + h);
        g.addColorStop(0, C.accent2);
        g.addColorStop(1, "rgba(45,212,191,0.55)");
        cctx.fillStyle = g;
        rr(cctx, left, y, width, h, 4);
        cctx.fill();
        cctx.restore();
      }
    });
    // waiting people, smoothed
    const series = run.series.map((_, i, a) => {
      const w = a.slice(Math.max(0, i - 2), i + 3);
      return w.reduce((x, y) => x + y, 0) / w.length;
    });
    const maxW = Math.max(1, ...series);
    cctx.beginPath();
    series.forEach((v, i) => {
      const x = X(i * 5000);
      const y = 6 + plotH - (plotH * 0.92 * v) / maxW;
      if (i === 0) cctx.moveTo(x, y);
      else cctx.lineTo(x, y);
    });
    cctx.strokeStyle = C.wait;
    cctx.lineWidth = 1.8;
    cctx.lineJoin = "round";
    cctx.stroke();
    cctx.lineWidth = 1;
    // axis and markers
    cctx.fillStyle = "rgba(148,197,214,0.18)";
    cctx.fillRect(0, 6 + plotH, W, 1);
    cctx.fillStyle = C.muted;
    cctx.font = "500 10px 'JetBrains Mono', monospace";
    cctx.textBaseline = "top";
    for (let t = 0; t <= end; t += 120000) {
      cctx.textAlign = t === 0 ? (rtl ? "right" : "left") : "center";
      cctx.fillText(clock(t), X(t), 6 + plotH + 3);
    }
    for (const o of run.outages) {
      cctx.fillStyle = C.bad;
      cctx.beginPath();
      cctx.arc(X(o.from), 6 + plotH, 4, 0, Math.PI * 2);
      cctx.fill();
    }
    const hx = X(play.t);
    $("handle").style.left = `${hx}px`;
    $("handle").style.bottom = `${axis}px`;
    $("handle-label").textContent = clock(play.t);
  }

  // ---------- selection, hit testing ----------
  function select(sel) {
    ui.sel = sel;
    ui.whyKey = "";
    ui.dirty = true;
    if (sel) showTab("why");
  }

  function hitAt(ev) {
    const r = canvas.getBoundingClientRect();
    const x = ev.clientX - r.left;
    const y = ev.clientY - r.top;
    const hits = ui.hits.filter((h) => x >= h.x && x <= h.x + h.w && y >= h.y && y <= h.y + h.h);
    return hits.find((h) => h.kind === "p") || hits[0] || null;
  }

  function showTab(name) {
    ui.tab = name;
    for (const b of document.querySelectorAll("[data-tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
    for (const p of ["why", "compare", "board"]) $(`pane-${p}`).hidden = p !== name;
  }

  // ---------- tour and tips ----------
  const tour = { i: 0 };
  function maybeTour() {
    if (params.get("tour") === "0" || localStorage.getItem("liftwise.tour") === "done" || !$("tour").hidden) return;
    startTour();
  }

  function startTour() {
    tour.i = 0;
    $("tour").hidden = false;
    tourStep();
  }

  function tourStep() {
    for (const n of document.querySelectorAll(".spot")) n.classList.remove("spot");
    const steps = T.tourSteps;
    if (tour.i >= steps.length) {
      $("tour").hidden = true;
      localStorage.setItem("liftwise.tour", "done");
      showTab("why");
      return;
    }
    const target = [document.querySelector(".scene"), document.querySelector(".side"), document.querySelector(".side")][tour.i];
    if (tour.i === 2) showTab("compare");
    else showTab("why");
    target.classList.add("spot");
    $("tour-step").textContent = `${tour.i + 1} / ${steps.length}`;
    $("tour-title").textContent = steps[tour.i][0];
    $("tour-text").textContent = steps[tour.i][1];
    $("tour-next").textContent = tour.i === steps.length - 1 ? T.done : T.next;
    const r = target.getBoundingClientRect();
    const card = document.querySelector(".tour-card");
    const rtl = T.dir === "rtl";
    const left = tour.i === 0 ? (rtl ? r.left + 24 : r.right - 344) : rtl ? r.right + 16 : r.left - 336;
    card.style.left = `${Math.max(12, Math.min(window.innerWidth - 332, left))}px`;
    card.style.top = `${Math.max(12, r.top + 72)}px`;
  }

  function showTip(btn) {
    const tip = $("tip");
    tip.textContent = T[btn.dataset.info];
    tip.hidden = false;
    const r = btn.getBoundingClientRect();
    const w = tip.offsetWidth;
    tip.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
    tip.style.top = `${r.bottom + 8}px`;
  }

  const GHOST = `<svg width="96" height="96" viewBox="0 0 96 96" aria-hidden="true">
    <defs><radialGradient id="gh" cx="50%" cy="40%" r="60%"><stop offset="0" stop-color="#2DD4BF" stop-opacity=".35"/><stop offset="1" stop-color="#2DD4BF" stop-opacity="0"/></radialGradient></defs>
    <circle cx="48" cy="48" r="44" fill="url(#gh)"/>
    <rect x="58" y="18" width="22" height="60" rx="8" fill="none" stroke="rgba(148,197,214,.35)" stroke-dasharray="3 3"/>
    <rect x="61" y="44" width="16" height="14" rx="5" fill="#16232b" stroke="#2DD4BF"/>
    <circle cx="32" cy="40" r="7" fill="none" stroke="#2DD4BF" stroke-width="2"/>
    <path d="M22 66c0-8 4.5-13 10-13s10 5 10 13" fill="none" stroke="#2DD4BF" stroke-width="2" stroke-linecap="round"/>
    <path d="M44 40h10" stroke="#F5B544" stroke-width="2" stroke-dasharray="2 3" stroke-linecap="round"/>
  </svg>`;

  // ---------- events ----------
  async function readFiles(list) {
    const files = await Promise.all([...list].map(async (f) => ({ name: f.name, text: await f.text() })));
    load(files);
  }

  $("files").addEventListener("change", (e) => readFiles(e.target.files));
  $("play").addEventListener("click", () => setPlaying(!play.playing));
  $("slider").addEventListener("input", (e) => seek(Number(e.target.value)));
  $("layers").addEventListener("change", (e) => {
    ui.layers = e.target.checked;
    ui.dirty = true;
  });
  $("lang").addEventListener("click", () => {
    lang = lang === "he" ? "en" : "he";
    T = TEXT[lang];
    localStorage.setItem("liftwise.lang", lang);
    applyText();
    if (!$("tour").hidden) tourStep();
  });
  for (const b of document.querySelectorAll("[data-tab]")) b.addEventListener("click", () => showTab(b.dataset.tab));
  for (const b of document.querySelectorAll("[data-info]")) {
    b.addEventListener("mouseenter", () => showTip(b));
    b.addEventListener("focus", () => showTip(b));
    b.addEventListener("mouseleave", () => ($("tip").hidden = true));
    b.addEventListener("blur", () => ($("tip").hidden = true));
  }
  canvas.addEventListener("click", (e) => {
    const h = hitAt(e);
    select(h ? { kind: h.kind, id: h.id } : null);
  });
  canvas.addEventListener("mousemove", (e) => canvas.classList.toggle("hot", Boolean(hitAt(e))));
  $("modal-close").addEventListener("click", () => ($("modal").hidden = true));
  $("modal").addEventListener("click", (e) => {
    if (e.target === $("modal")) $("modal").hidden = true;
  });
  $("tour-next").addEventListener("click", () => {
    tour.i += 1;
    tourStep();
  });
  $("tour-skip").addEventListener("click", () => {
    tour.i = T.tourSteps.length;
    tourStep();
  });
  $("tour-btn").addEventListener("click", startTour);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $("modal").hidden = true;
      if (ui.sel) select(null);
    } else if (e.key === " " && e.target === document.body) {
      e.preventDefault();
      setPlaying(!play.playing);
    }
  });
  window.addEventListener("resize", () => {
    ui.dirty = true;
    if (!$("tour").hidden) tourStep();
  });
  for (const type of ["dragenter", "dragover"]) {
    document.addEventListener(type, (e) => {
      e.preventDefault();
      document.body.classList.add("dragging");
    });
  }
  document.addEventListener("dragleave", () => document.body.classList.remove("dragging"));
  document.addEventListener("drop", (e) => {
    e.preventDefault();
    document.body.classList.remove("dragging");
    readFiles(e.dataTransfer.files);
  });

  applyText();
  play.t = Number(params.get("t") || 0) * 1000;
  if (["why", "compare", "board"].includes(params.get("tab"))) showTab(params.get("tab"));
  const req = params.get("req");
  if (req) ui.sel = { kind: "p", id: req };
  const demo = params.get("run") || (location.protocol === "file:" ? null : "runs/lunch-office");
  if (demo) openDemo(demo);
  else message(T.noRun);
  requestAnimationFrame(frame);
})();
