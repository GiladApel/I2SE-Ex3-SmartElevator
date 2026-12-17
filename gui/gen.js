// Traffic for the live simulation (ADR-0018): elevsim.traffic.generate transcribed, as an endless
// stream. The same building, profile, load factor and k give the same requests as
// `elevsim generate --traffic P --load L --k K`, cut at any duration.
// Classic script in the browser (window.ElevGen), CommonJS in node --test.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./rng.js"), require("./engine.js"));
  } else {
    root.ElevGen = factory(root.ElevRng, root.ElevEngine);
  }
})(typeof self !== "undefined" ? self : this, function (Rng, E) {
  "use strict";

  // traffic.load_profile, from the profile JSON object.
  function parseProfile(obj) {
    return {
      profile: obj.profile,
      duration_s: Number(obj.duration_s),
      incoming: Number(obj.shares.incoming),
      outgoing: Number(obj.shares.outgoing),
      inter_floor: Number(obj.shares.inter_floor),
      rate_pct_occupants_per_5min: obj.rate_pct_occupants_per_5min ?? null,
      rate_per_min: obj.rate_per_min ?? null,
      load_factor: Number(obj.load_factor ?? 1),
      lobby_floor: obj.lobby_floor ?? null,
    };
  }

  function arrivalsPerS(profile, config) {
    let base;
    if (profile.rate_per_min !== null) {
      base = profile.rate_per_min / 60;
    } else {
      const occupants = config.building.occupants;
      if (occupants === null || profile.rate_pct_occupants_per_5min === null) {
        throw new Error("traffic profile: a % rate needs building.metadata.occupants");
      }
      base = (occupants * profile.rate_pct_occupants_per_5min) / 100 / 300;
    }
    return base * profile.load_factor;
  }

  function servable(config, s, d) {
    return s !== d && config.building.elevators.some((e) => e.floors.includes(s) && e.floors.includes(d));
  }

  const byFileOrder = (a, b) => a.time_ms - b.time_ms || (a.request_id < b.request_id ? -1 : a.request_id > b.request_id ? 1 : 0);

  // Requests in file order (time, then id as text), drawn lazily; `startS` and `firstId` let a
  // stream begin mid-session (a new rate) without reusing ids.
  class Stream {
    constructor(rng, config, profile, startS = 0, firstId = 1, prefix = "R") {
      const lobby = profile.lobby_floor !== null ? profile.lobby_floor : config.building.lobby_floor;
      if (lobby === null) throw new Error("traffic profile: no lobby floor");
      const others = config.building.floors.filter((f) => f !== lobby);
      this.rng = rng;
      this.profile = profile;
      this.lobby = lobby;
      this.incoming = others.filter((f) => servable(config, lobby, f));
      this.outgoing = others.filter((f) => servable(config, f, lobby));
      this.inter = [];
      for (const s of others) for (const d of others) if (servable(config, s, d)) this.inter.push([s, d]);
      this.rate = arrivalsPerS(profile, config);
      this.t = startS;
      this.n = firstId - 1;
      this.prefix = prefix;
      this.held = null; // the first request of the next millisecond
    }

    draw() {
      const p = this.profile;
      const rng = this.rng;
      for (;;) {
        this.t += rng.expovariate(this.rate);
        const u = rng.random();
        let src;
        let dst;
        if (u < p.incoming && this.incoming.length) {
          src = this.lobby;
          dst = rng.choice(this.incoming);
        } else if (u < p.incoming + p.outgoing && this.outgoing.length) {
          src = rng.choice(this.outgoing);
          dst = this.lobby;
        } else if (this.inter.length) {
          [src, dst] = rng.choice(this.inter);
        } else {
          continue;
        }
        this.n += 1;
        return { request_id: `${this.prefix}${this.n}`, time_ms: Math.floor(this.t * 1000 + 0.5), src, dst, t_s: this.t };
      }
    }

    // Every request of the next millisecond that has one, sorted as generate() sorts them.
    nextGroup() {
      const first = this.held || this.draw();
      const group = [first];
      for (;;) {
        const r = this.draw();
        if (r.time_ms !== first.time_ms) {
          this.held = r;
          break;
        }
        group.push(r);
      }
      return group.sort(byFileOrder);
    }
  }

  async function stream(config, profile, k, startS, firstId, prefix) {
    const seed = `gen:${config.seed}:${profile.profile}:${E.pyFloat(profile.load_factor)}:${k}`;
    return new Stream(await Rng.PyRandom.fromString(seed), config, profile, startS, firstId, prefix);
  }

  // traffic.generate: the whole duration at once (t <= duration_s, compared before rounding).
  async function generate(config, profile, k = 0) {
    const s = await stream(config, profile, k);
    const out = [];
    for (;;) {
      const group = s.nextGroup();
      const kept = group.filter((r) => r.t_s <= profile.duration_s);
      out.push(...kept);
      if (kept.length < group.length) break;
    }
    return out.map(({ t_s, ...r }) => r).sort(byFileOrder);
  }

  return { parseProfile, arrivalsPerS, stream, generate, byFileOrder };
});
