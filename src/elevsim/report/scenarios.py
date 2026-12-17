"""Rebuild the viewer's scenario runs (`gui/scenarios.json`) with the real engine.

For each scenario: generate (or copy) requests.csv, simulate every strategy, keep output.csv and
trace.jsonl, and write compare.json from the runs' summary.json. A one-car building runs only the
proposed strategy: there is nothing to allocate.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any


def _elevsim(*args: str) -> None:
    from elevsim.cli import main  # the CLI imports this package

    with contextlib.redirect_stdout(io.StringIO()):
        code = main(list(args))
    if code != 0:
        raise ValueError(f"elevsim {args[0]} failed with exit code {code}")


def _building(root: Path, rel: str) -> dict[str, Any]:
    b: dict[str, Any] = json.loads((root / rel).read_text(encoding="utf-8"))["building"]
    return b


def build(root: Path, gui: Path, sc: dict[str, Any], manifest: dict[str, Any], tmp: Path) -> str:
    """Write gui/runs/<id>/; paths in run configs stay relative to `root` (the repo)."""
    out = gui / "runs" / sc["id"]
    out.mkdir(parents=True, exist_ok=True)
    requests = out / "requests.csv"
    building = str(root / sc["building"])
    if "requests" in sc:
        if (root / sc["requests"]).resolve() != requests.resolve():
            shutil.copyfile(root / sc["requests"], requests)
    elif "n" in sc:
        _elevsim(
            "generate", "--config", building, "--n", str(sc["n"]),
            "--duration", str(sc["duration_s"]), "--out", str(requests),
        )  # fmt: skip
    else:
        _elevsim(
            "generate", "--config", building, "--traffic", str(root / sc["traffic"]),
            "--load", str(sc["load"]), "--duration", str(sc["duration_s"]),
            "--out", str(requests),
        )  # fmt: skip
    b = _building(root, sc["building"])
    cars = len(b["elevators"])
    strategies = [manifest["proposed"]] if cars == 1 else manifest["strategies"]
    runs = []
    for strategy in strategies:
        run_dir = tmp / sc["id"] / strategy
        run = {
            "run_config_version": 1,
            "name": sc["id"] if strategy == manifest["proposed"] else strategy,
            "contract_config": building,
            "requests": str(requests),
            "strategy": strategy,
            "outages": sc.get("outages", []),
            "output_dir": str(run_dir),
        }
        run_file = tmp / f"{sc['id']}-{strategy}.json"
        run_file.write_text(json.dumps(run), encoding="utf-8")
        _elevsim("simulate", "--run", str(run_file))
        dest = out if strategy == manifest["proposed"] else out / "methods" / strategy
        dest.mkdir(parents=True, exist_ok=True)
        for f in ("output.csv", "trace.jsonl"):
            shutil.copyfile(run_dir / f, dest / f)
        summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
        runs.append(
            {
                "strategy": strategy,
                "delivered": summary["counts"]["delivered"],
                "drained": summary["drained"],
                "stops": summary["counts"]["stops"],
                "total_s": summary["metrics_s"]["total"],
                "wait_s": summary["metrics_s"]["wait"],
                "dir": "" if dest == out else f"methods/{strategy}",
            }
        )
    compare = {
        "compare_version": 1,
        "proposed": manifest["proposed"],
        "requests_sha256": hashlib.sha256(requests.read_bytes()).hexdigest(),
        "floors": int(b["floors"]["max"]) - int(b["floors"]["min"]) + 1,
        "cars": cars,
        "passengers": len(requests.read_text(encoding="utf-8").splitlines()) - 1,
        "runs": runs,
    }
    (out / "compare.json").write_text(
        json.dumps(compare, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    first = runs[0]
    return (
        f"{sc['id']}: {len(runs)} run(s), {first['delivered']} delivered, "
        f"mean {first['total_s']['mean']} s"
    )


def build_all(root: Path, gui: Path, ids: list[str]) -> list[str]:
    manifest = json.loads((gui / "scenarios.json").read_text(encoding="utf-8"))
    known = {sc["id"] for sc in manifest["scenarios"]}
    unknown = sorted(set(ids) - known)
    if unknown:
        raise ValueError(f"unknown scenario(s): {', '.join(unknown)}")
    with tempfile.TemporaryDirectory() as tmp:
        return [
            build(root, gui, sc, manifest, Path(tmp))
            for sc in manifest["scenarios"]
            if not ids or sc["id"] in ids
        ]


LIVE_BUILDINGS = ["configs/buildings/office_21f_6c.json", "configs/buildings/office_12f_3c.json"]
LIVE_PROFILES = ["up_peak", "down_peak", "lunch", "inter_floor"]


def live_data(root: Path) -> dict[str, Any]:
    """gui/live.json: what the Live tab simulates (ADR-0018). Building files are kept as text, so
    the browser hashes and parses exactly the bytes elevsim does."""
    buildings = []
    for rel in LIVE_BUILDINGS:
        data = (root / rel).read_bytes()
        b = json.loads(data)["building"]
        buildings.append(
            {
                "path": rel,
                "sha256": hashlib.sha256(data).hexdigest(),
                "floors": int(b["floors"]["max"]) - int(b["floors"]["min"]) + 1,
                "cars": len(b["elevators"]),
                "text": data.decode("utf-8"),
            }
        )
    profiles = {
        p: json.loads((root / "configs" / "traffic" / f"{p}.json").read_text(encoding="utf-8"))
        for p in LIVE_PROFILES
    }
    return {
        "live_version": 1,
        "proposed": "marginal_cost",
        "baselines": ["look_eta", "nearest_car", "round_robin"],
        "buildings": buildings,
        "profiles": profiles,
    }
