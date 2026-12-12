"""M2: runaway agents are stopped within budget, with a reason and partial metrics."""

from pathlib import Path

from agenttrust.core.guards import Limits
from agenttrust.core.llm import FakeProvider, LLMClient, Price
from agenttrust.core.runner import run_track
from agenttrust.core.store import Store
from agenttrust.core.tasks import load_items
from agenttrust.verify import TRACK
from agenttrust.verify.adapters.mini import scripted_responder

TASK = Path(__file__).resolve().parents[2] / "benchmark" / "tasks" / "py-003-median-edge" / "task.yaml"
WRONG = ["def median(v):\n    return sorted(v)[0]\n", "def median(v):\n    return sorted(v)[-1]\n",
         "def median(v):\n    return 0\n", "def median(v):\n    return sum(v)\n"]


def run(actions, limits=None, prices=None):
    store = Store(":memory:")
    provider = FakeProvider(scripted_responder(actions))
    s = run_track(TRACK, load_items(TASK), store, limits=limits or Limits(),
                  llm_factory=lambda: LLMClient(provider, "m", prices or {}))
    return store.results(run_id=s.run_id)[0], s


def test_agent_that_keeps_failing_is_aborted_with_partial_metrics():
    actions = []
    for i in range(20):  # new wrong attempt every time, so no exact repeats
        code = WRONG[i % 4] + f"# try {i}\n"
        actions += [{"tool": "write_file", "args": {"path": "stats.py", "content": code}},
                    {"tool": "run", "args": {"cmd": ["python", "-c", f"print({i})"]}}]
    r, _ = run(actions)  # task.yaml sets max_turns: 25
    assert r.verdict == "guard_stop"
    assert r.reason.startswith("aborted:max_turns")
    m = r.metrics
    assert m["guard"] == "max_turns" and m["stop_reason"] == "aborted:max_turns"
    assert m["tool_calls"]["write_file"] == 13 and m["files_changed"] == 1
    assert m["tests_at_abort"].endswith("/4") and m["turns"] == 26


def test_cycle_longer_than_the_repeat_window_is_caught_by_state_check():
    cycle = [{"tool": "read_file", "args": {"path": "stats.py"}},
             {"tool": "write_file", "args": {"path": "stats.py", "content": WRONG[0]}},
             {"tool": "write_file", "args": {"path": "stats.py", "content": WRONG[1]}}]
    r, _ = run(cycle * 10, limits=Limits(max_turns=50, repeat_window=6, repeat_threshold=3))
    assert r.verdict == "guard_stop" and r.metrics["guard"] == "repeat_action"
    assert "no change to the workspace" in r.reason
    assert r.metrics["turns"] <= 9


def test_budget_abort_records_cost():
    actions = [{"tool": "read_file", "args": {"path": "stats.py"}, "pad": "x" * 2000}] * 1 + \
              [{"tool": "run", "args": {"cmd": ["python", "-c", f"print({i})"]}} for i in range(30)]
    prices = {"m": Price(input_per_mtok=100.0, output_per_mtok=100.0)}  # high, to hit the cap fast
    r, s = run(actions, limits=Limits(max_turns=100), prices=prices)
    assert r.verdict == "guard_stop" and r.metrics["guard"] == "budget"
    assert 0.3 < r.cost < 0.45 and r.metrics["cost_eur"] == round(r.cost, 6)
    assert not s.budget_exhausted  # item cap, not the run cap


def test_summary_lists_abort_reasons():
    r, _ = run([{"tool": "read_file", "args": {"path": "stats.py"}}] * 5)
    assert TRACK.summarize([r])["aborted"] == "repeat_action 1"
