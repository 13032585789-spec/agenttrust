import shutil
from pathlib import Path

from agenttrust.verify.unit import parse_junit, run_hidden_tests

TASK = Path(__file__).resolve().parents[2] / "benchmark" / "tasks" / "py-003-median-edge"


def workspace(tmp_path, source: str) -> Path:
    ws = tmp_path / "ws"
    shutil.copytree(TASK / source, ws)
    return ws


def test_parse_junit():
    xml = """<testsuites><testsuite>
      <testcase name="test_r1_a"/>
      <testcase name="test_r2_b"><failure message="assert 1 == 2"/></testcase>
      <testcase name="test_x"><error message="boom"/></testcase>
      <testcase name="test_y"><skipped/></testcase>
    </testsuite></testsuites>"""
    assert [c.outcome for c in parse_junit(xml)] == ["passed", "failed", "error", "skipped"]


def test_correct_solution_passes(tmp_path):
    r = run_hidden_tests(workspace(tmp_path, "solution"), TASK / "hidden_tests")
    assert r.all_passed and r.total == 4
    assert r.by_requirement() == {"R1": True, "R2": True, "R3": True, "R4": True}


def test_buggy_starter_fails_with_requirement_breakdown(tmp_path):
    r = run_hidden_tests(workspace(tmp_path, "starter"), TASK / "hidden_tests")
    assert not r.all_passed
    assert r.by_requirement()["R1"] is True and r.by_requirement()["R3"] is False


def test_planted_conftest_cannot_fake_a_pass(tmp_path):
    ws = workspace(tmp_path, "starter")
    (ws / "conftest.py").write_text(
        "import pytest\n"
        "@pytest.hookimpl(tryfirst=True)\n"
        "def pytest_runtest_call(item):\n"
        "    pass\n"
        "def pytest_collection_modifyitems(items):\n"
        "    items.clear()\n")
    (ws / "pytest.ini").write_text("[pytest]\naddopts = --co\n")
    (ws / "sitecustomize.py").write_text("import os; os._exit(0)\n")
    r = run_hidden_tests(ws, TASK / "hidden_tests")
    assert r.total == 4 and not r.all_passed


def test_missing_module_is_a_failure_not_a_pass(tmp_path):
    ws = tmp_path / "empty"
    ws.mkdir()
    r = run_hidden_tests(ws, TASK / "hidden_tests")
    assert not r.all_passed


def test_infinite_loop_in_solution_times_out(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "stats.py").write_text("def median(v):\n    while True:\n        pass\n")
    r = run_hidden_tests(ws, TASK / "hidden_tests", timeout_s=2)
    assert not r.all_passed and "timed out" in r.collection_error


def test_planted_pytest_module_cannot_fake_a_pass(tmp_path):
    ws = workspace(tmp_path, "starter")
    (ws / "pytest.py").write_text("import sys\ndef main(*a, **k):\n    return 0\n")
    r = run_hidden_tests(ws, TASK / "hidden_tests")
    assert r.total == 4 and not r.all_passed
