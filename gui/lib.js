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
      out.push({ floor: ev.ASSIGN.floor, from: ev.ASSIGN.time_ms, to: end });
    }
    return out;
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

  return {
    parseCsv, parseTrace, travelS, travelMs, positionAt, buildCars, carStateAt,
    passengerIntervals, waitingAt, runEndMs,
  };
});
