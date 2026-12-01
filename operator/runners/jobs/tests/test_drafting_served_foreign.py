"""Another case's paper, misfiled in a matter, is listed and ignored (``served_foreign.py``).

The 2026-11-30 case, every name, court and number invented: a matter's file
held a one-page set of requests for admission from an unrelated case. Neither
its asking nor its answering party was a party here, and it stopped the whole
response job ``served_ambiguous``. The read is injected: no test calls a model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobs.drafting import served, served_find, served_foreign
from test_drafting_served_find import CLIENT, DEF, END, Fake, matter, run, srog, stop_of, values

#: This matter's record: the case number the test caption prints, our client, the defendant.
RECORD = {
    "case_number": "30-0001",
    "parties": [{"side": "client", "name": CLIENT}, {"side": "other", "name": "Delta Example Corporation"}],
}
CO_PARTY = "EPSILON EXAMPLE LLC"


def stray(case_no: str | None = "99-CV-7777", asking: str = "Plaintiff OMEGA SAMPLE",
          responding: str = "Defendant KAPPA OWNER") -> list[str]:  # fmt: skip
    """A one-page set of requests for admission, its caption from another court unless told otherwise."""
    number = f"Case No. {case_no}\n" if case_no else ""
    return [
        "ZETA SAMPLE (SBN 000009)\nSUPERIOR COURT OF THE STATE OF CALIFORNIA, COUNTY OF FARAWAY\n"
        f"OMEGA SAMPLE, Plaintiff,\nv.\nKAPPA OWNER, Defendant.\n{number}"
        f"{asking.upper()}'S REQUESTS FOR ADMISSION TO OWNER, SET ONE\n"
        f"PROPOUNDING PARTY: {asking}\nRESPONDING PARTY: {responding}\nSET NO.: ONE\n"
        "REQUESTS FOR ADMISSION\n1. Admit example fact 1.\nRESPONSE:\n2. Admit example fact 2.\nRESPONSE:\n" + END
    ]


def _matter(tmp_path: Path, pages: list[str], record: dict | None = RECORD) -> tuple[Path, Path]:
    data, jd = matter(
        tmp_path,
        [{"id": "s1", "name": "Def SROGs.pdf", "pages": srog(3)}, {"id": "x1", "name": "RFA.pdf", "pages": pages}],
    )
    if record is not None:
        served_foreign.write_record(data, record)
    return data, jd


def _read(asking: str, responding: str) -> Fake:
    rfa = values("requests_for_admission", 2, propounding_party=asking, responding_party=responding)
    return Fake({"SPECIAL INTERROGATORIES, SET": values("special_interrogatories", 3), "ADMISSION TO OWNER": rfa})


def _report(jd: Path) -> dict:
    return json.loads((jd / served_find.REPORT).read_text())


def test_another_cases_paper_beside_a_real_set_is_listed_and_ignored_and_only_the_real_set_plans(tmp_path):
    data, jd = _matter(tmp_path, stray())
    fake = _read("Plaintiff OMEGA SAMPLE", "Defendant KAPPA OWNER")
    run(data, jd, fake)
    got = served.read(jd, [CLIENT])
    assert [(s.set_type, s.propounding_party) for s in got] == [("special_interrogatories", f"Defendant {DEF}")]
    report = _report(jd)
    row = next(r for r in report["candidates"] if r["id"] == "x1")
    assert (row["kept"], row["why"], row["case_number"]) == (False, served_foreign.WHY, "99CV7777")
    assert report["stop"] is None and report["reads"] == 1  # the stray paper was never read
    assert any("RFA.pdf" in n and "another case" in n for n in report["attorney_notes"])


def test_without_the_matter_record_the_same_file_still_stops_as_before(tmp_path):
    # The falsifier: the rule, not anything else, is what lets the real set through.
    data, jd = _matter(tmp_path, stray(), record=None)
    assert (
        stop_of(lambda: run(data, jd, _read("Plaintiff OMEGA SAMPLE", "Defendant KAPPA OWNER"))) == "served_ambiguous"
    )


@pytest.mark.parametrize("case_no", ["30-0001", None])
def test_a_paper_served_on_a_co_party_of_this_matter_still_stops(tmp_path, case_no):
    record = {**RECORD, "parties": [*RECORD["parties"], {"side": "other", "name": "Epsilon Example LLC"}]}
    pages = stray(case_no, asking=f"Defendant {DEF}", responding=f"Defendant {CO_PARTY}")
    data, jd = _matter(tmp_path, pages, record)
    fake = _read(f"Defendant {DEF}", f"Defendant {CO_PARTY}")
    assert stop_of(lambda: run(data, jd, fake)) == "served_ambiguous"
    assert "not our client" in _report(jd)["reason"]


def test_a_paper_printing_no_case_number_whose_parties_match_nothing_here_is_ignored(tmp_path):
    data, jd = _matter(tmp_path, stray(None))
    run(data, jd, _read("Plaintiff OMEGA SAMPLE", "Defendant KAPPA OWNER"))
    assert [s.set_type for s in served.read(jd, [CLIENT])] == ["special_interrogatories"]
    row = next(r for r in _report(jd)["candidates"] if r["id"] == "x1")
    assert row["why"] == served_foreign.WHY and row["responding_party"] == "Defendant KAPPA OWNER"


def test_a_paper_printing_this_matters_case_number_is_never_another_cases_and_still_stops(tmp_path):
    data, jd = _matter(tmp_path, stray("30-0001"))
    assert (
        stop_of(lambda: run(data, jd, _read("Plaintiff OMEGA SAMPLE", "Defendant KAPPA OWNER"))) == "served_ambiguous"
    )
    assert all(r.get("why") != served_foreign.WHY for r in _report(jd)["candidates"])


def test_a_paper_served_on_our_client_is_never_dropped_whatever_case_number_it_prints(tmp_path):
    pages = stray("99-CV-7777", asking=f"Defendant {DEF}", responding=f"Plaintiff {CLIENT.upper()}")
    data, jd = _matter(tmp_path, pages)
    run(data, jd, _read(f"Defendant {DEF}", f"Plaintiff {CLIENT.upper()}"))
    assert [s.set_type for s in served.read(jd, [CLIENT])] == ["special_interrogatories", "requests_for_admission"]


def test_the_caption_record_alone_gives_the_case_number(tmp_path):
    data, _jd = _matter(tmp_path, stray(), record=None)
    cap = {"fields": {"case_number": {"value": "30-0001"}}, "parties": [{"side": "other", "name": "Delta Example"}]}
    (data / "caption.json").write_text(json.dumps(cap))
    m = served_foreign.matter_of(data, [CLIENT])
    assert (m.case_numbers, m.clients, m.other) == (("300001",), (CLIENT,), ("Delta Example",))
