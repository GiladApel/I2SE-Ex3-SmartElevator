#include <doctest/doctest.h>

#include <string>

#include "elevcore/ndjson.hpp"

using namespace elevcore;

namespace {
int64_t g_clock = 0;
int64_t fake_us() {
    g_clock += 250;
    return g_clock;
}
}  // namespace

TEST_CASE("serve_line ignores noise and strips CR") {
    Session s;
    std::string out;
    CHECK_FALSE(serve_line(s, "", out, fake_us));
    CHECK_FALSE(serve_line(s, "ets Jun  8 2016 00:22:57 rst:0x1", out, fake_us));
    CHECK(serve_line(s, "{\"v\":1,\"type\":\"hello\",\"seq\":4}\r", out, fake_us));
    CHECK(out.find("\"hello_ok\"") != std::string::npos);
    CHECK(out.find("\"seq\":4") != std::string::npos);
}

TEST_CASE("serve_line answers a lone brace, and strips CR before the size limit") {
    Session s;
    std::string out;
    REQUIRE(serve_line(s, "{", out, fake_us));
    CHECK(out.find("\"bad_message\"") != std::string::npos);

    std::string max = "{\"v\":1,\"type\":\"hello\",\"seq\":5,\"pad\":\"\"}";
    max.insert(max.size() - 2, kMaxLine - max.size(), 'x');
    REQUIRE(max.size() == kMaxLine);
    REQUIRE(serve_line(s, max + "\r", out, fake_us));
    CHECK(out.find("\"hello_ok\"") != std::string::npos);
}

TEST_CASE("serve_line fills compute_us only on allocation replies") {
    Session s;
    std::string out;
    serve_line(
        s,
        R"({"v":1,"type":"configure","seq":1,"config_id":"c","cars":[{"id":"A","floors":[0,1],)"
        R"("capacity":1,"door_open_ms":1,"door_close_ms":1,"board_mean_ms":1,)"
        R"("travel_ms":[0,5],"brake_ms":[0,2]}]})",
        out, fake_us);
    CHECK(out.find("configure_ok") != std::string::npos);
    serve_line(
        s,
        R"({"v":1,"type":"allocate","seq":2,"config_id":"c","now_ms":0,"strategy":"nearest_car",)"
        R"("request":{"request_id":"R1","time_s":0,"src":0,"dst":1},"cars":[[0,1,0,0,1,0,[],[]]]})",
        out, fake_us);
    CHECK(out.find("\"compute_us\":250") != std::string::npos);
    CHECK(out.find("\"costs_ms\":[5]") != std::string::npos);
}

TEST_CASE("LineReader splits a byte stream into lines, wherever the chunks end") {
    LineReader r;
    std::string got;
    const std::string stream = "noise\r\n{\"a\":1}\n{\"b\"";
    int lines = 0;
    for (const char c : stream) {
        if (r.push(c, got)) {
            ++lines;
            CHECK(got == (lines == 1 ? "noise\r" : "{\"a\":1}"));
        }
    }
    CHECK(lines == 2);
    CHECK_FALSE(r.push(':', got));
    REQUIRE(r.push('\n', got));
    CHECK(got == "{\"b\":");
}

TEST_CASE("LineReader caps an oversized line, which serve_line answers too_large") {
    LineReader r;
    std::string got;
    const std::string big =
        "{\"v\":1,\"type\":\"hello\",\"seq\":1,\"pad\":\"" + std::string(kMaxLine, 'x') + "\"}";
    for (const char c : big) {
        CHECK_FALSE(r.push(c, got));
    }
    REQUIRE(r.push('\n', got));
    CHECK(got.size() == kMaxLine + 1);
    Session s;
    std::string out;
    REQUIRE(serve_line(s, got, out, fake_us));
    CHECK(out.find("\"too_large\"") != std::string::npos);
    for (const char c : std::string("{\"v\":1,\"type\":\"hello\",\"seq\":2}\n")) {
        if (r.push(c, got)) {
            REQUIRE(serve_line(s, got, out, fake_us));
        }
    }
    CHECK(out.find("\"hello_ok\"") != std::string::npos);
}
