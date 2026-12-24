"""What the lead's brief names is real in code, and what it no longer says code tells the lead when it is needed.

WHY (2026-12-23). The brief grew in 32 changes and never shrank: each fix's instruction was appended to it instead of
to the tool output or refusal that fires at the moment of need, and 31 of its instructions were already printed by
code. Those sentences left the brief. This holds the structure that is left, never its wording: a verb, an OUTCOME
line or a file the brief names must be one code has, and each instruction that left must still reach the lead from
the code that carries it now. A new verb, outcome or file name added to the brief later is checked the same way.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from workrunner_adapters import (
    exhibit_check,
    exhibit_names,
    facts_question,
    firm_rules,
    handover_job,
    lead_says,
    library_lead,
    page_pairs,
    rehearse_lead,
    result_bar,
    result_format,
    result_structure,
    row_library,
    row_tools,
    verify_carried,
    verify_pictures,
)

ADAPTERS = Path(row_tools.__file__).resolve().parent
BRIEF = ADAPTERS.parent / "ops-machine" / "finisher" / "lead-brief.md"


def _brief() -> str:
    return BRIEF.read_text(encoding="utf-8")


def _named_verbs(text: str) -> set[str]:
    """Each row_tools verb the brief names: a `<verb> <row>` call, a `row_tools <verb>`, or a tool bullet's head."""
    tools = text[text.index("## Your tools") : text.index("## First, work out")]
    found = set(re.findall(r"`([a-z][a-z-]*) <row>", text))
    found |= set(re.findall(r"row_tools[` ]+([a-z][a-z-]*)", text))
    found |= set(re.findall(r"^- `([a-z][a-z-]*)[` ]", tools, re.MULTILINE))
    found |= set(re.findall(r"`(examples-[a-z]+)", text))
    return found


def _named_codes(text: str) -> set[str]:
    """Each code-shaped word the brief quotes in backticks."""
    return set(re.findall(r"`([a-z_]+)`", text))


def _named_outcomes(text: str) -> list[str]:
    """Each OUTCOME line the brief gives the lead to end with."""
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith("OUTCOME: ")]


def _named_files(text: str) -> set[str]:
    """The last part of each `.json` or `.txt` path the brief names."""
    return {Path(p).name for p in re.findall(r"`([^`\s]+\.(?:json|txt))`", text)}


def _code_strings() -> set[str]:
    """Every string constant in the adapters' code, read as code (parsed), never as text."""
    out: set[str] = set()
    for path in ADAPTERS.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        out |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return out


def _not_acted_on(lines: list[str]) -> list[str]:
    """The OUTCOME lines the workspace's own ending (rehearse_lead.act) answers as an ending it does not know."""
    case = SimpleNamespace(id="row-1")
    out = []
    for line in lines:
        said = line.replace("<row>", case.id).replace("<message id>", "msg-1")
        got = rehearse_lead.act(case, said)  # pyright: ignore[reportArgumentType] - only .id is read on these paths
        out += [] if got.split(":", 1)[0] == "done" else [f"{line} -> {got}"]
    return out


def _not_in_code(names: set[str]) -> list[str]:
    """The file names no adapter's code holds, whole or as a path's last part."""
    known = _code_strings()
    return sorted(n for n in names if not any(s == n or s.endswith("/" + n) for s in known))


def test_every_verb_the_brief_names_is_a_row_tools_verb():
    """FALSIFIER: name a verb row_tools does not have (`examples-drop <row>`) in the brief."""
    named = _named_verbs(_brief())
    assert named, "the brief names no row_tools verb: the reader of it is broken"
    unknown = sorted(named - set(row_tools.VERBS))
    assert not unknown, f"the brief names row_tools verbs that do not exist: {unknown}"


def test_every_outcome_the_brief_names_is_one_the_workspace_acts_on(monkeypatch):
    """Each OUTCOME line the brief gives, run through the workspace's own ending (rehearse_lead.act, bin/ops-monitor's
    twin), is acted on, never answered as an ending it does not know. FALSIFIER: add `OUTCOME: DONE <row>`."""
    monkeypatch.setattr(rehearse_lead, "finish", lambda c: "done:filed")
    monkeypatch.setattr(rehearse_lead, "py", lambda c, module, *args: f"QUIET {c.id} ok")
    lines = _named_outcomes(_brief())
    assert lines, "the brief names no OUTCOME line"
    unknown = _not_acted_on(lines)
    assert not unknown, f"the brief names endings the workspace does not act on: {unknown}"


def test_every_file_the_brief_names_is_one_code_names():
    """A file the brief points the lead at (in a row's home or its handover folder) is one code writes or reads by
    that name. FALSIFIER: name `notes.json` in the brief."""
    named = _named_files(_brief())
    assert named, "the brief names no file"
    unknown = _not_in_code(named)
    assert not unknown, f"the brief names files no adapter names: {unknown}"


#: The code that now carries an instruction the brief no longer holds (2026-12-23): a refusal's `say`, or the line a
#: tool prints at the moment it is needed. Module and name only; what each says is the module's.
CARRIED = [
    (result_bar, "SAY"),  # chronology_not_measured
    (result_format, "VOICE_SAY"),  # voice_not_held
    (result_format, "DIFFERS_SAY"),  # format_differs
    (library_lead, "PRESENT_SAY"),  # other_attorney_examples_present
    (result_structure, "SOFT_SAY"),  # a difference one firm paper shows
    (result_structure, "PASSED_SAY"),  # structure_passed_over
    (verify_carried, "SAY"),  # amount_has_no_source
    (verify_carried, "NAMED_SAY"),  # fact_cited_by_name_only
    (verify_pictures, "SAY"),  # read_from: picture
    (row_library, "BLANK_FORM"),  # the blank form only where there is no finished paper
    (firm_rules, "OTHER_KINDS"),  # a rule recorded for another kind
    (page_pairs, "OPEN"),  # open every picture before you end
    (exhibit_names, "OTHER_PAPERS"),  # how a paper other than a production marks its exhibits
    (exhibit_names, "LETTERS_FOR"),  # the firm's letters rule only a production
    (handover_job, "SEAT_TURN_OPEN"),  # thread's line while the seat's own turn runs
]


@pytest.mark.parametrize(("module", "name"), CARRIED, ids=[f"{m.__name__.rsplit('.', 1)[-1]}.{n}" for m, n in CARRIED])
def test_what_left_the_brief_is_said_by_the_code_that_fires(module: ModuleType, name: str):
    """FALSIFIER: empty one of these, or remove it."""
    value = getattr(module, name)
    said = value.values() if isinstance(value, dict) else [value]
    assert all(isinstance(s, str) and s.strip() for s in said), (module.__name__, name)


def test_library_says_what_another_attorneys_example_is_for():
    """`library` itself tells the lead, for a kind the signer and firm have none of, that another attorney's file is
    for content and structure only. FALSIFIER: drop the line for the other attorney's file."""
    lines = library_lead.said(
        "motion",
        "A. Signer",
        Path("others"),
        [
            {"what": "examples", "set_type": None, "others": [{"name": "x.docx", "attorneys": ["b. other"]}]}
        ],  # fmt: skip
    )
    assert len(lines) == 2 and all(ln.strip() for ln in lines), lines


def test_a_page_built_without_says_what_to_do(tmp_path: Path):
    """A damaged page left out of a filed PDF comes back with a `say`. FALSIFIER: drop its say."""
    data = b"%PDF-1.4 built"
    (tmp_path / exhibit_check.EXHIBITS).mkdir()
    (tmp_path / exhibit_check.EXHIBITS / exhibit_check.DAMAGED).write_text(
        json.dumps({hashlib.sha256(data).hexdigest(): [["records.pdf", 3]]}), encoding="utf-8"
    )
    got = exhibit_check.damaged(tmp_path, "Exhibit A.pdf", data, "")
    assert [f["code"] for f in got] == ["damaged_page_left_out"]
    assert got[0]["say"].strip()


#: The codes whose own words now carry what the brief said to do once they come back (2026-12-23, the second cut):
#: (the code, the row_tools verb that ends with it, "" for a check finding or note). The brief keeps how to get the
#: work right before a draft; what to do once refused is said by the code, at that moment.
CUT_TO_SAYS = [
    ("operator_matter", "matter"),  # keep the Operator's case and say so
    ("failed:recipe", "recipe-run"),  # read why.json, run the recipe again, else a result with no file
    ("signed_as_needed", "examples-keep"),  # a keep without --signed-as
    ("signed_as_not_in_paper", "examples-keep"),  # look again, never guess
    ("refused", "examples-keep"),  # a refused candidate is never drafted from
    ("no_such_name", "library"),  # ask again by a name the library holds
    ("page_not_read", ""),  # open the page, save the reading under its case file
    ("not_answered", "quiet"),  # the seat refused ALREADY ANSWERED: do the work
    ("fact_differs_from_page", ""),  # correct, cite or take out; never argue it
    ("facts_not_verified", ""),  # not yours: end READY TO FILE
    ("preference_dropped", ""),  # which preferences code keeps
]
#: The same, where the words are a module's own constant rather than lead_says's.
CUT_TO_CONSTANTS = [
    (result_structure, "HARD_SAY"),  # section_* / table_*: the only way past is a departure the firm asked for
]


def _ended(code: str, verb: str) -> str:
    """What the lead is shown when ``verb`` ends with ``code``, or a check finding carries it: never the generic. A
    ``-run`` verb's stdout is a log; bin/ops-monitor resumes the lead with ``lead_says <code> --verb <verb>``."""
    if verb and not verb.endswith("-run"):
        return lead_says.row_words(code, verb, "")
    return lead_says.known(code, verb)


@pytest.mark.parametrize(("code", "verb"), CUT_TO_SAYS, ids=[f"{v or 'check'}.{c}" for c, v in CUT_TO_SAYS])
def test_what_the_second_cut_took_out_is_said_when_the_code_comes_back(code: str, verb: str):
    """FALSIFIER: remove one of these codes' words from lead_says (strict mode then raises, or the line is empty)."""
    said = _ended(code, verb)
    assert said.strip() and lead_says.GENERIC not in said and lead_says.ROW_GENERIC not in said, (code, verb)


@pytest.mark.parametrize(("module", "name"), CUT_TO_CONSTANTS, ids=[n for _, n in CUT_TO_CONSTANTS])
def test_what_the_second_cut_took_out_is_said_by_its_finding(module: ModuleType, name: str):
    """FALSIFIER: empty one of these."""
    assert str(getattr(module, name)).strip(), (module.__name__, name)


def test_the_brief_no_longer_names_a_code_it_handed_to_its_say():
    """A code cut from the brief stays out of it: its words are its own say's. FALSIFIER: name `page_not_read` in the
    brief again."""
    cut = {c for c, _ in CUT_TO_SAYS} - {"refused"}  # a bare word the brief may use in its own sense
    named = sorted(_named_codes(_brief()) & cut)
    assert not named, f"the brief again names codes their own say now carries: {named}"


#: Codes the brief keeps naming, as a rule the lead must know before the moment: a third send-back of a fact can be
#: found in code's own check after the lead ends (handover_from_worker ``main`` runs result_check, whose bound counts a
#: changed file, check_bound ``bound``), and that note then files with the document unread by the lead.
KEPT_IN_BRIEF = {facts_question.STANDS}


def test_the_brief_still_names_what_can_end_after_the_lead_does():
    """FALSIFIER: cut the fact_stands_after_review sentence from the brief again."""
    missing = sorted(KEPT_IN_BRIEF - _named_codes(_brief()))
    assert not missing, f"the brief no longer names codes the lead must know before they can end: {missing}"


# -- the third cut (2026-12-23): what a tool's own output now says, beside the line it explains --------------------
#: (the brief's sentence, in short; the tool whose real output now carries it, by its tool_says name). Each is proved
#: by running that tool on the path where its line is printed, on one where it is not, and again on the same row
#: (printed once per run of the lead): below, and for ``exhibit`` and exhibits.txt in test_exhibit_complete.py (the PDF library
#: is the jobs venv's). A rule the lead needs before the call that would print it is not here: it stays in the brief
#: (how other papers mark their exhibits, every bill in a bills exhibit, a picture file as any other exhibit).
CUT_TO_TOOL = [
    ("a queued-as-its-own-request message is not the lead's to answer", "thread", "QUEUED"),
    ("an answers <id> message is read before answering another", "thread", "ANSWERS"),
    ("a file not fetched: open it another way or say why it was left out", "thread", "NOT_FETCHED"),
    ("no case on the row: find it with cases, set it with matter", "thread", "NO_CASE"),
    ("SEAT NOTE: the acts are the Operator's; listed before called done; side questions in own words", "thread",
     "SEAT_NOTE_HEAD"),
    ("a Not done: note line: say it waits, a go-ahead within a day, copy its [act] line", "thread", "SEAT_NOT_DONE"),
    ("no case matched: other spellings and parties, then ask", "cases", "NO_MATCH"),
    ("carry on while prepare runs; ask again; ready means prepared/index.json", "prepare", "PREPARE_RUNS"),
    ("while the recipe runs, end with no OUTCOME line", "recipe", "RECIPE_RUNS"),
    ("follow the firm's rules file word for word", "library", "RULES"),
    ("a check note with a say: do what it says", "check", "SAYS"),
    ("see the compared-with example is the right kind; compare paragraph by paragraph; say which", "check", "COMPARED"),
    ("no example: compare with the closest finished paper; say which", "check", "NO_EXAMPLE"),
    ("what to compare in each pair; matter facts are not differences", "check", "PAIRS"),
    ("settle each ATTORNEY in line before ending", "check", "ATTORNEY"),
    ("full name only is most often a letterhead or a cc", "check", "FULL_NAME"),
    ("render each document and read every page", "check", "RENDER"),
    ("exhibits.txt: which file each exhibit is, marked right; a produced one no file holds", "check", "EXHIBITS_HEAD"),
    ("say in the reply what was left out and why", "exhibit", "LEFT_OUT"),
    ("settle every other line exhibit prints by opening the page", "exhibit", "OPEN_PAGE"),
]  # fmt: skip


def test_every_sentence_the_third_cut_took_out_has_its_words_in_the_tool():
    """FALSIFIER: empty one of the tool_says words a row names."""
    from workrunner_adapters import tool_says

    for _said, verb, name in CUT_TO_TOOL:
        value = getattr(tool_says, name)
        assert verb in row_tools.VERBS and all(str(v).strip() for v in (value if isinstance(value, tuple) else [value]))


def as_lead(home: Path, sid: str = "sess-invented-a", run: int = 1) -> Path:
    """The row's lead as bin/ops-monitor lays it out: its session id and its run (prepare_reads ``_lead``)."""
    from workrunner_adapters.prepare_reads import _lead

    lead = _lead(home)
    (lead / "runs").mkdir(parents=True, exist_ok=True)
    (lead / "sid").write_text(sid + "\n")
    (lead / "runs" / f"{run}.given").write_text("5.00\n")
    return home


def test_a_rule_is_said_once_to_each_run_of_each_lead_and_every_time_with_no_lead_known(tmp_path: Path) -> None:
    """FALSIFIER: key the record by the row alone (a new session or a resume sees nothing), never record it, or
    record it with no lead known (an SMD hand run would lose it)."""
    from workrunner_adapters import tool_says

    home = tmp_path / "workrunner" / "row"
    home.mkdir(parents=True)
    assert tool_says.once(home, ["A rule."]) == ["A rule."] == tool_says.once(home, ["A rule."])  # no lead known
    as_lead(home)
    assert tool_says.once(home, ["A rule.", "Another."]) == ["A rule.", "Another."]
    assert tool_says.once(home, ["A rule.", "Another."]) == []  # the same run of the same lead
    as_lead(home, run=2)  # the same lead resumed: its context may have been compacted
    assert tool_says.once(home, ["A rule."]) == ["A rule."] and tool_says.once(home, ["A rule."]) == []
    as_lead(home, sid="sess-invented-b", run=2)  # a fresh lead on the row (crash, failover)
    assert tool_says.once(home, ["A rule.", "Another."]) == ["A rule.", "Another."]
    assert tool_says.session(home).startswith("sess-invented-b:")


def _thread_out(tmp_path: Path, capsys: pytest.CaptureFixture[str], row: dict, msgs: list, sent: list) -> list[str]:
    from workrunner_adapters.tests.test_row_tools import ROW, Seat, _home

    home = tmp_path / "workrunner" / ROW
    home = home if home.is_dir() else as_lead(_home(tmp_path))
    row_tools.run("thread", Seat(msgs, row=row, sent=sent), home, ROW, [])
    return capsys.readouterr().out.splitlines()


def test_thread_says_what_each_marked_line_means_once_and_only_when_one_is_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: drop one of the prints after thread's MESSAGE or file lines, print it unconditionally, or again on a
    second thread of the same row."""
    from workrunner_adapters import tool_says
    from workrunner_adapters.tests.test_row_tools import ROW_DATA, _msg

    big = {**_msg("two@firm-invented.law"), "attachments": [{"attachment_id": "a1", "name": "Scan.pdf", "size": 9}]}
    queued = {**_msg("three@firm-invented.law"), "queued": True}
    ours = {**_msg("ops@operator-invented.example"), "received_at": "2026-12-15T12:00:00Z", "answers": "g-any"}
    out = _thread_out(tmp_path, capsys, {**ROW_DATA, "matter_id": ""}, [big, queued], [ours])
    marked = [x for x in out if x.startswith(("MESSAGE ", tool_says.NOT_FETCHED_MARK))]
    assert any(tool_says.QUEUED_MARK in x for x in marked) and any(f" {tool_says.ANSWERS_MARK} " in x for x in marked)
    for words in (tool_says.QUEUED, tool_says.ANSWERS, tool_says.NOT_FETCHED, tool_says.NO_CASE):
        assert out.count(words) == 1, words
    again = _thread_out(tmp_path, capsys, {**ROW_DATA, "matter_id": ""}, [big, queued], [ours])
    assert any(tool_says.QUEUED_MARK in x for x in again)  # the lines stay; their words were said on this row
    assert not {tool_says.QUEUED, tool_says.ANSWERS, tool_says.NOT_FETCHED, tool_says.NO_CASE} & set(again)
    (tmp_path / "plain").mkdir()
    plain = _thread_out(tmp_path / "plain", capsys, ROW_DATA, [], [])
    assert not {tool_says.QUEUED, tool_says.ANSWERS, tool_says.NOT_FETCHED, tool_says.NO_CASE} & set(plain)
    (tmp_path / "named").mkdir()  # a file whose name holds a mark is no message carrying it
    named = {**_msg("four@firm-invented.law"), "attachments": [{"attachment_id": "a2", "name": "Our answers g-1.pdf"}]}
    files = _thread_out(tmp_path / "named", capsys, ROW_DATA, [named], [])
    assert tool_says.NOT_FETCHED in files and tool_says.ANSWERS not in files


@pytest.mark.parametrize("waiting", [True, False])
def test_thread_says_how_to_use_the_seat_note_and_the_check_never_reads_those_words_as_a_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], waiting: bool
) -> None:
    """The words are printed beside ``SEAT NOTE <path>``; the note file holds the Operator's note alone, so nothing
    in code's words can stand as a source for a fact (result_check ``_texts`` and verify_found ``other_texts`` read
    inputs/request). FALSIFIER: write the words into the note file, print the Not done words always or never, or
    print the words again on a second thread of the row."""
    from workrunner_adapters import result_check, tool_says
    from workrunner_adapters.tests.test_row_tools import ROW_DATA

    text = "Moved the invented letter.\n" + (f"{tool_says.NOT_DONE_MARK} an invented order [act 0000abcd]" * waiting)
    row = {**ROW_DATA, "envelope": {"seat_notes": [{"request_ref": "<CA-1@firm-invented.law>", "text": text}]}}
    out = _thread_out(tmp_path, capsys, row, [], [])
    at = next(i for i, x in enumerate(out) if x.startswith("SEAT NOTE /"))
    assert out[at + 1 : at + 1 + len(tool_says.SEAT_NOTE_HEAD)] == list(tool_says.SEAT_NOTE_HEAD)
    assert (tool_says.SEAT_NOT_DONE in out) is waiting
    home = tmp_path / "workrunner" / ROW_DATA["id"]
    sources = "\n".join(result_check._texts(home / "inputs" / "request"))
    assert "Moved the invented letter." in sources  # the reader reads the note ...
    for words in [*tool_says.SEAT_NOTE_HEAD, tool_says.SEAT_NOT_DONE]:  # ... and never code's words for it
        assert not any(piece in sources for piece in re.split(r"[.;:] ", words) if len(piece) > 20), words
    again = _thread_out(tmp_path, capsys, row, [], [])
    assert any(x.startswith("SEAT NOTE /") for x in again) and not set(tool_says.SEAT_NOTE_HEAD) & set(again)


def test_cases_says_what_to_do_when_nothing_matched(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FALSIFIER: drop NO_MATCH's print, print it on a match too, or twice on one row."""
    from workrunner_adapters import tool_says
    from workrunner_adapters.tests.test_row_tools import ROW, ROW_DATA, Seat, _home

    home, seat = as_lead(_home(tmp_path)), Seat(row={**ROW_DATA, "matter_id": ""})
    assert row_tools.run("cases", seat, home, ROW, ["nobody"]) == "0"
    assert tool_says.NO_MATCH in capsys.readouterr().out.splitlines()
    assert row_tools.run("cases", seat, home, ROW, ["invented", "store"]) == "1"
    assert tool_says.NO_MATCH not in capsys.readouterr().out
    assert row_tools.run("cases", seat, home, ROW, ["nobody"]) == "0"
    assert tool_says.NO_MATCH not in capsys.readouterr().out  # said once on this row


@pytest.mark.parametrize("end", ["started", "running", "refused:recipe_running"])
def test_prepare_and_the_recipe_say_how_to_go_on_while_they_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], end: str
) -> None:
    """The real starters, the detached start stood in for. FALSIFIER: drop either print, or print it on a refusal."""
    from workrunner_adapters import row_recipe, side_run, tool_says

    home = tmp_path / "workrunner" / "row"
    home.mkdir(parents=True)
    as_lead(home)
    monkeypatch.setattr(side_run, "start", lambda *_a, **_k: end)
    monkeypatch.setattr(side_run, "holder", lambda _h: None)
    assert row_tools.prepare(home, "row", []) == end
    assert (tool_says.PREPARE_RUNS in capsys.readouterr().out) is (end in tool_says.RUNNING)
    monkeypatch.setattr(row_recipe, "refused", lambda _h: "")
    monkeypatch.setattr(row_recipe, "units", lambda *_a: [{"unit": "invented"}])
    assert row_recipe.start(None, home, {"id": "row"}, [row_recipe.CHRONOLOGY], []) == end
    assert (tool_says.RECIPE_RUNS in capsys.readouterr().out) is (end in tool_says.RUNNING)
    assert row_tools.prepare(home, "row", []) == end
    assert tool_says.PREPARE_RUNS not in capsys.readouterr().out  # said once on this row


def test_prepare_already_running_says_how_to_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second ``prepare`` while the reading holds the row (side_run ``holder``). FALSIFIER: drop the print on the
    already-running path, or let it start the reading again."""
    from workrunner_adapters import side_run, tool_says

    home = tmp_path / "row"
    home.mkdir()
    monkeypatch.setattr(side_run, "holder", lambda _h: ("prepare", "prepare-1"))
    monkeypatch.setattr(side_run, "start", lambda *_a, **_k: pytest.fail("started again"))
    assert row_tools.prepare(home, "row", []) == "running"
    assert capsys.readouterr().out.splitlines() == [tool_says.PREPARE_RUNS]


@pytest.mark.parametrize(("runs", "says"), [("invented running", True), ("invented done /x/out.docx", False),
                                            ("a running; b failed:no_ending", True), ("not_started", False)])  # fmt: skip
def test_recipe_status_says_to_end_with_no_outcome_while_one_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], runs: str, says: bool
) -> None:
    """``recipe <row> status`` with a client's run still running. FALSIFIER: drop the print on status, or print it
    with nothing running."""
    from workrunner_adapters import row_recipe, tool_says

    home = tmp_path / "row"
    home.mkdir()
    monkeypatch.setattr(row_recipe, "status", lambda _h: runs)
    assert row_recipe.start(None, home, {"id": "row"}, ["status"], []) == runs
    assert (capsys.readouterr().out.splitlines() == [tool_says.RECIPE_RUNS]) is says


def test_library_says_to_follow_the_rules_file_word_for_word_beside_its_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: drop RULES from the line after rules.txt's path."""
    from workrunner_adapters import tool_says
    from workrunner_adapters.tests.test_row_tools import ROW, ROW_DATA, Seat, _home

    class Ruled(Seat):
        def __call__(self, op: str, args: dict) -> dict:
            if op == "lead_attorney":
                return {"ok": True, "whose": {}}
            if op == "library":
                (Path(args["examples_dir"]) / "letter example.docx").write_bytes(b"invented")
                return {"ok": True}
            if op == "rules":
                Path(args["dest"]).write_text("1. An invented rule.\n")
                return {"ok": True}
            return super().__call__(op, args)

    home = _home(tmp_path)
    assert row_tools.run("library", Ruled(row=ROW_DATA), home, ROW, ["letter_invented"]) == "1"
    out = capsys.readouterr().out.splitlines()
    at = out.index(str(home / "library" / "letter_invented" / "rules.txt"))
    assert out[at + 1] == tool_says.RULES


def _checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, lines: list[str], told: list[str],
             notes: list[dict], example: bytes | None) -> list[str]:  # fmt: skip
    """``row_tools check``'s printed lines, with what the check and the pictures gave stood in for."""
    from workrunner_adapters import result_check
    from workrunner_adapters.result_check import Look

    doc = tmp_path / "Letter.docx"
    doc.write_bytes(b"invented")
    result = tmp_path / "handover-row" / "result.json"
    result.parent.mkdir(exist_ok=True)
    home = tmp_path / "workrunner" / "home"  # its lead's folder beside it, under tmp_path (prepare_reads ``_lead``)
    home.mkdir(parents=True, exist_ok=True)
    as_lead(home)
    result.write_text(json.dumps({"form": "new_document", "files": [{"path": str(doc)}]}))

    def run(_h, _r, _s, owed="", looks=None, seat=None):
        looks.append(Look("Letter.docx", b"invented", example))
        return result_check.Checked(ok=True, findings=[], notes=notes, lines=lines)

    monkeypatch.setattr(result_check, "run", run)
    monkeypatch.setattr(page_pairs, "told", lambda _h, _l: told)
    assert row_tools.check(home, {"id": "row"}, result) == "ok"
    return capsys.readouterr().out.splitlines()


def test_check_says_what_each_kind_of_line_it_printed_means(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The lines as attorney_marks and page_pairs shape them (their markers are tool_says's). FALSIFIER: drop a word
    from after_check, or the render line."""
    from workrunner_adapters import tool_says

    marks = [
        f"{tool_says.ATTORNEY_MARK} Letter.docx: A. Other: bar; signs: B. Signer; body 2",
        f"{tool_says.ATTORNEY_MARK} Letter.docx: {tool_says.FULL_NAME_MARK}: A. Other (body 3); signs: B. Signer",
    ]
    told = [page_pairs.OPEN, f"Letter.docx: {tool_says.COMPARED_MARK} x/example 1.docx; its pages beside that one's: p"]
    out = _checked(tmp_path, monkeypatch, capsys, marks, told, [{"code": "x", "say": "Do x."}], b"example")
    for words in ("SAYS", "COMPARED", "PAIRS", "ATTORNEY", "FULL_NAME"):
        assert out.count(getattr(tool_says, words)) == 1, words
    assert tool_says.NO_EXAMPLE not in out
    again = _checked(tmp_path, monkeypatch, capsys, marks, told, [{"code": "x", "say": "Do x."}], b"example")
    assert again == [
        x for x in out if x in set(marks) | set(told) or x.endswith(".json")
    ]  # said once per run of the lead
    (render,) = [x for x in out if x.startswith(tool_says.RENDER.split("{", 1)[0])]
    assert str(tmp_path / "Letter.docx") in render and str(tmp_path / "handover-row" / "render") in render
    (tmp_path / "bare").mkdir()
    alone = [page_pairs.OPEN, "Letter.docx: no example; its own pages alone: p"]
    bare = _checked(tmp_path / "bare", monkeypatch, capsys, [], alone, [], None)
    assert tool_says.NO_EXAMPLE in bare
    none = {tool_says.SAYS, tool_says.COMPARED, tool_says.PAIRS, tool_says.ATTORNEY, tool_says.FULL_NAME}
    assert not none & set(bare)
