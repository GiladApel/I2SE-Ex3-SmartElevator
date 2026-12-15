"""NDJSON over a child process's stdin/stdout: the native `elevcore_host` (ADR-0012).

The host is the board's serial loop built for the PC, so this exercises the firmware framing.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any

from elevsim import corelib
from elevsim.transport.base import TransportError, TransportTimeoutError


class SubprocessTransport:
    def __init__(self, argv: list[str], env: dict[str, str] | None = None) -> None:
        self._proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=20)
        threading.Thread(target=self._pump_stdout, daemon=True).start()
        threading.Thread(target=self._pump_stderr, daemon=True).start()

    def _pump_stdout(self) -> None:
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def _pump_stderr(self) -> None:
        assert self._proc.stderr is not None
        for line in self._proc.stderr:
            self._stderr.append(line.rstrip())

    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.write(json.dumps(msg) + "\n")
            self._proc.stdin.flush()
        except OSError as exc:
            raise TransportError(f"process gone: {self._diag()}") from exc
        while True:
            try:
                line = self._lines.get(timeout=timeout_ms / 1000)
            except queue.Empty as exc:
                raise TransportTimeoutError(f"no reply in {timeout_ms} ms") from exc
            if line is None:
                raise TransportError(f"process exited: {self._diag()}")
            try:
                reply: dict[str, Any] = json.loads(line)
            except ValueError:
                continue
            if reply.get("seq") == msg.get("seq"):
                return reply

    def _diag(self) -> str:
        return " | ".join(self._stderr) or "no stderr"

    def close(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()


def host_command(binary: Path | None = None) -> list[str] | None:
    """argv for the native NDJSON host built with the core, or None if it is not built."""
    binary = binary or corelib.host_path()
    return [str(binary)] if binary.exists() else None
