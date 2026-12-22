"""A drafted document's sections and tables against the firm's papers (workrunner_adapters/result_structure.py).

Every document, name, address and quote is invented. Most tests stand the pure comparison
(packs/law_ca/documents/structure.py) in with a fake that returns the differences a test names, so what is judged
here is this module's own: what is compared, how a difference becomes a finding, a departure, the signer, the replay.
The last tests run the real comparison when it is in the tree."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from packs.law_ca.tests import test_format_named as docs
from workrunner_adapters import result_format, result_structure as rs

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

    def rule(self, base: bytes | None, examples: list[bytes]) -> Any:
        return SimpleNamespace(soft=len(examples) + (base is not None) == 1, references=len(examples), base=base)

    def differences(self, draft: bytes, rule: Any, live: bytes | None = None) -> list[Diff]:
        self.calls.append({"live": live, "rule": rule})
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
    assert got.findings == [] and _codes(got.notes) == [rs.NO_LIBRARY] and fake.calls == []


def test_not_a_drafting_kind_a_note_or_an_exhibit_is_not_compared(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    fake.diffs = [Diff("section_added", section="X")]
    demand = {"id": "owed-1", "matter_id": "m-1", "envelope": {"lane": "demand"}}
    assert rs.findings(home, demand, [("Brief.docx", EXAMPLE, None)], {}).findings == []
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
    assert (
        got.findings[0]["what"] == "please leave out the section on"
        and "no message the firm sent" in got.findings[0]["say"]
    )


def test_a_quote_too_short_refuses_and_one_matching_nothing_is_a_note(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    _request(home, request=ASKED)
    fake.diffs = [Diff("section_missing", section="The Wall")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, "leave out"))
    assert _codes(got.findings) == [rs.NOT_ASKED, "section_missing"] and "shorter" in got.findings[0]["say"]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], _declare(home, ASKED, section="Another Part"))
    assert _codes(got.findings) == ["section_missing"] and _codes(got.notes) == [rs.UNMATCHED]


def test_a_new_document_without_its_signer_refuses_where_the_example_is_theirs(tmp_path: Path, fake: Fake) -> None:
    got = rs.findings(_home(tmp_path, own=True), ROW, [("Brief.docx", UNSIGNED, None)], {})
    assert _codes(got.findings) == [rs.SIGNER] and got.findings[0]["signer"] == "Orla Fenwick"
    assert rs.findings(_home(tmp_path / "b", own=True), ROW, [("Brief.docx", EXAMPLE, None)], {}).findings == []


def test_another_attorneys_example_makes_the_missing_signer_a_note(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path, signer="Tamsin Reeve")
    (home / "library" / "attorney-marks.json").write_text(
        json.dumps([{"name": "Orla Fenwick", "names": ["Orla Fenwick"]}])
    )
    got = rs.findings(home, ROW, [("Brief.docx", UNSIGNED, None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.SIGNER]


def test_an_unreadable_draft_is_a_note_never_a_crash(tmp_path: Path, fake: Fake) -> None:
    home = _home(tmp_path)
    got = rs.findings(home, ROW, [("Brief.docx", b"not a word file", None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.NO_EXAMPLE]
    fake.diffs = [Diff("unreadable")]
    got = rs.findings(home, ROW, [("Brief.docx", EXAMPLE, None)], {})
    assert got.findings == [] and _codes(got.notes) == [rs.UNREADABLE]


def _delivered(root: Path, rid: str, data: bytes) -> Path:
    final = _home(root, home=root / f"row-{rid}")
    sha = hashlib.sha256(data).hexdigest()
    (final / "checked" / sha).mkdir(parents=True)
    (final / "checked" / sha / "Orchard Brief 03-03.docx").write_bytes(data)
    (final / "staged").mkdir()
    staged = {"matter_id": "m-1", "library": [{"kind": "mediation_brief"}],
              "files": [{"name": "Orchard Brief 03-03.docx", "sha256": sha, "kind": "new"}]}  # fmt: skip
    (final / "staged" / "staged.json").write_text(json.dumps(staged))
    (final / ".DELIVERED").write_text("2031-03-03\n")
    return final


LINE = re.compile(r"^(ROW [A-Za-z0-9_-]+ [a-z_.-]+ refs=\d+ soft=[01]( [a-z_]+=\d+)*|TOTAL [a-z_]+=\d+)$")


def test_replay_prints_ids_kinds_codes_and_counts_only(tmp_path: Path, fake: Fake, capsys) -> None:
    root = tmp_path / "workrunner"
    _delivered(root, "a1", EXAMPLE)
    _delivered(root, "b2", UNSIGNED)
    fake.diffs = [Diff("section_added", section="Orchard History")]
    assert rs.main(["replay", str(root)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out and all(LINE.match(x) for x in out), out
    assert "ROW row-a1 mediation_brief refs=2 soft=0 section_added=1" in out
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
    assert rs.main(["held", str(root)]) == 0
    assert capsys.readouterr().out.splitlines() == ["STRUCTURE r1 section_added", "STRUCTURE r2 format_differs",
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
