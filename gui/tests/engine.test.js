// The browser engine against the Python engine (ADR-0018): byte-identical output.csv and trace on
// every recorded run. Needs gui/elevcore.wasm: scripts/wasm.sh (CI builds it).
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const ElevCore = require("../core.js");
const E = require("../engine.js");

const REPO = path.join(__dirname, "..", "..");
const read = (rel) => fs.readFileSync(path.join(REPO, rel));
const sha = (bytes) => crypto.createHash("sha256").update(bytes).digest("hex");

let corePromise = null;
function core() {
  corePromise = corePromise || ElevCore.load(read("gui/elevcore.wasm"));
  return corePromise;
}

function config(rel) {
  const bytes = read(rel);
  return E.parseConfig(JSON.parse(bytes.toString("utf8")), sha(bytes));
}

async function simulate(buildingRel, strategy, requests, outages = []) {
  const c = await core();
  const cfg = config(buildingRel);
  const cars = E.buildCars(cfg);
  const sim = new E.Simulator(c, cfg, cars, E.makeAllocator(c, strategy, cars), 75.0, E.LIMITS, outages);
  return { cfg, cars, result: sim.run(requests) };
}

test("python-style numbers: decimal seconds, ms text, float repr", () => {
  assert.equal(E.secondsToMs("12.3455"), 12346);
  assert.equal(E.secondsToMs(0.3), 300);
  assert.equal(E.secondsToMs("7"), 7000);
  assert.equal(E.formatMs(5), "0.005");
  assert.equal(E.pyFloat(75), "75.0");
  assert.equal(E.dumps({ time_s: 2, load_kg: 150, persons: 2, s: "é" }), '{"time_s":2.0,"load_kg":150.0,"persons":2,"s":"\\u00e9"}');
});

const manifest = JSON.parse(read("gui/scenarios.json"));
for (const sc of manifest.scenarios) {
  const dir = `gui/runs/${sc.id}`;
  const compare = JSON.parse(read(`${dir}/compare.json`));
  for (const run of compare.runs) {
    test(`scenario ${sc.id}, ${run.strategy}: output.csv and trace.jsonl byte for byte`, async () => {
      const reqBytes = read(`${dir}/requests.csv`);
      const cfg0 = config(sc.building);
      const outages = E.resolveOutages(sc.outages || [], cfg0);
      const { cfg, cars, result } = await simulate(sc.building, run.strategy, E.parseRequests(reqBytes.toString("utf8")), outages);
      const runDir = run.dir ? `${dir}/${run.dir}` : dir;
      assert.equal(E.formatOutput(result.rows), read(`${runDir}/output.csv`).toString("utf8"));
      const name = run.strategy === compare.proposed ? sc.id : run.strategy;
      const header = E.runHeader(name, run.strategy, cfg, cars, sha(reqBytes), (await core()).coreHash);
      assert.equal(E.traceText(header, result.trace), read(`${runDir}/trace.jsonl`).toString("utf8"));
    });
  }
}

// tests/golden/runs.py: trace records without a header, and the run counters.
const GOLDEN_RUNS = {
  hand_4x2: ["configs/buildings/hand_4x2.json", "marginal_cost", [], "tests/golden/hand_4x2/requests.csv"],
  example_outage: ["configs/buildings/example.config.json", "marginal_cost", [{ car_idx: 0, start_ms: 15000, end_ms: 45000 }]],
  hand_4x2_crowd: ["configs/buildings/hand_4x2.json", "nearest_car", []],
};
for (const [name, [building, strategy, outages, reqRel]] of Object.entries(GOLDEN_RUNS)) {
  test(`golden run ${name}: rows, trace records and counts`, async () => {
    const dir = `tests/golden/runs/${name}`;
    const reqs = E.parseRequests(read(reqRel || `${dir}/requests.csv`).toString("utf8"));
    const { result } = await simulate(building, strategy, reqs, outages);
    assert.equal(E.formatOutput(result.rows), read(`${dir}/output.csv`).toString("utf8"));
    assert.equal(result.trace.map((r) => E.dumps(r) + "\n").join(""), read(`${dir}/trace.jsonl`).toString("utf8"));
    const counts = JSON.parse(read(`${dir}/counts.json`));
    for (const [k, v] of Object.entries(counts)) assert.equal(result[k], v, k);
  });
}

// tests/golden: the hand-solved scenario and the contract example, every expected strategy.
const EXPECTED = [
  ["hand_4x2", "configs/buildings/hand_4x2.json"],
  ["contract_example", "configs/buildings/example_std0.json"],
];
for (const [dir, building] of EXPECTED) {
  for (const file of fs.readdirSync(path.join(REPO, "tests", "golden", dir)).filter((f) => f.startsWith("expected_"))) {
    const strategy = file.slice("expected_".length, -".csv".length);
    test(`golden ${dir}, ${strategy}: output.csv`, async () => {
      const reqs = E.parseRequests(read(`tests/golden/${dir}/requests.csv`).toString("utf8"));
      const { result } = await simulate(building, strategy, reqs);
      assert.equal(E.formatOutput(result.rows), read(`tests/golden/${dir}/${file}`).toString("utf8"));
    });
  }
}

test("a run stepped in slices equals the run in one go", async () => {
  const sc = manifest.scenarios.find((s) => s.id === "outage");
  const reqs = E.parseRequests(read(`gui/runs/${sc.id}/requests.csv`).toString("utf8"));
  const c = await core();
  const cfg = config(sc.building);
  const cars = E.buildCars(cfg);
  const whole = await simulate(sc.building, "marginal_cost", reqs, E.resolveOutages(sc.outages, cfg));
  const sim = new E.Simulator(c, cfg, cars, E.makeAllocator(c, "marginal_cost", cars));
  const draws = E.boardingDraws(cfg.seed, reqs.length);
  for (const o of E.resolveOutages(sc.outages, cfg)) sim.addOutage(o.car_idx, o.start_ms, o.end_ms);
  let next = 0;
  for (let t = 0; t <= 2000000; t += 777) {
    while (next < reqs.length && reqs[next].time_ms <= t) {
      sim.addRequest(reqs[next], draws[next]);
      next++;
    }
    sim.advance(t);
  }
  sim.advance(Infinity);
  const sliced = sim.finish();
  assert.equal(E.formatOutput(sliced.rows), E.formatOutput(whole.result.rows));
  assert.deepEqual(sliced.trace, whole.result.trace);
});
