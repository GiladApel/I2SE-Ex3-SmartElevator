// The C++ core in the browser (ADR-0018): elevcore.wasm through its C ABI, as elevsim.corelib
// does with ctypes on the PC. The module is built without Emscripten's JS glue, so this file is
// the whole loader. Classic script in the browser (window.ElevCore), CommonJS in node --test.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ElevCore = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const ABI_VERSION = 4; // core/capi/elevcore_c.h
  const enc = new TextEncoder();
  const dec = new TextDecoder();

  // The core does no I/O; any import the C++ runtime still declares must never be called, except
  // the growth notice (views are rebuilt after every call anyway).
  function stubImports(module) {
    const imports = {};
    for (const imp of WebAssembly.Module.imports(module)) {
      if (imp.kind !== "function") continue;
      imports[imp.module] = imports[imp.module] || {};
      imports[imp.module][imp.name] =
        imp.name === "emscripten_notify_memory_growth"
          ? () => {}
          : () => {
              throw new Error(`elevcore.wasm called ${imp.module}.${imp.name}`);
            };
    }
    return imports;
  }

  class Core {
    constructor(instance) {
      this.x = instance.exports;
      if (this.x._initialize) this.x._initialize();
      if (this.x.elevcore_abi_version() !== ABI_VERSION) {
        throw new Error(`elevcore.wasm: ABI ${this.x.elevcore_abi_version()} != ${ABI_VERSION}`);
      }
      this.coreHash = this.cString(this.x.elevcore_core_hash());
    }

    bytes() {
      return new Uint8Array(this.x.memory.buffer); // fresh view: memory may have grown
    }

    cString(ptr) {
      const b = this.bytes();
      let end = ptr;
      while (b[end] !== 0) end++;
      return dec.decode(b.subarray(ptr, end));
    }

    alloc(n) {
      const p = this.x.malloc(Math.max(1, n));
      if (!p) throw new Error("elevcore.wasm: out of memory");
      return p;
    }

    putBytes(data) {
      const p = this.alloc(data.length);
      this.bytes().set(data, p);
      return p;
    }

    session() {
      return new Session(this);
    }

    carPlanner(car) {
      return new CarPlanner(this, car);
    }
  }

  class Session {
    constructor(core) {
      this.core = core;
      this.ptr = core.x.elevcore_session_new();
      this.cap = 64 * 1024;
    }

    handleText(text) {
      const c = this.core;
      const data = enc.encode(text);
      const msg = c.putBytes(data);
      try {
        for (;;) {
          const out = c.alloc(this.cap);
          try {
            const n = c.x.elevcore_handle(this.ptr, msg, data.length, out, this.cap);
            if (n >= 0) return dec.decode(c.bytes().slice(out, out + n));
            this.cap = -n + 1;
          } finally {
            c.x.free(out);
          }
        }
      } finally {
        c.x.free(msg);
      }
    }

    handle(msg) {
      return JSON.parse(this.handleText(JSON.stringify(msg)));
    }

    close() {
      if (this.ptr) this.core.x.elevcore_session_free(this.ptr);
      this.ptr = 0;
    }
  }

  // head = [mode, floor, dir, t_ms, target, aux_ms], then waiting [[src, dst], ...] and onboard
  // [dst, ...]: CarSnapshot.to_list() in Python.
  class CarPlanner {
    constructor(core, car) {
      this.core = core;
      const data = enc.encode(JSON.stringify(car));
      const p = core.putBytes(data);
      try {
        this.ptr = core.x.elevcore_car_new(p, data.length);
      } finally {
        core.x.free(p);
      }
      if (!this.ptr) throw new Error(`core rejected car config ${JSON.stringify(car.id)}`);
    }

    plan(snap, nowMs, extra) {
      const c = this.core;
      const waiting = snap[6];
      const onboard = snap[7];
      const nPax = waiting.length + onboard.length + (extra ? 1 : 0);
      const capStops = 4 * nPax + 9;
      const flat = waiting.flat();
      const head = c.alloc(6 * 8);
      const w = c.alloc(4 * flat.length);
      const o = c.alloc(4 * onboard.length);
      const x = extra ? c.alloc(8) : 0;
      const stops = c.alloc(8 * 8 * capStops);
      const pax = c.alloc(8 * 4 * nPax);
      try {
        const mem = c.x.memory.buffer;
        new BigInt64Array(mem, head, 6).set(snap.slice(0, 6).map((v) => BigInt(v)));
        new Int32Array(mem, w, flat.length).set(flat);
        new Int32Array(mem, o, onboard.length).set(onboard);
        if (extra) new Int32Array(mem, x, 2).set(extra);
        const n = c.x.elevcore_car_plan(
          this.ptr, head, w, waiting.length, o, onboard.length, BigInt(nowMs), x,
          stops, capStops, pax, nPax,
        );
        if (n < 0) return { status: n === -1 ? "bad_input" : "buffer" };
        const s = Array.from(new BigInt64Array(c.x.memory.buffer, stops, 8 * n), Number);
        const q = Array.from(new BigInt64Array(c.x.memory.buffer, pax, 4 * nPax), Number);
        const every = (k) => q.filter((_, i) => i % 4 === k);
        return {
          status: "ok",
          stops: Array.from({ length: n }, (_, k) => s.slice(8 * k, 8 * k + 8)),
          pickup_ms: every(0),
          drop_ms: every(1),
          pickup_stop: every(2),
          drop_stop: every(3),
        };
      } finally {
        for (const p of [head, w, o, x, stops, pax]) if (p) c.x.free(p);
      }
    }

    close() {
      if (this.ptr) this.core.x.elevcore_car_free(this.ptr);
      this.ptr = 0;
    }
  }

  // source: the module's bytes (node) or its URL (browser).
  async function load(source) {
    const bytes = typeof source === "string" ? await (await fetch(source)).arrayBuffer() : source;
    const module = await WebAssembly.compile(bytes);
    return new Core(await WebAssembly.instantiate(module, stubImports(module)));
  }

  return { load, ABI_VERSION };
});
