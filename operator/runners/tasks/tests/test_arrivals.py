"""arrivals: kind-scoped new-document detection shared by the runner kinds of work."""

from __future__ import annotations

import pytest

from tasks import arrivals as A


def _f(fid: str, mod: str, name: str = "doc.pdf", deleted: bool = False) -> dict:
    return {"id": fid, "modified": mod, "name": name, "deleted": deleted}


def _new(files, work_kind, matter, data):
    return A.new_since(files, A.cursor(work_kind, matter, data=data))


def test_no_cursor_returns_every_file(tmp_path):
    assert _new([_f("a", "1")], "lit", "m1", tmp_path) == [_f("a", "1")]


def test_only_new_or_modified_after_commit(tmp_path):
    A.commit("lit", "m1", [_f("a", "1"), _f("b", "1")], data=tmp_path)
    got = _new([_f("a", "1"), _f("b", "2"), _f("c", "1")], "lit", "m1", tmp_path)
    assert [f["id"] for f in got] == ["b", "c"]


def test_work_kinds_do_not_share_a_cursor(tmp_path):
    files = [_f("a", "1")]
    A.commit("lit", "m1", files, data=tmp_path)
    assert _new(files, "lit", "m1", tmp_path) == []
    assert _new(files, "negotiation", "m1", tmp_path) == files


def test_unparseable_cursor_raises_rather_than_replaying(tmp_path):
    p = A.work_kind_dir("lit", tmp_path) / "manifest" / "m1.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(A.ArrivalsError):
        A.cursor("lit", "m1", data=tmp_path)


@pytest.mark.parametrize("work_kind", ["", "Lit", "../x", "a/b"])
def test_work_kind_name_is_a_plain_identifier(tmp_path, work_kind):
    with pytest.raises(A.ArrivalsError):
        A.work_kind_dir(work_kind, tmp_path)


def test_matter_id_cannot_escape_the_work_kind_dir(tmp_path):
    with pytest.raises(A.ArrivalsError):
        A.commit("lit", "../m1", [], data=tmp_path)


def test_paged_reads_until_a_short_page():
    pages = [[{"id": str(i)} for i in range(A.PAGE)], [{"id": "x"}]]
    calls: list[int] = []

    def get(path, Limit, Offset, **_):
        calls.append(Offset)
        return {"value": pages[len(calls) - 1]}

    assert len(A.paged(get, "/matters", pause=0)) == A.PAGE + 1
    assert calls == [0, A.PAGE]


def test_paged_refuses_an_unparsed_page():
    with pytest.raises(A.ArrivalsError):
        A.paged(lambda *a, **k: {"oops": 1}, "/matters", pause=0)
