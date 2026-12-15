// ESP32 firmware: the shared C++ core behind two NDJSON loops (ADR-0012). WiFi TCP on port
// 4242 (net.cpp) when the network comes up; the USB serial loop at 115200 baud always runs, for
// the bench and as the fallback. Status lines on serial are not JSON, so the PC skips them.
#include <Arduino.h>

#include <string>

#include "elevcore/ndjson.hpp"
#include "net.hpp"

namespace {

elevcore::Session session;
elevcore::LineReader serial_reader;
std::string line;
std::string reply;

int64_t now_us() {
    return static_cast<int64_t>(esp_timer_get_time());
}

}  // namespace

void setup() {
    Serial.begin(115200);
    session.core_hash = elevcore::core_hash();
    Serial.printf("elevcore: core_hash %s\n", session.core_hash.c_str());
    net::begin();
}

void loop() {
    while (Serial.available() > 0) {
        if (serial_reader.push(static_cast<char>(Serial.read()), line) &&
            elevcore::serve_line(session, line, reply, now_us)) {
            Serial.write(reply.data(), reply.size());
            Serial.write('\n');
        }
    }
    net::poll(session);
}
