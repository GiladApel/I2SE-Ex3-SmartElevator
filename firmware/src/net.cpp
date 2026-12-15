#include "net.hpp"

#include <Arduino.h>
#include <ESPmDNS.h>
#include <WiFi.h>

#include <string>

#include "elevcore/ndjson.hpp"

// Credentials: build flags (env:wokwi) win, else the git-ignored secrets.h, else serial only.
#if !defined(ELEVCORE_WIFI_SSID) && __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef ELEVCORE_WIFI_CHANNEL
#define ELEVCORE_WIFI_CHANNEL 0
#endif

namespace net {

namespace {

constexpr uint16_t kPort = 4242;
constexpr uint32_t kJoinTimeoutMs = 10000;

WiFiServer server(kPort);
WiFiClient client;
elevcore::LineReader reader;
std::string line;
std::string reply;
bool online = false;

int64_t now_us() {
    return static_cast<int64_t>(esp_timer_get_time());
}

}  // namespace

bool begin() {
#ifndef ELEVCORE_WIFI_SSID
    Serial.println("elevcore: no secrets.h, serial loop only");
    return false;
#else
    WiFi.mode(WIFI_STA);
    WiFi.begin(ELEVCORE_WIFI_SSID, ELEVCORE_WIFI_PASSWORD, ELEVCORE_WIFI_CHANNEL);
    const uint32_t start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < kJoinTimeoutMs) {
        delay(100);
    }
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("elevcore: no WiFi within 10 s, serial loop only");
        WiFi.mode(WIFI_OFF);
        return false;
    }
    WiFi.setSleep(false);  // modem sleep adds 100+ ms to a round trip
    server.begin();
    server.setNoDelay(true);
    if (MDNS.begin("elevcore")) {
        MDNS.addService("elevcore", "tcp", kPort);
    }
    Serial.printf("elevcore: tcp %s:%u (elevcore.local)\n", WiFi.localIP().toString().c_str(),
                  kPort);
    online = true;
    return true;
#endif
}

void poll(elevcore::Session& session) {
    if (!online) {
        return;
    }
    // The PC reconnects after a drop that the board may never notice, so the newest client wins.
    WiFiClient next = server.accept();
    if (next) {
        client.stop();
        client = next;
        reader = elevcore::LineReader();
    }
    while (client && client.available() > 0) {
        const int c = client.read();
        if (c < 0) {
            break;
        }
        if (reader.push(static_cast<char>(c), line) &&
            elevcore::serve_line(session, line, reply, now_us)) {
            reply.push_back('\n');
            client.write(reinterpret_cast<const uint8_t*>(reply.data()), reply.size());
        }
    }
}

}  // namespace net
