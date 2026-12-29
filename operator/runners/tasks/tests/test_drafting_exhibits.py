"""A3 (2026-11-23): the Index of Exhibits in a production response, by code.

``exhibit_plan`` places each pulled file in an exhibit from the firm's table;
``exhibit_index`` reads the letters each response produces from, feeds a
response that names an empty exhibit to the converge loop as a finding, and
writes the index region. Every file name, number and pattern is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tasks.drafting import exhibit_plan as xp, response_scope as rs

TABLE = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "MEDICAL BILLS", "categories": ["billing"]},
        {"letter": "D", "title": "INCIDENT DOCUMENTS", "categories": ["incident_report"], "names": [r"(?i)scene"]},
        {"letter": "E", "title": "WAGE LOSS", "categories": ["employment_wage"]},
    ],
    "never": [
        {"reason": "an insurance letter", "names": [r"(?i)letter.*(farmers|insur)"]},
        {"reason": "correspondence is never an exhibit", "categories": ["correspondence"]},
    ],
}
FIRM = {"response_scope": {"exhibits": TABLE}}
FILES = [
    {"id": "1", "name": "Valley Ortho records.pdf", "folder": "/Medical/Valley Ortho", "category": "medical_records"},
    {"id": "2", "name": "Valley Ortho ledger.pdf", "folder": "/Medical/Valley Ortho", "category": "billing"},
    {"id": "3", "name": "Letter to Farmers 3-2.pdf", "folder": "/Insurance", "category": "insurance"},
    {"id": "4", "name": "Email to adjuster.msg", "folder": "/Corr", "category": "correspondence"},
    {"id": "5", "name": "scene photo 1.jpg", "folder": "/Photos", "category": "photographs"},
    {"id": "6", "name": "Fee agreement.pdf", "folder": "/Admin", "category": "other"},
    {"id": "7", "name": "Printed client email.pdf", "folder": "/Medical", "category": "medical_records"},
]
PLAN = [{"key": "set-1", "variant": "requests_for_production", "label": "x", "served": 0}]


def _data(tmp_path: Path, walled: list[str] = ()) -> Path:
    data = tmp_path / "data"
    data.mkdir(parents=True)
    (data / rs.SCOPE).write_text(json.dumps({"files": [{**f, "pages": 1} for f in FILES]}))
    if walled:
        (data / "walled.json").write_text(json.dumps([{"id": w} for w in walled]))
    return data


# ---- the firm table --------------------------------------------------------------------------


def test_the_table_validates_inside_response_scope_and_patterns_stay_optional():
    assert rs.validate({"exhibits": TABLE}) == []
    assert rs.validate({"patterns": {"billing": [r"\bBILL"]}, "exhibits": TABLE}) == []
    assert rs.validate({"patterns": {"billing": [r"\bBILL"]}}) == []  # an old firm file reads as before
    assert rs.validate({}) and rs.validate({"exhibits": TABLE, "other": 1})
    # A firm that authored only the table keeps the default category patterns.
    assert (
        rs.patterns({"response_scope": {"exhibits": TABLE}})["billing"][0].pattern == rs.DEFAULT_PATTERNS["billing"][0]
    )


@pytest.mark.parametrize(
    "bad, said",
    [
        ({"letters": [{"letter": "AB", "title": "X", "categories": ["billing"]}]}, "one capital letter"),
        ({"letters": [{"letter": "A", "title": "X", "categories": ["bills"]}]}, "is not one of"),
        ({"letters": [{"letter": "A", "title": "X", "names": ["("]}]}, "invalid regex"),
        ({"letters": [{"letter": "A", "title": "X"}]}, "needs one or more"),
        ({"letters": [{"letter": "A", "title": "X", "names": ["a"]}, {"letter": "A", "title": "Y", "names": ["b"]}]},
         "each used once"),
        ({"letters": [{"letter": "A", "title": "X", "names": ["a"]}], "never": [{"names": ["x"]}]}, "expected {reason}"),
    ],
)  # fmt: skip
def test_a_malformed_table_names_what_is_wrong(bad, said):
    assert any(said in p for p in rs.validate({"exhibits": bad})), rs.validate({"exhibits": bad})


def test_no_table_or_no_production_unit_writes_no_plan_and_removes_a_stale_one(tmp_path):
    data = _data(tmp_path)
    (data / xp.FILE).write_text("{}")
    assert xp.run(data, {}, PLAN) is None and not (data / xp.FILE).exists()
    assert xp.run(data, FIRM, [{"key": "s", "variant": "special_interrogatories"}]) is None


# ---- placement ---------------------------------------------------------------------------------


def test_every_file_is_placed_or_left_out_with_its_reason_and_walled_files_are_only_counted(tmp_path):
    rec = xp.run(_data(tmp_path, walled=["7"]), FIRM, PLAN)
    assert rec is not None
    got = {e["letter"]: [f["name"] for f in e["files"]] for e in rec["exhibits"]}
    assert got == {"A": ["Valley Ortho records.pdf"], "B": ["Valley Ortho ledger.pdf"], "D": ["scene photo 1.jpg"],
                   "E": []}  # fmt: skip
    left = {f["name"]: f["reason"] for f in rec["left_out"]}
    assert left == {
        "Letter to Farmers 3-2.pdf": "an insurance letter",
        "Email to adjuster.msg": "correspondence is never an exhibit",
        "Fee agreement.pdf": "no exhibit takes other files",
    }
    assert rec["walled"] == 1 and "Printed client email.pdf" not in json.dumps(rec)


def test_a_name_pattern_wins_over_a_category_and_never_wins_over_both():
    t = xp.table({"response_scope": {"exhibits": TABLE}})
    assert t is not None
    photo = {"id": "x", "name": "scene photo.jpg", "folder": "/Medical", "category": "medical_records"}
    assert xp.place([photo], t, set())["exhibits"][2]["files"][0]["name"] == "scene photo.jpg"
    letter = {"id": "y", "name": "Letter to insurer.pdf", "folder": "/Medical", "category": "medical_records"}
    assert xp.place([letter], t, set())["left_out"][0]["reason"] == "an insurance letter"


def test_a_file_walled_after_the_plan_leaves_its_exhibit_when_the_plan_is_read(tmp_path):
    data = _data(tmp_path)
    xp.run(data, FIRM, PLAN)
    (data / "walled.json").write_text(json.dumps([{"id": "1"}, {"id": "3"}]))
    rec = xp.load(data)
    assert rec is not None and [f["id"] for f in rec["exhibits"][0]["files"]] == ["7"] and rec["walled"] == 2
    assert all(f["id"] != "3" for f in rec["left_out"])


def test_the_inventory_gains_an_exhibit_column_only_with_a_plan(tmp_path):
    data = _data(tmp_path)
    assert "| Exhibit |" not in rs.inventory(data)
    xp.run(data, FIRM, PLAN)
    inv = rs.inventory(data)
    assert "| Valley Ortho ledger.pdf | /Medical/Valley Ortho | billing | 1 | B |" in inv
    assert "Exhibit A (MEDICAL RECORDS), Exhibit B (MEDICAL BILLS), Exhibit D (INCIDENT DOCUMENTS)" in inv
    assert "Exhibit E" not in inv.splitlines()[0]


# ---- the letters a response produces from ----------------------------------------------------


# ---- a response producing from an empty exhibit: a finding for the converge loop --------------


# ---- the $0 replay stage ------------------------------------------------------------------------
