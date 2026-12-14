"""The request planner's work_order kind, dry, on the real runner (reworked 2026-12-09). Made-up matter.

An agent reads; code keeps the safety lines (records_contract.order). The agent program is played by a fake
command: a pick run writes pleadings.json, a read run writes order_read.json from the answers the test sets,
and a consult (the runner's second agent) sends a failed read back once. A wrong quote, a dropped defendant,
our own client or a count that is not the number stated each holds after that one return; a correct answer
is the order, scored against an answer key.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tomllib
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.work_order import job, page_read, papers
from records_contract import order
from workrunner.core import declaration
from workrunner_adapters import doc_pages, order_rehearsal, rehearse_job
from workrunner_adapters.tests.chron_fakes import FakeTools, fake_pdf

KIND = Path(__file__).resolve().parents[1] / "kinds" / "work_order"
CONTRACT = Path(__file__).resolve().parents[3] / "connectors" / "_contract" / "records_contract"

COMPLAINT = "Pleadings/Complaint for Damages.txt"
BLOCK = (
    "v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT, a public entity; "
    "and DOES 1 through 50, inclusive, Defendants."
)
PAGE = (
    " 1   ZETA EXAMPLE LAW\n 2   Attorneys for Plaintiff\n 4        SUPERIOR COURT OF THE STATE OF CALIFORNIA\n"
    " 7   OMEGA EXAMPLE, an individual,          )   Case No. 24-0001\n 8              Plaintiff,              )\n"
    " 9   v. ALPHA EXAMPLE CORP, a corporation;  )   COMPLAINT FOR DAMAGES\n"
    "10   BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT, a public entity; and DOES 1 through 50, inclusive, Defendants.\n"
    "\f1. Defendant ALPHA EXAMPLE CORP owns the lot.\n"
)
THREE = ["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", "GAMMA EXAMPLE DISTRICT"]
ASK = "Hi, please prepare special interrogatories to each defendant still in the action. Thanks"
RECORDS = [{"name": "Omega Example", "side": "client", "roles": ["Plaintiff"]}] + [
    {"name": n.title(), "side": "other"} for n in THREE
]


@pytest.fixture(autouse=True, scope="module")
def _the_contract_is_this_checkouts() -> None:
    """A step's child imports records_contract from site-packages (workrunner/core/executor.py CHILD_ENV): a
    stale copy is named here instead of failing as a wrong order."""
    import records_contract

    installed = Path(records_contract.__file__).resolve().parent
    stale = sorted(p.name for p in CONTRACT.glob("*.py") if not (installed / p.name).is_file()
                   or (installed / p.name).read_bytes() != p.read_bytes())  # fmt: skip
    if stale:
        pytest.fail(f"records_contract in this python ({installed}) is not this checkout's ({', '.join(stale)} differ)")


def _cite(name: str) -> dict[str, Any]:
    return {"name": name, "file_id": COMPLAINT, "page": 1, "quote": name}


GOOD: dict[str, Any] = {
    "complaint": {"file_id": COMPLAINT, "page": 1, "quote": "v. ALPHA EXAMPLE CORP, a corporation;"},
    "caption_names": list(THREE),
    "defendants": [_cite(n) for n in THREE],
    "our_client": [{"name": "Omega Example"}],
    "scope": {"parties": "all", "quote": "to each defendant still in the action", "stated_count": None},
    "excluded": [],
    "dismissals": [],
    "doe_amendments": [],
    "unsure": [],
}  # fmt: skip
SET_TYPES = ("special_interrogatories", "requests_for_admission", "requests_for_production", "form_interrogatories")


def table(parties: list[str], made: dict[str, str], who: str = "each defendant still in the action") -> dict[str, Any]:
    """Briefs v5 (two reads): the honest cell table for ``parties``, each set in ``made`` asked by name with its
    quote for every party (``who`` the words that point at them all), every other set not asked."""
    cells = [
        {"party": n, "set": st, "state": "made", "basis": "named", "quotes": [made[st]], "ref": 0} if st in made else
        {"party": n, "set": st, "state": "not_made", "basis": "not_asked", "quotes": [], "ref": None}
        for n in parties for st in SET_TYPES
    ]  # fmt: skip
    return {"refs": [{"quote": who, "parties": "all"}], "cells": cells, "passing": []}


GOOD.update(table(THREE, {"special_interrogatories": "special interrogatories"}))


def _with(**more: Any) -> dict[str, Any]:
    got = copy.deepcopy(GOOD)
    got.update(copy.deepcopy(more))
    return got


FAKE = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
inputs = Path(re.search(r"Your inputs folder: (.+)", task).group(1).strip())
state = Path(sys.argv[1])
if "second.json" in task:
    n = len(list(state.glob("consult-*")))
    (state / f"consult-{n}").write_text("")
    (out / "second.json").write_text(json.dumps({"decision": "rerun", "note": f"Check every quote against its page ({n}).",
                                                 "cause": "output_shape", "seen": "a check failed"}))
elif "pleadings.json" in task:
    (state / "pick").write_text((inputs / "listing.json").read_text())
    (out / "pleadings.json").write_text(json.dumps({"files": json.loads(os.environ["FAKE_PICK"])}))
elif "sets_read.json" in task:  # read B (and C): text only, blind to A; honest unless the test says otherwise
    n = len(list(state.glob("sets-*")))
    (state / f"sets-{n}").write_text("\\n".join(sorted(p.name for p in inputs.iterdir())))
    last = json.loads(os.environ["FAKE_READS"])[-1]
    told = json.loads(os.environ.get("FAKE_SETS") or "null")
    (out / "sets_read.json").write_text(json.dumps(told or {k: last.get(k, []) for k in ("refs", "cells", "passing")}))
elif "dismissal_read.json" in task:  # a claimed dismissal's second read
    n = len(list(state.glob("dismissal-*")))
    (state / f"dismissal-{n}").write_text((inputs / "pages.txt").read_text())
    (out / "dismissal_read.json").write_text(os.environ.get("FAKE_DISMISSAL") or json.dumps({"quote": None, "act": "none"}))
else:
    n = len(list(state.glob("read-*")))
    (state / f"read-{n}").write_text("\\n".join(sorted(p.name for p in inputs.iterdir())))
    (state / f"brief-{n}").write_text(task)
    plan = json.loads(os.environ["FAKE_READS"])
    (out / "order_read.json").write_text(json.dumps(plan[min(n, len(plan) - 1)]))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0}))
"""

SETS = {
    "srog-alpha.txt": ("special_interrogatories", "ALPHA EXAMPLE CORP"),
    "srog-beta.txt": ("special_interrogatories", "BETA EXAMPLE LLC"),
    "srog-gamma.txt": ("special_interrogatories", "GAMMA EXAMPLE DISTRICT"),
    "rfa-alpha.txt": ("requests_for_admission", "ALPHA EXAMPLE CORP"),
    "rfa-beta.txt": ("requests_for_admission", "BETA EXAMPLE LLC"),
}


def _set(party: str, kind: str, extra: str = "") -> str:
    body = " ".join(f"Request {i}: state each fact about the incident on the example road." for i in range(1, 30))
    return (
        f"PROPOUNDING PARTY: Plaintiff\nRESPONDING PARTY: {party}\n{kind.upper()}, SET ONE, TO {party}\n{body}\n{extra}"
    )


def _key(tmp: Path, *, beta_extra: str = "") -> Path:
    keyed = tmp / "key"
    keyed.mkdir()
    for name, (kind, party) in SETS.items():
        (keyed / name).write_text(_set(party, kind, beta_extra if name == "rfa-beta.txt" else ""))
    key = {"parties": THREE, "sets": [{"path": n, "type": k, "party": p} for n, (k, p) in SETS.items()]}
    (keyed / "key.json").write_text(json.dumps(key))
    return keyed / "key.json"


def _run(tmp: Path, reads: list[Any], *, ask: str = ASK, records: list[dict[str, Any]] | None = None,
         key: Path | None = None, pick: list[str] | None = None, files: dict[str, bytes] | None = None,
         store: Path | None = None, dismissal: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    src = tmp / "src"
    (src / "Pleadings").mkdir(parents=True)
    (src / COMPLAINT).write_text(PAGE)
    (src / "Investigation").mkdir()
    (src / "Investigation" / "Police Report.txt").write_text("report")
    for rel, data in (files or {}).items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_bytes(data)
    (tmp / "fake.py").write_text(FAKE)
    (tmp / "ask.txt").write_text(ask)
    (tmp / "fake-state").mkdir()
    (tmp / "parties.json").write_text(json.dumps({"parties": RECORDS if records is None else records}))
    argv = ["--kind", "work_order", "--src", str(src), "--ask-file", str(tmp / "ask.txt"), "--matter", "24-0001",
            "--parties", str(tmp / "parties.json"), "--out", str(tmp / "out"), "--state", str(tmp / "state"),
            "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp / 'fake-state'}", "--timeout-s", "60"]  # fmt: skip
    if key is not None:
        argv += ["--key", str(key)]
    if store is not None:
        argv += ["--page-store", str(store)]
    os.environ["FAKE_READS"], os.environ["FAKE_PICK"] = json.dumps(reads), json.dumps(pick or [COMPLAINT])
    os.environ["FAKE_DISMISSAL"] = json.dumps(dismissal) if dismissal else ""
    try:
        return order_rehearsal.run(rehearse_job.build_parser().parse_args(argv), rehearse_job.PACK_KINDS)
    finally:
        del os.environ["FAKE_READS"], os.environ["FAKE_PICK"], os.environ["FAKE_DISMISSAL"]


def test_a_correct_answer_is_the_order_scored_against_the_hand_finished_sets(tmp_path):
    line = _run(tmp_path, [GOOD], key=_key(tmp_path))
    assert line["ending"] == {"state": "finished", "help": None} and line["sent_back"] == 0
    # A v4 order carries the read; its lines are the one decision (documents/sets_decided.py), made on the dry
    # order too: one set for each of the three parties. Design D's counts are reported, each 0 here.
    counted = dict.fromkeys(order_rehearsal.COUNTED, 0)
    assert line["order"] == {"ending": "planned", "lines": 3, "parties": 3, "excluded": [], "opened": 1,
                             "reply_lines": 1, **counted}  # fmt: skip
    assert line["score"] == {"key_parties": 3, "order_parties": 3, "matched": 3, "missing_positions": [], "extra": 0,
                             "met": True}  # fmt: skip
    assert line["alike"]["special_interrogatories"] == {"sets": 3, "min": 1.0, "mean": 1.0, "near_identical": True}
    # the read saw the request, the records, the one paper picked (by code's own read of it) and its map
    seen = (tmp_path / "fake-state" / "read-0").read_text().split("\n")
    assert seen == ["file-1.txt", "opened.json", "records.json", "request.txt"]
    # read B saw the request and the party table code verified, nothing of the papers or of read A; no tiebreak
    assert (tmp_path / "fake-state" / "sets-0").read_text().split("\n") == ["parties.json", "request.txt"]
    assert not (tmp_path / "fake-state" / "sets-1").exists()


WRONG = {
    "a wrong quote": (_with(defendants=[_cite("ALPHA EXAMPLE CORP"), _cite("BETA EXAMPLE LLC"),
                                        {**_cite("GAMMA EXAMPLE DISTRICT"), "quote": "GAMMA EXAMPLE DISTRICT LLC"}]),
                      None, "quote_not_found"),
    "a dropped defendant": (_with(defendants=[_cite("ALPHA EXAMPLE CORP"), _cite("BETA EXAMPLE LLC")],
                                  caption_names=["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC"]), None, "party_dropped"),
    "our own client": (GOOD, [{"name": "Beta Example LLC", "side": "client", "roles": ["Defendant"]},
                              {"name": "Alpha Example Corp", "side": "other"}], "client_planned"),
}  # fmt: skip


@pytest.mark.parametrize("case", sorted(WRONG))
def test_a_wrong_answer_goes_back_to_the_agent_once_then_holds(tmp_path, case):
    """FALSIFIER: take the read as it is and each of these drafts the wrong parties; let it go back without
    end and the request never holds."""
    answer, records, problem = WRONG[case]
    line = _run(tmp_path, [answer], records=records)
    assert line["ending"] == {"state": "waiting_help", "help": "order_check_failed"}, case
    assert problem in line["problems"] and line["sent_back"] == 1 and line["order"] is None
    assert len(list((tmp_path / "fake-state").glob("read-*"))) == 2  # the first read, and the one return


def test_a_read_sent_back_that_comes_back_right_is_the_order(tmp_path):
    line = _run(tmp_path, [WRONG["a wrong quote"][0], GOOD])
    assert line["ending"] == {"state": "finished", "help": None} and line["sent_back"] == 1
    assert line["order"]["parties"] == 3


def test_an_unsure_read_holds_without_going_back(tmp_path):
    line = _run(tmp_path, [_with(unsure=["whether BETA was dismissed"])])
    assert line["ending"] == {"state": "waiting_help", "help": "agent_unsure"} and line["sent_back"] == 0


def test_a_pick_outside_the_listing_is_skipped_and_the_complaint_opens_by_its_name(tmp_path):
    """Design D (e): code chooses the complaint by the law's name for it; the agent's pick only ranks the rest,
    and an id not in the listing is skipped, never a refusal."""
    line = _run(tmp_path, [GOOD], pick=["Elsewhere/Another matter.txt"])
    assert line["ending"] == {"state": "finished", "help": None} and line["order"]["opened"] == 1


def test_a_set_type_that_differs_across_defendants_is_not_near_identical(tmp_path):
    extra = " ".join(f"Admit that clause {i} of the example contract binds you." for i in range(40))
    line = _run(tmp_path, [GOOD], key=_key(tmp_path, beta_extra=extra))
    assert line["alike"]["requests_for_admission"]["near_identical"] is False
    assert line["alike"]["special_interrogatories"]["near_identical"] is True


def test_picked_ids_are_the_listings_own_once_ranked_and_cut_to_the_room_never_refused():
    rows = [{"id": "a", "name": "A", "folder": ""}, {"id": "b", "name": "B", "folder": ""}]
    assert job.picked({"files": ["b", "a"]}, rows).ids == ["b", "a"]
    assert job.picked({"files": ["a", "a", "c"]}, rows).ids == ["a"]
    many = [{"id": f"f{i}", "name": f"Letter {i}", "folder": ""} for i in range(13)]
    got = job.picked({"files": [r["id"] for r in many]}, many)
    assert len(got.ids) == job.MAX_OPEN and got.not_opened == 1
    # A complaint named as one is opened whatever the pick says.
    pleading = [*rows, {"id": "c", "name": "First Amended Complaint.pdf", "folder": ""}]
    assert job.picked(None, pleading).ids == ["c"]
    for bad in ({"files": []}, {"files": ["c"]}, None, []):
        with pytest.raises(job.Unusable):
            job.picked(bad, rows)


def test_the_kind_declares_one_return_to_the_agent_its_stops_and_no_effect():
    decl = declaration.load(KIND / "kind.toml")
    assert [s.id for s in decl.steps] == ["index", "read"] and decl.effects == {}
    assert decl.second_rounds == 1 and decl.second_stops == (order.CHECK_FAILED,)
    raw = tomllib.loads((KIND / "kind.toml").read_text())
    assert set(order.HELD) <= set(raw["stops"]) and job.WORK_FAILED in raw["stops"]
    read = next(s for s in raw["step"] if s["id"] == "read")
    assert read["timeout_s"] >= (len(job.PICK_RUNS) + len(job.READ_RUNS)) * job.RUN_TIMEOUT_S


# -- the three gaps of the 2026-12-11 run: a scanned complaint, an unfiled dismissal, a party's role ------------


SCANNED = "Pleadings/First Amended Complaint.pdf"
CAPTION = (
    "OMEGA EXAMPLE, an individual, Plaintiff, v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC; "
    "GAMMA EXAMPLE DISTRICT, a public entity; and DOES 1 through 50, inclusive, Defendants."
)


def _scanned_store(tmp: Path) -> tuple[bytes, Path]:
    """A complaint whose page 1 has no text layer, and the reading a litigation job already kept for it."""
    data = fake_pdf("", "2. Defendant BETA EXAMPLE LLC was the driver of the van that struck Plaintiff.")
    where = tmp / "page-store" / "pages" / hashlib.sha256(data).hexdigest() / "0123456789ab"
    where.mkdir(parents=True)
    (where / "1.json").write_text(json.dumps({"text": f"HANDWRITING: no\n{CAPTION}", "matter_ids": ["m-1"]}))
    return data, tmp / "page-store"


def _scanned_answer(**more: Any) -> dict[str, Any]:
    cite = [{"name": n, "file_id": SCANNED, "page": 1, "quote": n} for n in THREE]
    return _with(complaint={"file_id": SCANNED, "page": 1, "quote": "v. ALPHA EXAMPLE CORP, a corporation;"},
                 defendants=cite, **more)  # fmt: skip


def test_a_scanned_complaint_whose_transcription_names_the_defendants_yields_a_plan(tmp_path, monkeypatch):
    """FALSIFIER: read the text layer alone and page 1 is blank, so every quote fails and the request holds."""
    monkeypatch.setattr(doc_pages, "default_tools", FakeTools)
    data, store = _scanned_store(tmp_path)
    line = _run(tmp_path, [_scanned_answer()], files={SCANNED: data}, pick=[SCANNED], store=store)
    assert line["ending"] == {"state": "finished", "help": None} and line["order"]["parties"] == 3


def test_without_the_transcription_the_scanned_complaint_reads_blank_and_holds(tmp_path, monkeypatch):
    monkeypatch.setattr(doc_pages, "default_tools", FakeTools)
    data, _store = _scanned_store(tmp_path)
    line = _run(tmp_path, [_scanned_answer()], files={SCANNED: data}, pick=[SCANNED])
    assert line["ending"]["help"] == "order_check_failed" and "quote_not_found" in line["problems"]


EMAIL = "Correspondence/Re Omega v Alpha.eml"


def _email() -> bytes:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Re: Omega v. Alpha", "defense@example.test", "firm@example.test"
    msg.set_content("Attached is the request for dismissal of BETA EXAMPLE LLC, signed by both sides. "
                    "We will file it once the settlement check clears.")  # fmt: skip
    return bytes(msg)


UNFILED_QUOTE = "request for dismissal of BETA EXAMPLE LLC, signed by both sides"


def test_a_dismissal_known_only_from_an_email_leaves_the_party_out_with_its_quote(tmp_path):
    """FALSIFIER: open filed papers only and BETA, whose signed dismissal is unfiled, is served discovery."""
    left = [{"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled", "file_id": EMAIL, "page": 1,
             "quote": UNFILED_QUOTE, "effect": "filed_said_no", "act": "request_for_dismissal"}]  # fmt: skip
    second = {"file_id": EMAIL, "page": 1, "quote": UNFILED_QUOTE, "act": "request_for_dismissal",
              "signed_quote": None, "filed_quote": None}  # fmt: skip
    two = _with(excluded=left, **table(THREE[::2], {"special_interrogatories": "special interrogatories"}))
    line = _run(tmp_path, [two], files={EMAIL: _email()}, pick=[COMPLAINT, EMAIL], dismissal=second)
    assert line["ending"] == {"state": "finished", "help": None}
    assert line["order"]["parties"] == 2 and line["order"]["excluded"] == ["dismissal_unfiled"]
    assert line["order"]["opened"] == 2 and line["order"]["reply_lines"] == 2
    # The second read was given the cited page, never read A's quote beside it.
    assert "signed by both sides" in (tmp_path / "fake-state" / "dismissal-0").read_text()


def test_a_dismissal_the_second_read_does_not_find_is_dropped_and_the_party_planned(tmp_path):
    """Design section 6: read A claims a dismissal; the second read, on the same page, finds no sentence that
    dismisses the party (a motion denied). The claim is dropped and counted, the party planned, nobody asked.
    FALSIFIER: trust read A alone and BETA is left out of every set."""
    left = [{"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled", "file_id": EMAIL, "page": 1,
             "quote": UNFILED_QUOTE, "effect": "filed_said_no", "act": "request_for_dismissal"}]  # fmt: skip
    line = _run(tmp_path, [_with(excluded=left)], files={EMAIL: _email()}, pick=[COMPLAINT, EMAIL],
                dismissal={"file_id": EMAIL, "page": 1, "quote": None, "act": "none"})  # fmt: skip
    assert line["ending"] == {"state": "finished", "help": None}
    assert line["order"]["parties"] == 3 and line["order"]["excluded"] == [] and line["order"]["lines"] == 3


def test_the_read_is_told_the_kinds_roles_and_a_role_off_the_list_is_dropped_never_held(tmp_path):
    """Design D (b): a role off the kind's list is dropped and counted (records_contract.order_rules ``roles``),
    never a failed check that holds the request."""
    beta = {**_cite("BETA EXAMPLE LLC"), "roles": [{"value": "passenger", "file_id": COMPLAINT, "page": 1,
                                                    "quote": "BETA EXAMPLE LLC"}]}  # fmt: skip
    line = _run(tmp_path, [_with(defendants=[_cite("ALPHA EXAMPLE CORP"), beta, _cite("GAMMA EXAMPLE DISTRICT")])])
    assert line["ending"] == {"state": "finished", "help": None} and line["sent_back"] == 0
    brief = (tmp_path / "fake-state" / "brief-0").read_text()
    assert 'one of "driver" | "owner" | "employer"' in brief and "{roles}" not in brief
    # The kind's set types and what a request naming none means, from code (briefs v3 and v4, 2026-12-13).
    read = next(b.read_text() for b in (tmp_path / "fake-state").glob("brief-*") if "order_read.json" in b.read_text())
    assert '"form_interrogatories"' in read and "{set_types}" not in read and "{default_sets}" not in read
    assert (
        'exactly these sets: "special_interrogatories" | "requests_for_admission" | "requests_for_production"' in read
    )
    assert '"cells": [{"party"' in read and '"sets": [' not in read and '"set_types"' not in read


def test_three_defendants_one_dismissed_by_a_filed_request_for_dismissal(tmp_path):
    """A variation the fix was not built from: the dismissal is a filed paper, read beside the complaint."""
    dismissal = "Pleadings/Request for Dismissal.txt"
    filed = (
        "ENDORSED FILED Superior Court 11/02/2026\nREQUEST FOR DISMISSAL\n"
        "Plaintiff dismisses GAMMA EXAMPLE DISTRICT only, with prejudice."
    )
    left = [{"name": "GAMMA EXAMPLE DISTRICT", "reason": "dismissed", "file_id": dismissal, "page": 1,
             "quote": "dismisses GAMMA EXAMPLE DISTRICT only", "filed_quote": "ENDORSED FILED Superior Court 11/02/2026",
             "effect": "dismisses", "act": "request_for_dismissal"}]  # fmt: skip
    second = {"file_id": dismissal, "page": 1, "quote": "Plaintiff dismisses GAMMA EXAMPLE DISTRICT only, with prejudice.",
              "act": "request_for_dismissal", "signed_quote": None,
              "filed_quote": "ENDORSED FILED Superior Court 11/02/2026"}  # fmt: skip
    answer = _with(excluded=left, dismissals=[{k: left[0][k] for k in ("file_id", "page", "quote")}],
                   **table(THREE[:2], {"special_interrogatories": "special interrogatories"}))  # fmt: skip
    line = _run(tmp_path, [answer], files={dismissal: filed.encode()}, pick=[COMPLAINT, dismissal], dismissal=second)
    assert line["ending"] == {"state": "finished", "help": None}
    assert line["order"]["parties"] == 2 and line["order"]["excluded"] == ["dismissed"]


# -- briefs v4 and v5: the sets read in its declared shape, a v3 read adapted (2026-12-13) -----------------------


V4 = {**{k: v for k, v in GOOD.items() if k not in order.TABLE_KEYS},
      "sets": [{"set_type": "special_interrogatories", "for": "all", "for_quote": "special interrogatories to each",
                "not_for": None, "not_for_quote": None}], "general": None, "answer_mode": None}  # fmt: skip


def test_a_read_whose_sets_are_not_in_the_declared_shape_runs_once_more_and_never_asks_the_firm(tmp_path):
    """FALSIFIER: take a wrong shape as a set decision and a number where the parties belong is a guess."""
    bad = _with(cells="all")
    line = _run(tmp_path, [bad, GOOD])
    assert line["ending"] == {"state": "finished", "help": None} and line["sent_back"] == 0
    assert len(list((tmp_path / "fake-state").glob("read-*"))) == 2  # the read, and read:again
    for wrong in ({"cells": "all"}, {"refs": None}):
        with pytest.raises(job.Unusable):
            job._answer(_with(**wrong), "v5")
    for wrong in ({"sets": "all"}, {"answer_mode": "sometimes"}, {"general": "yes"}):
        with pytest.raises(job.Unusable):
            job._answer({**V4, **wrong}, "v4")
    v3 = {k: v for k, v in V4.items() if k not in order.READ_KEYS}
    with pytest.raises(job.Unusable):
        job._answer(v3, "v4")


def test_a_v3_read_is_adapted_to_the_v4_shape_so_there_is_one_decision():
    """A read of an older brief: each planned set asked "for all" with the scope's quote; the form takes its
    own read's lists. The adapted read is what the order carries."""
    v3 = {k: v for k, v in V4.items() if k not in order.READ_KEYS}
    v3["scope"] = {
        **GOOD["scope"],
        "set_types": ["requests_for_admission", "form_interrogatories"],
        "quote": "RFAs to all, FROGs to Alpha",
    }
    v3["form_interrogatories"] = {"for": ["ALPHA EXAMPLE CORP"], "for_quote": "FROGs to Alpha", "not_for": "",
                                  "not_for_quote": None}  # fmt: skip
    got = job._answer(v3, "v3")
    assert "set_types" not in got["scope"] and "form_interrogatories" not in got
    assert order.read_of(got) == {
        "sets": [
            {"set_type": "requests_for_admission", "for": "all", "for_quote": "RFAs to all, FROGs to Alpha",
             "not_for": None, "not_for_quote": None},
            {"set_type": "form_interrogatories", "for": ["ALPHA EXAMPLE CORP"], "for_quote": "FROGs to Alpha",
             "not_for": None, "not_for_quote": None},
        ],
        "general": None,
        "answer_mode": None,
    }  # fmt: skip
    assert job.v4_of(V4) is V4


@pytest.mark.parametrize(
    "quote", ["Please propound discovery to Jane Doe", "Please handle the Doe matter", "to every defendant"]
)
def test_a_v3_scope_quote_naming_no_set_is_a_general_ask_never_a_claim_per_set(quote: str) -> None:
    """FALSIFIER (Builder B): a v3 read of "Please propound discovery to Jane Doe" became three "for all" claims
    quoting words that name no set, so the decision asked the firm instead of giving the usual sets."""
    v3 = {k: v for k, v in V4.items() if k not in order.READ_KEYS}
    v3["scope"] = {
        **GOOD["scope"],
        "quote": quote,
        "set_types": ["special_interrogatories", "requests_for_admission", "requests_for_production"],
    }
    assert order.read_of(job._answer(v3, "v3")) == {
        "sets": [], "general": {"for": "all", "quote": quote}, "answer_mode": None,
    }  # fmt: skip
    # The form, mentioned in its own quote, is kept beside the general ask; a form quote naming no set is not.
    with_form = {**v3, "scope": {**v3["scope"], "set_types": [*v3["scope"]["set_types"], "form_interrogatories"]},
                 "form_interrogatories": {"for": "all", "for_quote": "form rogs too", "not_for": None,
                                          "not_for_quote": None}}  # fmt: skip
    read = order.read_of(job._answer(with_form, "v3"))
    assert read is not None and read["general"] == {"for": "all", "quote": quote}
    assert read["sets"] == [{"set_type": "form_interrogatories", "for": "all", "for_quote": "form rogs too",
                             "not_for": None, "not_for_quote": None}]  # fmt: skip
    unnamed = {**with_form, "form_interrogatories": {**with_form["form_interrogatories"], "for_quote": "too"}}
    assert order.read_of(job._answer(unnamed, "v3"))["sets"] == []  # type: ignore[index]


# -- design D (a): a scanned page read by machine, before anything is kept (page_read.py) ------------------------


class _KeepCtx:
    """The runner as ``_opened`` sees it: a doorway serving file texts, and keep."""

    def __init__(self, files: dict[str, Path]) -> None:
        self.files, self.kept_files = files, {}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        assert target == "file_text"
        return {"path": str(self.files[query["file"]]), "no_layer": [1]}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        self.kept_files[name] = data
        return {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def test_a_page_read_by_machine_is_in_the_text_kept_and_pinned_and_its_party_asks_for_its_spelling(
    tmp_path, monkeypatch
):
    """FALSIFIER: read the scan after the texts are kept and the read sees a blank caption while the order pins
    a sha256 of text it never had. A party read only from that page, matching no record, gets the note."""
    scan = tmp_path / "scan.txt"
    scan.write_text("\f2. Defendant ROE EXAMPLE HAULING, INC. owned the truck.")  # page 1 blank: a scan
    reading = "PAT EXAMPLE, Plaintiff, v. ROE EXAMPLE HAULING, INC., Defendant."

    def fake_read(ctx: Any, matter: str, opened: Any, classes: dict[str, str]) -> Any:
        page_read._merge(opened, "c", 1, reading)  # what the paid run's reading does to the page
        return page_read.PageReads(read={"c": [1]}, cost_micros=50_000)

    monkeypatch.setattr(page_read, "read", fake_read)
    ctx = _KeepCtx({"c": scan})
    chose = papers.chosen([{"id": "c", "name": "Complaint.pdf"}], [])
    texts, _reads = job._opened(ctx, "m-1", chose, [], [{"id": "c", "name": "Complaint.pdf"}])  # type: ignore[arg-type]
    assert reading in ctx.kept_files["file-1.txt"].decode()  # the read is given the reading
    assert texts["sha256"]["c"] == hashlib.sha256("\f".join(texts["pages"]["c"]).encode()).hexdigest()
    summary = {"machine_pages": 1, "unread_pages": 0, "cost_micros": 50_000, "skipped": None}
    assert {k: texts["counts"][k] for k in summary} == summary
    made = {"parties": [{"name_as_printed": "ROE EXAMPLE HAULING, INC.", "source": {"file_id": "c", "page": 1}},
                        {"name_as_printed": "ALPHA EXAMPLE CORP", "source": {"file_id": "c", "page": 2}}]}  # fmt: skip
    job._machine_read(made, texts["pages_read"], [])
    assert [p["source"]["machine"] for p in made["parties"]] == [True, False]
    assert made["notes"] == ["ROE EXAMPLE HAULING, INC.: name read from a scanned page; confirm the spelling."]
    # A machine-read name that matches a party record needs no note.
    known = {"parties": [{"name_as_printed": "ROE EXAMPLE HAULING, INC.", "source": {"file_id": "c", "page": 1}}]}
    job._machine_read(known, texts["pages_read"], ["Roe Example Hauling Inc"])
    assert known["parties"][0]["source"]["machine"] is True and "notes" not in known
