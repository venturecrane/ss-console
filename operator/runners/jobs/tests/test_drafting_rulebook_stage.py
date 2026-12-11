"""The firm-rules stage end to end on a revision (``drafting/rulebook/stage.py``),
with invented rules, an invented book and the model's answers stood in by
stage: what code writes, what it leaves and names, and every hold.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from jobs import firm_wording
from jobs.drafting.rulebook import book as book_mod, grid, hook, left_notes, makers, reading, stage
from jobs.drafting.rulebook.types import Instruction, Left, StageDoc, StageJob

from test_drafting_rulebook import BOOK_ROWS, MD

RULES = [
    {"rule_id": "r1", "doc_kinds": ["discovery_response"],
     "text": "Anytime a request asks for photographs, add the privacy objection."},
    {"rule_id": "r2", "doc_kinds": ["discovery_response"],
     "text": "When a request asks for bills, state that the responding party will not respond further."},
    {"rule_id": "r3", "doc_kinds": ["discovery_response"], "text": "Response #9: add the cumulative objection."},
]  # fmt: skip
READ = {
    "rules": [
        {"rule": "r1", "clauses": [{"quote": "add the privacy objection", "standing": True, "act": "add_objection",
                                    "doc_types": ["rfp_response"], "keys": ["privacy"], "grounds": ["privacy"]}]},
        {"rule": "r2", "clauses": [{"quote": "state that the responding party will not respond further",
                                    "standing": True, "act": "use_phrase", "doc_types": ["rfp_response"],
                                    "words": "the responding party will not respond further", "kind": "statement"}]},
        {"rule": "r3", "clauses": [{"quote": "add the cumulative objection", "standing": True, "act": "add_objection",
                                    "doc_types": ["rfp_response"], "grounds": ["cumulative"]}]},
    ]
}  # fmt: skip
GRID = {
    "items": [
        {"item": "1", "marks": "YN", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}},
        {"item": "2", "marks": "NY", "cells": {"2": {"state": "apply", "keys": ["r2#1"],
                                                     "sentences": ["Responding Party will produce the bills he has."]}}},
    ]
}  # fmt: skip
PRIV = "Responding Party objects to this request on the ground that it invades the privacy of Responding Party."
LEAD = "Responding Party objects to this request on the ground that it"


def _firm(stages=("revise",)) -> SimpleNamespace:
    return SimpleNamespace(
        data={"phrase_book": {"path": "phrase-book.json", "stages": list(stages)}},
        read=lambda path: json.dumps(BOOK_ROWS),
        model=lambda role: f"invented-{role}",
    )


class Model:
    """The model's answers by stage; each call recorded."""

    def __init__(self, **answers) -> None:
        self.answers = {reading.STAGE: READ, grid.STAGE: GRID, **answers}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, stage_name, system, user, max_tokens):
        self.calls.append((stage_name, user))
        got = self.answers[stage_name]
        return got if isinstance(got, str) else json.dumps(got)

    def stages(self) -> list[str]:
        return [s for s, _ in self.calls]


def _job(tmp_path: Path, ask, rules=RULES, mode="revise") -> StageJob:
    tmp_path.mkdir(parents=True, exist_ok=True)
    if rules is not None:
        (tmp_path / firm_wording.FILE).write_text(json.dumps({"rules": rules}), encoding="utf-8")
    return StageJob(data=tmp_path, firm=_firm(), ask=ask, log=print, request_text="invented", mode=mode)


def _doc(**kw) -> StageDoc:
    return StageDoc(key="00", md=MD, doc_type="requests_for_production", hint="requests_for_production", **kw)


def _named(res, code: str, *rules: str) -> None:
    """Rule keeper R1 (2026-12-04): what once stopped the job is now LEFT with
    ``code``, and the notes name each rule by its own stored words, so the
    attorney sees what was not confirmed."""
    assert code in {x.reason for x in res.left}, res.left
    for words in rules:
        assert any(f'"{words}"' in n for n in res.notes), (words, res.notes)


def test_code_writes_the_firms_words_where_the_grid_says_and_names_each_in_the_notes(tmp_path):
    model = Model()
    res = stage.run(_job(tmp_path, model), _doc())
    assert model.stages() == [reading.STAGE, grid.STAGE]
    assert "[3]" not in model.calls[1][1]  # the one-matter clause is never judged
    assert f"overbroad. {PRIV} Without waiving said objections" in res.md
    assert "The responding party will not respond further." in res.md
    assert "the bills he has" not in res.md
    assert [(a.source, a.item) for a in res.applied] == [("rule:r1", "1"), ("rule:r2", "2")]
    assert res.notes == (
        "Response 1: the firm's objection added, by rule r1.",
        "Response 2: the firm's wording used, by rule r2.",
    )
    kept = json.loads((tmp_path / stage.DIR / "00.json").read_text())
    assert kept["notes"] == list(res.notes)
    again = Model()
    assert stage.run(_job(tmp_path, again), _doc()).md == res.md and again.calls == []  # cached: $0


def test_a_ground_with_no_book_sentence_is_left_and_never_written(tmp_path):
    """No model writes an objection: the response is left as given and the
    rule named by its own words (review R1 F5: one line for both responses,
    never "left as drafted", never "by rule r9")."""
    rules = [{"rule_id": "r9", "text": "On every production response object that it is cumulative."}]
    read = {"rules": [{"rule": "r9", "clauses": [{"quote": "object that it is cumulative", "standing": True,
                                                  "act": "add_objection", "doc_types": ["rfp_response"],
                                                  "grounds": ["cumulative"], "when": "always"}]}]}  # fmt: skip
    model = Model(**{reading.STAGE: read})
    res = stage.run(_job(tmp_path / "a", model, rules), _doc())
    assert model.stages() == [reading.STAGE]  # the rule read only: no call writes a sentence
    assert res.md == MD and [(x.item, x.reason) for x in res.left] == [("1", "phrase_missing"), ("2", "phrase_missing")]
    assert res.notes == (
        "Responses 1, 2: the firm's rule \"On every production response object that it is cumulative.\" was not confirmed; the firm's standard wording has no sentence for the objection it asks.",
    )


PROD_RULES = [{"rule_id": "r5", "text": "For bills, produce them under the exhibit they are in."}]
PROD_READ = {"rules": [{"rule": "r5", "clauses": [{"quote": "produce them under the exhibit", "standing": True,
                                                   "act": "use_phrase", "doc_types": ["rfp_response"],
                                                   "keys": ["prod"]}]}]}  # fmt: skip


def _prod_grid(title: str) -> dict:
    return {"items": [{"item": "1", "marks": "N"},
                      {"item": "2", "marks": "Y", "cells": {"1": {"state": "apply", "keys": ["prod"], "exhibits": [title],
                                                                  "sentences": ["Responding Party will produce the bills he has."]}}}]}  # fmt: skip


def test_code_fills_the_exhibit_letter_from_the_index_by_title(tmp_path):
    model = Model(**{reading.STAGE: PROD_READ, grid.STAGE: _prod_grid("Medical Bills")})
    res = stage.run(_job(tmp_path, model, PROD_RULES), _doc())
    assert "which can be found at Exhibit B." in res.md and res.applied[0].item == "2"


def test_an_exhibit_the_index_cannot_name_is_left_and_named(tmp_path):
    model = Model(**{reading.STAGE: PROD_READ, grid.STAGE: _prod_grid("Invented Title")})
    res = stage.run(_job(tmp_path, model, PROD_RULES), _doc())
    assert res.md == MD and [(x.item, x.reason) for x in res.left] == [("2", makers.EXHIBIT)]
    assert res.notes == (
        'Response 2: the firm\'s rule "For bills, produce them under the exhibit they are in." was not confirmed; '
        "the exhibit it names could not be matched to a file.",
    )


def test_a_conflict_is_left_on_its_response_and_named(tmp_path):
    """Once ``rule_unmet`` (the whole job stopped): a conflict cell is not
    applied, the response stays as given, and the notes name the rule."""
    g = {"items": [{"item": "1", "marks": "YN", "cells": {"1": {"state": "conflict"}}}, {"item": "2", "marks": "NN"}]}
    res = stage.run(_job(tmp_path, Model(**{grid.STAGE: g})), _doc())
    assert res.md == MD and not res.applied
    assert res.left == (Left("rule:r1", "1", left_notes.UNMET_CONFLICT),)
    _named(res, left_notes.UNMET_CONFLICT, RULES[0]["text"])
    assert res.notes[0].startswith("Response 1: the firm's rule") and "not confirmed" in res.notes[0]
    kept = json.loads((tmp_path / stage.DIR / "refused-00-conflict.json").read_text())
    assert kept["problems"] == ["response 1 would contradict clause r1#1"]


def test_a_conflict_is_never_asked_again_and_is_left(tmp_path):
    """Review R1/R2 (2026-12-03): a second look at a conflict could keep "does
    not object" beside an added objection, or quietly drop the rule. A conflict
    is asked once and ends the job ``rule_unmet``."""
    md = MD.replace(
        "Responding Party objects to this Request on the ground that it is overbroad. ",
        "Responding Party does not object to this Request. ",
    )
    first = {
        "items": [{"item": "1", "marks": "YN", "cells": {"1": {"state": "conflict"}}}, {"item": "2", "marks": "NN"}]
    }
    later = {"items": [{"item": "1", "marks": "YN", "cells": {"1": {"state": "apply", "keys": ["privacy"],
                                                                    "sentences": ["Responding Party does not object to this Request."]}}}]}  # fmt: skip
    answers = {reading.STAGE: [READ], grid.STAGE: [first, later]}
    asked: list[str] = []

    def ask(stage_name, system, user, max_tokens):
        asked.append(stage_name)
        return json.dumps(answers[stage_name].pop(0))

    doc = StageDoc(key="00", md=md, doc_type="requests_for_production", hint="requests_for_production")
    res = stage.run(_job(tmp_path, ask), doc)
    assert asked.count(grid.STAGE) == 1
    assert res.md == md and "does not object" in res.md  # never an objection beside "does not object"
    _named(res, left_notes.UNMET_CONFLICT, RULES[0]["text"])


TWO_RULES = [{"rule_id": "t1", "doc_kinds": ["discovery_response"],
              "text": 'For bills respond "No bills exist in this invented matter. Responding Party stands on its objections."'}]  # fmt: skip
TWO_READ = {"rules": [{"rule": "t1", "clauses": [{"quote": TWO_RULES[0]["text"], "standing": True,
                                                  "act": "use_phrase", "doc_types": ["rfp_response"]}]}]}  # fmt: skip
TWO_GRID = {"items": [{"item": "1", "marks": "N"},
                      {"item": "2", "marks": "Y", "cells": {"1": {"state": "apply", "keys": ["t1#1"],
                                                                  "sentences": ["Responding Party will produce the bills he has."]}}}]}  # fmt: skip


def test_a_firm_phrase_of_two_sentences_written_right_is_found_by_the_recheck(tmp_path):
    """2026-12-03 (rule_unmet): the re-check looked for the phrase as ONE
    sentence; written, it reads as two, so a correct document stopped."""
    model = Model(**{reading.STAGE: TWO_READ, grid.STAGE: TWO_GRID})
    res = stage.run(_job(tmp_path, model, TWO_RULES), _doc())
    assert "No bills exist in this invented matter. Responding Party stands on its objections." in res.md
    assert "the bills he has" not in res.md and res.applied[0].item == "2"


FROG_MD = """PLAINTIFF'S RESPONSES TO FORM INTERROGATORIES, SET ONE

FORM INTERROGATORY NO. 6.2:

Identify each invented injury.

RESPONSE TO FORM INTERROGATORY NO. 6.2:

Responding Party will provide the invented answer later.

FORM INTERROGATORY NO. 6.3:

State for each invented provider:
(a) the name;
(b) the dates.

RESPONSE TO FORM INTERROGATORY NO. 6.3:

(a) Invented Clinic.
(b) Responding Party will provide the invented answer later.
"""
FROG_RULES = [{"rule_id": "f1", "doc_kinds": ["discovery_response"],
               "text": 'For injuries respond "Discovery is continuing. Responding Party reserves the right to amend."'}]  # fmt: skip
FROG_READ = {"rules": [{"rule": "f1", "clauses": [{"quote": FROG_RULES[0]["text"], "standing": True,
                                                   "act": "use_phrase", "doc_types": ["frog_response"]}]}]}  # fmt: skip
LATER = "Responding Party will provide the invented answer later."


def test_a_firm_phrase_written_into_a_dotted_response_and_its_subpart_is_found(tmp_path):
    """12-02 (rule_unmet "response 6.2: missing ...; 6.3; 6.7"): written right
    into form interrogatory responses, the phrase was not found again: it reads
    as two sentences, and inside subpart (b) the marker glued the sentence
    before it to the first of them."""
    cell = {"1": {"state": "apply", "keys": ["f1#1"], "sentences": [LATER]}}
    g = {"items": [{"item": "6.2", "marks": "Y", "cells": cell}, {"item": "6.3", "marks": "Y", "cells": cell}]}
    doc = StageDoc(key="00", md=FROG_MD, doc_type="form_interrogatories", hint="form_interrogatories")
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: FROG_READ, grid.STAGE: g}), FROG_RULES), doc)
    assert [a.item for a in res.applied] == ["6.2", "6.3"] and LATER not in res.md
    assert "(a) Invented Clinic. (b) Discovery is continuing. Responding Party reserves the right to amend." in res.md


R6 = {"rule_id": "r6", "doc_kinds": ["discovery_response"], "text": "Never use the privacy objection on photographs."}
R6_READ = {"rule": "r6", "clauses": [{"quote": "never use the privacy objection", "standing": True,
                                      "act": "remove_part", "doc_types": ["rfp_response"], "keys": ["privacy"]}]}  # fmt: skip


@pytest.mark.parametrize("later_removes", [True, False])
def test_two_rules_that_write_and_remove_one_sentence_leave_the_document_as_given(tmp_path, later_removes):
    """Review R3 (2026-12-03): the rule listed later decided the sentence, so
    the firm's listing order silently picked a winner. Two rules that disagree
    about one sentence once stopped the job; now the document goes back as
    given and the notes name both rules (rule keeper R1): neither wins."""
    pairs = [(RULES[0], READ["rules"][0]), (R6, R6_READ)]
    if not later_removes:
        pairs.reverse()
    rules, read = [p[0] for p in pairs], {"rules": [p[1] for p in pairs]}
    g = {"items": [{"item": "1", "marks": "YY", "cells": {"1": {"state": "apply", "keys": ["privacy"]},
                                                         "2": {"state": "apply", "keys": ["privacy"]}}},
                   {"item": "2", "marks": "NN"}]}  # fmt: skip
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), rules), _doc())
    assert res.md == MD and not res.applied
    assert {(x.source, x.reason) for x in res.left} == {
        ("rule:r1", left_notes.UNMET_CONFLICT),
        ("rule:r6", left_notes.UNMET_CONFLICT),
    }
    _named(res, left_notes.UNMET_CONFLICT, RULES[0]["text"], R6["text"])


def test_a_phrase_already_there_that_another_rule_removes_is_left_as_given(tmp_path):
    """Re-review B (2026-12-03): rule 1's objection was already in the response
    (nothing written), rule 2 then removed it, and the job ended clean with the
    objection silently gone. A write that found its words already there still
    counts as a write."""
    md = MD.replace("overbroad. Without", f"overbroad. {PRIV} Without")
    rules, read = [RULES[0], R6], {"rules": [READ["rules"][0], R6_READ]}
    g = {"items": [{"item": "1", "marks": "YY", "cells": {"1": {"state": "apply", "keys": ["privacy"]},
                                                         "2": {"state": "apply", "keys": ["privacy"]}}},
                   {"item": "2", "marks": "NN"}]}  # fmt: skip
    doc = StageDoc(key="00", md=md, doc_type="requests_for_production", hint="requests_for_production")
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), rules), doc)
    assert res.md == md and PRIV in res.md  # never silently gone
    _named(res, left_notes.UNMET_CONFLICT, RULES[0]["text"], R6["text"])
    kept = json.loads((tmp_path / stage.DIR / "refused-00-recheck.json").read_text())
    assert "response 1: one rule writes 'privacy' and another removes it" in kept["problems"]


@pytest.mark.parametrize("when", ["judged", "always"])
def test_a_removal_that_finds_nothing_it_names_complies(tmp_path, when):
    """Final review (2026-12-03): "never use the privacy objection on
    photographs" on a draft that simply has none is the common case. A removal
    that finds nothing of its key complies, whatever its ``when``."""
    read = {"rules": [{**R6_READ, "clauses": [{**R6_READ["clauses"][0], "when": when}]}]}
    g = {"items": [{"item": "1", "marks": "Y", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}},
                   {"item": "2", "marks": "N"}]}  # fmt: skip
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), [R6]), _doc())
    assert res.md == MD and not res.applied


#: A book entry that opens with the book's own transition, which it also keys alone.
COMBO = "Without waiving said objections, Responding Party responds as follows: Responding Party will comply."


@pytest.mark.parametrize("when", ["always", "judged"])
def test_an_entry_opening_with_the_books_own_transition_is_found_and_removed_whole(tmp_path, monkeypatch, when):
    """Final review (2026-12-03): the transition part already carried its own
    key, so the longer entry was never found: an ``always`` removal missed it
    silently. The longer entry now wins for every part of its run."""
    rows = [*BOOK_ROWS, {"key": "combo", "kind": "disposition", "names": ["comply"], "sets": [],
                         "source": "invented", "text": COMBO}]  # fmt: skip
    monkeypatch.setattr(sys.modules[__name__], "BOOK_ROWS", rows)
    md = MD.replace("Responding Party will produce the bills he has.",
                    f"Responding Party objects to this Request on the ground that it is overbroad. {COMBO}")  # fmt: skip
    rule = {"rule_id": "r9", "doc_kinds": ["discovery_response"], "text": "Never say we will comply."}
    read = {"rules": [{"rule": "r9", "clauses": [{"quote": "never say we will comply", "standing": True,
                                                  "act": "remove_part", "doc_types": ["rfp_response"],
                                                  "keys": ["combo"], "when": when}]}]}  # fmt: skip
    g = {"items": [{"item": "1", "marks": "N"}, {"item": "2", "marks": "Y",
                                                 "cells": {"1": {"state": "apply", "keys": ["combo"]}}}]}  # fmt: skip
    doc = StageDoc(key="00", md=md, doc_type="requests_for_production", hint="requests_for_production")
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), [rule]), doc)
    assert "will comply" not in res.md and "said objections" not in res.md.split("NO. 2:")[-1]
    assert {a.item for a in res.applied} == {"2"}  # one entry per sentence the run held


COMPLY = "Responding Party will comply."
LEAD = "Responding Party objects to this Request on the ground that it is overbroad."


def _body(res) -> str:
    """Response 2's words as made."""
    return res.md.split("RESPONSE TO REQUEST FOR PRODUCTION NO. 2:")[-1].split("INDEX OF EXHIBITS")[0].strip()


def _never_comply(
    tmp_path, monkeypatch, entries: dict[str, str], answer: str, key: str, when: str, kind: str = "disposition"
):
    """Response 2 answered with ``answer``, the book holding ``entries`` too
    (each of ``kind``), and one rule removing ``key`` from it."""
    rows = [*BOOK_ROWS, *({"key": k, "kind": kind, "names": ["comply"], "sets": [],
                           "source": "invented", "text": t} for k, t in entries.items())]  # fmt: skip
    monkeypatch.setattr(sys.modules[__name__], "BOOK_ROWS", rows)
    md = MD.replace("Responding Party will produce the bills he has.", answer)
    rule = {"rule_id": "r9", "doc_kinds": ["discovery_response"], "text": "Never say we will comply."}
    read = {"rules": [{"rule": "r9", "clauses": [{"quote": "never say we will comply", "standing": True,
                                                  "act": "remove_part", "doc_types": ["rfp_response"],
                                                  "keys": [key], "when": when}]}]}  # fmt: skip
    g = {"items": [{"item": "1", "marks": "N"}, {"item": "2", "marks": "Y",
                                                 "cells": {"1": {"state": "apply", "keys": [key]}}}]}  # fmt: skip
    doc = StageDoc(key="00", md=md, doc_type="requests_for_production", hint="requests_for_production")
    return stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), [rule]), doc)


def test_a_shorter_entry_inside_a_longer_entrys_run_is_cut_by_its_words(tmp_path, monkeypatch):
    """#4348 review P0 (2026-12-03): the run was keyed to the longer entry, so
    removing the shorter one found no part with its key and "complied" while
    its sentence shipped. A part is cut by its words as well as by its key; the
    transition it leaves leading into nothing goes too (re-review, 2026-12-03: a
    response never ends on a colon), and the objection before it stays."""
    res = _never_comply(tmp_path, monkeypatch, {"comply": COMPLY, "combo": COMBO},
                        f"Responding Party objects to this Request on the ground that it is overbroad. {COMBO}",
                        "comply", "always")  # fmt: skip
    body = res.md.split("RESPONSE TO REQUEST FOR PRODUCTION NO. 2:")[-1].split("INDEX OF EXHIBITS")[0].strip()
    assert body == "Responding Party objects to this Request on the ground that it is overbroad.", body


#: The same entry in words the firm's book keeps, one sentence longer or a word inside another.
KEPT = [
    ({"comply": COMPLY}, "Responding Party will comply with this request as to documents in its possession.", "comply"),
    ({"none": "None."}, "Responding Party is aware of nonetheless relevant records and will produce them.", "none"),
]


@pytest.mark.parametrize("entries,answer,key", KEPT, ids=["a_longer_sentence", "a_word_inside_a_word"])
def test_a_removed_entrys_words_inside_a_longer_kept_sentence_do_not_stop_the_job(
    tmp_path, monkeypatch, entries, answer, key
):
    """Re-review (2026-12-03): the residue search was a substring search, so
    "will comply." stopped the job inside "will comply with this request". An
    entry that is a sentence is found only where a sentence starts and ends."""
    res = _never_comply(tmp_path, monkeypatch, entries, answer, key, "judged")
    assert answer in res.md


@pytest.mark.parametrize(
    "answer",
    [
        COMBO.replace("follows:", "follows;"),
        COMBO.replace("objections,", "objections"),
        COMBO.replace("follows: ", "follows: (a) "),
        COMBO.replace("comply", "com­ply"),
    ],
    ids=["semicolon_for_colon", "comma_dropped", "subpart_marker_between", "soft_hyphen"],
)
def test_a_removed_entry_in_other_punctuation_is_still_cut(tmp_path, monkeypatch, answer):
    """Re-review (2026-12-03): the cut and the recheck read the entry's exact
    punctuation, so ";" for ":", a dropped comma, "(a)" or a soft hyphen shipped
    the removed words. Both read words alone now."""
    lead = "Responding Party objects to this Request on the ground that it is overbroad."
    res = _never_comply(tmp_path, monkeypatch, {"combo": COMBO}, f"{lead} {answer}", "combo", "judged")
    body = res.md.split("RESPONSE TO REQUEST FOR PRODUCTION NO. 2:")[-1].split("INDEX OF EXHIBITS")[0].strip()
    assert body == lead, body


@pytest.mark.parametrize(
    "entries,answer,key",
    [
        (
            {"combo": COMBO},
            "Without waiving said objections, Responding Party responds as follows:\n\n" + COMPLY,
            "combo",
        ),
        ({"comply": COMPLY}, LEAD[:-1] + " " + COMPLY, "comply"),
        ({"comply": COMPLY}, LEAD[:-1] + " — " + COMPLY, "comply"),
        ({"comply": COMPLY}, LEAD[:-1] + ", and " + COMPLY, "comply"),
    ],
    ids=["split_across_paragraphs", "no_full_stop_before", "after_a_dash", "after_a_comma"],
)
def test_removed_words_no_sentence_of_their_own_holds_are_left_on_their_response(
    tmp_path, monkeypatch, entries, answer, key
):
    """#4348 reviews (2026-12-03): a removal is proven by the words being gone,
    read across the response's sentences and paragraphs. Words that are no
    whole sentence of one paragraph cannot be cut by code: once the job
    stopped; then the whole document went back on the recheck; now the guard
    finds the words inside the longer sentence before anything is cut, and
    leaves that response alone, named (review R1-5: never a silent no-op)."""
    res = _never_comply(tmp_path, monkeypatch, entries, answer, key, "judged")
    assert answer in res.md and not res.applied
    assert [(x.item, x.reason) for x in res.left] == [("2", left_notes.SHARED)]
    _named(res, left_notes.SHARED, "Never say we will comply.")


#: The removed sentence as the splitter leaves it joined to the one before.
JOINED = {
    "unsplit_sentence_after": f"{LEAD} {COMPLY} Investigation continues.",
    "clause_before_a_semicolon": f"{LEAD} Responding Party will comply; investigation continues.",
    "footnote_before_stop": f"{LEAD} " + COMPLY.replace("comply.", "comply¹."),
    "footnote_after_stop": f"{LEAD} " + COMPLY.replace("comply.", "comply.¹"),
    "space_before_stop": f"{LEAD} " + COMPLY.replace(".", " ."),
    "non_breaking_space": f"{LEAD} " + COMPLY.replace("Responding Party", "Responding Party"),
    "non_breaking_space_after_stop": f"{LEAD} {COMPLY}",
    "soft_hyphen": f"{LEAD} " + COMPLY.replace("will", "w­ill"),
    "quoted": f'{LEAD} "{COMPLY}"',
    "parenthesised": f"{LEAD} ({COMPLY})",
    "capitals": f"{LEAD} {COMPLY.upper()}",
}
LEFT = {
    "unsplit_sentence_after": f"{LEAD} Investigation continues.",
    "clause_before_a_semicolon": f"{LEAD} investigation continues.",
}


@pytest.mark.parametrize("case", list(JOINED))
def test_a_removed_sentence_joined_to_another_is_cut_out_of_it(tmp_path, monkeypatch, case):
    """#4348 re-review (2026-12-03): each of these shipped the removed sentence
    or stopped the job. A whole sentence inside a longer part is cut by its
    words' span; the rest of the part stays."""
    res = _never_comply(tmp_path, monkeypatch, {"comply": COMPLY}, JOINED[case], "comply", "judged")
    body = _body(res)
    assert "responding party will comply" not in " ".join(book_mod.tokens(body)), body
    assert body == LEFT.get(case, LEAD), body


def test_words_that_run_on_past_the_removed_sentence_are_another_sentence(tmp_path, monkeypatch):
    """The end edge is kept (lead, 2026-12-03): an entry ending "." is found only
    where a sentence ends, so "will comply and Exhibit A is attached" is a
    different sentence, as "will comply with this request" is (``KEPT``)."""
    answer = f"{LEAD} Responding Party will comply and Exhibit A is attached."
    res = _never_comply(tmp_path, monkeypatch, {"comply": COMPLY}, answer, "comply", "judged")
    assert _body(res) == answer


TRANS = "Without waiving said objections, Responding Party responds as follows:"


def test_a_transition_cut_with_its_answer_does_not_stop_on_an_earlier_identical_one(tmp_path, monkeypatch):
    """#4348 re-review (2026-12-03): the cut transition was checked gone by its
    text, and the kept transition before it, word for word the same, stopped the
    job. It is checked by where it stood: the response no longer ends on it."""
    answer = f"{LEAD} {TRANS} Responding Party will produce the bills he has. {TRANS} {COMPLY}"
    res = _never_comply(tmp_path, monkeypatch, {"comply": COMPLY}, answer, "comply", "judged")
    assert _body(res) == f"{LEAD} {TRANS} Responding Party will produce the bills he has."


ANSWER = "Responding Party will produce the bills he has."
#: (removed transition entry, response 2 after the objection, what is left after it).
LEAD_INS = {
    "subject_to_and_without_waiving": (
        "Without waiving said objections,",
        f"Subject to and without waiving said objections, {ANSWER}",
        ANSWER,
    ),
    "the_entry_itself_before_a_lower_case_answer": (
        "Without waiving said objections,",
        "Without waiving said objections, the bills he has are attached.",
        "The bills he has are attached.",
    ),
    "longer_after_the_words": (
        "Subject to the foregoing objections,",
        f"Subject to the foregoing objections and without waiving them, {ANSWER}",
        ANSWER,
    ),
    "a_whole_transition_longer_than_the_entry": (
        TRANS,
        f"Subject to and without waiving said objections, Responding Party responds as follows: {ANSWER}",
        ANSWER,
    ),
}


@pytest.mark.parametrize("case", list(LEAD_INS))
def test_a_removed_transition_inside_a_longer_lead_in_cuts_the_whole_lead_in(tmp_path, monkeypatch, case):
    """Lead (2026-12-03): "Subject to and without waiving said objections, ..."
    is one of the commonest openings in discovery responses, so stopping on it
    would send a large share of drafts to hand work. A removed transition inside
    a longer lead-in clause takes the clause, from its sentence's start through
    the comma or colon before the answer; the answer starts with its own first
    word, capitalised."""
    entry, said, left = LEAD_INS[case]
    res = _never_comply(tmp_path, monkeypatch, {"t": entry}, f"{LEAD} {said}", "t", "judged", kind="transition")
    assert _body(res) == f"{LEAD} {left}"


def test_a_removed_transition_with_no_comma_after_it_leaves_the_document_as_given(tmp_path, monkeypatch):
    """No comma closes the clause, so code cannot tell where the answer starts:
    once the job stopped; now the document goes back as given, named."""
    said = f"Subject to and without waiving said objections {ANSWER}"
    res = _never_comply(
        tmp_path, monkeypatch, {"t": "Without waiving said objections,"}, f"{LEAD} {said}", "t", "judged",
        kind="transition",
    )  # fmt: skip
    assert said in res.md
    _named(res, left_notes.SHARED, "Never say we will comply.")


#: A firm phrase the sentence splitter cuts in two, with an inline list inside it.
LISTED = "Responding Party objects to this {item} as compound. Responding Party stands on (i) its objection; (ii) its rights."


def test_a_firm_phrase_cut_in_two_is_one_phrase_and_a_removal_by_key_takes_it_all(tmp_path, monkeypatch):
    """Re-review C (2026-12-03): the subpart split cut an inline list "(i) ...;
    (ii) ..." into pieces and the book found none of them, so a removal by key
    silently removed nothing. ";" no longer splits, and a run of parts that is
    one book entry carries its key."""
    rows = [*BOOK_ROWS, {"key": "compound", "kind": "objection", "names": ["compound"], "sets": [],
                         "source": "invented", "text": LISTED}]  # fmt: skip
    monkeypatch.setattr(sys.modules[__name__], "BOOK_ROWS", rows)
    words = LISTED.replace("{item}", "Request")
    md = MD.replace("overbroad. Without", f"overbroad. {words} Without")
    rule = {"rule_id": "r8", "doc_kinds": ["discovery_response"], "text": "Never use the compound objection."}
    read = {"rules": [{"rule": "r8", "clauses": [{"quote": "never use the compound objection", "standing": True,
                                                  "act": "remove_part", "doc_types": ["rfp_response"],
                                                  "keys": ["compound"]}]}]}  # fmt: skip
    g = {"items": [{"item": "1", "marks": "Y", "cells": {"1": {"state": "apply", "keys": ["compound"]}}},
                   {"item": "2", "marks": "N"}]}  # fmt: skip
    doc = StageDoc(key="00", md=md, doc_type="requests_for_production", hint="requests_for_production")
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), [rule]), doc)
    assert "compound" not in res.md and "its rights" not in res.md
    assert "overbroad. Without waiving" in res.md


def test_a_refused_grid_or_rule_read_is_delivered_unchecked_and_named(tmp_path):
    """Once ``rule_unchecked`` (the whole job failed): a refused grid leaves
    each judged rule, named by its words; a refused rule read leaves the
    document as given with one line saying the rules were not checked."""
    res = stage.run(_job(tmp_path / "g", Model(**{grid.STAGE: "{}"})), _doc())
    assert res.md == MD and not res.applied
    assert {(x.source, x.item, x.reason) for x in res.left} == {
        ("rule:r1", "", left_notes.UNCHECKED_GRID),
        ("rule:r2", "", left_notes.UNCHECKED_GRID),
    }
    _named(res, left_notes.UNCHECKED_GRID, RULES[0]["text"], RULES[1]["text"])
    res = stage.run(_job(tmp_path / "r", Model(**{reading.STAGE: "{}"})), _doc())
    assert res.md == MD and res.left == (Left("rule:*", "", left_notes.UNCHECKED_READ),)
    assert res.notes == ("The firm's rules were not checked on this document.",)


def test_a_refused_grid_still_makes_the_decided_cells(tmp_path):
    """Grid refused: only the judged clauses are left; one code decides is made."""
    always = {**READ["rules"][0], "clauses": [{**READ["rules"][0]["clauses"][0], "when": "always"}]}
    read = {"rules": [always, *READ["rules"][1:]]}
    res = stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: "{}"})), _doc())
    assert res.md.count(PRIV) == 2 and {a.source for a in res.applied} == {"rule:r1"}
    assert [(x.source, x.reason) for x in res.left] == [("rule:r2", left_notes.UNCHECKED_GRID)]
    _named(res, left_notes.UNCHECKED_GRID, RULES[1]["text"])


def test_a_refusal_keeps_its_whole_problem_list_beside_the_job(tmp_path):
    """2026-12-03: a stop's cause was kept only as the ending's first 480
    characters, once cut at 105. The whole list is kept in rulebook/."""
    rows = [{"item": "1", "marks": "YYYY"}, {"item": "2", "marks": "Q"}]
    res = stage.run(_job(tmp_path / "g", Model(**{grid.STAGE: {"items": rows}})), _doc())
    kept = json.loads((tmp_path / "g" / stage.DIR / "refused-00.json").read_text())
    assert kept["reason"] == "rule_unchecked: the rule grid for document 00 was refused"
    assert len(kept["problems"]) == 2
    _named(res, left_notes.UNCHECKED_GRID, RULES[0]["text"])
    res = stage.run(_job(tmp_path / "r", Model(**{reading.STAGE: "{}"})), _doc())
    assert json.loads((tmp_path / "r" / stage.DIR / "refused-rules.json").read_text())["problems"]
    assert res.left[0].reason == left_notes.UNCHECKED_READ


def test_a_made_sentence_the_recheck_cannot_find_returns_the_whole_document_as_given(tmp_path, monkeypatch):
    """Once ``rule_unmet``. Now the WHOLE document as given (the phrase rule r2
    made on response 2 too: no per-response revert), every rule asked named,
    and the miss kept beside the job."""
    monkeypatch.setattr(makers, "add", lambda blocks, own, sentence, book, names=(): (list(blocks), ""))
    res = stage.run(_job(tmp_path, Model()), _doc())
    assert res.md == MD and not res.applied
    assert {(x.source, x.item, x.reason) for x in res.left} == {
        ("rule:r1", "1", left_notes.UNMET_RECHECK),
        ("rule:r2", "2", left_notes.UNMET_RECHECK),
    }
    _named(res, left_notes.UNMET_RECHECK, RULES[0]["text"], RULES[1]["text"])
    assert not any("wording used" in n or "objection added" in n for n in res.notes)
    # review R1 F3: true on a revision with other changes made too, never "left as filed"
    assert all(n.endswith("no change the firm's rules ask was made in this document.") for n in res.notes)
    kept = json.loads((tmp_path / stage.DIR / "refused-00-recheck.json").read_text())
    assert kept["problems"][0].startswith("response 1: missing")


@pytest.mark.parametrize("mode", ["first_draft", "revise"])
def test_a_job_with_no_rules_is_unchanged_and_asks_nothing(tmp_path, mode):
    model = Model()
    assert stage.run(_job(tmp_path, model, None, mode), _doc()).md == MD and model.calls == []


def test_a_document_that_answers_no_numbered_responses_is_unchanged(tmp_path):
    model = Model()
    doc = StageDoc(key="00", md="Invented prose.", doc_type="requests_for_production")
    assert stage.run(_job(tmp_path, model), doc).md == "Invented prose." and model.calls == []


def test_an_instruction_applies_to_its_numbers_only_with_no_grid(tmp_path):
    ins = Instruction("email", "for No. 2 add the privacy objection", ("2",), "requests_for_production",
                      "add_objection", ("privacy",))  # fmt: skip
    model = Model()
    res = stage.run(_job(tmp_path, model, rules=[]), _doc(instructions=(ins,)))
    assert model.calls == []
    assert [(a.source, a.item) for a in res.applied] == [("email", "2")]
    assert res.md.count(PRIV) == 1


def test_an_instruction_removing_an_objection_by_key(tmp_path):
    ins = Instruction("email", "for No. 1 take out overbroad", ("1",), "requests_for_production",
                      "remove_objection", ("overbroad",))  # fmt: skip
    res = stage.run(_job(tmp_path, Model(), rules=[]), _doc(instructions=(ins,)))
    assert "is overbroad" not in res.md and res.notes == ("Response 1: a sentence removed, as the request asks.",)


@pytest.mark.parametrize(
    "source, quote",
    [
        # r22's probes: whatever the words, an objection the book has no sentence for is never written.
        ("email", "for No. 2 we cannot say it invades privacy, so do not object"),
        (
            "email",
            "for No. 2 object on the ground that, as Responding Party will produce no documents, it is cumulative",
        ),
        ("letter", "Request No. 2 should be objected to as cumulative"),  # opposing counsel's words
    ],
)
def test_an_asked_objection_the_book_has_no_sentence_for_is_left_for_its_number_only(tmp_path, source, quote):
    """No call writes it, the document is unchanged, response 2 alone is left
    (the job holds ``objection_not_in_book``)."""
    ins = Instruction(source, quote, ("2",), "requests_for_production", "add_objection", (), ("cumulative",))
    model = Model()
    res = stage.run(_job(tmp_path, model, rules=[]), _doc(instructions=(ins,)))
    assert model.calls == [] and res.md == MD
    assert [(x.source, x.item, x.reason) for x in res.left] == [(source, "2", "phrase_missing")]


def test_the_estimate_counts_the_read_and_each_grid_before_any_call(tmp_path):
    job = _job(tmp_path, None)
    assert stage.plan_chars(job, [_doc()]) > len(MD)
    assert stage.plan_chars(_job(tmp_path / "none", None, None), [_doc()]) == 0


def test_the_revise_hook_asks_through_the_runs_own_doorway(tmp_path):
    model = Model()
    (tmp_path / firm_wording.FILE).write_text(json.dumps({"rules": RULES}), encoding="utf-8")
    run = SimpleNamespace(
        firm=_firm(), log=print, cls="discovery_response", data=tmp_path,
        job=SimpleNamespace(request_text="invented"), _ask=lambda model_name: model,
    )  # fmt: skip
    out = hook.at_revise(run, 0, MD, "requests_for_production")
    assert PRIV in out and model.stages() == [reading.STAGE, grid.STAGE]
    assert hook.at_revise(SimpleNamespace(**{**vars(run), "firm": _firm(("first_draft",))}), 0, MD, None) == MD


# ---- rule keeper R1 (2026-12-04): the removal guard ------------------------------------
NEVER = {"rule_id": "r7", "doc_kinds": ["discovery_response"],
         "text": 'Never use the overbroad objection, say we will comply, or write "Plaintiff reserves the right to '
                 'amend." Invented.'}  # fmt: skip
QUOTE = 'Never use the overbroad objection, say we will comply, or write "Plaintiff reserves the right to amend."'
NAMED = (
    "the firm's rule \"Never use the overbroad objection, say we will comply, or write 'Plaintiff reserves the "
    "right to amend.'\""
)
BURDEN = "Responding Party objects to this Request on the ground that it is overbroad and unduly burdensome."


PRIVACY_RULE = {"rule_id": "r7", "doc_kinds": ["discovery_response"], "text": "Never use the privacy objection."}


def _cut(tmp_path, answer: str, sentences=(), keys=("overbroad",), quote=QUOTE, rule=NEVER):
    """Response 2 answered with ``answer``; one judged removal (rule r7) the grid
    names ``sentences`` for (by ``keys`` when it names none)."""
    md = MD.replace("Responding Party will produce the bills he has.", answer)
    read = {"rules": [{"rule": "r7", "clauses": [{"quote": quote, "standing": True, "act": "remove_part",
                                                  "doc_types": ["rfp_response"], "keys": list(keys)}]}]}  # fmt: skip
    cell = {"state": "apply", "keys": list(keys), **({"sentences": list(sentences)} if sentences else {})}
    g = {"items": [{"item": "1", "marks": "N"}, {"item": "2", "marks": "Y", "cells": {"1": cell}}]}
    doc = StageDoc(key="00", md=md, doc_type="requests_for_production", hint="requests_for_production")
    return md, stage.run(_job(tmp_path, Model(**{reading.STAGE: read, grid.STAGE: g}), [rule]), doc)


#: Each seeded shape whose sentence also says something the rule never named.
OBJECTS_AND_PRODUCES = (
    "Responding Party objects to this Request on the ground that it is overbroad and will produce the bills."
)
SHARED = {
    "objects_and_will_produce": (OBJECTS_AND_PRODUCES, (OBJECTS_AND_PRODUCES,)),
    "two_grounds_one_removed": (BURDEN, (BURDEN,)),
    "a_production_sentence_named": (ANSWER, (ANSWER,)),
}


@pytest.mark.parametrize("case", list(SHARED))
def test_a_sentence_that_also_says_something_else_is_never_cut(tmp_path, case):
    """F6: the grid named a whole sentence for a removal, and the sentence also
    answered the request; it was cut whole. Now nothing of it is cut, and the
    notes say the rule was not confirmed because the sentence says more."""
    answer, named = SHARED[case]
    md, res = _cut(tmp_path, answer, named)
    assert res.md == md and not res.applied
    assert [(x.source, x.item, x.reason) for x in res.left] == [("rule:r7", "2", left_notes.SHARED)]
    assert res.notes == (
        f"Response 2: {NAMED} was not confirmed; the sentence the rule would remove also says something else, "
        "so it was left.",
    )


def test_a_named_sentence_whose_lead_alone_could_go_is_left(tmp_path):
    """Review R1-6: the grid names "Without waiving said objections, Responding
    Party will produce ..." whole; cutting its lead alone kept the rest and
    reported the removal done. Now nothing is cut and the rule is named."""
    said = f"Without waiving said objections, {ANSWER}"
    md, res = _cut(tmp_path, f"{LEAD} {said}", (said,), keys=())
    assert res.md == md and not res.applied
    assert [(x.item, x.reason) for x in res.left] == [("2", left_notes.SHARED)]


@pytest.mark.parametrize("colon", [False, True])
def test_a_removed_transition_lead_in_carrying_an_answer_loses_the_lead_only(tmp_path, monkeypatch, colon):
    """Review R1-1: a transition part that carries an answer behind its lead
    ("..., Responding Party will produce the following documents:") was cut
    whole as the lead-in clause. The clause now ends at its first comma."""
    rest = "Responding Party will produce the following documents:" if colon else ANSWER
    res = _never_comply(
        tmp_path, monkeypatch, {"t": "Without waiving said objections,"},
        f"{LEAD} Without waiving said objections, {rest}", "t", "judged", kind="transition",
    )  # fmt: skip
    body = _body(res)
    assert "Without waiving" not in body and rest in body, body
    assert [(a.source, a.item) for a in res.applied] == [("rule:r9", "2")] and not res.left


def test_a_tail_that_carries_an_answer_is_never_cut(tmp_path, monkeypatch):
    """The part left leading into the removed words still says something
    ("will produce the following:"): cutting it with them would cut an answer."""
    answer = f"{LEAD} Responding Party will produce the following:\n\n{COMPLY}"
    rows = [*BOOK_ROWS, {"key": "comply", "kind": "disposition", "names": ["comply"], "sets": [],
                         "source": "invented", "text": COMPLY}]  # fmt: skip
    monkeypatch.setattr(sys.modules[__name__], "BOOK_ROWS", rows)
    md, res = _cut(tmp_path, answer, keys=("comply",))
    assert res.md == md and [x.reason for x in res.left] == [left_notes.SHARED]


def test_a_sentence_the_rule_quotes_is_cut_and_one_it_does_not_is_left(tmp_path):
    """The clause's own words may be cut; another sentence the grid names may not."""
    other = "Plaintiff will supplement this response."
    md, res = _cut(tmp_path / "a", f"{LEAD} {other}", (other,), keys=())
    assert res.md == md and res.left[0].reason == left_notes.SHARED
    own = "Plaintiff reserves the right to amend."
    _md, res = _cut(tmp_path / "b", f"{LEAD} {own}", (own,), keys=())
    assert _body(res) == LEAD and not res.left and res.applied


def test_a_whole_book_entry_the_removal_names_is_cut(tmp_path):
    entry = PRIV.replace("request", "Request")
    quote = "Never use the privacy objection"
    _md, res = _cut(tmp_path, f"{LEAD} {entry}", (entry,), keys=("privacy",), quote=quote, rule=PRIVACY_RULE)
    assert _body(res) == LEAD and not res.left and res.applied


def test_a_book_sentence_the_removal_does_not_name_is_never_cut(tmp_path):
    """The seeded falsifier: the grid names the firm's own production sentence
    (a book entry, keyed) for a removal of the overbroad objection. A keyed
    part counts only for the entries the removal names: shared_sentence."""
    produce = "Responding Party will produce all documents, which can be found at Exhibit A."
    md, res = _cut(tmp_path, f"{LEAD} {produce}", (produce,))
    assert res.md == md and [(x.item, x.reason) for x in res.left] == [("2", left_notes.SHARED)]


def test_a_run_with_nothing_left_keeps_todays_notes_and_record(tmp_path):
    """No rule left: no new line, no new row, the kept result as before."""
    res = stage.run(_job(tmp_path, Model()), _doc())
    assert not res.left and not any("not confirmed" in n or "not checked" in n for n in res.notes)
    kept = json.loads((tmp_path / stage.DIR / "00.json").read_text())
    assert kept == {"applied": [vars(a) for a in res.applied], "left": [], "findings": [], "notes": list(res.notes)}


def test_a_keyed_tail_that_still_says_something_is_never_cut(tmp_path, monkeypatch):
    """Review R1-2: the part left leading into the removed words is a book
    sentence (keyed) that still says something; only a removed entry's own
    sentence or a bare transition goes with the words."""
    lead_in = "Responding Party will produce the following documents:"
    answer = f"{LEAD} {lead_in}\n\n{COMPLY}"
    rows = [*BOOK_ROWS, {"key": "comply", "kind": "disposition", "names": ["comply"], "sets": [],
                         "source": "invented", "text": COMPLY},
            {"key": "following", "kind": "disposition", "names": ["following"], "sets": [],
             "source": "invented", "text": lead_in}]  # fmt: skip
    monkeypatch.setattr(sys.modules[__name__], "BOOK_ROWS", rows)
    md, res = _cut(tmp_path, answer, keys=("comply",))
    assert res.md == md and [x.reason for x in res.left] == [left_notes.SHARED]


@pytest.mark.parametrize(
    "answer",
    [
        "Responding Party objects to this Request on the ground that it is overbroad, and will produce all "
        "responsive documents.",
        "Responding Party objects to this Request on the ground that it is overbroad and seeks privileged information.",
    ],
    ids=["and_will_produce", "two_grounds"],
)
def test_the_entrys_words_inside_a_longer_sentence_are_left_and_named(tmp_path, answer):
    """Review R1-5: a removal by key found no part to cut, because the entry's
    words run on inside a longer sentence, and ended with no row and no note.
    Now it is left, named."""
    md, res = _cut(tmp_path, answer)
    assert res.md == md and not res.applied
    assert [(x.item, x.reason) for x in res.left] == [("2", left_notes.SHARED)]
    assert res.notes and "not confirmed" in res.notes[0]


def test_a_refused_rule_read_is_paid_for_once_per_run(tmp_path, monkeypatch):
    """Review R1-4: each response document asked the refused read again. The
    refusal is kept for the same unread rules in the same run: the second
    document makes no model call. A changed rule is asked again; a resume is a
    new run (review N2) and asks once more, so an outage that has passed is not
    carried past it."""
    model = Model(**{reading.STAGE: "{}"})
    first = stage.run(_job(tmp_path, model), _doc())
    paid = len(model.calls)
    assert paid and first.left[0].reason == left_notes.UNCHECKED_READ
    second = stage.run(_job(tmp_path, model), StageDoc(key="01", md=MD, doc_type="requests_for_production",
                                                         hint="requests_for_production"))  # fmt: skip
    assert len(model.calls) == paid and second.left[0].reason == left_notes.UNCHECKED_READ
    # review F2/N2: the refused-rules record keeps the rules it could not read, the reader and the run
    record = json.loads((tmp_path / stage.DIR / "refused-rules.json").read_text())
    assert record["shas"] == sorted(reading.sha(r) for r in RULES) and record["problems"]
    assert (record["reader"], record["run"]) == (reading.READER_VERSION, reading.RUN)
    changed = [{**RULES[0], "text": RULES[0]["text"] + " Invented addition."}, *RULES[1:]]
    fresh = Model(**{reading.STAGE: "{}"})
    stage.run(_job(tmp_path, fresh, changed), _doc())
    assert fresh.calls  # a changed rule is a new set: asked again
    monkeypatch.setattr(reading, "RUN", "a-resumed-run")
    healthy = Model()
    resumed = stage.run(_job(tmp_path, healthy), _doc())  # the outage passed
    assert healthy.stages()[0] == reading.STAGE  # asked again on the resume
    assert not any(x.reason == left_notes.UNCHECKED_READ for x in resumed.left)


def test_a_rule_is_named_past_its_abbreviations_and_capped():
    """Review R1-8: the name was cut at "Cal."."""
    cite = "Always cite Cal. Code Civ. Proc. section 2031.240 when withholding documents."
    assert left_notes.words(cite + " Second sentence.") == f'"{cite}"'
    # a number before a stop ends the sentence (round-2 probe)
    assert left_notes.words("Never object to Request No. 5. Always answer it.") == '"Never object to Request No. 5."'
    long = "Always " + "say the invented words again " * 10 + "now."
    got = left_notes.words(long)
    assert got.endswith('..."') and len(got) <= left_notes.CAP + 5


def test_a_conflict_and_a_recheck_on_one_document_keep_their_own_records(tmp_path):
    """Review F7: both were written to refused-<doc>.json, the later over the
    earlier, so SMD read the wrong problem list. Each has its own file (the
    stage's conflict and recheck tests above read them back by these names),
    and the hourly line names the matching one."""
    from bin.lib import work_health_drafting as triage

    (tmp_path / stage.DIR).mkdir(parents=True, exist_ok=True)
    reading.refused(tmp_path, "00-conflict", "rule_unmet_conflict: document 00", ["invented conflict"])
    reading.refused(tmp_path, "00-recheck", "rule_unmet_recheck: document 00", ["invented recheck"])
    for kind in ("conflict", "recheck"):
        kept = json.loads((tmp_path / stage.DIR / f"refused-00-{kind}.json").read_text())
        assert kept["problems"] == [f"invented {kind}"]
        assert f"refused-<document>-{kind}.json" in triage.CODE_STEPS[f"rule_unmet_{kind}"]


class _SecondBatchRefused(Model):
    """The rule read: the first batch answered, every later batch refused."""

    def __call__(self, stage_name, system, user, max_tokens):
        self.calls.append((stage_name, user))
        if stage_name != reading.STAGE or len(self.calls) == 1:
            return json.dumps(self.answers[stage_name])
        return "{}"


def test_a_refusal_after_a_verified_batch_is_paid_for_once(tmp_path, monkeypatch):
    """Review N1: the refused record's key was taken before the read, while the
    read keeps a batch it verified before it refuses, so the next document's
    key differed and it asked once more. The key is taken after the failure."""
    rules = [{"rule_id": f"x{n}", "text": f"Rule {n}: on every production response object that it is cumulative."}
             for n in range(8)]  # fmt: skip
    clause = {"quote": "object that it is cumulative", "standing": True, "act": "add_objection",
              "doc_types": ["rfp_response"], "grounds": ["cumulative"], "when": "always"}  # fmt: skip
    first = {"rules": [{"rule": f"x{n}", "clauses": [clause]} for n in range(reading.BATCH)]}
    model = _SecondBatchRefused(**{reading.STAGE: first})
    res = stage.run(_job(tmp_path, model, rules), _doc())
    paid = len(model.calls)
    assert res.left and res.left[0].reason == left_notes.UNCHECKED_READ
    cached = reading.unread(tmp_path, rules)
    assert len(cached) == 8 - reading.BATCH  # the first batch was kept
    record = json.loads((tmp_path / stage.DIR / "refused-rules.json").read_text())
    assert record["shas"] == cached and record["reader"] == reading.READER_VERSION
    for key in ("01", "02"):  # documents 2 and 3
        again = stage.run(_job(tmp_path, model, rules), StageDoc(key=key, md=MD, doc_type="requests_for_production",
                                                                  hint="requests_for_production"))  # fmt: skip
        assert again.left[0].reason == left_notes.UNCHECKED_READ
    assert len(model.calls) == paid


def test_a_refusal_kept_under_an_older_reader_is_asked_once_more(tmp_path, monkeypatch):
    """Review N2: a release that fixes the reader asks the refused rules again."""
    model = Model(**{reading.STAGE: "{}"})
    stage.run(_job(tmp_path, model), _doc())
    paid = len(model.calls)
    monkeypatch.setattr(reading, "READER_VERSION", reading.READER_VERSION + 1)
    stage.run(_job(tmp_path, model), _doc())
    assert len(model.calls) > paid
    paid = len(model.calls)
    stage.run(_job(tmp_path, model), _doc())  # kept again under the new reader: no third ask
    assert len(model.calls) == paid
