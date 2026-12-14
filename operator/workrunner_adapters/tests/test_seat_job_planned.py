"""A planned discovery set on the firm's workspace, start to finish against a fake seat and a fake agent program
(planner design v2, PR 2; packs/law_ca/documents/planned.py, workrunner_adapters/seat_order.py).

Drafting took a request whole, so "to each defendant still in the action" was finished by hand (2026-12-09).
Here the seat driver runs the discovery_set kind on the real runner: the planner reads who the sets go to,
the drafter makes one set per line, code names each for its party and role, files each once, and the
delivery record carries the order's fixed reply lines. A held order drafts nothing, sends nothing and waits
on SMD. Every name, matter and paper is invented.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from records_contract import file_marks, order
from workrunner_adapters import seat_job, seat_order
from workrunner_adapters.worker_cli import CliWorker

JOB = "01HYYYYYYYYYYYYYYYYYYYYYYY"
ASK = "Please prepare special interrogatories and requests for admission to each defendant still in the action."
COMPLAINT = (
    "OMEGA EXAMPLE, Plaintiff, v. ALPHA EXAMPLE CORP; BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT; and DOES 1 "
    "through 20, Defendants.\f1. Defendant ALPHA EXAMPLE CORP was the driver of the vehicle.\n"
)
#: A filed dismissal carries the court's mark (records_contract.order_rules ``dismissal``: with no mark, its filing
#: is unknown).
DISMISSAL = (
    "ENDORSED FILED Superior Court 11/02/2026\nREQUEST FOR DISMISSAL. Plaintiff dismisses BETA EXAMPLE LLC with "
    "prejudice.\n"
)
LISTING = [
    {"id": "c-1", "name": "Complaint.txt", "folder": "Pleadings"},
    {"id": "c-2", "name": "Request for Dismissal.txt", "folder": "Pleadings"},
]
THREE = ("ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", "GAMMA EXAMPLE DISTRICT")
RECORDS = {
    "parties": [{"name": "Omega Example", "side": "client", "roles": ["Plaintiff"]}]
    + [{"name": n.title(), "side": "other", "roles": ["Defendant"]} for n in THREE]
}


def _read(
    sets_quote: str = "special interrogatories and requests for admission to each defendant", **more: Any
) -> dict[str, Any]:
    """The planner's read of the invented papers: three defendants, one dismissed, Alpha the driver."""
    cite = {"file_id": "c-1", "page": 1}
    alpha_role = {"value": "driver", "file_id": "c-1", "page": 2, "quote": "ALPHA EXAMPLE CORP was the driver"}
    got: dict[str, Any] = {
        "complaint": {**cite, "quote": "v. ALPHA EXAMPLE CORP; BETA EXAMPLE LLC;"},
        "caption_names": list(THREE),
        "defendants": [{"name": n, **cite, "quote": n, "role": alpha_role if n == THREE[0] else None} for n in THREE],
        "our_client": [{"name": "Omega Example"}],
        "scope": {
            "parties": "all",
            "set_types": ["special_interrogatories", "requests_for_admission"],
            "quote": "to each defendant still in the action",
            "stated_count": None,
        },  # fmt: skip
        "excluded": [
            {
                "name": THREE[1],
                "reason": "dismissed",
                "file_id": "c-2",
                "page": 1,
                "quote": "Plaintiff dismisses BETA EXAMPLE LLC",
                "filed_quote": "ENDORSED FILED Superior Court 11/02/2026",
                "effect": "dismisses",
                "act": "request_for_dismissal",
            }
        ],  # fmt: skip
        "dismissals": [{"file_id": "c-2", "page": 1, "quote": "Plaintiff dismisses BETA EXAMPLE LLC"}],
        "doe_amendments": [],
        "unsure": [],
    }
    got.update(more)
    return v5(got, sets_quote)


SET_TYPES = ("special_interrogatories", "requests_for_admission", "requests_for_production", "form_interrogatories")


def v5(got: dict[str, Any], quote: str, who: str | None = None) -> dict[str, Any]:
    """The read in the v5 shape (brief read_v5: the cell table): for every eligible defendant (not excluded) and
    every set type, each set the scope plans asked by name with ``quote`` for the parties the scope covers (the
    words ``who`` point at them: the scope's quote by default), every other not asked; the form's own read where
    the test gave one ("for": None leaves it unsure for every party)."""
    scope = dict(got["scope"])
    form = got.pop("form_interrogatories", None)
    asked = scope.pop("set_types")
    gone = {e["name"] for e in got["excluded"]}
    eligible = [d["name"] for d in got["defendants"] if d["name"] not in gone]
    covered = eligible if scope["parties"] == "all" else [n for n in eligible if n in scope["parties"]]
    cells = []
    for name in eligible:
        for st in SET_TYPES:
            cell = {"party": name, "set": st, "state": "not_made", "basis": "not_asked", "quotes": [], "ref": None}
            if st == "form_interrogatories" and isinstance(form, dict):
                if form.get("for") is None:  # unsure, quoting the words that leave it open
                    cell = {**cell, "state": "unsure", "basis": None, "quotes": [form["unsure_quote"]]}
                elif form["for"] == "all" or name in form["for"]:
                    cell = {**cell, "state": "made", "basis": "named", "quotes": [form["for_quote"]], "ref": 0}
            elif st in asked and name in covered:
                cell = {**cell, "state": "made", "basis": "named", "quotes": [quote], "ref": 0}
            cells.append(cell)
    refs = [{"quote": who or scope["quote"], "parties": "all" if scope["parties"] == "all" else covered}]
    return {**got, "scope": scope, "refs": refs, "cells": cells, "passing": []}


#: The dismissed defendant's filed request, read a second time on its own page (work_order/set_reads.py).
SECOND = {"file_id": "c-2", "page": 1, "quote": "Plaintiff dismisses BETA EXAMPLE LLC with prejudice.",
          "act": "request_for_dismissal", "signed_quote": None,
          "filed_quote": "ENDORSED FILED Superior Court 11/02/2026"}  # fmt: skip


#: The agent program: the planner's pick and read, the drafter (one Word file per line of the plan it is told,
#: named for no party, with "line" in result.json) and the checker (every document clean).
FAKE = """\
import io, json, os, re, sys, zipfile
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
inputs = Path(re.search(r"Your inputs folder: (.+)", task).group(1).strip())
state = Path(sys.argv[1])
with (state / "runs.txt").open("a") as runs:  # every agent run, paid or not, leaves a line here
    runs.write("run\\n")
LABELS = {"special interrogatories": "SPECIAL INTERROGATORY", "requests for admission": "REQUEST FOR ADMISSION",
          "requests for production": "REQUEST FOR PRODUCTION"}
def docx(paras):
    body = "".join('<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % p for p in paras)
    xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>%s</w:body></w:document>' % body
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()
if "second.json" in task:
    (out / "second.json").write_text(json.dumps({"decision": "cannot", "note": "", "cause": "other", "seen": "held"}))
elif "pleadings.json" in task:
    (out / "pleadings.json").write_text(os.environ.get("FAKE_PICK") or json.dumps({"files": ["c-1", "c-2"]}))
elif "order_read.json" in task:
    (out / "order_read.json").write_text(os.environ["FAKE_ORDER_READ"])
elif "sets_read.json" in task:  # a text read of the sets: honest (read A's table) unless the test says otherwise
    answered = "The firm's answer to the question it was asked:" in (inputs / "request.txt").read_text()
    with (state / "sets.txt").open("a") as runs:
        frozen = inputs / "settled.json"
        held = " settled=%d" % len(json.loads(frozen.read_text())) if frozen.exists() else ""
        runs.write(("answer " if answered else "request ") + " ".join(sorted(p.name for p in inputs.iterdir())) + held + "\\n")
    told = os.environ.get("FAKE_SETS_ANSWER" if answered else "FAKE_SETS")
    a = json.loads(os.environ["FAKE_ORDER_READ"])
    (out / "sets_read.json").write_text(told or json.dumps({k: a.get(k, []) for k in ("refs", "cells", "passing")}))
elif "dismissal_read.json" in task:
    (out / "dismissal_read.json").write_text(os.environ.get("FAKE_DISMISSAL") or json.dumps({"quote": None, "act": "none"}))
elif "You are checking" in task:
    names = sorted(p.name for p in (inputs / "draft").iterdir())
    (state / "checked.json").write_text(json.dumps(names))
    (out / "check.json").write_text(json.dumps({"documents": [{"file": n, "document_findings": []} for n in names]}))
else:
    (state / "drafter-brief.txt").write_text(task)
    docs = []
    for n, kind, party in re.findall(r"- Line (\\d+): (.+?) to (.+?)\\.\\n", task):
        name = "Set %s.docx" % n
        (out / name).write_bytes(docx([LABELS[kind] + " NO. %d: State all facts." % i for i in (1, 2)]))
        docs.append({"file": name, "line": int(n)})
    (out / "result.json").write_text(json.dumps({"documents": docs, "need": None}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0}))
"""


class PlannedSeat:
    """The seat as the planned job sees it: one matter with two filed papers and its party records."""

    def __init__(self, ask: str = ASK) -> None:
        self.ops: list[str] = []
        self.delivered: list[dict[str, Any]] = []
        self.filed: list[str] = []
        self.ask, self.asked = ask, []  # type: ignore[var-annotated]

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(f"{op}:{'confirm' if args.get('confirm') else 'dry'}" if op in ("deliver", "ask") else op)
        if op == "envelope":
            job = {"job_id": JOB, "matter_id": "m-9", "matter_number": "M-9", "document_class": "discovery_set",
                   "message_ref": "<req-9@firm.example>", "requester": "a@firm.example", "request_text": self.ask}  # fmt: skip
            return {"ok": True, "job": job}
        if op == "matter_attorney":
            return {"ok": True, "whose": {"key": "lee park", "name": "Lee Park", "source": "matter"}}
        if op == "pull_matter":
            dest = Path(args["dest"])
            laid = []
            for row, text in zip(LISTING, (COMPLAINT, DISMISSAL), strict=True):
                name = file_marks.laid_name(row["id"], row["name"])
                (dest / name).write_text(text)
                laid.append((row["id"], name))
            file_marks.write_layout(dest, laid)
            return {"ok": True, "files": 2}
        if op == "library":
            (Path(args["base_dir"]) / "base - firm - 1.docx").write_bytes(b"PK base")
            (Path(args["examples_dir"]) / "example - special interrogatories - firm - 1.docx").write_bytes(b"PK ex")
            return {"ok": True, "base": 1, "examples": 1}
        if op == "rules":
            Path(args["dest"]).write_text("1. Use the firm's caption.")
            return {"ok": True, "rules": 1}
        if op == "voice":
            return {"ok": True, "finals": 0, "codes": []}
        if op == "order_listing":
            Path(args["dest"]).write_text(json.dumps(LISTING))
            return {"ok": True, "files": len(LISTING)}
        if op == "matter_parties":
            Path(args["dest"]).write_text(json.dumps(RECORDS))
            return {"ok": True, "parties": 4}
        if op == "file":
            data = Path(args["path"]).read_bytes()
            self.filed.append(args["name"])
            sha = hashlib.sha256(data).hexdigest()
            return {"ok": True, "folder_id": "fo-9", "file_id": f"fi-{len(self.filed)}", "name": args["name"],
                    "bytes": len(data), "sha256": sha}  # fmt: skip
        if op == "stop":
            return {"ok": True}
        if op == "deliver":
            self.delivered.append(args["record"])
            return {"ok": True, "digest": "d9" if not args["confirm"] else None}
        if op == "ask":
            if args["confirm"]:
                self.asked.append(args["text"])
                return {"ok": True, "asked": "recorded"}
            return {"ok": True, "digest": "q9"}
        return {"ok": False, "error": "no_such_op"}


def _run(tmp: Path, seat: PlannedSeat, read: dict[str, Any], **env: Any) -> str:
    """One sitting of the job on the real runner. ``env``: the fake's other answers (FAKE_SETS, FAKE_SETS_ANSWER,
    FAKE_DISMISSAL), each a value made JSON; the dismissed defendant's honest second read by default."""
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_ORDER_READ"] = json.dumps(read)
    told = {"FAKE_DISMISSAL": SECOND, **env}
    for key in ("FAKE_SETS", "FAKE_SETS_ANSWER", "FAKE_DISMISSAL"):
        os.environ[key] = json.dumps(told[key]) if told.get(key) is not None else ""
    try:
        return seat_job.run_job(
            JOB,
            home_root=tmp / "workrunner",
            seat=seat,
            make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"),
            cap_usd=20.0,
        )
    finally:
        for key in ("FAKE_ORDER_READ", "FAKE_SETS", "FAKE_SETS_ANSWER", "FAKE_DISMISSAL"):
            del os.environ[key]


@pytest.fixture(scope="module")
def three(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, PlannedSeat, Path]:
    tmp = tmp_path_factory.mktemp("three")
    seat = PlannedSeat()
    return _run(tmp, seat, _read()), seat, tmp


def test_three_defendants_one_dismissed_make_two_sets_of_each_type_each_named_for_its_party_and_filed_once(
    three: tuple[str, PlannedSeat, Path],
) -> None:
    end, seat, _ = three
    assert end == "delivered"
    drafts = [n for n in seat.filed if n.startswith("Set ")]
    assert len(drafts) == 4 and len(set(drafts)) == 4  # two parties times two kinds of set, each filed once
    assert (
        sum("ALPHA EXAMPLE CORP" in n for n in drafts) == 2 and sum("GAMMA EXAMPLE DISTRICT" in n for n in drafts) == 2
    )
    assert not any("BETA" in n for n in seat.filed)  # the dismissed defendant gets no set
    assert seat.ops.count("deliver:confirm") == 1 and "ask:dry" not in seat.ops


def test_a_role_from_the_order_reaches_the_sets_name(three: tuple[str, PlannedSeat, Path]) -> None:
    _, seat, tmp = three
    alpha = [n for n in seat.filed if "ALPHA" in n]
    assert alpha and all(n.endswith(" - ALPHA EXAMPLE CORP (driver).docx") for n in alpha)
    assert not any("(driver)" in n for n in seat.filed if "GAMMA" in n)
    assert "ALPHA EXAMPLE CORP (the driver)" in (tmp / "drafter-brief.txt").read_text()


def test_the_reply_lines_are_the_orders_own_fixed_words(three: tuple[str, PlannedSeat, Path]) -> None:
    _, seat, _ = three
    record = seat.delivered[-1]
    assert record["coverage"] == [
        "This covers: 1. ALPHA EXAMPLE CORP; 2. GAMMA EXAMPLE DISTRICT.",
        f"Not covered: BETA EXAMPLE LLC, because {order.REASONS['dismissed']}.",
    ]
    assert order.checked_reply_lines(record["coverage"]) == record["coverage"]  # what the seat accepts


def test_a_held_order_drafts_nothing_sends_the_firm_nothing_and_waits_on_smd(tmp_path: Path) -> None:
    seat = PlannedSeat()
    end = _run(tmp_path, seat, _read(unsure=["whether the dismissal reached GAMMA EXAMPLE DISTRICT"]))
    assert end == "needs_smd:agent_unsure"
    assert not (tmp_path / "drafter-brief.txt").exists()  # no drafting run
    assert not {"file", "stop", "deliver:dry", "deliver:confirm", "ask:dry", "ask:confirm"} & set(seat.ops)


GAMMA_ASK = "Please prepare special interrogatories and requests for admission to Gamma Example District."


def test_a_stated_count_the_reads_do_not_match_asks_with_every_cell_open_and_the_answer_settles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request says two defendants; both reads give sets to one. Round one leaves every cell open (sets_decided
    ``settle``'s stated count), so the firm's answer naming both decides them all: nothing of round one is frozen
    against it. FALSIFIER: drop the stated count from round one and the reads' one-party table is planned, or
    frozen against the answer."""
    from workrunner_adapters import firm_answer

    monkeypatch.setenv(firm_answer.ENV, "1")
    ask = "Please prepare special interrogatories to Alpha Example Corp. Both defendants should get them."
    scope = {"parties": [THREE[0]], "set_types": ["special_interrogatories"], "quote": "Alpha Example Corp",
             "stated_count": {"n": 2, "quote": "Both defendants"}}  # fmt: skip
    read = _read("special interrogatories", scope=scope)
    assert _run(tmp_path, AnsweringPlannedSeat(ask, []), read) == "awaiting_firm:set_unclear"
    both = _read("special interrogatories", scope={**scope, "parties": "all"})
    told = {"refs": [{"quote": "Alpha and Gamma", "parties": [THREE[0], THREE[2]]}], "cells": both["cells"],
            "passing": []}  # fmt: skip
    seat = AnsweringPlannedSeat(ask, ["Alpha and Gamma."])
    assert _run(tmp_path, seat, read, FAKE_SETS_ANSWER=told) == "delivered"
    drafts = sorted(n for n in seat.filed if n.startswith("Set "))
    assert len(drafts) == 2 and any("ALPHA" in n for n in drafts) and any("GAMMA" in n for n in drafts)
    answers = [ln for ln in (tmp_path / "sets.txt").read_text().splitlines() if ln.startswith("answer ")]
    assert answers and all(ln.endswith(" settled=0") for ln in answers)  # every cell was open


def test_two_kinds_of_set_to_one_defendant_and_a_stated_count_of_two(tmp_path: Path) -> None:
    """A variation the fix was not built from: one defendant, two kinds of set; the other planned defendant gets
    no cell and is not covered (the scope trims nobody: the cells decide). A request whose "2" counts the sets,
    read as a count of parties, disagrees with the decision: the firm is asked once, nothing drafted."""
    one = {"scope": {"parties": [THREE[2]], "set_types": ["special_interrogatories", "requests_for_admission"],
                     "quote": "Gamma Example District", "stated_count": None}}  # fmt: skip
    quote = "special interrogatories and requests for admission"
    seat = PlannedSeat(ask=GAMMA_ASK)
    assert _run(tmp_path / "a", seat, _read(quote, **one)) == "delivered"
    drafts = sorted(n for n in seat.filed if n.startswith("Set "))
    assert drafts == ["Set 1 - GAMMA EXAMPLE DISTRICT.docx", "Set 2 - GAMMA EXAMPLE DISTRICT.docx"]
    assert seat.delivered[-1]["coverage"][0] == "This covers: 1. GAMMA EXAMPLE DISTRICT."
    assert (
        f"Not covered: ALPHA EXAMPLE CORP, because {order.REASONS['not_requested']}." in seat.delivered[-1]["coverage"]
    )
    counted = {"scope": {**one["scope"], "stated_count": {"n": 2, "quote": "special interrogatories and requests"}}}
    seat = PlannedSeat(ask=GAMMA_ASK)
    assert _run(tmp_path / "b", seat, _read(quote, **counted)) == "asked_firm:set_unclear"
    assert not {"file", "deliver:dry"} & set(seat.ops)


def test_the_seats_listing_names_each_live_file_with_its_folder_and_a_page_read_is_bounded(tmp_path: Path) -> None:
    """The planner's two seat reads as the ops answer them (seat_order.py), with the seat's own listing rows."""
    from workrunner_adapters import seat_order

    class Listing:
        def folder_tree(self, matter_id: str) -> list[dict[str, Any]]:
            return [{"id": "f1", "name": "Pleadings", "path": "/Pleadings"}]

        def list_files(self, matter_id: str) -> list[dict[str, Any]]:
            return [{"id": "a", "name": "Complaint", "ext": "pdf", "folderId": "f1"},
                    {"id": "b", "name": "Old Draft", "ext": "docx", "folderId": "f1", "deleted": True}]  # fmt: skip

    class Ops(seat_order.OrderOps):
        layout: dict[str, str] = {}

        def _ssh_seat(self) -> Listing:
            return Listing()

    dest = tmp_path / "listing.json"
    assert Ops().op_order_listing("m-9", str(dest)) == {"ok": True, "files": 1}
    assert json.loads(dest.read_text()) == [{"id": "a", "name": "Complaint.pdf", "folder": "Pleadings"}]
    assert Ops().op_page_readings("not-a-sha", [1]) == {"ok": False, "error": "bad_query"}  # nothing sent
    assert Ops().op_page_readings("a" * 64, []) == {"ok": False, "error": "bad_query"}


def test_form_interrogatories_alone_with_none_of_the_firms_served_sets_are_smds_hand_work_and_ask_nothing(
    tmp_path: Path,
) -> None:
    """A request whose planner's checked read wants form interrogatories alone, when the firm's library holds none
    of its own served sets: the job ends could_not:form_not_stocked after the plan, asks the firm nothing (we never
    ask the firm to send us files) and pays for no draft or check. Its matter and its order, as codes, are kept
    beside it for the hand-work task the workspace leaves (seat_order.hand_work, bin/ops-workrunner-run).
    FALSIFIER: the old step asked form_example_needed in the attorney's thread."""
    ask = "FROGs to each defendant still in the action, please."
    scope = {"parties": "all", "set_types": ["form_interrogatories"], "quote": "to each defendant still in the action",
             "stated_count": None}  # fmt: skip
    form = {"for": "all", "for_quote": "FROGs", "not_for": [], "not_for_quote": None}
    read = _read(scope=scope, form_interrogatories=form, sets_quote="FROGs")
    seat = PlannedSeat(ask=ask)
    assert _run(tmp_path, seat, read) == "could_not:form_not_stocked"
    assert seat.asked == [] and not {"ask", "ask:dry", "file", "stop", "deliver:dry", "deliver:confirm"} & set(seat.ops)
    # The planner's pick and read, the dismissal's second read and read B, nothing more (no tiebreak, no draft).
    assert (tmp_path / "runs.txt").read_text().count("run") == 4
    assert not (tmp_path / "drafter-brief.txt").exists()
    home = tmp_path / "workrunner" / JOB
    order = json.loads((home / seat_order.HAND_WORK_ORDER).read_text())
    assert (home / "matter").read_text() == order["matter"] != ""
    assert {ln["set_type"] for ln in order["lines"]} == {"form_interrogatories"} and order["lines"]
    assert {ln["to_party"] for ln in order["lines"]} == {p["id"] for p in order["parties"]}
    assert all(set(p) == {"id", "name_as_printed", "kind"} for p in order["parties"])
    assert ask not in (home / seat_order.HAND_WORK_ORDER).read_text()  # codes and the complaint's names only


class AnsweringPlannedSeat(PlannedSeat):
    """The planned seat with the request's thread after the question: the firm's replies, from the requester."""

    def __init__(self, ask: str, replies: list[str]) -> None:
        super().__init__(ask)
        self.replies = replies

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "answer_thread":
            self.ops.append(op)
            messages = [
                {"graph_message_id": f"AAMkREPLY{i}=", "sender": "a@firm.example", "text": text, "attachments": [],
                 "queued": False, "received_at": "2026-01-02T10:00:00Z"}
                for i, text in enumerate(self.replies)
            ]  # fmt: skip
            return {"ok": True, "requester": "a@firm.example", "messages": messages}
        if op == "measures":
            return {"ok": True}
        return super().__call__(op, args)


@pytest.mark.parametrize("reply", ["Whatever you think is best.", "Let me check with the client on that."])
def test_one_question_then_a_declared_hold(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply: str) -> None:
    """The firm's words leave whether it wants the form unsettled: the job asks its one question (set_unclear)
    before any draft. An answer that still settles nothing ends on the declared hold set_still_unclear, SMD's:
    the firm is asked nothing more and nothing is drafted on a guess. FALSIFIER: drop STILL_UNCLEAR from
    planned.NEEDS_SMD and the job ends help_set_still_unclear; let the order step ask twice and the second
    sitting asks again."""
    from packs.law_ca.documents import planned
    from workrunner_adapters import firm_answer

    monkeypatch.setenv(firm_answer.ENV, "1")
    ask = "Please send special interrogatories to each defendant still in the action. Not sure we need the form rogs."
    read = _undecided()
    first = AnsweringPlannedSeat(ask, [])
    assert _run(tmp_path, first, read) == "awaiting_firm:set_unclear"
    assert len(first.asked) == 1 and first.ops.count("ask:confirm") == 1
    assert not (tmp_path / "drafter-brief.txt").exists()
    later = AnsweringPlannedSeat(ask, [reply])
    # The answer's two reads, honest: the form still unsure for every party (round one's cells frozen); unsure is
    # never agreement, so the tiebreak reads too, and agrees.
    end = _run(tmp_path, later, read, FAKE_SETS_ANSWER=_tableof(read))
    assert end == f"needs_smd:{planned.STILL_UNCLEAR}" and planned.STILL_UNCLEAR in planned.NEEDS_SMD
    answer_runs = [ln for ln in (tmp_path / "sets.txt").read_text().splitlines() if ln.startswith("answer ")]
    assert len(answer_runs) == 3 and all("settled.json" in ln and "file-" not in ln for ln in answer_runs)
    assert later.asked == [] and not {"ask:dry", "ask:confirm", "file", "deliver:dry", "deliver:confirm"} & set(
        later.ops
    )
    assert not (tmp_path / "drafter-brief.txt").exists()  # nothing drafted on a guess


def _undecided() -> dict[str, Any]:
    """Special interrogatories to each defendant still in the action, the form unsure for every party."""
    scope = {"parties": "all", "set_types": ["special_interrogatories", "form_interrogatories"],
             "quote": "to each defendant still in the action", "stated_count": None}  # fmt: skip
    undecided = {
        "for": None,
        "for_quote": None,
        "not_for": None,
        "not_for_quote": None,
        "unsure_quote": "Not sure we need the form rogs",
    }
    return _read("special interrogatories", scope=scope, form_interrogatories=undecided)


def _tableof(read: dict[str, Any], **form: Any) -> dict[str, Any]:
    """A text read's table: read A's, the form's cells given ``form`` ({party: (state, basis, quote)})."""
    cells = []
    for c in read["cells"]:
        if c["set"] == "form_interrogatories" and c["party"] in form:
            state, basis, quote = form[c["party"]]
            c = {**c, "state": state, "basis": basis, "quotes": [quote] if quote else [], "ref": 1 if quote else None}
        cells.append(c)
    refs = [*read["refs"], *([{"quote": "Alpha", "parties": [THREE[0]]}] if form else [])]
    return {"refs": refs, "cells": cells, "passing": read["passing"]}


def test_an_answer_settles_the_open_form_cell_and_the_job_drafts_without_reading_the_papers_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round one leaves the form open for both parties; the firm's answer ("Just for Alpha") is read
    by two text reads, each told round one's frozen cells: the form goes to Alpha alone, the special
    interrogatories stand for both. The papers read is never paid a second time. FALSIFIER: re-run the papers
    read with the answer beside the request and its fake run is counted twice."""
    from workrunner_adapters import firm_answer

    monkeypatch.setenv(firm_answer.ENV, "1")
    ask = "Please send special interrogatories to each defendant still in the action. Not sure we need the form rogs."
    read = _undecided()
    first = AnsweringPlannedSeat(ask, [])
    assert _run(tmp_path, first, read) == "awaiting_firm:set_unclear"
    answer = "Just for Alpha, please."
    told = _tableof(read, **{THREE[0]: ("made", "named", "form rogs"),
                             THREE[2]: ("not_made", "not_asked", None)})  # fmt: skip
    later = AnsweringPlannedSeat(ask, [answer])
    end = _run(tmp_path, later, read, FAKE_SETS_ANSWER=told)
    # The plan now wants the form for Alpha beside the special interrogatories, and the library holds none of the
    # firm's served form sets: the Word sets are drafted and delivered, the note says the form was not prepared,
    # and nobody is asked (never a set_still_unclear hold, never a held Word set).
    assert end == "delivered"
    runs = (tmp_path / "runs.txt").read_text().splitlines()
    text_reads = (tmp_path / "sets.txt").read_text().splitlines()
    # Round one: read B and, the form being unsure (never agreement), the tiebreak; each ran once, replayed after.
    assert sum(ln.startswith("request ") for ln in text_reads) == 2
    answers = [ln for ln in text_reads if ln.startswith("answer ")]
    assert len(answers) == 2 and all(ln.endswith(" settled=6") for ln in answers)  # round one's six agreed cells
    # Pick and read A once, the dismissal's second read, B and C, the answer's two; then the four runs that draft
    # and check the Word sets.
    assert len(runs) == 2 + 1 + 2 + 2 + 4


def _as_v6(tmp: Path, *, requeue: bool = False) -> None:
    """The job as version 6 left it, waiting at ``order``: its kind version 6, its index on brief v4. ``requeue``: its question withdrawn, so it is picked up at ``order`` with no answer (a
    v6 job that had indexed and not yet planned when version 7 arrived)."""
    import sqlite3

    from workrunner.core import hashing

    (db,) = list((tmp / "workrunner").rglob("state.db"))
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE jobs SET kind_version = 6")
        for step, raw in conn.execute("SELECT step, result_json FROM step_results").fetchall():
            if step == "order_index":
                index = {**json.loads(raw), "briefs": "v4"}
                conn.execute("UPDATE step_results SET result_json = ?, result_hash = ? WHERE step = 'order_index'",
                             (hashing.canonical(index), hashing.sha256_of(index)))  # fmt: skip
        if requeue:
            conn.execute("UPDATE waits SET state = 'cancelled' WHERE state = 'open'")
            conn.execute("UPDATE jobs SET state = 'queued', run_after = NULL")
    conn.close()


def _as_v4_read(read: dict[str, Any], sets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The papers read as brief v4 wrote it: v4's set entries in place of the cell table."""
    v4 = {k: v for k, v in read.items() if k not in ("refs", "cells", "passing")}
    return {**v4, "sets": sets or [], "general": None, "answer_mode": None}


def test_a_v6_job_waiting_on_its_answer_resumes_with_every_cell_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job of version 6, indexed on brief v4, that asked set_unclear before version 7 arrived: no round one of
    two reads stands behind its question, so its answer's two reads decide every cell (``settled.json`` empty),
    and no text read stands in for round one. FALSIFIER: replay a round one for it and the stand-in and read B
    are paid for a question they never asked."""
    from workrunner_adapters import firm_answer

    monkeypatch.setenv(firm_answer.ENV, "1")
    ask = "Please send special interrogatories to each defendant still in the action. Not sure we need the form rogs."
    read = _undecided()
    assert _run(tmp_path, AnsweringPlannedSeat(ask, []), read) == "awaiting_firm:set_unclear"
    before = (tmp_path / "sets.txt").read_text().splitlines()
    _as_v6(tmp_path)
    told = _tableof(read, **{THREE[0]: ("made", "named", "form rogs"), THREE[2]: ("not_made", "not_asked", None)})
    end = _run(tmp_path, AnsweringPlannedSeat(ask, ["Just for Alpha, please."]), _as_v4_read(read),
               FAKE_SETS_ANSWER=told)  # fmt: skip
    assert end == "delivered"  # the form for Alpha, which the library cannot fill, is noted; the Word sets go
    after = (tmp_path / "sets.txt").read_text().splitlines()[len(before) :]
    assert [ln.split()[0] for ln in after] == ["answer", "answer"]  # no stand-in, no read B: the answer's two
    assert all(ln.endswith(" settled=0") for ln in after)  # every cell open: nothing frozen


def test_a_v4_indexed_job_is_decided_by_the_text_reads_and_its_reads_v4_sets_are_ignored(tmp_path: Path) -> None:
    """A job indexed on brief v4 reaches ``order`` under version 7 with no answer: its papers read is in the v4
    shape, whose set entries ("all three sets to everyone") are ignored; the text stand-in reads for A beside
    read B, and the order is theirs: Gamma's two sets. FALSIFIER: take the v4 read's entries and Alpha gets sets."""
    one = {"scope": {"parties": [THREE[2]], "set_types": ["special_interrogatories", "requests_for_admission"],
                     "quote": "Gamma Example District", "stated_count": {"n": 2, "quote": "special interrogatories and requests"}}}  # fmt: skip
    quote = "special interrogatories and requests for admission"
    read = _read(quote, **one)
    assert _run(tmp_path, PlannedSeat(ask=GAMMA_ASK), read) == "asked_firm:set_unclear"  # parked at order
    _as_v6(tmp_path, requeue=True)
    wide = [{"set_type": st, "for": "all", "for_quote": quote, "not_for": None, "not_for_quote": None}
            for st in SET_TYPES[:3]]  # fmt: skip
    plain = {**read, "scope": {**read["scope"], "stated_count": None}}
    seat = PlannedSeat(ask=GAMMA_ASK)
    end = _run(tmp_path, seat, _as_v4_read(plain, wide), FAKE_SETS={k: read[k] for k in ("refs", "cells", "passing")})
    assert end == "delivered", end
    drafts = sorted(n for n in seat.filed if n.startswith("Set "))
    assert drafts == ["Set 1 - GAMMA EXAMPLE DISTRICT.docx", "Set 2 - GAMMA EXAMPLE DISTRICT.docx"]
    text_reads = (tmp_path / "sets.txt").read_text().splitlines()
    assert sum(ln.startswith("request ") for ln in text_reads) == 1 + 2  # sitting one's B; then the stand-in and B


# -- design D: a two-defendant matter whose complaint is a scan, with Does and a dismissal known from an email --

SCAN_CAPTION = (
    "PAT QUILL, Plaintiff, v. DANA ROE, an individual; ROE HAULING, INC., a corporation; LEE PARK; and DOES 1 "
    "through 50, inclusive, Defendants."
)
SCAN_BODY = (
    "4. Defendant DANA ROE was operating a truck owned by Defendant ROE HAULING, INC. 5. ROE HAULING, INC. was the "
    "employer of DANA ROE. 6. Defendant LEE PARK was the driver of the second vehicle."
)
SCAN_EMAIL = (
    "Subject: Re: Quill\nFrom: counsel@example.test\nTo: firm@example.test\nDate: Mon, 02 Nov 2026 10:00:00 -0700\n\n"
    "We have signed the dismissal of Lee Park and will file it next week.\n"
)
SCAN_LISTING = [
    {"id": "s-1", "name": "Scan_0041.pdf", "folder": "Pleadings"},
    {"id": "s-2", "name": "Re Quill.eml", "folder": "Correspondence"},
]
SCAN_PARTIES = ("DANA ROE", "ROE HAULING, INC.", "LEE PARK")
SCAN_RECORDS = {
    "parties": [{"name": "Pat Quill", "side": "client", "roles": ["Plaintiff"]}]
    + [{"name": n, "side": "other", "roles": ["Defendant"]} for n in SCAN_PARTIES]
}


class ScanSeat(PlannedSeat):
    """The matter's complaint is a scan whose first page only the seat's page store has read; Lee Park's
    dismissal is signed and not filed, known only from a saved email the pick never chose."""

    def __init__(self, ask: str) -> None:
        super().__init__(ask)
        from workrunner_adapters.tests.chron_fakes import fake_pdf

        self.pdf = fake_pdf("", SCAN_BODY)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_matter":
            dest = Path(args["dest"])
            laid = []
            for row, data in zip(SCAN_LISTING, (self.pdf, SCAN_EMAIL.encode()), strict=True):
                name = file_marks.laid_name(row["id"], row["name"])
                (dest / name).write_bytes(data)
                laid.append((row["id"], name))
            file_marks.write_layout(dest, laid)
            return {"ok": True, "files": 2}
        if op == "order_listing":
            Path(args["dest"]).write_text(json.dumps(SCAN_LISTING))
            return {"ok": True, "files": len(SCAN_LISTING)}
        if op == "matter_parties":
            Path(args["dest"]).write_text(json.dumps(SCAN_RECORDS))
            return {"ok": True, "parties": 4}
        if op == "page_readings":
            self.ops.append(op)
            mine = args["sha256"] == hashlib.sha256(self.pdf).hexdigest()
            held = {"1": f"HANDWRITING: no\n{SCAN_CAPTION}"} if mine else {}
            return {"ok": True, "pages": {str(p): held.get(str(p)) for p in args["pages"]}}
        return super().__call__(op, args)


def _scan_read() -> dict[str, Any]:
    """The planner's v4 read: two defendants planned, the Does listed as printed, Lee Park left out on the
    email's signed dismissal, roles as a list each with its quote, a typed doubt about the Does."""
    cap = {"file_id": "s-1", "page": 1}

    def role(value: str, quote: str) -> dict[str, Any]:
        return {"value": value, "file_id": "s-1", "page": 2, "quote": quote}

    return {
        "complaint": {**cap, "quote": SCAN_CAPTION},
        "caption_names": [*SCAN_PARTIES, "DOES 1 through 50, inclusive"],
        "defendants": [
            {"name": "DANA ROE", **cap, "quote": "DANA ROE", "roles": [role("driver", "DANA ROE was operating a truck")]},
            {"name": "ROE HAULING, INC.", **cap, "quote": "ROE HAULING, INC.",
             "roles": [role("owner", "a truck owned by Defendant ROE HAULING, INC."),
                       role("employer", "ROE HAULING, INC. was the employer of DANA ROE")]},
            {"name": "LEE PARK", **cap, "quote": "LEE PARK", "roles": [role("driver", "LEE PARK was the driver")]},
        ],
        "our_client": [{"name": "Pat Quill"}],
        "scope": {"parties": "all", "quote": "every defendant", "stated_count": None},
        "excluded": [{"name": "LEE PARK", "reason": "dismissal_unfiled", "file_id": "s-2", "page": 1,
                      "quote": "signed the dismissal of Lee Park", "effect": "filed_said_no",
                      "act": "request_for_dismissal"}],
        "dismissals": [{"file_id": "s-2", "page": 1, "quote": "signed the dismissal of Lee Park"}],
        "doe_amendments": [],
        "unsure": [{"about": "doe", "text": "whether the Doe defendants get sets"}],
        "refs": [{"quote": "every defendant", "parties": "all"}],
        "cells": [
            {"party": n, "set": st, "state": "made", "basis": "usual", "quotes": ["propound discovery"], "ref": 0}
            if st != "form_interrogatories" else
            {"party": n, "set": st, "state": "not_made", "basis": "not_asked", "quotes": [], "ref": None}
            for n in SCAN_PARTIES[:2] for st in SET_TYPES
        ],
        "passing": [],
    }  # fmt: skip


SCAN_SECOND = {"file_id": "s-2", "page": 1, "quote": "We have signed the dismissal of Lee Park and will file it next week.",
               "act": "request_for_dismissal", "signed_quote": None, "filed_quote": None}  # fmt: skip


def test_a_two_defendant_matter_with_a_scan_does_and_an_unfiled_dismissal_plans_without_a_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Design D on the real runner: the scanned complaint's caption is read from the seat's page store, the
    dismissal email is opened by code (the fake pick chose files that are not it), the Does get no set and no
    line, the signed and unfiled dismissal leaves Lee Park out on a general ask, roles reach the brief, and the
    firm is asked nothing. Every name invented; no rule names one."""
    from workrunner_adapters import doc_pages
    from workrunner_adapters.tests.chron_fakes import FakeTools

    monkeypatch.setattr(doc_pages, "default_tools", FakeTools)
    monkeypatch.setenv("FAKE_PICK", json.dumps({"files": ["s-1"]}))  # the agent ranks the scan; never the email
    seat = ScanSeat("Please propound discovery to every defendant.")
    end = _run(tmp_path, seat, _scan_read(), FAKE_DISMISSAL=SCAN_SECOND)
    assert end == "delivered"
    assert seat.asked == [] and "ask:dry" not in seat.ops  # no question to the firm
    assert "page_readings" in seat.ops  # the scan's caption came from the seat's store: nothing paid
    drafts = [n for n in seat.filed if n.startswith("Set ")]
    assert drafts and not any("PARK" in n or "DOES" in n for n in drafts)
    # A file name never ends a name in its own period before ".docx" ("ROE HAULING, INC (owner).docx").
    assert {"DANA ROE", "ROE HAULING, INC."} <= {p for n in drafts for p in SCAN_PARTIES if p.rstrip(".") in n}
    brief = (tmp_path / "drafter-brief.txt").read_text()
    assert "ROE HAULING, INC. (the owner and employer)" in brief and "DOES" not in brief
    coverage = seat.delivered[-1]["coverage"]
    assert coverage[0] == "This covers: 1. DANA ROE; 2. ROE HAULING, INC."
    assert f"Not covered: LEE PARK, because {order.REASONS['dismissal_unfiled']}." in coverage
    assert not any("DOES" in line for line in coverage)
    # S3: the plan's own lines reach the filed note ("Check before serving"), the Doe line among them.
    from records_contract import order_rules

    assert order_rules.DOE_NOTE in _filed_note(tmp_path)


def _filed_note(tmp: Path) -> str:
    """The filed note's text, as code wrote it into its Word file."""
    import io
    import zipfile

    for path in (tmp / "workrunner").rglob("*"):
        data = path.read_bytes() if path.is_file() else b""
        if data.startswith(b"PK"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml").decode() if "word/document.xml" in z.namelist() else ""
            if "Check before serving" in xml:
                return xml
    raise AssertionError("no note kept")
