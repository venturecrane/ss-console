"""A change to a filed demand letter is made in the letter's own file (2026-12-04).

The demand lane files the letter; a wording change asked afterwards is the
drafting lane's revision of that file (``document_class: demand_letter``, a
revise-only class): the asked paragraph changes, every other paragraph stays as
filed, and the result is filed as the file's new version, under the revise
cap. Every name, number and amount is invented.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

import test_drafting_revise as T
from test_drafting_revise import renderer  # noqa: F401  (the fixture)

LETTER = """Example Insurance Company

RE: Our client Pat Example; your insured Lee Sample

Dear Adjuster:

This firm represents Pat Example for injuries from the collision of March 3, 2024.

Ms. Example was treated at Exampletown General. Her medical specials total $49,300.00.

We demand the policy limits of $100,000.00 to resolve this claim. This offer is open for thirty days.

Sincerely,

Example Attorney
"""
REQUEST = 'In the demand letter please change "open for thirty days" to "open for twenty days".'
KEY = {
    "items": [
        {
            "id": "c1",
            "quote": 'change "open for thirty days" to "open for twenty days"',
            "kind": "replace_text",
            "target": "document",
            "params": {"old": "open for thirty days", "new": "open for twenty days"},
        }
    ]
}


def _paragraphs(data: bytes) -> list[str]:
    import docx

    return [p.text for p in docx.Document(io.BytesIO(data)).paragraphs]


def _run(tmp_path: Path, filed: bytes, envelope_over: dict | None = None, key: dict | None = None):
    from drafting_testkit import envelope
    from jobs_testkit import PRICING

    from jobs.drafting.revise.run import ReviseRun

    seat = T.RunSeat({"draft-0001": filed})
    files = [
        {
            "role": "draft",
            "file_id": "draft-0001",
            "name": "Demand - 100001.docx",
            "size": len(filed),
            "sha256": hashlib.sha256(filed).hexdigest(),
        }
    ]
    jd = tmp_path / "jobs" / "01JBBBBBBBBBBBBBBBBBBBBBBB"
    jd.mkdir(parents=True)
    env = {
        **envelope(job_id=jd.name),
        "document_class": "demand_letter",
        "request_text": REQUEST,
        "slug": "example",
        "month_cents_used": 0,
        "allowance_remaining": 0,
        "revise": {**T.REVISE, "files": files},
        **(envelope_over or {}),
    }
    (jd / "job.json").write_text(json.dumps(env))
    (tmp_path / "pricing.json").write_text(json.dumps(PRICING))
    client = T.RunClient(T.scripted_edit(), T.scripted_read(), key or KEY)
    run = ReviseRun(
        jd,
        inputs_dir=str(tmp_path / "inputs"),
        pricing=str(tmp_path / "pricing.json"),
        seat_factory=lambda: seat,
        client=client,
        log=lambda *_: None,
    )
    return run, run.run(), seat, client


def test_a_wording_change_to_a_filed_demand_letter_files_its_new_version(tmp_path, renderer) -> None:
    """FALSIFIER: drop ``demand_letter`` from ``REVISE_ONLY_CLASSES`` and the job is refused at its envelope."""
    filed = renderer(LETTER, tmp_path / "filed.docx").read_bytes()
    run, verdict, seat, client = _run(tmp_path, filed)
    assert verdict.outcome == "delivered", (verdict.stage, verdict.reason)
    before, after = _paragraphs(filed), _paragraphs(seat.files["draft-0001"][-1])
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert len(changed) == 1 and "open for twenty days" in changed[0][1]  # one paragraph, every other kept
    assert run.limits.cap_usd <= 10.0  # the revise cap, never a demand's
    assert "draft" not in client.stages  # no new letter was drafted


def test_a_letter_with_no_headings_is_one_section_the_change_can_name() -> None:
    """FALSIFIER: drop the headless branch in ``sections.find`` and nothing in a letter can be named."""
    from jobs.drafting.revise import sections

    found = sections.find(sections.split(LETTER), "document")
    assert len(found) == 1 and "open for thirty days" in found[0].body


def test_the_drafting_lane_takes_a_demand_letter_only_as_a_revision(tmp_path) -> None:
    from drafting_testkit import envelope

    from jobs.drafting.job import DraftingJobError, parse

    base = {**envelope(), "month_cents_used": 0, "allowance_remaining": 0}
    with pytest.raises(DraftingJobError, match="document_class"):
        parse({**base, "document_class": "demand_letter"}, tmp_path)
    try:
        parse({**base, "document_class": "demand_letter", "revise": dict(T.REVISE)}, tmp_path)
    except DraftingJobError as exc:  # the class passed; any later field is the testkit's
        assert "document_class" not in str(exc)


def test_a_letter_the_demand_lane_rendered_is_revised_in_place(tmp_path, renderer) -> None:
    """The demand lane's own house file (banner, tables, signature): the change
    lands in its one paragraph and the base round-trip holds."""
    from demand_testkit import DRAFT, SIGNATURE, make_reference

    from jobs.demand import house

    ref = tmp_path / "ref.docx"
    make_reference(ref)
    body = DRAFT.split("=== ATTORNEY NOTES ===", 1)[0]
    path, _ = house.render(
        body, ref, tmp_path / "house", signature=SIGNATURE, signer_title="Attorney at Law", author="Example"
    )
    filed = path.read_bytes()
    key = {
        "items": [
            {
                "id": "c1",
                "quote": 'say "is identified" for "is named"',
                "kind": "replace_text",
                "target": "document",
                "params": {"old": "is named in the carrier", "new": "is identified in the carrier"},
            }
        ]
    }
    over = {"request_text": 'Say "is identified" for "is named".'}
    _r, verdict, seat, _c = _run(tmp_path, filed, over, key)
    assert verdict.outcome == "delivered", (verdict.stage, verdict.reason)
    before, after = _paragraphs(filed), _paragraphs(seat.files["draft-0001"][-1])
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert len(changed) == 1 and "is identified in the carrier" in changed[0][1]


def test_a_demand_letter_revision_runs_the_in_place_reviser() -> None:
    from jobs.drafting.revise.propounded_run import runner_for
    from jobs.drafting.revise.run import ReviseRun

    assert runner_for(dict(T.REVISE), "demand_letter") is ReviseRun


def test_the_checklist_ask_for_a_letter_with_no_headings_names_the_whole_document() -> None:
    """A letter's bold lines are not headings: the ask must name the one target code accepts."""
    from jobs.drafting.revise import checklist, sections

    ask = checklist.user(REQUEST, sections.split(LETTER))
    assert "- document (no section headings" in ask.split("THE BRIEF'S SECTION TITLES:\n", 1)[1]
