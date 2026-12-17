// The simulator's event loop in the browser (ADR-0018): src/elevsim/sim/engine.py transcribed,
// with the pieces of motion.py, carmodel.py, contract.py and alloc.py it needs. Routing and
// allocation are never re-implemented here: every plan and every choice comes from the C++ core
// (elevcore.wasm through core.js), exactly as in Python. Same inputs give the same output.csv bytes.
// Classic script in the browser (window.ElevEngine), CommonJS in node --test.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./rng.js"));
  } else {
    root.ElevEngine = factory(root.ElevRng);
  }
})(typeof self !== "undefined" ? self : this, function (Rng) {
  "use strict";

  // carmodel.py
  const MODE_IDLE = 0;
  const MODE_MOVING = 1;
  const MODE_OPEN = 2;
  const MODE_CLOSING = 3;
  const MODE_OUT = 4;

  // engine.py: event phases at equal timestamps (ADR-0009), then kinds.
  const PHASE_OUTAGE_END = 0;
  const PHASE_CAR = 1;
  const PHASE_OUTAGE_START = 2;
  const PHASE_CALL = 3;
  const EV_CALL = 0;
  const EV_ARRIVE = 1;
  const EV_DOORS_OPENED = 2;
  const EV_DWELL_DONE = 3;
  const EV_DOORS_CLOSED = 4;
  const EV_OUTAGE_START = 5;
  const EV_OUTAGE_END = 6;

  const LIMITS = { max_retries_per_passenger: 20, drain_horizon_ms: 7200000, max_events_same_time: 100000 };
  const ROUTE_STRATEGIES = ["marginal_cost", "look_eta", "nearest_car", "selfish", "no_capacity_filter"];

  // --- numbers as Python writes them --------------------------------------------------------

  // contract.seconds_to_ms: the decimal value x 1000, rounded half up, from the number's digits.
  function secondsToMs(x) {
    const text = typeof x === "string" ? x.trim() : String(x);
    const m = /^(-?)(\d+)(?:\.(\d*))?$/.exec(text);
    if (!m) throw new Error(`not a plain decimal: ${text}`);
    const frac = (m[3] || "").padEnd(4, "0");
    let ms = Number(m[2]) * 1000 + Number(frac.slice(0, 3));
    if (frac[3] >= "5") ms += 1;
    return m[1] ? -ms : ms;
  }

  function formatMs(ms) {
    if (ms < 0) throw new Error(`negative time ${ms}`);
    return `${Math.floor(ms / 1000)}.${String(ms % 1000).padStart(3, "0")}`;
  }

  // repr() of a Python float in the ranges the simulator writes.
  function pyFloat(v) {
    return Number.isInteger(v) ? v.toFixed(1) : String(v);
  }

  // Fields that are Python floats in the trace; everything else is an int, str, bool or list.
  const FLOAT_KEYS = new Set(["time_s", "load_kg", "max_speed_floors_per_s", "acceleration_floors_per_s2"]);

  // json.dumps escapes every non-ASCII character (ensure_ascii).
  function asciiJson(s) {
    return JSON.stringify(s).replace(/[^\x00-\x7f]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
  }

  // json.dumps(obj, separators=(",", ":")) for trace records.
  function dumps(v, key) {
    if (v === null) return "null";
    if (typeof v === "number") return FLOAT_KEYS.has(key) ? pyFloat(v) : String(v);
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "string") return asciiJson(v);
    if (Array.isArray(v)) return `[${v.map((x) => dumps(x, key)).join(",")}]`;
    return `{${Object.keys(v).map((k) => `${JSON.stringify(k)}:${dumps(v[k], k)}`).join(",")}}`;
  }

  // --- contract.py ---------------------------------------------------------------------------

  function floorsOf(spec) {
    if (Array.isArray(spec)) return spec.map(Number).sort((a, b) => a - b);
    const out = [];
    for (let f = Number(spec.min); f <= Number(spec.max); f++) out.push(f);
    return out;
  }

  // A parsed SimulationConfig from the contract JSON object (already validated by elevsim).
  function parseConfig(obj, sha256) {
    const b = obj.building;
    const meta = b.metadata || {};
    return {
      seed: Number(obj.seed),
      sha256: sha256 || "",
      building: {
        name: b.name,
        floors: floorsOf(b.floors),
        lobby_floor: meta.lobby_floor ?? null,
        occupants: meta.occupants ?? null,
        elevators: b.elevators.map((e) => ({
          id: e.id,
          floors: floorsOf(e.floors),
          initial_floor: Number(e.initial_floor),
          max_weight_kg: Number(e.max_weight_kg),
          max_persons: Number(e.max_persons),
          door_open_ms: secondsToMs(e.door_open_s),
          door_close_ms: secondsToMs(e.door_close_s),
          max_speed: Number(e.max_speed_floors_per_s),
          accel: Number(e.acceleration_floors_per_s2),
          board_mean_s: Number(e.boarding_time_s.mean),
          board_std_s: Number(e.boarding_time_s.std),
          board_min_ms: secondsToMs(e.boarding_time_s.min),
        })),
      },
    };
  }

  function parseRequests(text) {
    const lines = text.replace(/\r\n/g, "\n").split("\n").filter((l) => l.length);
    return lines.slice(1).map((l) => {
      const [id, t, src, dst] = l.split(",");
      return { request_id: id, time_ms: secondsToMs(t), src: Number(src), dst: Number(dst) };
    });
  }

  function requestsCsv(reqs) {
    const lines = ["request_id,time_s,src,dst"];
    for (const r of reqs) lines.push(`${r.request_id},${formatMs(r.time_ms)},${r.src},${r.dst}`);
    return lines.join("\n") + "\n";
  }

  function formatOutput(rows) {
    const lines = ["request_id,time_s,src,dst,elevator_id,event,floor"];
    for (const r of rows) {
      lines.push(`${r.request_id},${formatMs(r.time_ms)},${r.src},${r.dst},${r.elevator_id},${r.event},${r.floor}`);
    }
    return lines.join("\n") + "\n";
  }

  // --- motion.py -----------------------------------------------------------------------------

  const roundHalfUpMs = (seconds) => Math.floor(seconds * 1000 + 0.5);

  function travelS(d, v, a) {
    if (d === 0) return 0.0;
    if (d >= (v * v) / a) return d / v + v / a;
    return 2.0 * Math.sqrt(d / a);
  }

  function carStatic(idx, spec, passengerKg) {
    const span = Math.max(...spec.floors) - Math.min(...spec.floors);
    const v = spec.max_speed;
    const a = spec.accel;
    const travel = [];
    for (let d = 0; d <= span; d++) travel.push(roundHalfUpMs(travelS(d, v, a)));
    const brake = [0];
    for (let d = 1; d <= span; d++) brake.push(travel[d] - roundHalfUpMs(Math.min(v, Math.sqrt(a * d)) / a));
    return {
      idx,
      eid: spec.id,
      floors: spec.floors.slice(),
      capacity: Math.max(0, Math.min(spec.max_persons, Math.floor(spec.max_weight_kg / passengerKg))),
      door_open_ms: spec.door_open_ms,
      door_close_ms: spec.door_close_ms,
      board_mean_ms: roundHalfUpMs(spec.board_mean_s),
      travel_ms: travel,
      brake_ms: brake,
    };
  }

  const serves = (c, f) => c.floors.includes(f);
  const servesBoth = (c, s, d) => serves(c, s) && serves(c, d);

  function toConfig(c) {
    return {
      id: c.eid, floors: c.floors, capacity: c.capacity, door_open_ms: c.door_open_ms,
      door_close_ms: c.door_close_ms, board_mean_ms: c.board_mean_ms, travel_ms: c.travel_ms,
      brake_ms: c.brake_ms,
    };
  }

  function buildCars(config, passengerKg = 75.0) {
    return config.building.elevators.map((e, i) => carStatic(i, e, passengerKg));
  }

  // --- alloc.py --------------------------------------------------------------------------------

  class RoundRobin {
    constructor(cars) {
      this.name = "round_robin";
      this.cars = cars;
      this.last = -1;
    }

    allocate(req, snaps) {
      const m = this.cars.length;
      const serving = [];
      for (let k = 1; k <= m; k++) {
        const i = (this.last + k) % m;
        if (servesBoth(this.cars[i], req.src, req.dst)) {
          if (snaps[i][0] !== MODE_OUT) {
            this.last = i;
            return { car_idx: i, candidates: [], capacity_relaxed: false };
          }
          serving.push(i);
        }
      }
      if (serving.length) {
        serving.sort((a, b) => snaps[a][3] - snaps[b][3] || a - b);
        return { car_idx: serving[0], candidates: [], capacity_relaxed: false };
      }
      throw new Error(`no elevator serves both ${req.src} and ${req.dst}`);
    }

    save() {
      return this.last;
    }

    restore(s) {
      this.last = s;
    }
  }

  class LocalAllocator {
    constructor(core, strategy, cars) {
      this.name = strategy;
      this.cars = cars;
      this.session = core.session();
      this.seq = 0;
      const reply = this.session.handle({ v: 1, type: "configure", seq: 0, config_id: "local", cars: cars.map(toConfig) });
      if (reply.type !== "configure_ok") throw new Error(`core rejected the cars: ${JSON.stringify(reply)}`);
    }

    allocate(req, snaps, nowMs) {
      this.seq += 1;
      const msg = {
        v: 1, type: "allocate", seq: this.seq, config_id: "local", now_ms: nowMs, strategy: this.name,
        request: { request_id: req.request_id, time_s: Number(formatMs(req.time_ms)), src: req.src, dst: req.dst },
        cars: snaps, explain: true,
      };
      const reply = this.session.handle(msg);
      if (reply.type !== "allocation") throw new Error(`core could not allocate ${req.request_id}: ${JSON.stringify(reply)}`);
      const chosen = reply.response.elevator_id;
      const idx = this.cars.findIndex((c) => c.eid === chosen);
      return { car_idx: idx, candidates: reply.candidates, capacity_relaxed: reply.capacity_relaxed };
    }

    save() {
      return this.seq;
    }

    restore(s) {
      this.seq = s;
    }

    close() {
      this.session.close();
    }
  }

  function makeAllocator(core, name, cars) {
    if (name === "round_robin") return new RoundRobin(cars);
    if (!ROUTE_STRATEGIES.includes(name)) throw new Error(`unknown strategy ${name}`);
    return new LocalAllocator(core, name, cars);
  }

  // --- engine.py -------------------------------------------------------------------------------

  // A binary heap of (t, phase, order, seq, kind, gen) tuples, compared in that order.
  class Heap {
    constructor() {
      this.a = [];
    }

    static less(x, y) {
      for (let i = 0; i < 4; i++) if (x[i] !== y[i]) return x[i] < y[i];
      return false;
    }

    push(item) {
      const a = this.a;
      a.push(item);
      let i = a.length - 1;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (!Heap.less(a[i], a[p])) break;
        [a[i], a[p]] = [a[p], a[i]];
        i = p;
      }
    }

    peek() {
      return this.a[0];
    }

    pop() {
      const a = this.a;
      const top = a[0];
      const last = a.pop();
      if (a.length) {
        a[0] = last;
        let i = 0;
        for (;;) {
          const l = 2 * i + 1;
          const r = l + 1;
          let m = i;
          if (l < a.length && Heap.less(a[l], a[m])) m = l;
          if (r < a.length && Heap.less(a[r], a[m])) m = r;
          if (m === i) break;
          [a[i], a[m]] = [a[m], a[i]];
          i = m;
        }
      }
      return top;
    }

    get length() {
      return this.a.length;
    }
  }

  class GuardError extends Error {
    constructor(reason) {
      super(reason);
      this.reason = reason;
    }
  }

  function boardingDraws(seed, n) {
    const rng = Rng.PyRandom.fromInt(seed);
    return Array.from({ length: n }, () => rng.gauss());
  }

  const retryId = (original, k) => `${original}-retry${k}`;

  class Car {
    constructor(stat, spec, planner) {
      this.static = stat;
      this.spec = spec;
      this.planner = planner;
      this.floor = spec.initial_floor;
      this.mode = MODE_IDLE;
      this.direction = 0;
      this.t_ms = 0;
      this.target = 0;
      this.aux_ms = 0;
      this.dwell_end_ms = 0;
      this.closed_at_ms = 0;
      this.stop_count = 0;
      this.gen = 0;
      this.out_until_ms = -1;
      this.evacuating = false;
      this.queue = [];
      this.waiting = [];
      this.onboard = [];
    }

    boardMs(p) {
      const s = this.spec;
      return Math.max(s.board_min_ms, roundHalfUpMs(s.board_mean_s + s.board_std_s * p.z));
    }

    get outOfService() {
      return this.out_until_ms >= 0;
    }

    // CarSnapshot.to_list(); `public` shows an out-of-service car as OUT.
    snapshot(mode, pub) {
      const waiting = this.waiting.map((p) => [p.request.src, p.request.dst]);
      const onboard = this.onboard.map((p) => p.request.dst);
      if (pub && this.outOfService) return [MODE_OUT, this.floor, 0, this.out_until_ms, this.floor, 0, waiting, onboard];
      const m = mode === undefined ? this.mode : mode;
      let t = 0;
      let target = this.floor;
      let aux = 0;
      if (m === MODE_MOVING) {
        t = this.t_ms;
        target = this.target;
      } else if (m === MODE_OPEN) {
        aux = this.aux_ms;
        t = this.aux_ms + this.stop_count * this.static.board_mean_ms;
      } else if (m === MODE_CLOSING) {
        t = this.closed_at_ms;
      }
      return [m, this.floor, this.direction, t, target, aux, waiting, onboard];
    }
  }

  class Simulator {
    constructor(core, config, cars, allocator, passengerKg = 75.0, limits = LIMITS, outages = []) {
      this.config = config;
      this.allocator = allocator;
      this.passengerKg = passengerKg;
      this.limits = limits;
      const specs = config.building.elevators;
      this.cars = cars.map((c) => new Car(c, specs[c.idx], core.carPlanner(toConfig(c))));
      this.heap = new Heap();
      this.seq = 0;
      this.rows = [];
      this.trace = [];
      this.calls = [];
      this.stops = 0;
      this.delivered = 0;
      this.bounces = 0;
      this.evacuations = 0;
      this.outages = outages.slice();
      this.events = 0;
      this.t = 0;
      this.sameT = 0;
      this.lastCall = 0;
      this.originals = 0;
      this.reason = null;
    }

    push(t, phase, order, kind, gen = 0) {
      this.heap.push([t, phase, order, this.seq, kind, gen]);
      this.seq += 1;
    }

    schedule(car, t, kind) {
      car.gen += 1;
      this.push(t, PHASE_CAR, car.static.idx, kind, car.gen);
    }

    call(p, t) {
      this.calls.push(p);
      this.push(t, PHASE_CALL, this.calls.length - 1, EV_CALL);
    }

    // An original request with its boarding draw. Batch runs add them all first; a live session adds
    // each before the clock reaches its time, in file order, which keeps the same event order.
    addRequest(req, z) {
      this.originals += 1;
      this.lastCall = Math.max(this.lastCall, req.time_ms);
      this.call({ request: req, z, retries: 0 }, req.time_ms);
    }

    addOutage(carIdx, startMs, endMs) {
      const k = this.outages.length;
      this.outages.push({ car_idx: carIdx, start_ms: startMs, end_ms: endMs });
      this.push(startMs, PHASE_OUTAGE_START, carIdx, EV_OUTAGE_START, k);
      if (endMs !== null) this.push(endMs, PHASE_OUTAGE_END, carIdx, EV_OUTAGE_END);
    }

    // Live: an open outage gets its end once the car is repaired.
    endOutage(carIdx, endMs) {
      this.push(endMs, PHASE_OUTAGE_END, carIdx, EV_OUTAGE_END);
    }

    run(requests) {
      const draws = boardingDraws(this.config.seed, requests.length);
      requests.forEach((r, i) => this.addRequest(r, draws[i]));
      const outages = this.outages;
      this.outages = [];
      for (const o of outages) this.addOutage(o.car_idx, o.start_ms, o.end_ms);
      this.advance(Infinity);
      return this.finish();
    }

    // Process every event up to and including `until`; returns false once a guard ended the run.
    advance(until) {
      if (this.reason !== null) return false;
      try {
        while (this.heap.length && this.heap.peek()[0] <= until) {
          const [tNext, , order, , kind, gen] = this.heap.pop();
          this.sameT = tNext === this.t ? this.sameT + 1 : 1;
          this.t = tNext;
          if (this.sameT > this.limits.max_events_same_time) throw new GuardError("event_cap");
          if (this.t > this.lastCall + this.limits.drain_horizon_ms) throw new GuardError("drain_horizon");
          if (kind === EV_CALL) {
            this.events += 1;
            this.onCall(this.calls[order], this.t);
            continue;
          }
          const car = this.cars[order];
          if (kind === EV_OUTAGE_START) {
            this.events += 1;
            this.onOutageStart(car, this.outages[gen], this.t);
            continue;
          }
          if (kind === EV_OUTAGE_END) {
            this.events += 1;
            this.onOutageEnd(car, this.t);
            continue;
          }
          if (gen !== car.gen) continue;
          this.events += 1;
          if (kind === EV_ARRIVE) this.onArrive(car, this.t);
          else if (kind === EV_DOORS_OPENED) this.onDoorsOpened(car, this.t);
          else if (kind === EV_DWELL_DONE) {
            car.mode = MODE_CLOSING;
            car.closed_at_ms = this.t + car.spec.door_close_ms;
            this.carEvent(car, this.t, "dwell_done");
            this.schedule(car, car.closed_at_ms, EV_DOORS_CLOSED);
          } else {
            this.carEvent(car, this.t, "doors_closed");
            this.go(car, this.t);
          }
        }
      } catch (err) {
        if (!(err instanceof GuardError)) throw err;
        this.reason = err.reason;
        return false;
      }
      return true;
    }

    finish() {
      const reason = this.reason === null ? "all_delivered" : this.reason;
      const drained = reason === "all_delivered" && this.delivered === this.originals;
      this.trace.push({ type: "run_end", t_ms: this.t, drained, reason });
      for (const c of this.cars) c.planner.close();
      return {
        rows: this.rows, trace: this.trace, drained, end_reason: reason, sim_end_ms: this.t,
        events: this.events, stops: this.stops, delivered: this.delivered, bounces: this.bounces,
        retries: this.calls.length - this.originals, passengers: this.originals, evacuations: this.evacuations,
      };
    }

    // A checkpoint for the live session (ADR-0018): everything that changes, in one structured
    // clone so passengers stay shared between the call list and the cars. Rows and trace records
    // are only ever appended, so their lengths are enough.
    save() {
      const dyn = this.cars.map((c) => {
        const { static: _s, spec: _p, planner: _l, ...rest } = c;
        return rest;
      });
      return {
        state: structuredClone({ cars: dyn, heap: this.heap.a, calls: this.calls, outages: this.outages }),
        n: {
          seq: this.seq, stops: this.stops, delivered: this.delivered, bounces: this.bounces,
          evacuations: this.evacuations, events: this.events, t: this.t, sameT: this.sameT,
          lastCall: this.lastCall, originals: this.originals, reason: this.reason,
        },
        rows: this.rows.length,
        trace: this.trace.length,
        alloc: this.allocator.save(),
      };
    }

    restore(cp) {
      const s = structuredClone(cp.state);
      this.cars.forEach((c, i) => Object.assign(c, s.cars[i]));
      this.heap.a = s.heap;
      this.calls = s.calls;
      this.outages = s.outages;
      Object.assign(this, cp.n);
      this.rows.length = cp.rows;
      this.trace.length = cp.trace;
      this.allocator.restore(cp.alloc);
    }

    // --- planning ---

    plan(car, snap, now) {
      const plan = car.planner.plan(snap, now);
      if (plan.status !== "ok") throw new Error(`core could not plan car ${car.spec.id}: ${plan.status}`);
      car.queue = plan.stops.map((s) => s[0]);
      return plan;
    }

    go(car, t) {
      if (car.evacuating) {
        if (car.onboard.length) this.open(car, t + car.spec.door_open_ms);
        else this.enterOut(car, t);
        return;
      }
      if (car.mode === MODE_OUT) return;
      const plan = this.plan(car, car.snapshot(MODE_IDLE), t);
      if (!plan.stops.length) {
        car.mode = MODE_IDLE;
        car.direction = 0;
        this.carEvent(car, t, "idle");
        return;
      }
      const first = plan.stops[0][0];
      if (first === car.floor) {
        this.open(car, t + car.spec.door_open_ms);
        return;
      }
      car.mode = MODE_MOVING;
      car.t_ms = t;
      car.target = first;
      car.direction = first > car.floor ? 1 : -1;
      this.carEvent(car, t, "depart", first);
      this.schedule(car, t + car.static.travel_ms[Math.abs(first - car.floor)], EV_ARRIVE);
    }

    open(car, openedAt) {
      car.mode = MODE_OPEN;
      car.aux_ms = openedAt;
      car.stop_count = 0;
      this.schedule(car, openedAt, EV_DOORS_OPENED);
    }

    // --- handlers ---

    onCall(p, t) {
      const req = p.request;
      const d = this.allocator.allocate(req, this.cars.map((c) => c.snapshot(undefined, true)), t);
      const car = this.cars[d.car_idx];
      if (!servesBoth(car.static, req.src, req.dst)) throw new Error(`${this.allocator.name} chose ${car.spec.id} for ${req.request_id}`);
      this.row(p, t, car, "ASSIGN", req.src);
      this.trace.push({
        type: "decision", t_ms: t, request_id: req.request_id, strategy: this.allocator.name, source: "local",
        chosen: car.spec.id, capacity_relaxed: d.capacity_relaxed, candidates: d.candidates,
      });
      car.waiting.push(p);
      if (car.outOfService) return;
      if (car.mode === MODE_IDLE) {
        this.go(car, t);
      } else if (car.mode === MODE_MOVING) {
        const plan = this.plan(car, car.snapshot(), t);
        const first = plan.stops[0][0];
        if (first !== car.target) {
          car.target = first;
          this.carEvent(car, t, "retarget", first);
          this.schedule(car, car.t_ms + car.static.travel_ms[Math.abs(first - car.floor)], EV_ARRIVE);
        }
      } else if (car.mode === MODE_OPEN && t >= car.aux_ms) {
        this.boardLate(car, p, t);
      }
    }

    boardLate(car, p, t) {
      const plan = this.plan(car, car.snapshot(), t);
      const idx = car.onboard.length + car.waiting.indexOf(p);
      if (plan.pickup_stop[idx] !== 0 || car.onboard.length >= car.static.capacity) return;
      car.waiting.splice(car.waiting.indexOf(p), 1);
      car.onboard.push(p);
      this.row(p, t, car, "PICKUP", car.floor);
      car.stop_count += 1;
      car.dwell_end_ms = Math.max(car.dwell_end_ms, t) + car.boardMs(p);
      this.schedule(car, car.dwell_end_ms, EV_DWELL_DONE);
    }

    onArrive(car, t) {
      car.floor = car.target;
      this.carEvent(car, t, "arrive");
      this.open(car, t + car.spec.door_open_ms);
    }

    onDoorsOpened(car, t) {
      this.stops += 1;
      let dwell = 0;
      for (const p of car.onboard.filter((q) => q.request.dst === car.floor)) {
        car.onboard.splice(car.onboard.indexOf(p), 1);
        this.row(p, t, car, "DROPOFF", car.floor);
        this.delivered += 1;
        car.stop_count += 1;
        dwell += car.boardMs(p);
      }
      if (car.evacuating) {
        dwell += this.evacuate(car, t);
        car.dwell_end_ms = t + dwell;
        this.carEvent(car, t, "doors_opened");
        this.schedule(car, car.dwell_end_ms, EV_DWELL_DONE);
        return;
      }
      const plan = this.plan(car, car.snapshot(), t);
      const first = plan.stops.length ? plan.stops[0] : null;
      const nOn = car.onboard.length;
      const boarders = car.waiting.filter((_, i) => plan.pickup_stop[nOn + i] === 0);
      for (const p of boarders) {
        car.waiting.splice(car.waiting.indexOf(p), 1);
        if (car.onboard.length < car.static.capacity) {
          car.onboard.push(p);
          this.row(p, t, car, "PICKUP", car.floor);
          car.stop_count += 1;
          dwell += car.boardMs(p);
        } else {
          this.bounce(car, p, t);
        }
      }
      if (first !== null && first[0] === car.floor && first[7] !== 0) car.direction = first[7];
      else if (!car.onboard.length && !car.waiting.length) car.direction = 0;
      car.dwell_end_ms = t + dwell;
      this.carEvent(car, t, "doors_opened");
      this.schedule(car, car.dwell_end_ms, EV_DWELL_DONE);
    }

    bounce(car, p, t) {
      this.bounces += 1;
      this.retry(car, p, t, car.floor, "full");
    }

    retry(car, p, t, src, reason) {
      p.retries += 1;
      if (p.retries > this.limits.max_retries_per_passenger) throw new GuardError("retry_limit");
      const original = p.request.request_id.split("-retry")[0];
      const next = { request_id: retryId(original, p.retries), time_ms: t, src, dst: p.request.dst };
      this.trace.push({
        type: "bounce", t_ms: t, request_id: p.request.request_id, elevator_id: car.spec.id, floor: src,
        reason, retry_request_id: next.request_id,
      });
      p.request = next;
      this.call(p, t);
    }

    // --- outages (ADR-0010) ---

    onOutageStart(car, outage, t) {
      // An open live outage has no end yet; it is never the deciding snapshot (ADR-0018).
      car.out_until_ms = outage.end_ms === null ? Number.MAX_SAFE_INTEGER : outage.end_ms;
      this.carEvent(car, t, "out_of_service");
      for (const p of car.waiting.slice()) {
        car.waiting.splice(car.waiting.indexOf(p), 1);
        this.retry(car, p, t, p.request.src, "outage_waiting");
      }
      if (car.mode === MODE_IDLE) {
        this.enterOut(car, t);
        return;
      }
      car.evacuating = true;
      if (car.mode === MODE_OPEN && t >= car.aux_ms) {
        car.dwell_end_ms = Math.max(car.dwell_end_ms, t) + this.evacuate(car, t);
        this.schedule(car, car.dwell_end_ms, EV_DWELL_DONE);
      }
    }

    evacuate(car, t) {
      let dwell = 0;
      for (const p of car.onboard.slice()) {
        car.onboard.splice(car.onboard.indexOf(p), 1);
        this.evacuations += 1;
        dwell += car.boardMs(p);
        this.retry(car, p, t, car.floor, "outage_evacuated");
      }
      return dwell;
    }

    enterOut(car, t) {
      car.evacuating = false;
      if (!car.outOfService) {
        this.go(car, t);
        return;
      }
      car.mode = MODE_OUT;
      car.direction = 0;
      car.gen += 1;
    }

    onOutageEnd(car, t) {
      car.out_until_ms = -1;
      this.carEvent(car, t, "in_service");
      if (car.mode === MODE_OUT) {
        car.mode = MODE_IDLE;
        this.go(car, t);
      }
    }

    // --- records ---

    row(p, t, car, event, floor) {
      const r = p.request;
      this.rows.push({ request_id: r.request_id, time_ms: t, src: r.src, dst: r.dst, elevator_id: car.spec.id, event, floor });
    }

    carEvent(car, t, event, toFloor) {
      const persons = car.onboard.length;
      const record = {
        type: "car_event", t_ms: t, elevator_id: car.spec.id, event,
        state: { elevator_id: car.spec.id, time_s: t / 1000, floor: car.floor, queue: car.queue.slice(), persons, load_kg: persons * this.passengerKg },
      };
      if (car.mode === MODE_MOVING) {
        record.from_floor = car.floor;
        record.depart_ms = car.t_ms;
      }
      if (toFloor !== undefined) record.to_floor = toFloor;
      this.trace.push(record);
    }
  }

  // cli._write_trace: the run header, then the engine's records.
  function traceText(header, records) {
    return [header, ...records].map((r) => dumps(r)).join("\n") + "\n";
  }

  function runHeader(name, strategy, config, cars, requestsSha, coreHash) {
    return {
      type: "run_header", trace_version: 1, run_name: name, strategy,
      contract_config_sha256: config.sha256, requests_sha256: requestsSha, core_hash: coreHash,
      cars: cars.map((c, i) => {
        const e = config.building.elevators[i];
        return {
          elevator_id: c.eid, floors: c.floors, initial_floor: e.initial_floor, capacity: c.capacity,
          door_open_ms: c.door_open_ms, door_close_ms: c.door_close_ms,
          max_speed_floors_per_s: e.max_speed, acceleration_floors_per_s2: e.accel,
        };
      }),
    };
  }

  // runconfig.resolve_outages
  function resolveOutages(raw, config) {
    const ids = config.building.elevators.map((e) => e.id);
    return raw.map((o) => {
      const idx = ids.indexOf(o.elevator_id);
      if (idx < 0) throw new Error(`outage: unknown elevator ${o.elevator_id}`);
      return { car_idx: idx, start_ms: secondsToMs(o.start_s), end_ms: secondsToMs(o.end_s) };
    });
  }

  return {
    MODE_IDLE, MODE_MOVING, MODE_OPEN, MODE_CLOSING, MODE_OUT, LIMITS,
    secondsToMs, formatMs, pyFloat, dumps, parseConfig, parseRequests, requestsCsv, formatOutput,
    travelS, carStatic, buildCars, servesBoth, makeAllocator, boardingDraws, Simulator, traceText,
    runHeader, resolveOutages,
  };
});
