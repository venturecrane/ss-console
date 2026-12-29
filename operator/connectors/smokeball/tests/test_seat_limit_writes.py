"""A seat whose limit does not allow a save, or whose limit cannot be read, starts none for a writer working around the
gateway, and holds it the way a pause does. The real client over the invented Smokeball and broker of the pause's tests.

Every value is invented."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_seat_pause_begun_save import DESIGN, OURS, ROW, db, firm as answering, tab  # noqa: F401 - db and tab are fixtures, found by name
from test_seat_pause_writes_lot_a import (  # noqa: F401 - the fixtures are found by name
    FILES,
    SAVES,
    WRITERS,
    Broker,
    Firm,
    F,
    _a_named_writer,
    begin_file,
    broker,
    firm,
    new_file,
    stop,
    version,
)

from smokeball_connector import layout_tools
from smokeball_connector import write_record as wr

NOT_ALLOWED = ["confirm", "refused", None, "Autonomous"]


@pytest.fixture
def limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """The seat's settings with this limit for saves (None: not written), and the client's change when one is given."""
    path, store = tmp_path / "customer.yaml", tmp_path / "exposure_override.db"
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    monkeypatch.setenv("SMD_EXPOSURE_OVERRIDE_DB_PATH", str(store))
    for name in ("HERMES_ACTIVE_PROFILE", "SMD_ACTIVE_PERSONA", "SMD_CUSTOMER_SLUG", "CUSTOMER_SLUG"):
        monkeypatch.delenv(name, raising=False)

    def put(level: str | None, change: str | None = None) -> None:
        exposure = {"external_send_internal": "autonomous"} | ({"internal_write": level} if level else {})
        persona = {"slug": "operator", "status": "active", "entitlements": {"exposure": exposure}}
        path.write_text(yaml.safe_dump({"customer_id": "example-seat", "personas": [persona]}))
        store.unlink(missing_ok=True)
        if change:
            con = sqlite3.connect(store)
            con.execute("CREATE TABLE exposure_override (customer, persona, action_class, ceiling)")
            con.execute(
                "INSERT INTO exposure_override VALUES ('example-seat', 'operator', 'internal_write', ?)", (change,)
            )
            con.commit()
            con.close()

    put("draft_for_review")
    return put


def unreadable() -> None:
    import os

    Path(os.environ["SMD_CUSTOMER_YAML_PATH"]).write_text("personas: [")


# -- refused before anything is sent -----------------------------------------------------------------------------------


@pytest.mark.parametrize("level", NOT_ALLOWED)
@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_no_save_is_begun_where_the_limit_does_not_allow_it(
    save: Callable[..., Any], level: str | None, firm: Firm, broker: Broker, limit: Any
) -> None:
    """A new file's record (``client.request``) and a version's (``uploads``): neither is asked for, none is recorded."""
    limit(level)
    with pytest.raises(wr.SeatNotPermitted) as caught:
        save(firm.client)
    said = str(caught.value)
    assert said.startswith(f"{wr.SEAT_PAUSED_TOKEN} refused (seat_not_permitted)")
    assert said.endswith("Nothing was sent.") and firm.writes() == [] and broker.rows == []


@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_a_limit_that_cannot_be_read_holds_with_a_word_of_its_own(
    save: Callable[..., Any], firm: Firm, broker: Broker, limit: Any
) -> None:
    unreadable()
    with pytest.raises(wr.SeatLimitUnread) as caught:
        save(firm.client)
    assert str(caught.value).startswith(f"{wr.SEAT_PAUSED_TOKEN} refused (seat_limit_unread)")
    assert firm.writes() == [] and broker.rows == []


@pytest.mark.parametrize("writer", [*WRITERS, "jobs-daemon:finish"])
def test_every_named_writer_is_asked(
    writer: str, firm: Firm, broker: Broker, limit: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(wr.ACTOR_ENV, writer)
    limit("refused")
    with pytest.raises(wr.SeatNotPermitted):
        firm.client.request("DELETE", "/webhooks/w-1")
    assert firm.asked == [] and broker.rows == []


def test_a_save_the_client_turned_down_is_refused_and_goes_when_they_turn_it_back(
    firm: Firm, broker: Broker, limit: Any
) -> None:
    limit("autonomous", "refused")
    with pytest.raises(wr.SeatNotPermitted):
        new_file(firm.client)
    limit("autonomous", "draft_for_review")
    new_file(firm.client)
    assert firm.writes() == [f"POST {FILES}", "PUT store"]


def test_a_real_pause_on_a_seat_whose_limit_refuses_too_says_only_the_pause(limit: Any, stop: Any) -> None:
    """What a pause prints is what it printed before there was a limit to ask."""
    limit("refused")
    stop("HARD_STOP")
    with pytest.raises(wr.SeatPaused) as caught:
        wr.refuse_paused_write("POST", "/tasks")
    assert type(caught.value) is wr.SeatPaused
    assert str(caught.value) == (
        "@@SMD-SEAT-PAUSED@@ refused (seat_paused): POST /tasks while the Operator is paused on this seat. "
        "Nothing was sent."
    )


def test_the_words_survive_a_cut_message(limit: Any) -> None:
    """A caller sees only the process's output, cut at 300 characters."""
    limit("confirm")
    with pytest.raises(wr.SeatPaused) as caught:
        wr.refuse_paused_write("POST", "/matters/" + "x" * 400)
    assert "(seat_not_permitted)" in str(caught.value)[:300] and str(caught.value)[:300].endswith("Nothing was sent.")


# -- never refused -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["draft_for_review", "autonomous"])
@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_the_levels_live_seats_have_save_as_today(
    save: Callable[..., Any], level: str, firm: Firm, broker: Broker, limit: Any
) -> None:
    limit(level)
    save(firm.client)
    assert firm.writes() and broker.rows[0]["phase"] == "intent"


@pytest.mark.parametrize("how", ["refused", "unreadable"])
def test_a_read_the_operator_and_a_child_of_the_seats_own_task_are_never_asked(
    how: str, firm: Firm, broker: Broker, limit: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    limit("refused") if how == "refused" else unreadable()
    firm.client.request("GET", "/matters/m-1")
    with monkeypatch.context() as gateway:
        gateway.setattr(wr, "_proc_cmdline", lambda _pid: "hermes -p operator gateway run")
        new_file(firm.client)
    with monkeypatch.context() as task:
        task.setattr(wr, "_user", lambda: wr.EXEMPT_USER)
        task.setenv(wr.TASKS_TASK_MARKER_ENV, "01HEXAMPLE")
        new_file(firm.client)
    assert firm.writes() == [f"POST {FILES}", "PUT store"] * 2
    with pytest.raises(wr.SeatPaused):
        new_file(firm.client)


# -- a save that has begun is finished ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("save", "begun"), [(new_file, f"POST {FILES}"), (version, f"GET {FILES}/{F}/upload")])
def test_a_limit_lowered_after_a_save_began_lets_that_file_have_its_bytes(
    save: Callable[..., Any], begun: str, firm: Firm, broker: Broker, limit: Any
) -> None:
    """FALSIFIER: ask again before the bytes, and the client is left a name with nothing in it."""
    firm.then[begun] = lambda: limit("refused")
    save(firm.client)
    assert firm.writes() == [begun, "PUT store"] and broker.rows[-1]["phase"] == "result"
    with pytest.raises(wr.SeatNotPermitted):
        save(firm.client)
    assert firm.writes() == [begun, "PUT store"]


def test_a_large_file_begun_before_the_limit_was_lowered_has_its_end_noted(
    firm: Firm, broker: Broker, limit: Any
) -> None:
    begun = begin_file(firm.client)
    limit(None)
    assert firm.client.end_upload(begun.write)["ok"] is True


# -- what a caller makes of it -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["refused", "unreadable"])
def test_an_offer_and_a_summary_the_limit_holds_are_never_answered_as_refused(
    how: str,
    db: Path,
    tab: tuple,
    limit: Any,
) -> None:
    """The negotiation entry's two writes. FALSIFIER: raise a class of its own beside ``SeatPaused``, and the tool
    answers "refused", which the watch reports to the firm as an offer not entered."""
    values, asked = tab
    values[f"{ROW}/Details"] = OURS
    before = dict(values)
    limit("refused") if how == "refused" else unreadable()
    with pytest.raises(wr.SeatPaused):
        layout_tools.add_negotiation_rows("m-1", [{"row": 0, "offer_amount": "15000", "offer_date": "2031-10-05"}])
    with pytest.raises(wr.SeatPaused):
        layout_tools.refresh_operator_details("m-1", OURS.replace("$1,000", "$2,000"), OURS)
    assert values == before and not any(a.startswith("PATCH") for a in asked)
