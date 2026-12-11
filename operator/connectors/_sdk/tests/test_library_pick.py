"""The falling order for which accepted examples a document takes, for its attorney (library/pick.py)."""

from __future__ import annotations

from operator_connector_sdk.library import pick

SROG, RFA, RFP = "special_interrogatories", "requests_for_admission", "requests_for_production"
FILES = [
    {"id": "firm-srog", "set_type": SROG, "attorney": None},
    {"id": "lee-srog", "set_type": SROG, "attorney": "lee park"},
    {"id": "firm-rfa", "set_type": RFA, "attorney": None},
    {"id": "firm-any", "set_type": None, "attorney": None},
    {"id": "lee-any", "set_type": None, "attorney": "lee park"},
]


def _key(f: dict) -> tuple[str | None, str | None]:
    return f["set_type"], f["attorney"]


def _ids(found: list[dict]) -> list[str]:
    return [f["id"] for f in found]


def _chosen(files: list[dict], set_type: str | None, attorney: str | None) -> tuple[str | None, list[str]]:
    tier, found = pick.chosen(files, set_type, attorney, _key)
    return tier, _ids(found)


def test_the_falling_order_is_the_attorneys_then_the_firms_of_the_type_then_of_no_type() -> None:
    assert [(t, _ids(f)) for t, f in pick.tiers(FILES, SROG, "lee park", _key)] == [
        (pick.ATTORNEY, ["lee-srog"]),
        (pick.FIRM, ["firm-srog"]),
        (pick.ATTORNEY_ANY_SET, ["lee-any"]),
        (pick.FIRM_ANY_SET, ["firm-any"]),
        (pick.OTHER_SET_TYPE, ["firm-rfa"]),
    ]
    assert _chosen(FILES, SROG, "lee park") == (pick.ATTORNEY, ["lee-srog"])
    assert _chosen(FILES, RFA, "lee park") == (pick.FIRM, ["firm-rfa"])
    assert _chosen(FILES, SROG, None) == (pick.FIRM, ["firm-srog"])


def test_with_no_example_of_the_type_it_falls_past_the_type_and_last_to_one_other_type() -> None:
    assert _chosen(FILES, RFP, "lee park") == (pick.ATTORNEY_ANY_SET, ["lee-any"])
    assert _chosen(FILES, RFP, "ann roe") == (pick.FIRM_ANY_SET, ["firm-any"])
    typed_only = [f for f in FILES if f["set_type"] is not None]
    # the firm's own of one other kind of set, the first by name, never an attorney's and never two kinds
    assert _chosen(typed_only, RFP, "lee park") == (pick.OTHER_SET_TYPE, ["firm-rfa"])
    assert _chosen([f for f in typed_only if f["attorney"]], RFP, "lee park") == (None, [])


def test_a_document_of_no_kind_of_set_takes_the_untyped_tiers() -> None:
    assert _chosen(FILES, None, "lee park") == (pick.ATTORNEY_ANY_SET, ["lee-any"])
    assert _chosen(FILES, None, None) == (pick.FIRM_ANY_SET, ["firm-any"])


def test_a_drafter_reads_its_types_tiers_and_falls_past_the_type_only_when_they_are_empty() -> None:
    assert [(t, _ids(f)) for t, f in pick.drafted_from(FILES, SROG, "lee park", _key)] == [
        (pick.ATTORNEY, ["lee-srog"]),
        (pick.FIRM, ["firm-srog"]),
    ]
    assert [(t, _ids(f)) for t, f in pick.drafted_from(FILES, RFP, None, _key)] == [(pick.FIRM_ANY_SET, ["firm-any"])]
    typed_only = [f for f in FILES if f["set_type"] is not None]
    assert [f for _t, f in pick.drafted_from(typed_only, RFP, None, _key) if f] == []  # never another kind's
