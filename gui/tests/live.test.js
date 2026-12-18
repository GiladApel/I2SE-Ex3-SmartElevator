// The live session (ADR-0018): edits roll back and replay, and the result is one ordinary run of
// the session's final inputs, which is what `elevsim replay` checks on the PC.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const ElevCore = require("../core.js");
const E = require("../engine.js");
const { Session } = require("../live.js");

const REPO = path.join(__dirname, "..", "..");
const read = (rel) => fs.readFileSync(path.join(REPO, rel), "utf8");
const FIXTURE = path.join(__dirname, "fixtures", "live-session.json");
const BUILDING = "configs/buildings/office_21f_6c.json";

function profiles() {
  const out = {};
  for (const id of ["up_peak", "down_peak", "lunch", "inter_floor"]) out[id] = JSON.parse(read(`configs/traffic/${id}.json`));
  return out;
}

async function session(strategies, traffic = { profile: "lunch", load: 1.5, k: 3 }) {
  const core = await ElevCore.load(fs.readFileSync(path.join(REPO, "gui", "elevcore.wasm")));
  const text = read(BUILDING);
  const building = { path: BUILDING, text, sha256: crypto.createHash("sha256").update(text).digest("hex") };
  return { core, s: await Session.create(core, building, profiles(), { ...traffic, strategies }) };
}

// The scripted session: passengers, a breakdown and a repair, a second breakdown left open, a new
// rate, all while the clock runs in uneven steps.
async function script(s) {
  const edits = {
    40000: () => s.addPassenger(40000, 0, 17),
    41000: () => s.addPassenger(41000, 12, 3),
    90000: () => s.toggleCar(90000, 2),
    95000: () => s.toggleCar(95000, 4),
    150000: () => s.setTraffic(150000, { load: 2.5 }),
    210000: () => s.toggleCar(210000, 2),
    260000: () => s.addPassenger(260000, 20, 0),
  };
  for (let t = 0; t <= 300000; t += 1337) {
    s.advance(t);
    for (const [at, f] of Object.entries(edits)) {
      if (Number(at) <= t && !f.done) {
        f.done = true;
        await f();
      }
    }
  }
  return 300000;
}

function batch(core, s, strategy, until) {
  const exp = s.exportSession(until);
  const cfg = s.config;
  const cars = E.buildCars(cfg);
  const outages = E.resolveOutages(exp.outages, cfg);
  const sim = new E.Simulator(core, cfg, cars, E.makeAllocator(core, strategy, cars), 75.0, E.LIMITS, outages);
  const res = sim.run(E.parseRequests(exp.requests_csv));
  return E.formatOutput(res.rows.filter((r) => r.time_ms <= until));
}

test("a session with edits equals one run of its final inputs, for ours and the baseline", async () => {
  const { core, s } = await session(["marginal_cost", "look_eta"]);
  const until = await script(s);
  const exp = s.exportSession(until);
  assert.ok(exp.requests_csv.split("\n").length > 150);
  assert.equal(exp.outages.length, 2);
  for (const [i, strategy] of ["marginal_cost", "look_eta"].entries()) {
    assert.equal(exp.runs[i].output_csv, batch(core, s, strategy, until), strategy);
    assert.ok(exp.runs[i].output_csv.includes(",L3,") || exp.runs[i].output_csv.includes("L3,"));
  }
});

test("what was shown before an edit never changes", async () => {
  const { s } = await session(["marginal_cost"]);
  s.advance(60000);
  const shown = s.lanes[0].rows.filter((r) => r.time_ms <= 60000).map((r) => ({ ...r }));
  await s.toggleCar(60000, 0);
  await s.addPassenger(60000, 5, 0);
  assert.deepEqual(s.lanes[0].rows.filter((r) => r.time_ms <= 60000), shown);
  assert.ok(s.lanes[0].trace.some((r) => r.event === "out_of_service" && r.t_ms === 60001));
});

test("the last car in service cannot be broken", async () => {
  const { s } = await session(["marginal_cost"]);
  s.advance(1000);
  for (let i = 0; i < 5; i++) assert.equal(await s.toggleCar(1000, i), true);
  assert.equal(await s.toggleCar(1000, 5), false);
  assert.equal(await s.toggleCar(1000, 0), true); // repairing is always allowed
});

test("the committed session export is what the browser produces (elevsim replay checks it)", async () => {
  const { s } = await session(["marginal_cost", "look_eta"]);
  const until = await script(s);
  const text = JSON.stringify(s.exportSession(until), null, 1) + "\n";
  if (process.env.UPDATE_FIXTURES === "1") fs.writeFileSync(FIXTURE, text);
  assert.equal(text, fs.readFileSync(FIXTURE, "utf8"), "UPDATE_FIXTURES=1 node --test gui/tests/live.test.js");
});

test("smooth on the 6-car office with a comparison: an hour at 60x, frame by frame", async () => {
  const core = await ElevCore.load(fs.readFileSync(path.join(REPO, "gui", "elevcore.wasm")));
  const live = JSON.parse(read("gui/live.json"));
  const L = require("../lib.js");
  const s = await Session.create(core, live.buildings[0], live.profiles, { profile: "lunch", load: 1.5, k: 0, strategies: ["marginal_cost", "look_eta"] });
  const costs = [];
  for (let t = 0; t <= 3600000; t += 1000) {
    const t0 = performance.now();
    if (s.advance(t)) {
      for (const l of s.lanes) {
        const iv = L.passengerIntervals(l.rows);
        const times = L.passengerTimes(l.rows);
        const end = L.runEndMs(l.rows, l.trace);
        L.buildCars(l.header, l.trace);
        L.decisionIndex(l.trace);
        L.callsPerBin(times, end, 60000);
        L.waitingSeries(iv, end, 5000);
      }
    }
    costs.push(performance.now() - t0);
  }
  costs.sort((a, b) => a - b);
  const p95 = costs[Math.floor(costs.length * 0.95)];
  console.log(`per frame: p95 ${p95.toFixed(1)} ms, max ${costs[costs.length - 1].toFixed(1)} ms`);
  assert.ok(p95 < 16, `p95 ${p95} ms`);
});

test("edits at a fractional clock land on whole milliseconds (the page's clock is fractional)", async () => {
  const { core, s } = await session(["marginal_cost"]);
  s.advance(0);
  s.advance(300000.4);
  assert.equal(await s.toggleCar(312345.67, 2), true);
  const req = await s.addPassenger(313000.25, 4, 11);
  await s.setTraffic(320000.9, { load: 2 });
  assert.equal(await s.toggleCar(330000.5, 2), true);
  for (let t = 330000.5; t <= 420000; t += 1000.37) s.advance(t);
  assert.equal(req.time_ms, 313001);
  assert.ok(s.lanes[0].rows.every((r) => Number.isInteger(r.time_ms)));
  assert.deepEqual(s.outages.map((o) => [o.start_ms, o.end_ms]), [[312346, 330001]]);
  assert.equal(s.exportSession(400000).runs[0].output_csv, batch(core, s, "marginal_cost", 400000));
});

test("a lane the retry guard stopped says when; the other lane runs on", async () => {
  // Evening traffic at three times the rate: LOOK gives up on a passenger first (ADR-0018).
  // A cap out of reach: this is the engine's own guard, not the page's overload stop.
  const { s } = await session(["marginal_cost", "look_eta"], { profile: "down_peak", load: 3, k: 0, overloadWaiting: 1e9 });
  let t = 0;
  while (s.lanes[1].stoppedAt === null && t < 3600000) s.advance((t += 2000));
  const [ours, look] = s.lanes;
  assert.equal(look.reason, "retry_limit");
  assert.ok(look.stoppedAt > 0 && look.stoppedAt <= t + 30000);
  assert.ok(look.rows.every((r) => r.time_ms <= look.stoppedAt));
  assert.equal(ours.stoppedAt, null);
  const at = look.stoppedAt;
  s.advance(t + 60000);
  assert.equal(look.stoppedAt, at);
  assert.ok(ours.horizon >= t + 60000);
});

test("past capacity the page stops a building at the waiting cap; the export still replays", async () => {
  // Morning traffic at three times the rate: nobody is turned away, the queue just grows.
  const { core, s } = await session(["marginal_cost", "look_eta"], { profile: "up_peak", load: 3, k: 0, overloadWaiting: 60 });
  let t = 0;
  while (s.lanes.some((l) => l.stoppedAt === null) && t < 1800000) s.advance((t += 2000));
  for (const l of s.lanes) {
    assert.equal(l.stopKind, "overload");
    assert.equal(l.stoppedAt, l.overloadAt);
    assert.ok(l.waiting() > 60);
    assert.ok(l.rows.every((r) => r.time_ms <= l.overloadAt));
  }
  // Stops are found in the lookahead; the clock reaches them later.
  const first = Math.min(...s.lanes.map((l) => l.overloadAt));
  t = Math.max(...s.lanes.map((l) => l.overloadAt)) + 1000;
  s.advance(t);
  const exp = s.exportSession(t);
  assert.equal(exp.until_s * 1000, first);
  for (const [i, strategy] of ["marginal_cost", "look_eta"].entries()) {
    assert.equal(exp.runs[i].output_csv, batch(core, s, strategy, first), strategy);
  }
});
