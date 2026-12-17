"""mutmut's result for the simulator and checker as results/mutation/python.json (TESTING §6).

Run after `mutmut run`. Equivalent mutants are not listed here: their lines
carry `# pragma: no mutate` with the reason beside it, and the report counts those lines.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import Any

from tests.helpers import REPO

OUT = REPO / "results" / "mutation" / "python.json"
PRAGMA = "# pragma: no mutate"


def mutated_files() -> list[str]:
    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    files: list[str] = config["tool"]["mutmut"]["only_mutate"]
    return files


def pragma_lines(files: list[str]) -> int:
    return sum((REPO / f).read_text(encoding="utf-8").count(PRAGMA) for f in files)


def survivors(results_text: str) -> list[str]:
    """Mutant names from `mutmut results`, one `name: status` per line."""
    found = re.findall(r"^\s*(\S+): (?:survived|no tests)\s*$", results_text, flags=re.M)
    return sorted(found)


def summarize(
    stats: dict[str, int], names: list[str], files: list[str], tool: str
) -> dict[str, Any]:
    killed = stats["killed"] + stats["timeout"] + stats["segfault"] + stats["suspicious"]
    survived = stats["survived"] + stats["no_tests"]
    return {
        "tool": tool,
        "files": files,
        "mutants": stats["total"] - stats["skipped"],
        "killed": killed,
        "survived": survived,
        "equivalent_lines": pragma_lines(files),
        "score": round(killed / (killed + survived), 4),
        "survivors": names,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--baseline", type=Path, help="exit 1 on a survivor this file does not list")
    a = ap.parse_args(argv)
    subprocess.run(["mutmut", "export-cicd-stats"], cwd=REPO, check=True, capture_output=True)
    stats = json.loads((REPO / "mutants" / "mutmut-cicd-stats.json").read_text(encoding="utf-8"))
    # Mutant names carry non-ASCII separators; Windows would decode them with its code page.
    listing = subprocess.run(
        ["mutmut", "results"],
        cwd=REPO,
        check=True,
        capture_output=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONIOENCODING": "utf-8"},
    ).stdout
    report = summarize(stats, survivors(listing), mutated_files(), f"mutmut {version('mutmut')}")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"score {report['score']:.1%}: {report['killed']} killed, {report['survived']} survived")
    if a.baseline:
        old = json.loads(a.baseline.read_text(encoding="utf-8"))["survivors"]
        new = [n for n in report["survivors"] if n not in old]
        for n in new:
            print(f"new survivor: {n}")
        return 1 if new else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
