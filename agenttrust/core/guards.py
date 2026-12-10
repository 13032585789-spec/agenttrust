"""Runtime guards that stop a misbehaving agent: wall-clock timeout, turn limit,
cost budget, and repeated-action (loop) detection.

A track calls ``guard.turn(action)`` once per agent step and ``guard.charge(eur)``
for every paid call (core.llm does this automatically). Each call raises a
``GuardTripped`` subclass as soon as a limit is crossed, so the runner can record a
clean ``verdict="guard_stop"`` instead of hanging or burning budget.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any


class GuardTripped(RuntimeError):
    reason = "guard"


class TimeoutTripped(GuardTripped):
    reason = "timeout"


class TurnLimitTripped(GuardTripped):
    reason = "max_turns"


class BudgetTripped(GuardTripped):
    reason = "budget"


class RepeatTripped(GuardTripped):
    reason = "repeat_action"


@dataclass
class Limits:
    timeout_s: float = 300.0
    max_turns: int = 50
    max_cost_eur: float = 1.0
    repeat_window: int = 6  # look at the last N actions
    repeat_threshold: int = 3  # trip if one action appears this many times in the window

    def merged(self, overrides: dict[str, float]) -> Limits:
        vals = {**self.__dict__, **{k: v for k, v in overrides.items() if k in self.__dict__}}
        vals["max_turns"] = int(vals["max_turns"])
        return Limits(**vals)


def _fingerprint(action: Any) -> str:
    try:
        blob = json.dumps(action, sort_keys=True, default=str)
    except TypeError:
        blob = repr(action)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


class CostLedger:
    """Thread-safe running total shared by a whole run (the global budget)."""

    def __init__(self, cap_eur: float):
        self.cap_eur = cap_eur
        self.spent_eur = 0.0
        self._lock = threading.Lock()

    def charge(self, eur: float) -> None:
        with self._lock:
            self.spent_eur += eur
            if self.spent_eur > self.cap_eur:
                raise BudgetTripped(
                    f"run budget exceeded: {self.spent_eur:.4f} > {self.cap_eur:.2f} EUR"
                )


@dataclass
class Guard:
    """Per-item guard. Not shared between threads."""

    limits: Limits = field(default_factory=Limits)
    ledger: CostLedger | None = None
    clock: Any = time.monotonic
    turns: int = 0
    cost_eur: float = 0.0

    def __post_init__(self) -> None:
        self.started = self.clock()
        self._recent: deque[str] = deque(maxlen=self.limits.repeat_window)

    @property
    def elapsed(self) -> float:
        return self.clock() - self.started

    def check_time(self) -> None:
        if self.elapsed > self.limits.timeout_s:
            raise TimeoutTripped(f"timeout after {self.elapsed:.1f}s > {self.limits.timeout_s}s")

    def turn(self, action: Any = None) -> None:
        """Register one agent step. ``action`` is anything describing the step
        (tool name + args); identical actions repeated too often trip the guard."""
        self.check_time()
        self.turns += 1
        if self.turns > self.limits.max_turns:
            raise TurnLimitTripped(f"turn {self.turns} > max_turns {self.limits.max_turns}")
        if action is not None:
            fp = _fingerprint(action)
            self._recent.append(fp)
            if self._recent.count(fp) >= self.limits.repeat_threshold:
                raise RepeatTripped(
                    f"same action {self._recent.count(fp)}x in last {len(self._recent)} turns"
                )

    def charge(self, eur: float) -> None:
        self.cost_eur += eur
        if self.ledger is not None:
            self.ledger.charge(eur)
        if self.cost_eur > self.limits.max_cost_eur:
            raise BudgetTripped(
                f"item cost {self.cost_eur:.4f} > {self.limits.max_cost_eur} EUR"
            )
