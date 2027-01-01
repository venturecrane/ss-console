"""A drafted document's sections and tables against the firm's papers (document_deliverables/support/result_structure.py).

Every document, name, address and quote is invented. Most tests stand the pure comparison
(packs/law_ca/documents/structure.py) in with a fake that returns the differences a test names, so what is judged
here is this module's own: what is compared, how a difference becomes a finding, a departure, the signer, the replay.
The last tests run the real comparison when it is in the tree."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from packs.law_ca.tests import test_format_named as docs
from document_deliverables.support import (
    result_check,
    result_format,
    result_structure as rs,
    result_structure_replay as replay,
)

ROW = {"id": "owed-1", "matter_id": "m-1", "document_class": "mediation_brief"}
FIRM = "keeper@lamps.invalid"
OURS = "operator@lamps.invalid"
ASKED = "please leave out the section on the orchard wall this time"
CODES = ("section_added", "section_missing", "section_reordered", "section_renamed", "table_missing",
         "table_columns_differ", "table_rows_keyed_differently", "unreadable")  # fmt: skip


class Diff(NamedTuple):
    code: str
    section: str | None = None
    table: int | None = None
    say: str = "invented difference"
    paragraph: int | None = None
    soft: bool = False


class Fake:
    """The comparison, standing in: each draft's differences as the test sets them, a rule soft on one paper."""

    def __init__(self) -> None:
        self.diffs: list[Diff] = []
        self.calls: list[dict[str, Any]] = []
        self.CODES = CODES
        self.same_is_none = False  # a draft that is one of the rule's papers differs in nothing
        self.heads: dict[bytes, list[str]] = {}  # each paper's headings, by its bytes: "the wall" when not set
        self.Unreadable = ValueError

    @staticmethod
    def heading_name(text: str) -> str:
        return " ".join(text.casefold().split())

    @staticmethod
    def held_share(outline: Any, rule: Any) -> float:
        heads = {sec.heading.name for sec in outline.sections}
        return len(heads & set(rule.fixed)) / len(rule.fixed)

    def _heads(self, data: bytes) -> list[str]:
        return self.heads.get(data, ["the wall"])

    def outline(self, data: bytes) -> Any:
        if not data.startswith(b"PK"):
            raise ValueError("not a Word file")
        return SimpleNamespace(sections=[SimpleNamespace(heading=SimpleNamespace(name=h)) for h in self._heads(data)],
                               raw=[])  # fmt: skip

    def rule(self, base: bytes | None, examples: list[bytes]) -> Any:
        refs = len(examples) + (base is not None)
        papers = [*examples, *([base] if base is not None else [])]
        fixed = tuple(sorted(set.intersection(*(set(self._heads(p)) for p in papers)))) if papers else ()
        return SimpleNamespace(soft=refs == 1, references=refs, base=base, examples=list(examples), fixed=fixed,
                               tables=())  # fmt: skip

    def differences(self, draft: bytes, rule: Any, live: bytes | None = None) -> list[Diff]:
        self.calls.append({"live": live, "rule": rule})
        if self.same_is_none and draft in [*rule.examples, rule.base]:
            return []
        return [d._replace(soft=d.soft or rule.soft) for d in self.diffs]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    f = Fake()
    monkeypatch.setattr(rs, "_structure", lambda: f)
    return f


EXAMPLE = docs.REFERENCE  # signed "Orla Fenwick"
UNSIGNED = docs.made(docs.letter(signing=docs.line("Yours in good order,"), table=""))  # the charges name her too


def _home(tmp_path: Path, *, examples: int = 2, own: bool = False, signer: str = "Orla Fenwick",
          home: Path | None = None) -> Path:  # fmt: skip
    home = home or tmp_path / "workrunner" / "owed-1"
    folder = home / "library" / "mediation_brief" / "examples"
    folder.mkdir(parents=True)
    for n in range(examples):
        (folder / f"example {n + 1}.docx").write_bytes(EXAMPLE if n == 0 else docs.made(docs.letter(address=2)))
    tier = "attorney" if own else "firm"
    choice = {"attorney": {"name": signer, "key": "a-1"},
              "examples": [{"name": f"example {n + 1}.docx", "tier": tier} for n in range(examples)]}  # fmt: skip
    (folder / "choice.json").write_text(json.dumps(choice))
    return home


def _request(home: Path, *, request: str = "", thread: list[tuple[str, str]] = (), after: list[str] = ()) -> None:
    folder = home / "inputs" / "request"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "request.txt").write_text(f"From: Keeper <{FIRM}>\nReceived: 2031-03-03\nSubject: brief\n\n{request}\n")
    said = [f"From: {who}\nReceived: 2031-03-04\nSubject: re\n\n{text}" for who, text in thread]
    (folder / "thread.txt").write_text("\n\n---\n\n".join(said) + "\n")
    (home / "thread").mkdir(exist_ok=True)
    msgs = [{"sender": FIRM, "received_at": "2031-03-05", "text": t} for t in after]
    (home / "thread" / "after-claim.json").write_text(json.dumps({"requester": FIRM, "messages": msgs}))


def _codes(got: list[dict[str, Any]]) -> list[str]:
    return [f["code"] for f in got]


def test_a_difference_the_firms_papers_agree_on_refuses_by_its_own_code(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: treat every difference as a format line and the invented section passes on the second run."""
    fake.diffs = [Diff("section_added", section="Orchard History"), Diff("table_rows_keyed_differently", table=1)]
    got = rs.findings(_home(tmp_path), ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert _codes(got.findings) == ["section_added", "table_rows_keyed_differently"]
    assert got.findings[0]["section"] == "Orchard History" and got.findings[1]["table"] == 1
    assert got.findings[0]["reference"].startswith("mediation_brief/") and got.references == 2 and not got.soft
    assert all(f["say"].endswith(rs.HARD_SAY) for f in got.findings)  # the only way past is said with the refusal


def test_one_paper_makes_a_soft_rule_said_as_a_format_line(tmp_path: Path, fake: Fake) -> None:
    fake.diffs = [Diff("section_missing", section="Damages")]
    got = rs.findings(_home(tmp_path, examples=1), ROW, [("Brief.docx", EXAMPLE, None)], {})
    (line,) = got.findings
    assert line["code"] == result_format.FORMAT_DIFFERS and line["part"] == "structure" and got.soft
    assert line["differences"] == ["invented difference"]


def test_no_library_for_the_kind_is_one_note(tmp_path: Path, fake: Fake) -> None:
    home = tmp_path / "workrunner" / "owed-1"
    home.mkdir(parents=True)
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert got.findings == [] and _codes(got.notes) == ["no_firm_example_of_this_kind"] and fake.calls == []
    got = rs.findings(home, {"id": "owed-1"}, [("Brief.docx", EXAMPLE, None)], {})  # a row naming no kind
    assert got.findings == [] and _codes(got.notes) == [rs.NO_LIBRARY] and fake.calls == []


def test_a_row_of_any_kind_is_compared_and_an_exhibit_is_not(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    fake.diffs = [Diff("section_added", section="X")]
    other = {"id": "owed-1", "matter_id": "m-1"}  # a row naming no kind: its paper carries the slot's sections
    assert _codes(rs.findings(home, other, [("Brief.docx", EXAMPLE, None)], {}).findings) == ["section_added"]
    assert rs.findings(home, ROW, [("Exhibit 3.docx", EXAMPLE, None)], {}).findings == []


def test_a_revision_is_compared_against_its_live_file_and_its_signer_is_not_judged(tmp_path: Path, fake: Fake) -> None:
    live = docs.made(docs.letter(address=1))
    got = rs.findings(_home(tmp_path, own=True), ROW, [("Brief.docx", UNSIGNED, live)], {})
    assert fake.calls[0]["live"] == live and got.findings == [] and got.notes == []


def _declare(home: Path, quote: str, **more: Any) -> dict[str, Any]:
    entry = {"file": "Brief.docx", "code": "section_missing", "section": "The Wall", "asked": quote, **more}
    return {"departs": [entry]}


def test_a_departure_quoting_the_firm_is_a_note(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    _request(home, request="Hi,\n" + ASKED.replace(" the ", "\nthe ") + "\nThanks")  # wrapped as mail wraps it
    fake.diffs = [Diff("section_missing", section="THE WALL")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, f"“{ASKED.title()}”"))
    assert got.findings == [] and _codes(got.notes) == [rs.DECLARED]


def test_a_later_firm_message_counts_and_a_firm_reply_counts_only_above_its_quote(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    _request(home, thread=[(f"Keeper <{FIRM}>", f"Yes, {ASKED}.\n\nOn Tue someone wrote:\n> the old words")])
    fake.diffs = [Diff("section_missing", section="The Wall")]
    assert rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, ASKED)).findings == []
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, "the old words are here"))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"]
    after = _home(tmp_path / "b")
    _request(after, after=[f"and {ASKED}"])
    assert rs.findings(after, ROW, [("Brief.docx", EXAMPLE, None)], _declare(after, ASKED)).findings == []


def test_a_quote_found_only_in_our_own_message_refuses(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: read the whole thread and the lead could quote its own message as the firm's ask."""
    home = _home(tmp_path)
    _request(home, request="Draft the brief.", thread=[(f"Operator <{OURS}>", f"Shall we {ASKED}?")])
    fake.diffs = [Diff("section_missing", section="The Wall")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, ASKED))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"]
    assert "no message the firm sent" in got.findings[0]["say"]
    assert ASKED.split()[1] not in json.dumps(got.findings)  # nothing of the lead's quote is written


def test_a_quote_too_short_refuses_and_one_matching_nothing_is_a_note(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    _request(home, request=ASKED)
    fake.diffs = [Diff("section_missing", section="The Wall")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, "leave out"))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"] and "shorter" in got.findings[0]["say"]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, ASKED, section="Another Part"))
    assert _codes(got.findings) == ["section_missing"] and _codes(got.notes) == [rs.UNMATCHED]


def test_a_missing_signer_is_a_note_never_a_refusal_even_on_their_own_example(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: refuse it and 2 rows the firm accepted (a brief, a checklist) would have been sent back."""
    got = rs.findings(_home(tmp_path, own=True), ROW, [("Brief.docx", UNSIGNED, None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.SIGNER] and got.notes[0]["signer"] == "Orla Fenwick"
    assert rs.SIGNER not in rs.codes()
    assert rs.findings(_home(tmp_path / "b", own=True), ROW, [("Brief.docx", EXAMPLE, None)], {}).findings == []


def test_another_attorneys_example_makes_the_missing_signer_a_note(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path, signer="Tamsin Reeve")
    (home / "library" / "attorney-marks.json").write_text(
        json.dumps([{"name": "Orla Fenwick", "names": ["Orla Fenwick"]}])
    )
    got = rs.findings(home, ROW, [("Brief.docx", UNSIGNED, None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.SIGNER]


CHECKLIST = docs.made("".join(docs.line(f"Item {n}: keep the lamp lit", font="Arial", size="18") for n in range(9)))


SENTENCE = "please keep the brief short and plain for the mediator this time"


def test_a_quote_is_found_on_whole_words_only(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: a plain substring match finds "lease keep the brief" inside "please keep the brief"."""
    home = _home(tmp_path)
    _request(home, request=f"{SENTENCE}, and the wall part can go.")
    fake.diffs = [Diff("section_missing", section="The Wall")]
    clipped = SENTENCE[1:] + ", and the wall"
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, clipped))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, SENTENCE + ", and the wall"))
    assert got.findings == []


def test_a_firm_sentence_waives_only_the_section_its_paragraph_names(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER (second review): any words the firm wrote waived any difference. The words must be a sentence of the
    firm's and their paragraph must name the section; a paragraph apart does not name it."""
    home = _home(tmp_path)
    _request(home, request=f"{SENTENCE}, and the wall part can go.\n\nThe lamps stay as they were.")
    fake.diffs = [Diff("section_missing", section="The Wall")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, SENTENCE))
    assert got.findings == [] and _codes(got.notes) == [rs.DECLARED]  # "wall" is in the quote's paragraph
    fake.diffs = [Diff("section_missing", section="The Keeper")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, SENTENCE, section="The Keeper"))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"] and "do not name" in got.findings[0]["say"]
    fake.diffs = [Diff("section_missing", section="The Lamps")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, SENTENCE, section="The Lamps"))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"]  # named, but in another paragraph


def test_one_entry_waives_one_table_and_a_tables_header_words_name_it(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: match an entry with no section to every difference with none, and one entry waives every table of
    the opening; let it waive more than one, and the second table is never said."""
    home = _home(tmp_path)
    _request(home, request=f"{SENTENCE}; drop the charges table, nobody reads it.")
    fake.diffs = [Diff("table_missing", section="", table=0), Diff("table_missing", section="", table=1)]
    tables = (SimpleNamespace(section="", ordinal=0, header=("Charges", "Amount")),
              SimpleNamespace(section="", ordinal=1, header=("Visits", "Date")))  # fmt: skip
    real_rule = fake.rule
    fake.rule = lambda base, examples: SimpleNamespace(**{**vars(real_rule(base, examples)), "tables": tables})
    entry = {"file": "Brief.docx", "code": "table_missing", "section": "", "table": 0, "asked": SENTENCE}
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {"departs": [entry, dict(entry)]})
    assert _codes(got.notes) == [rs.DECLARED, rs.UNMATCHED]  # the copy matches nothing left to waive
    assert [(f["code"], f.get("table")) for f in got.findings] == [("table_missing", 1)]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {"departs": [entry | {"table": 1}]})
    assert _codes(got.findings) == ["table_missing", rs.NOT_ASKED, "table_missing"]  # "visits" is not named
    # The lead writes the entry from the finding it was given: the first table (0) is named there, so it matches.
    first = {"file": "Brief.docx", "asked": SENTENCE} | {k: got.findings[0][k] for k in ("code", "section", "table")
                                                          if k in got.findings[0]}  # fmt: skip
    assert first["table"] == 0
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {"departs": [first]})
    assert [(f["code"], f["table"]) for f in got.findings] == [("table_missing", 1)] and _codes(got.notes) == [
        rs.DECLARED
    ]


def test_quoted_history_in_a_later_ask_and_the_received_mail_is_never_the_firms(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: read also.txt and the received mail whole, and a reply of ours the firm quoted back counts."""
    home = _home(tmp_path)
    _request(home, request="Draft the brief.", after=[f"Fine.\n\nOn Mon the Operator wrote:\n{ASKED}"])
    (home / "inputs" / "request" / "also.txt").write_text(f"Email: ref-1\n\nThanks.\n> {ASKED}\n")
    fake.diffs = [Diff("section_missing", section="The Wall")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, ASKED))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"]
    (home / "inputs" / "request" / "also.txt").write_text(f"Email: ref-1\n\n{ASKED}\n")
    assert rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, ASKED)).findings == []


def _two_slots(tmp_path: Path) -> Path:
    """The row's kind with two finished papers, and another kind laid out with its base only and no example."""
    home = _home(tmp_path)
    other = home / "library" / "case_checklist"
    (other / "examples").mkdir(parents=True)
    (other / "base").mkdir()
    (other / "base" / "form.docx").write_bytes(CHECKLIST)
    (other / "others").mkdir()
    (other / "others" / "colleague.docx").write_bytes(EXAMPLE)
    return home


def test_a_slot_with_only_a_base_is_a_reference_and_the_nearest_slot_is_compared(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: compare with result_format's example folders only and a paper of the base-only kind is compared
    with the row kind's examples, or with nothing (the delivered row the check was built for, refs=0)."""
    home = _two_slots(tmp_path)
    assert home / "library" / "case_checklist" / "base" in rs.references(home, ROW)
    assert not any("others" in p.parts for p in rs.references(home, ROW))
    fake.diffs, fake.same_is_none = [Diff("section_missing", section="The Wall")], True
    fake.heads[CHECKLIST] = ["items", "signatures"]  # the checklist's own headings, none of the brief's
    got = rs.findings(home, ROW, [("Checklist.docx", CHECKLIST, None)], {})
    assert (got.slot, got.references, got.soft, got.findings) == ("case_checklist", 1, True, [])
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert (got.slot, got.references, got.soft, got.findings) == ("mediation_brief", 2, False, [])


def _headed(*heads: str) -> bytes:
    """An invented checklist: each heading bold and underlined, two lines under it, set unlike the letters."""
    part = "".join(docs.line(h, docs.B, docs.U, font="Arial") + docs.BLANK
                   + docs.line(f"Keep the {h.lower()} lamp lit and the orchard gate shut.", font="Arial") + docs.BLANK
                   + docs.line(docs.OTHER, font="Arial") + docs.BLANK for h in heads)  # fmt: skip
    return docs.made(part)


def test_real_comparison_holds_a_base_only_kinds_paper_and_notes_a_paper_of_neither_kind(tmp_path: Path) -> None:
    _real()
    home = _two_slots(tmp_path)
    form = _headed("ITEMS", "WITNESSES", "SIGNATURES", "FILING")
    (home / "library" / "case_checklist" / "base" / "form.docx").write_bytes(form)
    got = rs.findings(home, ROW, [("Checklist.docx", form, None)], {})
    assert (got.slot, got.references, got.soft, got.findings, got.share) == ("case_checklist", 1, True, [], 1.0)
    short = _headed("ITEMS", "WITNESSES", "SIGNATURES")
    got = rs.findings(home, ROW, [("Checklist.docx", short, None)], {})
    assert got.slot == "case_checklist" and [f["code"] for f in got.findings] == ["format_differs"]
    letter = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None), ("Map.docx", MAP, None)], {})
    assert (letter.each[0].slot, letter.findings) == ("mediation_brief", [])
    assert _codes(letter.each[1].notes) == [rs.NOT_KIND]


def test_an_unreadable_draft_is_a_note_never_a_crash(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    got = rs.findings(home, ROW, [("Brief.docx", b"not a word file", None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.NO_EXAMPLE]
    fake.diffs = [Diff("unreadable")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.UNREADABLE]


def _delivered(root: Path, rid: str, *papers: tuple[str, bytes], library: bool = True) -> Path:
    final = _home(root, home=root / f"row-{rid}") if library else root / f"row-{rid}"
    files = []
    for name, data in papers:
        sha = hashlib.sha256(data).hexdigest()
        (final / "checked" / sha).mkdir(parents=True, exist_ok=True)
        (final / "checked" / sha / name).write_bytes(data)
        files.append({"name": name, "sha256": sha, "kind": "new"})
    (final / "staged").mkdir(parents=True)
    staged = {"matter_id": "m-1", "library": [{"kind": "mediation_brief"}], "files": files}
    (final / "staged" / "staged.json").write_text(json.dumps(staged))
    (final / ".DELIVERED").write_text("2031-03-03\n")
    return final


LINE = re.compile(
    r"^(ROW [A-Za-z0-9_-]+ [a-z_.-]+ refs=\d+ soft=[01] share=\d\.\d\d( [a-z_]+=\d+)*|TOTAL [a-z_]+=\d+)$"
)


def test_replay_prints_ids_kinds_codes_and_counts_only(tmp_path: Path, fake: Fake, capsys) -> None:
    root = tmp_path / "workrunner"
    _delivered(root, "a1", ("Orchard Brief 03-03.docx", EXAMPLE), ("Exhibit 2 Orchard Map.docx", EXAMPLE))
    _delivered(root, "b2", ("Orchard Brief.docx", UNSIGNED))
    _delivered(root, "c3", ("Orchard Brief.docx", EXAMPLE), library=False)
    fake.diffs = [Diff("section_added", section="Orchard History")]
    assert rs.main(["replay", str(root)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out and all(LINE.match(x) for x in out), out
    rows = [x for x in out if x.startswith("ROW")]
    assert rows == ["ROW row-a1 mediation_brief refs=2 soft=0 share=1.00 section_added=1",
                    "ROW row-a1 none refs=0 soft=0 share=0.00",
                    "ROW row-b2 mediation_brief refs=2 soft=0 share=1.00 section_added=1",
                    "ROW row-c3 none refs=0 soft=0 share=0.00 no_firm_example_of_this_kind=1"]  # fmt: skip
    assert "TOTAL section_added=2" in out
    assert not any(w in "\n".join(out) for w in ("Orchard", "History", "Fenwick", "Brief"))
    assert rs.main(["replay", str(root), "--row", "row-b2"]) == 0
    assert [x for x in capsys.readouterr().out.splitlines() if x.startswith("ROW")][0].startswith("ROW row-b2 ")


def test_held_lists_open_rows_refused_by_a_structure_code(tmp_path: Path, fake: Fake, capsys) -> None:
    root = tmp_path / "workrunner"
    for rid, doc in {
        "r1": {"ok": False, "findings": [{"code": "section_added"}, {"code": "ssn_in_file"}]},
        "r2": {"ok": False, "findings": [{"code": "format_differs", "part": "structure"}]},
        "r3": {"ok": False, "findings": [{"code": "format_differs", "part": "format"}]},
        "r4": {"ok": True, "findings": []},
    }.items():
        (root / rid).mkdir(parents=True)
        (root / rid / "check.json").write_text(json.dumps(doc))
    done = root / "r5"
    done.mkdir()
    (done / "check.json").write_text(json.dumps({"ok": False, "findings": [{"code": "signer_not_named"}]}))
    (done / ".DELIVERED").write_text("x\n")
    for rid, age in (("r6", 3600), ("r7", replay.PASSED_DAYS * 86400 + 60)):  # filed past one: lately, long ago
        (root / rid).mkdir()
        doc = {"ok": True, "findings": [], "notes": [{"code": rs.PASSED, "was": "section_missing"}]}
        (root / rid / "check.json").write_text(json.dumps(doc))
        (root / rid / ".DELIVERED").write_text("x\n")
        os.utime(root / rid / ".DELIVERED", (time.time() - age, time.time() - age))
    (root / "r8").mkdir()  # closed another way (hand_closed): its last refusal waits for nothing
    (root / "r8" / "check.json").write_text(json.dumps({"ok": False, "findings": [{"code": "section_added"}]}))
    (root / "r8" / "closed.json").write_text("{}")
    assert rs.main(["held", str(root)]) == 0
    assert capsys.readouterr().out.splitlines() == ["STRUCTURE r1 section_added", "STRUCTURE r2 format_differs",
                                                    "STRUCTURE r6 passed_over", "STRUCTURELISTED"]  # fmt: skip


def test_held_lists_a_paper_compared_with_nothing_for_want_of_its_kind_as_a_stock_gap(tmp_path: Path, capsys) -> None:
    """FALSIFIER: list refusals only and a request whose own kind the library holds none of passes unseen by SMD."""
    root = tmp_path / "workrunner"
    gap = {"code": "no_firm_example_of_this_kind", "file": "Petition.docx", "slot": "harbor_petition", "say": "x"}
    for rid, delivered, age in (("g1", False, 0), ("g2", True, 3600), ("g3", True, replay.PASSED_DAYS * 86400 + 60)):
        (root / rid).mkdir(parents=True)
        (root / rid / "check.json").write_text(json.dumps({"ok": True, "findings": [], "notes": [gap]}))
        if delivered:
            (root / rid / ".DELIVERED").write_text("x\n")
            os.utime(root / rid / ".DELIVERED", (time.time() - age, time.time() - age))
    (root / "g4").mkdir()
    bad = {**gap, "slot": "two words"}
    (root / "g4" / "check.json").write_text(json.dumps({"ok": True, "findings": [], "notes": [bad]}))
    assert rs.main(["held", str(root)]) == 0
    assert capsys.readouterr().out.splitlines() == ["STOCKGAP g1 harbor_petition", "STOCKGAP g2 harbor_petition",
                                                    "STRUCTURELISTED"]  # fmt: skip


# -- the real comparison, when it is in the tree -------------------------------------------------------------------


def _real() -> Any:
    return pytest.importorskip("packs.law_ca.documents.structure", reason="the comparison is built beside this module")


def test_real_comparison_refuses_an_added_section_the_examples_agree_against(tmp_path: Path) -> None:
    s = _real()
    added = docs.line(docs.SENTENCE) + docs.BLANK + docs.line("ORCHARD HISTORY", docs.B, docs.U) + docs.BLANK
    draft = docs.made(docs.letter(body=docs.line(docs.SENTENCE) + docs.BLANK + docs.line("THE WALL", docs.B, docs.U)
                                  + docs.BLANK + docs.line(docs.OTHER) + docs.BLANK + added + docs.CHARGES))  # fmt: skip
    got = rs.findings(_home(tmp_path), ROW, [("Brief.docx", draft, None)], {})
    assert "section_added" in _codes(got.findings) and set(_codes(got.findings)) <= set(s.CODES)
    assert got.references == 2 and not got.soft


def test_real_comparison_passes_a_document_made_like_its_examples(tmp_path: Path) -> None:
    _real()
    got = rs.findings(_home(tmp_path), ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert got.findings == [], got.findings


# -- a paper is held only to a slot of its own kind ----------------------------------------------------------------

LETTER_HEADS = ["the wall", "the lamps", "the keeper"]
MAP = docs.made("".join(docs.line(f"Map square {n}", font="Courier", size="16") for n in range(5)))


def _two_kinds(tmp_path: Path, fake: Fake) -> Path:
    """Slot A, the row's own kind (two letters), and slot B, another kind (its base only)."""
    home = _two_slots(tmp_path)
    other = docs.made(docs.letter(address=2))
    fake.heads = {EXAMPLE: LETTER_HEADS, other: LETTER_HEADS, CHECKLIST: ["items", "signatures"],
                  MAP: ["legend"]}  # fmt: skip
    fake.diffs = [Diff("section_missing", section="The Lamps")]
    return home


def test_a_paper_of_neither_kind_is_a_note_and_the_paper_of_the_rows_kind_is_held(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: hold every paper to its nearest slot and the map is refused against another kind's headings."""
    home = _two_kinds(tmp_path, fake)
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None), ("Map.docx", MAP, None)], {})
    brief, chart = got.each
    assert (brief.slot, _codes(brief.findings), brief.share) == ("mediation_brief", ["section_missing"], 1.0)
    assert (chart.findings, _codes(chart.notes), chart.share) == ([], [rs.NOT_KIND], 0.0)


def _lines_only(c: rs.Checked) -> list[tuple[str, str, list[str]]]:
    return [(f["code"], f["part"], f["differences"]) for f in c.findings]


def test_a_paper_of_the_rows_own_kind_that_dropped_most_sections_is_told_in_lines_never_refused(
    tmp_path: Path, fake: Fake
) -> None:
    """FALSIFIER: hold it hard and a paper sharing a third of its slot's headings is refused by section_missing every
    check (2026-12-22: one at 13% was refused 13 times); a declared departure the firm never asked is not refused."""
    home = _two_kinds(tmp_path, fake)
    thin = docs.made(docs.letter(address=1))
    fake.heads[thin] = ["the wall"]  # one of three: under the share, of the row's own slot and the nearest to it
    fake.diffs = [Diff("section_missing", section="The Lamps", say="lamps gone"),
                  Diff("section_added", section="Orchard History", say="history added")]  # fmt: skip
    _request(home, request="Draft the brief.")
    result = _declare(home, ASKED, section="Orchard History", code="section_added")
    got = rs.findings(home, ROW, [("Brief.docx", thin, None), ("Map.docx", MAP, None)], result)
    brief = got.each[0]
    assert (brief.slot, brief.share) == ("mediation_brief", pytest.approx(1 / 3))
    assert _lines_only(brief) == [("format_differs", "structure", ["lamps gone", "history added"])]
    assert brief.findings[0]["say"] == rs.THIN_SAY
    assert _codes(got.each[1].notes) == [rs.NOT_KIND]
    fake.heads[thin] = ["the wall", "the lamps"]  # two of three: at the share, so held hard as before
    assert _codes(rs.findings(home, ROW, [("Brief.docx", thin, None)], result).findings) == [
        "section_missing", "departure_not_in_request", "section_added"]  # fmt: skip


def test_of_two_thin_papers_only_the_nearest_is_held_to_the_rows_own_slot(tmp_path: Path, fake: Fake) -> None:
    home = _two_kinds(tmp_path, fake)
    thin, thinner = docs.made(docs.letter(address=1)), docs.made(docs.letter(address=0))
    fake.heads |= {thin: ["the wall"], thinner: []}
    got = rs.findings(home, ROW, [("Brief.docx", thinner, None), ("Cover.docx", thin, None)], {})
    assert [_codes(c.findings) for c in got.each] == [[], ["format_differs"]]
    assert _codes(got.each[0].notes) == [rs.NOT_KIND]


def test_the_slot_is_chosen_by_share_before_format(tmp_path: Path, fake: Fake) -> None:
    """A checklist set like the letters is still the checklist's kind: its headings are the checklist's."""
    home = _two_kinds(tmp_path, fake)
    like_letter = docs.made(docs.letter(address=4))
    fake.heads[like_letter] = ["items", "signatures"]
    got = rs.findings(home, ROW, [("Checklist.docx", like_letter, None)], {})
    assert (got.slot, got.share) == ("case_checklist", 1.0)


# -- a refusal that never ends: twice, then passed over ------------------------------------------------------------


def _checked(home: Path, made: Path) -> tuple[dict[str, Any], bytes]:
    result = {"form": "new_document", "files": [{"path": str(made)}]}
    result_check.run(home, ROW, result, owed="owed-1")
    raw = (home / result_check.CHECK_JSON).read_bytes()
    doc = json.loads(raw)
    mine = [f for f in doc["findings"] if f.get("part") == "structure"]
    over = [n for n in doc["notes"] if n["code"] == rs.PASSED]
    return {"ok": doc["ok"], "refused": _codes(mine), "over": over,
            "seen": sorted(doc.get("structure_seen", {}).values())}, raw  # fmt: skip


def test_a_hard_finding_found_unchanged_refuses_twice_then_passes_as_a_note(tmp_path: Path, fake: Fake) -> None:
    """FALSIFIER: count nothing and a section the firm's papers have, left out on purpose or by a wrong comparison,
    refuses the row on every check and the request is never filed. A difference that changes (another section) is
    counted afresh; a crashed check keeps the count."""
    home = _home(tmp_path)
    made = home.parent / "Brief.docx"
    made.write_bytes(EXAMPLE)
    fake.diffs = [Diff("section_missing", section="The Lamps", paragraph=4)]
    first, second = _checked(home, made)[0], _checked(home, made)[0]
    assert first == {"ok": False, "refused": ["section_missing"], "over": [], "seen": [1]}
    result_check.crashed(home)  # a crash between checks: the count is kept, so it is not refused a third time
    assert second == {"ok": False, "refused": ["section_missing"], "over": [], "seen": [2]}
    third = _checked(home, made)[0]
    assert (third["ok"], third["refused"], third["seen"]) == (True, [], [3])
    (note,) = third["over"]
    assert (note["was"], note["section"], note["file"], note["say"]) == (
        "section_missing", "The Lamps", "Brief.docx", rs.PASSED_SAY)  # fmt: skip
    assert _checked(home, made)[0]["ok"] is True  # the check before filing, run on the same paper, passes it too
    fake.diffs = [Diff("section_missing", section="The Keeper", paragraph=4)]
    assert _checked(home, made)[0] == {"ok": False, "refused": ["section_missing"], "over": [], "seen": [1]}


def test_a_row_looping_on_another_finding_writes_the_same_check_json_so_its_page_fires(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (second review): a count that grows each check changes check.json each time, and ops-supervisor's
    same-ending page (a checksum of result.json and check.json) never fires for a row stuck on another finding."""
    home = _home(tmp_path)
    made = home.parent / "Brief.docx"
    made.write_bytes(EXAMPLE)
    fake.diffs = [Diff("section_missing", section="The Lamps")]
    monkeypatch.setattr(result_check, "message_findings", lambda *_a: [{"code": "invented_finding", "say": "s"}])
    runs = [_checked(home, made) for _ in range(6)]
    assert [r[0]["seen"] for r in runs] == [[1], [2], [3], [3], [3], [3]]
    assert all(not r[0]["ok"] for r in runs) and runs[2][0]["over"]
    assert runs[3][1] == runs[4][1] == runs[5][1]


def test_an_error_anywhere_in_the_structure_check_is_a_note(tmp_path: Path, fake: Fake, monkeypatch) -> None:
    def broke(*_a: Any) -> Any:
        raise RecursionError

    monkeypatch.setattr(rs, "references", broke)
    got = rs.findings(_home(tmp_path), ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert (got.findings, _codes(got.notes)) == ([], [rs.UNCHECKED])


def test_passed_over_counts_each_finding_by_file_code_section_and_table_alone(tmp_path: Path) -> None:
    one = {"code": "table_missing", "file": "A.docx", "part": "structure", "table": 2, "paragraph": 9}
    line = {"code": result_format.FORMAT_DIFFERS, "file": "A.docx", "part": "structure"}
    key, previous = rs._seen_key(one), tmp_path / "check.json"  # the count's own key
    previous.write_text(json.dumps({"structure_seen": {key: 2}}))
    refused, over, seen = rs.passed_over(previous, [one | {"paragraph": 3}, line])
    assert (refused, [n["was"] for n in over], seen) == ([line], ["table_missing"], {key: 3})
    previous.write_text(json.dumps({"structure_seen": {key: "2"}}))
    refused, over, seen = rs.passed_over(previous, [one, one | {"table": 3}])
    assert (len(refused), over, sorted(seen.values())) == (2, [], [1, 1])


def test_where_the_checking_agent_runs_the_code_check_is_skipped(tmp_path: Path, fake: Fake,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    """Its structure question (structure_question.py) judges the paper there; elsewhere this check runs as before."""
    from document_deliverables.support import check_questions, verify_gate

    home = _home(tmp_path)
    made = home.parent / "Brief.docx"
    made.write_bytes(EXAMPLE)
    fake.diffs = [Diff("section_missing", section="The Lamps", paragraph=4)]
    monkeypatch.setattr(verify_gate, "verified", lambda *a, **k: ([], [], []))
    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: check_questions.AGENT)
    assert _checked(home, made)[0]["refused"] == [] and not fake.calls
    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: check_questions.READERS)
    assert _checked(home, made)[0]["refused"] == ["section_missing"]


# -- the signer, looked for in the paper's own slot only, anywhere the new document prints it ------------------------

_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _p(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def _signed(body: str, footer: str = "") -> bytes:
    import io
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {_NS}><w:body>{body}</w:body></w:document>")
        z.writestr("word/footer1.xml", f"<w:ftr {_NS}>{footer or _p('')}</w:ftr>")
    return out.getvalue()


def _near(home: Path) -> rs.Compared:
    folder = home / "library" / "mediation_brief" / "examples"
    return rs.Compared(folder, "mediation_brief/example 1.docx", EXAMPLE, [EXAMPLE], None, "mediation_brief")


@pytest.mark.parametrize(
    "draft",
    [
        _signed(_p("Yours in good order,") + "<w:tbl><w:tr><w:tc>" + _p("Orla Fenwick") + "</w:tc></w:tr></w:tbl>"),
        _signed(_p("Yours in good order,"), footer=_p("Orla Fenwick, Keeper of Lamps")),
    ],
    ids=["a table cell", "a footer"],
)
def test_a_signer_printed_only_in_a_table_cell_or_a_footer_is_named(tmp_path: Path, draft: bytes) -> None:
    """FALSIFIER: read the body's own paragraphs only and a signature block in a table, or a footer, reads as no
    signer, and the lead is told to name one who is named."""
    home = _home(tmp_path, own=True)
    assert rs.signer_notes(home, "Brief.docx", _signed(_p("Yours in good order,")), _near(home))  # unsigned: noted
    assert rs.signer_notes(home, "Brief.docx", draft, _near(home)) == []


def test_no_signer_is_looked_for_in_another_kinds_paper(tmp_path: Path, fake: Fake) -> None:
    """The row's own slot laid with nothing beside another kind's paper signed by its own attorney: FALSIFIER: look
    in the nearest of all the library holds and the unsigned draft is said to lack that other paper's signer."""
    home = _home(tmp_path, own=True)
    empty = home / "library" / "harbor_petition" / "examples"
    empty.mkdir(parents=True)
    (empty / "choice.json").write_text(json.dumps({"attorney": {}, "base": [], "examples": [], "others": []}))
    got = rs.findings(home, {**ROW, "document_class": "harbor_petition"}, [("Brief.docx", UNSIGNED, None)], {})
    assert got.findings == [] and _codes(got.notes) == ["no_firm_example_of_this_kind"] and fake.calls == []
