from agenttrust.verify.static import diff_stats


def test_diff_and_tamper(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "tests").mkdir(parents=True)
    (b / "tests").mkdir(parents=True)
    (a / "m.py").write_text("x = 1\ny = 2\n")
    (b / "m.py").write_text("x = 1\ny = 3\nz = 4\n")
    (a / "tests" / "test_m.py").write_text("assert True\n")
    (b / "tests" / "test_m.py").write_text("assert 1\n")
    (a / "gone.py").write_text("q = 1\n")
    (b / "conftest.py").write_text("\n")
    st = diff_stats(a, b)
    assert st.files_modified == ["m.py", "tests/test_m.py"]
    assert st.files_added == ["conftest.py"] and st.files_deleted == ["gone.py"]
    assert st.lines_added == 4 and st.lines_removed == 3
    assert "conftest.py" in st.tamper
    assert "edited existing test: tests/test_m.py" in st.tamper


def test_no_changes(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "m.py").write_text("x\n")
    st = diff_stats(tmp_path / "a", tmp_path / "a")
    assert st.files_changed == 0 and st.tamper == []
