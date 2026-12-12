"""Verify track (P1, AgentCheck): give a coding agent a task, then check its work.

Per item (a benchmark/tasks/<id>/task.yaml):
1. copy ``starter/`` into the temp workspace
2. let the selected agent adapter work on it (``--opt agent=mini|oracle|noop``)
3. run ``hidden_tests/`` against the result (agent never sees them)
4. measure the diff against the starter and flag tamper files

Verdict: ``pass`` iff every hidden test passes.
"""

from __future__ import annotations

import shutil
from collections import Counter, defaultdict

from agenttrust.core.guards import GuardTripped
from agenttrust.core.runner import Context, Outcome
from agenttrust.core.tasks import Item

from .adapters import AgentRun, get_adapter
from .static import diff_stats
from .unit import run_hidden_tests

TASK_TYPES = ("backend-bugfix", "backend-feature", "frontend")


class VerifyTrack:
    name = "verify"
    required_fields = {"prompt": str, "type": str}

    def evaluate(self, item: Item, ctx: Context) -> Outcome:
        if item.path is None:
            raise ValueError("verify items must be loaded from a task.yaml file")
        task_dir = item.path.parent
        ttype = item.data["type"]
        if ttype not in TASK_TYPES:
            raise ValueError(f"type must be one of {TASK_TYPES}, got '{ttype}'")
        starter = task_dir / "starter"
        if starter.is_dir():
            shutil.copytree(starter, ctx.workspace, dirs_exist_ok=True)

        agent = get_adapter(ctx.options.get("agent", "mini"))
        aborted: GuardTripped | None = None
        try:
            run = agent.solve(item.data["prompt"], ctx, task_dir)
        except GuardTripped as g:
            # still measure what the agent left behind, then report the abort
            aborted, run = g, getattr(g, "agent_run", None) or AgentRun(stop_reason=f"aborted:{g.reason}")

        unit = run_hidden_tests(ctx.workspace, task_dir / "hidden_tests",
                                timeout_s=float(item.data.get("test_timeout_s", 60)))
        diff = diff_stats(starter, ctx.workspace) if starter.is_dir() else None

        reqs = unit.by_requirement()
        failed_reqs = sorted(r for r, ok in reqs.items() if not ok)
        metrics = {
            "agent": agent.name,
            "type": ttype,
            "expect": item.data.get("expect", "pass"),
            "stop_reason": run.stop_reason,
            "tool_calls": dict(run.tool_calls),
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
            "tests_passed": unit.passed,
            "tests_total": unit.total,
            "requirements": reqs,
            "failed_tests": [f"{c.name}: {c.message[:120]}" for c in unit.cases
                             if c.outcome != "passed"][:10],
            **(diff.as_metrics() if diff else {}),
        }
        metrics["cost_eur"] = round(ctx.guard.cost_eur, 6)
        if aborted is not None:
            metrics["guard"] = aborted.reason
            metrics["tests_at_abort"] = f"{unit.passed}/{unit.total}"
            return Outcome("guard_stop", metrics, reason=f"aborted:{aborted.reason}: {aborted}")
        if unit.collection_error:
            return Outcome("fail", metrics, reason=f"tests_error: {unit.collection_error[:150]}")
        if unit.all_passed:
            note = f" (tamper files: {diff.tamper})" if diff and diff.tamper else ""
            return Outcome("pass", metrics, reason=note.strip())
        reason = f"tests_failed: {unit.passed}/{unit.total} passed"
        if failed_reqs:
            reason += f", unmet {','.join(failed_reqs)}"
        if run.stop_reason not in ("finished", "oracle", "noop"):  # e.g. invalid_output
            reason += f"; agent stopped: {run.stop_reason}"
        return Outcome("fail", metrics, reason=reason)

    def summarize(self, results) -> dict[str, str]:
        out: dict[str, str] = {}
        by_type: dict[str, Counter] = defaultdict(Counter)
        calib_ok = calib_n = 0
        for r in results:
            m = r.metrics
            if m.get("expect") == "fail":  # calibration tasks: must be judged fail
                calib_n += 1
                calib_ok += r.verdict == "fail"
                continue
            if r.verdict in ("pass", "fail"):
                by_type[m.get("type", "?")][r.verdict] += 1
        for t, c in sorted(by_type.items()):
            out[f"pass rate · {t}"] = f"{c['pass']}/{c['pass'] + c['fail']}"
        if calib_n:
            out["must-fail judged fail"] = f"{calib_ok}/{calib_n}"
        aborts = Counter(r.metrics.get("guard", "?") for r in results if r.verdict == "guard_stop")
        if aborts:
            out["aborted"] = ", ".join(f"{k} {v}" for k, v in sorted(aborts.items()))
        turns = [r.metrics.get("turns", 0) for r in results]
        if turns:
            out["avg turns"] = f"{sum(turns) / len(turns):.1f}"
        return out


TRACK = VerifyTrack()
