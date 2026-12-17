"""Random-stream vectors for the browser engine (ADR-0018), at the level the simulator uses them:
integer boarding milliseconds and generated requests. JS floats differ from CPython's in the last
bit (so do Windows and Linux CPython), never in these. Regenerate: python -m tests.live.vectors"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

from elevsim.contract import load_config, requests_csv
from elevsim.motion import round_half_up_ms
from elevsim.sim.engine import boarding_draws
from elevsim.traffic import generate, load_profile
from tests.helpers import BUILDINGS, REPO

FIXTURE = REPO / "gui" / "tests" / "fixtures" / "random.json"
BOARDING = [(2026, 1.2, 0.3, 500), (1, 1.2, 0.3, 500), (7, 2.0, 0.8, 300), (42, 1.0, 0.5, 0)]
DRAWS = 250_000
BUILDING = "office_21f_6c.json"
PROFILES = ["up_peak", "down_peak", "lunch", "inter_floor"]
LOADS = [0.5, 1.0, 2.0]
KS = [0, 1, 2]
DURATION_S = 72_000.0


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def build() -> dict[str, Any]:
    boarding = []
    for seed, mean_s, std_s, min_ms in BOARDING:
        draws = boarding_draws(seed, DRAWS)
        ms = [max(min_ms, round_half_up_ms(mean_s + std_s * z)) for z in draws]
        text = ",".join(map(str, ms))
        boarding.append(
            {"seed": seed, "mean_s": mean_s, "std_s": std_s, "min_ms": min_ms, "n": DRAWS,
             "sha256": _sha(text), "head": ms[:8]}
        )  # fmt: skip
    config = load_config(BUILDINGS / BUILDING)
    arrivals = []
    for name in PROFILES:
        base = load_profile(REPO / "configs" / "traffic" / f"{name}.json")
        for load in LOADS:
            for k in KS:
                profile = replace(base.scaled(load), duration_s=DURATION_S)
                reqs = generate(config, profile, k)
                arrivals.append(
                    {"profile": name, "load": load, "k": k, "duration_s": DURATION_S,
                     "n": len(reqs), "sha256": _sha(requests_csv(reqs))}
                )  # fmt: skip
    return {"about": __doc__.splitlines()[0], "building": BUILDING, "boarding": boarding,
            "arrivals": arrivals}  # fmt: skip


def main() -> None:
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8", newline="\n")
    print(FIXTURE.relative_to(REPO))


if __name__ == "__main__":
    main()
