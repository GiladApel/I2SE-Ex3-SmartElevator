// CPython's random.Random, transcribed bit for bit (ADR-0009, ADR-0018): MT19937 seeded by
// init_by_array, random(), gauss(), expovariate() and choice(). The live simulation draws the same
// boarding times and arrivals as elevsim, so a session replays on the PC byte for byte.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ElevRng = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const N = 624;
  const M = 397;
  const TWOPI = 2.0 * Math.PI;

  class PyRandom {
    // key: the seed as 32-bit words, least significant first (CPython's random_seed).
    constructor(key) {
      this.mt = new Uint32Array(N);
      this.mti = N;
      this.gaussNext = null;
      this.initByArray(key.length ? key : [0]);
    }

    static fromInt(seed) {
      let n = BigInt(seed);
      if (n < 0n) n = -n;
      const key = [];
      while (n > 0n) {
        key.push(Number(n & 0xffffffffn));
        n >>= 32n;
      }
      return new PyRandom(key);
    }

    // random.Random(str): version 2 seeds from int.from_bytes(text + sha512(text)), big-endian.
    static async fromString(text) {
      const bytes = new TextEncoder().encode(text);
      const digest = new Uint8Array(await globalThis.crypto.subtle.digest("SHA-512", bytes));
      const all = new Uint8Array(bytes.length + digest.length);
      all.set(bytes);
      all.set(digest, bytes.length);
      const key = [];
      for (let end = all.length; end > 0; end -= 4) {
        let w = 0;
        for (let i = Math.max(0, end - 4); i < end; i++) w = w * 256 + all[i];
        key.push(w >>> 0);
      }
      while (key.length > 1 && key[key.length - 1] === 0) key.pop();
      return new PyRandom(key);
    }

    initGenrand(s) {
      const mt = this.mt;
      mt[0] = s >>> 0;
      for (let i = 1; i < N; i++) {
        const prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
        mt[i] = (Math.imul(1812433253, prev) + i) >>> 0;
      }
      this.mti = N;
    }

    initByArray(key) {
      const mt = this.mt;
      this.initGenrand(19650218);
      let i = 1;
      let j = 0;
      for (let k = Math.max(N, key.length); k; k--) {
        const prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
        mt[i] = ((mt[i] ^ Math.imul(prev, 1664525)) + key[j] + j) >>> 0;
        i++;
        j++;
        if (i >= N) {
          mt[0] = mt[N - 1];
          i = 1;
        }
        if (j >= key.length) j = 0;
      }
      for (let k = N - 1; k; k--) {
        const prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
        mt[i] = ((mt[i] ^ Math.imul(prev, 1566083941)) - i) >>> 0;
        i++;
        if (i >= N) {
          mt[0] = mt[N - 1];
          i = 1;
        }
      }
      mt[0] = 0x80000000;
    }

    genrandUint32() {
      const mt = this.mt;
      if (this.mti >= N) {
        let kk = 0;
        for (; kk < N - M; kk++) {
          const y = (mt[kk] & 0x80000000) | (mt[kk + 1] & 0x7fffffff);
          mt[kk] = mt[kk + M] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
        }
        for (; kk < N - 1; kk++) {
          const y = (mt[kk] & 0x80000000) | (mt[kk + 1] & 0x7fffffff);
          mt[kk] = mt[kk + (M - N)] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
        }
        const y = (mt[N - 1] & 0x80000000) | (mt[0] & 0x7fffffff);
        mt[N - 1] = mt[M - 1] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
        this.mti = 0;
      }
      let y = mt[this.mti++];
      y ^= y >>> 11;
      y ^= (y << 7) & 0x9d2c5680;
      y ^= (y << 15) & 0xefc60000;
      y ^= y >>> 18;
      return y >>> 0;
    }

    random() {
      const a = this.genrandUint32() >>> 5;
      const b = this.genrandUint32() >>> 6;
      return (a * 67108864.0 + b) * (1.0 / 9007199254740992.0);
    }

    // getrandbits(k) for 0 < k <= 32: the top k bits of one output.
    getrandbits(k) {
      return this.genrandUint32() >>> (32 - k);
    }

    gauss() {
      let z = this.gaussNext;
      this.gaussNext = null;
      if (z === null) {
        const x2pi = this.random() * TWOPI;
        const g2rad = Math.sqrt(-2.0 * Math.log(1.0 - this.random()));
        z = Math.cos(x2pi) * g2rad;
        this.gaussNext = Math.sin(x2pi) * g2rad;
      }
      return 0.0 + z * 1.0;
    }

    expovariate(lambd) {
      return -Math.log(1.0 - this.random()) / lambd;
    }

    choice(seq) {
      if (!seq.length) throw new Error("Cannot choose from an empty sequence");
      const n = seq.length;
      const k = 32 - Math.clz32(n);
      let r = this.getrandbits(k);
      while (r >= n) r = this.getrandbits(k);
      return seq[r];
    }
  }

  return { PyRandom };
});
