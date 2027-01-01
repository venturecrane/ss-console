"""The chronology-package seam (routine 11, ss#2614): the three agent tools are
function-shaped and speak the broker's medchron_* verbs; the runtime-read
kind projects the ledger and fails safe; the action-class rows exist."""

from __future__ import annotations

import json
import os
import socket
import threading

import pytest

from shared import capabilities, inbound, runtime_read
from shared.action_classes import ActionClass, classify_tool
from shared.tasks_client import SOCKET_ENV, TasksBrokerClient, TasksBrokerError
from tests.conftest import FakePluginContext, load_plugin, offered, sent, write_seat_yaml


class _FakeBroker:
    """A one-request-per-connection broker that records what it was asked and
    answers from a table, the way the real one does."""

    def __init__(self, sock_path: str) -> None:
        self.requests: list[dict] = []
        self.answers: dict[str, dict] = {
            "medchron_task_submit": {
                "ok": True,
                "accepted": True,
                "task_id": "01J",
                "state": "submitted",
                "allowance_remaining_documents": 40,
            },
            "medchron_task_status": {
                "ok": True,
                "job": {"id": "01J", "state": "running", "pages": 12},
                "matter": {
                    "matter_number": "2026-PI-9001",
                    "covered_document_ids": ["a", "b"],
                    "uncovered_document_ids": ["c"],
                },
            },
            "medchron_update_files": {
                "ok": True,
                "coverage_record": True,
                "coverage_complete": True,
                "new_document_ids": ["d-4", "d-3"],
                "count": 2,
                "previously_uncovered": ["d-3"],
            },
            "medchron_allowance": {
                "ok": True,
                "month": "2026-08",
                "allowance": 100,
                "used": 60,
                "remaining": 40,
                "authored": True,
            },
            "medchron_task_list": {
                "ok": True,
                "jobs": [
                    {
                        "id": "B",
                        "created_at": "2",
                        "updated_at": "2",
                        "state": "delivered",
                        "matter_number": "2",
                        "documents": 9,
                        "pages": 90,
                        "cents": 900,
                        "reason": None,
                        "folder_id": "f",
                        "secret": "no",
                    },
                    {
                        "id": "A",
                        "created_at": "1",
                        "updated_at": "1",
                        "state": "held",
                        "matter_number": "1",
                        "documents": 0,
                        "pages": 0,
                        "cents": 0,
                        "reason": "seat paused",
                        "folder_id": None,
                    },
                ],
                "credits": [
                    {
                        "id": "C1",
                        "created_at": "3",
                        "applies_at": "2",
                        "pages": 856,
                        "task_id": "B",
                        "by_name": "a name",
                        "why": "free text",
                    }
                ],
            },
        }
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(sock_path)
        self._srv.listen(4)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            with conn:
                raw = conn.makefile("rb").readline()
                req = json.loads(raw)
                self.requests.append(req)
                ans = self.answers.get(
                    req.get("action"), {"ok": False, "error": "ValueError", "message": "nope"}
                )
                conn.sendall(json.dumps(ans).encode() + b"\n")

    def close(self) -> None:
        self._srv.close()


@pytest.fixture
def broker(monkeypatch):
    # A short path: AF_UNIX caps sun_path at ~104 bytes and pytest's tmp_path
    # is longer than that on macOS.
    import tempfile

    sock = os.path.join(tempfile.mkdtemp(prefix="mc-", dir="/tmp"), "s")
    b = _FakeBroker(sock)
    monkeypatch.setenv(SOCKET_ENV, sock)
    yield b
    b.close()


@pytest.fixture(autouse=True)
def _seat_authors_every_work_kind(authors_everything):
    """These tests exercise every kind's tools, so the seat authors every kind of work
    (ADR 0100). What a seat that authors fewer kinds of work gets is pinned below."""
    return authors_everything


ORIGIN = inbound.InboundOrigin(
    sender_address="admin@firm.example",
    message_id="g-1",
    inbox_id="op@x",
    internet_message_id="<a@b>",
)


@pytest.fixture(autouse=True)
def _an_email_opened_the_turn(monkeypatch):
    bound = inbound.SESSION_INBOUND_ORIGIN
    monkeypatch.setattr(bound, "bound_this_turn", lambda _sid: ORIGIN)
    monkeypatch.setattr(load_plugin("hermes-smd-tasks").demand, "_turn_session", lambda _s: "s")


def _tools() -> dict:
    ctx = FakePluginContext()
    load_plugin("hermes-smd-tasks").register(ctx)
    return ctx.tools


def test_the_three_tools_register_function_shaped_and_require_the_socket():
    tools = _tools()
    assert set(tools) == offered(
        {
            "medchron_task_submit",
            "medchron_task_status",
            "medchron_allowance",
            # An update's new documents, computed by the broker (2026-11-19).
            "medchron_update_files",
            # The demand task's three ride the same plugin (demand.py).
            "demand_task_submit",
            "demand_task_status",
            "demand_allowance",
            # The drafting task's four (drafting.py).
            "drafting_task_submit",
            "drafting_task_add_to_request",
            "drafting_task_status",
            "drafting_allowance",
            # "Set up our ...", the drafting kind's second kind of task (library_setup.py).
            "library_setup_submit",
            "library_setup_choose",
            # The litigation status task's two (litigation.py).
            "litigation_task_submit",
            "litigation_task_status",
            # Moving a colleague's cases: the ask, and the act a yes runs (staff_reassign.py).
            "staff_reassign",
            "staff_reassign_move",
            # The negotiation watch's one (negotiation.py): scheduled only, no submit.
            "negotiation_task_status",
            # A matter-records request's one (records.py): it queues; the review sweeper sends.
            "records_task_submit",
        }
    )
    for name, t in tools.items():
        assert t["requires_env"] == ["SMD_WORKSPACE_BROKER_SOCKET"], name
        assert t["schema"]["parameters"]["type"] == "object", name
    submit = tools["medchron_task_submit"]["schema"]["parameters"]
    assert set(submit["required"]) == {
        "matter_id",
        "matter_number",
        "units",
        "incident_date",
        "incident_source",
    }


def test_submit_builds_the_envelope_and_relays_the_ticket(broker):
    tools = _tools()
    out = json.loads(
        tools["medchron_task_submit"]["handler"](
            {
                "matter_id": "m-1",
                "matter_number": "2026-PI-102",
                "units": [
                    {"client_name": "Alpha Example", "surname": "Example", "dob": "01/02/1980"}
                ],
                "incident_date": "2026-01-15",
                "incident_source": "administrator_request",
            }
        )
    )
    assert (
        out["accepted"] and out["task_id"] == "01J" and out["allowance_remaining_documents"] == 40
    )
    req = sent(broker.requests, "medchron_task_submit")
    env = req["envelope"]
    assert env["matter"] == {"id": "m-1", "number": "2026-PI-102", "title": ""}
    assert env["incident"] == {"date": "2026-01-15", "source": "administrator_request"}
    assert (env["requested_by"], env["request_ref"]) == (ORIGIN.sender_address, "<a@b>")
    assert "injuries" not in env


def test_submit_passes_an_update_into_the_delivered_chronology(broker):
    """ss-console 2026-10-13: the runner files an update INTO the delivered
    chronology; the tool must carry the update block or the agent can only
    ever submit a standalone package beside it."""
    tools = _tools()
    params = tools["medchron_task_submit"]["schema"]["parameters"]
    assert params["properties"]["update"]["properties"]["into"]["enum"] == ["delivered_chronology"]
    tools["medchron_task_submit"]["handler"](
        {
            "matter_id": "m-1",
            "matter_number": "2026-PI-102",
            "units": [{"client_name": "Alpha Example", "surname": "Example", "dob": "01/02/1980"}],
            "incident_date": "2026-01-15",
            "incident_source": "administrator_request",
            "selection": {"include_file_ids": ["d-1"]},
            "update": {"into": "delivered_chronology", "chronology_file_id": "doc-9"},
        }
    )
    env = sent(broker.requests, "medchron_task_submit")["envelope"]
    assert env["update"] == {"into": "delivered_chronology", "chronology_file_id": "doc-9"}
    assert env["selection"] == {"include_file_ids": ["d-1"]}
    tools["medchron_task_submit"]["handler"](
        {
            "matter_id": "m-1",
            "matter_number": "2026-PI-102",
            "units": [{"client_name": "Alpha Example", "surname": "Example", "dob": "01/02/1980"}],
            "incident_date": "2026-01-15",
            "incident_source": "administrator_request",
        }
    )
    assert "update" not in sent(broker.requests, "medchron_task_submit")["envelope"]


def test_submit_relays_a_refusal_as_prose(broker):
    broker.answers["medchron_task_submit"] = {
        "ok": True,
        "accepted": False,
        "reason": "the monthly allowance is spent",
    }
    out = json.loads(
        _tools()["medchron_task_submit"]["handler"](
            {
                "matter_id": "m",
                "matter_number": "n",
                "units": [],
                "incident_date": "2026-01-01",
                "incident_source": "matter_layout",
            }
        )
    )
    assert out == {"accepted": False, "reason": "the monthly allowance is spent"}


def test_status_and_allowance_are_thin(broker):
    tools = _tools()
    assert (
        json.loads(tools["medchron_task_status"]["handler"]({"task_id": "01J"}))["job"]["state"]
        == "running"
    )
    assert sent(broker.requests, "medchron_task_status") == {
        "action": "medchron_task_status",
        "task_id": "01J",
    }
    assert json.loads(tools["medchron_allowance"]["handler"]({}))["remaining"] == 40


def test_a_failed_task_status_is_a_shortfall_for_smd(broker):
    """A failed chronology task raises SMD's shortfall alert through the audit
    plugin's shortfall shape, as the four sibling kinds of work do. FALSIFIER: return
    the bare task and the failure is recorded as an ordinary ok read."""
    broker.answers["medchron_task_status"] = {"ok": True, "job": {"id": "01J", "state": "failed"}}
    result = _tools()["medchron_task_status"]["handler"]({"task_id": "01J"})
    out = json.loads(result)
    assert out["job"] == {"id": "01J", "state": "failed"}
    assert out["status"] == "refused" and out["reason"] == "medchron_job_failed"
    emit = load_plugin("hermes-smd-audit").emit
    assert emit._outcome_from_result(result) == ("shortfall", "medchron_job_failed")


def test_a_running_task_status_is_an_ordinary_read(broker):
    result = _tools()["medchron_task_status"]["handler"]({"task_id": "01J"})
    assert "status" not in json.loads(result)
    emit = load_plugin("hermes-smd-audit").emit
    assert emit._outcome_from_result(result)[0] == "ok"


def test_status_by_matter_asks_for_the_matter_and_never_smuggles_a_task_id(broker):
    """The UPDATE path: a matter id in, that matter's cumulative coverage out.

    The two request assertions are the point. `matter_id` must appear ONLY when
    it was supplied, because a key added unconditionally would change the wire
    shape of every existing status call (the assertion above pins it), and
    `job_id` must be absent, because the broker refuses both at once and a
    smuggled empty string would make every matter lookup fail as a bad task id.
    """
    tools = _tools()
    out = json.loads(
        tools["medchron_task_status"]["handler"](
            {"matter_id": "00268f88-f469-4f24-8d50-92fd4e732f4e"}
        )
    )
    assert out["matter"]["covered_document_ids"] == ["a", "b"]
    assert sent(broker.requests, "medchron_task_status") == {
        "action": "medchron_task_status",
        "matter_id": "00268f88-f469-4f24-8d50-92fd4e732f4e",
    }

    # Neither argument: the payload carries neither key, so the recent-list
    # call is byte-identical to what it was before the matter path existed.
    json.loads(tools["medchron_task_status"]["handler"]({}))
    assert sent(broker.requests, "medchron_task_status") == {"action": "medchron_task_status"}


def test_client_raises_on_a_broker_refusal_or_no_socket(broker, monkeypatch):
    with pytest.raises(TasksBrokerError):
        TasksBrokerClient()._request({"action": "medchron_task_record"})
    monkeypatch.delenv(SOCKET_ENV)
    with pytest.raises(TasksBrokerError):
        TasksBrokerClient()


# -- runtime-read kind ---------------------------------------------------------


def test_medchron_tasks_kind_is_supported_and_real():
    assert "medchron_jobs" in runtime_read.SUPPORTED_KINDS
    assert "medchron_jobs" in runtime_read._REAL_KINDS


def test_medchron_tasks_runtime_read_projects_rows(broker):
    result = runtime_read.read_runtime("medchron_jobs", db_path=None)
    assert [e["id"] for e in result["entries"]] == ["B", "A"] and result["cursor"] is None
    first = result["entries"][0]
    assert set(first) == set(runtime_read._MEDCHRON_TASKS_COLUMNS) and "secret" not in first
    # 2026-09-16: the console groups attempts of one chronology by the broker's
    # work key. Dropping the column would silently return the console to
    # counting every launch as its own debit.
    assert "work_digest" in runtime_read._MEDCHRON_TASKS_COLUMNS
    # A redo's pages are left out of the firm's use by this column.
    assert "redo_of" in runtime_read._MEDCHRON_TASKS_COLUMNS
    # A delivery recorded to debit its pages at any cents: without it the console would leave a
    # subscription chronology's pages out of the firm's use.
    assert "pages_debit" in runtime_read._MEDCHRON_TASKS_COLUMNS
    sent(broker.requests, "medchron_task_list")


def test_medchron_tasks_runtime_read_fails_safe_when_broker_unreachable(monkeypatch):
    monkeypatch.delenv(SOCKET_ENV, raising=False)
    assert runtime_read.read_runtime("medchron_jobs", db_path=None) == {
        "entries": [],
        "cursor": None,
        "credits": [],
    }


def test_medchron_tasks_runtime_read_carries_credits_without_name_or_reason(broker):
    """2026-10-29: SMD's page credits ride the same payload so the console
    subtracts what the seat subtracts. The author's name and the free-text
    reason never cross the management seam."""
    result = runtime_read.read_runtime("medchron_jobs", db_path=None)
    assert result["credits"] == [
        {"id": "C1", "created_at": "3", "applies_at": "2", "pages": 856, "task_id": "B"}
    ]


def test_credit_columns_are_byte_pinned_to_the_broker():
    import pathlib
    import re

    src = (
        pathlib.Path(__file__).resolve().parents[2] / "workspace_broker" / "medchron_credits.py"
    ).read_text()
    m = re.search(r"^CREDIT_PROJECTION = (\(.*?\))$", src, re.M)
    assert m is not None
    import ast

    assert tuple(ast.literal_eval(m.group(1))) == runtime_read._MEDCHRON_CREDIT_COLUMNS


# -- action classes ------------------------------------------------------------


def test_submit_carries_the_two_documents_a_birth_date_was_read_from(broker):
    _tools()["medchron_task_submit"]["handler"](
        {
            "matter_id": "m-1",
            "matter_number": "2026-PI-102",
            "units": [{"client_name": "Alpha Example", "surname": "Example", "dob": "01/02/1980"}],
            "incident_date": "2026-01-15",
            "incident_source": "administrator_request",
            "dob_sources": ["doc-11", "doc-12"],
        }
    )
    assert sent(broker.requests, "medchron_task_submit")["envelope"]["dob_sources"] == [
        "doc-11",
        "doc-12",
    ]


def test_update_files_sends_the_listing_and_relays_the_broker_computed_set(broker):
    out = json.loads(
        _tools()["medchron_update_files"]["handler"](
            {
                "matter_id": "m-1",
                "client_name": "Alpha Example",
                "listing_ids": ["d-4", " ", "d-1", "d-3"],
            }
        )
    )
    assert sent(broker.requests, "medchron_update_files") == {
        "action": "medchron_update_files",
        "matter_id": "m-1",
        "client_name": "Alpha Example",
        "listing_ids": ["d-4", "d-1", "d-3"],
    }
    assert out == {
        "coverage_record": True,
        "coverage_complete": True,
        "coverage_note": None,
        "new_document_ids": ["d-4", "d-3"],
        "count": 2,
        "previously_uncovered": ["d-3"],
    }


def test_a_refused_submit_relays_which_client_matched_and_which_did_not(broker):
    """A two-client request with one client in flight: the model sees which
    client matched which task and which client to submit alone."""
    cover = [
        {"client_name": "Alpha Example", "task_id": "01J", "job_state": "running"},
        {"client_name": "Beta Sample", "task_id": None, "job_state": None},
    ]
    broker.answers["medchron_task_submit"] = {
        "ok": True,
        "accepted": False,
        "reason": "a chronology on this matter is already in flight",
        "clients": cover,
        "uncovered_clients": ["Beta Sample"],
    }
    out = json.loads(
        _tools()["medchron_task_submit"]["handler"](
            {
                "matter_id": "m-1",
                "matter_number": "2026-PI-102",
                "units": [
                    {"client_name": "Alpha Example", "surname": "Example", "dob": "01/02/1980"}
                ],
                "incident_date": "2026-01-15",
                "incident_source": "administrator_request",
            }
        )
    )
    assert out["accepted"] is False and out["clients"] == cover
    assert out["uncovered_clients"] == ["Beta Sample"] and "task_id" not in out


def test_the_tools_are_classified():
    assert classify_tool("medchron_task_submit").action_class is ActionClass.INTERNAL_WRITE
    assert classify_tool("medchron_task_status").action_class is ActionClass.READ
    assert classify_tool("medchron_allowance").action_class is ActionClass.READ
    assert classify_tool("medchron_update_files").action_class is ActionClass.READ
    assert not classify_tool("medchron_task_submit").unmapped


def test_env_is_only_the_broker_socket():
    src = open(
        os.path.join(os.path.dirname(__file__), "..", "plugins", "hermes-smd-tasks", "__init__.py")
    ).read()
    assert "os.environ" not in src


# -- what the model is told about these tools ----------------------------------


def _descriptions() -> dict[str, str]:
    plugin = load_plugin("hermes-smd-tasks")
    return {name: spec[0] for name, spec in plugin.TOOLS.items()}


def test_the_descriptions_speak_pages_and_the_cycle():
    """The description is the ONE surface always in front of the model. On the
    mail channel the skill body is not loaded until ``read_file`` runs, so until
    then this text is all the model knows about the tool -- and for two days it
    said "monthly document allowance" while the skill body said "pages, in the
    cycle". The unit moved to pages 2026-09-08 (ss-console#2723) and the window
    moved to the billing cycle 2026-09-11 (ss-console#2747); ss-console's
    medchron-skill-allowance-unit.test.ts guards the SKILL BODY against exactly
    this wording and cannot reach here.
    """
    for name, text in _descriptions().items():
        low = text.lower()
        assert "document allowance" not in low, f"{name} still describes a document allowance"
        assert "monthly" not in low, f"{name} still calls the window monthly"
        assert "this month" not in low, f"{name} still calls the window a month"
    assert "page allowance" in _descriptions()["medchron_allowance"].lower()
    assert "billing cycle" in _descriptions()["medchron_allowance"].lower()


def test_the_submit_description_carries_the_ask_and_the_reservation():
    """On the mail channel this text is the trigger phrasing and the guard rail,
    because the skill body arrives only if the model already decided to fetch
    it. Both the recognized ask and the two refusals the broker will actually
    perform belong where the model always sees them."""
    text = _descriptions()["medchron_task_submit"].lower()
    assert "build the chronology" in text
    assert "named administrator" in text
    assert "who asked is taken from the email itself" in text
    assert "medchron_allowance" in text


# ---------------------------------------------------------------------------
# ADR 0100: a seat registers only the tools of the kinds of work it authors
# ---------------------------------------------------------------------------


def _tools_for_seat(monkeypatch, tmp_path, **seat) -> dict:
    path = write_seat_yaml(tmp_path / "customer.yaml", **seat)
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    return _tools()


def test_every_tool_has_exactly_one_work_kind_owner_and_every_work_kind_is_a_task_work_kind():
    """FALSIFIER: merge a new module's TOOLS into register() without adding it to
    WORK_KIND_TOOLS and that tool has no owner, so no seat can author it."""
    plugin = load_plugin("hermes-smd-tasks")
    assert set(plugin.WORK_KIND_TOOLS) == set(capabilities.WORK_KINDS)
    owners: dict[str, list[str]] = {}
    for work_kind, tools in plugin.WORK_KIND_TOOLS.items():
        for name in tools:
            owners.setdefault(name, []).append(work_kind)
    every = {
        **plugin.TOOLS,
        **plugin.demand.TOOLS,
        **plugin.drafting.TOOLS,
        **plugin.drafting_usage.TOOLS,
        **plugin.library_setup.TOOLS,
        **plugin.litigation.TOOLS,
        **plugin.negotiation.TOOLS,
        **plugin.records.TOOLS,
        **plugin.staff_reassign.TOOLS,
    }
    assert set(owners) == set(every), "a tool with no lane owner"
    assert all(len(v) == 1 for v in owners.values()), {
        k: v for k, v in owners.items() if len(v) > 1
    }


def test_a_seat_registers_only_its_authored_work_kinds_tools(monkeypatch, tmp_path):
    tools = _tools_for_seat(monkeypatch, tmp_path, work_kinds=["negotiation", "litigation"])
    assert set(tools) == offered(
        {
            "negotiation_task_status",
            "litigation_task_submit",
            "litigation_task_status",
            "staff_reassign",
            "staff_reassign_move",
        }
    )


def test_a_seat_with_no_work_kind_registers_no_work_kind_tool(monkeypatch, tmp_path):
    assert _tools_for_seat(monkeypatch, tmp_path, skills=["inbox-triage"]) == {}


def test_an_unreadable_config_registers_no_work_kind_tool(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "absent.yaml"))
    assert _tools() == {}


@pytest.mark.parametrize(
    ("tool", "action"),
    [
        ("medchron_allowance", "medchron_allowance"),
        # Unseen variations: the demand and drafting reads share the one helper.
        ("demand_allowance", "demand_allowance"),
        ("drafting_allowance", "drafting_allowance"),
    ],
)
@pytest.mark.parametrize("overage", ["proceed", None])
def test_every_allowance_read_says_when_the_seat_proceeds_past_it(broker, tool, action, overage):
    """2026-12-13: medchron_allowance dropped the broker's ``overage``, so a
    remainder of 0 on a seat that proceeds read as a stop only SMD could lift,
    and an attorney's chronology ask became an operations request. Every
    allowance read now carries it, and says plainly to submit the task."""
    broker.answers[action] = {
        "ok": True,
        "allowance": 5,
        "used": 5,
        "remaining": 0,
        "authored": True,
        "overage": overage,
    }
    out = json.loads(_tools()[tool]["handler"]({}))
    assert out["remaining"] == 0
    assert out["overage"] == overage
    if overage:
        assert (
            "submit the task" in out["past_allowance"]
            and "never an operations request" in out["past_allowance"]
        )
    else:
        assert "past_allowance" not in out


def test_the_submit_text_says_a_spent_allowance_is_never_a_reason_not_to_submit():
    low = _descriptions()["medchron_task_submit"].lower()
    assert "never a reason not to submit" in low and "never an operations request" in low


@pytest.mark.parametrize("on", [True, False])
def test_the_registered_submits_say_the_workspace_takes_them_only_on_a_switched_seat(
    monkeypatch, tmp_path, on
):
    """As registered (not as each module builds them): on a seat that hands requests to its workspace the demand
    and drafting submits carry the workspace sentence, which the routing page reads to skip their skills; on any
    other seat both are registered exactly as their modules author them."""
    plugin = load_plugin("hermes-smd-tasks")
    body = "schema: 1\nlanes: {}\nrevoked: []\n" + ("handed_reasons:\n  - request\n" if on else "")
    (tmp_path / "kind-proofs.yaml").write_text(body, encoding="utf-8")
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(tmp_path))
    tools = _tools()
    for name, authored in (
        ("demand_task_submit", plugin.demand.TOOLS["demand_task_submit"][0]),
        ("drafting_task_submit", plugin.drafting.TOOLS["drafting_task_submit"][0]),
    ):
        description = tools[name]["description"]
        if on:
            assert description.endswith(plugin.demand.HANDED_NOTE), name
        else:
            assert description == authored, name
    # The records submit has no other route: it says the same on every seat, in its own words.
    assert "goes to the firm's own workspace" in tools["records_task_submit"]["description"]
