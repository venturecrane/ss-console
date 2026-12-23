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
