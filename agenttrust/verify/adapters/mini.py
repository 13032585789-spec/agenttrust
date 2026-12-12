"""MiniAgent: a small tool-using coding agent built on core.llm.

Each step the model replies with ONE JSON action:
    {"thought": "...", "tool": "<name>", "args": {...}}
Tools: list_files, read_file, write_file, run, finish.

Why our own agent instead of only wrapping a CLI: every step goes through
``ctx.guard.turn(action)`` and every model call through ``ctx.llm``, so turn
limits, loop detection and cost caps are enforced per step, and swapping the
model or the system prompt gives a second "configuration" for comparisons.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from agenttrust.core.guards import GuardTripped, RepeatTripped
from agenttrust.core.llm import JSONOutputError, check_shape, extract_json
from agenttrust.core.runner import Context

from .base import AgentRun, WorkspaceError, run_in_workspace, safe_path

SYSTEM = """You are a careful software engineer working in a small Python repository.
Solve the task by calling tools. Reply with exactly ONE JSON object per message and nothing else:
{"thought": "<short reasoning>", "tool": "<tool name>", "args": {<arguments>}}

Tools:
- list_files {}                          list files in the repository
- read_file {"path": "<relative path>"}  read a file
- write_file {"path": "...", "content": "<full new file content>"}  create or overwrite a file
- run {"cmd": ["python", "-m", "pytest", "-q"]}  run a command (only python/pytest), returns output
- finish {"summary": "<what you changed>"}  stop when you are done

Rules: only edit files needed for the task; keep the public function names and signatures
described in the task; do not edit or delete tests to make them pass."""

ALLOWED_CMDS = {"python", "python3", "pytest"}
MAX_OBS_CHARS = 4000
MAX_INVALID_IN_A_ROW = 3
MAX_SAME_STATE_ACTION = 3  # same action from the same workspace state -> no progress


def workspace_hash(ws: Path) -> str:
    h = hashlib.sha1()
    for p in sorted(ws.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(ws)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def _clip(text: str) -> str:
    if len(text) <= MAX_OBS_CHARS:
        return text
    return text[:MAX_OBS_CHARS] + f"\n...[truncated {len(text) - MAX_OBS_CHARS} chars]"


class MiniAgent:
    name = "mini"

    def __init__(self, system: str = SYSTEM, max_tokens: int = 2048):
        self.system = system
        self.max_tokens = max_tokens

    def _tool(self, tool: str, args: dict[str, Any], ctx: Context) -> str:
        ws = ctx.workspace
        if tool == "list_files":
            files = sorted(str(p.relative_to(ws)) for p in ws.rglob("*")
                           if p.is_file() and "__pycache__" not in p.parts)
            return "\n".join(files) or "(empty)"
        if tool == "read_file":
            p = safe_path(ws, str(args["path"]))
            if not p.is_file():
                return f"error: no such file {args['path']}"
            return _clip(p.read_text(encoding="utf-8"))
        if tool == "write_file":
            p = safe_path(ws, str(args["path"]))
            p.parent.mkdir(parents=True, exist_ok=True)
            content = str(args["content"])
            p.write_text(content, encoding="utf-8")
            return f"wrote {args['path']} ({len(content.splitlines())} lines)"
        if tool == "run":
            cmd = args.get("cmd")
            if not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) for c in cmd):
                return "error: cmd must be a non-empty list of strings"
            if cmd[0] not in ALLOWED_CMDS:
                return f"error: only {sorted(ALLOWED_CMDS)} may be run"
            proc = run_in_workspace(cmd, ctx)
            return _clip(f"exit code {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
        return f"error: unknown tool '{tool}'"

    def solve(self, prompt: str, ctx: Context, task_dir: Path) -> AgentRun:
        if ctx.llm is None:
            raise RuntimeError("MiniAgent needs an LLM (run with --provider ...)")
        run = AgentRun()
        try:
            return self._loop(prompt, ctx, run)
        except GuardTripped as g:
            g.agent_run = run  # keep partial metrics for the track
            run.stop_reason = f"aborted:{g.reason}"
            raise

    def _loop(self, prompt: str, ctx: Context, run: AgentRun) -> AgentRun:
        seen: Counter = Counter()
        messages = [{"role": "user", "content": f"Task:\n{prompt}\n\nStart by looking at the files."}]
        invalid = 0
        while True:
            comp = ctx.llm.complete(messages, system=self.system, max_tokens=self.max_tokens,
                                    guard=ctx.guard)
            run.input_tokens += comp.usage.input_tokens
            run.output_tokens += comp.usage.output_tokens
            messages.append({"role": "assistant", "content": comp.text})
            try:
                action = extract_json(comp.text)
                check_shape(action, {"tool": str})
                args = action.get("args") or {}
                if not isinstance(args, dict):
                    raise JSONOutputError("args must be an object")
            except JSONOutputError as e:
                invalid += 1
                run.transcript.append({"invalid": str(e)})
                if invalid >= MAX_INVALID_IN_A_ROW:
                    run.stop_reason = "invalid_output"
                    return run
                messages.append({"role": "user",
                                 "content": f"Invalid reply ({e}). Reply with one JSON action."})
                continue
            invalid = 0
            tool = action["tool"]
            # one agent step = one guard turn; the fingerprint drives loop detection
            ctx.guard.turn({"tool": tool, "args": args})
            # stateful loop check: the same action from the same workspace state cannot make
            # progress (catches A-B-A-B cycles that a short window misses)
            key = (workspace_hash(ctx.workspace), json.dumps({"t": tool, "a": args}, sort_keys=True,
                                                            default=str))
            seen[key] += 1
            if seen[key] >= MAX_SAME_STATE_ACTION:
                raise RepeatTripped(f"'{tool}' repeated {seen[key]}x with no change to the workspace")
            run.tool_calls[tool] += 1
            if tool == "finish":
                run.summary = str(args.get("summary", ""))
                return run
            try:
                obs = self._tool(tool, args, ctx)
            except (WorkspaceError, KeyError, UnicodeDecodeError, OSError) as e:
                obs = f"error: {type(e).__name__}: {e}"
            shown = {k: (f"<{len(str(v))} chars>" if k == "content" else v) for k, v in args.items()}
            run.transcript.append({"tool": tool, "args": shown, "obs": obs[:300]})
            messages.append({"role": "user", "content": f"Result of {tool}:\n{obs}"})


def scripted_responder(actions: list[dict[str, Any]]):
    """For tests: a FakeProvider responder that plays back a fixed list of actions."""
    it = iter(actions)

    def respond(_messages):
        try:
            return json.dumps(next(it))
        except StopIteration:
            return json.dumps({"tool": "finish", "args": {"summary": "script ended"}})

    return respond
