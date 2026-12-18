// The live simulation (ADR-0018): one or two engines (ours and a baseline) fed the same arrivals,
// passengers and outages. No DOM: the viewer draws `lanes[i].rows` and `.trace` as an ordinary run.
//
// Each engine runs a short lookahead past the shown clock, so the viewer sees what comes next (doors
// opening, the walk to a car) exactly as in a replay. An edit at time t rolls each engine back to a
// checkpoint at or before t, replays the inputs up to t and adds the edit at t + 1 ms: everything
// shown before the edit stays the same, and the session equals one Python run of its final inputs.
// Classic script in the browser (window.ElevLive), CommonJS in node --test.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./rng.js"), require("./engine.js"), require("./gen.js"));
  } else {
    root.ElevLive = factory(root.ElevRng, root.ElevEngine, root.ElevGen);
  }
})(typeof self !== "undefined" ? self : this, function (Rng, E, G) {
  "use strict";

  const LOOKAHEAD_MS = 30000;
  const STEP_MS = 2000; // top the lookahead up in small steps, so an overloaded run stays smooth
  const CHECKPOINT_MS = 10000;
  const KEEP_CHECKPOINTS = 8;
  // Past its capacity a building's queue grows without end, and the core's cost per call grows with
  // it (seconds per step at a thousand waiting). The page stops a building at this many waiting.
  const OVERLOAD_WAITING = 500;

  function insertSorted(list, req) {
    let i = list.length;
    while (i > 0 && G.byFileOrder(list[i - 1], req) > 0) i--;
    list.splice(i, 0, req);
    return i;
  }

  class Lane {
    constructor(session, strategy) {
      const s = session;
      this.strategy = strategy;
      this.cars = E.buildCars(s.config);
      this.allocator = E.makeAllocator(s.core, strategy, this.cars);
      this.sim = new E.Simulator(s.core, s.config, this.cars, this.allocator);
      this.header = E.runHeader("live", strategy, s.config, this.cars, "", s.core.coreHash);
      this.fed = 0; // requests handed to the engine
      this.started = []; // per outage: "open" (no end yet), "closed" (end handed over) or undefined
      this.horizon = -1; // the engine has processed every event up to here
      this.overloadAt = null; // the step at which more than `cap` people were waiting
      this.cap = session.overloadWaiting;
      this.checkpoints = [this.save()];
    }

    get rows() {
      return this.sim.rows;
    }

    get trace() {
      return this.sim.trace;
    }

    get reason() {
      return this.sim.reason;
    }

    // Where this engine's run ended, or null while it runs: a guard of the engine (the event it
    // stopped on) or the page's overload stop (the step at which the queue passed the cap).
    get stoppedAt() {
      if (this.sim.reason !== null) return this.sim.t;
      return this.overloadAt;
    }

    get stopKind() {
      return this.sim.reason !== null ? "guard" : this.overloadAt !== null ? "overload" : null;
    }

    waiting() {
      return this.sim.cars.reduce((n, c) => n + c.waiting.length, 0);
    }

    save() {
      return { t: this.horizon, cp: this.sim.save(), fed: this.fed, started: this.started.slice(), over: this.overloadAt };
    }

    restore(c) {
      this.sim.restore(c.cp);
      this.fed = c.fed;
      this.started = c.started.slice();
      this.horizon = c.t;
      this.overloadAt = c.over;
    }

    // Hand over every input up to `until`, in file order, then process every event up to it.
    advance(session, until) {
      const reqs = session.requests;
      while (this.fed < reqs.length && reqs[this.fed].time_ms <= until) {
        this.sim.addRequest(reqs[this.fed], session.draw(this.fed));
        this.fed += 1;
      }
      session.outages.forEach((o, k) => {
        if (this.started[k] === undefined && o.start_ms <= until) {
          this.sim.addOutage(o.car_idx, o.start_ms, o.end_ms);
          this.started[k] = o.end_ms === null ? "open" : "closed";
        } else if (this.started[k] === "open" && o.end_ms !== null) {
          this.sim.endOutage(o.car_idx, o.end_ms);
          this.started[k] = "closed";
        }
      });
      // In steps, so the overload stop comes before the queue makes a step slow.
      if (this.overloadAt === null) {
        for (let h = Math.min(until, Math.max(this.horizon, 0) + STEP_MS); ; h = Math.min(until, h + STEP_MS)) {
          this.sim.advance(h);
          if (this.waiting() > this.cap) {
            this.overloadAt = h;
            break;
          }
          if (h >= until) break;
        }
      }
      this.horizon = until;
    }

    checkpoint() {
      if (this.horizon - this.checkpoints[this.checkpoints.length - 1].t < CHECKPOINT_MS) return;
      this.checkpoints.push(this.save());
      if (this.checkpoints.length > KEEP_CHECKPOINTS) this.checkpoints.splice(1, 1); // keep t = -1
    }

    rollback(t) {
      while (this.checkpoints.length > 1 && this.checkpoints[this.checkpoints.length - 1].t > t) this.checkpoints.pop();
      this.restore(this.checkpoints[this.checkpoints.length - 1]);
    }
  }

  class Session {
    // building: { path, text } of a contract config; profiles: { id: profile JSON object }.
    constructor(core, building, profiles, opts) {
      this.core = core;
      this.building = building;
      this.config = E.parseConfig(JSON.parse(building.text), building.sha256 || "");
      this.profiles = profiles;
      this.requests = [];
      this.outages = [];
      this.added = 0;
      this.draws = [];
      this.rng = Rng.PyRandom.fromInt(this.config.seed);
      this.traffic = { profile: opts.profile, load: opts.load, k: opts.k };
      this.overloadWaiting = opts.overloadWaiting || OVERLOAD_WAITING;
      this.stream = null;
      this.generatedTo = 0;
      this.lanes = opts.strategies.map((s) => new Lane(this, s));
    }

    static async create(core, building, profiles, opts) {
      const s = new Session(core, building, profiles, opts);
      await s.startStream(0);
      return s;
    }

    // Boarding draws in file order, as elevsim draws them up front (ADR-0009).
    draw(i) {
      while (this.draws.length <= i) this.draws.push(this.rng.gauss());
      return this.draws[i];
    }

    profile() {
      const p = G.parseProfile(this.profiles[this.traffic.profile]);
      return { ...p, load_factor: this.traffic.load, duration_s: Infinity };
    }

    async startStream(fromMs) {
      const n = this.requests.filter((r) => r.request_id.startsWith("R")).length;
      this.stream = await G.stream(this.config, this.profile(), this.traffic.k, fromMs / 1000, n + 1);
      this.generatedTo = fromMs;
    }

    generate(until) {
      while (this.generatedTo <= until) {
        const group = this.stream.nextGroup().map(({ t_s, ...r }) => r);
        for (const r of group) insertSorted(this.requests, r);
        this.generatedTo = group[0].time_ms;
      }
    }

    // Show time t: every engine is about LOOKAHEAD ahead. Returns true when rows changed.
    advance(t) {
      if (this.lanes.every((l) => l.horizon >= t + LOOKAHEAD_MS - STEP_MS)) return false;
      const until = t + LOOKAHEAD_MS;
      this.generate(until);
      for (const l of this.lanes) {
        l.advance(this, until);
        l.checkpoint();
      }
      return true;
    }

    // Edits happen at t + 1 ms: after everything already shown at time t. The page's clock is
    // fractional; every event time is a whole millisecond (ADR-0009), so t is floored first.
    async edit(t, apply) {
      t = Math.floor(t);
      for (const l of this.lanes) {
        l.rollback(t);
        l.advance(this, t);
      }
      await apply(t + 1);
      this.advance(t);
    }

    addPassenger(t, src, dst) {
      t = Math.floor(t);
      this.added += 1;
      const req = { request_id: `L${this.added}`, time_ms: t + 1, src, dst };
      return this.edit(t, () => {
        insertSorted(this.requests, req);
      }).then(() => req);
    }

    // At least one car keeps serving every call, so an open outage's unknown end never decides an
    // allocation (ADR-0018).
    inService() {
      return this.config.building.elevators.map((_, i) => !this.outages.some((o) => o.car_idx === i && o.end_ms === null));
    }

    toggleCar(t, carIdx) {
      const open = this.outages.find((o) => o.car_idx === carIdx && o.end_ms === null);
      if (!open && this.inService().filter(Boolean).length <= 1) return Promise.resolve(false);
      return this.edit(t, (at) => {
        if (open) open.end_ms = at;
        else this.outages.push({ car_idx: carIdx, start_ms: at, end_ms: null });
      }).then(() => true);
    }

    // A new profile, rate or seed from t on: arrivals after t are drawn again.
    setTraffic(t, traffic) {
      return this.edit(t, async (at) => {
        this.traffic = { ...this.traffic, ...traffic };
        this.requests = this.requests.filter((r) => r.time_ms < at || !r.request_id.startsWith("R"));
        await this.startStream(at);
      });
    }

    // What elevsim needs to replay the session up to t (`elevsim replay`, ADR-0018).
    exportSession(t) {
      // Up to the earliest overload stop: past it the page did not run that engine, the PC would.
      t = Math.min(t, ...this.lanes.map((l) => (l.overloadAt === null ? Infinity : l.overloadAt)));
      const reqs = this.requests.filter((r) => r.time_ms <= t);
      const ids = this.config.building.elevators.map((e) => e.id);
      return {
        live_session_version: 1,
        building: this.building.path,
        until_s: Number(E.formatMs(t)),
        requests_csv: E.requestsCsv(reqs),
        outages: this.outages
          .filter((o) => o.start_ms <= t)
          .map((o) => ({
            elevator_id: ids[o.car_idx],
            start_s: Number(E.formatMs(o.start_ms)),
            end_s: Number(E.formatMs(o.end_ms === null || o.end_ms > t ? t + 1 : o.end_ms)),
          })),
        runs: this.lanes.map((l) => ({
          strategy: l.strategy,
          output_csv: E.formatOutput(l.rows.filter((r) => r.time_ms <= t)),
        })),
      };
    }
  }

  return { Session, LOOKAHEAD_MS, OVERLOAD_WAITING };
});
