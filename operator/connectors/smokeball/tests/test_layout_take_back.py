"""One row the Operator entered is cleared, and nothing else is (``layout_take_back``). Each refusal writes nothing.
Every value is invented."""

from __future__ import annotations

from typing import Any

import pytest
from test_layout_tools import B, DESIGN, MATTER, _fast, _item, _Tenant, _use  # noqa: F401 - _fast is an autouse fixture

from smokeball_connector import layout_take_back as tb
from smokeball_connector import layout_tools as lt
from smokeball_connector import write_record as wr

NOTE = "Sample Mutual offer, per 'Offer 1' letter"
ROW = {"offer_amount": 7000.0, "offer_date": "2031-03-04T00:00:00", "note": NOTE}
KEYS = [f"{B}[1]/OfferAmount", f"{B}[1]/OfferDate", f"{B}[1]/Note"]


def _tab(note: str = NOTE) -> dict[str, Any]:
    return {
        f"{B}/DemandAmount": 40000.0,
        f"{B}/Details": "The firm's words.",
        f"{B}[1]/OfferAmount": 7000.0,
        f"{B}[1]/OfferDate": "2031-03-04T00:00:00",
        f"{B}[1]/Note": note,
        f"{B}[2]/OfferAmount": 9000.0,
    }


@pytest.fixture
def tenant(monkeypatch: pytest.MonkeyPatch) -> _Tenant:
    items = [_item("one", f"{DESIGN}_a", 0), _item("two", f"{DESIGN}_a", 1)]
    return _use(monkeypatch, _Tenant(items, {"one": _tab(), "two": _tab()}))


def _ours(row: dict[str, Any]) -> bool:
    return row.get("note") == NOTE


def _clear(row: int = 1, expected: dict[str, Any] = ROW, pidx: int | None = 0) -> dict[str, Any]:
    return tb.clear_negotiation_row(MATTER, row, expected, _ours, plaintiff_index=pidx)


def test_only_that_rows_fields_go_and_the_other_plaintiffs_tab_is_untouched(tenant: _Tenant) -> None:
    got = _clear()
    assert got["status"] == "cleared" and [r["row"] for r in got["negotiation"]["rows"]] == [0, 2]
    [patch] = tenant.patches()
    assert sorted(v["key"] for v in patch["values"]) == sorted(KEYS) and {v["value"] for v in patch["values"]} == {None}
    assert tenant.values["one"] == {**_tab(), **dict.fromkeys(KEYS)} and tenant.values["two"] == _tab()


@pytest.mark.parametrize(
    "expected",
    [{**ROW, "offer_amount": 7001.0}, {k: v for k, v in ROW.items() if k != "note"}, {**ROW, "demand_amount": 1.0}, {}],
)
def test_a_row_that_holds_anything_else_is_refused(tenant: _Tenant, expected: dict[str, Any]) -> None:
    assert _clear(expected=expected)["status"] == "refused" and tenant.patches() == []


def test_a_row_that_is_not_the_operators_is_refused(tenant: _Tenant) -> None:
    tenant.values["one"][f"{B}[1]/Note"] = "Adjuster called"
    got = _clear(expected={**ROW, "note": "Adjuster called"})
    assert "not an entry the Operator made" in got["reason"] and tenant.patches() == []


def test_which_plaintiff_is_never_guessed(tenant: _Tenant) -> None:
    assert _clear(pidx=None)["status"] == "refused" and tenant.patches() == []


@pytest.mark.parametrize("change", [{f"{B}[1]/OfferAmount": 7100.0}, {f"{B}[1]/DemandAmount": 1.0}])
def test_a_row_changed_between_the_read_and_the_write_is_left_alone(tenant: _Tenant, change: dict[str, Any]) -> None:
    tenant.race = change
    got = _clear()
    assert got["status"] == "refused" and "changed" in got["reason"] and tenant.patches() == []


def test_a_clear_that_does_not_read_back_is_reported_and_not_tried_again(tenant: _Tenant) -> None:
    tenant.patch_sticks = False
    got = _clear()
    assert got["status"] == "readback_mismatch" and got["reads"] == ROW and len(tenant.patches()) == 1


def test_a_write_smokeball_refused_says_the_row_still_stands(tenant: _Tenant) -> None:
    tenant.patch_fails = True
    got = _clear()
    assert got["status"] == "refused" and "still holds" in got["reason"] and len(tenant.patches()) == 1


def test_a_lost_answer_to_a_write_that_landed_is_read_not_assumed(
    tenant: _Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    landed = tenant.request

    def lost(*a: Any, **k: Any) -> Any:
        landed(*a, **k)
        raise TimeoutError("no answer")

    monkeypatch.setattr(tenant, "request", lost)
    assert _clear()["status"] == "cleared"


def test_a_pause_is_raised(tenant: _Tenant, monkeypatch: pytest.MonkeyPatch) -> None:
    def paused(*_a: Any, **_k: Any) -> Any:
        raise wr.SeatPaused("held")

    monkeypatch.setattr(tenant, "request", paused)
    with pytest.raises(wr.SeatPaused):
        _clear()


def test_a_cleared_row_takes_a_new_entry_and_the_next_one_still_goes_last(tenant: _Tenant) -> None:
    """The vendor shows a cleared field as None, not as absent. FALSIFIER: compare None as the word "None", and a row
    entered there without a note is reported as not saved."""
    _clear()
    into = lt.add_negotiation_rows(MATTER, [{"row": 1, "offer_amount": "8000"}], plaintiff_index=0)
    assert into["status"] == "written"
    last = lt.add_negotiation_rows(MATTER, [{"offer_amount": "8500"}], plaintiff_index=0)
    assert last["status"] == "written" and last["entries"][0]["row"] == 3


def test_it_is_not_a_tool() -> None:
    names: list[str] = []

    class Server:
        def tool(self) -> Any:
            return lambda fn: names.append(fn.__name__) or fn

    lt.register(Server())
    assert "clear_negotiation_row" not in names and not hasattr(tb, "register")
