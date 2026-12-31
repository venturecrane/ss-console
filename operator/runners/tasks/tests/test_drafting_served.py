"""Release 3: discovery to the other side, and responses to the sets SMD names.

The falsifiers, each from the 2026-11-19 requests (every value invented):

1. "Draft discovery to send to the defense" ran 32 minutes, paid, then failed
   ``party_unknown``. Now "the defense" is every defendant on the caption, the
   plan is made just after preflight, and its stops end the task before the
   estimate and the transcription.
2. "The defense's expert" and "defense counsel" never mean every defendant.
3. A request naming no kind of set takes the firm's default sets (a firm
   input, never a constant), else fails ``request_incomplete`` before spend.
4. A response task reads only SMD's ``served.json``: none yet is
   ``served_unknown`` before spend, with the frozen rules for SMD's page; a set
   type outside the closed list is ``served_other_set``; anything malformed is
   ``served_invalid``.
5. One document per set the Operator drafts, each composed with that set's
   verbatim requests; the delivered task lists every served set as filed or
   being prepared by us.
6. The responses' numbering is checked in code before filing: a gap, a double
   response or a count off the served set's holds the task.
7. What worked still works: a set request naming its parties and sets plans as
   before, and a frozen plan resumes without planning again.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from drafting_testkit import CAPTION, make_inputs, seat_with, standard_docs
from tasks.drafting import outcome, parties, served, sets
from tasks.drafting import review as review_mod
from test_drafting_review import Client

DELTA, CITY = "DELTA EXAMPLE CORPORATION", "CITY OF EXAMPLETOWN"
DEFENSE = "Please draft discovery to send to the defense on this one.\n\nThanks"
DEFAULTS = {"sets": ["special_interrogatories", "requests_for_production", "requests_for_admission"]}
SROG, RFP, RFA = "Special Interrogatories", "Requests for Production", "Requests for Admission"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path):
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _record(*others: str) -> dict:
    return {
        "case_number": "CV-0001",
        "court": "Superior Court",
        "county": "Exampletown",
        "parties": [{"side": "client", "name": "Gamma Example"}, *({"side": "other", "name": o} for o in others)],
        "attorney_email": "",
    }


def _two_defendants():
    cap = json.dumps({**CAPTION, "defendants": [DELTA, CITY]})
    return Client(caption=[cap]), seat_with(
        standard_docs(), record=_record("Delta Example Corporation", "City of Exampletown")
    )


# ---- 2. "the defense" and its look-alikes ---------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Please draft discovery to send to the defense.", "Serve these on the defence", "propound to the defense today"],
)
def test_the_defense_means_every_defendant(text):
    assert parties._DEFENSE.search(text)
    assert parties.resolve(text, [DELTA, CITY]).planned == [DELTA, CITY]


@pytest.mark.parametrize(
    "text",
    [
        "Draft RFAs to Delta Example Corporation on the defense of immunity",
        "Draft SROGs; focus on the defense of comparative fault",
        "Draft RFAs to the defense firm",
        "Draft RFPs, the defense has refused to produce",
        "Draft RFAs like the ones in the defense in the other case",
    ],
)
def test_the_defense_outside_a_sending_phrase_or_beside_a_named_party_never_widens(text):
    """FALSIFIER (review, 11-19): each of these planned BOTH defendants."""
    try:
        got = parties.resolve(text, [DELTA, CITY]).planned
    except parties.PartyUnknown:
        return  # names none of several: stops for SMD, never every defendant
    assert got != [DELTA, CITY], got


NESTED = ["ALDO BRENT QUILL EXAMPLE", "QUILL EXAMPLE", "DOES 1-25"]


def test_a_defendant_whose_name_sits_inside_another_is_two_parties():
    """FALSIFIER (the 11-19 replay): one defendant's whole name inside the
    other's was read as one party, so three sets drafted to nobody."""
    got = parties.resolve("Please draft discovery to send to the defense.", NESTED)
    assert got.planned == ["ALDO BRENT QUILL EXAMPLE", "QUILL EXAMPLE"]
    found = [sets.Unit(k, label) for k, label, _pat in sets.VARIANTS]
    assert len(parties.plan_units(found, got.planned)) == 6


def test_an_aka_or_dba_pair_is_one_party():
    for pair in (["ZETA EXAMPLE aka ZETTA EXAMPLE", "ZETTA EXAMPLE", "CITY OF EXAMPLETOWN"],
                 ["OMEGA EXAMPLE dba OMEGA PLUMBING", "OMEGA PLUMBING", "CITY OF EXAMPLETOWN"]):  # fmt: skip
        got = parties.resolve("Please draft discovery to send to the defense.", pair)
        assert len(got.planned) == 2 and got.planned[1] == "CITY OF EXAMPLETOWN", (pair, got.planned)


def test_the_backstop_never_plans_fewer_parties_than_the_caption_names(monkeypatch):
    """A forced mismatch (a de-duplication that drops one) stops for SMD; it never drafts the wrong scope."""
    monkeypatch.setattr(parties, "_whole", lambda values, record=(): [values[0]])
    with pytest.raises(parties.PartyUnknown, match="the caption names 2, the plan found 1"):
        parties.resolve("Please draft discovery to send to the defense.", NESTED)


def test_the_defense_when_our_client_is_a_defendant_stops_for_smd(tmp_path):
    """FALSIFIER: our client defends, so "the defense" is our own side; it must
    never select the plaintiffs."""
    data = tmp_path / "data"
    data.mkdir()
    cap = {
        "fields": {"plaintiffs": [{"value": "ZETA EXAMPLE"}], "defendants": [{"value": "GAMMA EXAMPLE"}]},
        "parties": [{"side": "client", "name": "Gamma Example"}, {"side": "other", "name": "Zeta Example"}],
    }
    (data / "caption.json").write_text(json.dumps(cap))
    (data / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"]}))
    with pytest.raises(parties.PartyUnknown, match="our client is a defendant"):
        parties.served_on(data, tmp_path, "Please draft discovery to send to the defense")


@pytest.mark.parametrize(
    "text",
    [
        "Please answer the defense's expert disclosures with special interrogatories to Delta Example Corporation",
        "Send the RFAs to the defense counsel for Delta Example Corporation",
        "Draft SROGs to Delta Example Corporation; the defense attorneys asked for them",
        "Draft special interrogatories on the defense experts for Delta Example Corporation",
        "Draft RFAs to Delta Example Corporation; copy defense counsel",
    ],
)
def test_the_defense_followed_by_counsel_an_expert_or_a_possessive_is_not_every_defendant(text):
    assert not parties._DEFENSE.search(text) and not parties._EVERY.search(text)
    got = parties.resolve(text, [DELTA, CITY]).planned
    assert len(got) == 1 and parties.same(got[0], DELTA), got


# ---- 3b. a request naming no kind of set ------------------------------------------------------


def test_a_request_naming_a_kind_the_work_kind_does_not_split_never_takes_the_defaults():
    assert sets.names_any_set("Please draft form interrogatories to the defense")
    assert not sets.names_any_set(DEFENSE)
    assert [u.key for u in sets.default_variants({sets.DEFAULTS_KEY: DEFAULTS})] == DEFAULTS["sets"]
    assert sets.default_variants({}) is None


@pytest.mark.parametrize(
    "body, match",
    [
        ({"sets": []}, "one or more"),
        ({"sets": ["form_interrogatories"]}, "is not one of"),
        ({"sets": ["requests_for_admission", "requests_for_admission"]}, "named twice"),
        ({"sets": ["requests_for_admission"], "to": "all"}, "expected exactly"),
    ],
)
def test_the_firm_default_sets_input_is_a_closed_shape(body, match):
    assert any(match in e for e in sets.validate_defaults(body))
    assert sets.default_variants({sets.DEFAULTS_KEY: body}) is None


def test_one_default_set_keeps_its_own_unit_and_instruction():
    plan = parties.plan_units([sets.Unit("requests_for_admission", RFA)], [], keyed=True)
    assert plan == [{"key": "set-1", "variant": "requests_for_admission", "label": RFA}]


# ---- 4. responses: SMD's served.json, or nothing is spent ---------------------------------------


def _set(set_type, n, by, number=1, text=None):
    body = text if text is not None else "\n\n".join(f"REQUEST NO. {i}: Example request {i}." for i in range(1, n + 1))
    return {
        "set_type": set_type,
        "set_number": number,
        "propounding_party": "Delta Example Corporation",
        "responding_party": "Gamma Example",
        "request_count": n,
        "request_text": body,
        "drafted_by": by,
    }


def _write_served(task_dir: Path, sets_: list) -> None:
    (task_dir / served.FILE).write_text(json.dumps({"sets": sets_}))


def test_a_served_file_that_is_not_json_or_has_no_sets_is_invalid(tmp_path):
    (tmp_path / served.FILE).write_text("{not json")
    with pytest.raises(outcome.DraftingFailed, match="^served_invalid: "):
        served.read(tmp_path)
    (tmp_path / served.FILE).write_text(json.dumps({"sets": []}))
    with pytest.raises(outcome.DraftingFailed, match="^served_invalid: "):
        served.read(tmp_path)


def test_a_request_text_path_is_read_from_inside_the_task_dir_only(tmp_path):
    (tmp_path / "srog.txt").write_text("SPECIAL INTERROGATORY NO. 1: IDENTIFY the driver.")
    one = {k: v for k, v in _set("special_interrogatories", 1, "operator").items() if k != "request_text"}
    _write_served(tmp_path, [{**one, "request_text_path": "srog.txt"}])
    assert "IDENTIFY the driver" in served.read(tmp_path)[0].request_text
    _write_served(tmp_path, [{**one, "request_text_path": "../srog.txt"}])
    with pytest.raises(outcome.DraftingFailed, match="^served_invalid: .*inside the task directory"):
        served.read(tmp_path)


# ---- 6. the responses' numbering, in code ----------------------------------------------------


def _responses(label: str, numbers: list[int], restate: bool = True) -> str:
    parts = []
    for n in numbers:
        if restate:
            parts.append(f"{label} NO. {n}:\nExample request {n}.")
        parts.append(f"RESPONSE TO {label} NO. {n}:\nResponding party responds as follows.")
    return "\n\n".join(parts)


SERVED_MAP = {"set-1": {"set_type": "special_interrogatories", "count": 22}}


def _paper(text: str, key: str = "set-1") -> review_mod.Paper:
    return review_mod.Paper(key, "Responses to Special Interrogatories, Set One", text, "plain")


def test_a_clean_response_set_has_no_numbering_finding():
    text = _responses("SPECIAL INTERROGATORY", list(range(1, 23)))
    assert review_mod.response_findings([_paper(text)], SERVED_MAP) == []


@pytest.mark.parametrize(
    "numbers, said",
    [
        ([n for n in range(1, 23) if n != 14], "no response to number 14"),
        ([*range(1, 10), 9, *range(10, 23)], "two or more responses to number 9"),
        ([*range(1, 23), 23], "past the served set's 22"),
        ([2, 1, *range(3, 23)], "out of order"),
    ],
)
def test_a_gap_a_double_response_an_extra_or_the_wrong_order_holds_the_task(numbers, said):
    found = review_mod.response_findings([_paper(_responses("SPECIAL INTERROGATORY", numbers))], SERVED_MAP)
    assert any(said in f.finding for f in found), [f.finding for f in found]
    assert all(f.grade == review_mod.MUST for f in found)


@pytest.mark.parametrize(
    "prose",
    ["Response to this interrogatory will be supplemented.", "RESPONSE TO ALL REQUESTS: responding party objects."],
)
def test_a_prose_line_starting_response_is_not_a_second_response(prose):
    """FALSIFIER (review, 11-19): a body line counted as a second response."""
    text = _responses("SPECIAL INTERROGATORY", list(range(1, 23))).replace(
        "RESPONSE TO SPECIAL INTERROGATORY NO. 3:\nResponding party responds as follows.",
        f"RESPONSE TO SPECIAL INTERROGATORY NO. 3:\nResponding party responds as follows.\n{prose}",
    )
    assert review_mod.response_findings([_paper(text)], SERVED_MAP) == []


def test_a_lettered_subpart_belongs_to_its_number_and_is_no_duplicate():
    """FALSIFIER: "NO. 12(a)" read as a second response to 12."""
    text = _responses("SPECIAL INTERROGATORY", list(range(1, 23))).replace(
        "RESPONSE TO SPECIAL INTERROGATORY NO. 12:\nResponding party responds as follows.",
        "RESPONSE TO SPECIAL INTERROGATORY NO. 12(a):\nPart a.\n\nRESPONSE TO SPECIAL INTERROGATORY NO. 12(b):\nB.",
    )
    assert review_mod.response_findings([_paper(text)], SERVED_MAP) == []


def test_a_restated_request_must_be_the_served_text_word_for_word():
    """The served text is what is answered: a reworded restatement holds."""
    served_text = {i: f"Example request {i}." for i in range(1, 23)}
    m = {"set-1": {**SERVED_MAP["set-1"], "requests": served_text}}
    clean = _responses("SPECIAL INTERROGATORY", list(range(1, 23)))
    assert review_mod.response_findings([_paper(clean)], m) == []
    reworded = clean.replace("NO. 7:\nExample request 7.", "NO. 7:\nA reworded request 7.")
    found = review_mod.response_findings([_paper(reworded)], m)
    assert [f.finding for f in found] == [
        "Responses to Special Interrogatories, Set One: request 7 is not restated as served"
    ]
    spaced = clean.replace("NO. 7:\nExample request 7.", "NO. 7:\nExample   request\n7.")
    assert review_mod.response_findings([_paper(spaced)], m) == []  # whitespace aside


def test_the_code_check_runs_for_a_response_task_through_code_findings():
    text = _responses("SPECIAL INTERROGATORY", [n for n in range(1, 23) if n != 14])
    found = review_mod.code_findings("discovery_response", [_paper(text)], "", "", {}, False, served=SERVED_MAP)
    assert any("number 14" in f.finding and f.grade == review_mod.MUST for f in found)
    assert not any(
        "number 14" in f.finding
        for f in review_mod.code_findings("discovery_response", [_paper(text)], "", "", {}, False)
    )


def test_a_form_set_is_counted_by_its_dotted_numbers():
    nums = ["1.1", "2.1", "2.2", "4.1"]
    text = "\n\n".join(f"RESPONSE TO FORM INTERROGATORY NO. {n}:\nAnswer." for n in nums)
    form = {"set-1": {"set_type": "form_interrogatories", "count": 4}}
    assert review_mod.response_findings([_paper(text)], form) == []
    form["set-1"]["count"] = 5
    assert review_mod.response_findings([_paper(text)], form)


# ---- 5b. end to end: two documents filed, one set with SMD ------------------------------------


def _response_doc(label: str, title: str, n: int) -> str:
    items = "\n\n".join(
        f"{label} NO. {i}:\n\nExample request {i}.\n\nRESPONSE TO {label} NO. {i}:\n\nResponding party responds."
        for i in range(1, n + 1)
    )
    return (
        "| | |\n| --- | --- |\n| GAMMA EXAMPLE, Plaintiff, v. DELTA EXAMPLE CORPORATION, Defendant. | Case No. CV-0001 |\n"
        f"| | **PLAINTIFF GAMMA EXAMPLE'S RESPONSES TO {title}, SET ONE** |\n\n"
        "| | |\n| --- | --- |\n| PROPOUNDING PARTY: | DELTA EXAMPLE CORPORATION |\n| RESPONDING PARTY: | GAMMA EXAMPLE |\n"
        f"| SET NO.: | ONE |\n\n# RESPONSES\n\n{items}\n\nDated: {{{{ATTORNEY: date}}}}\n\n"
        "=== ATTORNEY NOTES ===\n\n## REQUEST BASIS\n\nNone.\n"
    )


class ResponsesClient(Client):
    def __init__(self, *a, by_label: dict[str, str], **kw):
        super().__init__(*a, **kw)
        self.by_label = by_label

    def _answer(self, params):
        system = json.dumps(params.get("system"))
        if "COMPOSE-PROMPT" in system and "REPAIR-PROMPT" not in system:
            user = json.dumps(params.get("messages"))
            for label, text in self.by_label.items():
                if f"draft ONLY the {label}," in user:
                    return text
        return super()._answer(params)


# ---- the lead's follow-ups: codes, the firm input, the reply, the page, the CLI ---------------


def test_the_delivered_verdict_carries_served_sets_and_every_other_verdict_is_unchanged():
    plain = outcome.Verdict("delivered", files=[{"name": "A.docx"}]).to_list()[0]
    assert "served_sets" not in plain
    rows = [{"set": "Responses to Special Interrogatories, Set One", "status": "filed", "document": "A.docx"}]
    assert outcome.Verdict("delivered", served_sets=rows).to_list()[0]["served_sets"] == rows


@pytest.mark.parametrize(
    "body, ok",
    [(DEFAULTS, True), ({"sets": ["form_interrogatories"]}, False), ({"sets": []}, False), ({"to": "all"}, False)],
)
def test_the_firm_schema_accepts_and_validates_discovery_defaults(tmp_path, body, ok):
    from tasks.drafting import firm as firm_mod

    root = make_inputs(tmp_path / "in", **{sets.DEFAULTS_KEY: body})
    if ok:
        assert firm_mod.load(root).data[sets.DEFAULTS_KEY] == body
    else:
        with pytest.raises(firm_mod.DraftingConfigError, match=sets.DEFAULTS_KEY):
            firm_mod.load(root)


SERVED_RUNNER = """
import json, sys, pathlib
jd = pathlib.Path(sys.argv[1])
rows = [{"set": "Responses to Special Interrogatories, Set One", "drafted_by": "operator", "status": "filed",
         "document": "A.docx"},
        {"set": "Responses to Form Interrogatories, Set One", "drafted_by": "smd", "status": "being prepared by us",
         "document": None}]
out = [{"unit": "drafting", "kind": "drafting", "outcome": "delivered", "stage": "file", "reason": None,
        "dollars": 1.0, "document_class": "discovery_response", "folder_id": "folder-9",
        "files": [{"name": "A.docx", "size": 10, "role": "draft"}], "served_sets": rows,
        "proof": {"readback": "confirmed", "files": [{"name": "A.docx", "file_id": "f1", "size": 10,
                  "sha256": "a" * 64}], "review": "passed", "review_cents": 0}}]
(jd / 'verdict.json').write_text(json.dumps(out))
print(json.dumps(out))
"""


def test_the_work_kind_records_the_served_sets_in_the_delivery(tmp_path):
    import test_drafting_work_kind as dl

    work_kind, client = dl._work_kind(tmp_path, script=SERVED_RUNNER)
    dl._submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    sets_ = client.records[-1][2]["delivery"]["served_sets"]
    assert [x["status"] for x in sets_] == ["filed", "being prepared by us"]
    # FALSIFIER (review, 11-19): the owed set had no durable record once delivered.
    owed = [r for r in client.requests if r["action"] == "delivery_proof_alert" and r["code"] == "served_owed"]
    assert [a["detail"] for a in owed] == ["1 owed by SMD: Responses to Form Interrogatories, Set One"]


# ---- 4b. SMD records a set it owed on a delivered response task ---------------------------------

from test_drafting_deliver_by_smd import _ended, _rec, _row, seat  # noqa: E402,F401 - the real broker fixture

FORM = "Responses to Form Interrogatories, Set One"
SROG_SET = "Responses to Special Interrogatories, Set One"


def _delivered_with_owed(seat, owed: list[str]) -> str:
    """A response task delivered by its runner with two files and ``owed`` sets SMD still owes."""
    from tasks.drafting import deliver_by_smd as dbs

    _broker, _client, work_kind, _db, _q = seat
    jid = _ended(seat, "failed")
    dbs.apply(work_kind, dbs.plan(work_kind, jid, _rec(), quiet=True))
    jd = work_kind.task_dir(jid)
    proof = [{"file_id": f["file_id"], "size": f["bytes"], "sha256": f["sha256"]} for f in _rec()["files"]]
    (jd / "verdict.json").write_text(json.dumps([{"outcome": "delivered", "proof": {"files": proof}}]))
    rows = [{"set": SROG_SET, "drafted_by": "operator", "status": "filed", "document": "A.docx"}]
    rows += [{"set": s, "drafted_by": "smd", "status": "being prepared by us", "document": None} for s in owed]
    (jd / "data").mkdir(exist_ok=True)
    served.write_outcomes(jd / "data", rows)
    return jid


HAND = {"folder_id": "folder-0101", "files": [{"file_id": "file-form", "name": "Form Responses.docx", "bytes": 9000,
                                             "sha256": "c" * 64}]}  # fmt: skip


TELL = f'tell the attorney: {FORM} filed as "Form Responses.docx"'


def _owed_alerts(client) -> list[str]:
    return [r["detail"] for r in client.requests if r.get("code") == "served_owed"]


def test_smd_records_an_owed_set_on_a_delivered_task_proof_first_and_marks_it_filed(seat):
    from tasks.drafting import deliver_by_smd as dbs

    broker, client, work_kind, _db, _q = seat
    jid = _delivered_with_owed(seat, [FORM])
    p = dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=False)
    assert p["reply"] == f'{FORM}: filed as "Form Responses.docx".'
    dbs.apply_set(work_kind, p)
    row = _row(broker, jid)
    assert row["state"] == "delivered"
    delivery = json.loads(row["delivery_json"])
    assert [f["name"] for f in delivery["files"]][-1] == "Form Responses.docx" and len(delivery["files"]) == 3
    assert [x["file_id"] for x in broker.drafting.ledger.proven_files(jid)][-1] == "file-form"
    filed = delivery["served_sets"][1]
    assert filed["status"] == "filed" and filed["told"] is False and filed["recorded_at"]
    rows = json.loads((work_kind.task_dir(jid) / "data" / served.OUTCOMES).read_text())["sets"]
    assert rows[1]["status"] == "filed" and rows[1]["document"] == "Form Responses.docx"
    with pytest.raises(dbs.Refused, match="already filed"):
        dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=True)


def test_an_smd_filed_set_stays_owed_until_the_attorney_is_told(seat):
    """FALSIFIER (final review, 11-19): the attorney was told "being prepared
    by us"; a filed set with no note to him was closed and he never heard."""
    from tasks.drafting import deliver_by_smd as dbs

    broker, client, work_kind, _db, _q = seat
    land = "Responses to Demands for Inspection of Land, Set One"
    jid = _delivered_with_owed(seat, [FORM, land])
    with pytest.raises(dbs.Refused, match="not filed yet"):
        dbs.plan_told(work_kind, jid, FORM)
    dbs.apply_set(work_kind, dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=False))
    assert _owed_alerts(client) == [f"2 owed by SMD: {TELL}; {land}"]
    dbs.apply_told(work_kind, dbs.plan_told(work_kind, jid, FORM))
    assert json.loads(_row(broker, jid)["delivery_json"])["served_sets"][1]["told"] is True
    with pytest.raises(dbs.Refused, match="already marked told"):
        dbs.plan_told(work_kind, jid, FORM)


def test_a_set_still_owed_after_one_is_recorded_pages_again(seat):
    from tasks.drafting import deliver_by_smd as dbs

    _broker, client, work_kind, _db, _q = seat
    other = "Responses to Demands for Inspection of Land, Set One"
    jid = _delivered_with_owed(seat, [FORM, other])
    dbs.apply_set(work_kind, dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=True))
    assert _owed_alerts(client) == [f"2 owed by SMD: {TELL}; {other}"]


def test_a_file_id_already_on_the_task_is_refused(seat):
    from tasks.drafting import deliver_by_smd as dbs

    _broker, _client, work_kind, _db, _q = seat
    jid = _delivered_with_owed(seat, [FORM])
    dup = json.loads(json.dumps(HAND))
    dup["files"][0]["file_id"] = _rec()["files"][0]["file_id"]
    with pytest.raises(dbs.Refused, match="is already filed on task"):
        dbs.plan_set(work_kind, jid, dup, FORM, quiet=True)


def test_a_rerun_finishes_a_set_whose_local_copy_did_not_land(seat, monkeypatch):
    """FALSIFIER: the ledger took the set and the task's own copy failed; a
    rerun refused "already filed" and the local outcomes stayed wrong."""
    from tasks.drafting import deliver_by_smd as dbs
    from tasks.drafting import served_deliver

    broker, _client, work_kind, _db, _q = seat
    jid = _delivered_with_owed(seat, [FORM])
    p = dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=True)
    real = served_deliver.served_mod.write_outcomes

    def lost(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(served_deliver.served_mod, "write_outcomes", lost)
    with pytest.raises(OSError):
        dbs.apply_set(work_kind, p)
    monkeypatch.setattr(served_deliver.served_mod, "write_outcomes", real)
    again = dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=True)
    assert again["finish"] is True
    dbs.apply_set(work_kind, again)
    rows = json.loads((work_kind.task_dir(jid) / "data" / served.OUTCOMES).read_text())["sets"]
    assert rows[1]["status"] == "filed"
    assert len(json.loads(_row(broker, jid)["delivery_json"])["files"]) == 3  # nothing recorded twice


def test_a_set_on_a_task_not_delivered_or_not_owed_is_refused(seat):
    from tasks.drafting import deliver_by_smd as dbs

    _broker, _client, work_kind, _db, _q = seat
    jid = _ended(seat, "failed")
    with pytest.raises(dbs.Refused, match="records a set owed on a delivered task"):
        dbs.plan_set(work_kind, jid, json.loads(json.dumps(HAND)), FORM, quiet=True)
    jid2 = _delivered_with_owed(seat, [FORM])
    with pytest.raises(dbs.Refused, match="has no served set"):
        dbs.plan_set(work_kind, jid2, json.loads(json.dumps(HAND)), "Responses to Something Else, Set Two", quiet=True)


def test_smds_page_for_a_stop_before_spend_says_what_to_do_and_counts_the_frozen_rules(tmp_path):
    import test_task_notes as tjn
    from tasks import task_notes

    work_kind, client = tjn._work_kind(tmp_path)
    jid = tjn.TASK
    tjn.dl._submit(work_kind, client, jid)
    (work_kind.tasks / jid).mkdir(parents=True, exist_ok=True)
    rules = {"rules": [{"id": "a"}, {"id": "b"}]}
    (work_kind.tasks / jid / served.STOP_NOTE).write_text(
        json.dumps({"code": "served_unknown", "wording_rules": rules})
    )
    client.rows[jid] = {"state": "failed", "reason": "served_unknown: SMD has not named the served sets", "attempt": 1}
    task_notes.tell(work_kind, jid, why="t")
    (alert,) = tjn._alerts(client)
    assert alert["detail"] == (
        "failed (failed): served_unknown: SMD has not named the served sets; next: name the served sets "
        "(tasks.drafting.served write), then resume (smd-needs.json, 2 rules); " + task_notes.NOT_TOLD
    )
    nxt = alert["detail"].split("; next: ")[1].split("; the requester")[0]
    assert len(nxt) <= 90, nxt
    # A long reason (a party list) is cut so the next line still fits the broker's 300 characters.
    client.rows[jid] = {"state": "failed", "reason": "party_unknown: " + "Example Party; " * 40, "attempt": 3}
    task_notes.tell(work_kind, jid, why="t")
    long = tjn._alerts(client)[-1]["detail"]
    assert len(long) <= task_notes.ALERT_MAX and "; next: name the parties" in long, long
    client.rows[jid] = {"state": "failed", "reason": "gate_refused: x", "attempt": 2}
    task_notes.tell(work_kind, jid, why="t")
    assert "next:" not in tjn._alerts(client)[-1]["detail"]  # every other stop's page is unchanged


JID = "01DRAFTJ0B000000000000000A"


class _Broker:
    def __init__(self, state: str = "failed") -> None:
        self.state, self.asked = state, []

    def _request(self, req):
        self.asked.append(req)
        if req["action"] == "drafting_task_status":
            return {"job": {"state": self.state}}
        return {"ok": True}


def _cli_task(tmp_path, monkeypatch, cls="discovery_response"):
    from tasks.drafting import served_cli

    run = tmp_path / "run"
    jd = run / "drafting-tasks" / JID
    (jd / "data").mkdir(parents=True)
    (jd / "job.json").write_text(json.dumps({"document_class": cls}))
    (jd / "data" / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"]}))
    monkeypatch.setenv(served_cli.RUN_DIR_ENV, str(run))
    src = tmp_path / "staff"
    src.mkdir()
    (src / "srog.txt").write_text("SPECIAL INTERROGATORY NO. 1: IDENTIFY the driver.")
    one = {**served_cli.template()["sets"][0], "propounding_party": "Delta Example Corporation",
           "responding_party": "Gamma Example", "request_text_path": "srog.txt"}  # fmt: skip
    (src / "served.json").write_text(json.dumps({"sets": [one]}))
    return jd, src, one


def test_the_cli_writes_a_validated_served_file_and_names_the_resume(tmp_path, monkeypatch, capsys):
    jd, src, one = _cli_task(tmp_path, monkeypatch)
    assert served.main(["template", JID]) == 0 and json.loads(capsys.readouterr().out)["sets"]
    assert served.main(["write", JID, "--from", str(src / "served.json")], client=_Broker()) == 0
    said = capsys.readouterr().out
    assert "Responses to Special Interrogatories, Set One: 1 requests, the Operator drafts it" in said
    assert f"python -m tasks.drafting.served resume {JID}" in said
    assert "IDENTIFY the driver" in served.read(jd)[0].request_text  # inlined: the task dir needs nothing else
    assert oct((jd / served.FILE).stat().st_mode & 0o777) == "0o644"
    (src / "bad.json").write_text(json.dumps({"sets": [{**one, "set_type": "requests_for_inspection_of_land"}]}))
    with pytest.raises(SystemExit, match="served_other_set"):
        served.main(["write", JID, "--from", str(src / "bad.json")], client=_Broker())
    assert served.main(["show", JID]) == 0 and "1 requests" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="not a task id"):
        served.main(["show", "../../etc"])


def test_the_cli_resolves_a_source_named_by_file_name_to_the_documents_id(tmp_path, monkeypatch):
    """2026-11-30: hand files carried no source, so the caption stage could not
    find the served paper. SMD may name it by file name; write stores its id."""
    jd, src, one = _cli_task(tmp_path, monkeypatch)
    name = "Respondent's Special Interrogatories, Set One.pdf"
    rows = [{"id": "d42", "name": name}, {"id": "d43", "name": "ER Record.pdf"}]
    (jd / "data" / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    (src / "named.json").write_text(json.dumps({"sets": [{**one, "source": name.upper()}]}))
    assert served.main(["write", JID, "--from", str(src / "named.json")], client=_Broker()) == 0
    assert served.read(jd)[0].source == "d42"
    (src / "by-id.json").write_text(json.dumps({"sets": [{**one, "source": "d43"}]}))
    assert served.main(["write", JID, "--from", str(src / "by-id.json")], client=_Broker()) == 0
    assert served.read(jd)[0].source == "d43"  # an id stays as given
    (src / "none.json").write_text(json.dumps({"sets": [{**one, "source": "Nothing Like It.pdf"}]}))
    with pytest.raises(SystemExit, match="names no document"):
        served.main(["write", JID, "--from", str(src / "none.json")], client=_Broker())
    assert served.read(jd)[0].source == "d43"  # refused: nothing written


@pytest.mark.parametrize("state", ["running", "delivered"])
def test_the_cli_refuses_a_running_or_delivered_task(tmp_path, monkeypatch, state):
    _jd, src, _one = _cli_task(tmp_path, monkeypatch)
    for verb in (["write", JID, "--from", str(src / "served.json")], ["resume", JID, "--why", "x", "--by", "pat"]):
        with pytest.raises(SystemExit, match=f"is {state}"):
            served.main(verb, client=_Broker(state))


def test_the_cli_refuses_a_task_that_is_not_discovery_responses(tmp_path, monkeypatch):
    _jd, src, _one = _cli_task(tmp_path, monkeypatch, cls="discovery_set")
    with pytest.raises(SystemExit, match="not discovery responses"):
        served.main(["write", JID, "--from", str(src / "served.json")], client=_Broker())


def test_the_cli_never_writes_through_a_link_the_runner_planted(tmp_path, monkeypatch):
    jd, src, _one = _cli_task(tmp_path, monkeypatch)
    outside = tmp_path / "outside.txt"
    outside.write_text("root's file")
    (jd / served.FILE).symlink_to(outside)
    with pytest.raises(SystemExit, match="is a link"):
        served.main(["write", JID, "--from", str(src / "served.json")], client=_Broker())
    assert outside.read_text() == "root's file"


def test_the_cli_replan_replaces_a_frozen_plan_until_a_document_is_composed(tmp_path, monkeypatch, capsys):
    jd, src, one = _cli_task(tmp_path, monkeypatch)
    data = jd / "data"
    (data / served.PLAN).write_text(json.dumps({"sets": []}))
    (data / "state.json").write_text(json.dumps({"units": [{"key": "set-1"}], "plan": {"status": "done"}}))
    args = ["replan", JID, "--from", str(src / "served.json"), "--by", "smd", "--why", "the count was wrong"]
    assert served.main(args, client=_Broker()) == 0
    assert json.loads((data / served.PLAN).read_text())["sets"][0]["request_count"] == 1
    assert "units" not in json.loads((data / "state.json").read_text())
    from tasks.drafting import served_cli

    rec = json.loads((data / served_cli.REPLANS).read_text().splitlines()[-1])
    assert rec["by"] == "smd" and rec["why"] == "the count was wrong"
    (data / "state.json").write_text(json.dumps({"set-1:compose": {"status": "done"}}))
    with pytest.raises(SystemExit, match="has composed a document"):
        served.main(args, client=_Broker())


def test_the_cli_takes_the_daemons_environment_in_a_bare_root_shell(tmp_path, monkeypatch):
    """FALSIFIER (final review, 11-19): from `fly ssh console` the socket and
    run dir were unset, so write, replan and resume failed."""
    from tasks.drafting import served_cli

    proc = tmp_path / "proc"
    (proc / "42").mkdir(parents=True)
    (proc / "42" / "cmdline").write_bytes(b"/opt/tasks/.venv/bin/python\0-m\0tasks.daemon\0")
    env = f"{served_cli.SOCKET_ENV}=/run/broker.sock\0{served_cli.RUN_DIR_ENV}=/run/x\0SECRET=s\0".encode()
    (proc / "42" / "environ").write_bytes(env)
    for name in (*served_cli.ENV, "SECRET"):
        monkeypatch.delenv(name, raising=False)
    served_cli.load_daemon_env(proc)
    import os

    assert os.environ[served_cli.SOCKET_ENV] == "/run/broker.sock" and os.environ[served_cli.RUN_DIR_ENV] == "/run/x"
    assert "SECRET" not in os.environ  # by name only
    assert served_cli.task_dir_for(JID) == Path("/run/x/drafting-tasks") / JID


def test_the_cli_replan_refuses_a_data_dir_that_is_a_link(tmp_path, monkeypatch):
    jd, src, _one = _cli_task(tmp_path, monkeypatch)
    real = tmp_path / "elsewhere"
    (jd / "data").rename(real)
    (jd / "data").symlink_to(real)
    args = ["replan", JID, "--from", str(src / "served.json"), "--by", "smd", "--why", "x"]
    with pytest.raises(SystemExit, match="not the task's own data directory"):
        served.main(args, client=_Broker())


def test_the_cli_resume_asks_the_broker_with_a_reason(tmp_path, monkeypatch):
    _cli_task(tmp_path, monkeypatch)
    b = _Broker()
    with pytest.raises(SystemExit):  # a resume names who took it (2026-12-02)
        served.main(["resume", JID, "--why", "named the sets"], client=b)
    assert served.main(["resume", JID, "--why", "named the sets", "--by", "pat"], client=b) == 0
    assert b.asked[-1] == {"action": "drafting_task_resume", "task_id": JID, "reason": "named the sets", "by": "pat"}


@pytest.mark.parametrize(
    "label_text",
    [
        "RESPONSE TO SPECIAL INTERROGATORY NO. {n}:",  # the default labels
        "Response No. {n}:",  # a firm that labels responses briefly
        "RESPONSE TO SPECIALLY PREPARED INTERROGATORY NO. {n}:",
        "RESPONSE:",  # unnumbered, under the restated request
    ],
)
def test_the_numbering_check_is_tolerant_of_the_label_and_strict_on_the_numbers(label_text):
    def doc(numbers):
        return "\n\n".join(
            f"SPECIAL INTERROGATORY NO. {n}:\nExample.\n\n{label_text.format(n=n)}\nAnswer." for n in numbers
        )

    m = {"set-1": {"set_type": "special_interrogatories", "count": 5}}
    assert review_mod.response_findings([_paper(doc([1, 2, 3, 4, 5]))], m) == []
    assert review_mod.response_findings([_paper(doc([1, 2, 4, 5]))], m)  # a gap still holds
