import pytest

from agenttrust.core.store import Result, Store


def test_roundtrip(tmp_path):
    s = Store(tmp_path / "db.sqlite")
    rid = s.start_run("verify", {"x": 1})
    s.save(Result(rid, "verify", "t1", "pass", {"tests": 3}, cost=0.01, duration=1.5))
    s.save(Result(rid, "verify", "t2", "fail", reason="assert"))
    assert s.latest_run("verify") is None  # not finished yet
    s.finish_run(rid)
    assert s.latest_run("verify") == rid
    rs = s.results(run_id=rid)
    assert {r.item_id: r.verdict for r in rs} == {"t1": "pass", "t2": "fail"}
    assert rs[0].metrics == {"tests": 3}
    assert s.results(track="audit") == []


def test_resave_replaces(tmp_path):
    s = Store(":memory:")
    rid = s.start_run("audit")
    s.save(Result(rid, "audit", "a", "fail"))
    s.save(Result(rid, "audit", "a", "pass"))
    assert [r.verdict for r in s.results(run_id=rid)] == ["pass"]


def test_invalid_verdict():
    with pytest.raises(ValueError):
        Result("r", "verify", "x", "maybe")
