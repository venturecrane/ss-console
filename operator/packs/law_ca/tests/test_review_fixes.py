"""The faults the review of the reading step found, each pinned by a test that fails without its fix.

P1 numbers tied to their words; P2 a request across a scanned page; P3 our
client named with a role word or punctuation; P4 an ask naming a paper not
awaiting us; P5 form item numbers; P6 a helper's clearance; P7 what the agent
is shown at a page break and on a stamp-only page; P8 the small ones.
"""

from __future__ import annotations

import base64
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import pages, reading, served, tools
from workrunner.api import ToolError
from workrunner.core import signals, store
from workrunner.standins.clock import SystemClock
from workrunner_adapters.model_scripted import ScriptedModel
from workrunner_adapters.rehearse import run_case

CASES = Path(__file__).resolve().parent / "cases"
CASE01 = CASES / "01_special_interrogatories_22"
TIMEOUT_S = 120.0


def _run(case: Path, state: Path, *, fault: str = "none", ask: str | None = None, **kw: Any) -> dict[str, Any]:
    briefs: list[str] = kw.pop("briefs", [])

    class Recording(ScriptedModel):
        def call(self, idem_key: str, request: dict[str, Any]) -> Any:
            briefs.append(str(request["brief"]))
            return super().call(idem_key, request)

    def make(the_ask: str, kept: Any) -> ScriptedModel:
        return Recording(case, ask=the_ask, kept=kept, fault=fault)

    return run_case(case, state, make, ask=ask, timeout_s=TIMEOUT_S, **kw)


class FakeCtx:
    """Just enough Ctx for the tools and the page reader: reads from a dict, keeps in memory."""

    def __init__(self, page_texts: dict[int, str | None], *, image_error: bool = False) -> None:
        self.page_texts = page_texts
        self.image_error = image_error
        self.store: dict[str, bytes] = {}

    def result_of(self, step_id: str) -> Any:
        return {"matter": "M", "files": [{"id": "f1", "name": "x.pdf", "pages": len(self.page_texts)}]}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == pages.PAGE_TEXT:
            return {"text": self.page_texts[query["page"]]}
        if self.image_error:
            raise KeyError("the Doorway has no image")
        return {"data_b64": base64.b64encode(b"img").decode(), "extension": "png"}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        self.store[name] = data
        return {"name": name, "sha256": "0" * 64, "size": len(data)}


# -- P1 --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "names"),
    [
        ("skip_first", "no. 1: the words before its start are not its own heading"),
        ("drop_last", "after no. 21: a request heading follows"),
        ("early_end", "between no. 9 and no. 10"),
    ],
)
def test_p1_a_number_is_tied_to_its_own_heading_and_words(fault: str, names: str, tmp_path: Path) -> None:
    observed = _run(CASE01, tmp_path, fault=fault)
    assert observed["outcome"] == {"kind": "help", "code": "check_failed"}
    assert observed["attempts"] == 2
    assert any(names in f for f in observed["reading"]["failed"]), observed["reading"]["failed"]


# -- P2 --------------------------------------------------------------------------------------------

_P2_PAGES: served.Pages = {
    1: "1  "
    + "word " * 50
    + "\n2  SPECIAL INTERROGATORY NO. 1:\n3  State each fact that supports your claim that\nFOOT - 1",
    2: None,
    3: "1  the brakes failed, and identify each witness.\n2  SPECIAL INTERROGATORY NO. 2:\n"
    "3  Identify each witness to the INCIDENT.\n" + "4  " + "word " * 50 + "\nFOOT - 3",
}
_P2_REQUESTS = [
    {"number": 1, "page": 1, "start": "State each fact that supports", "end": "identify each witness."},
    {"number": 2, "page": 3, "start": "Identify each witness to the", "end": "to the INCIDENT."},
]


def test_p2_a_request_across_a_scanned_page_is_taken_whole_from_the_transcription() -> None:
    bare = served.read_set(
        {"file": "x", "requests": _P2_REQUESTS, "set_number": 1}, "special_interrogatories", _P2_PAGES
    )
    assert any("runs across scanned page 2" in f for f in bare.failures)
    whole = "State each fact that supports your claim that the brakes failed, and identify each witness."
    given = [{**_P2_REQUESTS[0], "text": whole}, _P2_REQUESTS[1]]
    sr = served.read_set({"file": "x", "requests": given, "set_number": 1}, "special_interrogatories", _P2_PAGES)
    first = sr.result["requests"][0]
    assert sr.failures == [] and first["read_from_scan"] is True and first["text"] == whole


# -- P3 --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "outcome"),
    [("role_in_party", {"kind": "read"}), ("stranger_party", {"kind": "help", "code": "party_unmatched"})],
)
def test_p3_our_client_is_found_in_the_printed_name_and_a_stranger_stops(
    fault: str, outcome: dict[str, Any], tmp_path: Path
) -> None:
    observed = _run(CASE01, tmp_path, fault=fault)
    assert observed["outcome"] == outcome
    if fault == "role_in_party":
        assert [s["file"] for s in observed["reading"]["owed_sets"]] == ["f02"]


# -- P4 --------------------------------------------------------------------------------------------


def test_p4_an_ask_naming_a_paper_not_awaiting_us_asks_about_it(tmp_path: Path) -> None:
    case = tmp_path / "case"
    shutil.copytree(CASES / "02_one_owed_among_three", case)
    key = json.loads((case / "key.json").read_text())
    key["variants"] = [
        {"ask": "the production requests and the admissions", "outcome": {}, "answers": ["f02", "f04"]},
        {"ask": "the production requests", "outcome": {}, "answers": ["f02"]},
    ]
    (case / "key.json").write_text(json.dumps(key))
    both = _run(case, tmp_path / "both", ask=key["variants"][0]["ask"])
    assert both["outcome"] == {"kind": "question", "code": "named_set_not_awaiting"}
    assert both["reading"]["named_not_awaiting"] == [
        {"file": "f04", "set_type": "requests_for_admission", "set_number": 1, "why": "already_answered"}
    ]
    assert _run(case, tmp_path / "one", ask=key["variants"][1]["ask"])["outcome"] == {"kind": "read"}


# -- P5 --------------------------------------------------------------------------------------------


def test_p5_form_item_numbers_are_strings_matched_as_whole_tokens() -> None:
    page = {1: "1  FORM INTERROGATORIES\n2  [X] 1.1   [ ] 2.1   [X] 2.10\n3  [X] 6.1\n" + "word " * 50 + "\nFOOT - 1"}
    a_float = json.loads('{"requests": [{"number": "1.1", "page": 1}, {"number": 2.10, "page": 1}]}')
    assert served.read_set({"file": "f", **a_float, "set_number": 1}, "form_interrogatories", page).failures
    inside = {1: "1  [X] 11.1\n" + "word " * 50 + "\nFOOT - 1"}
    one = {"file": "f", "requests": [{"number": "1.1", "page": 1}], "set_number": 1}
    assert any("not on page 1" in f for f in served.read_set(one, "form_interrogatories", inside).failures)
    good = {"file": "f", "requests": [{"number": "1.1", "page": 1}, {"number": "2.10", "page": 1}], "set_number": 1}
    sr = served.read_set(good, "form_interrogatories", page)
    assert sr.failures == [] and sr.result["form_selection_unverified"] is True
    assert {r["checked_by"] for r in sr.result["requests"]} == {"agent"}


# -- P6 --------------------------------------------------------------------------------------------


def _clear(state: Path, job_id: int, clearance: str) -> None:
    st = store.Store(state / "state.db")
    help_id = int(
        st.conn.execute("SELECT id FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,)).fetchone()[0]
    )
    payload = {"type": "help_clear", "clearance": clearance, "help": help_id}
    signals.receive(st, job_id=job_id, idem_key=f"clear-{help_id}", payload=payload, now=SystemClock().now())
    st.close()


def test_p6_a_clearance_accepting_the_reading_becomes_a_flag_and_any_other_is_a_correction(tmp_path: Path) -> None:
    case = CASES / "09_numbering_restarts"
    first = _run(case, tmp_path / "a")
    assert first["outcome"] == {"kind": "help", "code": "numbering_irregular"}
    _clear(tmp_path / "a", first["job_id"], json.dumps({"accept": "as_read", "id": "h-1"}))
    accepted = _run(case, tmp_path / "a", job_id=first["job_id"])
    assert accepted["outcome"] == {"kind": "read"}
    assert accepted["reading"]["numbering_accepted_as_read"] == "h-1"

    briefs: list[str] = []
    again = _run(case, tmp_path / "b")
    _clear(tmp_path / "b", again["job_id"], "run 2 is the damages interrogatories")
    corrected = _run(case, tmp_path / "b", job_id=again["job_id"], briefs=briefs)
    assert any("run 2 is the damages interrogatories" in b for b in briefs)
    assert corrected["outcome"] == {"kind": "help", "code": "numbering_irregular"}


# -- P7 --------------------------------------------------------------------------------------------


# Two pleading pages, the second request's words broken across the page end.
_FILLER = "word " * 45
_BROKEN: served.Pages = {
    1: f"1  {_FILLER}\n2  SPECIAL INTERROGATORY NO. 1:\n3  State the name of each witness.\n"
    "4  SPECIAL INTERROGATORY NO. 2:\n5  For each HEALTH CARE PROVIDER, state: (a) the provi-\nFOOT - 1",
    2: f"1  der's name and address; and (b) the dates of treatment.\n2  {_FILLER}\nFOOT - 2",
}


def test_p7_each_page_is_shown_as_its_slice_of_the_text_code_searches() -> None:
    shown = pages.shown(_BROKEN)
    # What the agent sees at the end of page 1 is an anchor code finds, so the request reads cleanly.
    end_of_page = " ".join(str(shown[1]).split()[-3:])
    requests = [
        {"number": 1, "page": 1, "start": "State the name of", "end": "of each witness."},
        {"number": 2, "page": 1, "start": "For each HEALTH CARE", "end": "dates of treatment."},
    ]
    sr = served.read_set({"file": "f", "requests": requests, "set_number": 1}, "special_interrogatories", _BROKEN)
    assert sr.failures == []
    assert end_of_page == "(a) the provi"
    early = [requests[0], {**requests[1], "end": end_of_page}]
    cut = served.read_set({"file": "f", "requests": early, "set_number": 1}, "special_interrogatories", _BROKEN)
    assert not any("end anchor not found" in f for f in cut.failures)  # found; the leftover words then fail the gap


def test_p7_a_page_whose_text_is_only_a_stamp_is_shown_as_a_scan() -> None:
    ctx = FakeCtx({1: "RECEIVED\nDEC 01 2026\n"})
    assert pages.read_file_pages(ctx, "M", "f1", 1) == {1: None}  # type: ignore[arg-type]
    tools.TOOLS[1].run(ctx, {"file": "f1", "first": 1, "last": 1})  # type: ignore[arg-type]
    shown = json.loads(ctx.store["f1-pages-1-1.json"])
    assert shown["pages"][0]["text"] is None and "page_image" in shown["pages"][0]["note"]


# -- P8 --------------------------------------------------------------------------------------------


def test_p8_a_missing_caption_is_a_failed_check() -> None:
    assert served.read_caption(None, None)[1]


def test_p8_a_stated_count_given_as_digits_is_honoured() -> None:
    requests = [{"number": 1, "page": 1, "start": "State the name of", "end": "of each witness."}]
    stated = {"file": "f", "requests": requests, "set_number": 1, "stated_count": "2"}
    one_page = {1: _BROKEN[1].split("4  SPECIAL")[0] + "FOOT - 1"}
    sr = served.read_set(stated, "special_interrogatories", one_page)
    assert sr.failures == [] and sr.irregular == "the paper states 2 requests and 1 were read"
    assert served.read_set({**stated, "stated_count": "1"}, "special_interrogatories", one_page).irregular == ""


def test_p8_already_answered_only_when_the_named_response_matches_the_set() -> None:
    served_set = {
        "file": "a",
        "propounded_by": "TESSALY FREIGHT, INC.",
        "propounded_to": "ROWAN PELL",
        "set_type": "requests_for_admission",
        "set_number": 1,
    }
    wrong = {
        "file": "r",
        "is_response": True,
        "propounded_by": "ROWAN PELL",
        "propounded_to": "TESSALY FREIGHT, INC.",
        "set_type": "requests_for_admission",
        "set_number": 2,
    }
    finding = {"candidates": [{**served_set, "response_file": "r"}, wrong], "sets": [], "ask_names": []}
    survey = {
        "our_client": "Rowan Pell",
        "parties": [{"name": "Tessaly Freight, Inc.", "role": "defendant"}],
        "files": [{"id": "a"}, {"id": "r"}],
    }
    rows = reading._candidates(finding, survey).rows
    assert rows[0]["owed"] is True and rows[0]["response_on_matter"] is False
    finding["candidates"][1] = {**wrong, "set_number": 1}
    rows = reading._candidates(finding, survey).rows
    assert rows[0]["owed"] is False and rows[0]["not_owed_because"] == "already_answered"


def test_p8_a_doorway_error_on_a_page_image_is_a_tool_error() -> None:
    with pytest.raises(ToolError):
        tools.TOOLS[2].run(FakeCtx({1: None}, image_error=True), {"file": "f1", "page": 1})  # type: ignore[arg-type]


def test_p8_a_party_on_the_caption_and_missing_from_the_record_is_listed() -> None:
    cap = {"plaintiffs": ["ROWAN PELL"], "defendants": ["TESSALY FREIGHT, INC.", "MARLOW QUINCE"]}
    record = [{"name": "Rowan Pell", "role": "plaintiff"}, {"name": "Tessaly Freight, Inc.", "role": "defendant"}]
    assert served.differences(cap, record) == [{"role": "defendant", "record": None, "court": "MARLOW QUINCE"}]
