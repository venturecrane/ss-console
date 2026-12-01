"""A served set that continues an earlier set's numbering (2026-11-30).

California practice numbers a later set on from the last: Special
Interrogatories, Set Two, is numbered 26 to 50 after Set One's 1 to 25. The
finder stopped such a set ``served_unnumbered`` ("the read counts 25 requests
and the text numbers [26, 27, 28, ...]"), and the hand file's validator refused
it the same way, so even SMD could not name it. Now one unbroken run of the
count from 1 or more is valid, the set carries its ``first_number``, and every
consumer numbers by the printed numbers. A gap, a repeat, an out-of-order
number or a count off the run still stops. A set numbered from 1, and every
file and frozen plan written before the field, reads exactly as before.
Every name, number and date here is invented.
"""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from jobs.drafting import amended, review as review_mod, served, served_cli
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.revise import responses as rs
from test_drafting_served import _Broker, _cli_job, _response_run, _set, _write_served, pricing  # noqa: F401 - pricing is a pytest fixture, used by name
from test_drafting_served_find import CLIENT, END, Fake, head, matter, run, stop_of, values

JID = "01DRAFTJ0B000000000000000A"


def _continued(first: int, n: int) -> str:
    """Set Two's page: definitions numbered from 1, then the bare requests from ``first``."""
    defs = "DEFINITIONS\n1. YOU means the responding party.\n2. INCIDENT means the collision.\n"
    items = "\n".join(f"{i}. State example fact {i}.\nRESPONSE:\n" for i in range(first, first + n))
    return f"{defs}SPECIAL INTERROGATORIES\n{items}"


def _set_two(first: int = 26, n: int = 25, numbers: list[int] | None = None) -> dict:
    body = "\n\n".join(
        f"SPECIAL INTERROGATORY NO. {i}: Example request {i}." for i in (numbers or range(first, first + n))
    )
    return _set("special_interrogatories", n, "operator", number=2, text=body)


# ---- the finder ----------------------------------------------------------------------------


def test_a_set_two_numbered_26_to_50_is_found_frozen_and_drafted_under_its_printed_numbers(tmp_path):
    pages = [head("SPECIAL INTERROGATORIES", set_word="TWO"), _continued(26, 25), END]
    data, jd = matter(tmp_path, [{"id": "s2", "name": "Def SROGs Set Two.pdf", "pages": pages}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 25, set_number=2)}))
    got = served.read(jd, [CLIENT])  # the plan's own validator reads what the finder wrote
    assert [(s.set_number, s.request_count, s.first_number) for s in got] == [(2, 25, 26)]
    assert served.numbering(got[0].request_text) == list(range(26, 51))  # past DEFINITIONS' own 1., 2.
    assert json.loads((jd / served.FILE).read_text())["sets"][0]["first_number"] == 26
    s = served.frozen(data, jd)[0]
    assert s.first_number == 26 and s.numbers == list(range(26, 51))
    assert json.loads((data / served.PLAN).read_text())["sets"][0]["first_number"] == 26
    said = served.instruction(s, [])
    assert "exactly 25 responses, numbered as served from 26 to 50" in said


def test_a_continued_set_with_a_gap_still_stops_served_unnumbered(tmp_path):
    body = _continued(26, 25).replace("28. State", "29. State", 1)  # 26, 27, 29, 29, 30 ...
    pages = [head("SPECIAL INTERROGATORIES", set_word="TWO"), body, END]
    data, jd = matter(tmp_path, [{"id": "s2", "name": "s.pdf", "pages": pages}])
    fake = Fake({"SPECIAL": values("special_interrogatories", 25, set_number=2)})
    assert stop_of(lambda: run(data, jd, fake)) == "served_unnumbered"
    assert not (jd / served.FILE).exists()


def test_a_set_one_missing_its_first_requests_still_stops_served_unnumbered(tmp_path):
    # Set One's text numbers 4 to 25 (22 requests, the read counts 22): Nos. 1 to 3
    # are missing from the text, so it is not a continuation and must not draft.
    pages = [head("SPECIAL INTERROGATORIES"), _continued(4, 22), END]
    data, jd = matter(tmp_path, [{"id": "s1", "name": "Def SROGs Set One.pdf", "pages": pages}])
    fake = Fake({"SPECIAL": values("special_interrogatories", 22, set_number=1)})
    assert stop_of(lambda: run(data, jd, fake)) == "served_unnumbered"
    assert not (jd / served.FILE).exists()


@pytest.mark.parametrize(
    "found, count, set_number, start",
    [
        (list(range(1, 26)), 25, 1, 1),
        (list(range(26, 51)), 25, 2, 26),
        (list(range(4, 26)), 22, 1, None),  # Set One must start at 1
        (list(range(26, 51)), 25, 1, None),
        ([26, 27, 29], 3, 2, None),  # a gap
        ([26, 26, 27], 3, 2, None),  # a repeat
        ([27, 26, 28], 3, 2, None),  # out of order
        (list(range(26, 51)), 24, 2, None),  # a count off the run
        ([0, 1, 2], 3, 2, None),  # never from 0
        ([], 3, 2, None),
    ],
)
def test_run_start_takes_one_unbroken_run_only(found, count, set_number, start):
    assert served.run_start(found, count, set_number) == start


# ---- the hand file and the plan ---------------------------------------------------------------


def test_a_hand_file_naming_first_number_26_is_accepted_and_a_wrong_one_refused(tmp_path):
    jd = tmp_path / "job"
    jd.mkdir()
    _write_served(jd, [{**_set_two(), "first_number": 26}])
    assert [s.numbers[0] for s in served.read(jd, [CLIENT])] == [26]
    _write_served(jd, [_set_two()])  # no first_number: the run's own start
    assert served.read(jd, [CLIENT])[0].first_number == 26
    _write_served(jd, [{**_set_two(), "first_number": 1}])
    with pytest.raises(DraftingFailed, match="served_invalid: .*26, 27, 28, 29, 30, 31...; .* 1 to 25"):
        served.read(jd, [CLIENT])
    _write_served(jd, [_set_two(numbers=[26, 27, 29, *range(30, 52)])])
    with pytest.raises(DraftingFailed, match="served_invalid"):
        served.read(jd, [CLIENT])


#: A file needs one Operator set; an SMD set under test rides with this one.
_OURS = _set("requests_for_admission", 3, "operator")


def _set_one(by: str, first: int, n: int) -> dict:
    body = "\n\n".join(f"SPECIAL INTERROGATORY NO. {i}: Example request {i}." for i in range(first, first + n))
    return _set("special_interrogatories", n, by, number=1, text=body)


def test_a_set_one_hand_file_must_number_from_1(tmp_path):
    jd = tmp_path / "job"
    jd.mkdir()
    _write_served(jd, [_set_one("operator", 4, 22)])  # Nos. 1 to 3 missing from the text
    with pytest.raises(DraftingFailed, match="served_invalid: .*4, 5, 6, 7, 8, 9...; .* 1 to 22"):
        served.read(jd, [CLIENT])
    _write_served(jd, [{**_set_one("smd", 4, 22), "first_number": 4}, _OURS])
    with pytest.raises(DraftingFailed, match="served_invalid: .*first_number is 4 but Set One is numbered from 1"):
        served.read(jd, [CLIENT])
    _write_served(jd, [_set_one("smd", 4, 22), _OURS])  # SMD's, no first_number: Set One stays at 1
    assert served.read(jd, [CLIENT])[0].first_number == 1


def test_an_smd_set_first_number_must_match_its_texts_run(tmp_path):
    jd = tmp_path / "job"
    jd.mkdir()
    two = {**_set_two(), "drafted_by": "smd"}  # text numbers 26 to 50
    _write_served(jd, [{**two, "first_number": 30}, _OURS])
    with pytest.raises(
        DraftingFailed, match="served_invalid: .*first_number is 30 but the request text numbers 26 to 50"
    ):
        served.read(jd, [CLIENT])
    _write_served(jd, [{**two, "first_number": 26}, _OURS])
    assert served.read(jd, [CLIENT])[0].first_number == 26
    # no readable run (a gap): SMD's given number stands, as SMD numbers it by hand
    gap = {**_set_two(numbers=[26, 27, 29, *range(30, 52)]), "drafted_by": "smd", "first_number": 26}
    _write_served(jd, [gap, _OURS])
    assert served.read(jd, [CLIENT])[0].first_number == 26


def test_served_write_accepts_a_hand_file_with_first_number_26(tmp_path, monkeypatch, capsys):
    jd, src, one = _cli_job(tmp_path, monkeypatch)
    (src / "srog.txt").write_text("\n\n".join(f"SPECIAL INTERROGATORY NO. {i}: Example {i}." for i in range(26, 51)))
    (src / "served.json").write_text(
        json.dumps({"sets": [{**one, "set_number": 2, "request_count": 25, "first_number": 26}]})
    )
    assert served.main(["write", JID, "--from", str(src / "served.json")], client=_Broker()) == 0
    said = capsys.readouterr().out
    assert "Set Two: 25 requests (numbered 26 to 50), the Operator drafts it" in said
    assert served.read(jd)[0].first_number == 26
    assert json.loads((jd / served.FILE).read_text())["sets"][0]["first_number"] == 26
    assert served_cli.summary(served.read(jd)) == [x for x in said.splitlines() if "requests" in x]


def test_an_old_plan_without_the_field_loads_as_first_1(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    old = asdict(served.parse(json.dumps({"sets": [_set("special_interrogatories", 3, "operator")]}).encode(),
                              tmp_path)[0])  # fmt: skip
    old.pop("first_number")
    (data / served.PLAN).write_text(json.dumps({"sets": [old]}))
    s = served.frozen(data, tmp_path)[0]
    assert s.first_number == 1 and s.numbers == [1, 2, 3]


def test_a_set_numbered_from_1_writes_and_says_exactly_what_it_did_before(tmp_path):
    got = served.parse(json.dumps({"sets": [_set("special_interrogatories", 25, "operator")]}).encode(), tmp_path)
    s = got[0]
    assert s.first_number == 1
    # the frozen plan, byte for byte the pre-field shape (no first_number of 1, no empty held or paper)
    before = [{k: v for k, v in asdict(x).items() if k not in ("first_number", "held", "paper")} for x in got]
    assert served.plan_text(got) == json.dumps({"sets": before}, indent=1)
    assert "first_number" not in served.to_file(got)
    assert "numbered as served from 1 to 25, one to each request" in served.instruction(s, [])
    plan = served.plan_units(got)
    assert "numbers" not in served.review_map(got, plan)["set-1"]
    assert amended.served_numbers(s) == tuple(str(n) for n in range(1, 26))
    assert served_cli.summary(got) == [
        "Responses to Special Interrogatories, Set One: 25 requests, the Operator drafts it"
    ]


# ---- the consumers: review, amended, revise ---------------------------------------------------


def _responses(numbers: list[int]) -> str:
    return "\n\n".join(
        f"SPECIAL INTERROGATORY NO. {n}:\nExample request {n}.\n\nRESPONSE TO SPECIAL INTERROGATORY NO. {n}:\n"
        "Responding party responds as follows."
        for n in numbers
    )


def test_the_review_checks_a_continued_set_against_26_to_50(tmp_path):
    got = served.parse(json.dumps({"sets": [_set_two()]}).encode(), tmp_path)
    smap = served.review_map(got, served.plan_units(got))
    assert smap["set-1"]["numbers"] == list(range(26, 51))
    paper = review_mod.Paper("set-1", got[0].label, _responses(list(range(26, 51))), "plain")
    assert review_mod.response_findings([paper], smap) == []
    wrong = review_mod.Paper("set-1", got[0].label, _responses(list(range(1, 26))), "plain")
    found = [f.finding for f in review_mod.response_findings([wrong], smap)]
    assert any("no response to number 26" in f for f in found), found
    assert amended.served_numbers(got[0]) == tuple(str(n) for n in range(26, 51))


def test_a_revision_pins_a_continued_set_only_from_its_served_record():
    doc = rs.read(_responses(list(range(26, 51))), "special_interrogatories")
    assert rs.numbered_as_served(doc, list(range(26, 51))) == []  # the served record says 26 to 50
    # no served record: a filed document must number from 1 (2 to 25 could be Set One missing No. 1)
    assert rs.numbered_as_served(doc, None) == [
        f"the responses number {', '.join(map(str, range(26, 51)))}, not 1 to 25 in order"
    ]
    two_on = rs.read(_responses(list(range(2, 26))), "special_interrogatories")
    assert rs.numbered_as_served(two_on, None) != []
    assert rs.numbered_as_served(rs.read(_responses(list(range(1, 25))), "special_interrogatories"), None) == []


def test_a_continued_hand_file_plans_and_instructs_compose_with_26_to_50(tmp_path, pricing):
    r = _response_run(tmp_path, pricing)
    _write_served(r.job.job_dir, [_set_two()])
    units = r.units()
    assert [u.label for u in units] == ["Responses to Special Interrogatories, Set Two"]
    assert "exactly 25 responses, numbered as served from 26 to 50" in units[0].instruction
    assert json.loads((r.data / served.PLAN).read_text())["sets"][0]["first_number"] == 26
