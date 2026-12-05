"""The finisher gate, v4 (2026-11-30): asks quoted by the session, regions
protected by the readers that read them, facts found anywhere or quoted, list
labels not read as facts, the report that makes values and lines visible, the
hold-only reader, and the $0 replay's new counts.

Each test names the mutation that makes it fail. Every name, date, figure and
sentence is invented; no test makes a network or model call.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest

from jobs.drafting.finisher import accept as gate, asks, facts, reader, replay, structure


def _blob(d: Any) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _doc(paras: list[str]) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    return _blob(d)


def _texts(blob: bytes) -> list[str]:
    return [p.text for p in docx.Document(io.BytesIO(blob)).paragraphs]


def _one(quote: str) -> list[asks.Ask]:
    """One ask, as code freezes it (``asks.verified``)."""
    return [asks.Ask(1, quote)]


LIST = [
    "EXAMPLE RESPONSES TO SPECIAL INTERROGATORIES",
    "1. Defendant objects to this request as vague.",
    "2. The visit was routine.",
    "3. The bill was $40.00 on March 3, 2024.",
    "4. Nothing else is known.",
    "5. The responding party reserves every objection.",
]
BASE = _doc(LIST)


# ---- facts: found anywhere or quoted; labels are not facts ---------------------------------
def test_a_fabricated_date_found_nowhere_is_refused_without_a_quote() -> None:
    """MUTATION: let ``facts.check`` pass a fact ``Corpus.where`` cannot place and it is accepted."""
    row = {"ask": 1, "region": "block:3", "old": "routine", "new": "routine on June 9, 2031"}
    got = gate.accept(BASE, "Please fix paragraph 2.", [row], {}, asks=_one("Please fix paragraph 2."))
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"], got
    assert "June 9, 2031" in got.reasons[0].detail


@pytest.mark.parametrize("request_", ["Please delete paragraph 3.", "Take paragraph 3 out."])
def test_a_numbered_paragraph_deleted_mid_list_and_renumbered_is_accepted(request_: str) -> None:
    rows = [
        {"ask": 1, "op": "delete", "region": "block:4", "old": LIST[3]},
        {"ask": 1, "region": "block:5", "old": "4.", "new": "3."},
        {"ask": 1, "region": "block:6", "old": "5.", "new": "4."},
    ]
    got = gate.accept(BASE, request_, rows, {}, asks=_one(request_))
    assert isinstance(got, gate.Accepted), got
    assert _texts(got.docx_bytes)[3:] == [
        "3. Nothing else is known.",
        "4. The responding party reserves every objection.",
    ]
    assert got.report["deleted"] == [{"block": 4, "first_words": "3. The bill was $40.00 on March 3,"}]
    assert got.report["values"] == []  # a renumbered label changes no value


def test_a_label_that_continues_its_list_is_not_a_new_number() -> None:
    """An inserted "3." pushes the list to "5.", a number found nowhere.
    MUTATION: ``facts.strip_label`` returning its text unchanged refuses it ``unsourced_fact``."""
    base = _doc(LIST[:5])
    rows = [
        {"ask": 1, "op": "insert", "after": "block:3", "new": "3. The responding party will supplement."},
        {"ask": 1, "region": "block:4", "old": "3.", "new": "4."},
        {"ask": 1, "region": "block:5", "old": "4.", "new": "5."},
    ]
    got = gate.accept(base, "Add a supplement paragraph.", rows, {}, asks=_one("Add a supplement paragraph."))
    assert isinstance(got, gate.Accepted), got


def test_a_label_strip_never_hides_the_paragraphs_facts() -> None:
    assert facts.strip_label("3. The bill was $41.00.", ["2. x", "4. y"]) == " The bill was $41.00."
    assert facts.strip_label("7. Damages were 7.", ["Plain text."]) == "7. Damages were 7."
    assert facts.strip_label("(b) As stated.", ["(a) First."]) == " As stated."
    row = {"ask": 1, "region": "block:4", "old": "$40.00", "new": "$41.00"}
    got = gate.accept(BASE, "Fix the bill.", [row], {}, asks=_one("Fix the bill."))
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"], got


def test_a_moved_paragraph_is_accepted() -> None:
    """Delete plus insert of identical text: its date and figure are in the base.
    MUTATION: drop the base document from ``facts.Corpus`` and the insert is ``unsourced_fact``."""
    rows = [
        {"ask": 1, "op": "delete", "region": "block:4", "old": LIST[3]},
        {"ask": 1, "op": "insert", "after": "block:6", "new": LIST[3]},
    ]
    got = gate.accept(BASE, "Move paragraph 3 to the end.", rows, {}, asks=_one("Move paragraph 3 to the end."))
    assert isinstance(got, gate.Accepted), got
    assert _texts(got.docx_bytes)[-1] == LIST[3]
    assert got.report["inserted"] == [{"after": 6, "first_words": "3. The bill was $40.00 on March 3,"}]


def test_a_value_moved_from_another_block_is_accepted_and_shown() -> None:
    """The transposition code cannot tell from a good revision: accepted, and
    in ``values`` with where else it is. MUTATION: drop ``also`` in
    ``facts.changed_values`` and the reader cannot see the move."""
    row = {"ask": 1, "region": "block:3", "old": "routine", "new": "routine on March 3, 2024"}
    got = gate.accept(BASE, "Date the visit.", [row], {}, asks=_one("Date the visit."))
    assert isinstance(got, gate.Accepted), got
    assert got.report["values"] == [
        {
            "block": 3,
            "kind": "date",
            "old": "",
            "new": "March 3, 2024",
            "also": [4],
            "old_also": [],
            "from_email": False,
            "quoted_from": None,
        }
    ]


# ---- protected by structure, as the readers read it ----------------------------------------
def _pleading() -> bytes:
    d = docx.Document()
    for t in ("EXAMPLE LAW", "Attorneys for Plaintiff", "SUPERIOR COURT OF THE STATE OF EXAMPLE"):
        d.add_paragraph(t)
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "PAT EXAMPLE, Plaintiff, v. EXAMPLE CO., Defendant."
    t.cell(0, 1).text = "Case No. EX-0000"
    for x in (
        "1. Defendant objects to this request as vague.",
        "2. The visit was routine.",
        "Dated: November 30, 2026",
        "By: /s/ Pat Example",
        "Pat Example",
        "Attorneys for Plaintiff",
    ):
        d.add_paragraph(x)
    return _blob(d)


PLEADING = _pleading()


def _plead(rows: list[dict[str, Any]]) -> Any:
    return gate.accept(PLEADING, "Please fix it.", rows, {}, asks=_one("Please fix it."))


@pytest.mark.parametrize(
    "row,region",
    [
        ({"op": "delete", "region": "block:3", "old": "SUPERIOR COURT OF THE STATE OF EXAMPLE"}, "caption"),
        ({"op": "delete", "region": "block:4", "old": ""}, "table"),
        ({"op": "delete", "region": "block:7", "old": "Dated: November 30, 2026"}, "signature block"),
        ({"op": "delete", "region": "block:9", "old": "Pat Example"}, "signature block"),
        ({"op": "insert", "after": "block:1", "new": "A new caption line."}, "caption"),
        ({"op": "insert", "after": "block:8", "new": "A new signature line."}, "signature block"),
    ],
)
def test_the_caption_and_the_signature_block_are_protected_as_read(row: dict[str, Any], region: str) -> None:
    """MUTATION: drop the ``found.of`` test (or the insert test) in ``structure.protect`` and it goes through."""
    if row.get("op") == "delete" and not row["old"]:
        tops, paras = gate.ed_mod.paragraphs(docx.Document(io.BytesIO(PLEADING)))
        row = {**row, "old": gate.ed_mod.block_text(paras, 3)}
    got = _plead([{"ask": 1, **row}])
    assert isinstance(got, gate.Refused) and got.codes == ["delete_protected"], got
    assert region in got.reasons[0].detail


def test_an_ordinary_numbered_body_paragraph_is_deletable() -> None:
    """MUTATION: restore the keyword rule ("Defendant" in the first 15 blocks is the caption) and it is refused."""
    got = _plead(
        [{"ask": 1, "op": "delete", "region": "block:5", "old": "1. Defendant objects to this request as vague."}]
    )
    assert isinstance(got, gate.Accepted), got
    assert got.report["regions"] == {"caption": [1, 2, 3, 4], "signature block": [7, 8, 9, 10]}


def test_an_insert_after_the_caption_table_is_allowed() -> None:
    got = _plead([{"ask": 1, "op": "insert", "after": "block:4", "new": "The responding party responds."}])
    assert isinstance(got, gate.Accepted), got


def test_a_document_no_reader_reads_protects_nothing_but_structure() -> None:
    """No guess: "Plaintiff" in a first paragraph with no caption table is not a caption."""
    base = _doc(["Plaintiff Pat Example v. Example Co.", "The visit was routine.", "Respectfully submitted, Esq."])
    rows = [
        {"ask": 1, "op": "delete", "region": "block:1", "old": "Plaintiff Pat Example v. Example Co."},
        {"ask": 1, "op": "delete", "region": "block:3", "old": "Respectfully submitted, Esq."},
    ]
    got = gate.accept(base, "Cut both.", rows, {}, asks=_one("Cut both."))
    assert isinstance(got, gate.Accepted), got
    assert got.report["regions"] == {}


def test_a_reader_that_raises_protects_nothing_and_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_d: Any) -> dict[str, list[Any]]:
        raise RuntimeError("unreadable")

    monkeypatch.setattr(structure, "READERS", (("caption", boom),))
    tops, _p = gate.ed_mod.paragraphs(docx.Document(io.BytesIO(PLEADING)))
    found = structure.regions(docx.Document(io.BytesIO(PLEADING)), tops)
    assert found.failed == ["caption"] and found.of == {}


# ---- the asks, quoted by the session -------------------------------------------------------
REQUEST = """Hi Example,

Also see Cal. Civ. Proc. Code § 2030.300 and Fed. R. Civ. P. 26.
Please change “routine” to “brief” in paragraph 2.

Thanks,
Chris

P.S. change 2 to 3

On Mon, Nov 30, 2026 at 9:00 AM Example Desk wrote:
> Please delete paragraph 5.
"""
ROW = {"ask": 1, "region": "block:3", "old": "routine", "new": "brief"}


def test_a_citation_line_is_one_quotable_line_and_the_ps_is_own_text() -> None:
    own = asks.own_lines(REQUEST)
    assert "Also see Cal. Civ. Proc. Code § 2030.300 and Fed. R. Civ. P. 26." in own
    assert own[-1] == "P.S. change 2 to 3" and "delete paragraph 5" not in asks.own_text(REQUEST)


def _raw(span: str, line: int, numbers: list[str] | None = None, keep: bool = False) -> dict[str, Any]:
    return {"line": line, "span": span, "numbers_named": numbers or [], "keep": keep}


def test_a_span_from_the_quoted_history_is_held_unread() -> None:
    """MUTATION: drop the verbatim check in ``asks._item`` and history reaches the agent as an ask."""
    own = asks.own_lines(REQUEST)
    with pytest.raises(asks.Hold) as exc:
        asks.verified([_raw("Please delete paragraph 5.", 3)], own)
    assert exc.value.code == "ask_unread"


@pytest.mark.parametrize(
    "rows,code",
    [
        ([{**ROW, "ask": 2}], "ask_unknown"),
        ([{k: v for k, v in ROW.items() if k != "ask"}], "ask_missing"),
    ],
)
def test_ask_refusals(rows: list[dict[str, Any]], code: str) -> None:
    got = gate.accept(BASE, REQUEST, rows, {}, asks=_one("change 2 to 3"))
    assert isinstance(got, gate.Refused) and code in got.codes, got


def test_every_frozen_ask_needs_a_row() -> None:
    """MUTATION: drop the ``ask_uncovered`` line in ``asks.coverage`` and an ask is left undone."""
    got = gate.accept(BASE, REQUEST, [ROW], {}, asks=_one("change 2 to 3") + [asks.Ask(2, "Chris")])
    assert isinstance(got, gate.Refused) and "ask_uncovered" in got.codes, got


def test_no_frozen_asks_is_refused() -> None:
    got = gate.accept(BASE, REQUEST, [ROW], {})
    assert isinstance(got, gate.Refused) and got.codes == ["asks_missing"], got


def test_asks_in_a_submission_are_malformed() -> None:
    """The agent no longer declares asks. MUTATION: take the submission's asks in ``accept._take``."""
    got = gate.accept(BASE, REQUEST, {"asks": [{"i": 1, "quote": "x"}], "rows": [ROW]}, {}, asks=_one("x"))
    assert isinstance(got, gate.Refused) and got.codes == ["edit_malformed"], got


def test_the_rows_shape_is_taken() -> None:
    got = gate.accept(BASE, REQUEST, {"rows": [ROW]}, {}, asks=_one("change 2 to 3"))
    assert isinstance(got, gate.Accepted), got


def test_a_none_row_is_malformed() -> None:
    """MUTATION: let a row declare that its ask needs no change and an ask is never edited."""
    rows = [ROW, {"ask": 2, "none": "already reads correctly"}]
    got = gate.accept(BASE, REQUEST, rows, {}, asks=_one("change 2 to 3") + [asks.Ask(2, "Chris")])
    assert isinstance(got, gate.Refused) and "edit_malformed" in got.codes, got


def test_the_residue_and_the_quotes_reassemble_the_own_text() -> None:
    own = asks.own_lines(REQUEST)
    quoted = [asks.Ask(1, "Please change “routine” to “brief”")]
    res = asks.residue(own, quoted)
    assert asks.reassembles(own, quoted)
    assert {"line": 3, "text": "in paragraph 2"} in res and {"line": 6, "text": "P.S. change 2 to 3"} in res
    every = [asks.Ask(k, t) for k, t in enumerate(own, start=1)]
    assert asks.residue(own, every) == [] and asks.reassembles(own, every)


def test_the_report_lists_every_own_line_and_what_answered_it() -> None:
    q = [asks.Ask(1, "Please change “routine” to “brief”")]
    got = gate.accept(BASE, REQUEST, [ROW], {}, asks=q)
    assert isinstance(got, gate.Accepted), got
    lines = got.report["lines"]
    assert [x["status"] for x in lines] == ["not_asked", "not_asked", "edited", "not_asked", "not_asked", "not_asked"]
    assert lines[2]["blocks"] == [3]
    assert lines[5] == {"i": 6, "text": "P.S. change 2 to 3", "status": "not_asked", "blocks": []}
    reading = got.report["reader"]
    assert reading["asks"][0]["blocks"] == [{"block": 3, "before": LIST[2], "after": "2. The visit was brief."}]
    assert {"line": 6, "text": "P.S. change 2 to 3"} in reading["residue"]


def test_a_value_from_the_email_is_marked_so() -> None:
    row = {"ask": 1, "region": "block:3", "old": "routine", "new": "routine, 2030.300"}
    got = gate.accept(BASE, REQUEST, [row], {}, asks=_one("Also see Cal. Civ. Proc. Code"))
    assert isinstance(got, gate.Accepted), got
    assert [(v["new"], v["from_email"]) for v in got.report["values"]] == [("2030.300", True)]


# ---- the hold-only reader --------------------------------------------------------------------
def _accepted() -> gate.Accepted:
    got = gate.accept(BASE, REQUEST, [ROW], {}, asks=[asks.Ask(1, "Please change “routine” to “brief”")])
    assert isinstance(got, gate.Accepted), got
    return got


def _fake(answer: Any, seen: list[tuple[str, str]] | None = None) -> Any:
    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        if seen is not None:
            seen.append((stage, user))
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    return ask


MET = {"asks": [{"i": 1, "met": True, "why": "done"}], "residue_instruction": False, "residue_why": "courtesy"}


def test_the_reader_passes_only_on_every_ask_met_and_no_residue_ask() -> None:
    seen: list[tuple[str, str]] = []
    assert reader.check(b"", _accepted(), REQUEST, {}, ask=_fake(MET, seen)) == []
    stage, user = seen[0]
    assert stage == "finisher-read" and "2. The visit was brief." in user and "P.S. change 2 to 3" in user


@pytest.mark.parametrize(
    "answer,code",
    [
        ({**MET, "asks": [{"i": 1, "met": False, "why": "only half done"}]}, "reader_not_met"),
        ({**MET, "residue_instruction": True, "residue_why": "the P.S. asks a change"}, "reader_residue_ask"),
        ({**MET, "asks": []}, "reader_unread"),
        ({"asks": MET["asks"]}, "reader_unread"),
        ("not json", "reader_unread"),
        (RuntimeError("the model is down"), "reader_unread"),
    ],
)
def test_the_reader_can_only_refuse(answer: Any, code: str) -> None:
    """MUTATION: ignore ``met: false`` / ``residue_instruction`` in ``reader.decide``,
    or pass on a missing ask, and the refusal goes."""
    got = reader.check(b"", _accepted(), REQUEST, {}, ask=_fake(answer))
    assert [r.code for r in got] == [code]


def test_no_model_or_no_reading_holds() -> None:
    assert [r.code for r in reader.check(b"", _accepted(), REQUEST, {}, ask=None)] == ["reader_unread"]
    assert [r.code for r in reader.check(b"", object(), REQUEST, {}, ask=_fake(MET))] == ["reader_unread"]
    plain = gate.accept(BASE, REQUEST, [ROW], {}, coverage=False)
    assert [r.code for r in reader.check(b"", plain, REQUEST, {}, ask=_fake(MET))] == ["reader_unread"]


# ---- the replay --------------------------------------------------------------------------------
def _save(path: Path, paras: list[str]) -> Path:
    path.write_bytes(_doc(paras))
    return path


def test_derive_says_added_and_removed_paragraphs_as_rows(tmp_path: Path) -> None:
    """MUTATION: drop ``_added`` / ``_removed`` in ``replay.derive`` and they are not_expressible again."""
    final = [LIST[0], LIST[1], LIST[2], LIST[4], "4a. A new paragraph.", LIST[5]]
    rows, cannot = replay.derive(BASE, _doc(final))
    assert cannot == []
    assert {"op": "delete", "region": "block:4", "old": LIST[3]} in rows
    assert {"op": "insert", "after": "block:5", "new": "4a. A new paragraph."} in rows
    got = gate.prove_rows(BASE, rows)
    assert isinstance(got, gate.Accepted) and _texts(got.docx_bytes) == final


def test_derive_names_what_rows_still_cannot_by_kind() -> None:
    rows, cannot = replay.derive(BASE, _doc([*LIST, ""]))
    assert rows == [] and replay.by_kind(cannot) == {"an empty paragraph added": 1}


def test_replay_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    final = [
        *LIST[:2],
        "2. The visit was brief on March 3, 2024.",
        *LIST[3:],
        "6. The responding party will supplement.",
    ]
    (tmp_path / "r.txt").write_text("Hi,\nPlease say brief and date it.\nAdd a supplement line.\nThanks,\nChris")
    args = ["--prior", str(_save(tmp_path / "p.docx", LIST)), "--final", str(_save(tmp_path / "f.docx", final))]
    args += ["--request", str(tmp_path / "r.txt")]
    assert replay.main(args) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["mechanics"]["accepted"] and rep["text_equal_to_final"] and rep["not_expressible"] == []
    assert rep["counts"]["inserts"] == 1 and rep["protected_refusals"]["rows"] == 0
    assert rep["full_gate"]["accepted"]
    assert rep["nowhere_facts"]["with_labels"]["facts"] == 1 and rep["nowhere_facts"]["labels_excluded"]["facts"] == 0
    assert rep["asks"] == {"own_lines": 5, "reassembles": True, "residue": 0, "quotes_found": True}
    cases = {s["case"]: s["ok"] for s in rep["seeded"]}
    assert cases == {
        "old_not_in_base": True,
        "new_fact_no_source": True,
        "source_quote_not_in_file": True,
        "old_twice": None,  # no repeated word to seed
        "neighbour_changed": True,
        "transposition": True,
    }
    moved = next(s for s in rep["seeded"] if s["case"] == "transposition")
    assert moved["accepted"] and moved["shown"][0]["new"] == moved["moved"]
    assert rep["regions"]["regions_read"] is False


def test_replay_seeds_caption_and_signature_deletes(tmp_path: Path) -> None:
    """MUTATION: drop the region test in ``structure.protect`` and both seeds are accepted (ok False)."""
    got = replay.regions_seeded(PLEADING)
    assert got["regions_read"] and {s["case"]: s["ok"] for s in got["seeded"]} == {
        "delete_caption": True,
        "delete_signature": True,
    }
