"""scripts/screenshots.py: every size and language, the capture flags the GUI PR rule needs."""

from __future__ import annotations

import runpy
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import REPO

SCRIPT: dict[str, Any] = runpy.run_path(str(REPO / "scripts" / "screenshots.py"))


def test_plan_covers_both_sizes_in_both_languages(tmp_path: Path) -> None:
    jobs = SCRIPT["plan"]("http://127.0.0.1:9", "run=runs/small&t=5", tmp_path)
    assert [(p.name, size) for _, p, size in jobs] == [
        ("viewer-1280x665-he.png", (1280, 665)),
        ("viewer-1280x665-en.png", (1280, 665)),
        ("viewer-1366x768-he.png", (1366, 768)),
        ("viewer-1366x768-en.png", (1366, 768)),
    ]
    assert jobs[1][0] == "http://127.0.0.1:9/?tour=0&run=runs/small&t=5&lang=en"
    assert SCRIPT["plan"]("http://h", "", tmp_path)[0][0] == "http://h/?tour=0&lang=he"


def test_phone_adds_two_phone_widths_in_both_languages(tmp_path: Path) -> None:
    jobs = SCRIPT["plan"]("http://h", "", tmp_path, phone=True)
    assert len(jobs) == 8
    assert [p.name for _, p, _ in jobs[4:]] == [
        "viewer-390x2200-he.png",
        "viewer-390x2200-en.png",
        "viewer-500x2200-he.png",
        "viewer-500x2200-en.png",
    ]


def test_chrome_args_use_reduced_motion_and_a_time_budget(tmp_path: Path) -> None:
    args = SCRIPT["chrome_args"]("chrome", "http://u", tmp_path / "a.png", (1280, 665), tmp_path)
    assert args[0] == "chrome" and args[-1] == "http://u"
    for flag in (
        "--headless=new",
        "--force-prefers-reduced-motion",
        "--window-size=1280,665",
        "--virtual-time-budget=9000",
        f"--screenshot={tmp_path / 'a.png'}",
    ):
        assert flag in args


def test_chrome_override_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHROME", "/opt/my-chrome")
    assert SCRIPT["find_chrome"]() == "/opt/my-chrome"
