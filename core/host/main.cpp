// Native NDJSON host over stdin/stdout: the board's serial loop built for the PC (ADR-0012).
// Uses the same elevcore::serve_line as the firmware, so CI tests the board's framing.
#include <chrono>
#include <iostream>
#include <string>

#include "elevcore/ndjson.hpp"

namespace {
int64_t now_us() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}
}  // namespace

int main() {
    std::ios::sync_with_stdio(false);
    elevcore::Session session;
    session.core_hash = elevcore::core_hash();
    elevcore::LineReader reader;
    std::string line;
    std::string out;
    char c = 0;
    while (std::cin.get(c)) {
        if (reader.push(c, line) && elevcore::serve_line(session, line, out, now_us)) {
            std::cout << out << '\n' << std::flush;
        }
    }
    return 0;
}
