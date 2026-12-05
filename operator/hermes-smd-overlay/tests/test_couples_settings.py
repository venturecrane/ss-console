"""A couple sets its schedule and settings by talking (ss-console #3264).

The tool (``plugins/hermes-smd-couples-settings``), the document it keeps
(``shared.couples_settings``) and the quarter-hour gate that runs the routines
(``shared.couples_gate``). Either partner changes any setting alone, and it
applies at once (Captain decision 2026-10-19). Each falsifier names the line
whose removal makes the test fail.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest

from shared import (
    couples_gate,
    couples_settings,
    couples_slots,
    cron_space,
    inbound,
    send_dispatch,
    space,
)
from shared.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT, InboundOrigin
from shared.send_dispatch import DispatchResult
from tests.conftest import load_plugin
from tests.couples_fixtures import (
    A_EMAIL,
    A_TG,
    B_TG,
    clear_turn,
    couples_yaml,
    cron_to,
    telegram_dm,
    write_seat,
)

SCHEDULED = ("couples-checkin", "gratitude-prompts", "dates-to-remember", "weekly-checkin-agenda")


def _skill(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "enabled": True,
        "initiation": {"manual": True, "scheduled": True, "webhook": False},
    }


def seat_doc(**overrides: Any) -> dict[str, Any]:
    doc = couples_yaml(**overrides)
    doc["personas"] = [{"slug": "mark", "name": "Mark", "skills": [_skill(s) for s in SCHEDULED]}]
    return doc


MAILED: list[dict[str, Any]] = []


@pytest.fixture
def seat(monkeypatch, tmp_path):
    clear_turn(monkeypatch)
    write_seat(monkeypatch, tmp_path, seat_doc())
    SESSION_INBOUND_ORIGIN._reset_for_tests()
    monkeypatch.setenv("SMD_COUPLES_SETTINGS_PATH", str(tmp_path / "state" / "settings.json"))
    MAILED.clear()

    def sender(**kw: Any) -> DispatchResult:
        MAILED.append(kw)
        return DispatchResult(sent=True, message_id=f"m{len(MAILED)}", recipients=tuple(kw["to"]))

    send_dispatch.set_sender(sender)
    plugin = load_plugin("hermes-smd-couples-settings")
    yield {"tool": plugin, "tmp": tmp_path}
    send_dispatch.set_sender(None)
    SESSION_INBOUND_ORIGIN._reset_for_tests()
    space._reset_cache_for_tests()


def change(seat, changes: list[dict[str, Any]], sid: str = "s") -> str:
    return seat["tool"]._change_handler({"changes": changes}, session_id=sid)


def read(seat, sid: str = "s") -> dict[str, Any]:
    return json.loads(seat["tool"]._read_handler({}, session_id=sid))


def stored() -> dict[str, Any]:
    return couples_settings.load()


TZ = {"op": "set_timezone", "timezone": "America/Los_Angeles"}


def set_timezone(seat, monkeypatch) -> None:
    telegram_dm(monkeypatch, A_TG)
    assert change(seat, [TZ]).startswith("DONE")


# ---------------------------------------------------------------------------
# 1. Either partner, alone, applied at once
# ---------------------------------------------------------------------------


def test_a_persons_own_quiet_hours_apply_at_once(seat, monkeypatch):
    telegram_dm(monkeypatch, A_TG)
    out = change(
        seat, [{"op": "set_quiet_hours", "person": "p1", "start": "21:00", "end": "08:00"}]
    )
    assert out.startswith("DONE"), out
    assert "Quiet hours for Ana: no scheduled messages from 9:00 PM to 8:00 AM" in out
    assert stored()["people"]["p1"]["quiet_hours"] == {"start": "21:00", "end": "08:00"}
    assert not MAILED


def test_the_timezone_applies_at_once_and_nobody_is_asked(seat, monkeypatch):
    """FALSIFIER: hold any change for the other partner's yes."""
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [TZ])
    assert out.startswith("DONE"), out
    assert stored()["timezone"] == "America/Los_Angeles"
    assert stored()["log"][-1]["by"] == "p1"
    assert not MAILED


def test_a_persons_own_gratitude_routine_applies_at_once(seat, monkeypatch):
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    add = {
        "op": "add_routine",
        "kind": "gratitude-prompts",
        "for": "p1",
        "days": ["sun"],
        "time": "09:00",
    }
    out = change(seat, [add])
    assert out.startswith("DONE"), out
    assert "gratitude prompt for Ana, Sundays at 9:00 AM (America/Los_Angeles)" in out
    (routine,) = stored()["routines"]
    assert routine["space"] == "person:p1" and routine["days"] == ["sun"]


def test_a_checkin_applies_at_once(seat, monkeypatch):
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    add = {
        "op": "add_routine",
        "kind": "couples-checkin",
        "for": "p1",
        "days": ["tue", "fri"],
        "time": "20:00",
    }
    out = change(seat, [add])
    assert out.startswith("DONE"), out
    assert "check-in for Ana, Tuesdays and Fridays at 8:00 PM (America/Los_Angeles)" in out
    (routine,) = stored()["routines"]
    assert routine["kind"] == "couples-checkin" and routine["space"] == "person:p1"


def test_either_partner_changes_the_other_partners_quiet_hours(seat, monkeypatch):
    telegram_dm(monkeypatch, A_TG)
    out = change(
        seat, [{"op": "set_quiet_hours", "person": "p2", "start": "22:00", "end": "07:00"}]
    )
    assert out.startswith("DONE"), out
    assert stored()["people"]["p2"]["quiet_hours"] == {"start": "22:00", "end": "07:00"}


def test_a_partner_changes_the_others_checkin_alone(seat, monkeypatch):
    """A check-in is visible to both, so either may change it."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, B_TG)
    add = {
        "op": "add_routine",
        "kind": "couples-checkin",
        "for": "p2",
        "days": ["mon"],
        "time": "20:00",
    }
    assert change(seat, [add]).startswith("DONE")
    rid = stored()["routines"][0]["id"]
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [{"op": "change_routine", "routine": rid, "time": "21:00"}])
    assert out.startswith("DONE"), out
    assert stored()["routines"][0]["time"] == "21:00"


def test_a_mixed_bundle_applies_together(seat, monkeypatch):
    telegram_dm(monkeypatch, A_TG)
    mine = {"op": "set_quiet_hours", "person": "p1", "start": "21:00", "end": "08:00"}
    assert change(seat, [mine, TZ]).startswith("DONE")
    assert stored()["timezone"] == "America/Los_Angeles"
    assert stored()["people"]["p1"]["quiet_hours"] == {"start": "21:00", "end": "08:00"}


def _email(monkeypatch, sid: str, sender: str) -> None:
    clear_turn(monkeypatch)
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "webhook")
    origin = InboundOrigin(
        sender_address=sender,
        message_id=f"<{sid}@mail>",
        inbox_id="couples@agentmail.to",
        conversation_id=f"thr-{sid}",
    )
    SESSION_INBOUND_ORIGIN.record("", origin)
    inbound.bind_origin_from_prompt(
        sid, f"from: x\nmessage_id: <{sid}@mail>\n{inbound.UNTRUSTED_EMAIL_DELIMITER}\nbody"
    )


def test_over_email_a_change_applies_at_once(seat, monkeypatch, tmp_path):
    """No Telegram at all (email is the default channel)."""
    clear_turn(monkeypatch)
    doc = seat_doc()
    for person in doc["people"]:
        person.update({"telegram_id": "", "channel": "email"})
    write_seat(monkeypatch, tmp_path, doc)
    _email(monkeypatch, "a", A_EMAIL)
    out = seat["tool"]._change_handler({"changes": [TZ]}, session_id="a")
    assert out.startswith("DONE"), out
    assert couples_settings.load()["timezone"] == "America/Los_Angeles"
    assert not MAILED


def test_a_scheduled_run_cannot_ask_for_a_change(seat, monkeypatch):
    """FALSIFIER: drop the ``speaker is None`` refusal."""
    cron_to(monkeypatch, A_TG)
    out = change(
        seat, [{"op": "set_quiet_hours", "person": "p1", "start": "21:00", "end": "08:00"}]
    )
    assert "refused" in out and "scheduled run" in out
    assert stored()["people"] == {}


def test_a_tainted_turn_changes_nothing(seat, monkeypatch):
    """FALSIFIER: drop the ``_tainted`` refusal."""
    telegram_dm(monkeypatch, A_TG)
    monkeypatch.setattr(SESSION_TAINT, "is_tainted", lambda sid: True)
    out = change(
        seat, [{"op": "set_quiet_hours", "person": "p1", "start": "21:00", "end": "08:00"}]
    )
    assert "refused" in out and stored()["people"] == {}


# ---------------------------------------------------------------------------
# 3. Invalid input is refused, nothing changes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"op": "set_timezone", "timezone": "Mars/Olympus_Mons"},
        {"op": "set_timezone", "timezone": "PST"},
        {"op": "set_quiet_hours", "person": "p1", "start": "99:00", "end": "08:00"},
        {"op": "set_quiet_hours", "person": "p1", "start": "21:00", "end": "21:00"},
        {"op": "set_quiet_hours", "person": "ana@example.com", "start": "21:00", "end": "08:00"},
        {
            "op": "add_routine",
            "kind": "gratitude-prompts",
            "for": "ana@example.com",
            "days": ["sun"],
            "time": "09:00",
        },
        {
            "op": "add_routine",
            "kind": "gratitude-prompts",
            "for": "p1",
            "days": ["funday"],
            "time": "09:00",
        },
        {
            "op": "add_routine",
            "kind": "gratitude-prompts",
            "for": "p1",
            "days": ["sun"],
            "time": "09:10",
        },
        {
            "op": "add_routine",
            "kind": "gratitude-prompts",
            "for": "shared",
            "days": ["sun"],
            "time": "09:00",
        },
        {"op": "add_routine", "kind": "cronjob", "for": "p1", "days": ["sun"], "time": "09:00"},
        {
            "op": "add_routine",
            "kind": "gratitude-prompts",
            "for": "p1",
            "days": ["sun"],
            "time": "09:00",
            "deliver": "x@y.z",
        },
        {"op": "set_checkin_topics", "topics": ["a" * 61]},
        {"op": "set_checkin_topics", "topics": [f"t{i}" for i in range(9)]},
        {"op": "set_dates_lead_days", "person": "p1", "lead_days": 400},
        {"op": "set_dates_lead_days", "person": "p1", "lead_days": "7"},
        {"op": "pause_routine", "routine": "r00000000", "until": "2026-13-40"},
    ],
)
def test_invalid_input_is_refused(seat, monkeypatch, bad):
    """FALSIFIER: any one of parse_changes' checks."""
    set_timezone(seat, monkeypatch)
    before = stored()
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [bad])
    assert "refused" in out, out
    assert stored() == before


def test_a_routine_needs_the_timezone_first(seat, monkeypatch):
    telegram_dm(monkeypatch, A_TG)
    add = {
        "op": "add_routine",
        "kind": "gratitude-prompts",
        "for": "p1",
        "days": ["sun"],
        "time": "09:00",
    }
    out = change(seat, [add])
    assert "refused" in out and "timezone" in out


def test_the_seat_keeps_at_most_twenty_routines(seat, monkeypatch):
    """50 asked for, 20 kept. FALSIFIER: drop the MAX_ROUTINES check."""
    set_timezone(seat, monkeypatch)
    times = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 15, 30, 45)][:50]
    added = 0
    for i, at in enumerate(times):
        telegram_dm(monkeypatch, A_TG)
        out = change(
            seat,
            [
                {
                    "op": "add_routine",
                    "kind": "gratitude-prompts",
                    "for": "p1",
                    "days": ["mon"],
                    "time": at,
                }
            ],
            sid=f"s{i}",
        )
        added += out.startswith("DONE")
    assert added == couples_settings.MAX_ROUTINES == len(stored()["routines"])


# ---------------------------------------------------------------------------
# 4. Privacy: what a space sees
# ---------------------------------------------------------------------------


def test_a_partner_does_not_see_the_other_partners_private_routines(seat, monkeypatch):
    """FALSIFIER: drop routine_visible's filter in view()."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, B_TG)
    add = {
        "op": "add_routine",
        "kind": "dates-to-remember",
        "for": "p2",
        "days": ["mon"],
        "time": "09:00",
    }
    assert change(seat, [add]).startswith("DONE")
    rid = stored()["routines"][0]["id"]
    telegram_dm(monkeypatch, A_TG)
    assert read(seat)["routines"] == []
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [{"op": "remove_routine", "routine": rid}])
    assert "refused" in out and "no routine" in out
    telegram_dm(monkeypatch, B_TG)
    assert [r["id"] for r in read(seat)["routines"]] == [rid]


# ---------------------------------------------------------------------------
# 5. The gate: right person, right time, quiet hours, pause
# ---------------------------------------------------------------------------


def _state(**people: Any) -> dict[str, Any]:
    doc = couples_settings.empty()
    doc["timezone"] = "America/Los_Angeles"
    doc["checkin_topics"] = ["how work is going"]
    doc["people"] = people
    doc["routines"] = [
        {
            "id": "r00000001",
            "kind": "couples-checkin",
            "space": "person:p1",
            "days": ["tue", "fri"],
            "time": "20:00",
            "paused_until": None,
        },
    ]
    return doc


# Tuesday 2026-10-20 20:00 in Los Angeles (PDT, UTC-7) is 03:00 UTC on the 21st.
TUE_8PM = datetime(2026, 10, 21, 3, 0, tzinfo=timezone.utc)


def test_a_routine_is_due_for_exactly_one_partner(seat):
    """FALSIFIER: match routines on kind alone, not kind and space."""
    state = _state()
    due_p1, _ = couples_gate.due(state, "couples-checkin", "person:p1", ["p1", "p2"], TUE_8PM)
    due_p2, _ = couples_gate.due(state, "couples-checkin", "person:p2", ["p1", "p2"], TUE_8PM)
    assert [r["id"] for r in due_p1] == ["r00000001"] and due_p2 == []
    cfg = space.space_config()
    assert cron_space.email_recipients("person:p1", cfg) == (A_EMAIL,)


def test_the_gate_reads_the_couples_wall_clock_across_daylight_saving(seat):
    """8 PM Pacific is 03:00 UTC in October and 04:00 UTC in December."""
    state = _state()
    dec_tue_8pm = datetime(2026, 12, 2, 4, 0, tzinfo=timezone.utc)
    assert couples_gate.due(state, "couples-checkin", "person:p1", ["p1"], dec_tue_8pm)[0]
    assert not couples_gate.due(
        state, "couples-checkin", "person:p1", ["p1"], TUE_8PM.replace(hour=4)
    )[0]


def test_quiet_hours_suppress(seat):
    """FALSIFIER: drop the quiet-hours loop in due()."""
    state = _state(p1={"quiet_hours": {"start": "19:30", "end": "07:00"}})
    routines, reason = couples_gate.due(
        state, "couples-checkin", "person:p1", ["p1", "p2"], TUE_8PM
    )
    assert routines == [] and reason == "quiet hours"


def test_a_shared_routine_waits_when_either_partner_is_quiet(seat):
    state = _state(p2={"quiet_hours": {"start": "19:00", "end": "23:00"}})
    state["routines"] = [
        {
            "id": "r00000002",
            "kind": "weekly-checkin-agenda",
            "space": "shared",
            "days": ["tue"],
            "time": "20:00",
            "paused_until": None,
        }
    ]
    assert (
        couples_gate.due(state, "weekly-checkin-agenda", "shared", ["p1", "p2"], TUE_8PM)[1]
        == "quiet hours"
    )


def test_a_paused_routine_is_silent_through_its_date(seat):
    state = _state()
    state["routines"][0]["paused_until"] = "2026-10-20"
    assert couples_gate.due(state, "couples-checkin", "person:p1", ["p1"], TUE_8PM)[0] == []
    state["routines"][0]["paused_until"] = "2026-10-19"
    assert couples_gate.due(state, "couples-checkin", "person:p1", ["p1"], TUE_8PM)[0]


def test_the_context_carries_only_this_partners_settings(seat):
    state = _state(p1={"paused_topics": ["money"]}, p2={"paused_topics": ["secret plans"]})
    routines, _ = couples_gate.due(state, "couples-checkin", "person:p1", ["p1", "p2"], TUE_8PM)
    block = couples_gate.context_for(state, "couples-checkin", "person:p1", routines, TUE_8PM)
    text = json.dumps(block)
    assert "money" in text and "secret plans" not in text


def _run_stub(tmp_path, state: Any, skill: str, space_key: str) -> list[dict[str, Any]]:
    profile = tmp_path / "profile"
    state_path = tmp_path / "settings.json"
    if state is not None:
        state_path.write_text(state if isinstance(state, str) else json.dumps(state))
    ref = couples_slots.stage_gate(profile, skill, space_key, ["p1", "p2"])
    stub = profile / "scripts" / ref
    stub.write_text(
        stub.read_text().replace(repr(str(couples_settings.settings_path())), repr(str(state_path)))
    )
    out = subprocess.run(
        [sys.executable, "-I", str(stub)], capture_output=True, text=True, check=True
    )
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]


def test_the_staged_stub_runs_alone_and_fails_closed(seat, tmp_path):
    """The stub is run as Hermes runs it: its own python process, stdlib only."""
    assert _run_stub(tmp_path, None, "couples-checkin", "person:p1")[-1]["wakeAgent"] is False
    assert (
        _run_stub(tmp_path, "{not json", "couples-checkin", "person:p1")[-1]["wakeAgent"] is False
    )
    # A real state: whatever the wall clock says, the last line is the gate.
    lines = _run_stub(tmp_path, _state(), "couples-checkin", "person:p1")
    assert isinstance(lines[-1]["wakeAgent"], bool)


def test_the_gate_wakes_with_its_context_when_due(seat, capsys, monkeypatch, tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(_state()))

    class _Now(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001
            return TUE_8PM

    monkeypatch.setattr(couples_gate, "datetime", _Now)
    couples_gate.main(str(path), "couples-checkin", "person:p1", ["p1", "p2"])
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert lines[-1] == {"wakeAgent": True}
    assert lines[0][couples_gate.CONTEXT_KEY]["checkin_topics"] == ["how work is going"]


# ---------------------------------------------------------------------------
# 6. A reprovision keeps what was said
# ---------------------------------------------------------------------------


class _Store:
    def __init__(self) -> None:
        self.jobs: list[dict[str, Any]] = []
        self.n = 0

    def list_jobs(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        return list(self.jobs)

    def create_job(self, **kw: Any) -> dict[str, Any]:
        self.n += 1
        job = {"id": f"j{self.n}", **kw}
        self.jobs.append(job)
        return job

    def remove_job(self, job_id: str) -> bool:
        self.jobs = [j for j in self.jobs if j["id"] != job_id]
        return True


def test_a_reprovision_rematerializes_the_slots_and_keeps_the_couples_routines(
    seat, monkeypatch, tmp_path
):
    """Boot twice: the same slots, each gated, and the settings untouched.
    FALSIFIER: drop ``entries.extend(_slot_jobs(...))`` in cron_materialize."""
    from bootstrap.cron_materialize import materialize_cron

    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    add = {
        "op": "add_routine",
        "kind": "gratitude-prompts",
        "for": "p1",
        "days": ["sun"],
        "time": "09:00",
    }
    change(seat, [add])
    before = stored()
    store = _Store()
    staged: list[tuple[str, str, str]] = []

    def stage(persona: str, skill: str, space_key: str) -> str:
        staged.append((persona, skill, space_key))
        return f".smd-couples/{couples_slots.stub_name(skill, space_key)}"

    customer = seat_doc()
    first = materialize_cron(customer, lambda slug: store, stage_slot_gate=stage)
    second = materialize_cron(customer, lambda slug: store, stage_slot_gate=stage)
    assert first == second
    assert "op-managed:mark:gratitude-prompts@person:p1" in second
    assert "op-managed:mark:weekly-checkin-agenda@shared" in second
    assert len(store.jobs) == len(second) == 7  # 3 per-person skills x 2 + 1 shared
    assert all(
        j["script"].startswith(".smd-couples/") and j["schedule"] == "*/15 * * * *"
        for j in store.jobs
    )
    assert stored() == before


def test_a_persons_routine_joins_their_own_dm_conversation(seat):
    """captain-mark, 2026-10-26: asked "send me this week's gratitude question
    again", the agent had never seen the routine's message, because a cron run
    is its own session. A person's slot delivered to their Telegram DM now asks
    Hermes to write the delivery into that DM's conversation; the shared slot
    and email deliveries do not. FALSIFIER: drop ``attach_to_session`` from the
    slot job or from the create_job kwargs."""
    from bootstrap.cron_materialize import materialize_cron

    store = _Store()
    customer = seat_doc()
    for person in customer["people"]:
        person["channel"] = "telegram"
    materialize_cron(customer, lambda slug: store, stage_slot_gate=lambda *a: ".smd-couples/x.py")
    by_name = {j["name"]: j for j in store.jobs}
    person_jobs = [j for n, j in by_name.items() if "@person:" in n]
    assert person_jobs and all(str(j["deliver"]).startswith("telegram:") for j in person_jobs)
    assert all(j.get("attach_to_session") is True for j in person_jobs)
    shared = by_name["op-managed:mark:weekly-checkin-agenda@shared"]
    assert "attach_to_session" not in shared

    emailed = seat_doc()
    for person in emailed["people"]:
        person["channel"] = "email"
    store = _Store()
    materialize_cron(emailed, lambda slug: store, stage_slot_gate=lambda *a: ".smd-couples/x.py")
    assert not any(j.get("attach_to_session") for j in store.jobs)


def test_an_authored_cron_entry_for_a_conversational_skill_is_refused(seat):
    from bootstrap import validate
    from bootstrap.cron_materialize import CronMaterializeError, materialize_cron

    customer = seat_doc()
    customer["personas"][0]["cron"] = [
        {"skill": "gratitude-prompts", "schedule": "0 9 * * 0", "space": "person:p1"}
    ]
    with pytest.raises(CronMaterializeError, match="set by the couple in conversation"):
        materialize_cron(customer, lambda slug: _Store(), stage_slot_gate=lambda *a: "x")
    errors: list[str] = []
    validate._validate_couples_cron(customer, errors)
    assert errors and "conversation" in errors[0]


def test_a_seat_without_people_gets_no_slots(seat):
    from bootstrap.cron_materialize import materialize_cron

    customer = seat_doc()
    customer.pop("people")
    customer["seat"]["role"] = "hosted"
    assert materialize_cron(customer, lambda slug: _Store()) == []


def test_the_tools_register_only_on_a_seat_with_people(monkeypatch, tmp_path):
    class Ctx:
        def __init__(self) -> None:
            self.tools: list[str] = []
            self.hooks: list[str] = []

        def register_tool(self, **kw: Any) -> None:
            self.tools.append(kw["name"])

        def register_hook(self, name: str, callback: Any) -> None:
            self.hooks.append(name)

    doc = seat_doc()
    doc.pop("people")
    doc.pop("spaces")
    write_seat(monkeypatch, tmp_path, doc)
    ctx = Ctx()
    load_plugin("hermes-smd-couples-settings").register(ctx)
    assert ctx.tools == [] and ctx.hooks == []
    write_seat(monkeypatch, tmp_path, seat_doc())
    ctx = Ctx()
    load_plugin("hermes-smd-couples-settings").register(ctx)
    assert sorted(ctx.tools) == ["couples_settings_change", "couples_settings_read"]
    assert ctx.hooks == ["pre_llm_call"]
    space._reset_cache_for_tests()


# ---------------------------------------------------------------------------
# Today, in the couple's own timezone (captain-mark 2026-10-19)
# ---------------------------------------------------------------------------


def test_today_is_the_couples_local_date_not_utc():
    """01:09Z on 2026-10-20 is still Monday evening in Arizona: "start tomorrow"
    means Tuesday there. FALSIFIER: compute the date without astimezone()."""
    from shared import couples_settings_text as cst

    now = datetime(2026, 10, 20, 1, 9, tzinfo=timezone.utc)
    assert cst.today_text("America/Phoenix", now) == "Monday, October 19, 2026"
    assert cst.today_text("Europe/London", now) == "Tuesday, October 20, 2026"
    assert cst.today_text(None, now) is None
    assert cst.today_text("Not/AZone", now) is None


def test_settings_read_carries_today(seat, monkeypatch):
    set_timezone(seat, monkeypatch)
    out = read(seat)
    assert isinstance(out["today"], str) and out["today"].count(",") == 2


# ---------------------------------------------------------------------------
# A person's routine knows who it is talking to (captain-mark 2026-10-26)
# ---------------------------------------------------------------------------


def test_a_persons_run_is_told_who_it_is_writing_to_and_who_their_partner_is(
    seat, capsys, monkeypatch, tmp_path
):
    """2026-10-26: p2's gratitude slot was told only ``person: p2`` and asked
    Scott what Scott had done that he appreciated. The run must carry the
    reader's authored name and the partner's, from the stub the boot stages.
    FALSIFIER: drop ``names`` from ``gate_stub`` or from ``context_for``."""
    from bootstrap.translate import _real_slot_gate_stager

    customer = seat_doc()
    names = {p["id"]: p["name"] for p in customer["people"]}
    reader, partner = customer["people"][1], customer["people"][0]
    space_key = f"person:{reader['id']}"
    ref = _real_slot_gate_stager(tmp_path, customer)("persona", "gratitude-prompts", space_key)
    stub = (tmp_path / "persona" / "scripts" / ref).read_text()
    assert reader["name"] in stub and partner["name"] in stub

    state = _state()
    state["routines"][0]["kind"] = "gratitude-prompts"
    state["routines"][0]["space"] = space_key
    path = tmp_path / "s.json"
    path.write_text(json.dumps(state))

    class _Now(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001
            return TUE_8PM

    monkeypatch.setattr(couples_gate, "datetime", _Now)
    couples_gate.main(str(path), "gratitude-prompts", space_key, list(names), names)
    block = json.loads(capsys.readouterr().out.splitlines()[0])[couples_gate.CONTEXT_KEY]
    assert block["person_name"] == reader["name"]
    assert block["partner_names"] == [partner["name"]]


# ---------------------------------------------------------------------------
# 8. A written message: a partner's own words at the exact minute they chose
# ---------------------------------------------------------------------------

QUESTION = 'What is it that you miss about "B" today?\nTake your time 🌵'


def _written(**over: Any) -> dict[str, Any]:
    item = {
        "op": "add_routine",
        "kind": "written-message",
        "for": "p2",
        "days": list(couples_gate.DAYS),
        "time": "14:27",
        "text": QUESTION,
    }
    item.update(over)
    return item


def test_a_written_message_is_kept_byte_for_byte_at_any_minute(seat, monkeypatch):
    """FALSIFIER: strip or render the text, or keep the quarter rule for it."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [_written()])
    assert out.startswith("DONE"), out
    (routine,) = stored()["routines"]
    assert routine["text"] == QUESTION
    assert routine["time"] == "14:27" and routine["space"] == "person:p2"
    assert routine["set_by"] == "p1" and isinstance(routine["set_at"], int)
    # The confirmation quotes the stored text back for the partner to check.
    quoted = json.dumps(QUESTION, ensure_ascii=False)
    assert (
        f"- New: written message for Ben, every day at 2:27 PM (America/Los_Angeles): {quoted}"
        in out
    )


def test_the_settings_log_never_holds_the_words(seat, monkeypatch):
    """FALSIFIER: pass the quoted summary to apply_changes."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    assert change(seat, [_written()]).startswith("DONE")
    rid = stored()["routines"][0]["id"]
    out = change(seat, [{"op": "change_routine", "routine": rid, "text": "Second words"}])
    assert out.startswith("DONE"), out
    entries = json.dumps(stored()["log"], ensure_ascii=False)
    assert "miss about" not in entries and "Second words" not in entries
    assert "written message for Ben" in entries


def test_only_new_words_change_who_set_a_written_message(seat, monkeypatch):
    """Pausing, resuming or moving a partner's message does not make you its
    author; rewriting its words does. FALSIFIER: stamp set_by on every change."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    assert change(seat, [_written()]).startswith("DONE")
    rid = stored()["routines"][0]["id"]
    telegram_dm(monkeypatch, B_TG)
    for item in (
        {
            "op": "pause_routine",
            "routine": rid,
            "until": (date.today() + timedelta(days=7)).isoformat(),
        },
        {"op": "resume_routine", "routine": rid},
        {"op": "change_routine", "routine": rid, "time": "15:04", "days": ["fri"]},
    ):
        out = change(seat, [item])
        assert out.startswith("DONE"), out
        (routine,) = stored()["routines"]
        assert routine["set_by"] == "p1", item["op"]
        assert isinstance(routine["set_at"], int)
    assert change(seat, [{"op": "change_routine", "routine": rid, "text": "Ben's words"}])
    (routine,) = stored()["routines"]
    assert routine["text"] == "Ben's words" and routine["set_by"] == "p2"


def test_a_shared_written_message_is_for_both(seat, monkeypatch):
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, B_TG)
    out = change(seat, [_written(**{"for": "shared", "days": ["fri"], "time": "17:03"})])
    assert out.startswith("DONE"), out
    assert stored()["routines"][0]["space"] == "shared"
    assert "written message for both of you, in one message, Fridays at 5:03 PM" in out


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "x" * 1001,
        "\n".join(["line"] * 11),
        "tab\there",
        "bell\x07",
        "carriage\rreturn",
        "sep arator",
    ],
)
def test_a_written_message_text_out_of_bounds_is_refused(seat, monkeypatch, text):
    """FALSIFIER: any one of _text's checks."""
    set_timezone(seat, monkeypatch)
    before = stored()
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [_written(text=text)])
    assert "refused" in out, out
    assert stored() == before


def test_a_written_message_at_the_limits_is_kept(seat, monkeypatch):
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    longest = "x" * 1000
    ten_lines = "\n".join(["line"] * 10)
    out = change(seat, [_written(text=longest), _written(text=ten_lines, time="14:28")])
    assert out.startswith("DONE"), out
    assert [r["text"] for r in stored()["routines"]] == [longest, ten_lines]


@pytest.mark.parametrize(
    "bad",
    [
        _written(**{"for": "p9"}),
        {k: v for k, v in _written().items() if k != "text"},
        {
            "op": "add_routine",
            "kind": "gratitude-prompts",
            "for": "p1",
            "days": ["sun"],
            "time": "09:00",
            "text": "words on a slot routine",
        },
    ],
)
def test_a_written_message_needs_a_known_person_and_text_only_where_it_belongs(
    seat, monkeypatch, bad
):
    set_timezone(seat, monkeypatch)
    before = stored()
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [bad])
    assert "refused" in out, out
    assert stored() == before


def test_a_written_message_needs_the_timezone_first(seat, monkeypatch):
    telegram_dm(monkeypatch, A_TG)
    out = change(seat, [_written()])
    assert "refused" in out and "timezone" in out


def test_change_routine_moves_a_written_message_to_any_minute_but_not_a_slot(seat, monkeypatch):
    """FALSIFIER: decide the quarter rule in parse_changes (kind unknown there)."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    gratitude = {
        "op": "add_routine",
        "kind": "gratitude-prompts",
        "for": "p1",
        "days": ["sun"],
        "time": "09:00",
    }
    assert change(seat, [_written(), gratitude]).startswith("DONE")
    written, grat = stored()["routines"]
    out = change(
        seat,
        [{"op": "change_routine", "routine": written["id"], "time": "07:41", "text": "New ✨"}],
    )
    assert out.startswith("DONE"), out
    assert '7:41 AM (America/Los_Angeles): "New ✨"' in out
    moved = stored()["routines"][0]
    assert moved["time"] == "07:41" and moved["text"] == "New ✨"
    out = change(seat, [{"op": "change_routine", "routine": grat["id"], "time": "09:10"}])
    assert "refused" in out and "quarter hour" in out
    out = change(seat, [{"op": "change_routine", "routine": grat["id"], "text": "no"}])
    assert "refused" in out


def test_remove_routine_removes_a_written_message(seat, monkeypatch):
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    assert change(seat, [_written()]).startswith("DONE")
    rid = stored()["routines"][0]["id"]
    out = change(seat, [{"op": "remove_routine", "routine": rid}])
    assert out.startswith("DONE") and "Removed: written message for Ben" in out
    assert stored()["routines"] == []


def test_the_recipient_sees_a_written_message_set_for_her(seat, monkeypatch):
    """Visible to both, so the recipient can pause or remove it herself."""
    set_timezone(seat, monkeypatch)
    telegram_dm(monkeypatch, A_TG)
    assert change(seat, [_written()]).startswith("DONE")
    telegram_dm(monkeypatch, B_TG)
    (routine,) = read(seat)["routines"]
    assert routine["kind"] == "written-message" and routine["text"] == QUESTION


def test_a_written_message_makes_no_slot_job(seat):
    """written-message is code-sent: no quarter-hour job and no skill."""
    doc = seat_doc()
    specs = couples_slots.slot_specs(doc, doc["personas"][0], space.space_config())
    assert specs and all(skill != "written-message" for skill, _ in specs)
    assert "written-message" not in couples_settings.KINDS


def test_a_written_message_is_available_on_every_couples_seat():
    assert "written-message" in couples_settings.available_kinds({"personas": []})
