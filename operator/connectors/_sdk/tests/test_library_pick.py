"""The one rule for which accepted examples a document takes, for its attorney (library/pick.py)."""

from __future__ import annotations

from operator_connector_sdk.library import pick

FILES = [
    {"id": "firm-srog", "set_type": "special_interrogatories", "attorney": None},
    {"id": "lee-srog", "set_type": "special_interrogatories", "attorney": "lee park"},
    {"id": "firm-rfa", "set_type": "requests_for_admission", "attorney": None},
    {"id": "firm-memo", "set_type": None, "attorney": None},
]


def _key(f: dict) -> tuple[str | None, str | None]:
    return f["set_type"], f["attorney"]


def _ids(found: list[dict]) -> list[str]:
    return [f["id"] for f in found]


def test_the_attorneys_own_of_the_kind_of_set_first_then_the_firms() -> None:
    assert [(t, _ids(f)) for t, f in pick.tiers(FILES, "special_interrogatories", "lee park", _key)] == [
        (pick.ATTORNEY, ["lee-srog"]),
        (pick.FIRM, ["firm-srog"]),
    ]
    assert pick.chosen(FILES, "special_interrogatories", "lee park", _key) == (pick.ATTORNEY, [FILES[1]])


def test_an_attorney_with_none_of_their_own_takes_the_firms() -> None:
    assert pick.chosen(FILES, "requests_for_admission", "lee park", _key) == (pick.FIRM, [FILES[2]])
    assert pick.chosen(FILES, "special_interrogatories", None, _key) == (pick.FIRM, [FILES[0]])


def test_never_another_kind_of_set_and_never_an_untyped_file_for_a_typed_document() -> None:
    assert pick.chosen(FILES, "requests_for_production", "lee park", _key) == (None, [])
    assert pick.chosen(FILES, None, None, _key) == (pick.FIRM, [FILES[3]])
