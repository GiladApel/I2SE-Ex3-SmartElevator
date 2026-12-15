// node --test gui/tests  (ADR-0014: the viewer's pure functions, no browser needed)
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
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
