// Replay viewer (ADR-0014): loads output.csv + trace.jsonl and draws the building, cars, doors
// and waiting people. Rendering never touches the simulation; positions are display-only floats.
(function () {
  "use strict";
  const L = window.ElevLib;
  const TEXT = window.ElevText;
  const $ = (id) => document.getElementById(id);
  // The live comparison draws a second building on view2 by swapping these (drawOn).
  let canvas = $("view");
  let ctx = canvas.getContext("2d");
  const canvas2 = $("view2");
  const ctx2 = canvas2.getContext("2d");
  const chart = $("chart");
  const cctx = chart.getContext("2d");
  const tl = $("tl");
  const tctx = tl.getContext("2d");
  const TABS = ["live", "why", "timeline", "compare", "board"];
  const params = new URLSearchParams(location.search);
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const C = {
    ink: "#E8F1F2", ink2: "#93A4AE", muted: "#5C6B74", accent: "#2DD4BF", accent2: "#22D3EE",
    wait: "#F5B544", bad: "#F2626B", good: "#4ADE80", neutral: "#64748B",
    glass: "rgba(148,197,214,0.08)", glassLine: "rgba(148,197,214,0.18)",
  };
  const TONE = { fresh: C.accent, long: C.wait, late: C.bad };
  // Timeline: up to three cars get their own hue (validated for colour-blind readers on the panel
  // surface); more cars stay neutral and rely on the direct labels.
  const CAR_HUES = ["#338ced", "#e24d8b", "#d28e05"];
  // Live: every car its own hue (ADR-0018), in the same order in every building. Six hues cannot
  // all pass the colour-blind pair checks, so identity also comes from the landing each person
  // stands at and the car label; this order passes them for neighbouring cars on this surface, and
  // none is a status colour (green doors, teal motion, amber and red waits).
  const LIVE_HUES = ["#338ced", "#d28e05", "#e24d8b", "#9887ef", "#e76624", "#9440c4"];
  const GREY = ["#7D8B93", "#B4BFC5"];

  let lang = params.get("lang") || localStorage.getItem("liftwise.lang") || "he";
  if (!TEXT[lang]) lang = "he";
  let T = TEXT[lang];

  const run = {
    rows: [], times: [], intervals: [], drops: [], decisions: new Map(), header: null, cars: [], floors: [],
    records: [], tracks: [],
    endMs: 0, strategy: "", bins: [], series: [], outages: [], callsByFloor: {}, example: null,
  };
  const data = { base: null, compare: null, evidence: null, scenarios: null, scenario: null, twin: null, csvUrl: null };
  const play = { t: 0, playing: false, speed: 5, last: 0 };
  const ui = { sel: null, tab: "why", mode: "replay", layers: false, hits: [], dirty: true, whyKey: "", logKey: "", hover: null, tlHover: null };
  // Live tab (ADR-0018): the session, the replay put aside while it runs, and the second run drawn
  // beside ours in comparison mode.
  const lv = {
    data: null, core: null, session: null, replay: null, replayT: 0, runB: null, hitsB: [], busy: false,
    status: "", note: "", stops: [], failed: false, halted: null, opts: null,
  };

  const LIVE_DEFAULTS = { building: 0, profile: "lunch", load: 1.5, k: 0, compare: false, baseline: "look_eta" };
  lv.opts = { ...LIVE_DEFAULTS };

  // ---------- text ----------
  function lookup(key) {
    return key.split(".").reduce((o, k) => (o ? o[k] : undefined), T);
  }

  function applyText() {
    document.documentElement.lang = T.lang;
    document.documentElement.dir = T.dir;
    document.title = T.title;
    for (const el of document.querySelectorAll("[data-t]")) el.textContent = lookup(el.dataset.t);
    for (const el of document.querySelectorAll("[data-t-aria]")) el.setAttribute("aria-label", lookup(el.dataset.tAria));
    $("lang").textContent = T.other;
    $("play").setAttribute("aria-label", play.playing ? T.pause : T.play);
    renderMethods();
    renderSpeed();
    renderLegends();
    renderScenarioButton();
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
  // mm:ss, and h:mm:ss from an hour on (a live run can go on for hours).
  function clock(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    const two = (n) => String(n).padStart(2, "0");
    return s < 3600 ? `${two(Math.floor(s / 60))}:${two(s % 60)}` : `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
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
    const csvFile = files.find((f) => f.text.startsWith("request_id,"));
    if (data.csvUrl) URL.revokeObjectURL(data.csvUrl);
    data.csvUrl = csvFile ? URL.createObjectURL(new Blob([csvFile.text], { type: "text/csv" })) : null;
    $("download").hidden = !data.csvUrl || ui.mode === "live";
    if (data.csvUrl) {
      $("download").href = data.csvUrl;
      $("download").download = `${data.scenario ? data.scenario.id : "run"}-${trace.header.strategy}-output.csv`;
    }
    if (ui.mode === "live") {
      // A replay that arrives while the Live tab runs waits for the tab to close.
      lv.replay = useRun(blankRun(), trace.header, csv || [], trace.records, true);
      lv.replay.example = null;
      message("");
      return;
    }
    useRun(run, trace.header, csv || [], trace.records, true);
    renderTlLegend();
    run.example = pickExample();
    afterLoad();
  }

  function blankRun() {
    return { ...run, rows: [], records: [], cars: [], header: null };
  }

  // The derived views of one run; the live session rebuilds them as it grows (tracks only for the
  // Timeline tab, which a live run does not show).
  function useRun(r, header, rows, records, tracks) {
    r.header = header;
    r.strategy = header.strategy;
    r.cars = L.buildCars(header, records);
    r.rows = rows;
    r.times = L.passengerTimes(rows);
    r.intervals = L.passengerIntervals(rows);
    r.drops = L.dropoffs(rows);
    r.decisions = L.decisionIndex(records);
    r.records = records;
    r.endMs = L.runEndMs(rows, records);
    const all = r.cars.flatMap((c) => c.floors);
    const lo = Math.min(...all);
    const hi = Math.max(...all);
    r.floors = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
    r.bins = L.callsPerBin(r.times, r.endMs, 60000);
    r.series = L.waitingSeries(r.intervals, r.endMs, 5000);
    r.outages = L.outages(r.cars);
    r.tracks = tracks ? r.cars.map((c) => L.carTrack(c, r.endMs, 500)) : [];
    r.callsByFloor = {};
    for (const p of r.times) r.callsByFloor[p.src] = (r.callsByFloor[p.src] || 0) + 1;
    return r;
  }

  function afterLoad() {
    $("slider").max = String(run.endMs);
    $("slider").disabled = false;
    $("play").disabled = false;
    $("step").disabled = false;
    message("");
    renderMethods();
    renderStatic();
    seek(Math.min(play.t, run.endMs));
    syncUrl();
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
    if (!data.scenarios) data.scenarios = await fetchJson("scenarios.json");
    const list = data.scenarios ? data.scenarios.scenarios : [];
    data.scenario = list.find((s) => `runs/${s.id}` === data.base) || null;
    const twinId = data.scenario && data.scenario.twin;
    const [compare, evidence, twin] = await Promise.all([
      fetchJson(`${data.base}/compare.json`),
      data.evidence ? Promise.resolve(data.evidence) : fetchJson("evidence.json"),
      twinId ? fetchJson(`runs/${twinId}/compare.json`) : Promise.resolve(null),
    ]);
    data.compare = compare;
    data.evidence = evidence;
    data.twin = twin;
    renderScenarioButton();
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
    syncUrl();
    if (keep) setPlaying(true);
  }

  async function switchScenario(id) {
    $("modal").hidden = true;
    syncUrl();
    params.delete("m");
    const keep = play.playing;
    setPlaying(false);
    select(null);
    play.t = 0;
    await openDemo(`runs/${id}`);
    seek(0); // every replay opens at its start
    if (keep) setPlaying(true);
  }

  function renderScenarioButton() {
    const b = $("scenario-btn");
    b.hidden = !data.scenarios || ui.mode === "live";
    if (!data.scenarios) return;
    $("scenario-name").textContent = data.scenario ? data.scenario.title[lang] : T.scenOwn;
  }

  async function openScenarios() {
    const body = $("modal-body");
    body.innerHTML = "";
    $("modal-title").textContent = T.scenTitle;
    const grid = el("div", "scen-grid");
    body.append(el("p", "note", T.scenLead), grid);
    $("modal").hidden = false;
    const list = data.scenarios.scenarios;
    const metas = await Promise.all(list.map((s) => fetchJson(`runs/${s.id}/compare.json`)));
    list.forEach((s, k) => {
      const meta = metas[k];
      const card = el("button", `scen${data.scenario && data.scenario.id === s.id ? " on" : ""}`);
      card.type = "button";
      card.append(el("b", "", s.title[lang]), el("span", "", s.text[lang]));
      if (meta) {
        const best = meta.runs.find((r) => r.strategy === meta.proposed) || meta.runs[0];
        card.append(el("small", "mono", T.scenMeta(meta.floors, meta.cars, meta.passengers, best.wait_s.mean.toFixed(1))));
      }
      if (s.id === data.scenarios.default) card.append(el("em", "tag", T.scenDefault));
      card.addEventListener("click", () => switchScenario(s.id));
      grid.append(card);
    });
  }

  function single() {
    return Boolean(comparable() && data.compare.runs.length === 1);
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
    play.playing = on && run.cars.length > 0 && !liveHalted();
    $("play-icon").setAttribute("d", play.playing ? "M7 5h4v14H7zM13 5h4v14h-4z" : "M8 5v14l11-7z");
    $("play").setAttribute("aria-label", play.playing ? T.pause : T.play);
    if (play.playing && play.t >= run.endMs && ui.mode !== "live") seek(0);
    play.last = performance.now();
  }

  // An error in one frame must not end the frame loop: the live session stops with a message, and
  // a replay logs it once.
  function frame(now) {
    try {
      step(now);
    } catch (err) {
      if (ui.mode === "live" && lv.session) liveFailed(err);
      else if (String(err) !== ui.lastErr) console.error(err);
      ui.lastErr = String(err);
    }
    requestAnimationFrame(frame);
  }

  function step(now) {
    if (play.playing && !(ui.mode === "live" && lv.busy)) {
      seek(play.t + Math.max(0, now - play.last) * play.speed);
      if (play.t >= run.endMs && ui.mode !== "live") setPlaying(false);
    }
    play.last = now;
    if (ui.mode === "live") {
      liveTick();
      renderStops();
    }
    if (run.cars.length && (ui.dirty || play.playing || (ui.sel && !reduced))) {
      if (ui.mode === "live") {
        atT(laneT(0), () => drawScene(now));
        if (lv.runB && lv.runB.cars.length && !canvas2.hidden) atT(laneT(1), () => drawOn(lv.runB, canvas2, ctx2, now));
      } else {
        drawScene(now);
      }
      drawChart();
      if (ui.tab === "timeline") drawTimeline();
      live();
      ui.dirty = false;
    }
  }

  // ---------- header controls ----------
  function renderMethods() {
    const nav = $("methods");
    nav.innerHTML = "";
    nav.hidden = ui.mode === "live" || !comparable() || single();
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
    for (const v of [1, 5, 20, 60]) {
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

  function renderTlLegend() {
    const tlLegend = $("tl-legend");
    tlLegend.innerHTML = "";
    const tlItems = run.cars.length <= CAR_HUES.length
      ? run.cars.map((c, i) => ["pill", carColor(i), c.id])
      : [["pill", carColor(0), T.tlLegend.car]];
    const stopSwatch = run.cars.length <= CAR_HUES.length ? `linear-gradient(90deg, ${run.cars.map((_, i) => carColor(i)).join(", ")})` : carColor(0);
    tlItems.push(["pill thick", stopSwatch, T.tlLegend.stop], ["pill dash", C.ink, T.tlLegend.wait], ["pill", C.ink, T.tlLegend.ride], ["pill band", "rgba(242,98,107,0.45)", T.tlLegend.out]);
    for (const [cls, color, label] of tlItems) {
      const li = el("li");
      const sw = el("i", cls);
      sw.style.background = color;
      li.append(sw, label);
      tlLegend.append(li);
    }
  }

  function renderLegends() {
    const people = ui.mode === "live"
      ? [["dot", GREY[0], T.live.calling], ["dot", `linear-gradient(90deg, ${LIVE_HUES.join(", ")})`, T.live.assigned]]
      : [["dot", C.accent, T.legend.fresh], ["dot", C.wait, T.legend.long], ["dot", C.bad, T.legend.late]];
    const items = [...people, ["pill", C.accent, T.legend.moving], ["pill", C.good, T.legend.open], ["pill out", null, T.legend.out]];
    const ul = $("legend");
    ul.innerHTML = "";
    for (const [cls, color, label] of items) {
      const li = el("li");
      const sw = el("i", cls);
      if (color) sw.style.background = color;
      li.append(sw, label);
      ul.append(li);
    }
    renderTlLegend();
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
  // A change counts up; a first value (on load, or back from Live) shows at once: it must not
  // depend on animation frames, which a hidden or throttled page may not get.
  function countUp(node, value, digits) {
    const from = node._v;
    node._v = value;
    if (reduced || from === undefined || from === value) {
      node.textContent = value.toFixed(digits);
      return;
    }
    const start = performance.now();
    const step = (now) => {
      if (node._v !== value) return;
      const k = Math.max(0, Math.min(1, (now - start) / 400));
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
    if (ui.mode === "live") {
      renderLivePane();
      return;
    }
    if (!run.header) return;
    const total = L.mean(run.times.map((p) => p.total_ms)) / 1000;
    const wait = L.mean(run.times.map((p) => p.wait_ms)) / 1000;
    countUp($("m-total"), total, 1);
    countUp($("m-wait"), wait, 1);
    $("m-p95").textContent = `${(L.p95(run.times.map((p) => p.total_ms)) / 1000).toFixed(1)} ${T.s}`;
    $("m-stops").textContent = String(run.cars.reduce((n, c) => n + L.carStatusAt(c, Infinity).stops, 0));
    $("metrics").classList.toggle("theirs", comparable() && run.strategy !== data.compare.proposed);
    $("m-total-sub").textContent = "";
    $("m-wait-sub").textContent = "";
    if (single() && data.twin) {
      const t = data.twin.runs.find((r) => r.strategy === data.twin.proposed);
      $("m-total-sub").textContent = T.vsTwin(t.total_s.mean.toFixed(1), data.twin.cars);
      $("m-wait-sub").textContent = T.vsTwin(t.wait_s.mean.toFixed(1), data.twin.cars);
    } else if (comparable()) {
      const proposed = data.compare.proposed;
      if (run.strategy === proposed) {
        // Against the strongest other method: the comparison a reader should check.
        const best = data.compare.runs.filter((r) => r.strategy !== proposed)
          .reduce((a, b) => (!a || b.total_s.mean < a.total_s.mean ? b : a), null);
        if (best) {
          $("m-total-sub").textContent = T.heroVs(best.total_s.mean.toFixed(1), methodName(best.strategy));
          $("m-wait-sub").textContent = T.heroVs(best.wait_s.mean.toFixed(1), methodName(best.strategy));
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
    $("m-wait-sub").textContent = T.waitP95((L.p95(run.times.map((p) => p.wait_ms)) / 1000).toFixed(1));
    const n = run.times.length;
    $("scene-sub").textContent = T.sceneSub(run.floors.length, run.cars.length, n);
    renderCompare();
    renderBoard();
    ui.whyKey = "";
  }

  function live() {
    if (ui.mode === "live") {
      liveNumbers();
      atT(laneT(0), () => {
        renderLog();
        renderCarBar();
      });
      return;
    }
    const waiting = run.intervals.filter((w) => w.from <= play.t && play.t < w.to).length;
    const arrived = run.times.filter((p) => p.dropoff_ms <= play.t).length;
    const node = $("m-now");
    if (node._v !== waiting) countUp(node, waiting, 0);
    $("m-now-sub").textContent = T.arrived(arrived, run.times.length);
    $("clock").textContent = `${clock(play.t)} / ${clock(run.endMs)}`;
    renderLog();
    renderWhy();
    renderCarBar();
  }

  function renderCarBar() {
    const parts = run.cars.map((car, idx) => {
      const st = L.carStateAt(car, play.t);
      const info = L.carStatusAt(car, play.t);
      const prev = L.carStateAt(car, Math.max(0, play.t - 250));
      const arrow = st.mode === "moving" ? (st.floor >= prev.floor ? "▲" : "▼") : "";
      const f = Math.round(st.floor);
      return { car, idx, st, info, arrow, label: f === run.floors[0] ? T.lobby[0] : String(f) };
    });
    const key = `${lang}|${ui.mode}|${ui.sel ? ui.sel.id : ""}|` + parts.map((p) => `${p.label}${p.arrow}${p.st.mode}${p.info.out}${p.st.persons}${p.info.queue.join(",")}${p.info.stops}`).join("|");
    if (key === ui.barKey) return;
    ui.barKey = key;
    const bar = $("carbar");
    // The chips are made once per set of cars and then only updated: a chip replaced between the
    // press and the release of a click loses the click.
    const shape = run.cars.map((c) => c.id).join(",");
    if (bar.dataset.shape !== shape) {
      bar.dataset.shape = shape;
      bar.innerHTML = "";
      bar.style.gridTemplateColumns = `repeat(${run.cars.length}, minmax(0, 1fr))`;
      run.cars.forEach((car, idx) => {
        const chip = el("button", "cb");
        chip.type = "button";
        chip.append(el("b", "mono", car.id), el("span", "mono fl"), el("span", "mono"), el("small", "mono"));
        // Live: the chip does what clicking the car does. Otherwise it selects, and a second click lets go.
        chip.addEventListener("click", () => {
          if (ui.mode === "live") liveToggle(idx);
          else select(ui.sel && ui.sel.kind === "car" && ui.sel.id === car.id ? null : { kind: "car", id: car.id });
        });
        bar.append(chip);
      });
    }
    parts.forEach((p, i) => {
      const chip = bar.children[i];
      const mode = p.info.out ? "out" : p.st.mode === "opening" || p.st.mode === "closing" ? "open" : p.st.mode;
      chip.className = `cb ${mode}${ui.sel && ui.sel.kind === "car" && ui.sel.id === p.car.id ? " on" : ""}`;
      chip.title = T.carTip(p.car.id, Math.round(p.info.load_kg), p.info.stops);
      const [, fl, load, small] = chip.children;
      fl.textContent = `${p.label}${p.arrow}`;
      load.textContent = `${p.st.persons}/${p.car.capacity}`;
      const next = L.nextStops(p.info.queue, Math.round(p.st.floor), p.st.mode === "moving").slice(0, 3).map((f) => (f === run.floors[0] ? T.lobby[0] : f));
      const arrow = T.dir === "rtl" ? "←" : "→";
      small.hidden = !next.length;
      small.textContent = `${arrow}${next.join("·")}`;
      // Many cars make narrow chips: show fewer next stops rather than a cut one.
      while (next.length > 1 && small.scrollWidth > small.clientWidth) {
        next.pop();
        small.textContent = `${arrow}${next.join("·")}`;
      }
    });
  }

  // The address bar follows the view, so a refresh opens what is on screen: Live with its settings,
  // or the replay's scenario, method and tab. The time is left out (it moves every frame).
  function syncUrl() {
    const url = new URL(shareUrl());
    url.searchParams.delete("t");
    url.searchParams.delete("tour");
    if (params.get("tour") === "0") url.searchParams.set("tour", "0");
    history.replaceState(null, "", url);
  }

  // The current view as a link: scenario, method, time, selection, tab and language.
  function shareUrl() {
    const url = new URL(location.origin + location.pathname);
    if (ui.mode === "live") {
      const o = lv.opts;
      url.searchParams.set("tab", "live");
      url.searchParams.set("lb", String(o.building));
      url.searchParams.set("lp", o.profile);
      url.searchParams.set("lr", String(o.load));
      url.searchParams.set("lk", String(o.k));
      if (o.compare) url.searchParams.set("lc", o.baseline);
      if (lang !== "he") url.searchParams.set("lang", lang);
      url.searchParams.set("tour", "0");
      return url.toString();
    }
    if (data.base) url.searchParams.set("run", data.base);
    if (data.compare && run.strategy !== data.compare.proposed) url.searchParams.set("m", run.strategy);
    url.searchParams.set("t", (Math.round(play.t / 100) / 10).toString());
    if (ui.sel) url.searchParams.set(ui.sel.kind === "p" ? "req" : "car", ui.sel.id);
    if (ui.tab !== "why") url.searchParams.set("tab", ui.tab);
    if (lang !== "he") url.searchParams.set("lang", lang);
    url.searchParams.set("tour", "0");
    return url.toString();
  }

  function openShare() {
    const link = shareUrl();
    $("modal-title").textContent = T.shareTitle;
    const body = $("modal-body");
    body.innerHTML = "";
    const box = el("div", "share");
    const field = el("input", "mono");
    field.value = link;
    field.readOnly = true;
    field.dir = "ltr";
    const copy = el("button", "primary", T.copy);
    copy.type = "button";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(link);
      } catch (err) {
        field.select();
        document.execCommand("copy");
      }
      copy.textContent = T.copied;
    });
    box.append(el("p", "note", T.shareLead), field, copy);
    body.append(box);
    $("modal").hidden = false;
    field.select();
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
      const out = L.carStatusAt(car, play.t).out;
      const where = out ? `${T.carOut} · ${floorName(Math.round(s.floor))}` : target !== null ? T.carMoving(floorName(target)) : floorName(Math.round(s.floor));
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
    pane.append(journeyList(d));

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

  function journeyList(d) {
    const ul = el("ol", "journey");
    ul.title = T.journeyHint;
    for (const s of L.journey(run.rows, run.records, d.request_id)) {
      const label = s.kind === "bounce" ? T.journey.bounce(s.car, floorName(s.floor), T.bounceWhy[s.reason] || s.reason) : T.journey[s.kind](s.car);
      const b = el("button", s.kind === "bounce" ? "bounce" : "");
      if ((s.kind === "call" || s.kind === "retry") && s.id === d.request_id) b.classList.add("now");
      b.type = "button";
      const time = el("time", "", clock(s.t));
      time.dir = "ltr";
      b.append(time, el("span", "", label));
      b.addEventListener("click", () => {
        setPlaying(false);
        seek(s.t + 1);
        if (!ui.sel || ui.sel.kind !== "p" || ui.sel.id !== L.baseId(d.request_id)) select({ kind: "p", id: L.baseId(d.request_id) });
      });
      const li = el("li");
      li.append(b);
      ul.append(li);
    }
    return ul;
  }

  // ---------- comparison ----------
  function renderCompare() {
    const pane = $("pane-compare");
    pane.innerHTML = "";
    if (!comparable()) {
      pane.append(el("p", "lead", T.cmpNone));
      return;
    }
    if (single()) {
      renderSingle(pane);
      return;
    }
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
    T.cmpCols.forEach((c, k) => head.append(el("th", k ? "n" : "", c)));
    tbl.append(head);
    const addRow = (cls, name, tag, total, cells) => {
      const tr = el("tr", cls);
      const td = el("td", "", name);
      if (tag) td.append(el("em", "tag", tag));
      const bar = el("div", "mini");
      const fill = el("i");
      fill.style.width = `${(100 * total) / max}%`;
      bar.append(fill);
      td.append(bar);
      tr.append(td, el("td", "n", `${total.toFixed(1)} ${T.s}`));
      for (const c of cells) tr.append(el("td", "n", c));
      tbl.append(tr);
      return tr;
    };
    for (const r of runs) {
      const cls = [r.strategy === cmp.proposed ? "ours" : "", r.strategy === run.strategy ? "sel" : ""].join(" ").trim();
      const cells = [`${r.total_s.p95.toFixed(1)} ${T.s}`, `${r.wait_s.mean.toFixed(1)} ${T.s}`, r.stops === undefined ? "–" : String(r.stops)];
      const tr = addRow(cls, methodName(r.strategy), r.strategy === cmp.proposed ? T.ours : "", r.total_s.mean, cells);
      tr.style.cursor = "pointer";
      tr.addEventListener("click", () => switchMethod(r.strategy));
    }
    addRow("limit", T.limit, "", limit, ["–", `0.0 ${T.s}`, "–"]).title = T.limitNote;
    pane.append(tbl, el("p", "note limit-note", T.limitNote));

    const ev = data.evidence && data.evidence.experiment;
    if (ev) {
      const line = el("div", "winline");
      line.append(el("span", "", T.cmpWinsShort(ev.cells)));
      for (const v of ev.versus) {
        const chip = el("span", "chip");
        chip.append(el("b", "", `${v.won}/${ev.cells}`), ` ${methodName(v.strategy)}`);
        line.append(chip);
      }
      pane.append(line);
    }
  }

  function renderSingle(pane) {
    pane.append(el("p", "lead", T.singleLead), el("p", "", T.singleText));
    const twin = data.twin;
    if (!twin) return;
    const ours = data.compare.runs[0];
    const t = twin.runs.find((r) => r.strategy === twin.proposed);
    const tbl = el("table", "tbl");
    const head = el("tr");
    T.singleCols.forEach((c, k) => head.append(el("th", k ? "n" : "", c)));
    tbl.append(head);
    for (const [name, r, cls] of [[T.singleOne, ours, "sel"], [T.singleTwin(twin.cars), t, "ours"]]) {
      const tr = el("tr", cls);
      tr.append(el("td", "", name), el("td", "n", `${r.total_s.mean.toFixed(1)} ${T.s}`), el("td", "n", `${r.wait_s.mean.toFixed(1)} ${T.s}`));
      tbl.append(tr);
    }
    const go = el("button", "ghost", T.singleGo(twin.cars));
    go.type = "button";
    go.style.marginTop = "10px";
    go.addEventListener("click", () => switchScenario(data.scenario.twin));
    pane.append(tbl, go);
  }

  function sci(p) {
    if (p >= 0.001) return p.toFixed(3);
    const e = Math.floor(Math.log10(p));
    const sup = String(e).replace(/-/g, "⁻").replace(/\d/g, (d) => "⁰¹²³⁴⁵⁶⁷⁸⁹"[d]);
    return `${(p / Math.pow(10, e)).toFixed(1)}×10${sup}`;
  }

  function openModal() {
    $("modal-title").textContent = T.cmpFull;
    const body = $("modal-body");
    body.innerHTML = "";
    const cmp = data.compare;
    const tbl = el("table", "tbl");
    const head = el("tr");
    T.cmpFullCols.forEach((c, k) => head.append(el("th", k ? "n" : "", c)));
    tbl.append(head);
    for (const r of [...cmp.runs].sort((a, b) => a.total_s.mean - b.total_s.mean)) {
      const tr = el("tr", r.strategy === cmp.proposed ? "ours" : "");
      const td = el("td", "", methodName(r.strategy));
      if (r.strategy === cmp.proposed) td.append(el("em", "tag", T.ours));
      tr.append(td);
      for (const v of [r.total_s.mean, r.total_s.p95, r.wait_s.mean]) tr.append(el("td", "n", `${v.toFixed(1)} ${T.s}`));
      tr.append(el("td", "n", r.stops === undefined ? "–" : String(r.stops)), el("td", "n", String(r.delivered)));
      tbl.append(tr);
    }
    const lim = el("tr", "limit");
    lim.append(el("td", "", T.limit), el("td", "n", `${(L.nonStopMs(run.times, run.cars) / 1000).toFixed(1)} ${T.s}`), el("td", "n", "–"), el("td", "n", `0.0 ${T.s}`), el("td", "n", "–"), el("td", "n", "–"));
    tbl.append(lim);
    body.append(tbl, el("p", "note", T.limitNote));
    const ev = data.evidence && data.evidence.experiment;
    if (ev) {
      const wins = el("div", "wins");
      for (const v of ev.versus) {
        const w = el("div", "win");
        w.append(el("b", "", `${v.won}/${ev.cells}`), el("span", "", T.cmpWins(v.won, ev.cells, methodName(v.strategy))));
        wins.append(w);
      }
      const det = el("details", "tech");
      det.append(el("summary", "", T.tech));
      for (const v of ev.versus) {
        const line = el("p", "note", `${methodName(v.strategy)} · ${T.cmpP} `);
        const num = el("bdi", "", `p = ${sci(v.p_value)}`);
        num.dir = "ltr";
        line.append(num);
        det.append(line);
      }
      body.append(el("h3", "wins-head", T.cmpWinsHead(ev.cells)), wins, el("p", "note", T.cmpWinsNote), det);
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
    const { kinds, answered, mismatches: diff } = L.boardSummary(board);
    const tiles = el("div", "tiles");
    const tile = (cls, v, label) => {
      const t = el("div", `tile ${cls}`);
      const b = el("b");
      const iso = el("bdi", "", v);
      iso.dir = "ltr";
      b.append(iso);
      t.append(b, el("span", "", label));
      tiles.append(t);
    };
    tile("", answered.toLocaleString(lang === "he" ? "he-IL" : "en-US"), T.boardSame);
    tile(diff ? "bad" : "good", String(diff), T.boardDiff);
    if (kinds.tcp && kinds.tcp.compute_us) tile("", T.boardMs((kinds.tcp.compute_us / 1000).toFixed(1)), T.boardCompute);
    pane.append(tiles);
    const rows = el("table", "tbl targets");
    for (const k of ["loopback", "host", "mock", "tcp"]) {
      const g = kinds[k];
      if (!g) continue;
      const r = el("tr");
      // Each part in its own bdi: the Latin names must not pull the counts out of the Hebrew order.
      const name = el("td");
      name.append(el("bdi", "", T.boardRows[k]));
      const res = el("td", `n ${g.complete ? "ok" : g.mismatches ? "bad" : ""}`);
      res.append(el("bdi", "", `${g.complete ? "✓ " : ""}${T.boardAnswered(g.answered.toLocaleString(), g.compared.toLocaleString())}`));
      if (g.answered < g.compared) res.append(" · ", el("bdi", "", T.boardTimeouts(g.compared - g.answered)));
      if (g.mismatches) res.append(" · ", el("bdi", "", T.boardMismatches(g.mismatches)));
      r.append(name, res);
      rows.append(r);
    }
    pane.append(rows);
    if (kinds.tcp && kinds.tcp.answered < kinds.tcp.compared && !kinds.tcp.mismatches) pane.append(el("p", "note", T.boardTimeoutNote));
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
    c.roundRect(x, y, w, h, Math.max(0, Math.min(r, h / 2, w / 2)));
  }

  function hash(a, b) {
    let h = (a * 374761393 + b * 668265263) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  }

  function idNum(id) {
    const m = /(\d+)/.exec(id);
    return m ? Number(m[1]) : 0;
  }

  const SKIN = {
    fresh: ["#2DD4BF", "#7DEBDD"],
    long: ["#F5B544", "#F9D38C"],
    late: ["#F2626B", "#F7A0A5"],
    out: ["#4ADE80", "#9AF0B8"],
  };
  const METAL = "#9FB3BF";

  // Sim-time length of a display animation: a fixed wall-clock length at the current speed.
  function animMs(wallMs) {
    return reduced ? 0 : wallMs * Math.max(1, play.speed);
  }

  function layout(W, H) {
    const rtl = T.dir === "rtl";
    const n = run.floors.length;
    const top = H < 360 ? 48 : 54;
    const bottom = H < 360 ? 18 : 22;
    const rowH = (H - top - bottom) / n;
    const hi = run.floors[n - 1];
    const numW = 26;
    const uB = 8 + numW + 6;
    const roomsW = Math.max(54, Math.min(118, W * 0.14));
    const uEnd = W - 10;
    const uRooms = uEnd - roomsW;
    const cw = (uRooms - uB - 4) / run.cars.length;
    const sw = Math.max(18, Math.min(54, cw * 0.48));
    return {
      W, H, rtl, n, top, bottom, rowH, hi, numW, uB, uEnd, uRooms, roomsW, cw, sw,
      s: Math.max(0.55, Math.min(1.6, rowH / 22)),
      X: (u, w = 0) => (rtl ? W - u - w : u),
      dir: rtl ? 1 : -1, // real-x direction from the landing toward the shaft door
      yTop: (f) => top + (hi - f) * rowH,
      shaftU: (i) => uB + i * cw,
      landU: (i) => uB + i * cw + sw + 2,
    };
  }

  function drawScene(now) {
    const [W, H] = sizeCanvas(canvas, ctx);
    const g = layout(W, H);
    const { X, rowH, top, yTop, sw, s } = g;
    ui.layout = g;
    ui.hits = [];
    ui.pos = new Map();
    const sel = ui.sel;
    const focusCar = sel && sel.kind === "car" ? sel.id : sel && sel.kind === "p" ? selectedCar() : null;
    const pulse = reduced ? 0.5 : (Math.sin(now / 318) + 1) / 2;
    const lowest = run.floors[0];
    const ground = top + g.n * rowH;
    const states = run.cars.map((c) => L.carStateAt(c, play.t));
    const prevs = run.cars.map((c) => L.carStateAt(c, Math.max(0, play.t - 250)));

    drawEnvelope(g, ground, now);

    // shafts: glass tube, rails, a landing door frame per floor, cable
    run.cars.forEach((car, i) => {
      const st = states[i];
      const x = X(g.shaftU(i), sw);
      ctx.globalAlpha = focusCar && focusCar !== car.id ? 0.35 : 1;
      ctx.fillStyle = C.glass;
      rr(ctx, x, top - 2, sw, g.n * rowH + 2, 5);
      ctx.fill();
      ctx.strokeStyle = C.glassLine;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = "rgba(148,197,214,0.15)";
      ctx.fillRect(x + 2.5, top, 1, g.n * rowH);
      ctx.fillRect(x + sw - 3.5, top, 1, g.n * rowH);
      const standing = st.mode !== "moving" ? Math.round(st.floor) : null;
      const edge = g.rtl ? x : x + sw; // the landing side of the shaft
      for (const f of run.floors) {
        if (!car.floors.includes(f)) {
          ctx.fillStyle = "rgba(0,0,0,0.3)";
          ctx.fillRect(x, yTop(f), sw, rowH);
          continue;
        }
        const lit = f === standing && st.mode !== "out";
        ctx.fillStyle = lit ? `rgba(45,212,191,${0.5 + 0.5 * st.door})` : "rgba(148,197,214,0.16)";
        ctx.fillRect(edge - 1, yTop(f) + rowH * 0.2, 2, rowH * 0.74);
      }
      const cabTop = yTop(st.floor) + rowH - 2 - Math.min(rowH * 0.85, (sw - 8) * 1.5);
      ctx.strokeStyle = "rgba(159,179,191,0.6)";
      ctx.beginPath();
      ctx.moveTo(x + sw / 2, top - 4);
      ctx.lineTo(x + sw / 2, cabTop);
      ctx.stroke();
      ctx.globalAlpha = 1;
    });

    drawMachineRoom(g, states);
    drawPeople(g, now, focusCar, pulse);
    if (sel && sel.kind === "p") drawPath(g, states);

    run.cars.forEach((car, i) => drawCar(g, car, i, states[i], prevs[i], focusCar, pulse));

    // floor numbers and car names
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const f of run.floors) {
      const cy = yTop(f) + rowH / 2;
      const cx = X(8 + g.numW / 2);
      const r = Math.max(0, Math.min(10, rowH / 2 - 1)); // the stage is tiny for a frame on load
      ctx.strokeStyle = "rgba(148,197,214,0.25)";
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = C.ink2;
      ctx.font = `500 ${rowH < 17 ? 9 : 11}px Rubik, system-ui, sans-serif`;
      ctx.fillText(f === lowest ? T.lobby[0] : String(f), cx, cy + 0.5);
    }
    ctx.font = "500 10px 'JetBrains Mono', monospace";
    run.cars.forEach((car, i) => {
      ctx.fillStyle = focusCar === car.id ? C.accent : ui.mode === "live" ? liveHue(i) : C.muted;
      ctx.fillText(car.id, X(g.shaftU(i) + sw / 2), ground + 12);
    });
  }

  function drawEnvelope(g, ground, now) {
    const { X, rowH, top, yTop, W } = g;
    const bx = X(g.uB - 4, g.uEnd - g.uB + 4);
    const bw = g.uEnd - g.uB + 4;
    // ground and horizon glow
    const glow = ctx.createLinearGradient(0, ground, 0, g.H);
    glow.addColorStop(0, "rgba(45,212,191,0.10)");
    glow.addColorStop(1, "rgba(45,212,191,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, ground, W, g.H - ground);
    ctx.fillStyle = "rgba(148,197,214,0.35)";
    ctx.fillRect(0, ground, W, 1.5);
    // body
    const body = ctx.createLinearGradient(0, top, 0, ground);
    body.addColorStop(0, "rgba(45,212,191,0.07)");
    body.addColorStop(1, "rgba(148,197,214,0.035)");
    ctx.fillStyle = body;
    ctx.fillRect(bx, top - 4, bw, ground - top + 4);
    ctx.strokeStyle = "rgba(148,197,214,0.3)";
    ctx.strokeRect(bx + 0.5, top - 4 + 0.5, bw - 1, ground - top + 3);
    // roof slab and railing over the rooms
    ctx.fillStyle = "rgba(148,197,214,0.35)";
    ctx.fillRect(bx, top - 6, bw, 2.5);
    const rx = X(g.uRooms, g.roomsW);
    ctx.fillStyle = "rgba(148,197,214,0.28)";
    ctx.fillRect(rx, top - 13, g.roomsW, 1);
    for (let px = 0; px <= g.roomsW; px += 7) ctx.fillRect(rx + px, top - 13, 1, 7);
    // slabs
    for (const f of run.floors) {
      ctx.fillStyle = "rgba(148,197,214,0.22)";
      ctx.fillRect(bx, yTop(f) + rowH - 2, bw, 2);
    }
    // rooms: lit windows, lobby with glass doors
    const lowest = run.floors[0];
    const cols = Math.max(2, Math.floor((g.roomsW - 8) / 14));
    const ww = (g.roomsW - 8) / cols - 4;
    const epoch = Math.floor(play.t / 45000);
    const maxCalls = Math.max(1, ...Object.values(run.callsByFloor));
    // Load bars end before the lobby's glass doors, on every floor alike so they compare.
    const doorW = 2 * (Math.max(6, Math.min(12, rowH * 0.45)) + 1) + 6;
    const barMax = g.roomsW - 8 - doorW;
    for (const f of run.floors) {
      const y = yTop(f);
      if (f === lowest) {
        drawLobby(g, y);
      } else {
        for (let c = 0; c < cols; c++) {
          const r = hash(f * 31 + c, epoch + (c % 3));
          const lit = r < 0.52;
          const warm = hash(c + 7, f) < 0.6;
          ctx.fillStyle = lit ? (warm ? "rgba(255,214,140,0.42)" : "rgba(45,212,191,0.32)") : "rgba(255,255,255,0.05)";
          rr(ctx, X(g.uRooms + 6 + c * (ww + 4), ww), y + rowH * 0.18, ww, rowH * 0.58, 1.5);
          ctx.fill();
        }
      }
      if (ui.layers) {
        const k = run.callsByFloor[f] || 0;
        if (k) {
          const w = (barMax * k) / maxCalls;
          ctx.fillStyle = "rgba(245,181,68,0.55)";
          rr(ctx, X(g.uRooms + 4, w), y + rowH * 0.3, w, rowH * 0.4, 2);
          ctx.fill();
          // The busiest floor's bar fills the rooms: its count goes inside the bar's end.
          const inside = w + 20 > barMax + 4;
          ctx.fillStyle = inside ? "#04161a" : C.ink;
          ctx.font = "500 10px 'JetBrains Mono', monospace";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(k), X(g.uRooms + 4 + (inside ? w - 10 : w + 10)), y + rowH / 2);
        }
      }
    }
  }

  function drawLobby(g, y) {
    const { X, rowH } = g;
    const x = X(g.uRooms + 2, g.roomsW - 2);
    ctx.fillStyle = "rgba(45,212,191,0.12)";
    ctx.fillRect(x, y + 2, g.roomsW - 2, rowH - 4);
    ctx.fillStyle = "rgba(148,197,214,0.5)";
    ctx.fillRect(x, y + 1, g.roomsW - 2, 1.5);
    const dw = Math.max(6, Math.min(12, rowH * 0.45));
    for (let k = 0; k < 2; k++) {
      const dx = X(g.uEnd - 4 - (k + 1) * (dw + 1), dw);
      ctx.fillStyle = "rgba(125,235,221,0.22)";
      ctx.fillRect(dx, y + rowH * 0.18, dw, rowH * 0.78);
      ctx.strokeStyle = "rgba(125,235,221,0.75)";
      ctx.strokeRect(dx + 0.5, y + rowH * 0.18 + 0.5, dw - 1, rowH * 0.78 - 2);
    }
  }

  function drawMachineRoom(g, states) {
    const { X, top, sw, cw } = g;
    const mx = X(g.uB, g.uRooms - g.uB - 4);
    const mw = g.uRooms - g.uB - 4;
    ctx.fillStyle = "#0D1920";
    rr(ctx, mx, top - 26, mw, 20, 4);
    ctx.fill();
    ctx.strokeStyle = "rgba(148,197,214,0.3)";
    ctx.stroke();
    run.cars.forEach((car, i) => {
      const st = states[i];
      const cx = X(g.shaftU(i) + sw / 2);
      const cy = top - 16;
      const r = Math.min(6, sw / 4);
      ctx.strokeStyle = METAL;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();
      const a = -st.floor * 1.6;
      ctx.beginPath();
      for (let k = 0; k < 3; k++) {
        const t = a + (k * Math.PI * 2) / 3;
        ctx.moveTo(cx, cy);
        ctx.lineTo(cx + Math.cos(t) * r, cy + Math.sin(t) * r);
      }
      ctx.stroke();
      ctx.lineWidth = 1;
      // LED floor display above the machine room
      const lw = Math.min(cw - 6, 38);
      const lx = cx - lw / 2;
      const ly = top - 46;
      ctx.fillStyle = "#04110F";
      rr(ctx, lx, ly, lw, 15, 3);
      ctx.fill();
      ctx.strokeStyle = "rgba(45,212,191,0.35)";
      ctx.stroke();
      const f = Math.round(st.floor);
      const arrow = st.mode === "moving" ? (carTargetOf(car, st) > st.floor ? "▲" : "▼") : "";
      ctx.fillStyle = st.mode === "out" ? C.bad : C.accent;
      ctx.font = "500 10px 'JetBrains Mono', monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      // Narrow shafts (six cars on a phone, or a comparison) get a shorter text, then a smaller one,
      // so neighbouring displays never run into each other.
      const label = String(f === run.floors[0] ? T.lobby[0] : f);
      const fits = (s) => ctx.measureText(s).width <= lw - 4;
      const text = [arrow ? `${label} ${arrow}` : label, `${label}${arrow}`, label].find(fits) || label;
      if (!fits(text)) ctx.font = "500 8px 'JetBrains Mono', monospace";
      ctx.fillText(text, cx, ly + 8);
    });
  }

  function carTargetOf(car) {
    const t = carTarget(car);
    return t === null ? 0 : t;
  }

  function drawCar(g, car, i, st, prev, focusCar, pulse) {
    const { X, rowH, yTop, sw, s } = g;
    const w = sw - 8;
    const h = Math.min(rowH * 0.85, w * 1.5);
    const x = X(g.shaftU(i) + 4, w);
    const y = yTop(st.floor) + rowH - 2 - h;
    const faded = ui.sel && focusCar !== car.id;
    const out = st.mode === "out";
    const speed = Math.abs(st.floor - prev.floor) / 0.25;
    ctx.globalAlpha = faded ? 0.35 : 1;
    if (st.mode === "moving") {
      const dir = Math.sign(st.floor - prev.floor) || 1;
      const len = rowH * 0.7;
      const ty = dir > 0 ? y + h : y - len;
      const tg = ctx.createLinearGradient(0, dir > 0 ? y + h : y, 0, dir > 0 ? y + h + len : y - len);
      tg.addColorStop(0, "rgba(45,212,191,0.18)");
      tg.addColorStop(1, "rgba(45,212,191,0)");
      ctx.fillStyle = tg;
      ctx.fillRect(x + 2, ty, w - 4, len);
      if (speed > 0.45 && !reduced) {
        ctx.strokeStyle = "rgba(159,179,191,0.22)";
        rr(ctx, x, y - 1.5 * dir, w, h, 4);
        ctx.stroke();
        rr(ctx, x, y - 3 * dir, w, h, 4);
        ctx.stroke();
      }
    }
    // interior: warm light when the doors are open
    const inner = { x: x + 2, y: y + 2, w: w - 4, h: h - 4 };
    const hue = ui.mode === "live" ? liveHue(i) : null;
    ctx.fillStyle = out ? (hue ? "#3A1D22" : "#2A3338") : "#16222A";
    rr(ctx, x, y, w, h, 4);
    ctx.fill();
    if (st.door > 0 && !out) {
      ctx.fillStyle = `rgba(255,227,168,${0.55 * Math.min(1, st.door * 1.5)})`;
      ctx.fillRect(inner.x, inner.y, inner.w, inner.h);
      if (st.door > 0.25 && st.persons > 0) drawHeads(inner, st.persons, s);
    }
    // door leaves sliding sideways from a center seam
    const half = (inner.w / 2) * (1 - (out ? 0 : st.door));
    if (half > 0.3) {
      const lg = ctx.createLinearGradient(0, inner.y, 0, inner.y + inner.h);
      lg.addColorStop(0, out ? "#5A6168" : "#5B6B76");
      lg.addColorStop(1, out ? "#3B4045" : "#3A4750");
      ctx.fillStyle = lg;
      ctx.fillRect(inner.x, inner.y, half, inner.h);
      ctx.fillRect(inner.x + inner.w - half, inner.y, half, inner.h);
      if (out) hazard(inner);
      ctx.fillStyle = "rgba(6,16,20,0.8)";
      if (half >= inner.w / 2 - 0.5) ctx.fillRect(inner.x + inner.w / 2 - 0.5, inner.y, 1, inner.h);
    }
    // occupancy bar
    const fill = Math.min(1, st.persons / car.capacity);
    if (fill > 0) {
      ctx.fillStyle = hue || (fill > 0.8 ? C.wait : C.accent);
      ctx.fillRect(inner.x + 1, y + h - 3.5, (inner.w - 2) * fill, 1.6);
    }
    // metal frame with a top highlight; arrow in the top strip while moving
    ctx.strokeStyle = out ? (hue ? C.bad : "#6B7780") : hue || METAL;
    ctx.lineWidth = 2;
    rr(ctx, x, y, w, h, 4);
    ctx.stroke();
    ctx.lineWidth = 1;
    ctx.fillStyle = "#D6E2E8";
    ctx.fillRect(x + 3, y + 0.5, w - 6, 1);
    if (st.mode === "moving" && h > 9) {
      const up = st.floor > prev.floor;
      const ax = x + w / 2;
      const ay = y + 3.2;
      ctx.fillStyle = C.accent;
      ctx.beginPath();
      ctx.moveTo(ax, up ? ay - 1.6 : ay + 1.6);
      ctx.lineTo(ax - 2.2, up ? ay + 1.2 : ay - 1.2);
      ctx.lineTo(ax + 2.2, up ? ay + 1.2 : ay - 1.2);
      ctx.closePath();
      ctx.fill();
    }
    if (out) wrench(x + w / 2, y - 7);
    ctx.globalAlpha = 1;
    if (focusCar === car.id) {
      ctx.strokeStyle = `rgba(45,212,191,${0.35 + 0.5 * pulse})`;
      ctx.lineWidth = 2;
      rr(ctx, x - 3 - pulse * 2, y - 3 - pulse * 2, w + 6 + pulse * 4, h + 6 + pulse * 4, 7);
      ctx.stroke();
      ctx.lineWidth = 1;
    }
    ui.hits.push({ kind: "car", id: car.id, x: X(g.shaftU(i), sw), y: y - 2, w: sw, h: h + 4 });
  }

  function drawHeads(inner, persons, s) {
    const r = Math.max(1.3, 1.9 * s);
    const per = Math.max(1, Math.floor(inner.w / (2 * r + 1.5)));
    const shown = Math.min(persons, 6, per * 2);
    ctx.fillStyle = "#3A2A12";
    for (let k = 0; k < shown; k++) {
      const row = Math.floor(k / per);
      const col = k % per;
      const cx = inner.x + 1.5 + r + col * (2 * r + 1.5);
      const cy = inner.y + inner.h * (row ? 0.62 : 0.34);
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fill();
    }
    if (persons > shown) {
      ctx.fillStyle = "#3A2A12";
      ctx.font = `700 ${Math.max(7, Math.round(8 * s))}px Rubik, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(`+${persons - shown}`, inner.x + inner.w / 2, inner.y + inner.h * 0.86);
    }
  }

  function hazard(inner) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(inner.x, inner.y, inner.w, inner.h);
    ctx.clip();
    for (let k = -inner.h; k < inner.w + inner.h; k += 6) {
      ctx.fillStyle = (k / 6) % 2 === 0 ? "rgba(242,98,107,0.85)" : "rgba(245,181,68,0.85)";
      ctx.beginPath();
      ctx.moveTo(inner.x + k, inner.y + inner.h);
      ctx.lineTo(inner.x + k + 3, inner.y + inner.h);
      ctx.lineTo(inner.x + k + 3 + inner.h, inner.y);
      ctx.lineTo(inner.x + k + inner.h, inner.y);
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
  }

  // ---------- people ----------
  function personSize(g, id) {
    return Math.max(11 + (idNum(id) % 3), g.s * (12 + (idNum(id) % 4)));
  }

  function drawPeople(g, now, focusCar, pulse) {
    const { X, rowH, yTop, sw } = g;
    const t = play.t;
    const order = L.queueOrder(run.intervals, t);
    const counts = new Map();
    for (const w of run.intervals) {
      if (w.from <= t && t < w.to) counts.set(`${w.floor}|${w.car}`, (counts.get(`${w.floor}|${w.car}`) || 0) + 1);
    }
    const lowest = run.floors[0];
    const pw = Math.max(7, 8 * g.s);
    // Labels ("↑12·E2") need room: full ones on wide landings, destination only on narrower
    // ones, the queue head only on narrow ones, and none on short floors (hover still works).
    const landW = g.cw - sw - 4;
    // Tags by room on the landing: all with the car, all with the floor, the first in line only, or
    // none at all when even one tag would cover the next shaft (six cars on a phone).
    const labels = rowH < 18 ? "none" : landW >= 4 * 40 + 4 ? "full" : landW >= 4 * 24 + 4 ? "dest" : landW >= 26 ? "head" : "none";
    const pitch = labels === "full" ? 40 : labels === "dest" ? 24 : pw + 3;
    const slotX = (i, k) => X(g.landU(i) + 2 + k * pitch + pw / 2);
    const entranceX = (f) => X(f === lowest ? g.uEnd - 2 : g.uRooms + 4);
    const walk = animMs(600);
    const board = animMs(300);
    const alight = animMs(400);
    const legs = reduced ? 0 : Math.floor(now / 167) % 2;
    const chips = new Map();

    for (const w of run.intervals) {
      if (t < w.from) continue;
      const i = run.cars.findIndex((c) => c.id === w.car);
      if (i < 0) continue;
      const feet = yTop(w.floor) + rowH - 2;
      const h = personSize(g, w.base);
      let x;
      let moving = false;
      let alpha = 1;
      let slot = -1;
      let walkingIn = false;
      if (t >= w.to) {
        if (!w.picked || t >= w.to + board) continue;
        const k = board ? (t - w.to) / board : 1;
        const from = slotX(i, 0);
        const to = X(g.shaftU(i) + sw / 2);
        x = from + (to - from) * k;
        alpha = 1 - k * 0.6;
        moving = true;
      } else {
        const k = order.get(w.id) || 0;
        if (k >= 4) {
          chips.set(`${w.floor}|${w.car}`, { i, f: w.floor, n: counts.get(`${w.floor}|${w.car}`) - 4 });
          continue;
        }
        const dur = Math.min(walk, (w.to - w.from) * 0.5);
        const target = slotX(i, k);
        slot = k;
        if (dur > 0 && t < w.from + dur) {
          const e = (t - w.from) / dur;
          const start = entranceX(w.floor);
          x = start + (target - start) * e;
          moving = true;
          walkingIn = true;
        } else {
          x = target + (reduced ? 0 : Math.sin(now / 318 + idNum(w.base)) * 0.5);
        }
      }
      const waited = t - w.call;
      const tone = L.waitTone(waited);
      const chosen = ui.sel && ui.sel.kind === "p" && ui.sel.id === w.base;
      const mine = focusCar && w.car === focusCar;
      ctx.globalAlpha = alpha * (ui.sel && !chosen && !mine ? 0.35 : 1);
      // Live: grey while walking up to the landing, then the colour of the car they were given.
      const skin = ui.mode === "live" ? (walkingIn ? GREY : liveSkin(i)) : SKIN[tone];
      drawPerson(x, feet, h, skin, idNum(w.base) % 3, moving ? legs : -1, g.dir, chosen);
      if (waited > 90000 && t < w.to) bang(x, feet - h - 4 * g.s);
      else if (slot >= 0 && !moving && labels !== "none" && (labels !== "head" || slot === 0)) {
        const dst = w.dst === run.floors[0] ? T.lobby[0] : String(w.dst);
        const text = `${w.dst > w.floor ? "↑" : "↓"}${dst}${labels === "full" ? `·${w.car}` : ""}`;
        ctx.font = "600 9px 'JetBrains Mono', monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "bottom";
        ctx.direction = "ltr";
        ctx.lineWidth = 3;
        ctx.strokeStyle = "#061014";
        ctx.strokeText(text, x, feet - h - 2);
        ctx.fillStyle = skin[1];
        ctx.fillText(text, x, feet - h - 2);
        ctx.lineWidth = 1;
        ctx.direction = "inherit";
      }
      ctx.globalAlpha = 1;
      if (chosen) halo(x, feet - h / 2, h * 0.75 + pulse * 3, pulse);
      ui.pos.set(w.base, { x, y: feet - h / 2 });
      ui.hits.push({ kind: "p", id: w.base, w: Math.max(20, h), h: Math.max(24, h + 4), x: x - Math.max(20, h) / 2, y: feet - Math.max(24, h + 4) + 2, data: w });
    }

    for (const c of chips.values()) {
      const x = slotX(c.i, 4);
      const y = yTop(c.f) + rowH / 2;
      const label = `+${c.n}`;
      ctx.font = `600 ${Math.max(8, Math.round(9 * g.s))}px Rubik, sans-serif`;
      const tw = ctx.measureText(label).width + 6;
      ctx.fillStyle = "rgba(245,181,68,0.2)";
      rr(ctx, x - tw / 2, y - 6, tw, 12, 6);
      ctx.fill();
      ctx.fillStyle = C.wait;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, x, y + 0.5);
    }

    // walking out at the destination, fading to green
    if (alight > 0) {
      for (const d of run.drops) {
        if (t < d.t || t >= d.t + alight) continue;
        const i = run.cars.findIndex((c) => c.id === d.car);
        if (i < 0) continue;
        const k = (t - d.t) / alight;
        const from = X(g.shaftU(i) + sw / 2);
        const to = from - g.dir * (g.cw * 0.9);
        ctx.globalAlpha = (1 - k) * (ui.sel && ui.sel.id !== d.base ? 0.35 : 1);
        drawPerson(from + (to - from) * k, yTop(d.floor) + rowH - 2, personSize(g, d.base), SKIN.out, idNum(d.base) % 3, legs, -g.dir, false);
        ctx.globalAlpha = 1;
      }
    }
  }

  // A flat signage pictogram: head, trapezoid body, two legs; variant 0 bag, 1 coat, 2 backpack.
  function drawPerson(x, feet, h, colors, variant, legPhase, face, selected) {
    const k = h / 14;
    const bw = 6 * k;
    const bh = 7 * k;
    const lh = 4 * k;
    const lw = 1.6 * k;
    const hr = 2.5 * k;
    const hip = feet - lh;
    const sh = hip - bh;
    const headY = sh - hr - 0.5 * k;
    const [body, head] = colors;
    ctx.lineWidth = selected ? 1.4 : 1;
    ctx.strokeStyle = selected ? "#FFFFFF" : "#061014";
    ctx.lineJoin = "round";
    const spread = legPhase === 1 ? 1.3 * k : legPhase === 0 ? 0.2 * k : 0.6 * k;
    ctx.fillStyle = body;
    ctx.fillRect(x - spread - lw, hip - 0.5, lw, lh + 0.5);
    ctx.fillRect(x + spread, hip - 0.5, lw, lh + 0.5);
    if (variant === 2) {
      ctx.fillStyle = head;
      rr(ctx, x - face * (bw / 2 + 1.4 * k) - 1.6 * k, sh + 1 * k, 3.2 * k, 4.6 * k, 1);
      ctx.fill();
      ctx.stroke();
    }
    const low = variant === 1 ? hip + 1.8 * k : hip;
    ctx.fillStyle = body;
    ctx.beginPath();
    ctx.moveTo(x - bw / 2, sh + 0.8 * k);
    ctx.quadraticCurveTo(x - bw / 2, sh, x - bw / 2 + 0.8 * k, sh);
    ctx.lineTo(x + bw / 2 - 0.8 * k, sh);
    ctx.quadraticCurveTo(x + bw / 2, sh, x + bw / 2, sh + 0.8 * k);
    ctx.lineTo(x + bw * 0.36, low);
    ctx.lineTo(x - bw * 0.36, low);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    if (variant === 0) {
      ctx.fillStyle = head;
      rr(ctx, x + face * (bw / 2 - 0.2 * k), hip - 2.4 * k, 2.4 * k * face, 2.6 * k, 0.8);
      ctx.fill();
    }
    ctx.fillStyle = head;
    ctx.beginPath();
    ctx.arc(x, headY, hr, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.lineWidth = 1;
  }

  function bang(x, y) {
    ctx.fillStyle = "#FFFFFF";
    ctx.beginPath();
    ctx.arc(x, y, 4.2, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = C.bad;
    ctx.font = "700 7px Rubik, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("!", x, y + 0.5);
  }

  function selectedCar() {
    const base = ui.sel.id;
    let car = null;
    for (const w of run.intervals) if (w.base === base && w.from <= play.t) car = w.car;
    const p = run.times.find((x) => x.id === base);
    if (p && p.pickup_ms <= play.t) car = p.car;
    return car;
  }

  function drawPath(g, states) {
    const { X, rowH, yTop, sw } = g;
    const base = ui.sel.id;
    const p = run.times.find((x) => x.id === base);
    const car = selectedCar();
    const i = run.cars.findIndex((c) => c.id === car);
    if (!p || i < 0 || play.t >= p.dropoff_ms) return;
    const cx = X(g.shaftU(i) + sw / 2);
    const riding = play.t >= p.pickup_ms;
    const fromY = riding ? yTop(states[i].floor) + rowH / 2 : yTop(p.src) + rowH / 2;
    const toY = yTop(p.dst) + rowH / 2;
    ctx.strokeStyle = "rgba(45,212,191,0.85)";
    ctx.setLineDash([4, 4]);
    ctx.lineDashOffset = reduced ? 0 : -performance.now() / 60;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    const at = ui.pos.get(base);
    if (!riding && at) {
      ctx.moveTo(at.x, fromY);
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
    ctx.strokeStyle = `rgba(255,255,255,${0.25 + 0.5 * (1 - a)})`;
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

  function hoverText(h) {
    if (h.kind === "p") {
      const w = h.data;
      return T.hoverP(h.id, floorName(w.floor), floorName(w.dst), Math.max(0, Math.round((play.t - w.call) / 1000)));
    }
    const car = run.cars.find((c) => c.id === h.id);
    const st = L.carStateAt(car, play.t);
    const target = st.mode === "moving" ? carTarget(car) : null;
    const where = st.mode === "out" ? T.carOut : target !== null ? T.carMoving(floorName(target)) : floorName(Math.round(st.floor));
    return T.whyCar(car.id, where, st.persons, car.capacity);
  }

  // ---------- timeline ----------
  function drawChart() {
    const [W, H] = sizeCanvas(chart, cctx);
    const rtl = T.dir === "rtl";
    const axis = 14;
    const plotH = H - axis - 6;
    // Live: the axis ends at now, and the bars count every call made, not only the delivered.
    const isLive = ui.mode === "live";
    const end = Math.max(1, isLive ? play.t : run.endMs);
    const X = (t) => (rtl ? W - (t / end) * W : (t / end) * W);
    const binMs = isLive ? L.tickStepMs(end, 60) : 60000;
    const bins = isLive ? liveBins(end, binMs) : run.bins;
    const maxBin = Math.max(1, ...bins);
    bins.forEach((k, i) => {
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
    const series = (isLive ? run.series.slice(0, Math.floor(end / 5000) + 1) : run.series).map((_, i, a) => {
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
    cctx.textAlign = "center";
    const hx = X(play.t);
    const tick = isLive ? L.tickStepMs(end, 8) : 120000;
    for (let t = 0; t <= end; t += tick) {
      const half = cctx.measureText(clock(t)).width / 2 + 1;
      const x = Math.max(half, Math.min(W - half, X(t)));
      if (Math.abs(x - hx) < half + 11) continue; // under the playhead's knob
      cctx.fillText(clock(t), x, 6 + plotH + 3);
    }
    for (const o of run.outages) {
      cctx.fillStyle = C.bad;
      cctx.beginPath();
      cctx.arc(X(o.from), 6 + plotH, 4, 0, Math.PI * 2);
      cctx.fill();
    }
    // Live: the engine runs a little ahead (ADR-0018); show nothing after now.
    if (ui.mode === "live") cctx.clearRect(rtl ? 0 : hx + 1, 0, rtl ? Math.max(0, hx - 1) : W, H);
    $("handle").style.left = `${hx}px`;
    $("handle").style.bottom = `${axis}px`;
    $("handle-label").textContent = clock(play.t);
    const legend = $("chart-legend");
    if (ui.mode === "live") {
      // Live: the playhead is always at the chart's end, so the legend moves to its start.
      const tr = $("track").getBoundingClientRect();
      const fr = legend.offsetParent.getBoundingClientRect();
      legend.style.insetInlineEnd = "auto";
      legend.style.insetInlineStart = `${Math.round(rtl ? fr.right - tr.right + 8 : tr.left - fr.left + 8)}px`;
      legend.classList.remove("covered");
      return;
    }
    legend.style.insetInlineEnd = "";
    legend.style.insetInlineStart = "";
    const lr = legend.getBoundingClientRect();
    const hr = $("handle-label").getBoundingClientRect();
    const covered = hr.left < lr.right + 6 && hr.right > lr.left - 6 && hr.top < lr.bottom + 4 && hr.bottom > lr.top - 4;
    legend.classList.toggle("covered", covered);
  }

  // ---------- per-car timeline (space-time chart) ----------
  const TL_SPAN = 180000;

  function tlGeometry(W, H) {
    const rtl = T.dir === "rtl";
    const span = Math.min(TL_SPAN, Math.max(1, run.endMs));
    const t0 = Math.max(0, Math.min(play.t - span * 0.65, run.endMs - span));
    const gutter = 30;
    const top = 8;
    const bottom = H - 24;
    const left = rtl ? 4 : gutter;
    const right = rtl ? W - gutter : W - 4;
    const lo = run.floors[0];
    const hi = run.floors[run.floors.length - 1];
    const X = (t) => {
      const k = (t - t0) / span;
      return rtl ? right - k * (right - left) : left + k * (right - left);
    };
    const T_ = (x) => t0 + (rtl ? (right - x) / (right - left) : (x - left) / (right - left)) * span;
    const Y = (f) => bottom - ((f - lo) / Math.max(1, hi - lo)) * (bottom - top);
    const F = (y) => lo + ((bottom - y) / (bottom - top)) * Math.max(1, hi - lo);
    return { rtl, span, t0, t1: t0 + span, left, right, top, bottom, X, T: T_, Y, F, gutter };
  }

  function tlPath(g, track, from, to) {
    tctx.beginPath();
    const a = Math.max(from, g.t0);
    const b = Math.min(to, g.t1);
    for (let t = a, first = true; t <= b + 1; t += track.step, first = false) {
      const tt = Math.min(t, b);
      const x = g.X(tt);
      const y = g.Y(L.trackFloorAt(track, tt));
      if (first) tctx.moveTo(x, y);
      else tctx.lineTo(x, y);
    }
  }

  function carColor(i) {
    return run.cars.length <= CAR_HUES.length ? CAR_HUES[i] : "rgba(148,164,174,0.7)";
  }

  function tlFocus() {
    const sel = ui.sel;
    if (!sel) return { car: null, steps: [] };
    if (sel.kind === "car") return { car: sel.id, steps: [] };
    return { car: null, steps: L.journey(run.rows, run.records, sel.id) };
  }

  function drawTimeline() {
    if (!run.tracks.length) return;
    const [W, H] = sizeCanvas(tl, tctx);
    const g = tlGeometry(W, H);
    const focus = tlFocus();
    const now = g.X(play.t);

    // floors and time grid
    const every = Math.max(1, Math.ceil(13 / ((g.bottom - g.top) / Math.max(1, run.floors.length - 1))));
    tctx.font = "11px 'JetBrains Mono', ui-monospace, monospace";
    tctx.direction = "ltr";
    tctx.textBaseline = "middle";
    tctx.textAlign = g.rtl ? "left" : "right";
    for (const f of run.floors) {
      const y = g.Y(f);
      tctx.strokeStyle = "rgba(148,197,214,0.07)";
      tctx.lineWidth = 1;
      tctx.beginPath();
      tctx.moveTo(g.left, y);
      tctx.lineTo(g.right, y);
      tctx.stroke();
      if ((f - run.floors[0]) % every === 0) {
        tctx.fillStyle = C.muted;
        tctx.fillText(f === run.floors[0] ? T.lobby[0] : String(f), g.rtl ? g.right + 6 : g.left - 6, y);
      }
    }
    tctx.textAlign = "center";
    tctx.textBaseline = "alphabetic";
    for (let s = Math.ceil(g.t0 / 30000) * 30000; s <= g.t1; s += 30000) {
      const x = g.X(s);
      const half = tctx.measureText(clock(s)).width / 2;
      if (x - half < g.left || x + half > g.right) continue;
      tctx.fillStyle = C.muted;
      tctx.fillText(clock(s), x, H - 5);
    }

    // still to come: dimmer
    const drawLayer = (alpha) => {
      tctx.globalAlpha = alpha;
      tctx.lineCap = "round";
      tctx.lineJoin = "round";
      run.cars.forEach((car, i) => {
        const tr = run.tracks[i];
        const color = carColor(i);
        const dim = focus.car !== null && focus.car !== car.id;
        tctx.globalAlpha = alpha * (dim ? 0.35 : 1);
        for (const o of run.outages) {
          if (o.car !== car.id || o.to < g.t0 || o.from > g.t1) continue;
          tlPath(g, tr, o.from, Math.min(o.to, run.endMs));
          tctx.strokeStyle = "rgba(242,98,107,0.28)";
          tctx.lineWidth = 12;
          tctx.stroke();
        }
        tlPath(g, tr, g.t0, g.t1);
        tctx.strokeStyle = color;
        tctx.lineWidth = focus.car === car.id ? 2.75 : 1.75;
        tctx.stroke();
        // doors open: the same line, drawn thick where the car stands with its doors open
        for (const s of tr.stops) {
          if (s.to < g.t0 || s.from > g.t1) continue;
          tctx.strokeStyle = color;
          tctx.lineWidth = 6;
          tctx.beginPath();
          tctx.moveTo(g.X(Math.max(s.from, g.t0)), g.Y(s.floor));
          tctx.lineTo(g.X(Math.min(s.to, g.t1)), g.Y(s.floor));
          tctx.stroke();
        }
      });
      tctx.globalAlpha = alpha;
      tctx.globalAlpha = 1;
    };
    tctx.save();
    tctx.beginPath();
    if (g.rtl) tctx.rect(now, 0, W - now, H);
    else tctx.rect(0, 0, now, H);
    tctx.clip();
    drawLayer(1);
    tctx.restore();
    tctx.save();
    tctx.beginPath();
    if (g.rtl) tctx.rect(0, 0, now, H);
    else tctx.rect(now, 0, W - now, H);
    tctx.clip();
    drawLayer(0.35);
    tctx.restore();
    tlPassenger(g, focus.steps);

    // playhead and direct car labels
    tctx.strokeStyle = "rgba(232,241,242,0.5)";
    tctx.lineWidth = 1;
    tctx.beginPath();
    tctx.moveTo(now, g.top);
    tctx.lineTo(now, g.bottom);
    tctx.stroke();
    const labels = run.cars
      .map((car, i) => ({ id: car.id, i, y: g.Y(L.trackFloorAt(run.tracks[i], play.t)), hot: focus.car === car.id }))
      .sort((a, b) => a.y - b.y);
    for (let i = 1; i < labels.length; i++) labels[i].y = Math.max(labels[i].y, labels[i - 1].y + 12);
    // Cars together at the lobby would push the last labels past the bottom: stack those upward.
    const last = labels.length - 1;
    if (last >= 0) labels[last].y = Math.min(labels[last].y, g.bottom - 4);
    for (let i = last - 1; i >= 0; i--) labels[i].y = Math.min(labels[i].y, labels[i + 1].y - 12);
    tctx.font = "600 11px 'JetBrains Mono', ui-monospace, monospace";
    tctx.textBaseline = "middle";
    tctx.textAlign = g.rtl ? "right" : "left";
    for (const l of labels) {
      const y = Math.min(g.bottom, Math.max(g.top + 4, l.y));
      const dx = g.rtl ? -1 : 1;
      tctx.fillStyle = carColor(l.i);
      tctx.beginPath();
      tctx.arc(now + dx * 9, y, 3.5, 0, Math.PI * 2);
      tctx.fill();
      tctx.fillStyle = l.hot ? C.ink : C.ink2;
      tctx.fillText(l.id, now + dx * 16, y);
    }

    // hover read-out
    const h = ui.tlHover;
    if (h) {
      const text = T.tlTip(h.car, floorName(h.floor), clock(h.t));
      tctx.font = "12px Heebo, Inter, system-ui, sans-serif";
      tctx.direction = T.dir;
      const w = tctx.measureText(text).width + 12;
      const x = Math.max(2, Math.min(W - w - 2, h.x + 10));
      const y = Math.max(2, h.y - 26);
      tctx.fillStyle = "rgba(8,17,23,0.92)";
      rr(tctx, x, y, w, 20, 6);
      tctx.fill();
      tctx.fillStyle = C.ink;
      tctx.textAlign = T.dir === "rtl" ? "right" : "left";
      tctx.fillText(text, T.dir === "rtl" ? x + w - 6 : x + 6, y + 10);
      tctx.direction = "ltr";
    }
  }

  // The selected passenger, in white at full strength on both sides of the playhead (the dimmed
  // "still to come" layer is for the cars only): waiting dashed, riding solid on the car's line.
  function tlPassenger(g, st) {
    for (let k = 0; k < st.length; k++) {
      const s = st[k];
      const next = st[k + 1];
      if ((s.kind === "call" || s.kind === "retry") && next) {
        tctx.strokeStyle = C.ink;
        tctx.lineWidth = 2;
        tctx.setLineDash([5, 4]);
        tctx.beginPath();
        tctx.moveTo(g.X(Math.max(s.t, g.t0)), g.Y(s.floor));
        tctx.lineTo(g.X(Math.min(next.t, g.t1)), g.Y(s.floor));
        tctx.stroke();
        tctx.setLineDash([]);
      }
      if (s.kind === "pickup" && next) {
        const tr = run.tracks[run.cars.findIndex((c) => c.id === s.car)];
        tlPath(g, tr, s.t, next.t);
        tctx.strokeStyle = "#0f161c";
        tctx.lineWidth = 7;
        tctx.stroke();
        tlPath(g, tr, s.t, next.t);
        tctx.strokeStyle = C.ink;
        tctx.lineWidth = 3.5;
        tctx.stroke();
      }
    }
    for (const s of st) {
      if (s.t < g.t0 || s.t > g.t1) continue;
      tctx.fillStyle = s.kind === "bounce" ? C.bad : C.ink;
      tctx.strokeStyle = "#0f161c";
      tctx.lineWidth = 2;
      tctx.beginPath();
      tctx.arc(g.X(s.t), g.Y(s.floor), 4.5, 0, Math.PI * 2);
      tctx.fill();
      tctx.stroke();
    }
  }

  function tlHit(ev) {
    const r = tl.getBoundingClientRect();
    const g = tlGeometry(r.width, r.height);
    const x = ev.clientX - r.left;
    const y = ev.clientY - r.top;
    const t = Math.max(0, Math.min(run.endMs, g.T(x)));
    const f = g.F(y);
    let best = null;
    run.cars.forEach((car, i) => {
      const d = Math.abs(L.trackFloorAt(run.tracks[i], t) - f);
      if (d <= 0.7 && (!best || d < best.d)) best = { car: car.id, d, floor: Math.round(L.trackFloorAt(run.tracks[i], t)) };
    });
    return { t, x, y, best };
  }

  tl.addEventListener("mousemove", (ev) => {
    if (!run.tracks.length) return;
    const h = tlHit(ev);
    ui.tlHover = h.best ? { car: h.best.car, floor: h.best.floor, t: h.t, x: h.x, y: h.y } : null;
    ui.dirty = true;
  });
  tl.addEventListener("mouseleave", () => {
    ui.tlHover = null;
    ui.dirty = true;
  });
  tl.addEventListener("click", (ev) => {
    if (!run.tracks.length) return;
    const h = tlHit(ev);
    setPlaying(false);
    seek(h.t);
    if (h.best) select({ kind: "car", id: h.best.car });
  });

  // ---------- selection, hit testing ----------
  function select(sel) {
    ui.sel = sel;
    ui.whyKey = "";
    ui.dirty = true;
    if (sel && ui.tab !== "timeline" && ui.mode !== "live") showTab("why");
  }

  function hitAt(ev) {
    const second = ev.currentTarget === canvas2;
    const r = (second ? canvas2 : canvas).getBoundingClientRect();
    const x = ev.clientX - r.left;
    const y = ev.clientY - r.top;
    const hits = (second ? lv.hitsB : ui.hits).filter((h) => x >= h.x && x <= h.x + h.w && y >= h.y && y <= h.y + h.h);
    return hits.find((h) => h.kind === "p") || hits[0] || null;
  }

  function showTab(name) {
    if (name === "live" && ui.mode !== "live") enterLive();
    else if (name !== "live" && ui.mode === "live") exitLive();
    ui.tab = name;
    syncUrl();
    for (const b of document.querySelectorAll("[data-tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
    for (const p of TABS) $(`pane-${p}`).hidden = p !== name;
    ui.dirty = true;
  }

  // ---------- live (ADR-0018) ----------
  // The Live tab simulates in the page: elevcore.wasm allocates and plans, engine.js runs the
  // events, and the run it writes is drawn exactly like a recorded one.
  // Our method minimises the time from call to destination, so that leads, as in the replay; the
  // wait comes second and the longest wait goes to the small numbers.
  const LIVE_CARDS = [
    ["m-total", "live.total", "live.totalInfo"],
    ["m-wait", "live.wait", "live.waitInfo"],
    ["m-now", "live.waiting", "live.waitingInfo"],
    ["m-wins", "live.delivered", "live.deliveredInfo"],
  ];

  function liveHue(i) {
    return LIVE_HUES[i % LIVE_HUES.length];
  }

  const skins = new Map();
  function liveSkin(i) {
    const hue = liveHue(i);
    if (!skins.has(hue)) {
      const n = parseInt(hue.slice(1), 16);
      const mix = (c) => Math.round(c + (255 - c) * 0.45);
      const light = `rgb(${mix(n >> 16)},${mix((n >> 8) & 255)},${mix(n & 255)})`;
      skins.set(hue, [hue, light]);
    }
    return skins.get(hue);
  }

  async function liveReady() {
    if (lv.core) return true;
    try {
      lv.data = await fetchJson("live.json");
      lv.core = await window.ElevCore.load($("wasm").href);
      return true;
    } catch (err) {
      lv.status = T.live.noWasm;
      renderLivePane();
      return false;
    }
  }

  async function startLive() {
    lv.busy = true;
    lv.failed = false;
    lv.stops = [];
    lv.halted = null; // play and step follow the live run from here, not the replay's loading
    lv.note = "";
    select(null);
    lv.status = T.live.loading;
    renderLivePane();
    if (!(await liveReady())) {
      lv.busy = false;
      return;
    }
    lv.opts = L.liveOptions(lv.opts, lv.data, LIVE_DEFAULTS);
    const b = lv.data.buildings[lv.opts.building];
    const strategies = lv.opts.compare ? [lv.data.proposed, lv.opts.baseline] : [lv.data.proposed];
    try {
      lv.session = await window.ElevLive.Session.create(lv.core, b, lv.data.profiles, {
        profile: lv.opts.profile, load: lv.opts.load, k: lv.opts.k, strategies,
      });
    } catch (err) {
      lv.busy = false;
      lv.status = "";
      liveFailed(err);
      return;
    }
    lv.status = "";
    lv.runB = lv.opts.compare ? blankRun() : null;
    play.t = 0;
    lv.session.advance(0);
    {
      // Open five minutes into the traffic, as the replay opens mid-run: never an empty building.
      const { at, out } = lv.start || { at: 300000, out: [] };
      lv.start = null;
      for (const [idx, t] of out) {
        lv.session.advance(t);
        await lv.session.toggleCar(t, idx);
      }
      play.t = at;
      lv.session.advance(at);
    }
    rebuildLive();
    layoutLive();
    lv.busy = false;
    renderLivePane();
    if (ui.mode === "live") {
      setPlaying(true);
      syncUrl();
    }
  }

  function enterLive() {
    ui.mode = "live";
    lv.replay = { ...run };
    lv.replayT = play.t;
    lv.replaySpeed = play.speed;
    if (lv.speed) {
      play.speed = lv.speed;
      renderSpeed();
    }
    setPlaying(false);
    select(null);
    for (const [id, key, info] of LIVE_CARDS) {
      const card = $(id).closest(".card");
      const title = card.querySelector("h2 [data-t]");
      title.dataset.replay = title.dataset.replay || title.dataset.t;
      title.dataset.t = key;
      const b = card.querySelector("[data-info]");
      b.dataset.replay = b.dataset.replay || b.dataset.info;
      b.dataset.info = info;
      $(`${id}-sub`).textContent = "";
    }
    const longest = $("m-p95").nextElementSibling;
    longest.dataset.t = "live.longestLabel";
    $("m-stops").parentElement.hidden = true;
    $("scene-title").dataset.t = "live.title";
    message("");
    for (const id of ["methods", "scenario-btn", "download"]) $(id).hidden = true;
    $("slider").disabled = true;
    applyText();
    if (lv.session) {
      play.t = lv.t || 0;
      rebuildLive();
      layoutLive();
      setPlaying(lv.wasPlaying !== false); // as it was when the tab was left
    } else {
      startLive();
    }
  }

  function exitLive() {
    lv.t = play.t;
    lv.wasPlaying = play.playing;
    lv.speed = play.speed;
    play.speed = lv.replaySpeed || play.speed;
    renderSpeed();
    setPlaying(false);
    ui.mode = "replay";
    renderStops();
    for (const [id] of LIVE_CARDS) {
      const card = $(id).closest(".card");
      const title = card.querySelector("h2 [data-t]");
      title.dataset.t = title.dataset.replay;
      const b = card.querySelector("[data-info]");
      b.dataset.info = b.dataset.replay;
      $(id)._v = undefined;
      $(id).classList.remove("frozen");
      const who = card.querySelector(".who");
      if (who) who.hidden = true;
    }
    $("m-p95").nextElementSibling.dataset.t = "p95Label";
    $("m-stops").parentElement.hidden = false;
    $("m-p95")._v = undefined;
    $("scene-title").dataset.t = "sceneTitle";
    $("floor-pick").hidden = true;
    $("download").hidden = !data.csvUrl;
    layoutLive();
    Object.assign(run, lv.replay);
    play.t = lv.replayT;
    applyText();
    if (run.header) {
      run.example = pickExample();
      renderTlLegend();
      afterLoad();
    }
  }

  // Comparison: two buildings side by side, ours first in reading order.
  function layoutLive() {
    const split = ui.mode === "live" && Boolean(lv.runB);
    $("stage").classList.toggle("split", split);
    canvas2.hidden = !split;
    $("split-tags").hidden = !split;
    if (split) {
      $("tag-a").textContent = methodName(lv.data.proposed);
      $("tag-b").textContent = methodName(lv.opts.baseline);
    }
    ui.dirty = true;
  }

  function liveTick() {
    if (!lv.session || lv.busy) return;
    try {
      if (lv.session.advance(play.t)) rebuildLive();
    } catch (err) {
      liveFailed(err);
      return;
    }
    // Every engine stopped (the retry guard): the clock stops where the last one did.
    const last = Math.max(...lv.stops);
    if (lv.stops.length && lv.stops.every((x) => x !== null) && play.t >= last) {
      seek(last);
      setPlaying(false);
    }
  }

  // An engine error must never freeze the page: stop this session and say so.
  function liveFailed(err) {
    console.error(err);
    lv.session = null;
    lv.failed = true;
    setPlaying(false);
    renderLivePane();
  }

  // The time lane i shows: a lane the retry guard stopped stays at its stop, numbers and all.
  function laneT(i) {
    const stop = lv.stops[i];
    return stop === null || stop === undefined ? play.t : Math.min(play.t, stop);
  }

  function atT(t, f) {
    const keep = play.t;
    play.t = t;
    try {
      return f();
    } finally {
      play.t = keep;
    }
  }

  // Nothing more to play until Start over: an error, or every lane stopped by now.
  function liveHalted() {
    if (ui.mode !== "live") return false;
    if (lv.failed) return true;
    return lv.stops.length > 0 && lv.stops.every((x) => x !== null && play.t >= x);
  }

  // A banner over each building whose run has stopped by now, with the way out: Start over.
  function renderStops() {
    const halted = liveHalted() || (ui.mode === "live" && !lv.session);
    if (halted !== lv.halted) {
      lv.halted = halted;
      $("play").disabled = halted;
      $("step").disabled = halted;
    }
    const items = [];
    if (ui.mode === "live" && lv.failed) items.push(["stop-a", T.live.failedTitle, T.live.failed]);
    else if (ui.mode === "live" && lv.session) {
      lv.stops.forEach((at, i) => {
        if (at === null || play.t < at) return;
        const lane = lv.session.lanes[i];
        const why = lane.stopKind === "overload" ? T.live.overloaded(lane.cap) : T.live.ended;
        items.push([i ? "stop-b" : "stop-a", T.live.stopped(methodName(lane.strategy), clock(at)), why]);
      });
    }
    const half = Boolean(lv.runB) && !lv.failed;
    const key = `${lang}|${half}|${items.map((x) => x.join("/")).join("|")}`;
    if (key === lv.stopKey) return;
    lv.stopKey = key;
    for (const id of ["stop-a", "stop-b"]) $(id).hidden = true;
    for (const [id, title, text] of items) {
      const box = $(id);
      box.innerHTML = "";
      const again = el("button", "primary", T.live.reset);
      again.type = "button";
      again.addEventListener("click", startLive);
      box.append(el("b", "", title), el("p", "", text), again);
      box.classList.toggle("half", half);
      box.hidden = false;
    }
  }

  function rebuildLive() {
    const lanes = lv.session.lanes;
    const [a, b] = lanes;
    useRun(run, a.header, a.rows, a.trace, false);
    run.endMs = Math.max(run.endMs, a.horizon);
    run.example = null;
    if (lv.runB) {
      useRun(lv.runB, b.header, b.rows, b.trace, false);
      lv.runB.endMs = Math.max(lv.runB.endMs, b.horizon);
    }
    $("slider").max = String(run.endMs);
    lv.stops = lanes.map((l) => l.stoppedAt);
    lv.binKey = "";
    ui.dirty = true;
    ui.logKey = "";
  }

  function liveNumbers() {
    const t = laneT(0);
    const a = L.liveStats(run.rows, run.intervals, t);
    const b = lv.runB ? L.liveStats(lv.runB.rows, lv.runB.intervals, laneT(1)) : null;
    const sec = (ms) => (ms / 1000).toFixed(1);
    // A method the retry guard stopped keeps its numbers from that moment, and says so.
    const stopped = (i) => lv.stops[i] !== null && lv.stops[i] !== undefined && play.t >= lv.stops[i];
    const note = b && stopped(1) ? ` · ${T.live.stoppedShort(clock(lv.stops[1]))}` : "";
    const set = (id, text, sub) => {
      $(id).textContent = text;
      $(id).classList.toggle("frozen", stopped(0));
      // In a comparison the big number is ours and the line under it the baseline's: name both.
      const num = $(id).parentElement;
      let who = num.querySelector(".who");
      if (!who) {
        who = el("small", "who");
        num.append(who);
      }
      who.hidden = !b;
      who.textContent = methodName(lv.data.proposed);
      $(`${id}-sub`).textContent = sub === null ? "" : T.live.vs(methodName(lv.opts.baseline), sub) + note;
    };
    set("m-total", sec(a.mean_total_ms), b && `${sec(b.mean_total_ms)} ${T.s}`);
    set("m-wait", sec(a.mean_wait_ms), b && `${sec(b.mean_wait_ms)} ${T.s}`);
    set("m-now", String(a.waiting), b && String(b.waiting));
    set("m-wins", String(a.delivered), b && String(b.delivered));
    $("m-p95").textContent = `${sec(a.longest_wait_ms)} ${T.s}`;
    const calls = run.rows.filter((r) => r.event === "ASSIGN" && r.time_ms <= t && !r.request_id.includes("-retry")).length;
    $("scene-sub").textContent = T.live.sceneSub(run.floors.length, run.cars.length, calls);
    $("clock").textContent = clock(play.t);
    const outs = lv.session ? lv.session.outages.filter((o) => o.end_ms === null).map((o) => run.cars[o.car_idx].id) : [];
    const fl = lv.flash && performance.now() < lv.flash.until ? lv.flash.text : "";
    const status = fl || lv.note || (outs.length ? T.live.out(outs.join(", ")) : "");
    if (status !== lv.shownStatus) {
      lv.shownStatus = status;
      const node = $("live-status");
      if (node) node.textContent = status;
    }
  }

  function renderLivePane() {
    const pane = $("pane-live");
    const focused = pane.contains(document.activeElement) ? [...pane.querySelectorAll("button, input, select")].indexOf(document.activeElement) : -1;
    pane.innerHTML = "";
    const L2 = T.live;
    const field = (label, ...nodes) => {
      const f = el("div", "live-field");
      const name = el("label", "live-label", label);
      // A click on the name works the control, as on the switch itself.
      const control = nodes.map((n) => (n.matches("input, select") ? n : n.querySelector("input"))).find(Boolean);
      if (control) {
        control.id = control.id || `live-${label.length}-${pane.children.length}`;
        name.htmlFor = control.id;
      }
      f.append(name, ...nodes);
      pane.append(f);
    };
    const seg = (items, current, onPick) => {
      const s = el("div", "seg small");
      for (const [value, text] of items) {
        const b = el("button", "", text);
        b.type = "button";
        b.setAttribute("aria-pressed", String(value === current));
        b.addEventListener("click", () => onPick(value));
        s.append(b);
      }
      return s;
    };
    if (!lv.data) {
      pane.append(el("p", "note", lv.status || L2.loading));
      return;
    }
    const buildings = seg(lv.data.buildings.map((b, i) => [i, L2.buildingOpt(b.floors, b.cars)]), lv.opts.building, (i) => {
      lv.opts.building = i;
      startLive();
    });
    buildings.classList.add("words"); // words, not figures: the text face keeps both on one row
    field(L2.building, buildings);
    field(L2.traffic, seg(Object.keys(lv.data.profiles).map((p) => [p, L2.profiles[p]]), lv.opts.profile, (p) => {
      lv.opts.profile = p;
      liveTraffic({ profile: p });
    }));
    const rate = el("input");
    rate.type = "range";
    rate.min = "0.25";
    rate.max = "3";
    rate.step = "0.25";
    rate.value = String(lv.opts.load);
    rate.setAttribute("aria-label", L2.rate);
    const out = el("output", "mono");
    const showRate = () => {
      const x = Number(rate.value);
      const cfg = lv.session ? lv.session.config : null;
      const prof = window.ElevGen.parseProfile(lv.data.profiles[lv.opts.profile]);
      const cpm = cfg ? (window.ElevGen.arrivalsPerS({ ...prof, load_factor: x }, cfg) * 60).toFixed(1) : "–";
      out.textContent = L2.rateVal(rateText(x), cpm);
    };
    rate.addEventListener("input", showRate);
    rate.addEventListener("change", () => {
      lv.opts.load = Number(rate.value);
      liveTraffic({ load: lv.opts.load });
    });
    showRate();
    field(L2.rate, rate, out);
    const seed = el("input", "mono");
    seed.type = "number";
    seed.min = "0";
    seed.max = "9999";
    seed.value = String(lv.opts.k);
    seed.setAttribute("aria-label", L2.seed);
    seed.addEventListener("change", () => {
      lv.opts.k = Math.max(0, Math.floor(Number(seed.value) || 0));
      liveTraffic({ k: lv.opts.k });
    });
    field(L2.seed, seed);
    const tipBtn = el("button", "info", "i");
    tipBtn.type = "button";
    tipBtn.dataset.info = "live.seedInfo";
    tipBtn.setAttribute("aria-label", L2.seedInfo);
    for (const [type, f] of [["mouseenter", () => showTip(tipBtn)], ["focus", () => showTip(tipBtn)], ["mouseleave", () => ($("tip").hidden = true)], ["blur", () => ($("tip").hidden = true)]]) tipBtn.addEventListener(type, f);
    pane.lastChild.querySelector(".live-label").append(" ", tipBtn);
    const cmp = el("label", "toggle");
    const box = el("input");
    box.type = "checkbox";
    box.checked = lv.opts.compare;
    box.setAttribute("aria-label", L2.compare);
    box.addEventListener("change", () => {
      lv.opts.compare = box.checked;
      startLive();
    });
    cmp.append(box, el("i"));
    const pick = el("select");
    pick.setAttribute("aria-label", L2.baseline);
    for (const s of lv.data.baselines) {
      const o = el("option", "", methodName(s));
      o.value = s;
      o.selected = s === lv.opts.baseline;
      pick.append(o);
    }
    pick.addEventListener("change", () => {
      lv.opts.baseline = pick.value;
      if (lv.opts.compare) startLive();
    });
    const row = el("div", "live-row");
    row.append(cmp, pick);
    field(L2.compare, row);
    pane.append(el("p", "note", `${L2.restart}`));
    const status = el("p", "live-status");
    status.id = "live-status";
    status.setAttribute("role", "status");
    status.textContent = lv.status || lv.shownStatus || "";
    pane.append(status);
    const actions = el("div", "live-actions");
    const reset = el("button", "ghost", L2.reset);
    reset.type = "button";
    reset.addEventListener("click", startLive);
    const exp = el("button", "ghost", L2.export);
    exp.type = "button";
    exp.addEventListener("click", exportLive);
    actions.append(reset, exp);
    pane.append(actions, el("p", "note", L2.hint));
    // The same control again, so a keyboard user keeps their place.
    if (focused >= 0) {
      const again = pane.querySelectorAll("button, input, select")[focused];
      if (again) again.focus();
    }
  }

  async function liveEdit(f) {
    if (!lv.session || lv.busy) return false;
    lv.busy = true;
    try {
      const ok = await f(lv.session);
      rebuildLive();
      // Edits land 1 ms after the clock (live.js); a paused clock steps there to show them.
      if (!play.playing) seek(Math.floor(play.t) + 1);
      syncUrl();
      return ok;
    } catch (err) {
      liveFailed(err);
      return false;
    } finally {
      lv.busy = false;
    }
  }

  // Profile, rate and seed apply from now on; once the run has stopped they start it over.
  function liveTraffic(change) {
    renderLivePane();
    if (liveHalted()) {
      startLive();
      return;
    }
    const at = play.t;
    liveEdit(async (s) => {
      await s.setTraffic(at, change);
      const o = lv.opts;
      flash("k" in change ? T.live.seedFrom(o.k, clock(at)) : T.live.trafficFrom(T.live.profiles[o.profile], rateText(o.load), clock(at)));
      return true;
    });
  }

  function rateText(x) {
    return x.toFixed(2).replace(/0$/, "");
  }

  function liveToggle(idx) {
    if (liveHalted()) return;
    liveEdit(async (s) => {
      const ok = await s.toggleCar(play.t, idx);
      if (!ok) flash(T.live.lastCar);
      return ok;
    });
  }

  // Calls per bin up to t, counted when made (ASSIGN), the delivered or not; retries are not calls.
  function liveBins(t, binMs) {
    const key = `${run.rows.length}|${Math.floor(t / 1000)}|${binMs}`;
    if (lv.binKey !== key) {
      lv.binKey = key;
      const calls = run.rows.filter((r) => r.event === "ASSIGN" && r.time_ms <= t && !r.request_id.includes("-retry"));
      lv.bins = L.callsPerBin(calls.map((r) => ({ call_ms: r.time_ms })), t, binMs);
    }
    return lv.bins;
  }

  // Click a car to take it out of service or back; click a floor to add a passenger there.
  function liveClick(e, h) {
    $("floor-pick").hidden = true;
    if (h && h.kind === "p") return false;
    if (liveHalted()) return true;
    if (h && h.kind === "car") {
      liveToggle(run.cars.findIndex((c) => c.id === h.id));
      return true;
    }
    const second = e.currentTarget === canvas2;
    const g = second ? lv.layoutB : ui.layout;
    if (!g) return false;
    const r = e.currentTarget.getBoundingClientRect();
    const y = e.clientY - r.top;
    const f = g.hi - Math.floor((y - g.top) / g.rowH);
    if (!run.floors.includes(f)) return false;
    openPick(f, e);
    return true;
  }

  function openPick(src, e) {
    const box = $("floor-pick");
    box.innerHTML = "";
    box.append(el("p", "", T.live.pick(src)));
    const grid = el("div", "floor-grid");
    for (const f of [...run.floors].reverse()) {
      if (f === src) continue;
      const b = el("button", "ghost mono", f === run.floors[0] ? T.lobby[0] : String(f));
      b.type = "button";
      b.addEventListener("click", (ev) => {
        ev.stopPropagation();
        box.hidden = true;
        liveEdit((s) => s.addPassenger(play.t, src, f)).then((req) => {
          if (!req) return;
          const id = req.request_id;
          const a = run.rows.find((r) => r.request_id === id && r.event === "ASSIGN");
          flash(T.live.added(id, src, f, a ? a.elevator_id : "–"));
          select({ kind: "p", id });
          setTimeout(() => {
            if (ui.sel && ui.sel.id === id) select(null);
          }, 3000);
        });
      });
      grid.append(b);
    }
    box.append(grid);
    box.hidden = false;
    const st = $("stage").getBoundingClientRect();
    const x = Math.min(st.width - box.offsetWidth - 6, Math.max(6, e.clientX - st.left - box.offsetWidth / 2));
    const y = Math.min(st.height - box.offsetHeight - 6, Math.max(6, e.clientY - st.top + 10));
    box.style.left = `${x}px`;
    box.style.top = `${y}px`;
  }

  function exportLive() {
    if (!lv.session) return;
    const text = JSON.stringify(lv.session.exportSession(Math.floor(play.t)), null, 1) + "\n";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    a.download = "live-session.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    flash(T.live.exported);
  }

  // A confirmation that outlives the engine's next step: shown for five seconds.
  function flash(text) {
    lv.flash = { text, until: performance.now() + 5000 };
    ui.dirty = true;
  }

  // A live link: lb building, lp profile, lr rate, lk seed, lc baseline to compare with, lt start
  // time (s), lx cars out of service as idx@seconds (comma separated).
  function readLiveParams() {
    const o = lv.opts;
    if (params.has("lb")) o.building = Math.max(0, Math.floor(Number(params.get("lb")) || 0));
    if (params.has("lp")) o.profile = params.get("lp");
    if (params.has("lr")) o.load = Math.min(3, Math.max(0.25, Number(params.get("lr")) || 1.5));
    if (params.has("lk")) o.k = Math.max(0, Math.floor(Number(params.get("lk")) || 0));
    if (params.has("lc")) {
      o.compare = true;
      o.baseline = params.get("lc");
    }
    const out = (params.get("lx") || "").split(",").filter(Boolean).map((s) => {
      const [i, at] = s.split("@");
      return [Math.floor(Number(i)), Math.round(Number(at) * 1000)];
    }).sort((a, b) => a[1] - b[1]);
    // Without lt, open where Live always opens (5:00); never before a car the link takes out.
    const at = params.has("lt") ? Math.round(Number(params.get("lt")) * 1000) || 0 : 300000;
    if (params.has("lt") || out.length) lv.start = { at: Math.max(at, ...out.map(([, t]) => t)), out };
  }

  // Draw run `r` on another canvas with the same code as the main scene.
  function drawOn(r, cv, c2, now) {
    const keep = { ...run };
    const saved = [canvas, ctx, ui.hits, ui.pos, ui.layout];
    Object.assign(run, r);
    canvas = cv;
    ctx = c2;
    try {
      drawScene(now);
      lv.hitsB = ui.hits;
      lv.layoutB = ui.layout;
    } finally {
      Object.assign(run, keep);
      [canvas, ctx, ui.hits, ui.pos, ui.layout] = saved;
    }
  }

  // ---------- tour and tips ----------
  const tour = { i: 0 };
  function maybeTour() {
    if (ui.mode === "live" || params.get("tour") === "0" || localStorage.getItem("liftwise.tour") === "done" || !$("tour").hidden) return;
    startTour();
  }

  function startTour() {
    tour.i = 0;
    tour.from = ui.tab;
    $("tour").hidden = false;
    tourStep();
  }

  function tourStep() {
    for (const n of document.querySelectorAll(".spot")) n.classList.remove("spot");
    const steps = T.tourSteps;
    if (tour.i >= steps.length) {
      $("tour").hidden = true;
      localStorage.setItem("liftwise.tour", "done");
      showTab(tour.from || "why");
      return;
    }
    const target = [document.querySelector(".scene"), document.querySelector(".side"), document.querySelector(".side"), document.querySelector(".side")][tour.i];
    showTab(["why", "why", "compare", "live"][tour.i]);
    target.classList.add("spot");
    $("tour-step").textContent = `${tour.i + 1} / ${steps.length}`;
    $("tour-title").textContent = steps[tour.i][0];
    $("tour-text").textContent = steps[tour.i][1];
    $("tour-next").textContent = tour.i === steps.length - 1 ? T.done : T.next;
    const card = document.querySelector(".tour-card");
    if (window.innerWidth <= 640) {
      target.scrollIntoView({ block: "start" });
      card.style.left = `${Math.max(8, (window.innerWidth - card.offsetWidth) / 2)}px`;
      card.style.top = `${window.innerHeight - card.offsetHeight - 12}px`;
      return;
    }
    const r = target.getBoundingClientRect();
    const rtl = T.dir === "rtl";
    const left = tour.i === 0 ? (rtl ? r.left + 24 : r.right - 344) : rtl ? r.right + 16 : r.left - 336;
    card.style.left = `${Math.max(12, Math.min(window.innerWidth - 332, left))}px`;
    card.style.top = `${Math.max(12, r.top + 72)}px`;
  }

  function showTip(btn) {
    const tip = $("tip");
    delete tip.dataset.scene;
    tip.textContent = lookup(btn.dataset.info);
    tip.hidden = false;
    const r = btn.getBoundingClientRect();
    const w = tip.offsetWidth;
    tip.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
    // Below the whole card, so the tip never covers the number it explains.
    const card = btn.closest(".card");
    tip.style.top = `${(card ? card.getBoundingClientRect().bottom : r.bottom) + 8}px`;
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
    if (ui.mode === "live") showTab("why"); // a run you load is a replay: show it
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
  for (const cv of [canvas, canvas2]) {
  cv.addEventListener("click", (e) => {
    const h = hitAt(e);
    if (ui.mode === "live" && liveClick(e, h)) return;
    select(h ? { kind: h.kind, id: h.id } : null);
  });
  cv.addEventListener("mousemove", (e) => {
    const h = hitAt(e);
    cv.classList.toggle("hot", Boolean(h) || ui.mode === "live");
    const tip = $("tip");
    if (!h) {
      if (tip.dataset.scene) tip.hidden = true;
      return;
    }
    tip.dataset.scene = "1";
    tip.textContent = hoverText(h);
    tip.hidden = false;
    tip.style.left = `${Math.min(window.innerWidth - tip.offsetWidth - 8, e.clientX + 14)}px`;
    tip.style.top = `${e.clientY + 16}px`;
  });
  cv.addEventListener("mouseleave", () => {
    if ($("tip").dataset.scene) $("tip").hidden = true;
  });
  }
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
  $("share-btn").addEventListener("click", openShare);
  $("step").addEventListener("click", () => {
    setPlaying(false);
    const next = L.nextEventMs(run.rows, run.cars, play.t);
    if (next !== null) seek(next);
  });
  $("scenario-btn").addEventListener("click", openScenarios);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $("modal").hidden = true;
      $("floor-pick").hidden = true;
      if (ui.sel) select(null);
    } else if (e.key === " " && e.target === document.body) {
      e.preventDefault();
      setPlaying(!play.playing);
    }
  });
  document.fonts.ready.then(() => {
    ui.barKey = "";
    ui.dirty = true;
  });
  window.addEventListener("resize", () => {
    ui.barKey = "";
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
  // A replay opens paused at its start (or at t), so nothing is missed; Live opens five minutes in
  // and plays (startLive). Both run at 1x unless a link asks for a moment.
  play.t = (params.has("t") ? Number(params.get("t")) : 0) * 1000;
  if (!params.has("t") && !params.has("req") && !reduced) {
    play.speed = 1;
    renderSpeed();
  }
  if (window.innerHeight < 800) document.querySelector(".log").open = false;
  readLiveParams();
  if (TABS.includes(params.get("tab"))) showTab(params.get("tab"));
  else if (!["run", "t", "req", "car"].some((k) => params.has(k))) showTab("live");
  const req = params.get("req");
  if (req) ui.sel = { kind: "p", id: req };
  else if (params.get("car")) ui.sel = { kind: "car", id: params.get("car") };
  (async () => {
    if (location.protocol === "file:" && !params.get("run")) {
      message(T.noRun);
      return;
    }
    if (!params.get("run")) data.scenarios = await fetchJson("scenarios.json");
    const first = data.scenarios ? `runs/${data.scenarios.default}` : "runs/lunch-office";
    await openDemo(params.get("run") || first);
  })();
  requestAnimationFrame(frame);
})();
