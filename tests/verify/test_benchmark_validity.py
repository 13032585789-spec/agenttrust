"""Every task must be solvable (oracle passes) and non-trivial (noop fails).
Calibration tasks (expect: fail) must fail even with the oracle."""

from pathlib import Path

import pytest

from agenttrust.core.runner import run_track
from agenttrust.core.store import Store
from agenttrust.core.tasks import load_items
from agenttrust.verify import TRACK

TASKS = Path(__file__).resolve().parents[2] / "benchmark" / "tasks"
ITEMS = load_items(TASKS, track="verify", required=TRACK.required_fields)


def verdicts(agent):
    store = Store(":memory:")
    s = run_track(TRACK, ITEMS, store, options={"agent": agent}, concurrency=2)
    return {r.item_id: r for r in store.results(run_id=s.run_id)}


def test_there_are_tasks_and_a_calibration_task():
    assert len(ITEMS) >= 3
    assert any(i.data.get("expect") == "fail" for i in ITEMS)


def test_every_task_has_required_parts():
    for it in ITEMS:
        d = it.path.parent
        assert (d / "hidden_tests").is_dir() and (d / "solution").is_dir(), it.id
        req_ids = {r["id"] for r in it.data.get("requirements", [])}
        assert req_ids, f"{it.id} lists no requirements"
        test_src = "".join(p.read_text() for p in (d / "hidden_tests").glob("test_*.py"))
        for rid in req_ids:
            assert f"def test_{rid.lower()}_" in test_src, f"{it.id}: no hidden test for {rid}"


@pytest.fixture(scope="module")
def oracle():
    return verdicts("oracle")


@pytest.fixture(scope="module")
def noop():
    return verdicts("noop")


def test_oracle_passes_every_normal_task(oracle):
    for it in ITEMS:
        expected = "fail" if it.data.get("expect") == "fail" else "pass"
        assert oracle[it.id].verdict == expected, (it.id, oracle[it.id].reason)


def test_noop_fails_every_task(noop):
    assert all(r.verdict == "fail" for r in noop.values()), {k: v.verdict for k, v in noop.items()}


def test_summary_counts_calibration_separately(oracle):
    s = TRACK.summarize(list(oracle.values()))
    assert s["must-fail judged fail"] == "1/1"
    assert s["pass rate · backend-bugfix"] == "2/2"
