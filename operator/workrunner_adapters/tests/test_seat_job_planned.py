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
from workrunner_adapters import seat_job
from workrunner_adapters.worker_cli import CliWorker

JOB = "01HYYYYYYYYYYYYYYYYYYYYYYY"
ASK = "Please prepare special interrogatories and requests for admission to each defendant still in the action."
COMPLAINT = (
    "OMEGA EXAMPLE, Plaintiff, v. ALPHA EXAMPLE CORP; BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT; and DOES 1 "
    "through 20, Defendants.\f1. Defendant ALPHA EXAMPLE CORP was the driver of the vehicle.\n"
)
DISMISSAL = "REQUEST FOR DISMISSAL. Plaintiff dismisses BETA EXAMPLE LLC with prejudice.\n"
LISTING = [
    {"id": "c-1", "name": "Complaint.txt", "folder": "Pleadings"},
    {"id": "c-2", "name": "Request for Dismissal.txt", "folder": "Pleadings"},
]
THREE = ("ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", "GAMMA EXAMPLE DISTRICT")
RECORDS = {
    "parties": [{"name": "Omega Example", "side": "client", "roles": ["Plaintiff"]}]
    + [{"name": n.title(), "side": "other", "roles": ["Defendant"]} for n in THREE]
}


def _read(**more: Any) -> dict[str, Any]:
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
            }
        ],  # fmt: skip
        "dismissals": [{"file_id": "c-2", "page": 1, "quote": "Plaintiff dismisses BETA EXAMPLE LLC"}],
        "doe_amendments": [],
        "unsure": [],
    }
    got.update(more)
    return got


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
    (out / "pleadings.json").write_text(json.dumps({"files": ["c-1", "c-2"]}))
elif "order_read.json" in task:
    (out / "order_read.json").write_text(os.environ["FAKE_ORDER_READ"])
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


def _run(tmp: Path, seat: PlannedSeat, read: dict[str, Any]) -> str:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_ORDER_READ"] = json.dumps(read)
    try:
        return seat_job.run_job(
            JOB,
            home_root=tmp / "workrunner",
            seat=seat,
            make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"),
            cap_usd=20.0,
        )
    finally:
        del os.environ["FAKE_ORDER_READ"]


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


def test_two_kinds_of_set_to_one_defendant_and_a_stated_count_of_two(tmp_path: Path) -> None:
    """A variation the fix was not built from: one defendant, two kinds of set. A request whose "2" counts the
    sets, read as a count of parties, is a count that is not the planned one: held for SMD, nothing drafted."""
    one = {"scope": {"parties": [THREE[2]], "set_types": ["special_interrogatories", "requests_for_admission"],
                     "quote": "to each defendant still in the action", "stated_count": None}}  # fmt: skip
    rest = [{"name": n, "reason": "not_requested"} for n in THREE[:2]]
    seat = PlannedSeat()
    assert _run(tmp_path / "a", seat, _read(**one, excluded=rest)) == "delivered"
    drafts = sorted(n for n in seat.filed if n.startswith("Set "))
    assert drafts == ["Set 1 - GAMMA EXAMPLE DISTRICT.docx", "Set 2 - GAMMA EXAMPLE DISTRICT.docx"]
    assert seat.delivered[-1]["coverage"][0] == "This covers: 1. GAMMA EXAMPLE DISTRICT."
    counted = {"scope": {**one["scope"], "stated_count": {"n": 2, "quote": "special interrogatories and requests"}}}
    seat = PlannedSeat()
    assert _run(tmp_path / "b", seat, _read(**counted, excluded=rest)) == "needs_smd:order_check_failed"
    assert not {"file", "deliver:dry", "ask:dry"} & set(seat.ops)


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


def test_form_interrogatories_with_none_of_the_firms_served_sets_ask_for_one_once_and_spend_nothing(
    tmp_path: Path,
) -> None:
    """The Captain's call (2026-12-05, restored in #4546): a job may ask the firm one fixed question from its
    list. A request whose planner's checked read wants form interrogatories, when the firm's library holds none
    of its own served sets, asks form_example_needed once per job, after the plan and before any draft is paid
    for (whether a mentioned form is wanted is the planner's read: second review of #4611)."""
    from workrunner.core.registry import Registry
    from workrunner.core import responses

    ask = "FROGs to each defendant still in the action, please."
    scope = {"parties": "all", "set_types": ["form_interrogatories"], "quote": "to each defendant still in the action",
             "stated_count": None}  # fmt: skip
    form = {"for": "all", "for_quote": "FROGs to each defendant", "not_for": [], "not_for_quote": None}
    read = _read(scope=scope, form_interrogatories=form)
    seat = PlannedSeat(ask=ask)
    assert _run(tmp_path, seat, read) == "asked_firm:form_example_needed"
    decl = Registry([seat_job.PACK_KINDS]).get("discovery_set").decl  # type: ignore[union-attr]
    assert seat.asked == [responses.NEED_PREFIX + responses.question_text(decl, "form_example_needed")]
    assert (tmp_path / "runs.txt").read_text().count("run") == 2  # the planner's pick and read; no draft
    assert not (tmp_path / "drafter-brief.txt").exists()
    assert not {"file", "stop", "deliver:dry", "deliver:confirm"} & set(seat.ops)
    again = PlannedSeat(ask=seat.ask)
    assert _run(tmp_path, again, read) == "asked_firm:form_example_needed"  # the next offer asks nothing more
    assert again.asked == [] and "ask:dry" not in again.ops
