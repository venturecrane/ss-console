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

from packs.law_ca.documents import format_check, format_tie
from packs.law_ca.tests.test_format_check import EXAMPLE, SINGLE_EXAMPLE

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


# -- review of #4617 -----------------------------------------------------------------------------------------


def test_a_split_layout_stays_absent_and_only_spacing_and_underline_take_the_rule(tmp_path: Path) -> None:
    """The rule settles what used to hold the job (each role's spacing and underline); a paragraph layout the
    examples split on stays absent, left as drafted and never checked, as before."""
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


def test_the_handover_check_and_the_task_settle_a_split_the_same_way(tmp_path: Path) -> None:
    from packs.general.handover import flow

    files = {"a.docx": EXAMPLE, "b.docx": EXAMPLE, "c.docx": SINGLE_EXAMPLE, "d.docx": SINGLE_EXAMPLE}
    folder = _folder(tmp_path, files, own={"c.docx", "d.docx"})
    by_handover = format_check.firm_uses(flow.examples_in(folder))
    by_task = format_check.firm_uses(format_check.references(folder))
    assert by_handover.settled == by_task.settled and by_handover.decided == by_task.decided
    assert (*SPACING, format_tie.ATTORNEY_OWN) in by_task.decided and by_task.settled[SPACING] == 1.0
