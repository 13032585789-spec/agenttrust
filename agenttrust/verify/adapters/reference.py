"""Two non-AI adapters used to validate the benchmark itself.

- ``oracle`` copies the task's reference ``solution/`` over the workspace.
  Every task (except ones marked ``expect: fail``) must PASS with it, otherwise the
  hidden tests or the solution are wrong.
- ``noop`` changes nothing. Every task must FAIL with it, otherwise the hidden
  tests are vacuous (the starter code already passes them).
"""

from __future__ import annotations

import shutil
from pathlib import Path

from agenttrust.core.runner import Context

from .base import AgentRun


class OracleAdapter:
    name = "oracle"

    def solve(self, prompt: str, ctx: Context, task_dir: Path) -> AgentRun:
        sol = task_dir / "solution"
        if not sol.is_dir():
            raise FileNotFoundError(f"task has no solution/ directory: {sol}")
        ctx.guard.turn({"tool": "copy_solution"})
        shutil.copytree(sol, ctx.workspace, dirs_exist_ok=True)
        return AgentRun(stop_reason="oracle")


class NoopAdapter:
    name = "noop"

    def solve(self, prompt: str, ctx: Context, task_dir: Path) -> AgentRun:
        ctx.guard.turn({"tool": "noop"})
        return AgentRun(stop_reason="noop")
