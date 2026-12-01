"""Per-paper holds and the finder's evidence rules (``served_holds.py``, 2026-11-30).

One paper the finder cannot settle is HELD for SMD (an SMD set with a plain
reason) and the job drafts the rest; only a job whose every set is held stops.
Every name, number and date is invented; the read is injected (no model).
"""

from __future__ import annotations

import json
from pathlib import Path

from test_drafting_served_find import CAPTION, CLIENT, DEF, END, Fake, head, matter, rfp, run, srog, stop_of, values

from jobs.drafting import served, served_find, served_holds as holds


def _report(jd: Path) -> dict:
    return json.loads((jd / served_find.REPORT).read_text())


def _sets(jd: Path) -> list[dict]:
    return json.loads((jd / served.FILE).read_text())["sets"]


def _row(jd: Path, doc_id: str) -> dict:
    return next(r for r in _report(jd)["candidates"] if r.get("id") == doc_id)


RFP_READ = {"DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}


def _held_and_rest(jd: Path, held_id: str, reason: str) -> dict:
    """The held paper is SMD's with its reason, listed as held; every other set is the Operator's."""
    sets_ = _sets(jd)
    held = next(s for s in sets_ if s["source"] == held_id)
    assert held["drafted_by"] == "smd" and reason.lower() in held["held"].lower()
    assert all(s["drafted_by"] == "operator" for s in sets_ if not s.get("held"))
    assert any(s["drafted_by"] == "operator" for s in sets_)  # the rest still drafts
    row = _row(jd, held_id)
    assert row["verdict"] == "held" and reason.lower() in row["held"].lower()
    assert any(row["name"] in n and held["held"] in n for n in _report(jd)["attorney_notes"])
    served.read(jd, [CLIENT])  # what the finder wrote validates
    return held


# ---- the closed file: a held row, and files written before the key ----------------------------


def test_a_hand_served_json_written_before_the_held_key_still_validates(tmp_path):
    srog_text = "\n".join(f"SPECIAL INTERROGATORY NO. {i}:\nState example fact {i}." for i in range(1, 4))
    old = {"sets": [
        {"set_type": "special_interrogatories", "set_number": 1, "propounding_party": DEF,
         "responding_party": CLIENT, "request_count": 3, "request_text": srog_text, "drafted_by": "operator"},
        # A form set held by #4267, before ``held`` existed: SMD's, its source named, no count.
        {"set_type": "form_interrogatories", "set_number": 1, "propounding_party": DEF,
         "responding_party": CLIENT, "drafted_by": "smd", "source": "f1"},
    ]}  # fmt: skip
    got = served.parse(json.dumps(old).encode(), tmp_path, [CLIENT])
    assert [s.held for s in got] == ["", ""] and got[1].request_count is None


def test_a_held_row_may_leave_out_what_code_could_not_read_and_only_smd_holds(tmp_path):
    srog_text = "SPECIAL INTERROGATORY NO. 1:\nState example fact 1."
    good = {"set_type": "special_interrogatories", "set_number": 1, "propounding_party": DEF,
            "responding_party": CLIENT, "request_count": 1, "request_text": srog_text, "drafted_by": "operator"}  # fmt: skip
    held = {"set_type": "other", "label": 'the paper "x.pdf"', "drafted_by": "smd", "source": "x1",
            "held": "The Operator could not tell what this paper is, so SMD is reviewing it."}  # fmt: skip
    got = served.parse(json.dumps({"sets": [good, held]}).encode(), tmp_path, [CLIENT])
    assert got[1].label == 'Responses to the paper "x.pdf"' and got[1].set_number == 0
    reply = served.reply_lines(served.outcomes(got, served.plan_units(got), {}))
    assert reply[1] == 'We are reviewing the paper "x.pdf" before any response.'
    bad = {**good, "held": "a reason"}  # an Operator set is never held
    assert stop_of_parse(tmp_path, [bad]) == "served_invalid"


def stop_of_parse(tmp_path: Path, sets_: list[dict]) -> str:
    try:
        served.parse(json.dumps({"sets": sets_}).encode(), tmp_path, [CLIENT])
    except served_find.Stop.__mro__[1] as exc:  # DraftingFailed
        return str(exc).split(":", 1)[0]
    return "ok"


# ---- one paper held, the rest drafted -------------------------------------------------------


def test_two_papers_under_one_label_are_both_held_and_the_rest_drafts(tmp_path):
    docs = [{"id": "s1", "name": "a.pdf", "pages": srog(22)}, {"id": "s2", "name": "b.pdf", "pages": srog(3)},
            {"id": "p1", "name": "p.pdf", "pages": rfp()}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    fake = Fake({"State example fact 22.": values("special_interrogatories", 22),
                 "SPECIAL": values("special_interrogatories", 3), **RFP_READ})  # fmt: skip
    run(data, jd, fake)
    for sid in ("s1", "s2"):
        _held_and_rest(jd, sid, "Two different papers in the matter file")
    assert [s.source for s in served.read(jd, [CLIENT]) if s.drafted_by == "operator"] == ["p1"]


def test_a_paper_from_another_case_is_held_never_dropped_and_the_rest_drafts(tmp_path):
    foreign = ("ALPHA SAMPLE (SBN 000009)\nSUPERIOR COURT OF THE STATE OF CALIFORNIA\nZETA SAMPLE, Plaintiff,\nv.\n"
               "ETA SAMPLE INC., Defendant.\nCase No. 99-0042\nETA SAMPLE INC.'S SPECIAL INTERROGATORIES, SET ONE\n"
               "PROPOUNDING PARTY: Defendant ETA SAMPLE INC.\nRESPONDING PARTY: Plaintiff ZETA SAMPLE\nSET NO.: ONE\n")  # fmt: skip
    docs = [{"id": "s1", "name": "s.pdf", "pages": srog(3)}, {"id": "p1", "name": "p.pdf", "pages": rfp()},
            {"id": "x1", "name": "x.pdf", "pages": [foreign, "1. Example fact.\n", END]}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    # Were the paper read, its read would not name our client either: the reason must be the case number.
    fake = Fake({"ZETA SAMPLE": values("special_interrogatories", 1, propounding_party="Defendant ETA SAMPLE INC.",
                                       responding_party="Plaintiff ZETA SAMPLE"),
                 "SPECIAL": values("special_interrogatories", 3), **RFP_READ})  # fmt: skip
    run(data, jd, fake)
    held = _held_and_rest(jd, "x1", "this paper carries another case's number")
    assert "99-0042" in held["held"] and "30-0001" in held["held"]
    assert not any("ZETA SAMPLE" in t for t in fake.seen)  # held before any read


def test_case_numbers_compare_without_punctuation_or_leading_zeros():
    assert holds.case_key("30-2026-0001-CU") == holds.case_key("30 2026 1 cu") == holds.case_key("30-2026-01-CU")
    assert holds.case_key("21STCV01234") == holds.case_key("21STCV1234")
    paper = {"id": "x", "name": "x.pdf", "folder": "/", "pages": {1: "Case No. 30-0001\nSOMETHING"}}
    d = served_find.Doc(paper["id"], paper["name"], paper["folder"], paper["pages"], None, None)
    assert holds.foreign(d, {holds.case_key("30-1"): "30-1"}, []) == ""  # dropped zeros: the same case
    assert "another case's number" in holds.foreign(d, {holds.case_key("30-2"): "30-2"}, [])
    assert holds.foreign(d, {holds.case_key("30-2"): "30-2"}, ["Something"]) == ""  # names a party of record: ours


def test_a_kind_outside_the_list_beside_a_set_is_held_and_the_set_drafts(tmp_path):
    other = [head("NOTICE OF INSPECTION OF LAND"), "1. Example premises.\n", END]
    docs = [{"id": "o1", "name": "o.pdf", "pages": other}, {"id": "s1", "name": "s.pdf", "pages": srog(3)}]
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3)}))
    held = _held_and_rest(jd, "o1", "a kind of discovery the Operator does not draft")
    assert held["set_type"] == "other" and "o.pdf" in held["label"]


def test_a_scan_with_no_text_is_held_and_named_and_the_set_drafts(tmp_path):
    scan = {"id": "x1", "name": "Def_RFAs-Set_One.pdf", "pages": [""], "folder": "/Discovery"}
    data, jd = matter(tmp_path, [scan, {"id": "s1", "name": "s.pdf", "pages": srog(2)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 2)}))
    assert _held_and_rest(jd, "x1", "no readable text")["label"] == 'the paper "Def_RFAs-Set_One.pdf"'


def test_a_read_that_does_not_check_holds_that_paper_only(tmp_path):
    docs = [{"id": "s1", "name": "s.pdf", "pages": srog(4)}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 5), **RFP_READ}))  # counts 5, numbers 4
    _held_and_rest(jd, "s1", "not numbered as one unbroken run")


def test_every_paper_held_stops_with_the_first_holds_code_and_writes_nothing(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    assert (
        stop_of(lambda: run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 5)}))) == "served_unnumbered"
    )
    assert not (jd / served.FILE).exists() and _row(jd, "s1")["verdict"] == "held"


def test_a_held_set_a_later_response_of_ours_answers_still_pairs_and_drops(tmp_path):
    answer = [CAPTION + "PLAINTIFF GAMMA EXAMPLE'S RESPONSES TO SPECIAL INTERROGATORIES, SET ONE\n"
              f"PROPOUNDING PARTY: Defendant {DEF}\nRESPONDING PARTY: Plaintiff GAMMA EXAMPLE\nSET NO.: ONE\n",
              "RESPONSE TO SPECIAL INTERROGATORY NO. 1: Gamma Example.\n",
              "PROOF OF SERVICE\nServed by email on October 30, 2026.\n"]  # fmt: skip
    docs = [{"id": "s1", "name": "s.pdf", "pages": srog(4)}, {"id": "p1", "name": "p.pdf", "pages": rfp()},
            {"id": "r1", "name": "r.pdf", "pages": answer, "created": "2026-10-30T09:00:00"}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": {"not": "the closed shape"}, **RFP_READ}))  # the read of s1 fails: held
    assert [s["source"] for s in _sets(jd)] == ["p1"]  # the held set is answered by r1, so dropped
    assert _row(jd, "r1")["kept"] and "answers Responses to Special Interrogatories, Set One" in _row(jd, "r1")["why"]


# ---- the bare role word ----------------------------------------------------------------------


def _generic(n: int = 3) -> list[str]:
    pages = srog(n)
    return [pages[0].replace("RESPONDING PARTY: Plaintiff GAMMA EXAMPLE", "RESPONDING PARTY: Plaintiff"), *pages[1:]]


GENERIC_READ = {"SPECIAL": values("special_interrogatories", 3, responding_party="Plaintiff"), **RFP_READ}


def test_a_bare_plaintiff_is_our_one_client_when_the_record_shows_one_plaintiff(tmp_path):
    docs = [{"id": "s1", "name": "s.pdf", "pages": _generic()}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake(GENERIC_READ))
    got = {s.source: s for s in served.read(jd, [CLIENT])}
    assert got["s1"].drafted_by == "operator" and got["s1"].responding_party == CLIENT


def test_a_bare_plaintiff_with_two_plaintiffs_on_our_side_is_held(tmp_path):
    docs = [{"id": "s1", "name": "s.pdf", "pages": _generic()}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    data, jd = matter(tmp_path, docs, facts={"client_names": [CLIENT, "Epsilon Sample"]})
    served_find.find(data, jd, "Draft responses.", Fake(GENERIC_READ).reader(), clients=[CLIENT, "Epsilon Sample"])
    sets_ = _sets(jd)
    held = next(s for s in sets_ if s["source"] == "s1")
    assert held["drafted_by"] == "smd" and 'only as "Plaintiff"' in held["held"]
    assert next(s for s in sets_ if s["source"] == "p1")["drafted_by"] == "operator"


# ---- two set numbers on one paper ----------------------------------------------------------


def _two_numbers(first: int = 1, n: int = 3) -> list[str]:
    title = head("SPECIAL INTERROGATORIES").replace("INTERROGATORIES, SET ONE", "INTERROGATORIES, SET TWO")
    title = title.replace("SET NO.: ONE", "SET NUMBER: One")
    items = "\n".join(f"{i}. State example fact {i}." for i in range(first, first + n))
    return [title, f"SPECIAL INTERROGATORIES\n{items}\n", END]


def test_set_two_over_set_number_one_settled_by_the_file_name_drafts_with_a_note(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s2", "name": "Def SROGs Set Two.pdf", "pages": _two_numbers()}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3)}))
    (s,) = served.read(jd, [CLIENT])
    assert s.set_number == 2 and s.drafted_by == "operator"
    note = next(n for n in _report(jd)["attorney_notes"] if "two set numbers" in n)
    assert "SET TWO" in note and "SET NUMBER: One" in note and "the file name" in note


def test_set_two_over_set_number_one_settled_by_numbering_from_above_one(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s2", "name": "s.pdf", "pages": _two_numbers(first=26, n=5)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 5)}))
    (s,) = served.read(jd, [CLIENT])
    assert (s.set_number, s.first_number) == (2, 26)


def test_set_two_over_set_number_one_unsettled_is_held_and_the_rest_drafts(tmp_path):
    docs = [{"id": "s2", "name": "s.pdf", "pages": _two_numbers()}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3), **RFP_READ}))
    _held_and_rest(jd, "s2", "two different set numbers")


# ---- a page shaped like a set code cannot read, and the notes --------------------------------


def test_a_party_line_outside_the_vocabulary_holds_the_paper_instead_of_skipping_it(tmp_path):
    odd = [srog(3)[0].replace("REQUESTING PARTY:", "SERVING PARTY:"), *srog(3)[1:]]
    docs = [{"id": "u1", "name": "u.pdf", "pages": odd}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake(RFP_READ))
    assert "SERVING PARTY" in _held_and_rest(jd, "u1", "a party heading the Operator does not recognise")["held"]


def test_set_two_numbered_on_from_a_set_one_not_in_the_file_is_an_attorney_note(tmp_path):
    pages = [head("SPECIAL INTERROGATORIES", set_word="TWO"),
             "SPECIAL INTERROGATORIES\n" + "\n".join(f"{i}. State example fact {i}." for i in range(26, 29)), END]  # fmt: skip
    data, jd = matter(tmp_path, [{"id": "s2", "name": "s.pdf", "pages": pages}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3, set_number=2)}))
    assert any("Set One is not in the matter file" in n for n in _report(jd)["attorney_notes"])
    assert _report(jd)["stop"] is None


def test_a_proof_of_service_naming_a_set_not_in_the_file_is_an_attorney_note(tmp_path):
    end = END + "SPECIAL INTERROGATORIES, SET ONE\nREQUESTS FOR ADMISSION, SET ONE\n"
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": [*srog(3)[:2], end]}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3)}))
    notes = [n for n in _report(jd)["attorney_notes"] if "proof of service" in n]
    assert len(notes) == 1 and "Requests for Admission, Set 1" in notes[0] and "not in the matter file" in notes[0]


# ---- what the firm and SMD read for a held paper ---------------------------------------------

_FILL = {"word": "Plaintiff", "role": "plaintiff", "label": "x", "party": "y", "name": "n.pdf", "names": "n.pdf",
         "theirs": "1", "ours": "2", "lines": "a", "line": "b"}  # fmt: skip


def _reply(jd: Path) -> list[str]:
    got = served.read(jd, [CLIENT])
    return served.reply_lines(served.outcomes(got, served.plan_units(got), {}))


def test_every_hold_reason_is_either_reviewed_or_prepared_never_both():
    reasons = {v for k, v in vars(holds).items() if k[0] != "_" and k.isupper() and isinstance(v, str) and "SMD" in v}
    assert set(holds.REVIEW).isdisjoint(holds.PREPARED) and reasons == set(holds.REVIEW) | set(holds.PREPARED)
    assert all(holds.reviewing(t.format(**_FILL)) for t in holds.REVIEW)
    assert not any(holds.reviewing(t.format(**_FILL)) for t in holds.PREPARED)


def test_our_own_response_paper_held_as_not_ours_is_reviewed_never_being_prepared(tmp_path):
    """A paper whose responding party is the other side (our own response, read as a set) is held as
    NOT_OURS: the reply names the paper and says we review it, never that we prepare responses to it."""
    first = srog(3)[0].replace("RESPONDING PARTY: Plaintiff GAMMA EXAMPLE", f"RESPONDING PARTY: Defendant {DEF}")
    docs = [{"id": "o1", "name": "Our Responses Set One.pdf", "pages": [first, *srog(3)[1:]]},
            {"id": "p1", "name": "p.pdf", "pages": rfp()}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3, responding_party=f"Defendant {DEF}"),
                        **RFP_READ}))  # fmt: skip
    held = next(s for s in _sets(jd) if s["source"] == "o1")
    assert held["held"] == holds.NOT_OURS and held["paper"] == "Our Responses Set One.pdf"
    lines = _reply(jd)
    assert 'We are reviewing "Our Responses Set One.pdf" before any response.' in lines
    assert not any("being prepared" in ln for ln in lines if "Special Interrogatories" in ln or "Our Resp" in ln)
    assert any(ln.startswith("Responses to Requests for Production") for ln in lines)


def test_a_held_served_set_to_our_client_is_still_being_prepared_by_us(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)},
                                 {"id": "p1", "name": "p.pdf", "pages": rfp()}])  # fmt: skip
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 5), **RFP_READ}))  # UNNUMBERED
    assert 'Responses to Special Interrogatories, Set One ("s.pdf"): being prepared by us.' in _reply(jd)


def test_the_summary_names_a_held_sets_own_reason_not_the_form_box_line(tmp_path):
    from jobs.drafting import served_cli

    scan = {"id": "x1", "name": "Def_RFAs-Set_One.pdf", "pages": [""], "folder": "/Discovery"}
    data, jd = matter(tmp_path, [scan, {"id": "s1", "name": "s.pdf", "pages": srog(2)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 2)}))
    lines = served_cli.summary(served.read(jd, [CLIENT]))
    assert f'Responses to the paper "Def_RFAs-Set_One.pdf": held for SMD. {holds.SCAN}' in lines
    assert not any("checked boxes" in ln for ln in lines)
    assert 'We are reviewing "Def_RFAs-Set_One.pdf" before any response.' in _reply(jd)


# ---- the second review (2026-11-30) ------------------------------------------------------------


def test_a_paper_whose_parties_were_never_checked_is_reviewed_never_promised():
    """READ, CHECK and GENERIC fire before the parties are checked against our client."""
    assert all(holds.reviewing(r) for r in (holds.READ, holds.CHECK, holds.GENERIC.format(word="x", role="y")))
    assert not any(holds.reviewing(r) for r in (holds.UNNUMBERED, holds.FORM, holds.FORM_COUNT))


def test_review_reasons_never_promise_to_prepare_responses():
    for r in holds.REVIEW:
        assert "preparing these responses" not in r and "prepares any responses" not in r


def test_a_bare_plaintiff_when_our_client_is_the_defendant_is_not_ours_never_generic():
    paper = served_find.Doc("x", "x.pdf", "/", {1: "PROPOUNDING PARTY: Defendant OMEGA\nRESPONDING PARTY: Plaintiff\n"},
                            None, None)  # fmt: skip
    v = {"propounding_party": "Defendant OMEGA", "responding_party": "Plaintiff"}
    assert holds.generic_reason("Plaintiff", "defendant") == ""
    assert served_find._check_parties(paper, v, [CLIENT], "defendant")[1] == holds.NOT_OURS
    assert served_find._check_parties(paper, v, [CLIENT], "")[1].startswith('The paper names the responding party')
    assert served_find._check_parties(paper, v, [CLIENT, "Epsilon"], "plaintiff")[1].startswith("The paper names")


def test_a_case_number_reads_whole_in_any_case_with_colons_inside():
    assert holds.case_numbers("Case No. 23-cv-01234\n") == {holds.case_key("23-cv-01234"): "23-cv-01234"}
    assert list(holds.case_numbers("CASE NO.: 2:23-cv-01234-ABC\n").values()) == ["2:23-cv-01234-ABC"]
    assert holds.case_key("23CV01234") == holds.case_key("23-cv-1234") == holds.case_key("23-CV-01234")
    assert holds.case_key("2:23-cv-01234-ABC") != holds.case_key("23-cv-01234")


def test_two_defendants_each_serving_set_one_are_both_kept(tmp_path):
    text = "\n".join(f"SPECIAL INTERROGATORY NO. {i}:\nState example fact {i}." for i in range(1, 3))
    one = {"set_type": "special_interrogatories", "set_number": 1, "responding_party": CLIENT, "request_count": 2,
           "request_text": text, "drafted_by": "operator"}  # fmt: skip
    got = served.parse(json.dumps({"sets": [{**one, "propounding_party": "Defendant ALPHA SAMPLE"},
                                            {**one, "propounding_party": "Defendant BETA SAMPLE"}]}).encode(),
                       tmp_path, [CLIENT])  # fmt: skip
    assert [s.propounding_party for s in got] == ["Defendant ALPHA SAMPLE", "Defendant BETA SAMPLE"]
    assert stop_of_parse(tmp_path, [{**one, "propounding_party": "Defendant ALPHA SAMPLE"}] * 2) == "served_invalid"


def test_a_foreign_set_one_beside_the_real_one_has_its_own_label_and_row(tmp_path):
    foreign = srog(3)[0].replace("Case No. 30-0001", "Case No. 99-0042").replace(DEF, "ETA SAMPLE INC.")
    foreign = foreign.replace("GAMMA EXAMPLE", "ZETA SAMPLE")
    docs = [{"id": "s1", "name": "s.pdf", "pages": srog(3)}, {"id": "p1", "name": "p.pdf", "pages": rfp()},
            {"id": "x1", "name": "Other Case SROGs.pdf", "pages": [foreign, *srog(3)[1:]]}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 3), **RFP_READ}))
    got = {s.source: s for s in served.read(jd, [CLIENT])}
    assert got["s1"].label == "Responses to Special Interrogatories, Set One" and got["s1"].drafted_by == "operator"
    assert got["x1"].label == 'Responses to Special Interrogatories, Set One ("Other Case SROGs.pdf")'
    rows = served.outcomes(list(got.values()), served.plan_units(list(got.values())), {})
    assert len({r["set"] for r in rows}) == len(rows)


def test_amended_responses_still_draft_beside_a_no_text_discovery_scan(tmp_path, monkeypatch):
    """Every served set is answered and the meet-and-confer letter is on file; a no-text
    discovery file is no served set and neither keeps the amended lane off nor stops it."""
    from test_drafting_served_find import response

    from jobs.drafting import amended

    monkeypatch.setattr(amended, "proven", lambda *a: True)
    body = "MEET AND CONFER. Your response to Special Interrogatory No. 1 is evasive; further responses are due."
    docs = [
        {"id": "s1", "name": "Def SROGs Set One.pdf", "pages": srog()},
        {"id": "r1", "name": "Resp SROGs.pdf", "pages": response("SPECIAL INTERROGATORIES"),
         "created": "2026-10-30T09:00:00"},
        {"id": "L1", "name": "DEF-SROGS1-M&C.pdf", "folder": "/Discovery/DEF", "pages": [body],
         "created": "2026-11-05T09:00:00"},
        {"id": "x1", "name": "Def_RFAs-Set_One.pdf", "pages": [""], "folder": "/Discovery"},
    ]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    served_find.find(data, jd, "They sent a meet and confer on our rogs, see attached.",
                     Fake({"SPECIAL INTERROGATORIES, SET": values("special_interrogatories", 22)}).reader(),
                     clients=[CLIENT])  # fmt: skip
    assert amended.load(data)["letters"] == ["L1"]
    assert [s.source for s in served.read(jd, [CLIENT])] == ["s1"]
    assert any("Def_RFAs-Set_One.pdf" in n and holds.SCAN in n for n in _report(jd)["attorney_notes"])
