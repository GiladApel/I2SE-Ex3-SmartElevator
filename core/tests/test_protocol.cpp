#include <doctest/doctest.h>

#include <string>
#include <utility>
#include <vector>

#include "elevcore/protocol.hpp"
#include "elevcore_c.h"

using namespace elevcore;

namespace {

const char* kConfigure =
    R"({"v":1,"type":"configure","seq":1,"config_id":"c1","cars":[)"
    R"({"id":"A","floors":[3,0,1,2],"capacity":4,"door_open_ms":1000,"door_close_ms":1000,)"
    R"("board_mean_ms":1000,"travel_ms":[0,2000,3000,4000],"brake_ms":[0,1000,2000,3000]},)"
    R"({"id":"B","floors":[0,1,2,3],"capacity":4,"door_open_ms":1000,"door_close_ms":1000,)"
    R"("board_mean_ms":1000,"travel_ms":[0,2000,3000,4000],"brake_ms":[0,1000,2000,3000]}]})";

const char* kAllocate =
    R"({"v":1,"type":"allocate","seq":7,"config_id":"c1","now_ms":3000,"strategy":"nearest_car",)"
    R"("request":{"request_id":"R2","time_s":3.0,"src":1,"dst":2},)"
    R"("cars":[[1,0,1,3000,3,0,[],[3]],[0,3,0,0,3,0,[],[]]]})";

JsonDocument call(Session& s, const std::string& text) {
    std::string out;
    handle_text(s, text.data(), text.size(), out);
    JsonDocument doc;
    REQUIRE_FALSE(deserializeJson(doc, out));
    return doc;
}

std::string code_of(Session& s, const std::string& text) {
    JsonDocument r = call(s, text);
    CHECK(std::string(r["type"].as<const char*>()) == "error");
    return r["code"].as<const char*>();
}

}  // namespace

TEST_CASE("hello reports protocol and core hash") {
    Session s;
    s.core_hash = core_hash();
    JsonDocument r = call(s, R"({"v":1,"type":"hello","seq":3})");
    CHECK(std::string(r["type"].as<const char*>()) == "hello_ok");
    CHECK(r["seq"].as<int>() == 3);
    CHECK(r["proto"].as<int>() == 1);
    CHECK(std::string(r["core_hash"].as<const char*>()).size() == 64);
}

TEST_CASE("configure then allocate") {
    Session s;
    JsonDocument c = call(s, kConfigure);
    CHECK(std::string(c["type"].as<const char*>()) == "configure_ok");
    REQUIRE(s.cars.size() == 2);
    CHECK(s.cars[0].floors.front() == 0);  // sorted on configure

    JsonDocument r = call(s, kAllocate);
    CHECK(std::string(r["type"].as<const char*>()) == "allocation");
    CHECK(r["seq"].as<int>() == 7);
    CHECK(std::string(r["response"]["request_id"].as<const char*>()) == "R2");
    CHECK(std::string(r["response"]["elevator_id"].as<const char*>()) == "A");
    CHECK(r["costs_ms"][0].as<int64_t>() == 2000);
    CHECK(r["costs_ms"][1].as<int64_t>() == 3000);
    CHECK(r["compute_us"].as<int64_t>() == 0);
}

TEST_CASE("ineligible cars are null in costs_ms") {
    Session s;
    call(s, kConfigure);
    std::string msg = kAllocate;
    msg.replace(msg.find("[0,3,0,0,3,0,[],[]]"), 19, "[4,3,0,0,3,0,[],[]]");
    JsonDocument r = call(s, msg);
    CHECK(r["costs_ms"][1].isNull());
}

TEST_CASE("errors: version, type, JSON, config, malformed input") {
    Session s;
    CHECK(code_of(s, R"({"v":2,"type":"hello","seq":1})") == "bad_message");
    CHECK(code_of(s, R"({"type":"hello","seq":1})") == "bad_message");
    CHECK(code_of(s, R"({"v":1,"type":"reboot","seq":1})") == "bad_message");
    CHECK(code_of(s, R"([1,2])") == "bad_message");
    CHECK(code_of(s, R"({"v":1,"type":)") == "bad_message");
    CHECK(code_of(s, kAllocate) == "unknown_config");
    CHECK(code_of(s, R"({"v":1,"type":"configure","seq":1,"config_id":"x","cars":[]})") ==
          "bad_message");
    CHECK(code_of(s, R"({"v":1,"type":"configure","seq":1,"config_id":"x","cars":[{"id":"A"}]})") ==
          "bad_message");

    call(s, kConfigure);
    std::string other = kAllocate;
    other.replace(other.find("\"c1\""), 4, "\"zz\"");
    CHECK(code_of(s, other) == "unknown_config");
    std::string one_car = kAllocate;
    one_car.replace(one_car.find(",[0,3,0,0,3,0,[],[]]"), 20, "");
    CHECK(code_of(s, one_car) == "bad_message");
    std::string bad_strategy = kAllocate;
    bad_strategy.replace(bad_strategy.find("nearest_car"), 11, "psychic");
    CHECK(code_of(s, bad_strategy) == "bad_message");
    std::string bad_snapshot = kAllocate;
    bad_snapshot.replace(bad_snapshot.find("[[1,0,1"), 7, "[[true,0,1");
    CHECK(code_of(s, bad_snapshot) == "bad_message");
}

TEST_CASE("malformed car and snapshot fields are refused, field by field") {
    auto with = [](std::string text, const std::string& from, const std::string& to) {
        const size_t at = text.find(from);
        REQUIRE(at != std::string::npos);
        return text.replace(at, from.size(), to);
    };
    const std::string travel = R"("travel_ms":[0,2000,3000,4000])";
    for (const auto& fix : std::vector<std::pair<std::string, std::string>>{
             {travel, R"("travel_ms":5)"},
             {travel, R"("travel_ms":[0,"x",3000,4000])"},
             {R"("door_open_ms":1000)", R"("door_open_ms":"1000")"},
             {R"({"id":"A")", R"({"id":5)"},
             {R"("cars":[{"id":"A")", R"("cars":[5,{"id":"A")"},
         }) {
        CAPTURE(fix.second);
        Session s;
        CHECK(code_of(s, with(kConfigure, fix.first, fix.second)) == "bad_message");
    }
    const std::string snap = "[1,0,1,3000,3,0,[],[3]]";
    for (const std::string& to : {
             "[1,0,1,3000,3,0,[],[3],0]",
             "[1,0,1,3000,3,0,5,[3]]",
             "[1,0,1,3000,3,0,[[1]],[3]]",
             "[1,0,1,3000,3,0,[[1,\"x\"]],[3]]",
         }) {
        CAPTURE(to);
        Session s;
        call(s, kConfigure);
        CHECK(code_of(s, with(kAllocate, snap, to)) == "bad_message");
    }
}

TEST_CASE("replies to unreadable messages carry seq 0") {
    Session s;
    CHECK(call(s, R"([1,2])")["seq"] == 0);
    CHECK(call(s, R"({"v":1,"type":"hello","seq":5,)")["seq"] == 0);
    CHECK(call(s, std::string(kMaxLine + 1, ' '))["seq"] == 0);
}

TEST_CASE("handle (parsed message) answers like handle_text, with compute_us 0") {
    Session s;
    JsonDocument msg;
    JsonDocument reply;
    REQUIRE_FALSE(deserializeJson(msg, kConfigure));
    handle(s, msg.as<JsonVariantConst>(), reply);
    CHECK(reply["type"] == "configure_ok");
    REQUIRE_FALSE(deserializeJson(msg, kAllocate));
    handle(s, msg.as<JsonVariantConst>(), reply);
    CHECK(reply["type"] == "allocation");
    REQUIRE(reply["compute_us"].is<int64_t>());
    CHECK(reply["compute_us"].as<int64_t>() == 0);
}

TEST_CASE("a malformed car is named by its index") {
    Session s;
    std::string text = kConfigure;
    const std::string from = R"("cars":[{"id":"A")";
    text.replace(text.find(from), from.size(), R"("cars":[5,{"id":"A")");
    JsonDocument r = call(s, text);
    CHECK(r["detail"] == "car 0 is malformed");
}

TEST_CASE("explain: candidates only when asked, and an ETA of 0 is still an ETA") {
    Session s;
    call(s, kConfigure);
    auto edit = [](std::string text, const std::string& from, const std::string& to) {
        return text.replace(text.find(from), from.size(), to);
    };
    const std::string quiet = edit(kAllocate, R"("strategy")", R"("explain":false,"strategy")");
    CHECK_FALSE(call(s, quiet)["candidates"].is<JsonArrayConst>());

    // A's doors are open at the caller's floor at t = 0: pickup at 0 ms.
    std::string now = edit(kAllocate, R"("now_ms":3000)", R"("now_ms":0,"explain":true)");
    now = edit(now, "nearest_car", "marginal_cost");
    now = edit(now, "[1,0,1,3000,3,0,[],[3]]", "[2,1,0,0,1,0,[],[]]");
    JsonDocument r = call(s, now);
    REQUIRE(r["candidates"].is<JsonArrayConst>());
    REQUIRE(r["candidates"][0]["pickup_eta_ms"].is<int64_t>());
    CHECK(r["candidates"][0]["pickup_eta_ms"].as<int64_t>() == 0);
    CHECK(r["candidates"][0]["own_time_ms"].is<int64_t>());
}

TEST_CASE("seq that is not an integer becomes 0; booleans are not integers") {
    Session s;
    JsonDocument r = call(s, R"({"v":1,"type":"hello","seq":true})");
    CHECK(r["seq"].as<int>() == 0);
}

TEST_CASE("oversized messages are refused") {
    Session s;
    const std::string big(kMaxLine + 1, ' ');
    CHECK(code_of(s, big) == "too_large");
}

TEST_CASE("C ABI: session, handle, short buffer") {
    void* session = elevcore_session_new();
    const std::string hello = R"({"v":1,"type":"hello","seq":1})";
    char buf[512];
    const int32_t n =
        elevcore_handle(session, hello.data(), static_cast<int32_t>(hello.size()), buf, 512);
    REQUIRE(n > 0);
    CHECK(std::string(buf, static_cast<size_t>(n)).find("hello_ok") != std::string::npos);
    CHECK(elevcore_handle(session, hello.data(), static_cast<int32_t>(hello.size()), buf, 4) == -n);
    CHECK(std::string(elevcore_core_hash()).size() == 64);
    elevcore_session_free(session);
}
