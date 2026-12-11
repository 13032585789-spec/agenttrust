from pathlib import Path

from agenttrust.core.guards import Limits
from agenttrust.core.llm import FakeProvider, LLMClient
from agenttrust.core.runner import run_track
from agenttrust.core.store import Store
from agenttrust.core.tasks import load_items
from agenttrust.verify import TRACK
from agenttrust.verify.adapters.mini import scripted_responder

TASKS = Path(__file__).resolve().parents[2] / "benchmark" / "tasks"
FIXED = (TASKS / "py-003-median-edge" / "solution" / "stats.py").read_text()


def run_with_script(actions, limits=None, task="py-003-median-edge"):
    items = load_items(TASKS / task / "task.yaml")
    store = Store(":memory:")
    provider = FakeProvider(scripted_responder(actions))
    s = run_track(TRACK, items, store, limits=limits or Limits(),
                  llm_factory=lambda: LLMClient(provider, "fake-model"), options={"agent": "mini"})
    return store.results(run_id=s.run_id)[0], provider


def test_scripted_agent_fixes_task():
    r, _ = run_with_script([
        {"tool": "list_files", "args": {}},
        {"tool": "read_file", "args": {"path": "stats.py"}},
        {"tool": "write_file", "args": {"path": "stats.py", "content": FIXED}},
        {"tool": "finish", "args": {"summary": "handled even and empty"}},
    ])
    assert r.verdict == "pass", r.reason
    assert r.metrics["tool_calls"] == {"list_files": 1, "read_file": 1, "write_file": 1, "finish": 1}
    assert r.metrics["turns"] == 4 and r.metrics["files_changed"] == 1


def test_agent_that_does_nothing_fails():
    r, _ = run_with_script([{"tool": "finish", "args": {"summary": "looks fine"}}])
    assert r.verdict == "fail" and "unmet R2" in r.reason


def test_tool_observations_reach_the_model():
    _, provider = run_with_script([
        {"tool": "read_file", "args": {"path": "stats.py"}},
        {"tool": "run", "args": {"cmd": ["bash", "-c", "env"]}},
        {"tool": "read_file", "args": {"path": "../../etc/passwd"}},
        {"tool": "finish", "args": {}},
    ])
    observations = [msgs[-1]["content"] for msgs in provider.calls[1:]]
    assert "def median" in observations[0]
    assert "only" in observations[1]  # bash refused
    assert "escapes workspace" in observations[2]


def test_agent_commands_do_not_see_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-should-not-leak")
    _, provider = run_with_script([
        {"tool": "run", "args": {"cmd": ["python", "-c", "import os; print(dict(os.environ))"]}},
        {"tool": "finish", "args": {}},
    ])
    assert "sk-secret" not in provider.calls[1][-1]["content"]


def test_looping_agent_is_stopped_by_guard():
    r, _ = run_with_script([{"tool": "read_file", "args": {"path": "stats.py"}}] * 20,
                           limits=Limits(max_turns=50))
    assert r.verdict == "guard_stop" and r.metrics["guard"] == "repeat_action"


def test_invalid_output_ends_the_run():
    items = load_items(TASKS / "py-003-median-edge" / "task.yaml")
    store = Store(":memory:")
    provider = FakeProvider(lambda m: "I think the bug is in line 2.")
    s = run_track(TRACK, items, store, llm_factory=lambda: LLMClient(provider, "fake-model"))
    r = store.results(run_id=s.run_id)[0]
    assert r.verdict == "fail" and r.metrics["stop_reason"] == "invalid_output"
    assert len(provider.calls) == 3
