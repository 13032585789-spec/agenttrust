"""A fake track used to prove the core pipeline end to end (phase 0 acceptance #2).

Each item says how the fake "agent" behaves via ``behavior``:
- ``answer``: does ``steps`` turns, asks the (fake) LLM for a JSON verdict, then
  compares it with ``expect``
- ``loop``:   repeats the same action forever -> the repeat guard must stop it
- ``crash``:  raises -> the runner must record ``error`` and carry on
- ``shell``:  runs a tiny command in the workspace via ctx.run_cmd
"""

from __future__ import annotations

import sys

from agenttrust.core.runner import Context, Outcome
from agenttrust.core.tasks import Item


class FakeTrack:
    name = "fake"
    required_fields = {"behavior": str}

    def evaluate(self, item: Item, ctx: Context) -> Outcome:
        behavior = item.data["behavior"]
        if behavior == "loop":
            while True:
                ctx.guard.turn({"tool": "read_file", "path": "same.txt"})
        if behavior == "crash":
            raise RuntimeError("simulated track bug")
        if behavior == "shell":
            proc = ctx.run_cmd([sys.executable, "-c", "open('out.txt','w').write('hi')"])
            ok = proc.returncode == 0 and (ctx.workspace / "out.txt").read_text() == "hi"
            return Outcome("pass" if ok else "fail", {"returncode": proc.returncode})
        if behavior == "answer":
            for i in range(int(item.data.get("steps", 1))):
                ctx.guard.turn({"step": i})
            verdict = "pass"
            if ctx.llm is not None:
                obj, comp = ctx.llm.complete_json(
                    f"Return JSON {{\"ok\": bool}} for item {item.id}",
                    schema={"ok": bool}, guard=ctx.guard,
                )
                verdict = "pass" if obj["ok"] else "fail"
            expected = item.data.get("expect", "pass")
            if verdict != expected:
                return Outcome("fail", {"got": verdict, "expected": expected},
                               reason=f"mismatch: got {verdict}, expected {expected}")
            return Outcome("pass", {"got": verdict})
        return Outcome("error", reason=f"unknown behavior '{behavior}'")

    def summarize(self, results):
        stopped = sum(r.verdict == "guard_stop" for r in results)
        return {"guard stops": stopped}


TRACK = FakeTrack()
