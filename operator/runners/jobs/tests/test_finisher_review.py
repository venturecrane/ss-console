"""The finisher after its two reviews (2026-11-30): the gate's checks (asks,
deletes, facts by value, insert formatting, word-bounded rows) and the
filing's (a sent version resumed from its intent, the ledger in hand before
the filing, the queue checked again, the kept answer keyed to its base).

Each test names the mutation that makes it fail. Every name, date, figure and
sentence is invented; no test makes a network or model call.
"""

from __future__ import annotations

import io

from typing import Any

import docx
import pytest
import test_finisher_finish as tf
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from jobs.drafting.finisher import accept as gate, asks, filing, finish, serve


def _blob(d: Any) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _doc(paras: list[str]) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    return _blob(d)


# ---- C3: the asks ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,want",
    [
        # MUTATION: _COURTESY back to "starts with thanks" drops the whole ask.
        (
            "Thanks for this, please change the hearing date to May 5.",
            ["Thanks for this, please change the hearing date to May 5."],
        ),
        # MUTATION: _GREETING for any line starting "Hi" drops the ask.
        ("Hi Bob, please fix the caption", ["Hi Bob, please fix the caption"]),
        # MUTATION: a closing line cutting everything after it loses the second ask.
        (
            "Please fix the caption.\nThanks!\nAlso remove paragraph 6.",
            ["Please fix the caption.", "Also remove paragraph 6."],
        ),
        # MUTATION: MIN_WORDS 3 drops it.
        ("No objections.", ["No objections."]),
        # A closing followed by a signature block still cuts the signature.
        ("Please fix the caption.\n\nThanks,\nPat Example\nExample Law\n555-0100", ["Please fix the caption."]),
        ("Dear Counsel:\nPlease fix the caption.", ["Please fix the caption."]),
    ],
)
def test_split_reads_the_attorneys_own_asks(text: str, want: list[str]) -> None:
    assert asks.split(text) == want


def test_quoted_history_is_cut_before_the_split_even_when_wrote_wraps() -> None:
    """MUTATION: drop the wrapped "On ...\\nwrote:" test in ``strip_history``."""
    text = "Please fix the caption.\n\nOn Mon, Nov 30, 2026 at 9:00 AM Example Desk <desk@example.test>\nwrote:\nRemove everything else.\n"
    assert asks.split(text) == ["Please fix the caption."]
    assert "Remove everything" not in asks.own_text(text)


def test_too_many_asks_are_refused_never_cut() -> None:
    """MUTATION: truncate to MAX_ASKS in ``split`` and the refusal goes."""
    request = "\n".join(f"- change item number {k} please" for k in range(asks.MAX_ASKS + 1))
    assert len(asks.split(request)) == asks.MAX_ASKS + 1
    got = gate.accept(tf.BASE, request, [{"ask": 1, "region": "block:2", "old": "routine", "new": "brief"}], {})
    assert isinstance(got, gate.Refused) and got.codes == ["asks_too_many"]


# ---- C1, C2: rows name asks; declarations; deletes ------------------------------------------
BASE = _doc(
    [
        "SUPERIOR COURT OF EXAMPLE COUNTY, Pat Example, Plaintiff, v. Example Co., Defendant.",
        "The responding party states that the visit was routine.",
        "Exampletown Clinic billed the visit on March 3, 2024.",
        "The responding party reserves every objection stated above.",
        "Respectfully submitted, Example Law, by Pat Example.",
    ]
)
ROW = {"ask": 1, "region": "block:2", "old": "routine", "new": "brief"}


def _codes(rows: list[dict[str, Any]], request: str, **kw: Any) -> list[str]:
    got = gate.accept(BASE, request, rows, {}, **kw)
    assert isinstance(got, gate.Refused), got
    return got.codes


def test_every_row_names_its_ask() -> None:
    """MUTATION: drop the ``ask_missing`` branch in ``asks.coverage``."""
    row = {k: v for k, v in ROW.items() if k != "ask"}
    assert "ask_missing" in _codes([row], "Please change routine to brief.")


def test_a_declaration_needs_a_served_ask_and_a_notes_file() -> None:
    """MUTATION: drop either check and the declaration passes."""
    req = "Please change routine to brief.\nAlso keep the reservation."
    assert "none_without_notes" in _codes([ROW, {"ask": 2, "none": "it stays"}], req, notes_file=False)
    assert "nothing_to_file" in _codes([{**ROW, "ask": 2}, {"ask": 2, "none": "it stays"}], req)


@pytest.mark.parametrize("block,old", [(1, 0), (5, 4)])
def test_the_caption_and_the_signature_block_are_never_deleted(block: int, old: int) -> None:
    """MUTATION: drop the caption or the signature test in ``structure.protect``."""
    text = docx.Document(io.BytesIO(BASE)).paragraphs[old].text
    rows = [{"ask": 1, "op": "delete", "region": f"block:{block}", "old": text}]
    assert _codes(rows, "Please remove that block.") == ["delete_protected"]


def test_a_block_that_states_facts_is_deleted_only_when_its_ask_asks_for_a_removal() -> None:
    """MUTATION: drop ``delete_states_facts`` and the billing line goes unasked."""
    text = "Exampletown Clinic billed the visit on March 3, 2024."
    rows = [ROW, {"ask": 2, "op": "delete", "region": "block:3", "old": text}]
    assert _codes(rows, "Please change routine to brief.\nAlso tidy the third paragraph.") == ["delete_states_facts"]
    got = gate.accept(BASE, "Please change routine to brief.\nAlso remove the billing sentence.", rows, {})
    assert isinstance(got, gate.Accepted), got
    assert got.report["deleted_first_words"] == ["Exampletown Clinic billed the visit on March 3,"]


# ---- C4: new values sourced by the request or a quote, by value ------------------------------
def _facts(new: str, request: str, sources: dict[str, str] | None = None, source: Any = None) -> Any:
    row = {**ROW, "new": new, **({"source": source} if source else {})}
    return gate.accept(BASE, request, [row], sources or {})


def test_a_date_in_the_request_matches_by_value() -> None:
    got = _facts("brief on 3/5/2024", "Please say the visit was brief on March 5, 2024.")
    assert isinstance(got, gate.Accepted), got
    assert got.report["sourced_facts"][0]["facts"][0]["found_in"] == "request"


@pytest.mark.parametrize(
    "new,req",
    [
        # MUTATION: match numbers as digit tokens and "5" is found in "3/5/2024".
        ("brief, 5 visits", "Please say brief as of 3/5/2024."),
        # MUTATION: the same, and "250" is found in "$1,250.00".
        ("brief, 250 visits", "Please say brief; the bill was $1,250.00."),
        # MUTATION: strip no history and the quoted "$999.00" sources the row.
        ("brief at $999.00", "Please say brief.\n\nOn Mon, Nov 30, 2026, Example Desk wrote:\n> it cost $999.00"),
    ],
)
def test_a_value_the_request_does_not_state_whole_is_unsourced(new: str, req: str) -> None:
    got = _facts(new, req)
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"], got


def test_a_value_only_in_a_source_needs_its_quote() -> None:
    """MUTATION: look values up in the sources corpus and no quote is needed."""
    src = {"EX-1 Example Ledger.txt": "Exampletown Clinic billed $412.50 for the visit."}
    got = _facts("brief at $412.50", "Please say brief.", src)
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"], got
    quote = {"file": "EX-1 Example Ledger.txt", "quote": "Exampletown Clinic billed $412.50"}
    assert isinstance(_facts("brief at $412.50", "Please say brief.", src, quote), gate.Accepted)


# ---- C7: the insert's formatting, and rows on word boundaries --------------------------------
def test_an_insert_copies_only_style_spacing_indent_and_alignment() -> None:
    """MUTATION: deep-copy the template's pPr and attributes and every assertion here fails."""
    d = docx.Document()
    p = d.add_paragraph(style="List Number")
    r = p.add_run("The responding party states that the visit was routine.")
    r.bold, r.underline, r.font.size = True, True, Pt(13)
    ppr = p._p.get_or_add_pPr()
    for tag in ("w:keepNext", "w:pageBreakBefore"):
        ppr.append(OxmlElement(tag))
    p.paragraph_format.space_after = Pt(6)
    p._p.set("{http://schemas.microsoft.com/office/word/2010/wordml}paraId", "1A2B3C4D")
    row = {"ask": 1, "op": "insert", "after": "block:1", "new": "The responding party will supplement."}
    got = gate.accept(_blob(d), "Please add a supplement sentence.", [row], {})
    assert isinstance(got, gate.Accepted), got
    new = docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[1]
    kept = [c.tag for c in new._p.pPr]
    assert qn("w:pStyle") in kept and qn("w:spacing") in kept
    assert not {qn("w:keepNext"), qn("w:pageBreakBefore"), qn("w:numPr")} & set(kept)
    assert not [k for k in new._p.attrib if "paraId" in k]
    run = new.runs[0]
    assert not run.bold and not run.underline and run.font.size == Pt(13)


def test_an_insert_after_a_heading_copies_the_body_paragraph_before_it() -> None:
    """MUTATION: template = ``after`` when it is a paragraph, and the heading's style is copied."""
    d = docx.Document()
    d.add_paragraph("The responding party states that the visit was routine.")
    d.add_paragraph("FURTHER RESPONSES", style="Heading 1")
    row = {"ask": 1, "op": "insert", "after": "block:2", "new": "The responding party will supplement."}
    got = gate.accept(_blob(d), "Please add a supplement sentence.", [row], {})
    assert isinstance(got, gate.Accepted), got
    assert docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[2].style.name == "Normal"


def test_old_matches_on_word_boundaries_and_overlaps_count() -> None:
    """MUTATION: plain ``re.finditer`` in ``edits.occurrences``: "routine" is
    then also inside "routines" (not unique), and "the the" counts once."""
    blob = _doc(["The visit was routine.", "Other visits were routines.", "It was the the the end."])
    got = gate.prove_rows(blob, [{"region": "block:1", "old": "routine", "new": "brief"}])
    assert isinstance(got, gate.Accepted), got
    got = gate.prove_rows(blob, [{"region": "block:3", "old": "the the", "new": "the"}])
    assert isinstance(got, gate.Refused) and got.codes == ["old_not_unique"], got


# ---- F1, F2, C8: the filing --------------------------------------------------------------------
world = tf.world


def _finish(lane: Any, seat: Any, rows: Any = tf.ROWS) -> dict[str, Any]:
    key = finish.key_of(tf.JOB, rows)
    return serve.answer(lane, {"op": "finish", "job_id": tf.JOB, "key": key, "edits": rows}, **tf._kw(seat))


def _notes_fail_once(seat: Any) -> None:
    real = seat.add_file_version

    def add(matter: str, fid: str, data: bytes, **kw: Any) -> dict:
        if fid == "N1" and not getattr(seat, "failed_once", False):
            seat.failed_once = True
            raise RuntimeError("the vendor dropped the connection")
        return real(matter, fid, data, **kw)

    seat.add_file_version = add


def test_a_sent_version_is_resumed_from_its_intent_not_gated_again(world: Any) -> None:
    """MUTATION: drop the ``sent(work)`` branch in ``finish.finish`` and the
    second call refuses ``base_changed`` (the draft moved because we moved it)."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    _notes_fail_once(seat)
    first = _finish(lane, seat)
    assert first == {"ok": True, "accepted": True, "filed": False, "reason": "finisher_unfiled"}
    assert seat.version["D1"] == 2 and lane.broker.row["state"] == "failed"
    with pytest.raises(finish.Stop) as exc:  # a new session cannot start over it
        finish.inputs(lane, tf.JOB, **tf._kw(seat))
    assert exc.value.error == "filing_in_flight"
    again = _finish(lane, seat)
    assert again["filed"], again
    assert seat.sent == ["D1", "N1"] and seat.version == {"D1": 2, "N1": 2}
    assert [s for s, _f in lane.broker.records][-1] == "delivered"


def test_a_running_row_with_a_sent_intent_and_an_ended_daemon_is_resumed(world: Any) -> None:
    """MUTATION: drop ``resuming`` from ``finish._row`` and it is ``not_eligible``."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    _notes_fail_once(seat)
    _finish(lane, seat)
    lane.broker.row = {**lane.broker.row, "state": "running", "reason": None}  # the crash left it in hand
    got = _finish(lane, seat)
    assert got["filed"], got


def test_a_fault_after_a_send_is_recorded_as_finisher_error(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop the ``except Exception`` around ``_record`` and the
    ledger is left running with the version on the matter."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))

    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("the proof row did not land")

    monkeypatch.setattr(filing, "_record", boom)
    got = _finish(lane, seat)
    assert got == {"ok": False, "error": "finisher_error", "message": "RuntimeError"}
    state, fields = lane.broker.records[-1]
    assert state == "failed" and fields["reason"].startswith("finisher_error: ")
    assert finish.eligible_code("finisher_error")


def test_the_ledger_is_in_hand_before_anything_is_filed(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: move ``_in_hand`` after the filing and the state seen is ``failed``."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    seen: list[str] = []
    real = filing.versions.file_versions

    def spy(*a: Any, **k: Any) -> Any:
        seen.append(lane.broker.row["state"])
        return real(*a, **k)

    monkeypatch.setattr(filing.versions, "file_versions", spy)
    assert _finish(lane, seat)["filed"] and seen == ["running"]


def test_a_resume_queued_before_the_filing_hands_the_job_back(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop the first ``_queued_stop`` and the finisher files over a hand resume."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    real = filing._plan

    def plan_then_resume(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        (lane.queue / f".resume-{tf.JOB}.json").write_text("{}")
        return out

    monkeypatch.setattr(filing, "_plan", plan_then_resume)
    got = _finish(lane, seat)
    assert got["error"] == "queued_meanwhile" and seat.sent == []
    assert lane.broker.records[-1] == ("failed", {"reason": "revise_unchecked: the checklist was refused"})


def test_a_resume_queued_after_the_send_is_finisher_error(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop the second ``_queued_stop`` and the delivery is recorded over a queued run."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    real = filing.versions.file_versions

    def file_then_queue(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        (lane.queue / f"{tf.JOB}.json").write_text("{}")
        return out

    monkeypatch.setattr(filing.versions, "file_versions", file_then_queue)
    got = _finish(lane, seat)
    assert got["error"] == "queued_meanwhile" and seat.sent == ["D1", "N1"]
    assert lane.broker.records[-1][1]["reason"].startswith("finisher_error: ")
    assert not [c for c in lane.broker.client.calls if c["action"] == "delivery_proof_record"]


def test_a_base_changed_answer_is_never_kept(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: keep every ``ok`` answer and the second call still hears ``base_changed``."""
    lane, seat = world
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    real = finish._current
    reads: list[int] = []

    def current(*a: Any, **k: Any) -> dict[str, Any]:
        got = real(*a, **k)
        reads.append(1)
        moved = {**got, "sha256": "0" * 64, "saved_at": "2026-11-30T11:00:00Z"}
        return moved if len(reads) == 1 else got  # one read that disagreed

    monkeypatch.setattr(finish, "_current", current)
    assert _finish(lane, seat)["reasons"][0]["code"] == "base_changed"
    got = _finish(lane, seat)
    assert got["filed"], got


def test_the_kept_answer_is_keyed_to_the_base_it_was_given_against(world: Any) -> None:
    """MUTATION: key the kept answer by (job, edits) alone and the newer base hears the old refusal."""
    lane, seat = world
    reserve = "The responding party reserves every objection stated above."
    seat.blobs["D1"] = _doc(["EXAMPLE RESPONSES", "The responding party states that the visit was ordinary.", reserve])
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    first = finish.handed_sha(lane, tf.JOB)
    assert "old_not_found" in [r["code"] for r in _finish(lane, seat)["reasons"]]
    seat.save_by_hand("D1", tf.BASE)
    finish.inputs(lane, tf.JOB, **tf._kw(seat))
    assert finish.handed_sha(lane, tf.JOB) not in ("", first)
    got = _finish(lane, seat)
    assert got["filed"], got
