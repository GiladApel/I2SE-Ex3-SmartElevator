// Replay viewer (ADR-0014): loads output.csv + trace.jsonl and draws shafts, cars, doors and
// load. Rendering never touches the simulation; positions are display-only floats.
(function () {
  "use strict";
  const L = window.ElevLib;
  const $ = (id) => document.getElementById(id);
  const canvas = $("view");
  const ctx = canvas.getContext("2d");

  const run = { rows: [], intervals: [], header: null, cars: [], floors: [], endMs: 0, name: "" };
  const play = { t: 0, playing: false, speed: 5, lastFrame: 0 };

  function css(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function message(text) {
    $("message").textContent = text;
  }

  function load(files) {
    let csv = null;
    let trace = null;
    try {
      for (const f of files) {
        if (f.text.startsWith("request_id,")) csv = L.parseCsv(f.text);
        else if (f.text.startsWith("{")) trace = L.parseTrace(f.text);
        else throw new Error(`${f.name}: neither output.csv nor trace.jsonl`);
      }
    } catch (err) {
      message(String(err.message || err));
      return;
    }
    if (!trace) {
      message("trace.jsonl is needed for the cars (output.csv alone has no positions).");
      return;
    }
    run.header = trace.header;
    run.cars = L.buildCars(trace.header, trace.records);
    run.rows = csv || [];
    run.intervals = L.passengerIntervals(run.rows);
    run.endMs = L.runEndMs(run.rows, trace.records);
    const all = run.cars.flatMap((c) => c.floors);
    const lo = Math.min(...all);
    const hi = Math.max(...all);
    run.floors = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
    run.name = trace.header.run_name;
    $("run-info").innerHTML = "";
    $("run-info").append(
      `Run `, strong(run.name), ` · strategy `, strong(trace.header.strategy),
      ` · ${run.cars.length} cars · ${run.rows.length ? countPassengers() + " passengers" : "no output.csv"}`,
    );
    $("slider").max = String(run.endMs);
    $("slider").disabled = false;
    $("play").disabled = false;
    message("");
    seek(Math.min(play.t, run.endMs));
  }

  function strong(text) {
    const b = document.createElement("b");
    b.textContent = text;
    return b;
  }

  function countPassengers() {
    return new Set(run.rows.map((r) => r.request_id.split("-retry")[0])).size;
  }

  function seek(t) {
    play.t = Math.max(0, Math.min(run.endMs, t));
    $("slider").value = String(Math.round(play.t));
    draw();
  }

  function setPlaying(on) {
    play.playing = on && run.cars.length > 0;
    $("play").textContent = play.playing ? "Pause" : "Play";
    if (play.playing) {
      if (play.t >= run.endMs) seek(0);
      play.lastFrame = performance.now();
      requestAnimationFrame(tick);
    }
  }

  function tick(now) {
    if (!play.playing) return;
    seek(play.t + (now - play.lastFrame) * play.speed);
    play.lastFrame = now;
    if (play.t >= run.endMs) setPlaying(false);
    else requestAnimationFrame(tick);
  }

  function stats(states) {
    const waiting = L.waitingAt(run.intervals, play.t);
    const nWaiting = Object.values(waiting).reduce((a, b) => a + b, 0);
    const riding = states.reduce((a, s) => a + s.persons, 0);
    const delivered = run.rows.filter((r) => r.event === "DROPOFF" && r.time_ms <= play.t).length;
    $("stats").innerHTML = "";
    for (const [label, value] of [["waiting", nWaiting], ["riding", riding], ["delivered", delivered]]) {
      const span = document.createElement("span");
      span.append(`${label} `, strong(String(value)));
      $("stats").append(span);
    }
    $("clock").textContent = `${(play.t / 1000).toFixed(1)} s`;
    return waiting;
  }

  function draw() {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!run.cars.length) return;

    const states = run.cars.map((c) => L.carStateAt(c, play.t));
    const waiting = stats(states);
    const pad = 24;
    const labelW = 44;
    const waitW = 72;
    const n = run.floors.length;
    const rowH = (h - 2 * pad) / n;
    const shaftW = Math.min(150, (w - labelW - waitW - 2 * pad) / run.cars.length);
    const x0 = pad + labelW + waitW;
    const yOf = (floor) => pad + (run.floors[n - 1] - floor) * rowH; // top edge of that floor row

    ctx.font = `${Math.max(10, Math.min(13, rowH * 0.5))}px system-ui, sans-serif`;
    ctx.textBaseline = "middle";
    for (const f of run.floors) {
      const y = yOf(f);
      ctx.strokeStyle = css("--line");
      ctx.beginPath();
      ctx.moveTo(pad, y + rowH);
      ctx.lineTo(x0 + shaftW * run.cars.length, y + rowH);
      ctx.stroke();
      ctx.fillStyle = css("--muted");
      ctx.textAlign = "right";
      ctx.fillText(String(f), pad + labelW - 8, y + rowH / 2);
      const k = waiting[f] || 0;
      if (k) {
        const bw = Math.min(waitW - 8, 8 + k * 6);
        ctx.fillStyle = css("--waiting");
        ctx.fillRect(x0 - 8 - bw, y + rowH * 0.2, bw, rowH * 0.6);
        ctx.fillStyle = "#fff";
        ctx.textAlign = "center";
        ctx.fillText(String(k), x0 - 8 - bw / 2, y + rowH / 2);
      }
    }

    run.cars.forEach((car, i) => {
      const s = states[i];
      const sx = x0 + i * shaftW;
      ctx.fillStyle = css("--panel");
      ctx.fillRect(sx + 4, pad, shaftW - 8, n * rowH);
      ctx.strokeStyle = css("--line");
      ctx.strokeRect(sx + 4, pad, shaftW - 8, n * rowH);
      for (const f of run.floors) {
        if (!car.floors.includes(f)) {
          ctx.fillStyle = css("--line");
          ctx.fillRect(sx + 4, yOf(f), shaftW - 8, rowH); // floors this car skips
        }
      }

      const color = { moving: "--moving", open: "--open", opening: "--open", closing: "--open", out: "--out" }[s.mode] || "--idle";
      const cy = yOf(s.floor) + 2;
      const cw = shaftW - 16;
      const ch = rowH - 4;
      ctx.fillStyle = css(color);
      ctx.fillRect(sx + 8, cy, cw, ch);
      if (s.door > 0) {
        const gap = (cw - 4) * s.door; // doors slide apart from the middle
        ctx.fillStyle = css("--panel");
        ctx.fillRect(sx + 8 + (cw - gap) / 2, cy + 2, gap, ch - 4);
      }
      const fill = Math.min(1, s.persons / car.capacity); // load bar along the car's floor
      ctx.fillStyle = css("--ink");
      ctx.globalAlpha = 0.55;
      ctx.fillRect(sx + 8, cy + ch - 5, cw * fill, 5);
      ctx.globalAlpha = 1;

      ctx.fillStyle = css("--ink");
      ctx.textAlign = "center";
      ctx.fillText(car.id, sx + shaftW / 2, pad / 2);
      ctx.fillText(`${s.persons}/${car.capacity}`, sx + shaftW / 2, h - pad / 2);
    });
  }

  async function readFiles(list) {
    const files = await Promise.all(
      [...list].map(async (f) => ({ name: f.name, text: await f.text() })),
    );
    load(files);
  }

  async function fetchRun(dir) {
    const base = dir.replace(/\/?$/, "/");
    const files = [];
    for (const name of ["output.csv", "trace.jsonl"]) {
      const res = await fetch(base + name);
      if (res.ok) files.push({ name, text: await res.text() });
    }
    if (!files.length) message(`Nothing found at ${base}`);
    else load(files);
  }

  $("files").addEventListener("change", (e) => readFiles(e.target.files));
  $("play").addEventListener("click", () => setPlaying(!play.playing));
  $("speed").addEventListener("change", (e) => (play.speed = Number(e.target.value)));
  $("slider").addEventListener("input", (e) => seek(Number(e.target.value)));
  window.addEventListener("resize", draw);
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

  const params = new URLSearchParams(location.search);
  play.t = Number(params.get("t") || 0) * 1000;
  if (params.get("run")) fetchRun(params.get("run"));
  else message("No run loaded yet.");
})();
