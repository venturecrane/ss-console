"""A firm's own internal and privileged papers, from its ``records-firm.yaml``.

The records lane never sends an internal paper (``rank.internal``). Until
2026-12-03 the list was one hard-coded set of words, one firm's naming habits,
matched against file names only. Now a firm's ``records-firm.yaml`` may ADD
words a file's name carries (``internal_name_words``) and whole folder names
(``internal_folder_names``); the shared default stays, and no key removes one
of its words. Every value here is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs.records import firm as firm_mod, rank
from jobs.records.outcome import RecordsHold

CAPS = {"per_job_cap_usd": 5.0, "monthly_budget_usd": 100.0, "usd_per_page": 0.01}

#: The shared default, as it stood when the firm keys were added. Changing it
#: is a change to what every firm (A&P today) gets, never a side effect.
DEFAULT_PATTERN = (
    r"\b(?:attorney[\s_-]+notes?|notes?\s+re(?=[\s.:,;)]|$)|privileged|work[\s_-]+product"
    r"|internal(?![\s_-]+med)|smd|memo[\s_-]+to[\s_-]+file|drafts?)\b"
)
DEFAULT_INTERNAL = [
    "Attorney notes re Banner.pdf",
    "attorney_note Banner.pdf",
    "Notes re: Banner MRI.pdf",
    "PRIVILEGED Banner.pdf",
    "Work-Product Banner.pdf",
    "Internal review Banner.pdf",
    "SMD summary Banner.pdf",
    "Memo to file Banner.pdf",
    "Banner draft.pdf",
]
DEFAULT_NOT_INTERNAL = [
    "Banner records.pdf",
    "Notes Re-Evaluation Banner.pdf",
    "Internal Med Banner.pdf",
    "Banner case memo.pdf",
]


def _rec(asked: str) -> dict[str, Any]:
    return {"asked": asked, "hints": {"dates": [], "provider": "", "pages": ""}, "for_another_person": False, "n": 1}


def _firm(tmp_path: Path, **extra: Any) -> firm_mod.RecordsFirm:
    (tmp_path / firm_mod.CONFIG_NAME).write_text(yaml.safe_dump({**CAPS, **extra}), encoding="utf-8")
    return firm_mod.load(tmp_path)


def _row(fid: str, name: str, folder: str = "") -> dict[str, Any]:
    return {"id": fid, "name": name, "fileExtension": "pdf", "folderId": folder, "sizeBytes": 10}


def test_the_default_list_is_unchanged() -> None:
    """MUTATION: add, drop or loosen a default word or carve-out and this fails."""
    assert rank._INTERNAL.pattern == DEFAULT_PATTERN
    rec = _rec("the Banner records")
    assert [n for n in DEFAULT_INTERNAL if not rank.internal(n, rec)] == []
    assert [n for n in DEFAULT_NOT_INTERNAL if rank.internal(n, rec)] == []


def test_a_firm_with_no_keys_gets_exactly_the_default(tmp_path: Path) -> None:
    firm = _firm(tmp_path)
    assert firm.internal_marks() == rank.NO_MARKS
    rec = _rec("the Banner records")
    for name in DEFAULT_INTERNAL + DEFAULT_NOT_INTERNAL:
        assert rank.internal(name, rec, firm.internal_marks()) == rank.internal(name, rec), name


def test_a_firm_word_excludes_a_file(tmp_path: Path) -> None:
    """FALSIFIER: "Banner case memo.pdf" is a candidate on the default alone;
    the firm's word makes it internal, in any case and with "_" or "-"."""
    marks = _firm(tmp_path, internal_name_words=["Case Memo", "partner eyes only"]).internal_marks()
    rec = _rec("the Banner records")
    rows = [_row("f1", "Banner case memo.pdf"), _row("f2", "Banner records.pdf"), _row("f3", "Banner CASE_memo.pdf")]
    assert {fid for fid, _ in rank.rank(rows, rec)} == {"f1", "f2", "f3"}
    assert [fid for fid, _ in rank.rank(rows, rec, marks=marks)] == ["f2"]
    assert rank.internal("Banner partner eyes only.pdf", rec, marks)
    # A word inside another word is not the word: "casememo" stays.
    assert not rank.internal("Banner casememo.pdf", rec, marks)
    # A request that asks with the firm's word gets the file, as with the default's words.
    assert not rank.internal("Banner case memo.pdf", _rec("the Banner case memo"), marks)


def test_a_firm_word_reaches_every_caller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The firm's words reach the named-file path, the email path and the
    document-name order, through ``run.firm``."""
    from smokeball_connector import matter_files as mf

    from jobs.records import candidates, emails, named, search

    firm = _firm(tmp_path, internal_name_words=["case memo"])
    # The one PDF of the folder the request names goes whole, unless it is internal.
    rows = [_row("f1", "Banner case memo.pdf", "d1")]
    monkeypatch.setattr(mf, "_all_files", lambda _c, _m: (rows, True))
    monkeypatch.setattr(mf, "_folder_paths", lambda _c, _m: {"d1": "Medical/Banner"})
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))

    class Run:
        client = object()

        def __init__(self, f: Any) -> None:
            self.firm = f

        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            files[fid] = {"size": 10}
            return True

    assert named.named_file(Run(None), "m1", _rec("the Banner file"), {}) == "f1"
    assert named.named_file(Run(firm), "m1", _rec("the Banner file"), {}) is None
    assert rank.names_the_document(_rec("the Banner"), "Banner case memo.pdf")
    assert not rank.names_the_document(_rec("the Banner"), "Banner case memo.pdf", firm.internal_marks())
    files = {"f1": {"name": "Banner case memo.pdf"}}
    assert search.named_for(_rec("the Banner"), ["f1"], files) == {"f1": 2}
    assert search.named_for(_rec("the Banner"), ["f1"], files, firm.internal_marks()) == {}

    mails = {"e1": {"subject": "Banner bills case memo", "body": "Banner bills attached"}}
    msgs = [{"id": "e1", "name": "Banner bills.msg", "fileExtension": "msg"}]
    monkeypatch.setattr(candidates, "email_raw", lambda _run, _mid, fid: fid)
    monkeypatch.setattr(emails, "read", lambda fid: mails[fid])
    assert [f for f, _ in candidates.email_hits(Run(None), "m1", msgs, _rec("the Banner bills"))] == ["e1"]
    assert candidates.email_hits(Run(firm), "m1", msgs, _rec("the Banner bills")) == []


def test_a_firm_folder_excludes_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: "Banner records.pdf" in "Medical/Attorney Work" is sent on
    the default alone; the firm's folder name, whole and in any case, at any
    depth of the path, makes it internal."""
    from smokeball_connector import matter_files as mf

    from jobs.records import candidates, named

    firm = _firm(tmp_path, internal_folder_names=["attorney work"])
    marks = firm.internal_marks()
    rec = _rec("the Banner records")
    assert rank.internal("Banner records.pdf", rec, marks, "Medical/Attorney Work")
    assert rank.internal("Banner records.pdf", rec, marks, "ATTORNEY WORK/Medical")
    assert not rank.internal("Banner records.pdf", rec, marks, "Medical/Attorney Work Product Index")
    assert not rank.internal("Banner records.pdf", rec, marks, "Medical")
    assert not rank.internal("Banner records.pdf", rec, rank.NO_MARKS, "Medical/Attorney Work")
    # A request that names the folder gets its file, as with the default's words.
    assert not rank.internal(
        "Banner records.pdf", _rec("Banner records from the Attorney Work folder"), marks, "Attorney Work"
    )

    rows = [_row("f1", "Banner records.pdf", "d1"), _row("f2", "Banner bills.pdf", "d2")]
    monkeypatch.setattr(mf, "_all_files", lambda _c, _m: (rows, True))
    monkeypatch.setattr(mf, "_folder_paths", lambda _c, _m: {"d1": "Medical/Attorney Work", "d2": "Medical"})
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))

    class Run:
        client = object()

        def __init__(self, f: Any) -> None:
            self.firm = f

        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            files[fid] = {"size": 10}
            return True

    assert named.named_file(Run(None), "m1", rec, {}) == "f1"
    assert named.named_file(Run(firm), "m1", rec, {}) is None
    where = candidates.folder_paths(Run(firm), "m1", rows)
    assert where == {"f1": "Medical/Attorney Work", "f2": "Medical"}
    got = rank.rank(rows, _rec("Banner"), marks=marks, folder_of=lambda r: where.get(str(r["id"]), ""))
    assert [fid for fid, _ in got] == ["f2"]
    # No firm folders: the folders are never read for this.
    assert candidates.folder_paths(Run(None), "m1", rows) == {}


def test_the_candidate_search_drops_a_file_in_a_firm_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the page finder's candidates (``candidates.ranked``) read each
    file's folder when the firm names internal folders, and drop the file in one."""
    from smokeball_connector import matter_files as mf

    from jobs.records import candidates, free as free_mod, search

    firm = _firm(tmp_path, internal_folder_names=["Attorney Work"])
    rows = [_row("f1", "Banner records.pdf", "d1"), _row("f2", "Banner records 2.pdf", "d2")]
    monkeypatch.setattr(mf, "_all_files", lambda _c, _m: (rows, True))
    monkeypatch.setattr(mf, "_folder_paths", lambda _c, _m: {"d1": "Medical/Attorney Work", "d2": "Medical"})
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))
    monkeypatch.setattr(search, "unread", lambda _meta: 1)
    monkeypatch.setattr(search, "read_none", lambda _meta: True)
    monkeypatch.setattr(free_mod, "extras", lambda *_a: [])

    class Run:
        client = object()

        def __init__(self, f: Any) -> None:
            self.firm = f

        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            files[fid] = {"size": 10, "page_count": 1, "name": fid}
            return True

    rec = _rec("the Banner records")
    assert sorted(fid for fid, _ in candidates.ranked(Run(None), "m1", rec, {})) == ["f1", "f2"]
    assert [fid for fid, _ in candidates.ranked(Run(firm), "m1", rec, {})] == ["f2"]


def test_unreadable_folders_hold_when_the_firm_names_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Could not look is never "not in an internal folder"."""
    from smokeball_connector import matter_files as mf

    from jobs.records import candidates, named

    firm = _firm(tmp_path, internal_folder_names=["attorney work"])
    rows = [_row("f1", "Banner records.pdf", "d1")]
    monkeypatch.setattr(mf, "_all_files", lambda _c, _m: (rows, True))

    def boom(_c: Any, _m: Any) -> dict[str, str]:
        raise OSError("folders unreadable")

    monkeypatch.setattr(mf, "_folder_paths", boom)

    class Run:
        client = object()
        firm: Any = None

        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            files[fid] = {"size": 10}
            return True

    assert named.named_file(Run(), "m1", _rec("the Banner records"), {}) == "f1"
    with_firm = Run()
    with_firm.firm = firm
    with pytest.raises(RecordsHold, match="folders could not be listed"):
        named.named_file(with_firm, "m1", _rec("the Banner records"), {})
    with pytest.raises(RecordsHold, match="folders could not be listed"):
        candidates.folder_paths(with_firm, "m1", rows)


def test_a_firm_config_cannot_drop_a_default_word(tmp_path: Path) -> None:
    """Firm words ADD: a firm listing its own words (even a default word)
    still gets every default word, and no key can remove one."""
    marks = _firm(tmp_path, internal_name_words=["case memo", "draft"], internal_folder_names=["x"]).internal_marks()
    rec = _rec("the Banner records")
    assert [n for n in DEFAULT_INTERNAL if not rank.internal(n, rec, marks)] == []
    for key in ("internal_name_words_remove", "exclude_default_words", "default_internal", "internal"):
        assert f"{key}: unknown key (closed key set)" in firm_mod.validate({**CAPS, key: ["privileged"]})


@pytest.mark.parametrize(
    "key,value,problem",
    [
        ("internal_name_words", "case memo", "internal_name_words: expected a list of 1 to 100 strings"),
        ("internal_name_words", [], "internal_name_words: expected a list of 1 to 100 strings"),
        ("internal_name_words", ["x"] * 101, "internal_name_words: expected a list of 1 to 100 strings"),
        ("internal_name_words", [7], "internal_name_words[0]: expected a string with a letter or digit"),
        ("internal_name_words", ["--"], "internal_name_words[0]: expected a string with a letter or digit"),
        ("internal_name_words", ["a" * 81], "internal_name_words[0]: expected a string with a letter or digit"),
        ("internal_name_words", ["Case memo", "case memo"], "internal_name_words: an entry is listed twice"),
        ("internal_folder_names", {"a": 1}, "internal_folder_names: expected a list of 1 to 100 strings"),
        ("internal_folder_names", ["Medical/Attorney Work"], "internal_folder_names[0]: a folder name, not a path"),
        ("internal_folder_names", [None], "internal_folder_names[0]: expected a string with a letter or digit"),
    ],
)
def test_a_malformed_key_is_refused(tmp_path: Path, key: str, value: Any, problem: str) -> None:
    problems = firm_mod.validate({**CAPS, key: value})
    assert any(p.startswith(problem) for p in problems), problems
    (tmp_path / firm_mod.CONFIG_NAME).write_text(yaml.safe_dump({**CAPS, key: value}), encoding="utf-8")
    with pytest.raises(firm_mod.RecordsConfigError):
        firm_mod.load(tmp_path)


def test_well_formed_keys_load(tmp_path: Path) -> None:
    firm = _firm(tmp_path, internal_name_words=["case memo"], internal_folder_names=["Attorney Work"])
    assert firm.internal_marks() == rank.Marks(words=("case memo",), folders=("Attorney Work",))
    assert firm_mod.validate({**CAPS, "internal_name_words": ["case memo"]}) == []
