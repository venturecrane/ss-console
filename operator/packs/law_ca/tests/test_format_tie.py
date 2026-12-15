"""A tie in the firm's examples is settled by one rule, and a response is held only to the kinds served (format_tie.py).

The 2026-12-13 readiness sweep held a discovery response ``format_role_ambiguous`` before any paid run: two
examples disagreed on one kind of paragraph, and a request naming no kind of set voted every kind the firm keeps
an example of, served or not. Every example, attorney and request here is invented.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

from packs.law_ca.documents import format_check, format_tie, job, subkinds
from packs.law_ca.tests.test_format_check import EXAMPLE, SINGLE_EXAMPLE
from packs.law_ca.tests.test_format_kinds import KINDS, RFA_BOLD_1, RFA_BOLD_2, SROG_1, _LibraryCtx, _typed
from workrunner.core.registry import load_plugin

SPACING = (format_check.REQUEST_TEXT, format_check.SPACING)


def _dated(data: bytes, when: str) -> bytes:
    """``data`` with the date the document records of itself (its core properties)."""
    core = (
        '<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{when}</dcterms:modified></cp:coreProperties>'
    )
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            z.writestr(info, src.read(info.filename))
        z.writestr("docProps/core.xml", core)
    return out.getvalue()


def _folder(tmp: Path, files: dict[str, bytes], own: set[str]) -> Path:
    """An examples folder as the workspace lays one out, its choice record naming each file's tier."""
    folder = tmp / "examples"
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    record = {"attorney": {"name": "Rowan Example", "source": "matter"},
              "examples": [{"name": n, "set_type": None, "tier": "attorney" if n in own else "firm"} for n in files]}  # fmt: skip
    (folder / "choice.json").write_text(json.dumps(record))
    return folder


def test_a_tie_follows_the_requesting_attorneys_own_examples_where_they_agree(tmp_path: Path) -> None:
    files = {"a.docx": EXAMPLE, "b.docx": EXAMPLE, "c.docx": SINGLE_EXAMPLE, "d.docx": SINGLE_EXAMPLE}
    refs = format_check.references(_folder(tmp_path, files, own={"c.docx", "d.docx"}))
    firm = format_check.firm_uses(refs)
    assert firm.settled[SPACING] == 1.0 and (*SPACING, format_tie.ATTORNEY_OWN) in firm.decided
    assert not firm.unsettled
    # the same files with the other two the attorney's own: the other value, by the same rule
    other = format_check.firm_uses(format_check.references(_folder(tmp_path / "x", files, own={"a.docx", "b.docx"})))
    assert other.settled[SPACING] == 2.0


def test_a_tie_the_attorneys_own_do_not_settle_follows_the_newest_example(tmp_path: Path) -> None:
    files = {
        "a.docx": _dated(EXAMPLE, "2026-11-30T09:00:00Z"),
        "b.docx": _dated(SINGLE_EXAMPLE, "2025-03-01T09:00:00Z"),
    }
    firm = format_check.firm_uses(format_check.references(_folder(tmp_path, files, own=set())))
    assert (
        firm.settled[SPACING] == 2.0 and (*SPACING, format_tie.NEWEST) in firm.decided
    )  # the newer, though listed first
    flipped = {
        "a.docx": _dated(EXAMPLE, "2024-01-01T09:00:00Z"),
        "b.docx": _dated(SINGLE_EXAMPLE, "2026-12-01T09:00:00Z"),
    }
    assert format_check.firm_uses(format_check.references(_folder(tmp_path / "y", flipped, own=set()))).settled[
        SPACING
    ] == 1.0  # fmt: skip


def test_the_writer_and_the_checks_read_the_same_settled_value() -> None:
    examples = [format_tie.Example(EXAMPLE, own=True), format_tie.Example(SINGLE_EXAMPLE)]
    assert format_check.firm_uses(examples).settled[SPACING] == format_check.firm_uses(list(examples)).settled[SPACING]


def test_the_note_names_each_settled_role_and_its_rule() -> None:
    lines = format_tie.why([(format_check.REQUEST_TEXT, format_check.SPACING, format_tie.NEWEST)])
    assert lines == ["The spacing of the request text followed the newest example."]
    assert job.notes_of(KINDS / "discovery_responses")[format_tie.NOTE] == format_tie.NOTE_TEXT  # every kind's note


# -- a response is held only to the kinds served -------------------------------------------------------------

SROG_TIE = [SROG_1, _typed("SPECIAL INTERROGATORY", 4, rpr="<w:rPr><w:b/></w:rPr>")]  # one underlined, one bold


class _ServedCtx(_LibraryCtx):
    """The library step's ctx over a matter whose served papers are ``served`` (one text file each), or none."""

    def __init__(self, tmp: Path, ask: str, examples: list[bytes], served: dict[str, str] | None) -> None:
        tmp.mkdir(parents=True, exist_ok=True)
        super().__init__(tmp, ask, examples)
        self.served = served
        if served is not None:
            (tmp / "matter_files").mkdir()
            for name in served:
                (tmp / "matter_files" / name).write_text("served")

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "matter_files" and self.served is None:
            raise RuntimeError("the matter's files cannot be read")
        if target == "file_text":
            return {"text": (self.served or {})[query["file"]]}
        return super().read(target, query)


def _responses_library(tmp: Path, ask: str, examples: list[bytes], served: dict[str, str] | None) -> Any:
    j = load_plugin(KINDS / "discovery_responses" / "plugin.py", "_format_tie_responses").JOB
    return j.run_step("library", _ServedCtx(tmp, ask, examples, served))


def test_a_response_naming_no_kind_is_voted_only_on_the_kinds_served(tmp_path: Path) -> None:
    examples = [*SROG_TIE, RFA_BOLD_1, RFA_BOLD_2]
    served = {"Requests for Admission, Set One.pdf": "REQUEST FOR ADMISSION NO. 1: Admit the light was red.\n"}
    done = _responses_library(tmp_path / "a", "Please respond to the discovery served.", examples, served)
    assert isinstance(done, job.Done) and "format_decided" not in done.result  # the unserved kind's tie is no vote
    assert subkinds.served_kinds(_ServedCtx(tmp_path / "b", "", examples, served)) == {"requests_for_admission"}


def test_served_kinds_that_cannot_be_read_vote_every_kind_as_before(tmp_path: Path) -> None:
    examples = [*SROG_TIE, RFA_BOLD_1, RFA_BOLD_2]
    done = _responses_library(tmp_path, "Please respond to the discovery served.", examples, served=None)
    assert isinstance(done, job.Done) and done.result["format_decided"]  # every group voted, the tie settled
    assert subkinds.served_kinds(_ServedCtx(tmp_path / "b", "", examples, None)) is None


def test_a_request_that_names_its_kind_is_voted_on_that_kind_whatever_was_served(tmp_path: Path) -> None:
    served = {"Requests for Admission, Set One.pdf": "REQUEST FOR ADMISSION NO. 1: Admit it.\n"}
    done = _responses_library(
        tmp_path, "Please respond to the special interrogatories.", [*SROG_TIE, RFA_BOLD_1], served
    )
    assert isinstance(done, job.Done) and done.result["format_decided"]


# -- review of #4617 -----------------------------------------------------------------------------------------


def test_a_split_layout_stays_absent_and_only_spacing_and_underline_take_the_rule(tmp_path: Path) -> None:
    """The rule settles what used to hold the job (each role's spacing and underline); a paragraph layout the
    examples split on stays absent, left as drafted and never checked (format_apply), as before."""
    firm = format_check.firm_uses([EXAMPLE, SINGLE_EXAMPLE])
    assert SPACING in firm.settled and any(d[:2] == SPACING for d in firm.decided)
    assert "line" not in firm.layout.get(format_check.REQUEST_TEXT, {})  # split: never written by the rule
    agreed = format_check.firm_uses([EXAMPLE, EXAMPLE, SINGLE_EXAMPLE])
    assert "line" in agreed.layout.get(format_check.REQUEST_TEXT, {})  # a majority writes it, as before


def test_the_rule_chooses_only_among_the_values_tied_for_the_most_examples() -> None:
    plain = [format_tie.Example(b"") for _ in range(5)]
    cast = [(2.0, 0), (2.0, 1), (1.0, 2), (1.0, 3), (1.5, 4)]  # the newest example holds a minority value
    assert format_tie.decide(cast, plain) == (1.0, format_tie.NEWEST)  # the newest of the tied, never 1.5
    own = [format_tie.Example(b"", own=i in (2, 4)) for i in range(5)]  # the attorney's own: one tied, one minority
    assert format_tie.decide(cast, own) == (1.0, format_tie.ATTORNEY_OWN)
    only_minority = [format_tie.Example(b"", own=i == 4) for i in range(5)]
    assert format_tie.decide(cast, only_minority)[0] in (2.0, 1.0)


def test_the_handover_check_and_the_job_settle_a_split_the_same_way(tmp_path: Path) -> None:
    from packs.general.handover import flow

    files = {"a.docx": EXAMPLE, "b.docx": EXAMPLE, "c.docx": SINGLE_EXAMPLE, "d.docx": SINGLE_EXAMPLE}
    folder = _folder(tmp_path, files, own={"c.docx", "d.docx"})

    class _Ctx:
        def inputs(self) -> dict[str, Any]:
            return {"matter": "M-1"}

        def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
            return {"path": str(folder)}

    by_handover = format_check.firm_uses(flow._examples(_Ctx()))  # type: ignore[arg-type]
    by_job = format_check.firm_uses(format_check.references(folder))
    assert by_handover.settled == by_job.settled and by_handover.decided == by_job.decided
    assert (*SPACING, format_tie.ATTORNEY_OWN) in by_job.decided and by_job.settled[SPACING] == 1.0


def test_the_format_proof_marks_the_attorneys_own_as_the_job_does(tmp_path: Path) -> None:
    from workrunner_adapters import format_proof

    finals = [
        format_proof.Final("x", EXAMPLE, None, "rowan example"),
        format_proof.Final("y", SINGLE_EXAMPLE, None, None),
    ]
    _tier, mine = format_proof.tier_of(finals, None, "rowan example")
    assert [getattr(e, "own", False) for e in mine] == [True]
    _tier, firms = format_proof.tier_of(finals, None, None)
    assert [getattr(e, "own", False) for e in firms] == [False]


def test_the_notes_sentence_claims_only_what_is_sourced() -> None:
    text = format_tie.NOTE_TEXT
    assert "\u2014" not in text and "every document" not in text and "one kind" not in text
