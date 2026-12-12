import time

from agenttrust.core.guards import Limits
from agenttrust.core.llm import FakeProvider, LLMClient, Price
from agenttrust.core.runner import Outcome, get_track, run_track
from agenttrust.core.store import Store
from agenttrust.core.tasks import Item


class EchoTrack:
    name = "fake"
    required_fields = {}

    def __init__(self, fn):
        self.fn = fn

    def evaluate(self, item, ctx):
        return self.fn(item, ctx)


def items(n):
    return [Item(id=f"i{k}", track="fake") for k in range(n)]


def test_each_item_gets_its_own_workspace_and_is_cleaned():
    seen = []

    def fn(item, ctx):
        assert not any(ctx.workspace.iterdir())
        (ctx.workspace / "f").write_text(item.id)
        seen.append(ctx.workspace)
        return Outcome("pass")

    s = Store(":memory:")
    summary = run_track(EchoTrack(fn), items(5), s, concurrency=3)
    assert summary.counts == {"pass": 5}
    assert len(set(seen)) == 5 and not any(p.exists() for p in seen)
    assert len(s.results(run_id=summary.run_id)) == 5


def test_concurrency_is_bounded():
    import threading
    live, peak, lock = [0], [0], threading.Lock()

    def fn(item, ctx):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.05)
        with lock:
            live[0] -= 1
        return Outcome("pass")

    run_track(EchoTrack(fn), items(8), Store(":memory:"), concurrency=2)
    assert peak[0] <= 2


def test_crash_and_guard_stop_are_recorded():
    def fn(item, ctx):
        if item.id == "i0":
            raise ValueError("boom")
        if item.id == "i1":
            while True:
                ctx.guard.turn("same")
        return Outcome("fail", reason="wrong")

    s = Store(":memory:")
    summary = run_track(EchoTrack(fn), items(3), s, limits=Limits(max_turns=100))
    by = {r.item_id: r for r in s.results(run_id=summary.run_id)}
    assert by["i0"].verdict == "error" and "boom" in by["i0"].reason
    assert by["i1"].verdict == "guard_stop" and by["i1"].metrics["guard"] == "repeat_action"
    assert by["i2"].verdict == "fail"


def test_item_budget_override_and_subprocess_timeout():
    def fn(item, ctx):
        ctx.run_cmd(["sleep", "5"])
        return Outcome("pass")

    it = Item(id="slow", track="fake", budget={"timeout_s": 0.3})
    s = Store(":memory:")
    t0 = time.monotonic()
    summary = run_track(EchoTrack(fn), [it], s)
    assert time.monotonic() - t0 < 3
    assert s.results(run_id=summary.run_id)[0].metrics["guard"] == "timeout"


def test_run_budget_stops_and_skips_rest():
    def fn(item, ctx):
        ctx.llm.complete("x", guard=ctx.guard)
        return Outcome("pass")

    def make():
        return LLMClient(FakeProvider(lambda m: "y" * 1000, 1.0), "m", {"m": Price(0, 100.0)})

    s = Store(":memory:")
    summary = run_track(EchoTrack(fn), items(6), s, concurrency=1, run_budget_eur=0.25,
                        llm_factory=make)
    assert summary.budget_exhausted
    assert summary.counts == {"pass": 2, "guard_stop": 1, "skip": 3}


def test_get_track_registry():
    assert get_track("fake").name == "fake"


def test_options_reach_context():
    got = {}

    def fn(item, ctx):
        got.update(ctx.options)
        return Outcome("pass")

    run_track(EchoTrack(fn), items(1), Store(":memory:"), options={"agent": "oracle"})
    assert got == {"agent": "oracle"}


def test_track_can_report_guard_stop_with_metrics():
    from agenttrust.core.guards import GuardTripped

    def fn(item, ctx):
        try:
            while True:
                ctx.guard.turn("same")
        except GuardTripped as g:
            return Outcome("guard_stop", {"files_changed": 2}, reason=f"aborted:{g.reason}")

    s = Store(":memory:")
    summary = run_track(EchoTrack(fn), items(1), s)
    r = s.results(run_id=summary.run_id)[0]
    assert r.verdict == "guard_stop" and r.reason == "aborted:repeat_action"
    assert r.metrics["files_changed"] == 2 and r.metrics["turns"] == 3
