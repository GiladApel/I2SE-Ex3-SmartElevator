// ESP32 firmware (C2): the shared core behind a serial NDJSON loop at 115200 baud.
// Card C9 adds the WiFi TCP server (port 4242, mDNS `elevcore`) next to this loop.
#include <Arduino.h>

#include <string>

#include "elevcore/ndjson.hpp"

namespace {

elevcore::Session session;
std::string line;
std::string reply;

int64_t now_us() {
    return static_cast<int64_t>(esp_timer_get_time());
}

}  // namespace

void setup() {
    Serial.begin(115200);
    session.core_hash = elevcore::core_hash();
    line.reserve(4096);
}

void loop() {
    while (Serial.available() > 0) {
        const int c = Serial.read();
        if (c != '\n') {
            if (line.size() <= elevcore::kMaxLine) {  // one byte over the cap marks "too large"
                line.push_back(static_cast<char>(c));
            }
            continue;
        }
        if (elevcore::serve_line(session, line, reply, now_us)) {
            Serial.write(reply.data(), reply.size());
            Serial.write('\n');
        }
        line.clear();
    }
}
