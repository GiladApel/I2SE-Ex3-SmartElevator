#include "elevcore/ndjson.hpp"

namespace elevcore {

bool serve_line(Session& session, const std::string& line, std::string& out, MicrosFn now_us) {
    size_t len = line.size();
    if (len > 0 && line[len - 1] == '\r') {
        --len;
    }
    if (len == 0 || line[0] != '{') {
        return false;
    }
    const int64_t t0 = now_us();
    handle_text(session, line.data(), len, out, 0);
    const std::string marker = "\"compute_us\":0";
    const size_t at = out.rfind(marker);
    if (at != std::string::npos && at + marker.size() == out.size() - 1) {
        out.replace(at, marker.size(), "\"compute_us\":" + std::to_string(now_us() - t0));
    }
    return true;
}

bool LineReader::push(char c, std::string& out) {
    if (c == '\n') {
        out.swap(buf_);
        buf_.clear();
        return true;
    }
    if (buf_.size() <= kMaxLine) {
        buf_.push_back(c);
    }
    return false;
}

}  // namespace elevcore
