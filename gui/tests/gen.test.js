// The browser's random streams and traffic generator against Python (ADR-0018): the boarding
// milliseconds and the generated requests, the level the simulator uses them at.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const E = require("../engine.js");
const G = require("../gen.js");
const { PyRandom } = require("../rng.js");

const REPO = path.join(__dirname, "..", "..");
const read = (rel) => fs.readFileSync(path.join(REPO, rel), "utf8");
const sha = (text) => crypto.createHash("sha256").update(text).digest("hex");
const FIX = JSON.parse(read("gui/tests/fixtures/random.json"));
const config = (rel) => E.parseConfig(JSON.parse(read(rel)));
const profile = (name, load, duration) =>
  ({ ...G.parseProfile(JSON.parse(read(`configs/traffic/${name}.json`))), load_factor: load, duration_s: duration });

test("MT19937, random() and choice() equal CPython bit for bit", () => {
  const r = PyRandom.fromInt(2026);
  assert.deepEqual([r.getrandbits(32), r.getrandbits(32)], [511616025, 1372175472]);
  assert.equal(r.random(), 0.5025157552312506);
  assert.equal(r.choice([...Array(380).keys()]), 262);
});

for (const v of FIX.boarding) {
  test(`boarding ms, seed ${v.seed}: ${v.n} draws equal Python`, () => {
    const ms = E.boardingDraws(v.seed, v.n).map((z) => Math.max(v.min_ms, Math.floor((v.mean_s + v.std_s * z) * 1000 + 0.5)));
    assert.deepEqual(ms.slice(0, 8), v.head);
    assert.equal(sha(ms.join(",")), v.sha256);
  });
}

test(`generated requests: ${FIX.arrivals.length} streams equal elevsim generate`, async () => {
  const cfg = config(`configs/buildings/${FIX.building}`);
  let n = 0;
  for (const a of FIX.arrivals) {
    const reqs = await G.generate(cfg, profile(a.profile, a.load, a.duration_s), a.k);
    assert.equal(reqs.length, a.n, `${a.profile} ${a.load} ${a.k}`);
    assert.equal(sha(E.requestsCsv(reqs)), a.sha256, `${a.profile} ${a.load} ${a.k}`);
    n += reqs.length;
  }
  assert.ok(n > 500000);
});

test("the viewer's generated scenarios come out the same", async () => {
  const manifest = JSON.parse(read("gui/scenarios.json"));
  const generated = manifest.scenarios.filter((s) => s.traffic);
  assert.ok(generated.length >= 5);
  for (const sc of generated) {
    const name = path.basename(sc.traffic, ".json");
    const reqs = await G.generate(config(sc.building), profile(name, sc.load, sc.duration_s), 0);
    assert.equal(E.requestsCsv(reqs), read(`gui/runs/${sc.id}/requests.csv`), sc.id);
  }
});

test("the endless stream is generate() cut anywhere", async () => {
  const cfg = config("configs/buildings/office_21f_6c.json");
  const p = profile("lunch", 3.0, 900);
  const whole = await G.generate(cfg, p, 4);
  const s = await G.stream(cfg, p, 4);
  const got = [];
  while (got.length < whole.length) got.push(...s.nextGroup());
  assert.deepEqual(got.slice(0, whole.length).map(({ t_s, ...r }) => r), whole);
});
