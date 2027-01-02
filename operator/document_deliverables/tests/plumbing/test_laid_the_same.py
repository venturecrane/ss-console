"""What the Worker is given is, to the byte, what it was given before the Knowledge Base answered for it.

``laid_before.json`` holds every rules.txt and person.txt the code of 2026-12-29 laid for these invented requests, before
the choice moved out of ``library.py`` and ``thread.py``. FALSIFIER: change an order, a heading or a mark in the move.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from document_deliverables.library import reading
from document_deliverables.plumbing import Row
from document_deliverables.coordinator import thread
from document_deliverables.seat.reads import ROSTER
from document_deliverables.tests.plumbing.fake_seat import LAYOUT, MATTER, REQUESTER, ROW, SIGNER, WORDING, FakeSeat

K, OTHER, EMAILS = "widget_note", "Blair Example", "operator_emails"
BEFORE = json.loads(Path(__file__).with_name("laid_before.json").read_text("utf-8"))
ROSTERED = [
    {"name": SIGNER, "emails": [REQUESTER]},
    {"name": OTHER, "emails": ["blair@firm.example", "b2@firm.example"]},
]
WAYS = {
    REQUESTER: [
        ["stated", "2026-01-02", "No tables.", "In email.", "please, no\ntables"],
        ["demonstrated", "2026-01-01", "Short.", None],
    ],
    "blair@firm.example": [["stated", "2026-01-02", "Bullets.", None]],
    "b2@firm.example": [["stated", "2026-01-03", "Calls it a brief.", None, "call it a brief"]],
}
W = [
    {
        "rule_id": "f1",
        "text": "Number the\n pages.",
        "doc_kinds": [K],
        "at": "2026-02-01",
        "stated_on": "February 1, 2026",
    },
    {
        "rule_id": "o1",
        "text": "Say client.",
        "doc_kinds": [K],
        "attorney": SIGNER.upper(),
        "at": "2026-01-05",
        "stated_on": "January 5, 2026",
    },
    {"rule_id": "x1", "text": "Not theirs.", "doc_kinds": [K], "attorney": OTHER},
    {
        "rule_id": "l1",
        "text": "Prefers short heads.",
        "doc_kinds": [K],
        "attorney": SIGNER,
        "how": "learned",
        "at": "2026-03-01",
    },
    {"rule_id": "l2", "text": "Learned elsewhere.", "doc_kinds": ["gadget"], "attorney": SIGNER, "how": "learned"},
    {"rule_id": "e1", "text": "Every one.", "doc_kinds": ["every_document"], "reader": "court", "at": "2026-01-01"},
    {"rule_id": "n1", "text": "Named in it.", "doc_kinds": ["named_in_the_rule"]},
    {"rule_id": "g1", "text": "Gadgets only.", "doc_kinds": ["gadget", "memo"], "stated_on": "May 1, 2026"},
    {"rule_id": "m1", "text": "On one matter.", "doc_kinds": [K], "matter": "26-0101"},
    {"rule_id": "m2", "text": "On another.", "doc_kinds": [K], "matter": "26-0202", "attorney": SIGNER},
    {"text": "No id.", "doc_kinds": [K]},
    {"rule_id": "em1", "text": "New topic, new\nparagraph.", "doc_kinds": [EMAILS], "stated_on": "April 1, 2026"},
    {"rule_id": "em2", "text": "Sign off plainly.", "doc_kinds": [EMAILS]},
    {"rule_id": "b1", "text": "Bold heads.", "doc_kinds": [K], "attorney": SIGNER},
    {"rule_id": "s1", "text": "Same words.", "doc_kinds": [K]},
]
L = [
    {
        "rule_id": "b1",
        "doc_classes": [K],
        "compiled": [{"text": "Heads in bold."}],
        "prose": [{"text": "Never underline."}],
    },
    {"rule_id": "s1", "doc_classes": [K], "prose": [{"text": "Same  words."}]},
    {"rule_id": "z1", "doc_classes": [], "prose": [{"text": "Any paper."}]},
    {"rule_id": "z2", "doc_classes": ["gadget"], "prose": [{"text": "Gadget layout."}]},
]
STORES = {"full": (W, L), "holes": (W[:3] + [{"rule_id": "h"}], L[:1] + [{}]), "nowording": (None, L)}
ASKS = [
    dict(who="", sender="clerk@firm.example", kind=K, on=None),
    dict(who="", sender=REQUESTER, kind=K, on="26-0101"),
    dict(who=OTHER, sender=REQUESTER, kind=K, on="26-0202"),
    dict(who=SIGNER, sender="clerk@firm.example", kind=K + ".early", on="26-0202"),
    dict(who=SIGNER, sender="clerk@firm.example", kind="gadget", on=None),
]


@pytest.mark.parametrize("ask", range(len(ASKS)))
@pytest.mark.parametrize("store", list(STORES))
def test_the_same_request_is_laid_the_same_to_the_byte(tmp_path: Path, store: str, ask: int) -> None:
    seat, asked = FakeSeat(), ASKS[ask]
    seat.ways, seat.library = WAYS, []
    seat.firm_files = {ROSTER: json.dumps({"schema_version": 1, "attorneys": ROSTERED})}
    for rel, rules in zip((WORDING, LAYOUT), STORES[store], strict=True):
        if rules is not None:
            seat.firm_files[rel] = json.dumps({"rules": rules})
    home = tmp_path / ROW
    (home / "inputs/request").mkdir(parents=True)
    (home / "inputs/request/request.txt").write_text(f"From: {asked['sender']}\n\nPlease do it.")
    row = Row(ROW, "m-1", "2026-01-01T00:00:00Z", MATTER, {"matter_number": asked["on"]})
    assert reading.lay(asked["kind"], asked["who"], row, seat=seat, home=home, settings={})[0]
    thread.person(seat, home / "inputs/request/person.txt", "Robin", asked["sender"], lambda _line: None)
    laid = {f"{store}/{ask}/{p.relative_to(home)}": p.read_text("utf-8") for p in home.rglob("*.txt")}
    laid.pop(f"{store}/{ask}/inputs/request/request.txt")
    assert laid == {k: v for k, v in BEFORE.items() if k.startswith(f"{store}/{ask}/")}
