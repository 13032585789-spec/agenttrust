"""SQLite result store shared by every track.

One row per (run_id, item_id). ``metrics`` is free-form JSON owned by the track;
the columns are the contract the report and cross-track summaries rely on.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

VERDICTS = ("pass", "fail", "error", "guard_stop", "skip")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id     TEXT PRIMARY KEY,
    track      TEXT NOT NULL,
    started_at REAL NOT NULL,
    finished_at REAL,
    config     TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS results (
    run_id    TEXT NOT NULL REFERENCES runs(run_id),
    track     TEXT NOT NULL,
    item_id   TEXT NOT NULL,
    verdict   TEXT NOT NULL,
    metrics   TEXT NOT NULL DEFAULT '{}',
    cost      REAL NOT NULL DEFAULT 0,
    duration  REAL NOT NULL DEFAULT 0,
    reason    TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY (run_id, item_id)
);
CREATE INDEX IF NOT EXISTS idx_results_track ON results(track);
"""


@dataclass
class Result:
    run_id: str
    track: str
    item_id: str
    verdict: str
    metrics: dict[str, Any] = field(default_factory=dict)
    cost: float = 0.0
    duration: float = 0.0
    reason: str = ""

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}, got '{self.verdict}'")


def new_run_id(track: str) -> str:
    return f"{track}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


class Store:
    def __init__(self, path: str | Path = "agenttrust.db"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def close(self) -> None:
        self._conn.close()

    def start_run(self, track: str, config: dict[str, Any] | None = None) -> str:
        run_id = new_run_id(track)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO runs(run_id, track, started_at, config) VALUES (?,?,?,?)",
                (run_id, track, time.time(), json.dumps(config or {}, default=str)),
            )
        return run_id

    def finish_run(self, run_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE runs SET finished_at=? WHERE run_id=?", (time.time(), run_id)
            )

    def save(self, r: Result) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO results"
                "(run_id, track, item_id, verdict, metrics, cost, duration, reason, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (r.run_id, r.track, r.item_id, r.verdict, json.dumps(r.metrics, default=str),
                 r.cost, r.duration, r.reason, time.time()),
            )

    def results(self, run_id: str | None = None, track: str | None = None) -> list[Result]:
        q, args = "SELECT * FROM results WHERE 1=1", []
        if run_id:
            q += " AND run_id=?"
            args.append(run_id)
        if track:
            q += " AND track=?"
            args.append(track)
        q += " ORDER BY created_at, item_id"
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [
            Result(row["run_id"], row["track"], row["item_id"], row["verdict"],
                   json.loads(row["metrics"]), row["cost"], row["duration"], row["reason"])
            for row in rows
        ]

    def runs(self, track: str | None = None) -> list[dict[str, Any]]:
        q, args = "SELECT * FROM runs", []
        if track:
            q += " WHERE track=?"
            args.append(track)
        q += " ORDER BY started_at"
        with self._lock:
            return [dict(r) for r in self._conn.execute(q, args).fetchall()]

    def latest_run(self, track: str) -> str | None:
        runs = [r for r in self.runs(track) if r["finished_at"] is not None]
        return runs[-1]["run_id"] if runs else None


def result_to_dict(r: Result) -> dict[str, Any]:
    return asdict(r)
