// NDJSON line serving shared by the board firmware and the native host (ADR-0012), so the PC
// tests exercise exactly the framing the board uses. The host injects its clock.
#pragma once

#include <cstdint>
#include <string>

#include "elevcore/protocol.hpp"

namespace elevcore {

using MicrosFn = int64_t (*)();

// Serve one received line (without '\n'). Returns false for lines to ignore (blank, boot noise,
// anything not starting with '{'); otherwise writes the reply line (without '\n') into `out`.
// Allocation replies carry the handling time in compute_us, measured with `now_us`.
bool serve_line(Session& session, const std::string& line, std::string& out, MicrosFn now_us);

}  // namespace elevcore
