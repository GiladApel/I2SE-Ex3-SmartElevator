// node --test gui/tests  (ADR-0014: the viewer's pure functions, no browser needed)
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const L = require("../lib.js");

const CSV = [
  "request_id,time_s,src,dst,elevator_id,event,floor",
  "R1,0.000,0,3,A,ASSIGN,0",
  "R1,1.000,0,3,A,PICKUP,0",
  "R2,3.000,1,2,B,ASSIGN,1",
  "R2,4.500,1,2,B,PICKUP,1",
  "R1,8.000,0,3,A,DROPOFF,3",
  "R3,5.000,2,0,A,ASSIGN,2",
  "R3-retry1,9.250,2,0,B,ASSIGN,2",
  "R3-retry1,12.000,2,0,B,PICKUP,2",
  "R3-retry1,20.000,2,0,B,DROPOFF,0",
  "",
].join("\n");

const HEADER = {
  type: "run_header",
  cars: [
    { elevator_id: "A", floors: [0, 1, 2, 3], initial_floor: 0, capacity: 4, door_open_ms: 1000,
      door_close_ms: 1000, max_speed_floors_per_s: 1.0, acceleration_floors_per_s2: 1.0 },
  ],
};

function ev(t, event, extra = {}, persons = 0) {
  return { type: "car_event", t_ms: t, elevator_id: "A", event, state: { persons }, ...extra };
}

test("parseCsv reads output.csv with exact milliseconds", () => {
  const rows = L.parseCsv(CSV);
  assert.equal(rows.length, 9);
  assert.deepEqual(rows[0], {
    request_id: "R1", time_ms: 0, src: 0, dst: 3, elevator_id: "A", event: "ASSIGN", floor: 0,
  });
  assert.equal(rows[3].time_ms, 4500);
  assert.equal(L.parseCsv("request_id,time_s,src,dst,elevator_id,event,floor\nX,1599.485,1,2,E1,ASSIGN,1\n")[0].time_ms, 1599485);
  assert.equal(L.parseCsv(CSV.replace(/\n/g, "\r\n")).length, 9);
});

test("parseCsv rejects a file that is not output.csv", () => {
  assert.throws(() => L.parseCsv("request_id,time_s,src,dst\nR1,0,0,1\n"), /header/);
  assert.throws(() => L.parseCsv(CSV.replace("R1,1.000", "R1,1.0x0")), /line 3/);
});

test("parseTrace splits trace.jsonl into the header and the records", () => {
  const text = [JSON.stringify(HEADER), JSON.stringify(ev(0, "idle")), ""].join("\n");
  const trace = L.parseTrace(text);
  assert.equal(trace.header.cars[0].elevator_id, "A");
  assert.equal(trace.records.length, 1);
  assert.throws(() => L.parseTrace(JSON.stringify(ev(0, "idle"))), /run_header/);
});

test("travelMs reproduces the motion tables (elevsim.motion) to the millisecond", () => {
  const e1 = [0, 1, 2, 3, 4].map((d) => L.travelMs(d, 0.8, 0.3)); // contract example E1
  assert.deepEqual(e1, [0, 3651, 5164, 6417, 7667]);
  assert.deepEqual([0, 1, 2, 3].map((d) => L.travelMs(d, 1, 1)), [0, 2000, 3000, 4000]);
});

test("positionAt hits both endpoints exactly and is symmetric in between", () => {
  const trip = { from: 2, to: 6, depart_ms: 10000, v: 0.8, a: 0.3 };
  const T = L.travelMs(4, 0.8, 0.3);
  assert.equal(L.positionAt(trip, 10000), 2);
  assert.equal(L.positionAt(trip, 10000 + T), 6);
  assert.equal(L.positionAt(trip, 10000 + T + 5000), 6);
  assert.ok(Math.abs(L.positionAt(trip, 10000 + T / 2) - 4) < 1e-9);
  const down = { ...trip, from: 6, to: 2 };
  assert.ok(Math.abs(L.positionAt(down, 10000 + T / 4) - (8 - L.positionAt(trip, 10000 + T / 4))) < 1e-9);
  let prev = 2;
  for (let t = 10000; t <= 10000 + T; t += 97) {
    const p = L.positionAt(trip, t);
    assert.ok(p >= prev - 1e-12, "monotonic");
    prev = p;
  }
});

test("carTimeline gives floor, doors and load at any time", () => {
  const records = [
    ev(1000, "doors_opened", {}, 1),
    ev(2000, "dwell_done", {}, 1),
    ev(3000, "doors_closed", {}, 1),
    ev(3000, "depart", { from_floor: 0, to_floor: 3, depart_ms: 3000 }, 1),
    ev(7000, "arrive", {}, 1),
    ev(8000, "doors_opened", {}, 0),
  ];
  const [car] = L.buildCars(HEADER, records);
  const at = (t) => L.carStateAt(car, t);
  assert.deepEqual(at(0), { floor: 0, door: 0.0, persons: 0, mode: "opening" });
  assert.equal(at(500).door, 0.5); // opening from 0 s (initial doors_opened at 1 s)
  assert.deepEqual(at(1500), { floor: 0, door: 1, persons: 1, mode: "open" });
  assert.equal(at(2500).door, 0.5); // closing
  assert.equal(at(3000).floor, 0);
  assert.equal(at(5000).floor, 1.5);
  assert.equal(at(5000).mode, "moving");
  assert.equal(at(7000).floor, 3);
  assert.equal(at(7500).door, 0.5);
  assert.equal(at(9000).persons, 0);
});

test("a retarget keeps the departure and changes the destination", () => {
  const records = [
    ev(0, "depart", { from_floor: 0, to_floor: 3, depart_ms: 0 }),
    ev(500, "retarget", { from_floor: 0, to_floor: 1, depart_ms: 0 }),
    ev(2000, "arrive"),
  ];
  const [car] = L.buildCars(HEADER, records);
  assert.equal(L.carStateAt(car, 2000).floor, 1);
  assert.equal(L.carStateAt(car, 1000).floor, 0.5);
});

test("waitingAt counts callers per floor, including a bounced caller until the retry", () => {
  const rows = L.parseCsv(CSV);
  const w = L.passengerIntervals(rows);
  assert.deepEqual(L.waitingAt(w, 0.5 * 1000), { 0: 1 });
  assert.deepEqual(L.waitingAt(w, 3500), { 1: 1 });
  assert.deepEqual(L.waitingAt(w, 6000), { 2: 1 }); // R3 waits from 5 s
  assert.deepEqual(L.waitingAt(w, 10000), { 2: 1 }); // R3-retry1 still waits until 12 s
  assert.deepEqual(L.waitingAt(w, 13000), {});
  assert.equal(L.runEndMs(rows, []), 20000);
});

test("the shipped demo run (a real trace) replays inside the building", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const dir = path.join(__dirname, "..", "runs", "lunch-office");
  const rows = L.parseCsv(fs.readFileSync(path.join(dir, "output.csv"), "utf-8"));
  const trace = L.parseTrace(fs.readFileSync(path.join(dir, "trace.jsonl"), "utf-8"));
  const cars = L.buildCars(trace.header, trace.records);
  const end = L.runEndMs(rows, trace.records);
  assert.equal(cars.length, 6);
  assert.ok(end > 600000);
  for (let t = 0; t <= end; t += 1500) {
    for (const car of cars) {
      const s = L.carStateAt(car, t);
      assert.ok(s.floor >= 0 && s.floor <= 20, `${car.id} at ${t}: floor ${s.floor}`);
      assert.ok(s.door >= 0 && s.door <= 1 && s.persons <= car.capacity);
    }
  }
  const delivered = rows.filter((r) => r.event === "DROPOFF").length;
  assert.deepEqual(L.waitingAt(L.passengerIntervals(rows), end + 1), {}); // everyone served
  assert.equal(delivered, 181);
});

test("passengerTimes follows elevsim.metrics: call to final dropoff, across a retry", () => {
  const times = L.passengerTimes(L.parseCsv(CSV));
  const byId = Object.fromEntries(times.map((p) => [p.id, p]));
  assert.deepEqual(Object.keys(byId).sort(), ["R1", "R3"]); // R2 has no DROPOFF yet
  assert.equal(byId.R1.total_ms, 8000);
  assert.equal(byId.R1.wait_ms, 1000);
  assert.equal(byId.R3.total_ms, 15000); // 5 s call -> 20 s dropoff, retry included
  assert.equal(byId.R3.wait_ms, 7000);
  assert.equal(byId.R3.car, "B");
  const w = L.passengerIntervals(L.parseCsv(CSV)).find((x) => x.id === "R3-retry1");
  assert.equal(w.base, "R3");
  assert.equal(w.call, 5000); // the waiting colour counts from the original call
  assert.equal(w.from, 9250);
});

test("nonStopMs is the mean trip alone, from the motion tables", () => {
  const [car] = L.buildCars(HEADER, []);
  const times = [{ src: 0, dst: 3, car: "A" }, { src: 2, dst: 1, car: "A" }];
  assert.equal(L.nonStopMs(times, [car]), (4000 + 2000) / 2);
});

test("explainDecision names the closest car and what the chosen one saves", () => {
  const cand = (id, pickup, own, delay, eligible = true) => ({
    elevator_id: id, eligible, pickup_eta_ms: pickup, dropoff_eta_ms: 0,
    own_time_ms: own, delay_others_ms: delay, cost_ms: own + delay,
  });
  const d = {
    type: "decision", t_ms: 476967, request_id: "R149", chosen: "E3", capacity_relaxed: false,
    candidates: [cand("E1", 0, 43700, 19700), cand("E2", 9000, 70000, 0, false), cand("E3", 3400, 46100, 1200), cand("E6", 25200, 57500, 0)],
  };
  const x = L.explainDecision(d);
  assert.equal(x.chosen.id, "E3");
  assert.equal(x.first.id, "E1");
  assert.equal(x.saved_ms, 57500 - 47300);
  assert.equal(x.tie, false);
  assert.deepEqual(x.rows.map((r) => r.id), ["E3", "E6", "E1", "E2"]); // unavailable last
  const tie = L.explainDecision({ ...d, chosen: "E1", candidates: [cand("E1", 0, 1000, 0), cand("E2", 0, 1000, 0)] });
  assert.equal(tie.tie, true);
  assert.equal(tie.saved_ms, 0);
});

test("callsPerBin, waitingSeries, outages and waitTone feed the timeline and the scene", () => {
  const rows = L.parseCsv(CSV);
  assert.deepEqual(L.callsPerBin(L.passengerTimes(rows), 20000, 10000), [2, 0]);
  assert.deepEqual(L.waitingSeries(L.passengerIntervals(rows), 12000, 4000), [1, 1, 1, 0]);
  const [car] = L.buildCars(HEADER, [ev(1000, "out_of_service"), ev(5000, "in_service"), ev(9000, "out_of_service")]);
  assert.deepEqual(L.outages([car]), [{ car: "A", from: 1000, to: 5000 }, { car: "A", from: 9000, to: Infinity }]);
  assert.deepEqual([0, 29999, 30000, 59999, 60000].map(L.waitTone), ["fresh", "fresh", "long", "long", "late"]);
});

test("the demo run's numbers match its summary.json to the millisecond", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const dir = path.join(__dirname, "..", "runs", "lunch-office");
  const rows = L.parseCsv(fs.readFileSync(path.join(dir, "output.csv"), "utf-8"));
  const trace = L.parseTrace(fs.readFileSync(path.join(dir, "trace.jsonl"), "utf-8"));
  const compare = JSON.parse(fs.readFileSync(path.join(dir, "compare.json"), "utf-8"));
  const ours = compare.runs.find((r) => r.strategy === trace.header.strategy);
  const times = L.passengerTimes(rows);
  assert.equal(times.length, ours.delivered);
  assert.equal(Math.round(L.mean(times.map((p) => p.total_ms))) / 1000, ours.total_s.mean);
  assert.equal(Math.round(L.mean(times.map((p) => p.wait_ms))) / 1000, ours.wait_s.mean);
  const why = L.explainDecision(L.decisionIndex(trace.records).get("R149"));
  assert.equal(why.chosen.id, "E3");
  assert.equal(why.first.id, "E1");
  for (const r of compare.runs) {
    if (r.dir === "") continue;
    const alt = path.join(dir, r.dir);
    const t2 = L.parseTrace(fs.readFileSync(path.join(alt, "trace.jsonl"), "utf-8"));
    const p2 = L.passengerTimes(L.parseCsv(fs.readFileSync(path.join(alt, "output.csv"), "utf-8")));
    assert.equal(t2.header.strategy, r.strategy);
    assert.equal(t2.header.requests_sha256, compare.requests_sha256);
    assert.equal(Math.round(L.mean(p2.map((p) => p.total_ms))) / 1000, r.total_s.mean);
  }
});

test("intervals say whether the wait ended in a boarding; dropoffs list the walk-outs", () => {
  const rows = L.parseCsv(CSV);
  const byId = Object.fromEntries(L.passengerIntervals(rows).map((w) => [w.id, w]));
  assert.equal(byId.R1.picked, true);
  assert.equal(byId.R3.picked, false); // bounced: the wait ends at the retry's ASSIGN
  assert.equal(byId.R3.to, 9250);
  assert.equal(byId["R3-retry1"].picked, true);
  assert.deepEqual(L.dropoffs(rows), [
    { id: "R1", base: "R1", floor: 3, car: "A", t: 8000 },
    { id: "R3-retry1", base: "R3", floor: 0, car: "B", t: 20000 },
  ]);
});

test("queueOrder ranks callers per floor and car by call time", () => {
  const w = [
    { id: "a", floor: 2, car: "E1", call: 500, from: 900, to: 5000 },
    { id: "b", floor: 2, car: "E1", call: 100, from: 100, to: 5000 },
    { id: "c", floor: 2, car: "E2", call: 50, from: 50, to: 5000 },
    { id: "d", floor: 3, car: "E1", call: 0, from: 0, to: 800 },
  ];
  assert.deepEqual(Object.fromEntries(L.queueOrder(w, 1000)), { a: 1, b: 0, c: 0 });
});

test("every scenario in scenarios.json is a real, consistent run set", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const crypto = require("node:crypto");
  const gui = path.join(__dirname, "..");
  const manifest = JSON.parse(fs.readFileSync(path.join(gui, "scenarios.json"), "utf-8"));
  const ids = manifest.scenarios.map((s) => s.id);
  assert.ok(ids.includes(manifest.default));
  for (const sc of manifest.scenarios) {
    assert.ok(sc.title.he && sc.title.en && sc.text.he && sc.text.en, sc.id);
    if (sc.twin) assert.ok(ids.includes(sc.twin), sc.id);
    const dir = path.join(gui, "runs", sc.id);
    const cmp = JSON.parse(fs.readFileSync(path.join(dir, "compare.json"), "utf-8"));
    const sha = crypto.createHash("sha256").update(fs.readFileSync(path.join(dir, "requests.csv"))).digest("hex");
    assert.equal(cmp.requests_sha256, sha, sc.id);
    assert.equal(cmp.runs.length, cmp.cars === 1 ? 1 : manifest.strategies.length, sc.id);
    for (const r of cmp.runs) {
      const runDir = path.join(dir, r.dir);
      const trace = L.parseTrace(fs.readFileSync(path.join(runDir, "trace.jsonl"), "utf-8"));
      const times = L.passengerTimes(L.parseCsv(fs.readFileSync(path.join(runDir, "output.csv"), "utf-8")));
      assert.equal(trace.header.strategy, r.strategy, `${sc.id}/${r.strategy}`);
      assert.equal(trace.header.requests_sha256, sha, `${sc.id}/${r.strategy}`);
      assert.equal(trace.header.cars.length, cmp.cars, sc.id);
      assert.equal(times.length, r.delivered, `${sc.id}/${r.strategy}`);
      assert.equal(Math.round(L.mean(times.map((p) => p.total_ms))) / 1000, r.total_s.mean, `${sc.id}/${r.strategy}`);
      assert.equal(Math.round(L.mean(times.map((p) => p.wait_ms))) / 1000, r.wait_s.mean, `${sc.id}/${r.strategy}`);
    }
  }
});

test("carStatusAt reads the planned queue, load and stops so far from the trace", () => {
  const s = (persons, queue, kg) => ({ persons, queue, load_kg: kg });
  const records = [
    { type: "car_event", t_ms: 0, elevator_id: "A", event: "depart", state: s(0, [3, 1], 0), from_floor: 0, to_floor: 3, depart_ms: 0 },
    { type: "car_event", t_ms: 4000, elevator_id: "A", event: "arrive", state: s(1, [3, 1], 75) },
    { type: "car_event", t_ms: 5000, elevator_id: "A", event: "doors_opened", state: s(0, [1], 0) },
  ];
  const [car] = L.buildCars(HEADER, records);
  assert.deepEqual(L.carStatusAt(car, 100), { queue: [3, 1], load_kg: 0, stops: 0, out: false });
  assert.deepEqual(L.carStatusAt(car, 6000), { queue: [1], load_kg: 0, stops: 1, out: false });
  assert.deepEqual(L.carStatusAt(car, -1), { queue: [], load_kg: 0, stops: 0, out: false });
});

test("an out-of-service car has no next stops, though the trace keeps its old plan", () => {
  const dir = path.join(__dirname, "..", "runs", "outage");
  const { header, records } = L.parseTrace(fs.readFileSync(path.join(dir, "trace.jsonl"), "utf8"));
  const e2 = L.buildCars(header, records).find((c) => c.id === "E2");
  assert.deepEqual(L.carStatusAt(e2, 149000).out, false);
  assert.ok(L.carStatusAt(e2, 149000).queue.length > 0);
  assert.deepEqual([L.carStatusAt(e2, 300000).queue, L.carStatusAt(e2, 300000).out], [[], true]);
  assert.equal(L.carStatusAt(e2, 760000).out, false);
});

test("nextEventMs steps to the next row or car event strictly after t", () => {
  const rows = L.parseCsv(CSV);
  const [car] = L.buildCars(HEADER, [ev(2500, "doors_opened")]);
  assert.equal(L.nextEventMs(rows, [car], 0), 1000);
  assert.equal(L.nextEventMs(rows, [car], 1000), 2500);
  assert.equal(L.nextEventMs(rows, [car], 20000), null);
});

test("p95 is nearest-rank, as elevsim.metrics", () => {
  assert.equal(L.p95([]), 0);
  assert.equal(L.p95([5]), 5);
  const v = Array.from({ length: 40 }, (_, i) => i + 1);
  assert.equal(L.p95(v), 38);
});

test("shipped runs: p95 and per-car stops match compare.json", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const gui = path.join(__dirname, "..");
  const manifest = JSON.parse(fs.readFileSync(path.join(gui, "scenarios.json"), "utf-8"));
  for (const sc of manifest.scenarios) {
    const dir = path.join(gui, "runs", sc.id);
    const cmp = JSON.parse(fs.readFileSync(path.join(dir, "compare.json"), "utf-8"));
    for (const r of cmp.runs) {
      const runDir = path.join(dir, r.dir);
      const trace = L.parseTrace(fs.readFileSync(path.join(runDir, "trace.jsonl"), "utf-8"));
      const cars = L.buildCars(trace.header, trace.records);
      const times = L.passengerTimes(L.parseCsv(fs.readFileSync(path.join(runDir, "output.csv"), "utf-8")));
      const stops = cars.reduce((n, c) => n + L.carStatusAt(c, Infinity).stops, 0);
      assert.equal(stops, r.stops, `${sc.id}/${r.strategy}`);
      assert.equal(L.p95(times.map((p) => p.total_ms)) / 1000, r.total_s.p95, `${sc.id}/${r.strategy}`);
      assert.equal(L.p95(times.map((p) => p.wait_ms)) / 1000, r.wait_s.p95, `${sc.id}/${r.strategy}`);
    }
  }
});

test("journey follows a bounce to the retry, as elevsim explain does", () => {
  const dir = path.join(__dirname, "..", "runs", "outage");
  const rows = L.parseCsv(fs.readFileSync(path.join(dir, "output.csv"), "utf8"));
  const { records } = L.parseTrace(fs.readFileSync(path.join(dir, "trace.jsonl"), "utf8"));
  const steps = L.journey(rows, records, "R17");
  assert.deepEqual(steps.map((s) => [s.kind, s.t, s.car, s.floor]), [
    ["call", 114737, "E2", 0],
    ["pickup", 132721, "E2", 0],
    ["bounce", 154367, "E2", 3],
    ["retry", 154367, "E1", 3],
    ["pickup", 170004, "E1", 3],
    ["dropoff", 182747, "E1", 6],
  ]);
  assert.equal(steps[2].reason, "outage_evacuated");
  assert.deepEqual(L.journey(rows, records, "R17-retry1"), steps);
  assert.deepEqual(L.journey(rows, records, "nope"), []);
});

test("explainDecision gives the table elevsim explain prints (R41, office at lunch)", () => {
  const dir = path.join(__dirname, "..", "runs", "office-lunch");
  const { records } = L.parseTrace(fs.readFileSync(path.join(dir, "trace.jsonl"), "utf8"));
  const x = L.explainDecision(L.decisionIndex(records).get("R41"));
  assert.deepEqual(x.rows.map((r) => [r.id, r.chosen, r.pickup_ms - x.t_ms, r.cost_ms]), [
    ["E1", true, 744, 22834],
    ["E2", false, 17293, 38183],
    ["E3", false, 23809, 45899],
  ]);
  assert.equal(x.saved_ms, 38183 - 22834);
});

test("carTrack samples the car's floor and lists its door-open stops", () => {
  const car = L.buildCars(HEADER, [
    ev(0, "depart", { from_floor: 0, to_floor: 2, depart_ms: 0 }),
    ev(3000, "arrive", { floor: 2 }),
    { ...ev(4000, "doors_opened"), state: { persons: 0, floor: 2 } },
    ev(6000, "dwell_done"),
    ev(7000, "doors_closed"),
  ])[0];
  const tr = L.carTrack(car, 8000, 1000);
  assert.equal(tr.floors.length, 9);
  assert.equal(tr.floors[0], 0);
  assert.equal(tr.floors[8], 2);
  assert.deepEqual(tr.stops, [{ from: 3000, to: 7000, floor: 2 }]);
  assert.equal(L.trackFloorAt(tr, 8000), 2);
  assert.ok(L.trackFloorAt(tr, 1500) > 0 && L.trackFloorAt(tr, 1500) < 2);
});

test("live numbers count only what happened by t", () => {
  const rows = L.parseCsv(CSV);
  const iv = L.passengerIntervals(rows);
  // At 10 s: R1 boarded after 1 s and arrived, R2 boarded after 1.5 s and rides, R3 has waited 5 s
  // (bounced at 9.25 s, waiting again): the average counts all three, not only the delivered R1.
  // Time to destination: R1 arrived after 8 s; R2 (riding) and R3 (waiting) count 7 s and 5 s so far.
  assert.deepEqual(L.liveStats(rows, iv, 10000), {
    delivered: 1, mean_wait_ms: 2500, mean_total_ms: (8000 + 7000 + 5000) / 3, longest_wait_ms: 5000, waiting: 1,
  });
  const end = L.liveStats(rows, iv, 20000);
  assert.equal(end.delivered, 2);
  assert.equal(end.waiting, 0);
  assert.equal(end.longest_wait_ms, 7000);
  assert.equal(end.mean_wait_ms, (1000 + 1500 + 7000) / 3);
  assert.equal(end.mean_total_ms, (8000 + 17000 + 15000) / 3); // R2 still riding: 17 s so far
  assert.deepEqual(L.liveStats(rows, iv, 0), { delivered: 0, mean_wait_ms: 0, mean_total_ms: 0, longest_wait_ms: 0, waiting: 1 });
});

test("past capacity, the live average does not favour leaving people waiting", () => {
  // Two methods with the same callers at 0 s; A boards both after 10 s, B boards one after 5 s and
  // leaves the other waiting. By 60 s, B's delivered-only average would be 5 s; counted over
  // everyone who called it is 32.5 s, against A's 10 s.
  const csv = (rowsText) => L.parseCsv(["request_id,time_s,src,dst,elevator_id,event,floor", ...rowsText, ""].join("\n"));
  const a = csv(["P1,0.000,0,3,A,ASSIGN,0", "P2,0.000,0,4,A,ASSIGN,0", "P1,10.000,0,3,A,PICKUP,0", "P2,10.000,0,4,A,PICKUP,0", "P1,20.000,0,3,A,DROPOFF,3", "P2,25.000,0,4,A,DROPOFF,4"]);
  const b = csv(["P1,0.000,0,3,A,ASSIGN,0", "P2,0.000,0,4,B,ASSIGN,0", "P1,5.000,0,3,A,PICKUP,0", "P1,15.000,0,3,A,DROPOFF,3"]);
  assert.equal(L.liveStats(a, L.passengerIntervals(a), 60000).mean_wait_ms, 10000);
  assert.equal(L.liveStats(b, L.passengerIntervals(b), 60000).mean_wait_ms, 32500);
});

test("the waiting series sweep equals counting at every step", () => {
  let seed = 7;
  const rnd = (n) => ((seed = (seed * 1103515245 + 12345) % 2147483648) % n);
  const iv = Array.from({ length: 300 }, () => {
    const from = rnd(100000);
    return { from, to: rnd(10) === 0 ? Infinity : from + rnd(40000) };
  });
  for (const [end, step] of [[120000, 5000], [99999, 1000], [0, 500], [5000, 5000]]) {
    const naive = [];
    for (let t = 0; t <= end; t += step) naive.push(iv.filter((w) => w.from <= t && t < w.to).length);
    assert.deepEqual(L.waitingSeries(iv, end, step), naive);
  }
});

test("the time axis step keeps at most the asked number of marks", () => {
  const min = 60000;
  assert.equal(L.tickStepMs(5 * min, 8), 1 * min);
  assert.equal(L.tickStepMs(7 * min, 8), 1 * min);
  assert.equal(L.tickStepMs(8 * min, 8), 2 * min);
  assert.equal(L.tickStepMs(60 * min, 8), 10 * min);
  assert.equal(L.tickStepMs(61 * min, 60), 2 * min);
  assert.equal(L.tickStepMs(10 * 60 * min, 8), 120 * min);
  for (const end of [0, 1, 59999, 3 * min, 47 * min, 3600000, 9 * 3600000]) {
    assert.ok(Math.floor(end / L.tickStepMs(end, 8)) + 1 <= 8);
  }
});

test("the board summary is complete only when every call was answered with the same answer", () => {
  const row = (target, compared, answered, mismatches, compute) => ({
    target, compared, answered, mismatches, compute_us: compute === undefined ? null : { median: compute },
  });
  const s = L.boardSummary([
    row("loopback", 150, 150, 0),
    row("host", 150, 150, 0, 33),
    row("loopback", 600, 600, 0),
    row("tcp:localhost:4242", 150, 126, 0, 2100),
    row("mock", 150, 150, 2, 45),
  ]);
  assert.deepEqual(s.kinds.loopback, { answered: 750, compared: 750, mismatches: 0, compute_us: null, complete: true });
  assert.equal(s.kinds.host.complete, true);
  assert.equal(s.kinds.tcp.complete, false);
  assert.equal(s.kinds.tcp.compute_us, 2100);
  assert.equal(s.kinds.mock.complete, false);
  assert.equal(s.answered, 1176);
  assert.equal(s.mismatches, 2);
});

test("next stops leave out the stop a standing car is serving, and keep a floor it comes back to", () => {
  assert.deepEqual(L.nextStops([0, 2, 13], 0, false), [2, 13]);
  assert.deepEqual(L.nextStops([5, 6, 5], 5, false), [6, 5]);
  assert.deepEqual(L.nextStops([5, 6, 5], 4, false), [5, 6, 5]);
  assert.deepEqual(L.nextStops([5, 6], 5, true), [5, 6]);
  assert.deepEqual(L.nextStops([], 3, false), []);
});

test("live link settings the page does not offer fall back to the defaults", () => {
  const data = { buildings: [{}, {}], profiles: { lunch: {}, down_peak: {} }, baselines: ["look_eta", "nearest_car"] };
  const defaults = { building: 0, profile: "lunch", load: 1.5, k: 0, baseline: "look_eta", compare: false };
  const good = { building: 1, profile: "down_peak", load: 3, k: 7, baseline: "nearest_car", compare: true };
  assert.deepEqual(L.liveOptions(good, data, defaults), good);
  const bad = { building: 5, profile: "evening", load: Number.NaN, k: -1, baseline: "magic", compare: true };
  assert.deepEqual(L.liveOptions(bad, data, defaults), defaults);
  assert.equal(L.liveOptions({ ...good, baseline: "magic" }, data, defaults).compare, false);
});
