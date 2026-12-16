"""Regenerate the viewer's demo runs from gui/scenarios.json with the real engine.

For each scenario: generate (or copy) requests.csv, simulate every strategy with `elevsim`,
keep output.csv + trace.jsonl, and write compare.json from the runs' summary.json.
A one-car building runs only the proposed strategy: there is nothing to allocate.

    python scripts/gui_runs.py [scenario-id ...]
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
GUI = ROOT / "gui"


def elevsim(*args: str) -> None:
    code = "import sys; from elevsim.cli import main; sys.exit(main(sys.argv[1:]))"
    cmd = [sys.executable, "-c", code, *args]
    subprocess.run(cmd, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


def cars_in(building: str) -> int:
    return len(json.loads((ROOT / building).read_text(encoding="utf-8"))["building"]["elevators"])


def floors_in(building: str) -> int:
    f = json.loads((ROOT / building).read_text(encoding="utf-8"))["building"]["floors"]
    return int(f["max"]) - int(f["min"]) + 1


def build(sc: dict[str, Any], manifest: dict[str, Any], tmp: Path) -> None:
    out = GUI / "runs" / sc["id"]
    out.mkdir(parents=True, exist_ok=True)
    requests = out / "requests.csv"
    if "requests" in sc:
        if (ROOT / sc["requests"]).resolve() != requests.resolve():
            shutil.copyfile(ROOT / sc["requests"], requests)
    elif "n" in sc:
        elevsim(
            "generate",
            "--config",
            sc["building"],
            "--n",
            str(sc["n"]),
            "--duration",
            str(sc["duration_s"]),
            "--out",
            str(requests),
        )
    else:
        elevsim(
            "generate",
            "--config",
            sc["building"],
            "--traffic",
            sc["traffic"],
            "--load",
            str(sc["load"]),
            "--duration",
            str(sc["duration_s"]),
            "--out",
            str(requests),
        )
    single = cars_in(sc["building"]) == 1
    strategies = [manifest["proposed"]] if single else manifest["strategies"]
    runs = []
    for strategy in strategies:
        run_dir = tmp / sc["id"] / strategy
        run = {
            "run_config_version": 1,
            "name": sc["id"] if strategy == manifest["proposed"] else strategy,
            "contract_config": sc["building"],
            "requests": str(requests.relative_to(ROOT).as_posix()),
            "strategy": strategy,
            "outages": sc.get("outages", []),
            "output_dir": str(run_dir),
        }
        run_file = tmp / f"{sc['id']}-{strategy}.json"
        run_file.write_text(json.dumps(run), encoding="utf-8")
        elevsim("simulate", "--run", str(run_file))
        dest = out if strategy == manifest["proposed"] else out / "methods" / strategy
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("output.csv", "trace.jsonl"):
            shutil.copyfile(run_dir / name, dest / name)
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
        "floors": floors_in(sc["building"]),
        "cars": cars_in(sc["building"]),
        "passengers": len(requests.read_text(encoding="utf-8").splitlines()) - 1,
        "runs": runs,
    }
    (out / "compare.json").write_text(
        json.dumps(compare, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    first = runs[0]
    print(
        f"{sc['id']}: {len(runs)} run(s), {first['delivered']} delivered,"
        f" mean {first['total_s']['mean']} s"
    )


def main(ids: list[str]) -> None:
    manifest = json.loads((GUI / "scenarios.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        for sc in manifest["scenarios"]:
            if not ids or sc["id"] in ids:
                build(sc, manifest, Path(tmp))


if __name__ == "__main__":
    main(sys.argv[1:])
