"""What is laid out for a document is the same files, with the same words, for every kind and every person.

``laid_folders.json`` was written by the code of 2027-01-01, before the reading side had its own home: for each stand-in
library, kind and person, every file laid (its name and sha256), the lines the agent is told, and what was asked of the
client's Operator. FALSIFIER: change which paper is chosen, its name, a rule's mark, the voice, or what ends a read.

    LAID_FOLDERS=write pytest document_deliverables/tests/plumbing/test_laid_folders.py    only for a wanted change
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.library import reading
from document_deliverables.plumbing import Row
from document_deliverables.seat import reads
from document_deliverables.tests.plumbing.fake_seat import LAYOUT, MATTER, REQUESTER, ROW, SIGNER, WORDING, FakeSeat

KEPT = Path(__file__).with_name("laid_folders.json")
OTHER, THIRD, NEW = "Blair Example", "Casey Sample", "Drew Newhire"
EMAILS = {SIGNER: [REQUESTER], OTHER: ["blair@firm.example", "b2@firm.example"], THIRD: ["casey@firm.example"], NEW: []}
#: (kind, role, whose, kind of set, words): every way the order of whose paper is taken can fall.
PAPERS: list[tuple[str, str, str | None, str | None, str]] = [
    ("widget_note", "examples", None, None, "firm note"),
    ("widget_note", "examples", SIGNER, None, "signer note"),
    ("widget_note", "examples", SIGNER, None, "signer note, a second"),
    ("widget_note", "base", None, None, "firm form"),
    ("widget_set", "examples", None, "set_one", "firm one"),
    ("widget_set", "examples", SIGNER, "set_one", "signer one"),
    ("widget_set", "examples", OTHER, "set_two", "other two"),
    ("widget_set", "examples", THIRD, "set_two", "third two"),
    ("widget_set", "examples", THIRD, "set_three", "third three"),
    ("widget_set", "examples", THIRD, None, "third of no set"),
    ("widget_set", "examples", OTHER, "set_three", "third three"),  # the same bytes, two people's
    ("gadget", "examples", OTHER, None, "other gadget"),
    ("gadget", "base", THIRD, None, "third gadget form"),
    ("plan.early", "base", OTHER, "set_one", "other plan form"),
    ("plan.early", "base", None, None, "firm plan form"),
]
KINDS = ("widget_note", "widget_set", "gadget", "plan.early", "never filed", "")
RULES = [
    {"rule_id": "f1", "text": "Number the pages.", "doc_kinds": ["widget_note", "gadget"], "stated_on": "May 1, 2026"},
    {"rule_id": "s1", "text": "Say client.", "doc_kinds": ["widget_note"], "attorney": SIGNER},
    {"rule_id": "o1", "text": "No Latin.", "doc_kinds": ["widget_set"], "attorney": OTHER},
    {"rule_id": "l1", "text": "Short heads.", "doc_kinds": ["widget_set"], "attorney": SIGNER, "how": "learned"},
    {"rule_id": "m1", "text": "Say claimant.", "doc_kinds": ["gadget"], "matter": "26-0101"},
]
PAGE = [{"rule_id": "f1", "doc_classes": ["widget_note"], "prose": [{"text": "At the foot."}]}]
#: Each ending the client's Operator can give a read: the call, and its answer.
ENDINGS = {
    "not_reached": {"library": "timeout_expired"},
    "library_refused": {"library": "library_unreadable"},
    "people_not_reached": {"firm_files": "seat_unreachable"},
    "attorney_refused": {"responsible_attorney": "refused"},
    "attorney_not_reached": {"responsible_attorney": "seat_unreachable"},
    "rules_refused": {"knowledge_for": "bad_question"},
    "notes_not_reached": {"working_notes": "timeout_expired"},
}


class Asked:
    """The stand-in, noting what it was asked and answering ``refuses`` with their codes."""

    def __init__(self, seat: FakeSeat, refuses: dict[str, str]) -> None:
        self.seat, self.refuses, self.asked = seat, refuses, list[str]()

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        self.asked.append(json.dumps([op, {k: v for k, v in args.items() if k != "dest"}], sort_keys=True))
        return {"ok": False, "error": self.refuses[op]} if op in self.refuses else self.seat.call(op, **args)


def firm(papers: bool = True, preferences: str = "good") -> FakeSeat:
    seat = FakeSeat()
    seat.library = [
        {"kind": k, "role": r, "name": "n", "data": words.encode(), "attorney": who, "set_type": of}
        for k, r, who, of, words in (PAPERS if papers else [])
    ]
    said = json.dumps({"body": "Short sentences, please."})
    digest = hashlib.sha256(said.encode()).hexdigest() if preferences == "good" else "0" * 64
    kept = {"p": {"person": REQUESTER, "rel_path": "people/p.json", "sha256": digest}}
    seat.firm_files = {
        reads.ROSTER: json.dumps({"schema_version": 1, "attorneys": [{"name": n, "emails": e} for n, e in EMAILS.items()]}),
        WORDING: json.dumps({"rules": RULES}),
        LAYOUT: json.dumps({"rules": PAGE}),
        "specs/preferences-manifest.json": json.dumps({"preferences": kept}),
        "specs/people/p.json": said,
    }  # fmt: skip
    seat.notes = {"all": "For every kind.", "gadget": "For a gadget."}
    return seat


def lay(tmp: Path, seat: FakeSeat, kind: str, who: str, **more: Any) -> dict[str, Any]:
    home = tmp / ROW
    (home / "inputs/request").mkdir(parents=True)
    (home / "inputs/request/request.txt").write_text(
        f"From: {more.get('sender', 'clerk@firm.example')}\n\nPlease do it."
    )
    door = Asked(seat, more.get("refuses", {}))
    row = Row(ROW, "m-1", "2026-01-01T00:00:00Z", more.get("matter", MATTER), {"matter_number": "26-0101"})
    ok, lines = reading.lay(kind, who, row, seat=door, home=home, settings={reading.SETTING: more.get("standard")})  # type: ignore[arg-type]
    root = home / "library"
    files = {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        for p in root.rglob("*")
        if p.is_file()
    }
    # a path in a line is this run's own
    return {"ok": ok, "said": [x.replace(str(home), "HOME") for x in lines], "files": files, "asked": door.asked}


def cases() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for kind in KINDS:
        for who in ("", *EMAILS):
            for standard in ({}, {"standard": THIRD}):
                out[f"{kind or 'no kind'}/{who or 'not named'}/{'standard' if standard else 'none'}"] = {
                    "kind": kind, "who": who, **standard}  # fmt: skip
        out[f"{kind or 'no kind'}/nobody"] = {"kind": kind, "who": "", "matter": "", "standard": THIRD}
        out[f"{kind or 'no kind'}/sender"] = {"kind": kind, "who": "", "sender": "b2@firm.example"}
    for kind in ("widget_note", ""):
        out[f"empty library/{kind or 'no kind'}"] = {"kind": kind, "who": "", "papers": False}
    out["preferences changed since"] = {"kind": "widget_note", "who": SIGNER, "preferences": "changed"}
    out["nobody by that name"] = {"kind": "widget_note", "who": "Robin"}
    for name, refuses in ENDINGS.items():
        out[f"ending/{name}"] = {"kind": "widget_note", "who": "", "refuses": refuses}
    return out


@pytest.mark.parametrize("name", list(cases()))
def test_the_same_folder_is_laid(tmp_path: Path, name: str) -> None:
    case = cases()[name]
    seat = firm(case.pop("papers", True), case.pop("preferences", "good"))
    got = lay(tmp_path, seat, case.pop("kind"), case.pop("who"), **case)
    if os.environ.get("LAID_FOLDERS") == "write":
        kept = json.loads(KEPT.read_text("utf-8")) if KEPT.is_file() else {}
        KEPT.write_text(json.dumps(kept | {name: got}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert got == json.loads(KEPT.read_text("utf-8"))[name]


def test_every_kept_case_is_laid() -> None:
    assert set(json.loads(KEPT.read_text("utf-8"))) == set(cases())
