from agenttrust.core.cli import main
from agenttrust.core.report import generic_summary, render
from agenttrust.core.store import Result, Store


def test_generic_summary():
    rs = [Result("r", "verify", "a", "pass", cost=0.1), Result("r", "verify", "b", "fail",
          reason="AssertionError: x"), Result("r", "verify", "c", "guard_stop", reason="timeout")]
    s = generic_summary(rs)
    assert s["items"] == 3 and s["pass_rate"] == "50.0%"
    assert dict(s["failure_reasons"]) == {"AssertionError": 1, "timeout": 1}


def test_render_multi_track_escapes_html(tmp_path):
    st = Store(tmp_path / "db")
    ids = {}
    for track in ("verify", "audit"):
        rid = st.start_run(track)
        st.save(Result(rid, track, f"{track}-1", "pass", {"note": "<script>x</script>"}))
        st.finish_run(rid)
        ids[track] = rid
    out = render(st, ids, tmp_path / "r.html")
    page = out.read_text()
    assert "Track: verify" in page and "Track: audit" in page
    assert "<script>x</script>" not in page


def test_cli_fake_end_to_end(tmp_path, monkeypatch, capsys):
    """Phase 0 acceptance #2: fake track, run -> store -> HTML report."""
    monkeypatch.chdir(tmp_path)
    db = str(tmp_path / "at.db")
    import pathlib
    items = pathlib.Path(__file__).resolve().parents[2] / "benchmark" / "demo"
    assert main(["--db", db, "run", "--track", "fake", "--items", str(items)]) == 0
    assert main(["--db", db, "report", "--out", str(tmp_path / "rep.html")]) == 0
    page = (tmp_path / "rep.html").read_text()
    for item in ("demo-answer-ok", "demo-loop", "demo-crash", "demo-shell"):
        assert item in page
    rs = {r.item_id: r.verdict for r in Store(db).results(track="fake")}
    assert rs == {"demo-answer-ok": "pass", "demo-answer-wrong": "fail",
                  "demo-loop": "guard_stop", "demo-crash": "error", "demo-shell": "pass"}


def test_cli_run_all_skips_unimplemented_tracks(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["--db", "x.db", "run", "--all"]) == 0
    assert "[skip]" in capsys.readouterr().out


def test_cli_report_without_runs(tmp_path):
    assert main(["--db", str(tmp_path / "e.db"), "report"]) == 1
