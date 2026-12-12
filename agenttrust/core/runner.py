"""Scheduling: run every item of a track in its own temp workspace, with guards,
bounded concurrency and a run-wide cost cap, and write one Result per item.

A track is any object with ``name``, ``required_fields`` and ``evaluate(item, ctx)``.
Tracks register themselves under a module path in ``TRACK_MODULES``; that module
must expose a module-level ``TRACK``.

Timeouts are cooperative for Python code (the track calls ``ctx.guard.turn()``) and
hard for subprocesses (``ctx.run_cmd`` passes the remaining time to subprocess).
"""

from __future__ import annotations

import importlib
import shutil
import subprocess
import tempfile
import time
import traceback
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .guards import CostLedger, Guard, GuardTripped, Limits, TimeoutTripped
from .llm import LLMClient
from .store import Result, Store
from .tasks import Item

TRACK_MODULES = {
    "fake": "agenttrust.demo.fake",
    "verify": "agenttrust.verify",
    "audit": "agenttrust.audit",
}


@dataclass
class Outcome:
    # pass | fail | error | skip, or guard_stop when the track caught a GuardTripped itself
    # to keep partial metrics (otherwise the runner sets guard_stop and keeps only the reason)
    verdict: str
    metrics: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass
class Context:
    item: Item
    workspace: Path
    guard: Guard
    llm: LLMClient | None = None
    options: dict[str, str] = field(default_factory=dict)  # from --opt KEY=VAL

    def run_cmd(self, cmd: Sequence[str], **kw: Any) -> subprocess.CompletedProcess:
        """Run a subprocess inside the workspace, killed when the item's time runs out."""
        remaining = self.guard.limits.timeout_s - self.guard.elapsed
        if remaining <= 0:
            raise TimeoutTripped("no time left before subprocess")
        self.guard.turn({"cmd": list(cmd)})
        try:
            return subprocess.run(list(cmd), cwd=self.workspace, capture_output=True,
                                  text=True, timeout=remaining, **kw)
        except subprocess.TimeoutExpired as e:
            raise TimeoutTripped(f"subprocess killed after {remaining:.1f}s") from e


class Track(Protocol):
    name: str
    required_fields: dict[str, type]

    def evaluate(self, item: Item, ctx: Context) -> Outcome: ...


def get_track(name: str) -> Track:
    if name not in TRACK_MODULES:
        raise KeyError(f"unknown track '{name}', known: {sorted(TRACK_MODULES)}")
    module = importlib.import_module(TRACK_MODULES[name])
    track = getattr(module, "TRACK", None)
    if track is None:
        raise ImportError(f"{TRACK_MODULES[name]} does not define TRACK (not implemented yet?)")
    return track


@dataclass
class RunSummary:
    run_id: str
    track: str
    n_items: int
    counts: dict[str, int]
    cost_eur: float
    duration_s: float
    budget_exhausted: bool


def run_track(
    track: Track,
    items: Sequence[Item],
    store: Store,
    *,
    limits: Limits | None = None,
    concurrency: int = 4,
    run_budget_eur: float = 15.0,
    llm_factory: Callable[[], LLMClient] | None = None,
    keep_workspaces: bool = False,
    on_result: Callable[[Result], None] | None = None,
    options: dict[str, str] | None = None,
) -> RunSummary:
    limits = limits or Limits()
    ledger = CostLedger(run_budget_eur)
    run_id = store.start_run(track.name, {
        "limits": limits.__dict__, "concurrency": concurrency,
        "run_budget_eur": run_budget_eur, "n_items": len(items), "options": options or {},
    })
    t0 = time.monotonic()
    exhausted = {"flag": False}

    def one(item: Item) -> Result:
        if exhausted["flag"]:
            return Result(run_id, track.name, item.id, "skip",
                          reason="run budget exhausted; stopped to ask before spending more")
        ws = Path(tempfile.mkdtemp(prefix=f"at-{item.id}-"))
        guard = Guard(limits.merged(item.budget), ledger=ledger)
        ctx = Context(item, ws, guard, llm_factory() if llm_factory else None, dict(options or {}))
        start = time.monotonic()
        try:
            out = track.evaluate(item, ctx)
            if out.verdict != "guard_stop":  # a track may report its own guard stop with metrics
                guard.check_time()
            verdict, metrics, reason = out.verdict, out.metrics, out.reason
            if ledger.spent_eur > ledger.cap_eur:
                exhausted["flag"] = True
        except GuardTripped as g:
            verdict, metrics, reason = "guard_stop", {"guard": g.reason}, str(g)
            if ledger.spent_eur > ledger.cap_eur:
                exhausted["flag"] = True
        except Exception as e:  # a track bug must not kill the whole run
            verdict, metrics = "error", {"traceback": traceback.format_exc(limit=5)}
            reason = f"{type(e).__name__}: {e}"
        finally:
            if not keep_workspaces:
                shutil.rmtree(ws, ignore_errors=True)
        metrics = {**metrics, "turns": guard.turns}
        return Result(run_id, track.name, item.id, verdict, metrics,
                      cost=guard.cost_eur, duration=time.monotonic() - start, reason=reason)

    counts: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = [pool.submit(one, it) for it in items]
        for fut in as_completed(futures):
            r = fut.result()
            store.save(r)
            counts[r.verdict] = counts.get(r.verdict, 0) + 1
            if on_result:
                on_result(r)
    store.finish_run(run_id)
    return RunSummary(run_id, track.name, len(items), counts, ledger.spent_eur,
                      time.monotonic() - t0, exhausted["flag"])
