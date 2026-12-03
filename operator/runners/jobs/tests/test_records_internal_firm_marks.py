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


#: The matter's folder listing as Smokeball returns it: ONE unnamed root
#: (which has an id: a file at the top of the matter sits in it), named
#: folders below. d1 is Medical/Attorney Work, d2 is Medical.
TREE = {
    "value": [
        {
            "id": "root",
            "folders": [{"id": "d2", "name": "Medical", "folders": [{"id": "d1", "name": "Attorney Work"}]}],
        }
    ]
}


class FolderClient:
    """A client whose only answer is the folder listing (``boom``: it raises)."""

    def __init__(self, tree: Any = None, boom: bool = False) -> None:
        self.tree, self.boom = TREE if tree is None else tree, boom

    def get(self, path: str, **_params: Any) -> Any:
        if self.boom:
            raise OSError("folders unreadable")
        assert path.endswith("/documents/folders"), path
        return self.tree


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
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))

    class Run:
        client = FolderClient()

        def __init__(self, f: Any) -> None:
            self.firm = f

        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            files[fid] = {"size": 10}
            return True

    assert named.named_file(Run(None), "m1", rec, {}) == "f1"
    assert named.named_file(Run(firm), "m1", rec, {}) is None
    where = candidates.folder_paths(Run(firm), "m1", rows)
    assert where == {"f1": "Medical/Attorney Work", "f2": "Medical"}
    got = rank.rank(rows, _rec("Banner"), marks=marks, folder_of=lambda r: where.get(str(r["id"])) or "")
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
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))
    monkeypatch.setattr(search, "unread", lambda _meta: 1)
    monkeypatch.setattr(search, "read_none", lambda _meta: True)
    monkeypatch.setattr(free_mod, "extras", lambda *_a: [])

    class Run:
        client = FolderClient()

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

    class Run:
        client = FolderClient(boom=True)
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


@pytest.mark.parametrize(
    "word,names",
    [
        ("Attorney's Eyes Only", ["Banner Attorney's Eyes Only.pdf", "Banner attorneys eyes only.pdf"]),
        ("Q&A Review", ["Banner Q&A Review.pdf", "Banner q_a-review.pdf"]),
        ("Privilégié", ["Banner Privilégié.pdf", "Banner PRIVILEGIE.pdf"]),
        ("Privilegie", ["Banner Privilégié.pdf"]),
        ("case.memo", ["Banner case.memo.pdf", "Banner case memo.pdf", "Banner_case-memo.pdf"]),
    ],
)
def test_a_firm_word_of_any_shape_that_validates_matches(tmp_path: Path, word: str, names: list[str]) -> None:
    """FALSIFIER (review of #4352): an apostrophe, "&", an accent or a dot in a
    firm word passed validation and never matched a file, because the word was
    split on [a-z0-9] while the name was read as written. Both sides are now
    the same cleaned form (``rank.phrase``): accents folded, any character
    that is not a letter or digit a separator, whole words."""
    marks = _firm(tmp_path, internal_name_words=[word]).internal_marks()
    rec = _rec("the Banner records")
    for name in names:
        if word == "Attorney's Eyes Only" and name.startswith("Banner attorneys"):
            # "attorneys" is one word, "attorney s" two: not the firm's words.
            assert not rank.internal(name, rec, marks), name
            continue
        assert rank.internal(name, rec, marks), name
        assert not rank.internal(name, rec), f"{name}: internal on the default alone, so it proves nothing"
    # Whole words only: a word inside a longer one is not the word.
    assert not rank.internal("Banner showcasememo.pdf", rec, marks)
    # The request that asks with the firm's own words still gets the file.
    assert not rank.internal(names[0], _rec(f"the Banner {word}"), marks)


def test_validation_and_matching_agree() -> None:
    """An entry passes validation exactly when it has a matching form."""
    for entry in ["'", "...", "&", "--", "é"]:
        ok = firm_mod.validate({**CAPS, "internal_name_words": [entry]}) == []
        assert ok == bool(rank.phrase(entry)), entry
    assert firm_mod.validate({**CAPS, "internal_name_words": ["case memo", "Case.Memo"]}) == [
        "internal_name_words: an entry is listed twice"
    ]


def test_a_file_whose_folder_is_not_listed_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (review of #4352): when the firm names folders, a file whose
    folder id the matter's folder list does not hold (a list cut short, or a
    folder added since) passed as "not in an internal folder". It holds now,
    in the page finder's candidates and on the named-file path. A file in the
    unnamed root, or in no folder, is not unknown. A firm with no folders
    (A&P today) never holds for this."""
    from smokeball_connector import matter_files as mf

    from jobs.records import candidates, free as free_mod, named, search

    firm = _firm(tmp_path, internal_folder_names=["Attorney Work"])
    rows = [_row("f1", "Clinic records.pdf", "gone"), _row("f2", "Banner bills.pdf", "root"), _row("f3", "x.pdf")]
    monkeypatch.setattr(mf, "_all_files", lambda _c, _m: (rows, True))
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId") or None)
    monkeypatch.setattr(search, "unread", lambda _meta: 1)
    monkeypatch.setattr(search, "read_none", lambda _meta: True)
    monkeypatch.setattr(free_mod, "extras", lambda *_a: [])

    class Run:
        client = FolderClient()

        def __init__(self, f: Any) -> None:
            self.firm = f

        def _fetch(self, _mid: str, fid: str, files: dict[str, Any]) -> bool:
            files[fid] = {"size": 10, "page_count": 1, "name": fid}
            return True

    assert candidates.folder_paths(Run(firm), "m1", rows) == {"f1": None, "f2": "", "f3": ""}
    with pytest.raises(RecordsHold, match="not in the matter's folder list"):
        candidates.ranked(Run(firm), "m1", _rec("the Clinic records"), {})
    with pytest.raises(RecordsHold, match="not in the matter's folder list"):
        named.named_file(Run(firm), "m1", _rec("the Clinic records"), {})
    # The unknown file is not a candidate for this record: no hold.
    assert [f for f, _ in candidates.ranked(Run(firm), "m1", _rec("the Banner bills"), {})] == ["f2"]
    # No firm folders: today's behaviour, nothing holds.
    assert [f for f, _ in candidates.ranked(Run(None), "m1", _rec("the Clinic records"), {})] == ["f1"]
    assert named.named_file(Run(None), "m1", _rec("the Clinic records"), {}) == "f1"


def _email_pdf_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, firm: Any) -> tuple[str, int]:
    import pymupdf
    from records_testkit import pdf

    from jobs.records import candidates, emails

    msg = {
        "subject": "Banner bills",
        "body": "Bills attached.",
        "attachments": [
            ("Banner bills.pdf", pdf(2)),
            ("Attorney notes re Banner.pdf", pdf(3)),
            ("Banner case memo.pdf", pdf(4)),
        ],
    }
    monkeypatch.setattr(candidates, "email_raw", lambda _run, _mid, fid: fid)
    monkeypatch.setattr(emails, "read", lambda _fid: msg)

    class Run:
        def __init__(self, f: Any) -> None:
            self.firm = f

    dest = tmp_path / f"e1-{firm is not None}.pdf"
    candidates.email_pdf(Run(firm), "m1", "e1", dest)
    with pymupdf.open(dest) as doc:
        return "".join(page.get_text() for page in doc), doc.page_count


def test_an_internal_attachment_never_rides_out_in_an_email(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (review of #4352): ``emails.to_pdf`` appended every PDF
    attached to an email, so "Attorney notes re Banner.pdf" attached to a
    matching email went out inside it. An attachment the default words mark is
    left out and named as left out, like an attachment that is not a PDF."""
    text, pages = _email_pdf_text(tmp_path, monkeypatch, None)
    left = " ".join(text.split()[text.split().index("copy:") :])
    assert "Attorney notes re Banner.pdf" in left
    assert "Banner case memo.pdf" not in left  # no firm word: it goes in
    assert pages == 1 + 2 + 4


def test_a_firm_word_attachment_never_rides_out_in_an_email(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The firm's own words are checked on attachments too."""
    firm = _firm(tmp_path, internal_name_words=["case memo"])
    text, pages = _email_pdf_text(tmp_path, monkeypatch, firm)
    left = " ".join(text.split()[text.split().index("copy:") :])
    assert "Attorney notes re Banner.pdf" in left and "Banner case memo.pdf" in left
    assert pages == 1 + 2
