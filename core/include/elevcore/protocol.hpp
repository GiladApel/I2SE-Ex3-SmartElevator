// PC <-> board message handler, protocol v1 (ADR-0011). The same code runs on the board, in the
// native host, behind the C ABI (loopback, mock board) and in tests. No I/O, no clock: the host
// measures time and owns the line framing.
#pragma once

#include <ArduinoJson.h>

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

#include "elevcore/model.hpp"

namespace elevcore {

constexpr int32_t kProto = 1;
constexpr size_t kMaxLine = 32 * 1024;

// Static configuration kept between requests; everything dynamic arrives with each call.
struct Session {
    std::string core_hash;
    std::string config_id;
    std::vector<CarStatic> cars;
};

// Handle one parsed message; writes the reply object into `reply` (cleared first).
void handle(Session& session, JsonVariantConst msg, JsonDocument& reply);

// Parse one NDJSON line, handle it, serialize the reply (without trailing newline).
// `compute_us` is written into allocation replies (0 when the caller does not measure).
void handle_text(Session& session, const char* data, size_t len, std::string& out,
                 int64_t compute_us = 0);

// sha256 of the core sources, baked in at build time (core/tools/core_hash.py).
const char* core_hash();

}  // namespace elevcore
