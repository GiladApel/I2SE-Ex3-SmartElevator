// Result codes of the core: no exceptions cross the core (ADR-0003).
#pragma once

namespace elevcore {

enum class Status { kOk, kUnknownStrategy, kNoEligibleCar, kBadInput };

inline const char* status_text(Status s) {
    switch (s) {
        case Status::kOk:
            return "ok";
        case Status::kUnknownStrategy:
            return "unknown strategy";
        case Status::kNoEligibleCar:
            return "no eligible car";
        case Status::kBadInput:
            return "input outside the car's floors or tables";
    }
    return "?";
}

}  // namespace elevcore
