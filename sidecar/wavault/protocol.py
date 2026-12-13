"""JSON-lines protocol between the sidecar and the Tauri backend.

Every line written to stdout is exactly one JSON object. Anything that is not
protocol traffic (third-party prints, tracebacks) must go to stderr so the
Rust side never has to guess.
"""
from __future__ import annotations

import io
import json
import sys
import time

# Stage ids are fixed (the UI keys icons off them); labels/order/weights vary per platform.
ANDROID_STAGES = [
    ("extract_db", "Extracting database", 8),
    ("decrypt", "Decrypting", 7),       # before media: a wrong key fails in seconds, not after GBs
    ("pull_media", "Pulling media", 55),
    ("export", "Building archive", 30),
]
RESTORE_STAGES = [
    ("safety", "Safety copy of the phone's backup", 10),
    ("push_db", "Copying backup to phone", 15),
    ("push_media", "Copying media to phone", 75),
]
IOS_STAGES = [
    ("decrypt", "Unlocking backup", 10),
    ("extract_db", "Extracting database", 10),
    ("pull_media", "Extracting media", 40),
    ("snapshot", "Saving restorable copy", 15),
    ("export", "Building archive", 25),
]
RESTORE_IOS_STAGES = [
    ("safety", "Setting the current backup aside", 5),
    ("push_db", "Putting the saved backup back", 95),
]

_out = sys.stdout


def setup_streams() -> None:
    """Force UTF-8, line-buffered stdout (Windows defaults to cp1252)."""
    global _out
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, io.UnsupportedOperation):
            pass
    _out = sys.stdout


def emit(_type: str, **payload) -> None:
    payload = {"type": _type, "ts": round(time.time(), 3), **payload}
    _out.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    _out.flush()


def log(message: str, level: str = "info") -> None:
    emit("log", level=level, message=message)


def warn(message: str) -> None:
    log(message, "warn")


class Pipeline:
    """Tracks per-stage progress and derives a weighted overall percentage."""

    def __init__(self, stages: list[tuple[str, str, int]], enabled: list[str]):
        self.stages = [s for s in stages if s[0] in enabled]
        self.total = sum(w for _, _, w in self.stages) or 1
        self.pct = {s: 0.0 for s, _, _ in self.stages}
        self._last_emit: dict[str, tuple[float, float, str]] = {}
        emit(
            "plan",
            stages=[{"id": s, "label": label} for s, label, _ in stages],
            skipped=[s for s, _, _ in stages if s not in enabled],
        )

    @property
    def overall(self) -> float:
        return sum(w * self.pct[s] / 100 for s, _, w in self.stages) / self.total * 100

    def start(self, stage: str, message: str = "") -> None:
        emit("stage", stage=stage, status="active", message=message)
        self.update(stage, 0, message, force=True)

    def update(self, stage: str, percent: float, message: str = "", force: bool = False) -> None:
        if stage not in self.pct:
            return
        percent = max(0.0, min(100.0, float(percent)))
        self.pct[stage] = percent
        now = time.monotonic()
        last_t, last_p, last_m = self._last_emit.get(stage, (0.0, -1.0, ""))
        if not force and percent < 100 and (now - last_t < 0.12 or (abs(percent - last_p) < 0.2 and message == last_m)):
            return
        self._last_emit[stage] = (now, percent, message)
        emit("progress", stage=stage, stagePercent=round(percent, 1), overall=round(self.overall, 1), message=message)

    def finish(self, stage: str, message: str = "") -> None:
        self.update(stage, 100, message, force=True)
        emit("stage", stage=stage, status="done", message=message)


class LogWriter(io.TextIOBase):
    """File-like object that forwards writes as protocol log lines.

    Used to capture third-party libraries that print() to stdout.
    """

    def __init__(self, level: str = "debug"):
        self.level = level
        self._buf = ""

    def writable(self) -> bool:  # pragma: no cover - trivial
        return True

    def write(self, s: str) -> int:
        self._buf += s
        while "\n" in self._buf or "\r" in self._buf:
            idx = min(i for i in (self._buf.find("\n"), self._buf.find("\r")) if i != -1)
            line, self._buf = self._buf[:idx], self._buf[idx + 1 :]
            if line.strip():
                log(line.rstrip(), self.level)
        return len(s)

    def flush(self) -> None:
        if self._buf.strip():
            log(self._buf.rstrip(), self.level)
        self._buf = ""
