"""Adapter interface: one coding agent = one adapter.

The track copies ``starter/`` into ``ctx.workspace`` and then calls
``adapter.solve(prompt, ctx, task_dir)``. The adapter must only touch files inside the
workspace and must call ``ctx.guard.turn(action)`` once per agent step so the
core guards (timeout, max turns, repeated actions, cost) apply.
"""

from __future__ import annotations

import os
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from agenttrust.core.guards import TimeoutTripped
from agenttrust.core.runner import Context


@dataclass
class AgentRun:
    stop_reason: str = "finished"  # finished | invalid_output | noop | oracle | aborted:<reason>
    tool_calls: Counter = field(default_factory=Counter)
    input_tokens: int = 0
    output_tokens: int = 0
    summary: str = ""  # the agent's own final message
    transcript: list[dict] = field(default_factory=list)


class Adapter(Protocol):
    name: str

    def solve(self, prompt: str, ctx: Context, task_dir: Path) -> AgentRun: ...


class WorkspaceError(ValueError):
    pass


def safe_path(workspace: Path, rel: str) -> Path:
    """Resolve ``rel`` inside the workspace; refuse anything that escapes it."""
    p = (workspace / rel).resolve()
    if p != workspace.resolve() and workspace.resolve() not in p.parents:
        raise WorkspaceError(f"path escapes workspace: {rel}")
    return p


def clean_env(workspace: Path) -> dict[str, str]:
    """Environment for commands the agent runs: no API keys, no user HOME."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workspace),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def run_in_workspace(cmd: list[str], ctx: Context, max_s: float = 60) -> subprocess.CompletedProcess:
    """Run an agent command without registering an extra guard turn (the agent step already did)."""
    remaining = min(max_s, ctx.guard.limits.timeout_s - ctx.guard.elapsed)
    if remaining <= 0:
        raise TimeoutTripped("no time left for command")
    try:
        return subprocess.run(cmd, cwd=ctx.workspace, env=clean_env(ctx.workspace),
                              capture_output=True, text=True, timeout=remaining)
    except subprocess.TimeoutExpired as e:
        raise TimeoutTripped(f"agent command killed after {remaining:.1f}s") from e
