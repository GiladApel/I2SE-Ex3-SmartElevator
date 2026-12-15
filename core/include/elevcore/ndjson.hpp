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

// Splits a byte stream (serial port, TCP socket, stdin) into lines. Keeps at most kMaxLine + 1
// bytes of a line, so the board's memory stays bounded and an oversized line still reaches
// serve_line, which answers too_large.
class LineReader {
  public:
    // Feed one byte. On '\n' the finished line (without '\n') is moved into `out` and true is
    // returned.
    bool push(char c, std::string& out);

  private:
    std::string buf_;
};

}  // namespace elevcore
