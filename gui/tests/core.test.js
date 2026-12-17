// The C++ core in WebAssembly (ADR-0018): the same answers as the native core on every golden
// vector, and built from the same sources. Needs gui/elevcore.wasm: scripts/wasm.sh (CI builds it).
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const ElevCore = require("../core.js");

const REPO = path.join(__dirname, "..", "..");
const WASM = path.join(REPO, "gui", "elevcore.wasm");
const VECTORS = path.join(REPO, "tests", "parity", "vectors");

async function core() {
  assert.ok(fs.existsSync(WASM), "gui/elevcore.wasm is missing: run scripts/wasm.sh");
  return ElevCore.load(fs.readFileSync(WASM));
}

// core/tools/core_hash.py, transcribed: sorted include/**/*.hpp and src/*.cpp under core/.
function coreHash() {
  const root = path.join(REPO, "core");
  const files = [];
  const walk = (dir) => {
    for (const e of fs.readdirSync(path.join(root, dir), { withFileTypes: true })) {
      const rel = `${dir}/${e.name}`;
      if (e.isDirectory()) walk(rel);
      else if (rel.endsWith(".hpp")) files.push(rel);
    }
  };
  walk("include");
  for (const f of fs.readdirSync(path.join(root, "src"))) if (f.endsWith(".cpp")) files.push(`src/${f}`);
  files.sort();
  const h = crypto.createHash("sha256");
  for (const rel of files) {
    h.update(`${rel}\n`);
    h.update(fs.readFileSync(path.join(root, rel)).toString("latin1").replace(/\r\n/g, "\n"), "latin1");
  }
  return h.digest("hex");
}

test("the module carries the ABI and the hash of the current core sources", async () => {
  const c = await core();
  assert.equal(c.x.elevcore_abi_version(), ElevCore.ABI_VERSION);
  assert.equal(c.coreHash, coreHash());
});

test("every golden vector gets the reference's car and costs", async () => {
  const c = await core();
  const files = fs.readdirSync(VECTORS).filter((f) => f.endsWith(".json"));
  assert.ok(files.length >= 10);
  for (const f of files) {
    const data = JSON.parse(fs.readFileSync(path.join(VECTORS, f), "utf8"));
    const s = c.session();
    assert.equal(s.handle(data.configure).type, "configure_ok", f);
    const bad = [];
    for (const kase of data.cases) {
      const reply = s.handle(kase.msg);
      const got = { elevator_id: reply.response.elevator_id, costs_ms: reply.costs_ms };
      try {
        assert.deepEqual(got, kase.expect);
      } catch {
        bad.push(kase.msg.request.request_id);
      }
    }
    s.close();
    assert.deepEqual(bad, [], f);
  }
});

test("a reply larger than the buffer is retried, and bad input is a status", async () => {
  const c = await core();
  const s = c.session();
  s.cap = 8;
  assert.equal(s.handle({ v: 1, type: "hello", seq: 1 }).type, "hello_ok");
  assert.equal(s.handle({ v: 2, type: "hello", seq: 2 }).code, "bad_message");
  s.close();
  const car = {
    id: "A", floors: [0, 1, 2, 3], capacity: 4, door_open_ms: 1000, door_close_ms: 1000,
    board_mean_ms: 1000, travel_ms: [0, 2000, 3000, 4000], brake_ms: [0, 1000, 2000, 3000],
  };
  const p = c.carPlanner(car);
  const plan = p.plan([0, 0, 0, 0, 0, 0, [[2, 0]], []], 0);
  assert.equal(plan.status, "ok");
  assert.deepEqual(plan.stops.map((st) => st[0]), [2, 0]);
  assert.equal(plan.pickup_ms.length, 1);
  assert.equal(p.plan([0, 0, 0, 0, 0, 0, [[9, 0]], []], 0).status, "bad_input");
  p.close();
  assert.throws(() => c.carPlanner({ id: "B" }), /rejected/);
});

test("memory can grow during a call", async () => {
  const c = await core();
  const before = c.x.memory.buffer.byteLength;
  const s = c.session();
  const reply = s.handle({ v: 1, type: "hello", seq: 1, pad: "x".repeat(4 * before) });
  assert.ok(reply.type === "error" || reply.type === "hello_ok");
  assert.ok(c.x.memory.buffer.byteLength > before);
  s.close();
});
