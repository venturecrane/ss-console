"""The hand-over's manifest against the facts on the matter (the re-plan's gate, ``handover/manifest.py``), through
the general kind's five steps on a stand-in Ctx.

The property test draws facts and manifests at random (fixed seeds) and holds two things for every draw: the
filings are exactly the entries not already on the matter at their sha, and no filing names an id outside the
facts or versions anything but a ``new_version`` entry's own file. None of the draws is built from a reported
case. Every value is invented.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from packs.general.handover import flow, manifest, result
from packs.general.tests.test_as_asked import EMAIL, Ctx, _all_parts, _run
from workrunner.api import Done, NeedHelp

#: Words of the email each need may quote (``EMAIL``'s own).
NEEDS = ("change the answer to number 5", "the brief", "appropriate corrections", "on March 3, 2024")


def _ctx(tmp: Path, rows: list[dict[str, Any]], data: dict[str, bytes], entries: list[dict], made: dict) -> Ctx:
    """A run whose matter holds ``rows`` (their bytes in ``data``) and whose agent returns ``entries``."""
    work = {"files": made, "json": {"result.json": {"outcome": "done", "form": "new_document", "documents": entries}}}
    runs = {"work": work, "work-again": work, "check": {"json": {"check.json": {"findings": []}}}}
    ctx = Ctx(tmp, runs, delivered={r["name"]: data[r["id"]] for r in rows})
    (tmp / "request" / manifest.FACTS).write_text(json.dumps(rows))
    ctx.ins["library_class"] = "memo"
    return ctx


def _row(i: int, frm: str, data: bytes) -> dict[str, Any]:
    import hashlib

    return {"id": f"fi-{i}", "name": f"Doc {i}.docx", "role": "draft", "bytes": len(data),
            "sha256_now": hashlib.sha256(data).hexdigest(), "from": frm}  # fmt: skip


def _draw(rng: random.Random) -> tuple[list[dict], dict[str, bytes], list[dict], dict[str, bytes], set, set]:
    """(rows, their bytes, entries, the files the agent left, the names expected filed, those as versions)."""
    rows, data = [], {}
    for i in range(rng.randint(1, 4)):
        data[f"fi-{i}"] = f"matter document {i} {rng.random()}".encode()
        rows.append(_row(i, rng.choice((manifest.BEFORE, manifest.THIS)), data[f"fi-{i}"]))
    entries, made, filed, versions = [], {}, set(), set()
    for n, r in enumerate(rows):
        need = rng.choice(NEEDS)
        if r["from"] == manifest.THIS and rng.random() < 0.6:
            path = f"v{n}.docx"
            same = rng.random() < 0.4
            made[path] = data[r["id"]] if same else f"new version {n} {rng.random()}".encode()
            entries.append({"need": need, "is": "new_version", "id": r["id"], "path": path, "library_class": "memo"})
            if not same:
                filed.add(path)
                versions.add(r["name"])
        elif r["from"] == manifest.THIS or rng.random() < 0.5:
            entries.append({"need": need, "is": "already_filed", "id": r["id"]})
    for k in range(rng.randint(0, 2)):
        path = f"New {k}.docx"
        copy = rng.random() < 0.3
        made[path] = data[rng.choice(rows)["id"]] if copy else f"made document {k} {rng.random()}".encode()
        entries.append({"need": rng.choice(NEEDS), "is": "new", "path": path, "library_class": "memo"})
        if not copy:
            filed.add(path)
    rng.shuffle(entries)
    return rows, data, entries, made, filed, versions


@pytest.mark.parametrize("seed", range(120))
def test_filings_are_exactly_the_entries_not_on_the_matter_at_their_sha(tmp_path, monkeypatch, seed) -> None:
    """Re-plan test 7. FALSIFIER: pair a new document to a filing by role (the #4649 doorway) and a ``new`` entry
    carries ``revises``; file every entry and an already filed one or one at its own sha is filed again."""
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    rows, data, entries, made, filed, versions = _draw(random.Random(seed))
    ctx = _ctx(tmp_path, rows, data, entries, made)
    out = _run(ctx)
    if not entries:
        assert isinstance(out, NeedHelp) and ctx.effects == []  # nothing listed: a malformed result
        return
    assert isinstance(out, Done), out
    payloads = [p for _k, _t, p in ctx.effects]
    assert {p["name"] for p in payloads} == filed
    assert {p["revises"] for p in payloads if "revises" in p} == versions
    assert {p["revises"] for p in payloads if "revises" in p} <= {r["name"] for r in rows if r["from"] == manifest.THIS}
    listed = {f["file_id"] for f in out.result["listed"]}
    assert listed <= {r["id"] for r in rows}
    assert len(payloads) + len(listed) <= len(entries)


@pytest.mark.parametrize("seed", range(40))
@pytest.mark.parametrize("corrupt", ["id_not_on_matter", "whole_new_version_of_an_earlier_document",
                                     "filed_for_this_request_left_out", "need_not_in_request", "id_twice"])  # fmt: skip
def test_a_manifest_that_breaks_any_rule_files_nothing(tmp_path, monkeypatch, seed, corrupt) -> None:
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    rng = random.Random(seed)
    rows, data, entries, made, _filed, _versions = _draw(rng)
    this = [r for r in rows if r["from"] == manifest.THIS]
    before = [r for r in rows if r["from"] == manifest.BEFORE]
    if corrupt == "id_not_on_matter":
        entries.append({"need": NEEDS[0], "is": "already_filed", "id": "fi-99"})
    elif corrupt == "whole_new_version_of_an_earlier_document":
        if not before:
            pytest.skip("this draw has no document delivered before the request")
        made["w.docx"] = b"whole new bytes"
        entries.append({"need": NEEDS[1], "is": "new_version", "id": before[0]["id"], "path": "w.docx",
                        "library_class": "memo"})  # fmt: skip
    elif corrupt == "filed_for_this_request_left_out":
        if not this:
            pytest.skip("this draw has no document filed for this request")
        entries = [e for e in entries if e.get("id") != this[0]["id"]]
        if not entries:
            pytest.skip("leaving it out leaves nothing listed: a malformed result, not a refused one")
    elif corrupt == "need_not_in_request":
        entries.append({"need": "a deposition outline", "is": "already_filed", "id": rows[0]["id"]})
    else:
        # One id, two different things: listed as already filed and given whole new bytes too.
        if not this:
            pytest.skip("this draw has no document filed for this request")
        made["twice.docx"] = b"another version"
        entries.append({"need": NEEDS[2], "is": "already_filed", "id": this[0]["id"]})
        entries.append({"need": NEEDS[3], "is": "new_version", "id": this[0]["id"], "path": "twice.docx",
                        "library_class": "memo"})  # fmt: skip
    ctx = _ctx(tmp_path, rows, data, entries, made)
    out = _run(ctx)
    assert isinstance(out, NeedHelp) and out.stop_code == "manifest_refused" and corrupt in out.tried
    assert ctx.effects == [] and ctx.calls == ["work", "work-again"]  # asked once more, then nothing filed


def test_the_manifest_is_read_in_its_closed_shape() -> None:
    got = result.parse({"outcome": "done", "form": "new_document", "documents": [
        {"need": "the brief", "is": "already_filed", "id": "fi-1"},
        {"need": "a letter", "is": "new", "path": "Letter.docx", "library_class": "letter"},
        {"need": "the draft", "is": "new_version", "id": "fi-2", "path": "Draft.docx", "library_class": "memo"},
    ]})  # fmt: skip
    assert [(e.is_, e.id) for e in got.documents] == [("already_filed", "fi-1"), ("new", ""), ("new_version", "fi-2")]


@pytest.mark.parametrize(
    "entry",
    [
        {"is": "new", "path": "Letter.docx", "library_class": "letter"},  # no need
        {"need": "x", "is": "copy", "id": "fi-1"},  # not a kind of entry
        {"need": "x", "is": "already_filed", "id": "fi-1", "path": "Letter.docx"},  # bytes for a filed one
        {"need": "x", "is": "new", "id": "fi-1", "path": "Letter.docx", "library_class": "letter"},  # an id for new
        {"need": "x", "is": "new_version", "path": "Letter.docx", "library_class": "letter"},  # a version of nothing
        {"need": "x", "is": "already_filed", "id": "fi-1", "recipient": "a@b.example"},  # a key it may not carry
    ],
)
def test_a_manifest_entry_out_of_its_shape_is_malformed(entry) -> None:
    with pytest.raises(result.Malformed):
        result.parse({"outcome": "done", "form": "new_document", "documents": [entry]})


def test_a_revision_may_list_new_and_filed_documents_and_an_answer_but_never_whole_new_bytes() -> None:
    """pD of the #4658 review: a revision, a new document and a question in one email are one result."""
    change = {"quote": "number 5", "file": "R.docx", "target": "item:5", "part": "answer", "kind": "replace",
              "text": "Yes."}  # fmt: skip
    said = {"sentence": "The deposition is set.", "quote": "set", "file": "N.pdf", "page": 1}
    ok = result.parse({"outcome": "done", "form": "revision", "changes": [change], "answer": [said],
                       "documents": [{"need": "x", "is": "already_filed", "id": "fi-1"},
                                     {"need": "y", "is": "new", "path": "L.docx", "library_class": "m"}]})  # fmt: skip
    assert [e.is_ for e in ok.documents] == ["already_filed", "new"] and ok.answer[0].page == 1
    with pytest.raises(result.Malformed):
        result.parse({"outcome": "done", "form": "revision", "changes": [change],
                      "documents": [{"need": "x", "is": "new_version", "id": "fi-1", "path": "L.docx",
                                     "library_class": "m"}]})  # fmt: skip


def test_the_email_words_are_the_requests_own() -> None:
    assert all(n in EMAIL for n in NEEDS)


def test_two_documents_the_filing_scrub_makes_the_same_bytes_are_filed_once(tmp_path, monkeypatch) -> None:
    """#4658 review F1, on the bytes actually filed: two made files that differ only by a mark the scrub removes
    are one document after ``code_check``, filed once with both needs. FALSIFIER: merge in the work step only and
    the same filed bytes go to the matter twice."""
    from records_contract.filing_check import Checks

    def parts(pack: str, examples: Any, **_: Any) -> Checks:
        return Checks(format=lambda n, d, e: [], marks=lambda d: [], examples=tuple(examples),
                      ready=lambda d: d.replace(b" MARK-1", b"").replace(b" MARK-2", b""))  # fmt: skip

    monkeypatch.setattr(flow.checks_mod, "pack_checks", parts)
    entries = [
        {"need": NEEDS[1], "is": "new", "path": "A.docx", "library_class": "memo"},
        {"need": NEEDS[2], "is": "new", "path": "B.docx", "library_class": "memo"},
    ]
    ctx = _ctx(tmp_path, [], {}, entries, {"A.docx": b"one letter MARK-1", "B.docx": b"one letter MARK-2"})
    out = _run(ctx)
    assert isinstance(out, Done) and len(ctx.effects) == 1
    (filed,) = [d for d in ctx.results["code_check"]["documents"] if d.get("sha256")]
    assert filed["needs"] == [NEEDS[1], NEEDS[2]]
