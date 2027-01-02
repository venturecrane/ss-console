"""An administrator asks to move a colleague's cases, reads the list, and answers (2026-12-28), end to end at $0.

The real broker, the real runner and the real kind report; only the firm's Smokeball (``reassign_testkit.Vendor``) and
its mailbox are stood in for. ``Firm.ask`` passes what the agent passes: the values it read, each with the person's own
words. Every name, number, id and address here is invented."""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from core.knowledge_base import pending_rule_store
from workspace_broker import act_staff_move, litigation_asks
from workspace_broker.establishment import EstablishmentStore, EstablishmentValidationError
from workspace_broker.msgraph_ops import MsGraphOps
from workspace_broker.tests import test_litigation_verbs as lv
from workspace_broker.tests import test_reply_binding as rb
from test_litigation_workspace import seat  # noqa: F401 - pytest finds the imported fixture by name

from reassign_testkit import (
    CASE,
    CHR,
    DANA,
    ED1,
    ED2,
    OTHER,
    PAT,
    STAFF,
    WEN,
    assignees,
    assisting,
    eid,
    event,
    task_run,
    mid,
    tid,
)
from test_litigation_reassign_list import Book
from tasks.proof import watch

ADMIN, SECOND, STRANGER = lv.ADMIN, "second@firm.example", "clerk@firm.example"
SETTINGS = """          folder_name: 'Litigation Status'
          staff_reassignment: 'enabled'
"""
SEAT = """
business_hours: {timezone: America/Phoenix}
connectors:
  Email: {adapter: msgraph, enabled: true, msgraph_auth: {mailbox: operator@firm.example}}
"""
WHERE = {1: ("2291", "Alba v. Acme", "Rosa Alba"), 2: ("2305", "Lopez v. Beta", "Maria Lopez"),
         3: ("935993", "Injury", "Ann Lee"), 4: ("941740", "Injury", "Bo Lee")}  # fmt: skip


def world() -> dict[str, Any]:
    """Pat Doe's four cases (two in litigation), a task on each, and three events."""
    renamed = {PAT: ("Pat", "Doe"), DANA: ("Dana", "Roe")}
    staff = [{**p, **(dict(zip(("firstName", "lastName"), renamed[p["id"]])) if p["id"] in renamed else {})}
             for p in STAFF]  # fmt: skip
    matters, contacts, tasks = {}, {}, {}
    for n, (number, title, client) in WHERE.items():
        first, last = client.split()
        contacts[f"c{n}"] = {"id": f"c{n}", "person": {"firstName": first, "lastName": last}}
        matters[mid(n)] = (
            {"id": mid(n), "number": number, "title": title, "clientIds": [f"c{n}"],
             "personResponsibleStaffId": ED1, "personAssistingStaffId": PAT},
            {CASE: f"CV-{n}"} if n > 2 else {}, [],
        )  # fmt: skip
        tasks[tid(n)] = {"id": tid(n), "matter": {"id": mid(n)}, "subject": "call", "assignees": [{"id": PAT}]}
    events = {eid(1): event(1, mid(1), [PAT]), eid(2): event(2, mid(2), [PAT]), eid(3): event(3, None, [PAT])}
    return {"staff": staff, "matters": matters, "contacts": contacts, "tasks": tasks, "events": events}


class Firm:
    def __init__(self, seat: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.broker, self.work_kind, self.db = seat
        self.dir, self.n = tmp_path, 0
        w = world()
        self.vendor = Book(w, staff=w["staff"])
        yaml_path = tmp_path / "customer.yaml"
        text = lv._yaml().replace("          folder_name: 'Litigation Status'\n", SETTINGS)
        text = text.replace(
            "  - slug: operator\n", "  - slug: operator\n    entitlements: {exposure: {commitment: confirm}}\n"
        )
        yaml_path.write_text(text.replace("scope:\n", "scope:\n  inbound_allow_from: ['@firm.example']\n") + SEAT)
        for child in ("staging", "runs", "results"):
            (tmp_path / "spool" / child).mkdir(parents=True)
        self.broker.customer_slug, self.broker.customer_path = "firm", yaml_path
        self.broker.audit_db_path = self.db
        self.broker.establishment = EstablishmentStore(tmp_path / "spool", self.broker.ledger, pending_db_path=self.db)
        self.broker.establishment.customer_path = yaml_path
        self.pages: list[str] = []
        monkeypatch.setattr(watch, "alert", lambda _d, _j, code, _m, **_k: self.pages.append(code))
        self.box = rb.FakeMailbox()

    def mail(self, sender: str) -> str:
        """The next email in the seat's Inbox; its id."""
        self.n += 1
        ref = f"<mail-{self.n}@firm.example>"
        self.box = rb.FakeMailbox(internetMessageId=ref, **{"from": {"emailAddress": {"address": sender}}})
        cred = self.dir / "graph.json"
        cred.write_text(json.dumps({"tenant_id": "t", "client_id": "c", "client_secret": "x"}))
        self.broker.msgraph = MsGraphOps(cred, self.broker.customer_path, read_credential_path=cred, opener=self.box,
                                         sleep=lambda _s: None)  # fmt: skip
        return ref

    def call(self, action: str, **req: Any) -> dict[str, Any]:
        return self.broker.handle({"action": action, **req}, peer_pid=lv.GATEWAY_PID, peer_uid=lv.AGENT_UID)

    def ask(self, text: str, asked: dict[str, Any], sender: str = ADMIN) -> dict[str, Any]:
        ref = self.mail(sender)
        return self.call("staff_reassign_submit", requester=sender, message_ref=ref, request_text=text,
                         asked={"when": "now", **asked})  # fmt: skip

    def run(self, task: str) -> dict[str, Any]:
        """The queued task as the daemon runs it, and its verdict through the kind's own report."""
        jd = self.work_kind.task_dir(task)
        jd.mkdir(parents=True, exist_ok=True)
        (self.work_kind.queue_dir / f"{task}.json").replace(jd / "envelope.json")
        self.work_kind._write_task(task)
        self.broker.handle(
            {"action": "litigation_task_record", "task_id": task, "state": "running", "fields": {}},
            peer_pid=1,
            peer_uid=0,
        )
        out = json.loads(task_run(jd, Path(self.work_kind.inputs_dir), self.vendor).run().to_json())
        (jd / "verdict.json").write_text(json.dumps(out))
        self.work_kind._report(task, 0, json.dumps(out))
        return out

    def list_for(self, text: str, asked: dict[str, Any], sender: str = ADMIN) -> str:
        """Ask, run the first task, and read the email that came back."""
        got = self.ask(text, asked, sender)
        assert got["accepted"] is True, got
        self.run(got["task_id"])
        self.first = got["task_id"]
        return self.said()

    def said(self) -> str:
        body = self.box.bodies[-1]["message"]["body"]["content"]
        return html.unescape(re.sub(r"<[^>]+>", "", body.replace("<br>", "\n").replace("</p>", "\n\n"))).strip()

    def yes(self, email: str, sender: str = ADMIN) -> dict[str, Any]:
        """The yes to that email, as the seat does an agreed act: the claim, the tool, how it ended. A refused claim
        blocks the call (``agreed_act.start``)."""
        try:
            run = self.claim(email, sender)
        except EstablishmentValidationError as exc:
            return {"accepted": False, "reason": str(exc)}
        out = self.go(email, sender)
        self.commit(email, run, "done" if out["accepted"] else "not_done")
        return out

    def held(self, email: str) -> dict[str, Any]:
        return self.broker.establishment.pending.get(tag(email))

    def claim(self, email: str, sender: str = ADMIN) -> str:
        """The broker's id for the run it gave this act out to."""
        return self.call("act_claim", proposal_id=tag(email), tool=act_staff_move.MOVE_TOOL, confirmed_by=sender,
                         payload=self.held(email)["payload"], confirmed_message_id="seat-id")["run_id"]  # fmt: skip

    def go(self, email: str, sender: str = ADMIN) -> dict[str, Any]:
        """The tool's own call."""
        return self.call("staff_reassign_go", requester=sender, message_ref=self.mail(sender),
                         request_text="Yes, go ahead.", list=self.held(email)["payload"]["list"])  # fmt: skip

    def commit(self, email: str, run: str, result: str) -> str:
        """How the seat said the call ended; what the broker recorded."""
        return self.call("act_commit", proposal_id=tag(email), run_id=run, result=result, outcome={})["result"]

    def no(self, email: str) -> dict[str, Any]:
        return self.call("act_decline", proposal_id=tag(email), declined_by=ADMIN, source_ref=self.mail(ADMIN))

    def task(self, task: str) -> dict[str, Any]:
        return self.broker.litigation._db.read(task)


def tag(email: str) -> str:
    return re.search(r"\[act ([0-9a-f]{8})\]", email)[1]


def who(name: str, words: str) -> list[dict[str, str]]:
    return [{"name": name, "words": words}]


def case(name: str, words: str) -> list[dict[str, str]]:
    return [{"case": name, "words": words}]


@pytest.fixture
def firm(seat, tmp_path, monkeypatch) -> Firm:
    return Firm(seat, tmp_path, monkeypatch)


MOVE_ALL = "Move all of Pat Doe's cases to Dana Roe."
ALL = {"from": who("Pat Doe", "all of Pat Doe's cases"), "to": who("Dana Roe", "to Dana Roe")}
LOPEZ = MOVE_ALL + " Do not touch the Lopez matter"
LOPEZ_ASKED = {**ALL, "leave": case("Lopez", "Do not touch the Lopez matter")}


# ---- what the administrator reads, and what a yes moves ------------------------------------


def test_the_lopez_matter_is_left_alone_and_nothing_moves_before_a_yes(firm: Firm) -> None:
    email = firm.list_for(LOPEZ, LOPEZ_ASKED)
    assert firm.vendor.writes == [] and firm.pages == []
    until = re.search(r"open until (\d{1,2}:\d\d [AP]M on \w+, \w+ \d{1,2})\. ", email)[1]
    assert email == (
        "Here is what would move from Pat Doe to Dana Roe. Nothing has been changed yet.\n\n"
        "Cases that would move (3):\n"
        "From Pat Doe, the responsible attorney is Edward Lawyer (3): 2291, 935993, 941740\n\n"
        'Cases left alone:\n2305, because the request says "Do not touch the Lopez matter"\n\n'
        "This covers Pat Doe's open and pending cases.\n\n"
        "Their open tasks on these cases, including any added before the move: 3.\n"
        "Upcoming calendar events that would move: 1 on these cases.\n"
        "Upcoming calendar events that stay with Pat Doe: 2.\n\n"
        "If anything here should be different, tell me and I will send you a new list. This question stays open until "
        f"{until}. With no answer by then, nothing moves.\n\n"
        f"[act {tag(email)}] Move the 3 cases listed above and the 1 calendar event counted above from Pat Doe to "
        "Dana Roe. Should I go ahead?"
    )
    assert firm.task(firm.first)["state"] == "held"
    assert "wake" not in firm.work_kind._daemon_state(firm.first)  # no turn is woken to write a second email

    second = firm.yes(email)
    assert firm.task(firm.first)["close_reason"] == litigation_asks.ENDED["approved"]
    out = firm.run(second["task_id"])
    assert out["verdict"] == "delivered" and out["counts"]["cases_moved"] == 3
    assert [assisting(firm.vendor, mid(n)) for n in (1, 2, 3, 4)] == [DANA, PAT, DANA, DANA]
    assert assignees(firm.vendor, tid(2)) == [PAT] and firm.vendor.w["events"][eid(2)]["attendees"] == [{"id": PAT}]


def test_litigation_files_with_one_left_by_number(firm: Firm) -> None:
    text = "dana is taking over pat's litigation files, leave 935993 with pat"
    email = firm.list_for(text, {"from": who("pat", "pat's litigation files"), "to": who("dana", "dana is taking over"),
                                 "litigation_only": True, "litigation_only_words": "litigation files",
                                 "leave": case("935993", "leave 935993 with pat")})  # fmt: skip
    assert "(1): 941740\n\n" in email
    assert '935993, because the request says "leave 935993 with pat"' in email
    assert "litigation cases.\n\nTheir other cases, which stay where they are (2):\n2: not in litigation\n\n" in email
    firm.run(firm.yes(email)["task_id"])
    assert [assisting(firm.vendor, mid(n)) for n in (1, 2, 3, 4)] == [PAT, PAT, PAT, DANA]


def test_a_plain_request_waits_for_a_yes_too(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    assert "(4): 2291, 2305, 935993, 941740\n" in email and "left alone" not in email
    assert firm.vendor.writes == []


REYES = "Please move Dana's and Omar's litigation cases to Jo, Mr. Reyes's new paralegal. Litigation cases only."


def test_two_colleagues_and_a_phrase_that_may_mean_one_attorney(firm: Firm) -> None:
    """Code never decides whether "Mr. Reyes's new paralegal" limits the move: each reading makes a list that shows it."""
    renamed = {PAT: ("Dana", "Fox"), WEN: ("Omar", "Hale"), DANA: ("Jo", "Bell"), ED1: ("Luis", "Reyes"),
               ED2: ("Luis", "Reyes"), CHR: ("Carl", "Senior")}  # fmt: skip
    firm.vendor.staff = [{**p, **dict(zip(("firstName", "lastName"), renamed.get(p["id"], ("Olive", "Other"))))}
                         for p in firm.vendor.staff]  # fmt: skip
    rows = {mid(n): firm.vendor.w["matters"][mid(n)][0] for n in WHERE}
    rows[mid(4)]["personAssistingStaffId"] = rows[mid(2)]["personAssistingStaffId"] = WEN  # Omar's
    firm.vendor.w["matters"][mid(6)] = ({**rows[mid(3)], "id": mid(6), "number": "941888",
                                         "personResponsibleStaffId": CHR}, {CASE: "CV-6"}, [])  # fmt: skip
    asked = {"from": [*who("Dana", "Dana's and Omar's litigation cases"), *who("Omar", "Omar's litigation cases")],
             "to": who("Jo", "to Jo"), "litigation_only": True, "litigation_only_words": "Litigation cases only"}  # fmt: skip

    wide = firm.list_for(REYES, asked)
    assert (
        "Here is what would move from Dana Fox and Omar Hale to Jo Bell. Nothing has been changed yet.\n\n"
        "Cases that would move (3):\n"
        "From Dana Fox, the responsible attorney is Luis Reyes (1): 935993\n"
        "From Omar Hale, the responsible attorney is Luis Reyes (1): 941740\n"
        "From Dana Fox, the responsible attorney is Carl Senior (1): 941888\n\n"
        "This covers Dana Fox and Omar Hale's open and pending litigation cases.\n\n"
        "Their other cases, which stay where they are (2):\n2: not in litigation\n\n"
    ) in wide

    narrow = firm.list_for(REYES, {**asked, "attorneys": who("Reyes", "Mr. Reyes's new paralegal")})
    assert (
        "Cases that would move (2):\n"
        "From Dana Fox, the responsible attorney is Luis Reyes (1): 935993\n"
        "From Omar Hale, the responsible attorney is Luis Reyes (1): 941740\n\n"
        "This covers Dana Fox and Omar Hale's open and pending litigation cases where the responsible attorney is "
        "Luis Reyes.\n\n"
        "Their other cases, which stay where they are (3):\n"
        "1: the responsible attorney is Carl Senior\n2: not in litigation\n\n"
    ) in narrow
    assert firm.vendor.writes == []
    firm.run(firm.yes(narrow)["task_id"])
    now = [assisting(firm.vendor, mid(n)) for n in (1, 2, 3, 4, 6)]
    assert now == [PAT, WEN, DANA, DANA, PAT]


def test_every_event_names_those_on_another_case_and_on_none(firm: Firm) -> None:
    firm.vendor.w["matters"][mid(9)] = ({"id": mid(9), "number": "7001", "personResponsibleStaffId": ED2,
                                         "personAssistingStaffId": OTHER}, {}, [])  # fmt: skip
    firm.vendor.w["events"][eid(9)] = event(9, mid(9), [PAT, CHR])
    words = "and every calendar event of hers"
    email = firm.list_for(f"{MOVE_ALL[:-1]} {words}.", {**ALL, "all_events": True, "all_events_words": words})
    assert "2 on these cases, 1 on a case that is not in this list, 1 on no case." in email


# ---- a name that is not one case -------------------------------------------------------------


def test_a_case_to_keep_to_that_fits_two_moves_nothing_and_says_so(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL + " Just the Lee case.", {**ALL, "keep_to": case("Lee", "Just the Lee case")})
    assert email == (
        'Nothing was changed.\nThe request says "Just the Lee case": it fits more than one of Pat Doe\'s open or '
        "pending cases: 935993, 941740."
    )
    assert firm.vendor.writes == [] and firm.pages == []
    assert firm.task(firm.first)["close_reason"] == litigation_asks.ENDED["told"]


# ---- between the list and the yes ------------------------------------------------------------


def test_a_case_that_joins_pat_after_the_list_does_not_move(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    firm.vendor.w["matters"][mid(8)] = ({"id": mid(8), "number": "3000", "personResponsibleStaffId": ED1,
                                         "personAssistingStaffId": PAT}, {}, [])  # fmt: skip
    out = firm.run(firm.yes(email)["task_id"])
    assert out["counts"]["cases_moved"] == 4 and out["counts"]["cases_since"] == 1
    assert assisting(firm.vendor, mid(8)) == PAT


def test_a_row_changed_between_the_list_and_the_yes_changes_nothing_that_moves(firm: Firm) -> None:
    email = firm.list_for(LOPEZ, LOPEZ_ASKED)
    conn = firm.broker.litigation._db._connect()
    row = firm.task(firm.first)
    plan = json.loads(row["plan_json"])
    plan["cases"].append({"id": mid(2), "number": "2305"})
    spec = {**json.loads(row["reassign_json"]), "leave": []}
    conn.execute("UPDATE litigation_tasks SET plan_json=?, reassign_json=? WHERE id=?",
                 (json.dumps(plan), json.dumps(spec), firm.first))  # fmt: skip
    conn.commit()
    conn.close()
    firm.run(firm.yes(email)["task_id"])
    assert assisting(firm.vendor, mid(2)) == PAT and assisting(firm.vendor, mid(1)) == DANA


def test_a_yes_cannot_name_another_list_or_another_payload(firm: Firm) -> None:
    email = firm.list_for(LOPEZ, LOPEZ_ASKED)
    out = firm.call("staff_reassign_go", requester=ADMIN, message_ref=firm.mail(ADMIN), request_text="Yes",
                    list="0" * 32)  # fmt: skip
    assert out["accepted"] is False and "no longer open" in out["reason"]
    payload = json.loads(json.dumps(firm.broker.establishment.pending.get(tag(email))["payload"]))
    payload["reassign"]["approved"]["cases"].append(mid(2))
    with pytest.raises(EstablishmentValidationError):
        firm.call("act_claim", proposal_id=tag(email), tool=act_staff_move.MOVE_TOOL, payload=payload,
                  confirmed_by=ADMIN, confirmed_message_id="m")  # fmt: skip
    assert firm.held(email)["act_state"] is None


def test_a_yes_whose_move_was_refused_is_never_recorded_as_done(firm: Firm) -> None:
    """Whatever the seat says of the call, the broker knows whether a move was queued."""
    email = firm.list_for(LOPEZ, LOPEZ_ASKED)
    for said in ("done", "unknown"):
        assert firm.commit(email, firm.claim(email), said) == "not_done"
        assert litigation_asks.is_open(firm.held(email)) and firm.task(firm.first)["state"] == "held"
    assert firm.yes(email)["accepted"] is True


def test_a_yes_said_twice_queues_one_move(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    first = firm.yes(email)
    again = firm.call("staff_reassign_go", requester=ADMIN, message_ref=firm.mail(ADMIN), request_text="Yes",
                      list=firm.broker.establishment.pending.get(tag(email))["payload"]["list"])  # fmt: skip
    assert again["task_id"] == first["task_id"]


# ---- every answer but a yes ------------------------------------------------------------------


def test_a_no_closes_it_and_moves_nothing(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    assert firm.no(email)["ok"] is True
    row = firm.task(firm.first)
    assert row["state"] == "failed" and row["close_reason"] == litigation_asks.ENDED["declined"]
    late = firm.call("staff_reassign_go", requester=ADMIN, message_ref=firm.mail(ADMIN), request_text="Yes",
                     list=firm.broker.establishment.pending.get(tag(email))["payload"]["list"])  # fmt: skip
    assert late["accepted"] is False and firm.vendor.writes == [] and firm.pages == []


def test_no_answer_in_time_closes_it_and_moves_nothing(firm: Firm, monkeypatch: pytest.MonkeyPatch) -> None:
    firm.list_for(MOVE_ALL, ALL)
    now = litigation_asks.time.time() + 86_401
    for module in (litigation_asks, pending_rule_store):
        monkeypatch.setattr(module.time, "time", lambda: now)
    firm.call("establish_pending", sender=ADMIN, for_administrator=True)
    row = firm.task(firm.first)
    assert row["state"] == "failed" and row["close_reason"] == litigation_asks.ENDED["no_answer"]
    assert firm.vendor.writes == [] and firm.pages == []


def test_a_yes_that_changes_the_list_makes_a_new_list_with_the_change(firm: Firm) -> None:
    """ "yes, but leave 2291 with her" is not a yes to this list: the agent asks again, for the whole request as it stands."""
    email = firm.list_for(LOPEZ, LOPEZ_ASKED)
    new = firm.list_for("yes, but leave 2291 with her",
                        {**LOPEZ_ASKED, "list": tag(email),
                         "leave": [*LOPEZ_ASKED["leave"], *case("2291", "leave 2291 with her")]})  # fmt: skip
    assert firm.vendor.writes == []
    assert "(2): 935993, 941740\n" in new
    assert '2305, because the request says "Do not touch the Lopez matter"' in new
    assert '2291, because the request says "leave 2291 with her"' in new
    # The first list is over: only the new one can be said yes to.
    assert firm.yes(email)["accepted"] is False
    firm.run(firm.yes(new)["task_id"])
    assert [assisting(firm.vendor, mid(n)) for n in (1, 2, 3, 4)] == [PAT, PAT, DANA, DANA]


def test_a_second_request_for_the_same_person_replaces_the_list_that_waits(firm: Firm) -> None:
    first = firm.list_for(MOVE_ALL, ALL)
    old = firm.first
    second = firm.list_for(LOPEZ, LOPEZ_ASKED, SECOND)
    assert firm.task(old)["close_reason"] == litigation_asks.ENDED["replaced"]
    assert firm.yes(first)["accepted"] is False and firm.yes(second)["accepted"] is True


# ---- a list that cannot be shown, or did not go ----------------------------------------------


def test_a_list_too_long_to_show_whole_is_not_asked_about(firm: Firm, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(litigation_asks, "MAX_LIST_BYTES", 200)
    email = firm.list_for(MOVE_ALL, ALL)
    assert email.startswith("Nothing was changed. The list of 4 cases that would move from Pat Doe to Dana Roe is too")
    assert "[act" not in email and firm.broker.establishment.pending.open_for(ADMIN, True) == []
    assert firm.task(firm.first)["state"] == "failed"


def test_a_list_that_did_not_go_leaves_no_question_open_and_pages_smd(firm: Firm) -> None:
    got = firm.ask(MOVE_ALL, ALL)
    firm.box.post_status = 503
    firm.run(got["task_id"])
    assert firm.pages == ["task_stopped"] and firm.task(got["task_id"])["ask_id"] is None
    assert firm.broker.establishment.pending.open_for(ADMIN, True) == []
