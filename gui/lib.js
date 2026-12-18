// Pure functions of the replay viewer (ADR-0014): parsing and interpolation, no DOM.
// Classic script in the browser (window.ElevLib), CommonJS in node --test.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ElevLib = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const CSV_HEADER = "request_id,time_s,src,dst,elevator_id,event,floor";

  // "12.345" -> 12345 exactly; output.csv writes times from integer ms (ADR-0009).
  function parseMs(text, where) {
    const m = /^(\d+)(?:\.(\d{1,3}))?$/.exec(text);
    if (!m) throw new Error(`${where}: bad time_s ${JSON.stringify(text)}`);
    return Number(m[1]) * 1000 + Number((m[2] || "").padEnd(3, "0"));
  }

  function parseCsv(text) {
    const lines = text.split(/\r?\n/).filter((l) => l !== "");
    if (lines[0] !== CSV_HEADER) {
      throw new Error(`not an output.csv: header must be ${CSV_HEADER}`);
    }
    return lines.slice(1).map((line, i) => {
      const f = line.split(",");
      const where = `line ${i + 2}`;
      if (f.length !== 7) throw new Error(`${where}: expected 7 fields`);
      return {
        request_id: f[0],
        time_ms: parseMs(f[1], where),
        src: Number(f[2]),
        dst: Number(f[3]),
        elevator_id: f[4],
        event: f[5],
        floor: Number(f[6]),
      };
    });
  }

  function parseTrace(text) {
    const recs = text.split(/\r?\n/).filter((l) => l.trim() !== "").map((l) => JSON.parse(l));
    if (!recs.length || recs[0].type !== "run_header") {
      throw new Error("not a trace.jsonl: the first line must be the run_header");
    }
    return { header: recs[0], records: recs.slice(1) };
  }

  // Seconds for d floors: triangle below v^2/a, else trapezoid (elevsim.motion.travel_s).
  function travelS(d, v, a) {
    if (d <= 0) return 0;
    if (d >= (v * v) / a) return d / v + v / a;
    return 2 * Math.sqrt(d / a);
  }

  function travelMs(d, v, a) {
    return Math.floor(travelS(d, v, a) * 1000 + 0.5);
  }

  // Distance covered after tau seconds of a d-floor trip.
  function covered(tau, d, v, a) {
    const T = travelS(d, v, a);
    if (tau <= 0) return 0;
    if (tau >= T) return d;
    const vp = Math.min(v, Math.sqrt(a * d)); // peak speed: v, or the triangle's top
    const ta = vp / a;
    if (tau <= ta) return 0.5 * a * tau * tau;
    if (tau <= T - ta) return 0.5 * a * ta * ta + vp * (tau - ta);
    const r = T - tau;
    return d - 0.5 * a * r * r;
  }

  // Display-only position (float) on a trip; the profile is stretched to the integer-ms table
  // time, so the car leaves at depart_ms and is exactly at `to` when the engine says it arrives.
  function positionAt(trip, t) {
    const d = Math.abs(trip.to - trip.from);
    const Tms = travelMs(d, trip.v, trip.a);
    if (d === 0 || t >= trip.depart_ms + Tms) return trip.to;
    if (t <= trip.depart_ms) return trip.from;
    const tau = ((t - trip.depart_ms) / Tms) * travelS(d, trip.v, trip.a);
    const s = covered(tau, d, trip.v, trip.a);
    return trip.from + Math.sign(trip.to - trip.from) * s;
  }

  function buildCars(header, records) {
    const cars = header.cars.map((c) => ({
      id: c.elevator_id,
      capacity: c.capacity,
      initial_floor: c.initial_floor,
      floors: c.floors,
      door_open_ms: c.door_open_ms,
      door_close_ms: c.door_close_ms,
      v: c.max_speed_floors_per_s,
      a: c.acceleration_floors_per_s2,
      events: [],
    }));
    const byId = new Map(cars.map((c) => [c.id, c]));
    for (const r of records) {
      if (r.type === "car_event" && byId.has(r.elevator_id)) byId.get(r.elevator_id).events.push(r);
    }
    return cars;
  }

  // Last index i with events[i].t_ms <= t, or -1.
  function lastAt(events, t) {
    let lo = 0;
    let hi = events.length - 1;
    let found = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (events[mid].t_ms <= t) {
        found = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    return found;
  }

  function carStateAt(car, t) {
    const ev = car.events;
    const i = lastAt(ev, t);
    const persons = i >= 0 ? ev[i].state.persons : 0;
    let floor = car.initial_floor;
    let trip = null;
    let out = false;
    for (let k = 0; k <= i; k++) {
      const e = ev[k];
      if (e.event === "depart" || e.event === "retarget") {
        trip = { from: e.from_floor, to: e.to_floor, depart_ms: e.depart_ms, v: car.v, a: car.a };
      } else if (e.event === "arrive") {
        floor = trip ? trip.to : floor;
        trip = null;
      } else if (e.event === "out_of_service") {
        out = true;
      } else if (e.event === "in_service") {
        out = false;
      }
    }
    if (trip) return { floor: positionAt(trip, t), door: 0, persons, mode: "moving" };
    // Doors: open over [opened - door_open_ms, opened], closing over [dwell_done, +door_close_ms].
    let next = null;
    for (let k = i + 1; k < ev.length && !next; k++) {
      if (ev[k].event === "doors_opened") next = ev[k];
    }
    if (next && next.t_ms - car.door_open_ms <= t) {
      const door = 1 - (next.t_ms - t) / car.door_open_ms;
      return { floor, door, persons, mode: out ? "out" : "opening" };
    }
    const last = i >= 0 ? ev[i] : null;
    if (last && last.event === "doors_opened") return { floor, door: 1, persons, mode: "open" };
    if (last && last.event === "dwell_done") {
      const door = Math.max(0, 1 - (t - last.t_ms) / car.door_close_ms);
      return { floor, door, persons, mode: "closing" };
    }
    return { floor, door: 0, persons, mode: out ? "out" : "idle" };
  }

  // Waiting intervals per caller: from ASSIGN to PICKUP, or to the retry's ASSIGN after a bounce.
  function passengerIntervals(rows) {
    const byId = new Map();
    for (const r of rows) {
      if (!byId.has(r.request_id)) byId.set(r.request_id, {});
      byId.get(r.request_id)[r.event] = r;
    }
    const out = [];
    for (const [id, ev] of byId) {
      if (!ev.ASSIGN) continue;
      const m = /^(.*?)(?:-retry(\d+))?$/.exec(id);
      const retry = byId.get(`${m[1]}-retry${Number(m[2] || 0) + 1}`);
      const end = ev.PICKUP ? ev.PICKUP.time_ms : retry && retry.ASSIGN ? retry.ASSIGN.time_ms : Infinity;
      out.push({
        id, base: m[1], floor: ev.ASSIGN.floor, dst: ev.ASSIGN.dst, car: ev.ASSIGN.elevator_id,
        call: ((byId.get(m[1]) || ev).ASSIGN || ev.ASSIGN).time_ms, from: ev.ASSIGN.time_ms, to: end,
        picked: Boolean(ev.PICKUP),
      });
    }
    return out;
  }

  function dropoffs(rows) {
    return rows
      .filter((r) => r.event === "DROPOFF")
      .map((r) => ({ id: r.request_id, base: baseId(r.request_id), floor: r.floor, car: r.elevator_id, t: r.time_ms }));
  }

  // Place in line at time t (0 = at the door), per floor and assigned car, by call time.
  function queueOrder(intervals, t) {
    const groups = new Map();
    for (const w of intervals) {
      if (!(w.from <= t && t < w.to)) continue;
      const k = `${w.floor}|${w.car}`;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(w);
    }
    const out = new Map();
    for (const list of groups.values()) {
      list.sort((x, y) => x.call - y.call || x.from - y.from);
      list.forEach((w, i) => out.set(w.id, i));
    }
    return out;
  }

  function baseId(id) {
    return id.replace(/-retry\d+$/, "");
  }

  // Per delivered passenger, as elevsim.metrics: total = final DROPOFF - original ASSIGN (the call
  // time), ride = final DROPOFF - last PICKUP, wait = total - ride.
  function passengerTimes(rows) {
    const chains = new Map();
    for (const r of rows) {
      const b = baseId(r.request_id);
      if (!chains.has(b)) chains.set(b, { id: b, src: r.src, dst: r.dst, call_ms: null, pickup_ms: -1, dropoff_ms: null, car: null });
      const c = chains.get(b);
      if (r.event === "ASSIGN" && r.request_id === b) c.call_ms = r.time_ms;
      if (r.event === "PICKUP") c.pickup_ms = Math.max(c.pickup_ms, r.time_ms);
      if (r.event === "DROPOFF") {
        c.dropoff_ms = r.time_ms;
        c.car = r.elevator_id;
      }
    }
    const out = [];
    for (const c of chains.values()) {
      if (c.call_ms === null || c.dropoff_ms === null || c.pickup_ms < 0) continue;
      const total = c.dropoff_ms - c.call_ms;
      const ride = c.dropoff_ms - c.pickup_ms;
      out.push({ ...c, total_ms: total, wait_ms: total - ride, ride_ms: ride });
    }
    return out;
  }

  // Nearest-rank 95th percentile, as elevsim.metrics.stats_s.
  function p95(values) {
    if (!values.length) return 0;
    const s = [...values].sort((a, b) => a - b);
    return s[Math.max(0, Math.ceil(0.95 * s.length) - 1)];
  }

  // The car's planned stops and load at t (from the last trace record), and stops made so far.
  // An out-of-service car keeps its last plan in the trace; it has no next stops while out.
  function carStatusAt(car, t) {
    const i = lastAt(car.events, t);
    let stops = 0;
    let out = false;
    for (let k = 0; k <= i; k++) {
      const e = car.events[k].event;
      if (e === "doors_opened") stops += 1;
      if (e === "out_of_service") out = true;
      if (e === "in_service") out = false;
    }
    const state = i >= 0 ? car.events[i].state : null;
    const queue = !out && state && state.queue ? state.queue : [];
    return { queue, load_kg: state ? state.load_kg || 0 : 0, stops, out };
  }

  function nextEventMs(rows, cars, t) {
    let best = null;
    for (const r of rows) if (r.time_ms > t && (best === null || r.time_ms < best)) best = r.time_ms;
    for (const car of cars) {
      const i = lastAt(car.events, t) + 1;
      if (i < car.events.length && (best === null || car.events[i].t_ms < best)) best = car.events[i].t_ms;
    }
    return best;
  }

  function mean(values) {
    return values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0;
  }

  // Mean time of the trip alone: every passenger finds a car waiting and rides non-stop.
  function nonStopMs(times, cars) {
    const byId = new Map(cars.map((c) => [c.id, c]));
    return mean(times.map((p) => {
      const car = byId.get(p.car) || cars[0];
      return travelMs(Math.abs(p.dst - p.src), car.v, car.a);
    }));
  }

  function decisionIndex(records) {
    const out = new Map();
    for (const r of records) if (r.type === "decision") out.set(r.request_id, r);
    return out;
  }

  // A decision in plain terms: candidates by cost, the car that would have arrived first, and
  // how much the chosen car saves over the next best.
  function explainDecision(d) {
    const rows = d.candidates.map((c) => ({
      id: c.elevator_id,
      eligible: c.eligible,
      chosen: c.elevator_id === d.chosen,
      pickup_ms: c.pickup_eta_ms,
      own_ms: c.own_time_ms,
      delay_ms: c.delay_others_ms,
      cost_ms: c.cost_ms,
    }));
    const ok = rows.filter((r) => r.eligible);
    let first = null;
    for (const r of ok) if (!first || r.pickup_ms < first.pickup_ms) first = r;
    const chosen = rows.find((r) => r.chosen) || null;
    const others = ok.filter((r) => !r.chosen).map((r) => r.cost_ms);
    const next = others.length ? Math.min(...others) : null;
    rows.sort((x, y) => (x.eligible === y.eligible ? x.cost_ms - y.cost_ms : x.eligible ? -1 : 1));
    return {
      request_id: d.request_id,
      t_ms: d.t_ms,
      chosen,
      first,
      rows,
      saved_ms: chosen && next !== null ? next - chosen.cost_ms : 0,
      tie: chosen !== null && next !== null && next === chosen.cost_ms,
      relaxed: d.capacity_relaxed === true,
    };
  }

  // One passenger across the retry chain, in time order (elevsim.explain.journey):
  // call, pickup, bounce, retry, ..., dropoff.
  function journey(rows, records, id) {
    const base = baseId(id);
    const byId = new Map();
    for (const r of rows) {
      if (!byId.has(r.request_id)) byId.set(r.request_id, {});
      byId.get(r.request_id)[r.event] = r;
    }
    if (!byId.has(base)) return [];
    const bounces = new Map();
    for (const r of records) if (r.type === "bounce") bounces.set(r.request_id, r);
    const steps = [];
    let rid = base;
    while (rid) {
      const ev = byId.get(rid) || {};
      const step = (kind, r) => steps.push({ kind, t: r.time_ms, id: rid, car: r.elevator_id, floor: r.floor });
      if (ev.ASSIGN) step(rid === base ? "call" : "retry", ev.ASSIGN);
      if (ev.PICKUP) step("pickup", ev.PICKUP);
      const b = bounces.get(rid);
      if (b) steps.push({ kind: "bounce", t: b.t_ms, id: rid, car: b.elevator_id, floor: b.floor, reason: b.reason });
      if (ev.DROPOFF) step("dropoff", ev.DROPOFF);
      rid = b ? b.retry_request_id : null;
    }
    return steps;
  }

  // A car's path for the space-time chart: its floor every stepMs, the door-open stops and the
  // out-of-service spans.
  function carTrack(car, endMs, stepMs) {
    const floors = [];
    for (let t = 0; t <= endMs; t += stepMs) floors.push(carStateAt(car, t).floor);
    const stops = [];
    let open = null;
    for (const e of car.events) {
      if (e.event === "doors_opened" && open === null) open = { from: e.t_ms - car.door_open_ms, floor: e.state.floor };
      if (e.event === "doors_closed" && open !== null) {
        stops.push({ ...open, to: e.t_ms });
        open = null;
      }
    }
    if (open !== null) stops.push({ ...open, to: endMs });
    return { step: stepMs, floors, stops };
  }

  function trackFloorAt(track, t) {
    const x = Math.max(0, t / track.step);
    const i = Math.min(track.floors.length - 1, Math.floor(x));
    const j = Math.min(track.floors.length - 1, i + 1);
    return track.floors[i] + (track.floors[j] - track.floors[i]) * (x - i);
  }

  function callsPerBin(times, endMs, binMs) {
    const bins = new Array(Math.max(1, Math.ceil(endMs / binMs))).fill(0);
    for (const p of times) bins[Math.min(bins.length - 1, Math.floor(p.call_ms / binMs))] += 1;
    return bins;
  }

  // People waiting at t = 0, step, 2 step, ... endMs: one sweep, so a live run can redo it often.
  function waitingSeries(intervals, endMs, stepMs) {
    const n = Math.floor(endMs / stepMs) + 1;
    const diff = new Array(n + 1).fill(0);
    for (const w of intervals) {
      const a = Math.ceil(w.from / stepMs);
      const b = w.to === Infinity ? n : Math.min(n, Math.ceil(w.to / stepMs));
      if (a < b) {
        diff[a] += 1;
        diff[b] -= 1;
      }
    }
    const out = [];
    let k = 0;
    for (let i = 0; i < n; i++) out.push((k += diff[i]));
    return out;
  }

  function outages(cars) {
    const out = [];
    for (const car of cars) {
      let start = null;
      for (const e of car.events) {
        if (e.event === "out_of_service" && start === null) start = e.t_ms;
        if (e.event === "in_service" && start !== null) {
          out.push({ car: car.id, from: start, to: e.t_ms });
          start = null;
        }
      }
      if (start !== null) out.push({ car: car.id, from: start, to: Infinity });
    }
    return out;
  }

  // How long a caller has been waiting, in three steps for the scene's colours.
  function waitTone(ms) {
    if (ms < 30000) return "fresh";
    if (ms < 60000) return "long";
    return "late";
  }

  function waitingAt(intervals, t) {
    const counts = {};
    for (const w of intervals) {
      if (w.from <= t && t < w.to) counts[w.floor] = (counts[w.floor] || 0) + 1;
    }
    return counts;
  }

  function runEndMs(rows, records) {
    let end = 0;
    for (const r of rows) end = Math.max(end, r.time_ms);
    for (const r of records) end = Math.max(end, r.t_ms || 0);
    return end;
  }

  // The Live tab's numbers at time t (ADR-0018): passengers delivered, how many are waiting now, the
  // mean time from call to destination, and the mean and longest wait, all over everyone who has
  // called. Time to destination counts the call to the final drop-off, or to t for anyone still on
  // the way (waiting or riding). A passenger who boarded counts the call to
  // their last boarding (after a bounce or an evacuation, as elevsim.metrics); one still waiting
  // counts the call to t. Counting only the delivered would favour a method that leaves people
  // waiting once the building is past its capacity.
  function liveStats(rows, intervals, t) {
    const shown = rows.filter((r) => r.time_ms <= t);
    const waitingSince = new Map();
    for (const w of intervals) if (w.from <= t && t < w.to) waitingSince.set(w.base, w.call);
    const calls = new Map();
    for (const r of shown) {
      const b = baseId(r.request_id);
      if (!calls.has(b)) calls.set(b, { call: null, pickup: -1, dropoff: -1 });
      const c = calls.get(b);
      if (r.event === "ASSIGN" && r.request_id === b) c.call = r.time_ms;
      if (r.event === "PICKUP") c.pickup = Math.max(c.pickup, r.time_ms);
      if (r.event === "DROPOFF") c.dropoff = r.time_ms;
    }
    const waits = [];
    const totals = [];
    for (const [b, c] of calls) {
      if (c.call === null) continue;
      if (waitingSince.has(b)) waits.push(t - c.call);
      else if (c.pickup >= 0) waits.push(c.pickup - c.call);
      // DROPOFF is written only at the destination (an evacuation or a bounce writes none).
      totals.push(c.dropoff >= 0 ? c.dropoff - c.call : t - c.call);
    }
    return {
      delivered: passengerTimes(shown).length,
      mean_wait_ms: waits.length ? mean(waits) : 0,
      mean_total_ms: totals.length ? mean(totals) : 0,
      longest_wait_ms: waits.reduce((m, w) => Math.max(m, w), 0),
      waiting: waitingSince.size,
    };
  }

  // Live settings from a link, checked against what the page offers (live.json): a value it does not
  // offer (a typed lp=evening, an lb past the last building) falls back to the default.
  function liveOptions(opts, data, defaults) {
    const o = { ...opts };
    if (!Number.isInteger(o.building) || !data.buildings[o.building]) o.building = defaults.building;
    if (!(o.profile in data.profiles)) o.profile = defaults.profile;
    if (!data.baselines.includes(o.baseline)) {
      o.baseline = defaults.baseline;
      o.compare = false; // a comparison with an unknown method is not one the link asked for
    }
    if (!(o.load >= 0.25 && o.load <= 3)) o.load = defaults.load;
    if (!Number.isInteger(o.k) || o.k < 0) o.k = defaults.k;
    return o;
  }

  // The stops a car will make next: its plan without the stop it is serving where it stands. A floor
  // can come back later in the plan (up to 6 for one caller, back to 5 for another), so only the head
  // is dropped.
  function nextStops(queue, floor, moving) {
    return !moving && queue.length && queue[0] === floor ? queue.slice(1) : queue;
  }

  // A time-axis step of 1, 2, 5, 10, 15 or 30 minutes, or whole hours: the smallest that puts at
  // most `most` marks on 0..endMs.
  function tickStepMs(endMs, most) {
    const fits = (m) => Math.floor(endMs / (m * 60000)) + 1 <= most;
    for (const m of [1, 2, 5, 10, 15, 30]) if (fits(m)) return m * 60000;
    let m = 60;
    while (!fits(m)) m += 60;
    return m * 60000;
  }

  // The ESP32 tab's evidence per kind of target: calls compared and answered, answers that differed,
  // the median compute time, and whether the kind is complete (every call answered, none different).
  function boardSummary(board) {
    const kinds = {};
    for (const t of board) {
      const k = t.target.startsWith("tcp:") ? "tcp" : t.target;
      const g = (kinds[k] = kinds[k] || { answered: 0, compared: 0, mismatches: 0, compute_us: null });
      g.answered += t.answered;
      g.compared += t.compared;
      g.mismatches += t.mismatches;
      if (t.compute_us) g.compute_us = t.compute_us.median;
    }
    for (const g of Object.values(kinds)) g.complete = g.answered === g.compared && g.mismatches === 0;
    const all = Object.values(kinds);
    return {
      kinds,
      answered: all.reduce((a, g) => a + g.answered, 0),
      mismatches: all.reduce((a, g) => a + g.mismatches, 0),
    };
  }

  return {
    liveOptions, nextStops, tickStepMs, boardSummary, liveStats, parseCsv, parseTrace, travelS, travelMs, positionAt, buildCars, carStateAt,
    passengerIntervals, waitingAt, runEndMs, passengerTimes, mean, nonStopMs, decisionIndex,
    explainDecision, callsPerBin, waitingSeries, outages, waitTone, dropoffs, queueOrder, p95,
    carStatusAt, nextEventMs, journey, carTrack, trackFloorAt, baseId,
  };
});
