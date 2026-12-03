"""The quality check stops holding a draft on what code can repair or answer.

Eleven real discovery requests (10-08 to 12-01) ended with a draft that
failed its own audit after its repairs, so a person drafted by hand. Three
changes, each with a falsifier here:

1. Code repairs a response's restatements, and settles
   the audit rows it can answer exactly (``repair_code``): a restatement off
   the served request only in case, spacing or punctuation is set back to it
   (never one with a word changed), a NOT_VERBATIM or MISSING_ITEM row code
   finds untrue is settled (a heading with nothing under it is no response). Before, both went to the
   model and, unrepaired, held the job.
2. A model repair is handed only the requests its findings sit on and can
   change only those (``repair_items``). Before, a set's whole section went
   and came back, and a request the model reworded unasked was read again.
3. A quotation inside a restated served request is the other side's words,
   not a quotation of our record (``audit_accept.unquote_served``).

Every name, number and sentence is invented.
"""

from __future__ import annotations

import json

from jobs.drafting import asked, audit_accept, newfacts, repair_budget, repair_code, repair_items
from test_drafting_served import ResponsesClient, _response_doc, _set
from test_drafting_uncoded_rule_stop import _checker, _run, pricing

__all__ = ["_checker", "pricing"]  # fixtures, used by name

SPECIAL = "special_interrogatories"
LABEL = "SPECIAL INTERROGATORY"
SERVED = {
    "set_type": SPECIAL,
    "count": 3,
    "requests": {
        1: "State the date of the INCIDENT.",
        2: "IDENTIFY each witness to the INCIDENT, including: (a) name; (b) address.",
        3: "Describe each injury YOU claim.",
    },
}


def _doc(restated: dict[int, str], headings: dict[int, int] | None = None) -> str:
    heads = headings or {}
    return "# RESPONSES\n\n" + "\n\n".join(
        f"**{LABEL} NO. {n}:**\n{t}\n\n**RESPONSE TO {LABEL} NO. {heads.get(n, n)}:**\nResponding party responds."
        for n, t in restated.items()
    )


# ---- 1. code repairs and settles ---------------------------------------------------------------


def test_a_restatement_off_only_in_case_spacing_or_punctuation_is_set_back_keeping_its_lines():
    doc = _doc(
        {
            1: "State the date of the incident",
            2: "IDENTIFY each witness to the INCIDENT, including:\n(a) name;  (b) address",
            3: "Describe each injury YOU claim.",
        }
    )
    out, fixed = repair_code.restore(doc, SERVED)
    assert fixed == [1, 2]
    assert "State the date of the INCIDENT." in out
    assert "including:\n(a) name;  (b) address." in out  # its own line break and spacing kept
    assert repair_code.restore(out, SERVED) == (out, [])  # idempotent


def test_a_restatement_with_a_word_added_dropped_or_changed_is_never_rewritten():
    """2026-12-02 review: the served request says NOT; the draft dropped it
    and admits. Set back, the document would admit the opposite. FALSIFIER: a
    similarity threshold, which set this one back."""
    served = {
        "set_type": "requests_for_admission",
        "count": 1,
        "requests": {1: "Admit that YOU were NOT wearing a seatbelt."},
    }
    doc = "# RESPONSES\n\nREQUEST FOR ADMISSION NO. 1:\nAdmit that YOU were wearing a seatbelt.\n\nRESPONSE TO REQUEST FOR ADMISSION NO. 1:\nAdmit.\n"
    assert repair_code.restore(doc, served) == (doc, [])
    doc2 = _doc({1: "Describe each injury YOU claim.", 2: "Something else entirely.", 3: SERVED["requests"][3]})
    assert repair_code.restore(doc2, SERVED) == (doc2, [])


def test_a_response_heading_numbered_for_another_request_is_never_renumbered_and_is_a_gap():
    """2026-12-02 review: the answer under "NO. 3" may be request 3's. FALSIFIER:
    renumber it to the request above, and request 3's answer reads as 2's."""
    doc = _doc({n: t for n, t in SERVED["requests"].items()}, headings={2: 3})
    assert not hasattr(repair_code, "align")
    assert repair_code.restore(doc, SERVED) == (doc, [])
    g = asked.gaps(doc, SERVED)
    assert g is not None and g.missing == ("2",)


def test_a_heading_with_nothing_under_it_is_not_a_response():
    """2026-12-02 review. FALSIFIER: count headings, and a blank response
    settles the model's MISSING_ITEM row and is delivered."""
    doc = _doc(dict(SERVED["requests"])).replace(
        f"RESPONSE TO {LABEL} NO. 2:**\nResponding party responds.", f"RESPONSE TO {LABEL} NO. 2:**\n\n"
    )
    assert repair_code.answered(doc, SPECIAL) == [1, 3]
    out, done = repair_code.settle(_audit("- `SI 2` | MISSING_ITEM | blank"), doc, SERVED)
    assert done == [] and "| MISSING_ITEM |" in out
    g = asked.gaps(doc, SERVED)
    assert g is not None and g.missing == ("2",)


def _audit(*rows: str) -> str:
    return "# Audit v1\n\nTallies: {}\n\n## AUDIT: RESPONSES\n\n" + "\n".join(rows) + "\n"


def test_rows_code_answers_exactly_are_settled_and_the_rest_stand():
    doc = _doc({1: SERVED["requests"][1], 2: "A reworded request two.", 3: SERVED["requests"][3]})
    audit = _audit(
        "- `SI 1: restated` | NOT_VERBATIM | not the served words",
        "- `SI 2: restated` | NOT_VERBATIM | not the served words",
        "- `SI 3` | MISSING_ITEM | no response",
        "- `SI 1: the date` | INVENTED | no source",
    )
    out, done = repair_code.settle(audit, doc, SERVED)
    assert done == [("NOT_VERBATIM", 1), ("MISSING_ITEM", 3)]
    from jobs.drafting import repair_guard

    left = [(f[1], f[2]) for f, _ in repair_guard.rows(out)]
    assert left == [(2, "NOT_VERBATIM"), (1, "INVENTED")]  # a real drift and a content finding stand


def test_a_missing_response_is_never_settled_and_a_form_set_is_left_to_its_own_lane():
    doc = _doc({1: SERVED["requests"][1], 2: SERVED["requests"][2]})
    out, done = repair_code.settle(_audit("- `SI 3` | MISSING_ITEM | no response"), doc, SERVED)
    assert done == [] and "| MISSING_ITEM |" in out
    form = {**SERVED, "set_type": "form_interrogatories"}
    assert not repair_code.applies(form) and repair_code.restore(doc, form) == (doc, [])


# ---- 3. the other side's quotations --------------------------------------------------------------


def test_a_quotation_inside_a_served_request_is_not_checked_against_our_record():
    served = {1: 'IDENTIFY each DOCUMENT that states "the floor was wet at the time of the INCIDENT" in full.'}
    doc = 'NO. 1: IDENTIFY each DOCUMENT that states "the floor was wet at the time of the INCIDENT" in full.'
    assert '"the floor' not in audit_accept.unquote_served(doc, served)
    ours = 'Responding party states that the ER note reads "the floor was dry and clean when inspected".'
    assert audit_accept.unquote_served(ours, served) == ours  # our quotation of the record is checked as before
    assert audit_accept.unquote_served(doc, None) == doc


def test_the_served_wording_quoted_as_testimony_is_still_checked_against_our_record():
    """The review's input (2026-12-02): a response presents the served
    request's quoted words as what a witness said. Only a WHOLE restated
    request loses its marks. FALSIFIER: unquote any 20+ character span found
    inside a served request (the first build)."""
    served = {1: 'IDENTIFY each DOCUMENT that states "the floor was wet at the time of the INCIDENT" in full.'}
    said = 'At deposition the manager testified "the floor was wet at the time of the INCIDENT" and left.'
    assert audit_accept.unquote_served(said, served) == said
    record = 'The incident report reads: "the floor was wet at the time of the INCIDENT".'
    assert audit_accept.unquote_served(record, served) == record


# ---- 2. a repair changes only the requests its findings sit on ------------------------------------


def _section(n: int = 4) -> str:
    return "# REQUESTS\n\n" + "\n\n".join(f"{LABEL} NO. {i}:\nRequest {i} as drafted." for i in range(1, n + 1))


def test_an_item_repair_is_scoped_to_the_flagged_requests_and_merged_by_number():
    draft = _section() + "\n\n=== ATTORNEY NOTES ===\n\nnotes\n"
    flagged = [("REQUESTS", _section(), "- `SI 2: x` | INVENTED | no source\n- `SI 4: y` | DRIFTS | off")]
    by = repair_items.scope(flagged)
    assert by == {"REQUESTS": {2: ["- `SI 2: x` | INVENTED | no source"], 4: ["- `SI 4: y` | DRIFTS | off"]}}
    user = repair_items.prompt(flagged, by, {})
    assert user is not None and user.count("REQUEST TO REPAIR") == 2 and "Request 1 as drafted" not in user
    reply = (
        f"# REQUESTS\n\n{LABEL} NO. 2:\nRequest 2 fixed.\n\n{LABEL} NO. 3:\nRequest 3 reworded unasked.\n\n"
        "=== ATTORNEY NOTES ===\n\nthe model's notes"
    )
    got = repair_items.returned(reply)
    out = repair_items.merge(draft, by, {n: t for n, t in got.items() if n in by["REQUESTS"]})
    assert "Request 2 fixed." in out and "Request 3 as drafted." in out  # No. 3 was not asked: unchanged
    assert "Request 4 as drafted." in out  # not returned: stays exactly as it was
    assert out.endswith("=== ATTORNEY NOTES ===\n\nnotes\n") and "the model's notes" not in out


def test_a_finding_outside_any_request_repairs_the_section_whole_as_before():
    flagged = [("REQUESTS", _section(), "- `the definitions` | DRIFTS | PREMISES misdefined")]
    assert repair_items.scope(flagged) is None
    assert repair_items.split(flagged)[1] == flagged


def test_each_row_naming_its_request_is_repaired_alone_and_only_the_rest_go_whole():
    """The real RFP shape (2026-12-02, invented values): rows that name their
    request by a kind word, "No. n", "RESPONSE NO. n" or a range, and one row
    that names none. FALSIFIER: the all-or-nothing scope (one unnamed row sent
    every row to the whole-section repair: None)."""
    rows = "\n".join(
        [
            "- `SI 1: x` | DRIFTS | off",
            "- `No. 2: the date` | INVENTED | no source",
            "- RESPONSE NO. 3 states a figure | DRIFTS | off",
            "- `Nos. 3 to 4` | DRIFTS | the same premise",
            "- `the definitions` | DRIFTS | PREMISES misdefined",
            "- no 2 witnesses are named | DRIFTS | off",
        ]
    )
    flagged = [("REQUESTS", _section(), rows)]
    by, rest = repair_items.split(flagged)
    assert sorted(by["REQUESTS"]) == [1, 2, 3, 4]
    assert len(by["REQUESTS"][3]) == 2 and by["REQUESTS"][4] == ["- `Nos. 3 to 4` | DRIFTS | the same premise"]
    assert [r for _h, _b, r in rest] == [
        "- `the definitions` | DRIFTS | PREMISES misdefined\n- no 2 witnesses are named | DRIFTS | off"
    ]
    assert repair_items.row_items("- `Nos. 1 to 90` | DRIFTS | w") == []  # no request-wide range


def test_a_number_after_an_exhibit_a_policy_or_a_lowercase_no_names_no_request():
    """The review's inputs (2026-12-02). FALSIFIER: QC_OFF=loosereader (the
    first reader: any "No" and any single number in the detail)."""
    items = {i: f"{LABEL} NO. {i}:\nRequest {i}." for i in range(1, 31)}
    for row in [
        "- `Definitions` | INVENTED | the response cites Exhibit No. 4, which the record does not hold",
        "- `objection paragraph` | DRIFTS | incorporates its response to No. 3 but misstates the date",
        "- `Bates range` | INVENTED | documents Bates No. 12 through 15 are not in the file",
        "- `No 3 witnesses named` | DRIFTS | x",
        "- `there is no. 7 here` | DRIFTS | x",
        "- `Policy No. 9` | INVENTED | x",
        "- `Nos. 1 to 30` | COMPOUND | x",
    ]:
        assert repair_items._on(row, items) == [], row
    assert repair_items._on("- `Response No. 5, 6 pages` | DRIFTS | x", items) == [5]
    assert repair_items._on("- `Request No. 4` | DRIFTS | x", items) == [4]
    assert repair_items._on("- claim | DRIFTS | contradicts RESPONSE NO. 9", items) == [9]
    # several groups in one claim are their union (the real replay's regression); over the cap goes whole
    assert repair_items._on("- `Nos. 19-22 and 23-25` | DRIFTS | x", items) == list(range(19, 26))
    assert repair_items._on("- `Nos. 3-5, 9 and 12-14` | DRIFTS | x", items) == [3, 4, 5, 9, 12, 13, 14]
    assert repair_items._on("- `Nos. 1-10 and 20-25` | DRIFTS | x", items) == []
    # the real row's shape: two "Nos." groups with plain words between them (FALSIFIER: QC_OFF=firstgroup)
    two = "- `Nos. 19-22 read with the definitions Nos. 23-25 restate the same premise` | DRIFTS | x"
    assert repair_items._on(two, items) == list(range(19, 26))
    exhibit = "- `Nos. 19-22 read with the definitions and Exhibit No. 23` | DRIFTS | x"
    assert repair_items._on(exhibit, items) == [19, 20, 21, 22]
    assert repair_items._on("- `Nos. 19-22 then see No. 27` | DRIFTS | x", items) == []  # points away
    # the review's inputs: a later "No." after any other word decides nothing (an allow-list)
    for c in ("No. 4 refers to Ex. No. 12", "No. 4 and Item No. 12", "No. 4 under Rule No. 12"):
        assert repair_items._on(f"- `{c}` | DRIFTS | x", items) == [], c
    assert repair_items._on("- `No. 4 and No. 12` | DRIFTS | x", items) == [4, 12]
    assert repair_items._on("- `No. 4 cites Bates No. 12` | DRIFTS | x", items) == [4]
    # a detail that names a second request, even loosely, decides nothing
    assert repair_items._on("- claim | DRIFTS | quotes Request No. 12 inside response 14", items) == []


def test_the_section_repair_gets_only_the_unfound_quotations_its_sections_hold():
    """The review's optional item: a quotation the item repair handled is not
    sent again with the sections left. FALSIFIER: the whole MECHANICAL block."""
    audit = (
        "# Audit\n\n## AUDIT: REQUESTS\n\n- row | DRIFTS | x\n\n## MECHANICAL: quotations\n"
        "- the preamble says this exactly | INVENTED\n- request two quotes these words | INVENTED\n"
    )
    left = [("REQUESTS", "# REQUESTS\n\nIt reads: the preamble says this exactly, and more.", "- row | DRIFTS | x")]
    out = repair_items.mechanical_for(audit, left)
    assert "the preamble says this exactly" in out and "request two quotes" not in out
    assert out.startswith("# Audit") and "## MECHANICAL: quotations" in out


def test_a_quotation_found_under_one_request_only_decides_the_row():
    """The real replay's miss: the row quotes the response inside a sentence,
    with straight marks and a plain dash where the response has curly marks
    and an em dash. FALSIFIER: QC_OFF=quoteanchor (the anchor read the whole
    detail, marks and dashes as printed)."""
    items = {i: f"{LABEL} NO. {i}:\nRequest {i}." for i in range(1, 6)}
    items[3] += "\n\nRESPONSE:\nThe driver said “the light was red — not green” at the scene."
    row = '- the quotation | INVENTED | the response says "the light was red - not green" which no record holds'
    assert repair_items._on(row, items) == [3]
    items[4] += "\n\nRESPONSE:\nAgain: “the light was red — not green”."
    assert repair_items._on(row, items) == []  # under two requests: decides nothing
    # the review's input: two quotations in one row, under two different requests
    two = {i: f"{LABEL} NO. {i}:\nRequest {i}." for i in range(1, 16)}
    two[12] += "\n\nRESPONSE:\nThe photographs of the vehicle damage are produced."
    two[14] += "\n\nRESPONSE:\nPlaintiff saw a doctor on an invented date."
    both = (
        '- `objection` | INVENTED | "the photographs of the vehicle damage" is answered with '
        '"Plaintiff saw a doctor on an invented date"'
    )
    assert repair_items._on(both, two) == []
    one = '- `objection` | INVENTED | "no such text anywhere at all" then "Plaintiff saw a doctor on an invented date"'
    assert repair_items._on(one, two) == [14]  # a span found nowhere is ignored


class _Dr:
    served_requests: dict = {}
    cls = "discovery_response"

    class firm:
        @staticmethod
        def prompt(cls, what):
            return "REPAIR-PROMPT"

    def compose_system(self):
        return "system"

    def _call(self, stage, system, user, key):
        class R:
            text = f"{LABEL} NO. 2:\nRequest 2 fixed."

        return R()


def test_the_rows_left_go_to_the_whole_section_repair_as_the_section_reads_after_the_item_repair():
    draft = _section() + "\n\n=== ATTORNEY NOTES ===\n\nnotes\n"
    rows = "- `No. 2: x` | INVENTED | no source\n- `the definitions` | DRIFTS | off"
    got, rest = repair_items.repair(_Dr(), draft, [("REQUESTS", _section(), rows)], "digest", 1)
    assert got is not None and "Request 2 fixed." in got and "Request 3 as drafted." in got
    assert rest == [("REQUESTS", rest[0][1], "- `the definitions` | DRIFTS | off")]
    assert "Request 2 fixed." in rest[0][1]
    only = repair_items.repair(_Dr(), draft, [("REQUESTS", _section(), "- `the definitions` | DRIFTS | off")], "", 1)
    assert only[0] is None and only[1][0][2] == "- `the definitions` | DRIFTS | off"


def test_a_missing_response_is_handed_over_with_its_served_text_and_inserted_in_order():
    body = "# REQUESTS\n\n" + "\n\n".join(f"{LABEL} NO. {i}:\nItem {i}." for i in (1, 3))
    flagged = [("REQUESTS", body, "- `SI 2` | MISSING_ITEM | no response to No. 2")]
    by = repair_items.scope(flagged)
    assert by is not None
    assert repair_items.prompt(flagged, by, {}) is None  # no served text: repaired whole, as before
    user = repair_items.prompt(flagged, by, {2: "Served request two."})
    assert user is not None and "Served request two." in user
    out = repair_items.merge(body, by, {2: f"{LABEL} NO. 2:\nItem 2."})
    assert out.index("NO. 1:") < out.index("NO. 2:") < out.index("NO. 3:")


def test_a_missing_number_repair_tells_the_model_not_to_renumber_another_requests_answer():
    """The review's residual (2026-12-02): request 2 still carries the
    misplaced response to No. 3; the item repair must write a new response to
    No. 2, not renumber 3's answer. FALSIFIER: the prompt without the line."""
    body = f"# REQUESTS\n\n{LABEL} NO. 2:\nItem 2.\n\nRESPONSE TO {LABEL} NO. 3:\nAnswer to three."
    flagged = [("REQUESTS", body, "- `SI 2` | MISSING_ITEM | no response to No. 2")]
    by = repair_items.scope(flagged)
    assert by is not None
    user = repair_items.prompt(flagged, by, {2: "Served request two."})
    assert user is not None and repair_items.OTHER_ANSWER in user
    echoed = f"{LABEL} NO. 2:\nItem 2.\n\n{repair_items.OTHER_ANSWER}\n\nRESPONSE TO {LABEL} NO. 2:\nNew."
    assert "If the response" not in repair_items.returned(echoed)[2]  # the line never enters the document
    drifted = [("REQUESTS", body, "- `SI 2: x` | INVENTED | no source")]
    assert repair_items.OTHER_ANSWER not in (repair_items.prompt(drifted, repair_items.scope(drifted) or {}, {}) or "")


# ---- end to end, through the real response lane ---------------------------------------------------


CLEAN = "- claim | SUPPORTED | cite\nSUPPORTED=1 DRIFTS=0 INVENTED=0 ARITHMETIC=0"


class _Flagging(ResponsesClient):
    """A response compose whose No. 1 restatement drifted, and an auditor
    that reports NOT_VERBATIM on No. 1 whenever ``flag(body)`` says so."""

    def __init__(self, compose: str, flag, **kw):
        super().__init__(by_label={"Responses to Special Interrogatories, Set One": compose}, **kw)
        self.flag = flag

    def _answer(self, params):
        if "AUDIT-PROMPT" in json.dumps(params.get("system")):
            body = params["messages"][-1]["content"]
            if self.flag(body):
                return (
                    "- `SI 1: restated` | NOT_VERBATIM |not the served words\n"
                    "SUPPORTED=0 DRIFTS=0 INVENTED=0 ARITHMETIC=0 NOT_VERBATIM=1"
                )
            return CLEAN
        return super()._answer(params)


def _drifted() -> str:
    return _response_doc(LABEL, "SPECIAL INTERROGATORIES", 2).replace("Example request 1.", "EXAMPLE REQUEST 1")


def test_a_drifted_restatement_is_set_back_by_code_and_the_response_delivers_with_no_repair(tmp_path, pricing):
    """FALSIFIER: without ``repair_code.restore`` the auditor flags No. 1, the
    repair echoes it unchanged and the job ends ``audit_unrepaired``."""
    client = _Flagging(_drifted(), lambda body: "EXAMPLE REQUEST 1" in body)
    r, seat, _ = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], None, [], client=client)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert client.count("REPAIR-PROMPT") == 0
    assert "Example request 1." in (r.data / "set-1" / "draft-final.md").read_text()


def test_a_not_verbatim_row_on_a_verbatim_restatement_is_settled_by_code(tmp_path, pricing):
    """The auditor says No. 1 is not restated as served on every read; code
    finds it is. FALSIFIER: without ``repair_code.settle`` the job ends
    ``audit_unrepaired`` naming NOT_VERBATIM at No. 1."""
    compose = _response_doc(LABEL, "SPECIAL INTERROGATORIES", 2)
    client = _Flagging(compose, lambda body: "Example request 1." in body)
    r, _seat, _ = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], None, [], client=client)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert client.count("REPAIR-PROMPT") == 0
    assert repair_code.SETTLED in (r.data / "set-1" / "audit-v1.md").read_text()


def test_a_restatement_code_cannot_set_back_still_holds_and_names_the_request(tmp_path, pricing):
    """A restatement that reads like no served request is the drafter's defect:
    the set holds, and the reason names the kind and the request."""
    compose = _response_doc(LABEL, "SPECIAL INTERROGATORIES", 2).replace(
        "Example request 1.", "A different question altogether."
    )
    client = _Flagging(compose, lambda body: "A different question" in body)
    r, _seat, _ = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], None, [], client=client)
    v = r.run()
    assert v.outcome == "failed" and v.reason.startswith("audit_unrepaired: "), (v.stage, v.reason)
    assert "NOT_VERBATIM at No. 1" in v.reason and "different question" not in v.reason
    rec = json.loads((r.data / repair_budget.REFUSED).read_text())
    assert rec[0]["findings"][0]["kind"] == "NOT_VERBATIM" and rec[0]["findings"][0]["item"] == 1


# ---- the repair guard's two misreads (newfacts.py, 2026-12-01) ------------------------------------


def _index(tmp_path, src: str):
    """The job record index of ``src``, each line one document (as the lane feeds it)."""
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    return newfacts.index(lambda: tuple(src.splitlines()), data)


def test_an_identifier_the_record_prints_whole_is_known_and_an_invented_one_is_not(tmp_path):
    """FALSIFIER: read the letter runs of an identifier as names and the
    record's own ID is refused (``RZ``, ``AB``, ``CD``)."""
    rec = _index(tmp_path, "The letter lists member ID 1RZ2-AB3-CD45 for the member.")
    assert newfacts.new_facts("The letter shows member ID 1RZ2-AB3-CD45.", rec) == []
    got = newfacts.new_facts("The letter shows member ID 9QZ7-AB3-CD45.", rec)
    assert ("name", "9QZ7") in got  # an invented identifier is still a new fact
    # ordinals, times and decades are not identifiers (nothing new here before this change either)
    assert newfacts.new_facts("Seen on the 21st at 10am in the 1990s.", newfacts.known("Seen at noon.")) == []


def test_an_elided_quotation_is_known_when_each_piece_is(tmp_path):
    """FALSIFIER: match the whole quotation with its ellipsis and the
    objection quoting the served request is refused."""
    served = "ANY AND ALL photographs or videos of the property, the vehicles and the drivers involved in the event."
    rec = _index(tmp_path, served)
    ok = 'Responding party objects that the request, which seeks "any and all photographs or videos of ... the drivers involved in the event," is overbroad.'
    assert newfacts.new_facts(ok, rec) == []
    assert newfacts.new_facts(ok.replace("…", "...").replace("...", "…"), newfacts.known(served)) == []
    bad = ok.replace("the drivers involved", "the officers involved")
    assert ("quoted string", "any and all photographs or videos of ... the officers involved in the event,") in (
        newfacts.new_facts(bad, rec)
    )


def test_an_elided_quotation_cannot_be_stitched_from_short_or_scattered_pieces(tmp_path):
    """2026-12-02 review: "I was not ... at fault" from a record saying the
    opposite. FALSIFIER: accept any elided quote whose pieces are each known."""
    src = "I was not wearing my glasses that night. Later the driver was at fault for the crash."
    rec = _index(tmp_path, src)
    assert newfacts.new_facts('She said "I was not ... at fault".', rec)  # pieces too short
    two = _index(
        tmp_path / "b", "first page: the driver left the scene quickly\nsecond page: before the police officer arrived"
    )
    stitched = 'It reads "the driver left the scene ... before the police officer arrived".'
    assert newfacts.new_facts(stitched, two)  # pieces from two documents
    assert (
        newfacts.new_facts(
            stitched, _index(tmp_path / "c", "the driver left the scene quickly before the police officer arrived")
        )
        == []
    )
    backwards = 'It reads "before the police officer arrived ... the driver left the scene".'
    assert newfacts.new_facts(backwards, newfacts.known("the driver left the scene before the police officer arrived"))


# ---- every asked number answered, by code (asked.py) ----------------------------------------------


def test_every_asked_number_has_a_response_and_no_response_answers_an_unasked_one():
    doc = _doc({1: SERVED["requests"][1], 3: SERVED["requests"][3], 4: "An extra one."})
    g = asked.gaps(doc, SERVED)
    assert g is not None and (g.missing, g.unasked) == (("2",), ("4",))
    assert asked.problems(doc, SERVED) == [
        "no response to asked number 2",
        "a response to number 4, which the served set does not ask",
    ]
    whole = _doc(dict(SERVED["requests"]))
    assert not asked.gaps(whole, SERVED) and asked.problems(whole, SERVED) == []
    # an amended or continued set asks only its own numbers
    later = {**SERVED, "numbers": [25, 26]}
    assert asked.gaps(_doc({25: "a", 26: "b"}), later) == asked.Gaps((), ())
    assert asked.gaps(_doc({1: "a", 25: "b"}), later) == asked.Gaps(("26",), ("1",))


def test_a_bare_response_heading_answers_the_request_restated_above_it():
    doc = "\n\n".join(f"{LABEL} NO. {n}:\n{t}\n\nRESPONSE:\nResponds." for n, t in SERVED["requests"].items())
    assert asked.gaps(doc, SERVED) == asked.Gaps((), ())


def test_a_form_set_with_no_checked_numbers_says_it_cannot_be_checked():
    form = {"set_type": "form_interrogatories", "count": 63}
    assert asked.gaps("anything", form) is None
    assert asked.problems("anything", form) == [
        "the numbers this set asks are not known (a form set with no checked numbers): check it by hand"
    ]


def test_a_form_set_missing_one_checked_number_is_found():
    """The 2026-11-25 shape: one checked interrogatory with no response.
    FALSIFIER: count responses against the request count only."""
    from jobs.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    nums = [n for n in ("1.1", "2.1", "2.2") if cat.has(n)]
    assert len(nums) == 3
    body = "\n\n".join(
        f"FORM INTERROGATORY NO. {n}:\n{cat.get(n).text}\n\nRESPONSE TO FORM INTERROGATORY NO. {n}:\nResponds."
        for n in nums[:2]
    )
    form = {"set_type": "form_interrogatories", "count": 3, "checked": nums}
    g = asked.gaps(body, form)
    assert g is not None and g.missing == (nums[2],) and g.unasked == ()


def test_a_missing_number_becomes_one_finding_row_under_the_responses_section():
    from jobs.drafting import converge

    doc = _doc({1: SERVED["requests"][1], 3: SERVED["requests"][3]})
    out = asked.rows(_audit("- claim | SUPPORTED | cite"), doc, SERVED)
    assert converge.finding_ids(out) == {("RESPONSES", 2, "MISSING_ITEM")}
    assert asked.rows(out, doc, SERVED) == out  # one row per number, never two


def test_a_response_to_an_unasked_number_is_a_finding_that_holds():
    """The review's input: answered-but-unasked was reported and never acted
    on. FALSIFIER: QC_OFF=unasked (gaps report no unasked number)."""
    from jobs.drafting import converge

    doc = _doc({**SERVED["requests"], 4: "An extra one."})
    out = asked.rows(_audit("- claim | SUPPORTED | cite"), doc, SERVED)
    assert converge.finding_ids(out) == {("RESPONSES", 4, "UNASKED")}
    assert repair_budget.decide({"UNASKED"}) == "hold"


def test_a_restatement_in_other_words_is_a_finding_by_code_whatever_the_audit_saw():
    """The integration collision (2026-12-02): the model audit may read the
    restatements as context only, so code flags one that is not the served
    text. FALSIFIER: QC_OFF=restated."""
    from jobs.drafting import converge

    doc = _doc({1: SERVED["requests"][1], 2: "A reworded request two.", 3: SERVED["requests"][3]})
    out = asked.rows(_audit("- claim | SUPPORTED | cite"), doc, SERVED)
    assert converge.finding_ids(out) == {("RESPONSES", 2, "NOT_VERBATIM")}
    flagged = _audit("- `SI 2: reworded` | NOT_VERBATIM | not the served words")
    assert asked.rows(flagged, doc, SERVED) == flagged  # the audit's own row is not doubled


def test_a_form_set_missing_a_checked_number_gets_a_finding_row():
    """The review's input: the rows skipped form sets. FALSIFIER: the
    ``_ROW_LABEL`` skip (no row for a form set)."""
    from jobs.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    nums = ["1.1", "2.1", "2.2"]
    body = "# RESPONSES\n\n" + "\n\n".join(
        f"FORM INTERROGATORY NO. {n}:\n{cat.get(n).text}\n\nRESPONSE TO FORM INTERROGATORY NO. {n}:\nResponds."
        for n in nums[:2]
    )
    form = {"set_type": "form_interrogatories", "count": 3, "checked": nums}
    out = asked.rows(_audit("- claim | SUPPORTED | cite"), body, form)
    assert "`FORM 2.2` | MISSING_ITEM | no response to served No. 2.2" in out
    assert asked.rows(out, body, form) == out


def test_a_restatement_no_auditor_flags_still_holds_by_code(tmp_path, pricing):
    """The collision repro: an auditor that never flags anything, a
    restatement that reads like no served request. FALSIFIER: QC_OFF=restated
    (the set delivers under the wrong question)."""
    compose = _response_doc(LABEL, "SPECIAL INTERROGATORIES", 2).replace(
        "Example request 1.", "A different question altogether."
    )
    client = _Flagging(compose, lambda body: False)
    r, _seat, _ = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], None, [], client=client)
    v = r.run()
    assert v.outcome == "failed" and "NOT_VERBATIM at No. 1" in v.reason, (v.stage, v.reason)


def _audit_clean(params) -> bool:
    return "AUDIT-PROMPT" in json.dumps(params.get("system"))


class _Fills(ResponsesClient):
    """A clean auditor; an item repair that drafts response No. 2 when ``fills``."""

    def __init__(self, fills: bool, **kw):
        one = _response_doc(LABEL, "SPECIAL INTERROGATORIES", 1)
        super().__init__(by_label={"Responses to Special Interrogatories, Set One": one}, **kw)
        self.fills = fills

    def _answer(self, params):
        if _audit_clean(params):
            return CLEAN
        user = json.dumps(params.get("messages"))
        if self.fills and "REPAIR-PROMPT" in json.dumps(params.get("system")) and "ITEM REPAIR" in user:
            return f"{LABEL} NO. 2:\n\nExample request 2.\n\nRESPONSE TO {LABEL} NO. 2:\n\nResponding party responds."
        return super()._answer(params)


def test_a_response_missing_one_number_is_drafted_by_an_item_repair_and_delivers(tmp_path, pricing):
    """FALSIFIER: without ``asked.rows`` the audit is clean, the
    review holds the set on its numbering and nothing is filed."""
    client = _Fills(True)
    r, _seat, _ = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], None, [], client=client)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert f"RESPONSE TO {LABEL} NO. 2:" in (r.data / "set-1" / "draft-final.md").read_text()


def test_a_number_no_repair_answers_holds_the_set_with_the_number_in_its_reason(tmp_path, pricing):
    client = _Fills(False)
    r, seat, _ = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], None, [], client=client)
    v = r.run()
    assert v.outcome == "failed" and v.reason.startswith("audit_unrepaired: "), (v.stage, v.reason)
    assert "MISSING_ITEM at No. 2" in v.reason
    assert not [s for s in seat.sent if str(s["name"]).endswith(".docx")]


def _form_body(nums, cat, answer=lambda n: "Responds.", colon=":", bold=False):
    mark = "**" if bold else ""
    return "\n\n".join(
        f"{mark}FORM INTERROGATORY NO. {n}{colon}{mark}\n{cat.get(n).text}\n\n"
        f"{mark}RESPONSE TO FORM INTERROGATORY NO. {n}{colon}{mark}\n{answer(n)}"
        for n in nums
    )


def test_a_form_heading_without_its_colon_is_still_a_response():
    """The real shape (2026-12-02): bold headings with no colon read as every
    checked number unanswered. FALSIFIER: QC_OFF=formheads."""
    from jobs.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    nums = ["1.1", "2.1", "2.2"]
    form = {"set_type": "form_interrogatories", "count": 3, "checked": nums}
    for colon in ("", "."):
        assert asked.gaps(_form_body(nums, cat, colon=colon, bold=True), form) == asked.Gaps((), ())
    assert asked.gaps(_form_body(nums[:2], cat, colon=""), form) == asked.Gaps(("2.2",), ())


def test_a_no_to_8_1_means_8_2_through_8_8_are_not_gaps_and_a_yes_means_they_are():
    """The form's own instruction (8.1: if "no", do not answer 8.2 through
    8.8), read from the catalogue. FALSIFIER: QC_OFF=skipno."""
    from jobs.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    run = [n for n in cat.numbers if n.startswith("8.")]
    assert run[0] == "8.1" and len(run) == 8
    form = {"set_type": "form_interrogatories", "count": 8, "checked": run}
    no = _form_body(["8.1"], cat, answer=lambda n: "No.")
    assert asked.gaps(no, form) == asked.Gaps((), ())
    yes = _form_body(["8.1"], cat, answer=lambda n: "Yes. Responding party attributes a loss of income.")
    assert asked.gaps(yes, form) == asked.Gaps(tuple(run[1:]), ())
    nothing = _form_body(["8.1"], cat, answer=lambda n: "Not applicable at this time.")
    assert asked.gaps(nothing, form) == asked.Gaps(tuple(run[1:]), ())  # only a "No" skips


def test_a_no_that_goes_on_to_answer_the_run_skips_nothing():
    """The review's inputs: a response that opens "No objection" and then says
    yes, and a "No." that goes on to describe what 6.2 asks. FALSIFIER:
    QC_OFF=firstword (the first build: the first word is "no")."""
    from jobs.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    form = {"set_type": "form_interrogatories", "count": 3, "checked": ["6.1", "6.2", "6.3"]}
    for said in (
        "No objection to this interrogatory. Yes, neck and back.",
        "No. The injuries to the neck and back are described in 6.2.",
    ):
        assert asked.gaps(_form_body(["6.1"], cat, answer=lambda n, s=said: s), form) == asked.Gaps(("6.2", "6.3"), ())
    assert asked.gaps(_form_body(["6.1"], cat, answer=lambda n: "NO"), form) == asked.Gaps((), ())


def _review(text: str, checked: list[str]):
    from jobs.drafting import review

    paper = review.Paper(key="set-1", label="Form Interrogatories, Set One", text=text, paper="pleading")
    unit = {"set_type": "form_interrogatories", "count": len(checked), "checked": checked}
    return [f for f in review.response_findings([paper], {"set-1": unit}) if "response numbering" in str(f)]


def test_the_review_delivers_a_correct_no_draft_and_holds_a_no_that_goes_on_to_say_yes():
    """The Operator's own form review reads a form response as the hand-filing
    check does (``asked.form_structure``): a plain "No" to 6.1 with 6.2 and
    6.3 skipped, under bold headings with no colon, is not held; "No
    objection ... Yes" without 6.2 and 6.3 still is. FALSIFIER: QC_OFF=review
    (the review on ``forms.checks.structure`` alone)."""
    from jobs.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    checked = ["6.1", "6.2", "6.3"]
    no = _form_body(["6.1"], cat, answer=lambda n: "No.", colon="", bold=True)
    assert _review(no, checked) == []
    yes = _form_body(["6.1"], cat, answer=lambda n: "No objection to this interrogatory. Yes, neck and back.")
    held = _review(yes, checked)
    assert any("6.2" in str(f) for f in held) and any("6.3" in str(f) for f in held)
