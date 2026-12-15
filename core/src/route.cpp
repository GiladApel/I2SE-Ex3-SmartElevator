#include "elevcore/route.hpp"

#include <algorithm>

namespace elevcore {

namespace {

struct Pax {
    int32_t src = 0;
    int32_t dst = 0;
    bool onboard = false;
    bool done = false;
};

int32_t sign(int32_t x) {
    return (x > 0) - (x < 0);
}

int32_t abs32(int32_t x) {
    return x < 0 ? -x : x;
}

int32_t pax_dir(const Pax& p) {
    return sign(p.dst - p.src);
}

// f lies ahead of pos when moving in dir (strictly, or including pos).
bool ahead(int32_t f, int32_t pos, int32_t dir, bool inclusive) {
    const int32_t delta = dir * (f - pos);
    return inclusive ? delta >= 0 : delta > 0;
}

class Planner {
  public:
    Planner(const CarStatic& car, std::vector<Pax>& pax, Plan& out)
        : car_(car), pax_(pax), out_(out) {}

    bool any_left() const {
        return std::any_of(pax_.begin(), pax_.end(), [](const Pax& p) { return !p.done; });
    }

    // Departure direction after alighting at floor s, having arrived moving in dir.
    int32_t departure_dir(int32_t s, int32_t dir) const {
        bool keep = false;
        bool any = false;
        for (const Pax& p : pax_) {
            if (p.done) {
                continue;
            }
            any = true;
            if (p.onboard) {
                keep = keep || ahead(p.dst, s, dir, false);
            } else {
                keep = keep || ahead(p.src, s, dir, false) || (p.src == s && pax_dir(p) == dir);
            }
        }
        return keep ? dir : (any ? -dir : 0);
    }

    // Nearest stop ahead in dir: drop-offs, pickups going dir, and the far end of the sweep if a
    // passenger going -dir waits there (the turnaround). Returns kNoStop if none. A full car does
    // not reopen on its own floor just for waiting passengers (no zero-distance bounce loop).
    int32_t next_stop(int32_t pos, int32_t dir, bool inclusive) const {
        const bool full_here = inclusive && load_ >= car_.capacity;
        auto skip = [&](const Pax& p) {
            return p.done || (full_here && !p.onboard && p.src == pos);
        };
        int32_t far = kNoStop;
        int32_t best = kNoStop;
        auto consider = [&](int32_t f) {
            if (best == kNoStop || dir * (f - best) < 0) {
                best = f;
            }
        };
        auto extend = [&](int32_t f) {
            if (far == kNoStop || dir * (f - far) > 0) {
                far = f;
            }
        };
        for (const Pax& p : pax_) {
            if (skip(p)) {
                continue;
            }
            const int32_t f = p.onboard ? p.dst : p.src;
            if (!ahead(f, pos, dir, inclusive)) {
                continue;
            }
            extend(f);
            if (p.onboard || pax_dir(p) == dir) {
                consider(f);
            }
        }
        if (far != kNoStop) {
            for (const Pax& p : pax_) {
                if (!skip(p) && !p.onboard && p.src == far && pax_dir(p) == -dir) {
                    consider(far);
                    break;
                }
            }
        }
        return best;
    }

    // Serve stop s: alight, decide direction, board. Returns the departure direction.
    int32_t serve(int32_t s, int64_t arrive_ms, int64_t open_ms, int64_t ready_ms, int32_t dir,
                  int64_t pickup_ms) {
        const auto idx = static_cast<int32_t>(out_.stops.size());
        Stop stop;
        stop.floor = s;
        stop.arrive_ms = arrive_ms;
        stop.open_ms = open_ms;
        for (size_t i = 0; i < pax_.size(); ++i) {
            Pax& p = pax_[i];
            if (!p.done && p.onboard && p.dst == s) {
                p.done = true;
                out_.drop_ms[i] = open_ms;
                out_.drop_stop[i] = idx;
                ++stop.alight;
                --load_;
            }
        }
        const int32_t dep = departure_dir(s, dir);
        if (dep != 0) {
            for (size_t i = 0; i < pax_.size(); ++i) {
                Pax& p = pax_[i];
                if (!p.done && !p.onboard && p.src == s && pax_dir(p) == dep) {
                    p.onboard = true;
                    out_.pickup_ms[i] = pickup_ms;
                    out_.pickup_stop[i] = idx;
                    ++stop.board;
                    ++load_;
                }
            }
        }
        stop.depart_ms =
            ready_ms + int64_t{stop.alight + stop.board} * car_.board_mean_ms + car_.door_close_ms;
        stop.load_after = load_;
        stop.dir_after = dep;
        out_.stops.push_back(stop);
        return dep;
    }

    int32_t load_ = 0;

  private:
    const CarStatic& car_;
    std::vector<Pax>& pax_;
    Plan& out_;
};

int32_t initial_dir(int32_t floor, const std::vector<Pax>& pax) {
    for (const Pax& p : pax) {
        if (p.onboard) {
            const int32_t d = sign(p.dst - floor);
            return d != 0 ? d : kDirUp;
        }
    }
    for (const Pax& p : pax) {
        const int32_t d = p.src != floor ? sign(p.src - floor) : pax_dir(p);
        return d != 0 ? d : kDirUp;
    }
    return kDirUp;
}

}  // namespace

bool can_stop(const CarStatic& car, int32_t a, int64_t t0, int32_t target, int32_t f,
              int64_t now_ms) {
    const int32_t d = std::min(abs32(target - a), abs32(f - a));
    if (d <= 0 || static_cast<size_t>(d) >= car.brake_ms.size()) {
        return false;
    }
    return now_ms <= t0 + car.brake_ms[static_cast<size_t>(d)];
}

Status plan(const CarStatic& car, const CarSnapshot& snap, int64_t now_ms, const Pair* extra,
            Plan& out) {
    std::vector<Pax> pax;
    for (int32_t dst : snap.onboard) {
        pax.push_back({snap.floor, dst, true, false});
    }
    for (const Pair& w : snap.waiting) {
        pax.push_back({w[0], w[1], false, false});
    }
    if (extra != nullptr) {
        pax.push_back({(*extra)[0], (*extra)[1], false, false});
    }
    out = Plan();
    out.pickup_ms.assign(pax.size(), -1);
    out.drop_ms.assign(pax.size(), -1);
    out.pickup_stop.assign(pax.size(), -1);
    out.drop_stop.assign(pax.size(), -1);
    for (const Pax& p : pax) {
        if ((!p.onboard && (p.src == p.dst || !car.serves(p.src))) || !car.serves(p.dst)) {
            return Status::kBadInput;
        }
    }
    Planner pl(car, pax, out);
    pl.load_ = static_cast<int32_t>(snap.onboard.size());
    if (pax.empty()) {
        return Status::kOk;
    }

    int32_t dir = snap.dir != 0 ? snap.dir : initial_dir(snap.floor, pax);
    int32_t pos = snap.floor;
    int64_t ready = now_ms;  // when the doors are closed and the car may move
    bool inclusive = true;   // may the next stop be the current floor?

    auto travel = [&](int32_t from, int32_t to, int64_t& ms) {
        const std::optional<int64_t> t = car.travel(abs32(to - from));
        if (!t) {
            return false;
        }
        ms = *t;
        return true;
    };
    auto stop_at = [&](int32_t s, int64_t arrive) {
        const int64_t open = arrive + car.door_open_ms;
        const int32_t dep = pl.serve(s, arrive, open, open, dir, open);
        ready = out.stops.back().depart_ms;
        pos = s;
        dir = dep != 0 ? dep : dir;
        inclusive = false;
    };

    if (snap.mode == kModeOpen) {
        // Doors open at the current floor (aux_ms): matching passengers board now.
        const int64_t board_at = std::max(now_ms, snap.aux_ms);
        const int32_t dep =
            pl.serve(pos, snap.aux_ms, snap.aux_ms, std::max(now_ms, snap.t_ms), dir, board_at);
        ready = out.stops.back().depart_ms;
        dir = dep != 0 ? dep : dir;
        inclusive = false;
    } else if (snap.mode == kModeClosing || snap.mode == kModeOut) {
        ready = std::max(now_ms, snap.t_ms);
    } else if (snap.mode == kModeMoving) {
        const int32_t a = snap.floor;
        const int64_t t0 = snap.t_ms;
        const int32_t target = snap.target;
        int32_t first = kNoStop;
        if (!can_stop(car, a, t0, target, target, now_ms)) {
            first = target;  // past the brake point: the target stop is committed
        } else {
            // First task stop ahead that the car can still brake for.
            int32_t cand = pl.next_stop(a, dir, false);
            while (cand != kNoStop && !can_stop(car, a, t0, target, cand, now_ms)) {
                cand = pl.next_stop(cand, dir, false);
            }
            if (cand == kNoStop) {
                // No reachable task ahead: stop at the nearest floor it can still brake for.
                for (int32_t f : car.floors) {
                    if (ahead(f, a, dir, false) && can_stop(car, a, t0, target, f, now_ms) &&
                        (cand == kNoStop || dir * (f - cand) < 0)) {
                        cand = f;
                    }
                }
            }
            first = cand != kNoStop ? cand : target;
        }
        int64_t t = 0;
        if (!travel(a, first, t)) {
            return Status::kBadInput;
        }
        stop_at(first, t0 + t);
    }

    const size_t guard = 4 * pax.size() + 8;
    while (pl.any_left()) {
        if (out.stops.size() > guard) {
            return Status::kBadInput;
        }
        int32_t s = pl.next_stop(pos, dir, inclusive);
        if (s == kNoStop) {
            dir = -dir;
            s = pl.next_stop(pos, dir, inclusive);
        }
        if (s == kNoStop) {
            s = pos;  // only tasks at the current floor remain: reopen here
        }
        int64_t t = 0;
        if (!travel(pos, s, t)) {
            return Status::kBadInput;
        }
        stop_at(s, ready + t);
    }
    return Status::kOk;
}

}  // namespace elevcore
