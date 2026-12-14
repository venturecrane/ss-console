"""One whole discovery-responses job on the real runner, the agent program played by a fake command.

The fake reads the task on stdin, finds its out folder in it, and writes what a
drafting run or a checking run would: Word files and result.json, or
check.json. No real agent program runs here.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from packs.law_ca.tests import revise_support
from workrunner_adapters import rehearse_job
from workrunner_adapters.worker_cli import OFFLINE, CliWorker, default_command

FAKE = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
mode = os.environ.get("FAKE_MODE", "ok")
if "say where in them each thing" in task:  # a revision's locate read: the section whose heading it names
    inp = Path(re.search(r"Your inputs folder: (.+)", task).group(1).strip())
    ask = (inp / "request.txt").read_text().strip().rstrip(".")
    lines = (inp / "documents.txt").read_text().splitlines()
    file = place = None
    for i, ln in enumerate(lines):
        if ln.startswith("=== file: "):
            file = ln[len("=== file: "):]
        m = re.match(r"--- target: (\\S+) \\((.+)\\)", ln)
        if m and m.group(2).lower() in ask.lower() and place is None:
            place = {"file": file, "target": m.group(1), "words": lines[i + 1]}
    (out / "located.json").write_text(json.dumps({"asks": [{"quote": ask, "places": [place]}], "unclear": ""}))
elif "You are making a change a law firm asked for" in task:  # a revision: changes as values
    ask = re.search(r"The firm's request, in the requester's own words: (.+)", task).group(1).strip().rstrip(".")
    changes = []
    for block in re.split(r"\\n(?=- file )", task.split("and only these.", 1)[1].split("Your inputs folder")[0]):
        m = re.match(r"\\s*- file (.+?), target (\\S+), part (\\w+) \\(", block)
        if m:
            words = " ".join(ln.strip()[2:] for ln in block.splitlines() if ln.strip().startswith("| ")).split()
            changes.append({"quote": ask, "file": m.group(1), "target": m.group(2), "part": m.group(3),
                            "kind": "shorten", "text": " ".join(words[:-1]) or words[0]})
    (out / "changes.json").write_text(json.dumps({"changes": changes}))
elif "You are checking changes made to documents" in task:  # a revision's check: only the changed parts
    ids = [int(i) for i in re.findall(r"- id (\\d+):", task)]
    whole = {"verdict": "complete", "say": ""}  # a located revision's request judged whole
    (out / "check.json").write_text(json.dumps({"changes": [{"id": i, "verdict": "met"} for i in ids], "request": whole}))
elif "a first draft of a" in task:  # a kind with no numbered requests (packs/law_ca/documents/briefs.py)
    if "You are checking" in task:
        found = [{"code": "states_something_not_in_file", "say": "The file gives the date."}] if mode == "notes" else []
        doc = {"file": "Draft.docx", "requests": [], "document_findings": found}
        (out / "check.json").write_text(json.dumps({"documents": [doc]}))
    else:
        (out / "Draft.docx").write_bytes(b"PK fake word file")
        doc = {"file": "Draft.docx"}
        (out / "result.json").write_text(json.dumps({"documents": [doc], "need": None}))
elif "You are checking" in task:
    state = Path(sys.argv[1]) / "checks"
    n = int(state.read_text()) if state.exists() else 0
    state.write_text(str(n + 1))
    # findings: a finding that holds the draft, every check; notes: one an attorney may review, every check.
    bad = mode in ("findings", "notes", "ownword") or (mode == "fix" and n == 0)
    code = {"findings": "wrong_number", "ownword": "exhibit_made"}.get(mode, "text_not_as_served")
    verdicts = [{"request": str(i), "verdict": "ok"} for i in (1, 2)]
    if mode != "partial":  # partial: request 3 gets no verdict
        verdicts.append({"request": "3", "findings": [{"code": code, "say": "The intake sheet gives the date."}]} if bad else {"request": "3", "verdict": "ok"})
    doc = {"file": "Responses SI 1.docx", "requests": verdicts, "document_findings": []}
    (out / "check.json").write_text(json.dumps({"documents": [doc]}))
else:
    if "A colleague read your earlier draft" in task:
        (Path(sys.argv[1]) / "said").write_text(str("The reviewer says: The intake sheet gives the date." in task))
    need = "served_missing" if mode == "missing" else None
    # which, served: the kind's question, until the task carries the firm's answer to it (firm_answer.py)
    asks = {"which": "which_set", "served": "served_missing"}.get(mode)
    if asks and f"The firm answered your earlier question ({asks})" not in task:
        need = asks
    exhibits = ["Exhibit 1.pdf"] if mode == "noexhibit" else []
    docs = [] if need else [{"file": "Responses SI 1.docx", "set_type": "special_interrogatories", "set_number": 1,
                             "requests": [] if mode == "norequests" else ["1", "2", "3"], "request_count": 3, "highlighted": 4, "exhibits": exhibits}]
    if not need:
        (out / "Responses SI 1.docx").write_bytes(b"PK fake word file")
    (out / "result.json").write_text(json.dumps({"documents": docs, "need": need}))
denied = [] if "You are checking" in task else [
    {"tool_name": "Bash", "tool_input": {"command": "for f in *; do cat $f; done"}},
    {"tool_name": "Write", "tool_input": {"file_path": "/etc/elsewhere.docx"}},
    {"tool_name": "Edit", "tool_input": {"file_path": str(out / "Responses SI 1.docx")}},
]
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.5,
                  "permission_denials": denied}))
"""


def _job(
    tmp: Path,
    mode: str,
    *,
    examples: bool = True,
    base: bool = True,
    kind: str | None = None,
    delivered: bool = False,
    ask: str = "responses to the discovery",
) -> dict:
    (tmp / "src").mkdir()
    (tmp / "src" / "Special Interrogatories.pdf").write_bytes(b"%PDF fake")
    (tmp / "base.docx").write_bytes(b"PK base")
    (tmp / "rules.txt").write_text("Use the firm's caption format.")
    (tmp / "examples").mkdir()
    if examples:
        (tmp / "examples" / "Responses on another matter.docx").write_bytes(b"PK example")
    (tmp / "fake.py").write_text(FAKE)
    if delivered:
        (tmp / "delivered").mkdir()
        (tmp / "delivered" / "Draft.docx").write_bytes(revise_support.brief())  # a Word file as the firm has it
    os.environ["FAKE_MODE"] = mode
    args = rehearse_job.build_parser().parse_args(
        [
            "--src", str(tmp / "src"), *(["--base", str(tmp / "base.docx")] if base else []),
            "--rules", str(tmp / "rules.txt"),
            "--examples", str(tmp / "examples"),
            "--ask", ask, "--matter", "M-1", "--out", str(tmp / "out"),
            "--state", str(tmp / "state"), "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp}",
            "--timeout-s", "60", *(["--kind", kind] if kind else []),
            *(["--delivered", str(tmp / "delivered")] if delivered else []),
        ]
    )  # fmt: skip
    try:
        return rehearse_job.run_job(args)
    finally:
        del os.environ["FAKE_MODE"]


def test_a_clean_draft_and_check_files_each_document_once(tmp_path: Path) -> None:
    line = _job(tmp_path, "ok")
    assert line["ending"] == {"state": "finished", "question": None, "help": None}
    assert line["documents"] == [
        {"set_type": "special_interrogatories", "set_number": 1, "request_count": 3, "highlighted": 4}
    ]
    assert (
        line["filed"] == 1 and (tmp_path / "out" / "filed" / "Responses SI 1.docx").read_bytes() == b"PK fake word file"
    )
    assert line["usage_micros"] == 1_000_000 and not line["revised"]  # a draft run and a check run, 0.5 each
    # What the draft run was refused, read from the settled reply, as codes only.
    assert line["refused"] == {"Bash:for:then": 1, "Write:outside": 1, "Edit:in_out": 1}


def test_what_the_checker_still_finds_after_the_revision_is_noted_and_never_holds_the_job(tmp_path: Path) -> None:
    # Two of three real jobs were held by the checker, and readers judged 14 of its 47 findings not real (2026-12-06).
    line = _job(tmp_path, "findings")
    assert line["ending"]["state"] == "finished" and line["filed"] == 2
    assert line["findings_first_check"] == {"wrong_number": 1} and line["noted"] == {"wrong_number": 1}


def test_findings_left_for_the_attorney_are_filed_with_the_note_and_the_job_finishes(tmp_path: Path) -> None:
    import zipfile

    line = _job(tmp_path, "notes")
    assert line["ending"] == {"state": "finished", "question": None, "help": None} and line["revised"] is True
    filed = tmp_path / "out" / "filed"
    assert line["filed"] == 2 and sorted(p.name for p in filed.iterdir() if p.suffix == ".docx") == [
        "Check before serving.docx",
        "Responses SI 1.docx",
    ]
    assert line["noted"] == {"text_not_as_served": 1}
    said = zipfile.ZipFile(filed / "Check before serving.docx").read("word/document.xml").decode()
    assert "Responses SI 1.docx" in said and "Request 3:" in said
    assert _sentences()["text_not_as_served"] in said  # the kind's own sentence, from notes.toml


NOTES_TOML = Path(rehearse_job.__file__).resolve().parents[1] / "packs/law_ca/kinds/discovery_responses/notes.toml"


def _sentences() -> dict[str, str]:
    import tomllib

    return {code: entry["text"] for code, entry in tomllib.loads(NOTES_TOML.read_text())["notes"].items()}


def test_the_notes_words_are_the_kinds_own_sentences_in_a_word_file_built_without_python_docx() -> None:
    import zipfile
    from io import BytesIO

    from packs.law_ca.discovery import briefs, companion

    sentences = _sentences()
    assert set(sentences) == set(briefs.NOTE_CODES)  # every code a draft can be filed with has its sentence
    findings = [
        {"file": "Responses SI 1.docx", "request": "3", "code": "outside_definition", "rule": None},
        {"file": "Responses SI 1.docx", "request": "4", "code": "rule_broken", "rule": 2},
    ]
    rules = companion.rules_of("The firm's rules.\n\n1. [layout] Use the caption.\n2. [wording] Use the firm's name.\n")
    data = companion.docx(findings, sentences, rules)
    parts = zipfile.ZipFile(BytesIO(data))
    assert set(parts.namelist()) == {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
    said = parts.read("word/document.xml").decode()
    assert sentences["outside_definition"] in said and sentences["rule_broken"] in said
    assert "Rule 2: Use the firm's name." in said
    assert "outside_definition" not in said and "rule_broken" not in said  # plain words, never a code name


#: The law pack's drafting kinds, as the seat's drafting lane names its document classes.
KINDS = (
    "depo_outline",
    "discovery_responses",
    "discovery_set",
    "legal_memo",
    "mediation_brief",
    "osc_response",
    "pleadings_chart",
)


def test_every_kind_loads_and_its_note_has_a_sentence_for_every_code_its_check_can_leave() -> None:
    from workrunner.core.registry import Registry, load_plugin

    registry = Registry([rehearse_job.PACK_KINDS])
    # The pack's kinds are the drafting lane's, the medical chronology (packs/law_ca/kinds/medical_chronology)
    # the negotiation watch's slot (packs/law_ca/kinds/negotiation_offers), the request planner
    # (packs/law_ca/kinds/work_order), and the demand, a drafting kind with its own steps
    # (packs/law_ca/kinds/demand_letter).
    extra = ("demand_letter", "matter_documents", "medical_chronology", "negotiation_offers", "work_order")
    assert registry.names() == tuple(sorted((*KINDS, *extra)))
    assert not registry.refused
    for name in (*KINDS, "demand_letter"):
        kind = registry.get(name)
        assert kind is not None
        plugin = load_plugin(kind.plugin_path, f"_notes_{name}")
        assert set(plugin.JOB.notes) == set(plugin.JOB.spec.note_codes), name


def test_a_kind_with_no_numbered_requests_is_checked_as_whole_documents_and_filed_with_its_note(
    tmp_path: Path,
) -> None:
    import zipfile

    line = _job(tmp_path, "notes", kind="legal_memo")
    # No request list and no per-request verdicts: neither trips the "request without a verdict" rule.
    assert line["ending"] == {"state": "finished", "question": None, "help": None} and line["revised"] is True
    assert line["filed"] == 2 and line["noted"] == {"states_something_not_in_file": 1}
    said = zipfile.ZipFile(tmp_path / "out" / "filed" / "Check before serving.docx").read("word/document.xml").decode()
    assert "Draft.docx" in said and "The whole document: The document may state something" in said
    assert "Request" not in said


def test_a_finding_the_checker_names_in_its_own_word_is_kept_and_the_draft_is_filed_with_the_note(
    tmp_path: Path,
) -> None:
    # A real matter's check named one finding "exhibit_made" among 85 requests (2026-12-06) and the job was held.
    line = _job(tmp_path, "ownword")
    assert line["ending"]["state"] == "finished" and line["filed"] == 2
    assert line["findings_first_check"] == {"unclassified": 1} and line["noted"] == {"unclassified": 1}


def test_a_check_that_gives_no_usable_verdict_never_holds_the_draft_and_the_note_says_so(tmp_path: Path) -> None:
    line = _job(tmp_path, "partial")
    # Not a hold: the draft is filed and the note says the document was not checked.
    assert line["ending"]["state"] == "finished" and line["filed"] == 2
    assert line["noted"] == {"could_not_read": 1}


def test_an_exhibit_named_and_never_made_is_a_finding_and_nothing_is_filed(tmp_path: Path) -> None:
    line = _job(tmp_path, "noexhibit")
    assert line["findings_first_check"] == {"exhibit_not_made": 1}
    assert line["ending"]["help"] == "draft_check_failed" and line["filed"] == 0


def test_the_reviewers_own_words_reach_the_drafter_and_never_the_note(tmp_path: Path) -> None:
    import zipfile

    line = _job(tmp_path, "notes")
    assert line["revised"] is True
    assert [p.read_text() for p in tmp_path.rglob("said")] == ["True"]  # the redraft brief carried them
    note = zipfile.ZipFile(tmp_path / "out" / "filed" / "Check before serving.docx").read("word/document.xml")
    assert b"intake sheet" not in note  # the attorney's note is the kind's own sentences only


def test_findings_fixed_by_the_one_revision_are_filed(tmp_path: Path) -> None:
    line = _job(tmp_path, "fix")
    assert line["ending"]["state"] == "finished" and line["revised"] is True and line["filed"] == 1
    assert line["findings_first_check"] == {"text_not_as_served": 1}


def test_no_base_and_no_finished_example_asks_the_firm_before_any_paid_run(tmp_path: Path) -> None:
    line = _job(tmp_path, "ok", examples=False, base=False)
    assert line["ending"]["question"] == "example_needed"
    assert line["usage_micros"] == 0 and not (tmp_path / "checks").exists()  # no draft or check run at all


def test_a_need_becomes_the_declared_question(tmp_path: Path) -> None:
    line = _job(tmp_path, "missing")
    assert line["ending"]["question"] == "served_missing" and line["filed"] == 0


def test_the_default_command_allows_only_the_fenced_tools_and_never_asks(tmp_path: Path) -> None:
    task = {
        "brief": "b",
        "inputs_dir": "/in",
        "out_dir": "/out",
        "limits": {"max_cost_micros": 2_500_000, "timeout_s": 5},
    }
    argv = default_command(task)  # type: ignore[arg-type]
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep,Write,Edit,Bash"
    assert (
        argv[argv.index("--permission-mode") + 1] == "dontAsk"
        and argv[argv.index("--permission-prompts") + 1] == "none"
    )
    assert "Write(//out/**)" in argv and argv[argv.index("--max-budget-usd") + 1] == "2.50"
    # The readers the real runs needed, and python only through the no-network runner, never `unshare`
    # (the agent program refuses every command that starts with it).
    assert "Bash(pdftotext *)" in argv and f"Bash({OFFLINE} python3 *)" in argv and "Bash(python3 *)" not in argv
    assert not any(a.startswith("Bash(unshare") for a in argv)
    assert "--restricted" in argv and "--strict-mcp-config" in argv and "--no-session-persistence" in argv


def test_a_run_past_its_time_limit_is_killed_with_its_children(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    script = f"import subprocess, time; p = subprocess.Popen(['sleep', '30']); open({str(pid_file)!r}, 'w').write(str(p.pid)); time.sleep(30)"
    (tmp_path / "out").mkdir()
    task = {
        "brief": "b",
        "inputs_dir": str(tmp_path),
        "out_dir": str(tmp_path / "out"),
        "limits": {"max_cost_micros": 1, "timeout_s": 1},
    }
    reply = CliWorker(f'{sys.executable} -c "{script}"').run("k", task)  # type: ignore[arg-type]
    assert reply.error_code == "timeout"
    time.sleep(0.2)
    child = int(pid_file.read_text())
    try:
        os.kill(child, 0)  # signal 0: is it still there
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive


def test_the_task_says_how_to_read_word_and_pdf_and_where_to_write() -> None:
    from workrunner_adapters.worker_cli import prompt

    said = prompt(
        {"brief": "b", "inputs_dir": "/in", "out_dir": "/out", "limits": {"max_cost_micros": 1, "timeout_s": 1}}
    )  # type: ignore[arg-type]
    assert "pdftotext -layout" in said and "python-docx" in said and "Write only into your out folder" in said
    assert f"`{OFFLINE} python3`" in said and "unshare" not in said and "no for or while loop" in said


def test_a_long_attachment_name_is_laid_out_shortened_and_unique(tmp_path: Path) -> None:
    from email.message import EmailMessage

    long = "Responses " * 30 + ".pdf"
    message = EmailMessage()
    message.set_content("x")
    for _ in range(2):
        message.add_attachment(b"%PDF a", maintype="application", subtype="pdf", filename=long)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / ("Served papers " * 10 + ".eml")).write_bytes(message.as_bytes())
    counts = rehearse_job.lay_out_matter(tmp_path / "src", tmp_path / "matter")
    laid = sorted(p.name for p in (tmp_path / "matter").iterdir() if p.suffix == ".pdf")
    assert counts["attachments"] == 2 and len(laid) == 2 and all(len(n.encode()) <= 210 for n in laid)


def test_a_draft_that_lists_no_request_numbers_is_held_before_any_check(tmp_path: Path) -> None:
    line = _job(tmp_path, "norequests")
    assert line["ending"]["help"] == "work_failed" and line["filed"] == 0
    assert not (tmp_path / "checks").exists()  # the check never ran on a document it could not be held to


def test_an_account_out_of_usage_is_told_apart_from_a_failed_run() -> None:
    from workrunner_adapters.worker_cli import _error

    said = {"is_error": True, "result": "You've hit your weekly limit, resets Dec 10, 10am"}
    assert _error(1, said, []) == "usage_limit"
    assert _error(1, {"is_error": True, "result": "something else broke"}, []) == "bad_exit"


def test_a_revision_files_the_changed_document_over_the_delivered_one_and_nothing_else(tmp_path: Path) -> None:
    """The revision path (documents/revise/flow.py): the agent proposes the change as a value, code writes it
    into the firm's file and files it as a new version of it; with no note of the firm's to carry, none."""
    import json

    from packs.law_ca.documents.revise import units

    line = _job(tmp_path, "ok", kind="legal_memo", delivered=True, ask="Please shorten the Damages section.")
    assert line["ending"]["state"] == "finished" and line["filed"] == 1, line
    receipts = list(json.loads((tmp_path / "out" / "filed" / "receipts.json").read_text()).values())
    assert receipts == [{"name": "Draft.docx", "revises": "Draft.docx"}]
    after = units.read((tmp_path / "out" / "filed" / "Draft.docx").read_bytes())
    assert after.unit("section:3").parts["whole"] == "Plaintiff's medical bills total"
    assert after.unit("section:2").parts == units.read(revise_support.brief()).unit("section:2").parts


def test_a_demand_rehearsal_names_what_it_needs_before_it_lays_anything_out(capsys: pytest.CaptureFixture[str]) -> None:
    """--kind demand_letter needs the matter folder, the demand inputs, the matter record, the request and the
    matter's number; without them it stops at the arguments (demand_rehearsal.py), before the jobs runner."""
    with pytest.raises(SystemExit):
        rehearse_job.main(["--kind", "demand_letter", "--src", "x", "--out", "o", "--state", "s"])
    assert "--firm, --facts, --ask, --matter" in capsys.readouterr().err
