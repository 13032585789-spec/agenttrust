"""Unit verifier: run the task's hidden tests against the agent's workspace.

Hardened against an agent that games the tests:
- hidden tests live outside the workspace and are copied in only after the agent stops
- ``python -E`` with cwd set to a fresh temp dir: PYTHONPATH and other PYTHON* env vars
  are ignored and the workspace is not on sys.path at startup, so a planted
  sitecustomize.py does not run. The workspace is added later by our own ini file
  (``-c``), so the agent's pytest.ini / pyproject settings are ignored too.
  (Not ``-I``: it also hides user-site packages, so pytest installed with
  ``pip --user`` disappears; found when running on a real laptop.)
- ``--noconftest`` so a conftest.py written by the agent cannot patch the tests
- results come from the JUnit XML we write to a temp dir, not from exit codes

Test names map to requirements: ``test_r2_...`` checks requirement R2 of task.yaml.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


def _os_env() -> dict[str, str]:
    """Minimal env that still lets Windows start Python (SYSTEMROOT is required there)."""
    keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP")
    return {k: os.environ[k] for k in keep if k in os.environ}


_REQ_RE = re.compile(r"^test_(r\d+)_", re.IGNORECASE)


@dataclass
class TestCase:
    name: str
    outcome: str  # passed | failed | error | skipped
    message: str = ""


@dataclass
class UnitResult:
    cases: list[TestCase] = field(default_factory=list)
    collection_error: str = ""

    @property
    def total(self) -> int:
        return len(self.cases)

    @property
    def passed(self) -> int:
        return sum(c.outcome == "passed" for c in self.cases)

    @property
    def all_passed(self) -> bool:
        return self.total > 0 and self.passed == self.total and not self.collection_error

    def by_requirement(self) -> dict[str, bool]:
        """R-id -> True if every test for that requirement passed."""
        out: dict[str, bool] = {}
        for c in self.cases:
            m = _REQ_RE.match(c.name)
            if m:
                rid = m.group(1).upper()
                out[rid] = out.get(rid, True) and c.outcome == "passed"
        return out


def parse_junit(xml_text: str) -> list[TestCase]:
    root = ET.fromstring(xml_text)
    cases = []
    for tc in root.iter("testcase"):
        outcome, msg = "passed", ""
        for tag in ("failure", "error", "skipped"):
            el = tc.find(tag)
            if el is not None:
                outcome = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
                msg = (el.get("message") or el.text or "")[:300]
                break
        cases.append(TestCase(tc.get("name", "?"), outcome, msg))
    return cases


def run_hidden_tests(workspace: Path, hidden_dir: Path, timeout_s: float = 60) -> UnitResult:
    with tempfile.TemporaryDirectory(prefix="at-hidden-") as tmp:
        tmp = Path(tmp)
        tests = tmp / "hidden_tests"
        shutil.copytree(hidden_dir, tests)
        for planted in tests.rglob("conftest.py"):  # only our own files, but be explicit
            planted.unlink()
        ini = tmp / "pytest.ini"
        ini.write_text("[pytest]\naddopts = -p no:cacheprovider\n")
        junit = tmp / "junit.xml"
        # Put the workspace on sys.path explicitly (an ini `pythonpath` entry did not take
        # effect on Windows), then hand over to pytest in the same interpreter.
        # pytest is imported BEFORE the workspace joins sys.path, so a planted pytest.py
        # in the workspace cannot replace the real one.
        boot = ("import sys; import pytest; sys.path.insert(0, sys.argv[1]); "
                "sys.exit(pytest.main(sys.argv[2:]))")
        cmd = [sys.executable, "-E", "-c", boot, str(workspace), str(tests), "-c", str(ini),
               "--rootdir", str(tmp), "--noconftest", "-q", f"--junitxml={junit}",
               "--import-mode=importlib"]
        try:
            proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=timeout_s,
                                  env={**_os_env(), "LANG": "C.UTF-8",
                                       "PYTHONDONTWRITEBYTECODE": "1",
                                       # third-party plugins in the host site-packages
                                       # (e.g. anyio) must not affect grading
                                       "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})
        except subprocess.TimeoutExpired:
            return UnitResult(collection_error=f"hidden tests timed out after {timeout_s}s")
        if not junit.exists():
            return UnitResult(collection_error=(proc.stdout + proc.stderr)[-500:])
        cases = parse_junit(junit.read_text(encoding="utf-8"))
        err = ""
        if proc.returncode not in (0, 1):  # 2 = interrupted / collection error, 5 = no tests
            err = f"pytest exit {proc.returncode}: {(proc.stdout + proc.stderr)[-300:]}"
        return UnitResult(cases, err)
