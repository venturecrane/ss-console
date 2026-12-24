"""Every refusal and note the lead receives says what it means and what to do next (lead_says.py).

Structure only, never wording: a say is there and non-empty; every row_tools verb it names is one row_tools has;
every ending it names is an OUTCOME the lead may end with; every file it names is one the code writes. Each code is
fired through the real function that makes it. Every name, value and file here is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import (
    check_agent,
    check_bound,
    check_exits,
    check_refuse,
    exhibit_names,
    facts_question,
    lead_says,
    prepare_reads,
    result_bar,
    result_check,
    result_format,
    result_preferences,
    result_structure,
    row_examples,
    row_tools,
    signer_said,
    verify_carried,
    verify_pictures,
    voice_inputs,
)
from workrunner_adapters.tests.check_support import Model, bill, doc, file_of, home_of, run, world
from workrunner_adapters.tests.test_exhibit_check import CLIENT, MINE, THEIRS, _run, home, pages

__all__ = ["home", "pages", "world"]  # the fixtures, used by name

BILLS = "invented-clinic.pdf"
BILL_PAGE = "Invented Clinic statement. Billed 410.00. Paid 120.00."
LETTER = "Invented Clinic billed $410.00 for the visit."
#: The endings the lead may end a row with (ops-machine/finisher/lead-brief.md, bin/ops-monitor's OUTCOME line).
OUTCOMES = frozenset({"READY TO FILE", "ALREADY ANSWERED", "NOTHING ASKED"})
#: Each file a say may name, by the constant of the code that writes it (or, for result.json, reads the lead's).
FILES = {
    result_check.CHECK_JSON: "result_check.CHECK_JSON",
    check_bound.QUOTES: "check_bound.QUOTES",
    exhibit_names.OUT: "exhibit_names.OUT",
    voice_inputs.TEXT: "voice_inputs.TEXT",
    result_preferences.KEPT: "result_preferences.KEPT",
    signer_said.LAID: "signer_said.LAID",
}
#: The lead's own result.json (check_dry ``RESULTS``) and the recipe's why.json (row_recipe) are read, not written.
READ_FILES = {"result.json", "why.json"}

#: Every say the lead can be given that is written as a constant: this file's and those the brief's rows touched.
TEXTS = [
    *lead_says.SAYS.values(),
    *(say for _start, say in lead_says.PREFIXES),
    *(say for _end, say in lead_says.SUFFIXES),
    lead_says.GENERIC,
    lead_says.ROW_GENERIC,
    *lead_says.FAILED_BY_VERB.values(),
    check_exits.SAY,
    *check_exits.SAYS.values(),
    check_refuse.NOT_RUN_SAY,
    facts_question.SAY,
    facts_question.STANDS_SAY,
    *result_bar.SAY.values(),
    result_format.VOICE_SAY,
    result_format.DIFFERS_SAY,
    verify_carried.SAY,
    verify_carried.NAMED_SAY,
    verify_pictures.SAY,
    result_structure.HARD_SAY,
    result_structure.PASSED_SAY,
    result_structure.SOFT_SAY,
]


def _verbs(text: str) -> set[str]:
    """The row_tools verbs a say names: a word right after ``row_tools`` (backticked or not), a backticked word
    followed by ``<row>``, and any ``examples-`` word."""
    named = set(re.findall(r"row_tools `?([a-z][a-z-]*)`?", text))
    named |= set(re.findall(r"`([a-z][a-z-]*)` <row>", text))
    return named | set(re.findall(r"\b(examples-[a-z]+)\b", text))


def _endings(text: str) -> set[str]:
    """The endings a say names: a run of capital words after ``end`` (``end OUTCOME: <ending>`` too)."""
    return set(re.findall(r"\b[Ee]nds? (?:with )?(?:OUTCOME: )?([A-Z]{2,}(?: [A-Z]{2,})+)", text))


def _files(text: str) -> set[str]:
    return set(re.findall(r"\b([a-z][\w-]*\.(?:json|txt))\b", text))


def test_the_rule_finds_what_it_is_for() -> None:
    """FALSIFIER of the three rules below: each finds a verb, an ending and a file where one is named."""
    said = (
        "Run row_tools `fetch` then `save` <row>, read check.json and end READY TO FILE, or end OUTCOME: NOTHING ASKED."
    )
    assert _verbs(said) == {"fetch", "save"} and _files(said) == {"check.json"}
    assert _endings(said) == {"READY TO FILE", "NOTHING ASKED"}


def test_every_verb_a_say_names_is_one_row_tools_has() -> None:
    named = set().union(*map(_verbs, TEXTS))
    assert named and named <= set(row_tools.VERBS), named - set(row_tools.VERBS)


def test_every_ending_a_say_names_is_an_outcome_the_lead_may_end_with() -> None:
    named = set().union(*map(_endings, TEXTS))
    assert named and named <= OUTCOMES, named - OUTCOMES


def test_every_file_a_say_names_is_one_the_code_writes() -> None:
    named = set().union(*map(_files, TEXTS))
    assert named and named <= set(FILES) | READ_FILES, named - set(FILES) - READ_FILES


def test_a_code_with_no_words_raises_under_test_and_says_something_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FALSIFIER: a bare code cannot ship through a tested path, and a live check never crashes for want of words."""
    made_up = "invented_code_with_no_words"
    with pytest.raises(ValueError, match=made_up):
        lead_says.said({"code": made_up})
    with pytest.raises(ValueError, match=made_up):
        lead_says.row_line(made_up)
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    got = lead_says.said({"code": made_up})["say"]
    assert got.strip() and made_up in got and lead_says.row_line(made_up).strip()


def test_a_finding_that_carries_its_own_say_keeps_it() -> None:
    own = {"code": "format_differs", "say": "own"}
    assert lead_says.said(own) is own


#: Every code a run-time family catches that reaches the lead, as the code builds it (row_tools, row_library,
#: row_recipe, side_run, exhibit_tool, still_ours): grepped from the source, each with its own act where it needs one.
FAMILY_CODES = (
    "thread_unread", "listing_unread", "fetch_refused", "library_unread", "voice_unread", "clients_none",
    "client_names_unread", "matter_listing_unread", "handover_row_unread", "refused:prepare_running",
    "refused:recipe_running", "refused:recipe_running_for_another_client", "refused:over_cap",
    "refused:prepare_run_is_started_by_prepare", "refused:recipe_run_is_started_by_recipe", "failed:no_matter",
    "failed:not_started", "failed:no_ending", "failed:recipe_error", "failed:step_in:pull_failed", "mailbox_unread",
    "claim_number_not_record", "fetch_failed",
)  # fmt: skip


def test_codes_that_need_different_acts_never_share_one_line() -> None:
    """The seat-read family, the refusals and the runs' failures by verb: each that needs its own act has its own."""
    own = ["library_unread", "voice_unread", "fetch_refused", "thread_unread", "listing_unread",
           "refused:prepare_running", "refused:recipe_running", "refused:recipe_running_for_another_client",
           "refused:over_cap", "fetch_failed"]  # fmt: skip
    says = [lead_says.known(c) for c in own]
    assert all(says) and len(set(says)) == len(own)
    by_verb = {v: lead_says.known("failed:no_ending", v) for v in ("prepare", "recipe-run", "")}
    assert len(set(by_verb.values())) == 3 and all(by_verb.values())
    assert all(lead_says.known(c) for c in FAMILY_CODES)


def test_a_runs_failure_is_matched_before_a_tools_suffix() -> None:
    """``failed:step_in:pull_failed`` is a run's failure (its verb's words), never the ``_failed`` of a tool."""
    end = "failed:step_in:pull_failed"
    assert lead_says.known(end) != lead_says.FAILED_SUFFIX[1]
    assert lead_says.known(end, "recipe-run") == lead_says.FAILED_BY_VERB["recipe-run"]


def test_a_recipe_that_fails_to_start_is_said_by_its_code_and_never_sent_to_a_why_json() -> None:
    """FALSIFIER (review 3, third finding): a start writes no why.json (row_recipe ``start``), so its failure is said
    by its own code: the case to set, the client to name, the seat read to retry."""
    from workrunner_adapters import row_recipe

    for why in ("no_matter", "no_client", "client_names_unread", "matter_listing_unread"):
        got = lead_says.known(f"failed:{why}", "recipe")
        assert got == lead_says.known(why) and row_recipe.WHY not in got, why
    assert row_recipe.WHY in lead_says.FAILED_BY_VERB["recipe-run"]  # the run's ending, where _close writes it
    assert lead_says.known("failed:not_started", "recipe") == lead_says.known("failed:not_started", "prepare")


def test_a_rehearsal_and_the_seat_verbs_good_ends_print_only_their_last_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER (review 3, fourth and sixth findings): the rehearsal's end is the token ``recipe``, and ``open`` and
    ``new <hash>`` are words: each printed the row generic above a line that needs none."""
    from workrunner_adapters import rehearse_seat, row_recipe

    home = tmp_path / "case" / "workrunner" / "owed-5"
    home.mkdir(parents=True)
    (tmp_path / "case" / rehearse_seat.MARKER).write_text("{}")  # a case home above the row (row_recipe ``refused``)
    rehearsal = row_recipe.start(None, home, {"id": "owed-5"}, ["chronology"], [])
    assert rehearsal == row_recipe.REHEARSAL
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    for verb, end in (("recipe", rehearsal), ("seat", "open"), ("seat", "new 0123abcd"), ("seat", "ok")):
        monkeypatch.setattr(row_tools, "run", lambda *_a, e=end, **_k: e)
        row_tools.main([verb, "owed-5", "chronology", *_WHERE, str(tmp_path / "plain")])
        assert capsys.readouterr().out.strip().splitlines() == [f"{verb.upper()} owed-5 {end}"], (verb, end)


class _Refuses:
    """The broker's refusal of the lead's ``matter``, through the seat: not an id and a number."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "bad_matter"}


def test_a_matter_the_broker_refuses_as_malformed_gets_the_matter_refused_words() -> None:
    end = row_tools.matter(_Refuses(), "owed-5", ["NUM-1", "id-1"])
    assert end == "bad_matter" and lead_says.row_line(end, "matter") == f"{end}: {lead_says.SAYS['matter_refused']}"


def test_a_row_line_names_its_code_once_and_a_status_line_has_no_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    line = lead_says.row_line("invented_end_with_no_words")
    assert line.count("invented_end_with_no_words") == 1 and result_check.CHECK_JSON not in line
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    for verb, rest, end in (("recipe", ["status"], "client failed:no_ending; other running"),
                            ("recipe", ["status"], "not_started"), ("prepare", [], "running")):  # fmt: skip
        monkeypatch.setattr(row_tools, "run", lambda *_a, e=end, **_k: e)
        row_tools.main([verb, "owed-5", *rest, *_WHERE, str(tmp_path)])
        assert capsys.readouterr().out.strip().splitlines() == [f"{verb.upper()} owed-5 {end}"]


def test_codes_built_at_run_time_have_words_by_their_declared_rule() -> None:
    for code in ("claim_number_not_record", "library_unread", "fetch_seat_down", "refused:over_cap", "failed:stalled",
                 "check_failed"):  # fmt: skip
        assert lead_says.known(code), code


def _all_said(check: dict[str, Any]) -> None:
    for f in [*check["findings"], *check["notes"]]:
        assert isinstance(f.get("say"), str) and f["say"].strip(), f["code"]


def test_every_finding_and_note_of_whose_pages_says_what_to_do(home: Path, tmp_path: Path, pages: Any) -> None:
    """page_not_read, other_persons_page and the patient-of-record codes, through result_check.run."""
    blank, theirs = b"%PDF invented blank", b"%PDF invented theirs"
    pages[blank], pages[theirs] = [MINE, ""], [MINE, THEIRS]
    got = _run(home, tmp_path, "Exhibit A.pdf", blank)
    assert "page_not_read" in {f["code"] for f in got["findings"]}
    _all_said(got)
    got = _run(home, tmp_path / "b", "Exhibit B.pdf", theirs)
    assert "other_persons_page" in {f["code"] for f in got["findings"]}
    _all_said(got)
    por = {"name": "Rowan Invented", "why": "the decedent"}
    for message, entry, code in (("Exhibit C.pdf filed.", por, "patient_of_record_not_in_reply"),
                                 ("Exhibit C.pdf filed.", {"name": "Rowan"}, "patient_of_record_needs_a_full_name_and_why")):  # fmt: skip
        got = _run(home, tmp_path / code, "Exhibit C.pdf", theirs, message=message, patient_of_record=entry)
        assert code in {f["code"] for f in got["findings"]} and CLIENT["name"] not in json.dumps(got)
        _all_said(got)


def test_a_dropped_preference_says_why_by_its_own_what(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-3"
    home.mkdir(parents=True)
    notes = result_preferences.checked(home, {"form": "new_document", "preferences": [{"quote": "q", "kind": "k"}]})
    (note,) = notes
    shown = result_check._written(home, [], notes, [], [])
    (kept,) = shown.notes
    assert kept["code"] == "preference_dropped" and note["what"] in kept["say"] and "{what}" not in kept["say"]


def _partial(home: Path, notes: list[dict[str, Any]], skipped: list[str]) -> None:
    """The notes as check.json writes them: every checker_partial with its say."""
    assert any(n["code"] == check_agent.PARTIAL for n in notes)
    result_check._written(home, [], notes, [], skipped)
    written = json.loads((home / result_check.CHECK_JSON).read_text())["notes"]
    partial = [n for n in written if n["code"] == check_agent.PARTIAL]
    assert partial and all(n.get("say", "").strip() for n in partial)


def test_every_way_the_checker_reads_too_little_says_what_to_do(
    tmp_path: Path, world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = {"bills": [bill("$410.00", BILLS, 1)]}
    # A malformed answer twice: a section unread (ask_question).
    home = home_of(tmp_path / "a", {BILLS: [BILL_PAGE]})
    _found, notes, skipped = run(home, [file_of(doc(LETTER))], Model(lambda u, r: "not json"), good)
    _partial(home, notes, skipped)
    # No page to read against: nothing handed, no text.
    home = home_of(tmp_path / "b", {BILLS: [""]})
    _found, notes, skipped = run(home, [file_of(doc(LETTER))], Model(), {})
    _partial(home, notes, skipped)
    # A check with nothing to ask (check_exits) and none of the documents read.
    home = home_of(tmp_path / "c", {BILLS: [BILL_PAGE]})
    ctx = check_agent.Ctx(home, {}, {}, [file_of(doc(LETTER))], None, {}, {})
    monkeypatch.setattr(check_exits, "askable", lambda _ctx: 3)
    _found, notes, skipped = check_exits.unread(ctx, check_exits.NO_UNITS)
    _partial(home, notes, skipped)
    # No room left at all: nothing read.
    monkeypatch.setattr(check_agent, "limit_of", lambda *_a: 0.0)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda _h: 0.0)
    home = home_of(tmp_path / "d", {BILLS: [BILL_PAGE]})
    _found, notes, skipped = run(home, [file_of(doc(LETTER))], Model(), good)
    _partial(home, notes, skipped)


_WHERE = ("--seat-app", "hermes-example", "--repo", str(Path(__file__).resolve().parents[3]), "--home")


class _Seat:
    """The seat's answer to the lead's ``matter``: the Operator set another case."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "operator_matter"}


def test_a_row_tool_refusal_is_printed_with_its_words_before_the_last_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    end = row_tools.matter(_Seat(), "owed-5", ["NUM-1", "id-1"])
    assert end == "operator_matter"
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    monkeypatch.setattr(row_tools, "run", lambda *_a, **_k: end)
    assert row_tools.main(["matter", "owed-5", "NUM-1", "id-1", *_WHERE, str(tmp_path)]) == 1
    *said, last = capsys.readouterr().out.strip().splitlines()
    assert last == f"MATTER owed-5 {end}" and said[-1].startswith(f"{end}: ") and said[-1][len(end) + 2 :].strip()
    monkeypatch.setattr(row_tools, "run", lambda *_a, **_k: "3")
    assert row_tools.main(["list", "owed-5", *_WHERE, str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip().splitlines() == ["LIST owed-5 3"]  # a verb that ended well: no words


def test_a_refused_keep_prints_its_reason_with_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """examples-keep's reason is on its EXAMPLE line, not its end: its words are printed beside it."""
    from workrunner_adapters import library_find as F

    home = tmp_path / "workrunner" / "owed-6"
    monkeypatch.setattr(F, "resolve", lambda *_a: ("invented_kind", ""))
    monkeypatch.setattr(F, "found", lambda _d: {"N1": {"id": "N1", "sha256": "0" * 64}})
    for reason, where in (("why_needed", {}), ("signed_as_needed", {"why": "the firm's own finished paper"})):
        assert row_examples.keep(None, home, {"id": "owed-6"}, "invented", "N1", where, stock=object()) == "refused"
        out = capsys.readouterr().out.splitlines()
        assert out[0] == f"EXAMPLE refused {reason}" and out[1].startswith(f"{reason}: ") and out[1][len(reason) + 2 :]


#: Every last line each row_tools verb can end with, an example of each, and the file:line that returns it (the
#: derive test below finds these returns in the code). The gate's ends come before every verb's (row_tools ``gate``).
#: The seat's and the broker's own codes (handover_seat.py, handover_settle.py, library_find's seat answers) are typed
#: here by hand with their file:line: they are answered across the seat call, where no scan of this code reaches.
GATE = [("not_this_sessions_row", "row_tools.py:127"), ("held_by_person", "row_tools.py:129"),
        ("handover_row_unread", "still_ours.py:95")]  # fmt: skip
VERB_ENDS: dict[str, list[tuple[str, str]]] = {
    "new": [("3", "row_tools.py:185"), ("thread_unread", "row_tools.py:182")],
    "thread": [("4", "row_tools.py:245"), ("mail_unread", "row_tools.py:201")],
    "seat": [("ok", "handover_job.py:252"), ("open", "handover_job.py:249"), ("new 0123abcd", "handover_job.py:257")],
    "list": [("2", "row_tools.py:271"), ("no_matter", "row_tools.py:261"), ("listing_unread", "row_tools.py:264")],
    "fetch": [("2 failed 1", "row_tools.py:304"), ("no_matter", "row_tools.py:285"),
              ("fetch_refused", "row_tools.py:293")],
    "related": [("2", "row_tools.py:430"), ("thread_first", "row_tools.py:414")],
    "matter": [("ok id-1", "row_tools.py:439"), ("usage", "row_tools.py:435"), ("matter_refused", "row_tools.py:439"),
               ("bad_matter", "handover_seat.py:185, handover_settle.py:160"), ("no_matter_read", "handover_seat.py:189"),
               ("matter_not_found", "handover_seat.py:191"), ("matter_mismatch", "handover_seat.py:193"),
               ("staged", "handover_settle.py:162"), ("operator_matter", "handover_settle.py:170"),
               ("not_the_workspaces", "handover_settle.py:197")],
    "cases": [("2", "row_tools.py:451"), ("usage", "row_tools.py:443"), ("cases_unread", "row_tools.py:445")],
    "read": [("saved 2 unsaved 0", "row_tools.py:333"), ("fetch_first", "row_tools.py:319"),
             ("usage", "row_tools.py:589")],
    "save": [("saved 1", "row_tools.py:371"), ("fetch_first", "row_tools.py:357"), ("no_such_page", "row_tools.py:360"),
             ("reading_unread", "row_tools.py:364"), ("usage", "row_tools.py:591")],
    "library": [("3", "row_library.py:151"), ("2 signer_unread", "row_library.py:151"),
                ("0 empty_slot", "row_library.py:157"), ("no_such_name", "row_library.py:157"),
                ("no_kind", "row_library.py:107"), ("signer_unread", "row_library.py:114"),
                ("library_unread", "row_library.py:86, 89"), ("voice_unread", "row_library.py:92")],
    "examples-find": [("2", "row_examples.py:74"), ("0", "row_examples.py:61"), ("none_pulled", "row_examples.py:66"),
                      ("kind_name", "library_find.py:128"), ("unknown_kind", "library_find.py:133"),
                      ("ledger_unreadable", "library_find.py:484"), ("record_unread", "library_find.py:257"),
                      ("library_unreadable", "library_find.py:261"), ("nothing_listed", "library_find.py:265"),
                      ("usage", "row_examples.py:112")],
    "examples-keep": [("3", "row_library.py:151"), ("refused", "library_find.py:581-590"),
                      ("seat_behind", "library_find.py:600"), ("not_kept", "library_find.py:602"),
                      ("not_from_this_find", "row_examples.py:92"), ("kind_name", "library_find.py:128"),
                      ("unknown_kind", "library_find.py:133"), ("usage", "row_examples.py:115")],
    "exhibit": [("4 pages", "exhibit_tool.py:461"), ("usage", "exhibit_tool.py:239"),
                ("fetch_first", "exhibit_tool.py:251"), ("no_matter", "exhibit_tool.py:71"),
                ("clients_none", "exhibit_tool.py:75"), ("cannot_open 1", "exhibit_tool.py:164"),
                ("other_persons_page 2", "exhibit_tool.py:414"), ("nothing_kept f1: every page left out",
                 "exhibit_tool.py:435, 443"), ("needs_read 2", "exhibit_tool.py:300"),
                ("build_failed ValueError", "exhibit_tool.py:304"),
                ("pages_do_not_add_up f1: 3 in the file, 2 in the exhibit, 0 left out", "exhibit_tool.py:339")],
    "prepare-run": [("refused:prepare_run_is_started_by_prepare", "row_tools.py:490"),
                    ("ready", "prepare_matter.py:367"), ("continue:prepare.unreachable.handover_row",
                     "prepare_matter.py:352"), ("failed:handover_not_ours", "prepare_matter.py:354"),
                    ("failed:no_cap", "prepare_matter.py:358"), ("failed:prepare_error", "prepare_matter.py:364"),
                    ("failed:invented_code", "prepare_matter.py:366"),
                    ("continue:prepare.unreachable.pull_matter", "prepare_reads.py:369"),
                    ("failed:pull_refused", "prepare_reads.py:370"), ("failed:no_matter", "row_tools.py:512")],
    "recipe-run": [("refused:recipe_run_is_started_by_recipe", "row_recipe.py:350"), ("<REHEARSAL>", "row_recipe.py:347"),
                   ("failed:recipe_error", "row_recipe.py:352"), ("failed:no_recipe", "row_recipe.py:368"),
                   ("failed:no_matter", "row_recipe.py:371 (units)"), ("refused:over_cap", "row_recipe.py:385"),
                   ("failed:client_names_unread", "row_recipe.py:371 (units)"),
                   ("failed:no_client", "row_recipe.py:371 (units)"),
                   ("failed:more_than_one_client_name_one", "row_recipe.py:371 (units)"),
                   ("failed:client_no_surname", "row_recipe.py:371 (units)"),
                   ("failed:deadline", "row_recipe.py:400"), ("failed:stalled", "row_recipe.py:409"),
                   ("failed:matter_listing_unread", "row_recipe.py:379 (_changed)"),
                   ("done /invented/Chron.docx", "row_recipe.py:412"), ("failed:no_ending", "row_recipe.py:412"),
                   ("failed:step_in:no_ending", "row_recipe.py:329 (_close)")],
    "prepare": [("ready", "row_tools.py:462"), ("running", "row_tools.py:464"), ("started", "side_run.py:97"),
                ("failed:no_matter", "row_tools.py:478 (prepare.out, row_tools.py:512)"),
                ("failed:pull_refused", "row_tools.py:478 (prepare.out, prepare_reads.py:370)"),
                ("failed:runtime_error", "row_tools.py:478 (prepare.out, a crash, row_tools.py:711)"),
                ("failed:not_started", "side_run.py:95"), ("refused:recipe_running", "side_run.py:67"),
                ("refused:over_cap 1.00", "side_run.py:83")],
    "recipe": [("started", "side_run.py:97"), ("running", "side_run.py:69"), ("done /invented/Chron.docx",
               "row_recipe.py:125"), ("usage: recipe <row> chronology [-- <client name words>] | recipe <row> status", "row_recipe.py:116"),
               ("<REHEARSAL>", "row_recipe.py:118"), ("failed:no_matter", "row_recipe.py:121 (units)"),
               ("failed:client_names_unread", "row_recipe.py:121 (units)"),
               ("failed:no_client", "row_recipe.py:121 (units)"),
               ("failed:more_than_one_client_name_one", "row_recipe.py:121 (units)"),
               ("failed:client_no_surname", "row_recipe.py:121 (units)"),
               ("failed:matter_listing_unread", "row_recipe.py:132 (_changed)"),
               ("refused:recipe_running_for_another_client", "row_recipe.py:128"),
               ("refused:prepare_running", "side_run.py:67"), ("refused:over_cap 1.00", "side_run.py:83"),
               ("failed:not_started", "side_run.py:95")],
    "signer-scan": [("started", "signer_said.py (start)"), ("running", "signer_said.py (start)"),
                    ("done", "signer_said.py (wanted)"), ("no_listing", "signer_said.py (wanted)"),
                    ("no_signer", "signer_said.py (wanted)")],
    "signer-scan-run": [("done", "signer_said.py (run)"), ("running", "signer_said.py (run)"), ("no_listing", "signer_said.py (scan)"),
                        ("no_signer", "signer_said.py (scan)"), ("abandoned", "signer_said.py (scan)")],
    "check": [("ok", "row_tools.py:551"), ("failed 2", "row_tools.py:551"), ("usage", "row_tools.py:594")],
}  # fmt: skip
#: Ends given the row generic on purpose, each with why no words of their own fit: none today.
DELIBERATE_GENERIC: dict[tuple[str, str], str] = {}
#: A keep's return whose first word is not the verb's end: kept, it ends with the library's count (row_examples.py:105).
NOT_ENDS = {"kept"}
#: The code each verb's ends come from: (verb, module, functions); every string end those return is listed above.
#: ``:word``: only its first word is the verb's end (row_examples.py:103, ``said.split()[0]``); ``:failed``: the end
#: is it after ``failed:`` (row_recipe.py:121, 132).
SOURCES = [
    ("*", "row_tools", ("gate",)), ("*", "still_ours", ("read",)), ("new", "row_tools", ("new_mail",)),
    ("thread", "row_tools", ("thread",)), ("seat", "handover_job", ("seat_turn",)), ("list", "row_tools", ("listing",)),
    ("fetch", "row_tools", ("fetch",)), ("related", "row_tools", ("related",)), ("matter", "row_tools", ("matter",)),
    ("cases", "row_tools", ("cases",)), ("read", "row_tools", ("read",)), ("save", "row_tools", ("save",)),
    ("library", "row_library", ("library", "_not_read")), ("examples-find", "row_examples", ("find",)),
    ("examples-find", "library_find", ("resolve", "_held", "candidates")),
    ("examples-keep", "row_examples", ("keep",)), ("examples-keep", "library_find", ("resolve",)),
    ("examples-keep", "library_find:word", ("keep",)),
    ("exhibit", "exhibit_tool", ("exhibit", "clients", "_decided", "_cannot_open", "_other", "_emptied", "_add_up",
                                 "_built")),
    ("prepare", "row_tools", ("prepare", "_prepare_run", "reading_failed")), ("prepare", "side_run", ("start", "_claim")),
    ("recipe", "row_recipe", ("start",)), ("recipe", "row_recipe:failed", ("units", "_changed")),
    ("prepare-run", "row_tools", ("prepare_run", "_prepare_run")), ("prepare-run", "prepare_reads", ("pulled",)), ("prepare-run", "prepare_matter", ("again",)),
    ("recipe-run", "row_recipe", ("run", "_drive", "_close")), ("recipe-run", "row_recipe:failed", ("units", "_changed")), ("recipe", "side_run", ("start", "_claim")),
    ("check", "row_tools", ("check",)),
    ("signer-scan", "signer_said", ("verb", "start", "wanted")), ("signer-scan-run", "signer_said", ("run",)),
]  # fmt: skip


#: Each return in the scanned functions that is not a string literal, by its source text, with where its value
#: comes from: a new ``code = "x"; return code`` is in none of these and fails the derive test.
RESOLVED: dict[tuple[str, str], dict[str, str]] = {
    ("row_tools", "gate"): {"still_ours.read(seat, rid)": "still_ours read, scanned (or the row itself)"},
    ("still_ours", "read"): {"got['row']": "the row, not an end"},
    ("row_tools", "new_mail"): {"sum((1 for m in msgs if not thread_lines.queued(m, ours)))": "a count"},
    ("row_tools", "thread"): {"str(len(msgs))": "a count"},
    ("row_tools", "listing"): {"str(len(got.get('files') or []))": "a count"},
    ("row_tools", "save"): {"_save_filed(home, Path(fid), page, reading)": "'saved 1' or a code above (row_tools.py)"},
    ("row_tools", "related"): {"str(len(others))": "a count"},
    ("row_tools", "matter"): {
        "f\"ok {got.get('matter_id') or ''}\".strip() if got.get('ok') else str(got.get('error') "
        "or 'matter_refused')": "closed: transport seat_op (the seat's own refusals: VERB_ENDS matter)"
    },
    ("row_tools", "cases"): {
        "str(len(found))": "a count",
        "str(got.get('error') or 'cases_unread')": "closed: transport seat_op",
    },
    ("row_tools", "prepare"): {
        "reading_failed(home / PREPARE_OUT, rid) or tool_says.said_while(side_run.start(home, 'prepare', begun, home / PREPARE_OUT), tool_says.PREPARE_RUNS, home)": (
            "reading_failed, then side_run start, both scanned"
        ),
        "tool_says.said_while('running', tool_says.PREPARE_RUNS, home)": "'running', as it is",
    },
    ("row_tools", "reading_failed"): {
        "end if end.startswith('failed:') else f'failed:{code}' if code and (not unreachable(code)) else ''": (
            "the run's stored failed: line, or failed:<the crash's code> (VERB_ENDS prepare)"
        ),
    },
    ("row_tools", "prepare_run"): {"end": "_prepare_run's, scanned"},
    ("row_tools", "_prepare_run"): {
        "again(home, seat_app, repo, given)": "prepare_matter again, scanned",
        "end": "prepare_reads pulled, scanned",
    },
    ("row_library", "library"): {
        "'signer_unread' if unread else str(chosen['hold'])": "closed: holds",
        "f'{n} signer_unread' if unread else str(n)": "a count",
        "stop": "_not_read, scanned",
    },
    ("row_examples", "find"): {
        "str(len(got))": "a count",
        "why": "library_find resolve/_held/candidates, scanned",
        "why or '0'": "library_find candidates, scanned",
    },
    ("row_examples", "keep"): {
        "row_library.library(seat, home, row, [key], str(where.get('signer') or ''))": "library, scanned",
        "why": "library_find resolve, scanned",
        "said.split()[0]": "library_find keep's first word, scanned",
    },
    ("library_find", "keep"): {"f\"not_kept {status} {(reasons[0] if reasons else '')}\".strip()": "not_kept"},
    ("exhibit_tool", "clients"): {"str(len(people))": "a count"},
    ("exhibit_tool", "exhibit"): {
        "got": "clients, scanned",
        "_decided(home, out, kind, files, copies, pages, without, "
        "people, por if isinstance(por, dict) else None)": "_decided, scanned",
    },
    ("exhibit_tool", "_decided"): {"held": "_cannot_open/_other/_emptied/_add_up, scanned", "end": "_built, scanned"},
    ("exhibit_tool", "_built"): {"hold.partition(':')[0]": "exhibits.check's hold code, cut at its colon"},
    ("side_run", "start"): {"why": "_claim, scanned"},
    ("row_recipe", "start"): {
        "got": "side_run start, scanned",
        "tool_says.said_while(got, tool_says.RECIPE_RUNS, home)": "side_run start, scanned, as it is",
        "tool_says.said_while(status(home), tool_says.RECIPE_RUNS, home)": "the status line (silent), as it is",
        "why": "refused: REHEARSAL",
        "done[-1]": "a run's 'done <file>'",
    },
    ("row_recipe", "_changed"): {
        "'' if now == known_ids(matter_side(home) / FOLDER / kept) else CHANGED": "no change, or CHANGED, which is dropped, never an end"
    },
    ("row_recipe", "units"): {"[unit]": "the client, not an end"},
    ("row_recipe", "_close"): {"end": "_drive's, scanned, or failed:step_in:<it>"},
    ("row_recipe", "run"): {"end": "_close's, scanned", "why": "refused: REHEARSAL"},
    ("signer_said", "verb"): {"run(seat, home, row)": "run, scanned", "got": "start, scanned"},
    ("signer_said", "start"): {"why": "wanted, scanned"},
    ("signer_said", "run"): {
        "str(got.get('ended') or 'done')": "scan's ended: done, no_listing, no_signer or abandoned (listed)"
    },
}


def _returned(module: str, names: tuple[str, ...]) -> set[str]:
    """Each string a function returns, as a constant or the literal start of an f-string ("" when it has none). Any
    other return must be one :data:`RESOLVED` names, else AssertionError."""
    import ast

    tree = ast.parse((Path(__file__).resolve().parents[1] / f"{module}.py").read_text(encoding="utf-8"))
    out: set[str] = set()

    def of(node: ast.expr) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.add(node.value)
        elif isinstance(node, ast.JoinedStr):
            first = node.values[0] if node.values else None
            out.add(first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else "")
        elif isinstance(node, ast.IfExp):
            of(node.body)
            of(node.orelse)
        elif isinstance(node, ast.BoolOp):
            for v in node.values:
                of(v)
        elif isinstance(node, ast.Tuple) and node.elts:
            of(node.elts[-1])  # library_find's (key, why) and (rows, why): the why

    def literal(node: ast.expr) -> bool:
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            return True
        if isinstance(node, ast.IfExp):
            return literal(node.body) and literal(node.orelse)
        if isinstance(node, ast.BoolOp):
            return all(literal(v) for v in node.values)
        return isinstance(node, ast.Tuple) and (not node.elts or literal(node.elts[-1]))

    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name in names:
            for n in ast.walk(fn):
                if isinstance(n, ast.Return) and n.value is not None:
                    text = ast.unparse(n.value)
                    assert literal(n.value) or text in RESOLVED.get((module, fn.name), {}), (module, fn.name, text)
                    of(n.value)
    return out


def _ends(verb: str) -> list[str]:
    from workrunner_adapters import row_recipe

    return [row_recipe.REHEARSAL if e == "<REHEARSAL>" else e for e, _where in [*GATE, *VERB_ENDS[verb]]]


def test_every_end_a_verb_returns_is_listed() -> None:
    """FALSIFIER: a new ``return "some_code"`` in a verb's code that is not listed here fails, so it cannot fall to the
    row generic unnoticed; so does a verb with no ends listed, and a return of a value this test does not resolve."""
    assert set(VERB_ENDS) == set(row_tools.VERBS)
    with pytest.raises(AssertionError):  # an unresolved return is refused (row_tools ``side`` returns calls)
        _returned("row_tools", ("side",))
    for verb, source, names in SOURCES:
        module, _, how = source.partition(":")
        listed = [e for v in (VERB_ENDS if verb == "*" else [verb]) for e in _ends(v)]
        got_all = {g.split(" ")[0] if how == "word" else g for g in _returned(module, names)} - {"", *NOT_ENDS}
        for got in {f"failed:{g}" for g in got_all} if how == "failed" else got_all:
            assert any(e == got or e.startswith(got) for e in listed), (verb, module, got)


def test_every_end_of_every_verb_is_silent_has_its_own_words_or_is_generic_on_purpose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rests = {"recipe": ["chronology"]}
    for verb in VERB_ENDS:
        for end in _ends(verb):
            token = end.split(" ", 1)[0].rstrip(":")
            if lead_says.ended_well(end, verb, rests.get(verb)) or (verb, token) in DELIBERATE_GENERIC:
                continue
            line = lead_says.row_words(end, verb, rests.get(verb))  # raises under test for a code with no words
            assert line.startswith(f"{token}: ") and lead_says.ROW_GENERIC not in line, (verb, end)


def _keys_once(node: Any) -> list[str]:
    """The keys a dict literal defines, ``**dict.fromkeys((...), v)`` spread in; ValueError on a key given twice
    (Python keeps the last silently, so an earlier say is dead)."""
    import ast

    keys: list[str] = []
    for k, v in zip(node.keys, node.values, strict=True):
        if k is None and isinstance(v, ast.Call) and isinstance(v.args[0], ast.Tuple):
            keys += [ast.literal_eval(e) for e in v.args[0].elts]
        elif isinstance(k, ast.Constant):
            keys.append(k.value)
    if dup := sorted({k for k in keys if keys.count(k) > 1}):
        raise ValueError(f"defined twice: {dup}")
    return keys


def test_no_code_is_given_words_twice() -> None:
    import ast

    def literal(module: str, name: str) -> Any:
        tree = ast.parse((Path(__file__).resolve().parents[1] / f"{module}.py").read_text(encoding="utf-8"))
        (got,) = [
            n.value for n in ast.walk(tree) if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == name
        ]
        return got

    both = ast.Dict(keys=[], values=[])  # SAYS with ROW_SAYS spread in: one dict, read as one
    for module, name in (("lead_says", "SAYS"), ("lead_says_rows", "ROW_SAYS"), ("signer_said", "SAYS")):
        part = literal(module, name)
        both.keys += part.keys
        both.values += part.values
    assert set(_keys_once(both)) == set(lead_says.SAYS)
    with pytest.raises(ValueError, match="defined twice"):  # FALSIFIER: the check sees a duplicate, spread or not
        _keys_once(ast.parse('{"a": 1, **dict.fromkeys(("a", "b"), 2)}', mode="eval").body)
