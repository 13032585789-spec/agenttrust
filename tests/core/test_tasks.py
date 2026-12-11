import pytest

from agenttrust.core.tasks import TaskSchemaError, load_items


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_load_list_and_extra_fields(tmp_path):
    p = write(tmp_path, "a.yaml", """
- id: t1
  track: verify
  prompt: fix the bug
  budget: {timeout_s: 30}
- id: t2
  track: audit
""")
    items = load_items(p)
    assert [i.id for i in items] == ["t1", "t2"]
    assert items[0].data == {"prompt": "fix the bug"}
    assert items[0].budget == {"timeout_s": 30}


def test_track_filter_and_directory(tmp_path):
    write(tmp_path, "a.yaml", "id: a\ntrack: verify\n")
    write(tmp_path, "b.yml", "id: b\ntrack: audit\n")
    assert [i.id for i in load_items(tmp_path, track="audit")] == ["b"]


@pytest.mark.parametrize("text,msg", [
    ("track: verify\n", "missing required field 'id'"),
    ("id: Bad Id\ntrack: verify\n", "must be lowercase"),
    ("id: a\ntrack: nope\n", "track must be one of"),
    ("id: a\ntrack: verify\nbudget: {cpu: 1}\n", "unknown budget keys"),
    ("id: a\ntrack: verify\nbudget: {timeout_s: -1}\n", "positive number"),
    ("id: a\ntrack: verify\ntags: x\n", "must be list"),
    ("- 1\n", "must be a mapping"),
    ("id: [\n", "invalid YAML"),
])
def test_schema_errors(tmp_path, text, msg):
    p = write(tmp_path, "x.yaml", text)
    with pytest.raises(TaskSchemaError, match=msg):
        load_items(p)


def test_required_fields_per_track(tmp_path):
    p = write(tmp_path, "x.yaml", "id: a\ntrack: verify\n")
    with pytest.raises(TaskSchemaError, match="'repo'"):
        load_items(p, required={"repo": str})


def test_duplicate_ids(tmp_path):
    write(tmp_path, "a.yaml", "id: same\ntrack: verify\n")
    write(tmp_path, "b.yaml", "id: same\ntrack: verify\n")
    with pytest.raises(TaskSchemaError, match="duplicate id"):
        load_items(tmp_path)


def test_missing_path(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_items(tmp_path / "nope.yaml")


def test_item_remembers_its_file(tmp_path):
    p = write(tmp_path, "task.yaml", "id: a\ntrack: verify\n")
    assert load_items(p)[0].path == p.resolve()
