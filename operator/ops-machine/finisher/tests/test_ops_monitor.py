"""bin/ops-monitor: one lead per email conversation, and code that does only what follows the lead's ending. Each
test is one ending of the one path: a request row arrives, its lead starts, ends READY TO FILE, the thread is read,
the result staged and checked, filed once and replied once, and the row closed; or the lead is resumed with what
code found; or one of the two endings that go to a person. The claude, the adapters and the seat are stubs; the
person's hold is the real still_ours. Every value is invented."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"
ROW2 = "01HNNNNNNNNNNNNNNNNNNNNNNN"
CONV = "c0ffee0000000000aaaa"

CLAUDE = """#!/bin/sh
echo "$@" >> {t}/agents
pwd -P > {t}/cwd
echo "${{FLY_API_TOKEN:-none}} ${{OPS_LEAD:-}}" > {t}/lead-env
sid=""; prev=""
for a in "$@"; do case "$prev" in --session-id|--resume) sid="$a" ;; esac; prev="$a"; done
f="$HOME/.claude/projects/p/$sid.jsonl"
[ -z "$sid" ] || {{ mkdir -p "$HOME/.claude/projects/p"; touch "$f"; }}
# Each run's usage in the transcript, as Claude Code writes it ($4 a million tokens in); killed: 1M tokens, no JSON.
{py} - "$f" {t} <<'PYEOF'
import json, os, sys, time
f, t = sys.argv[1], sys.argv[2]
n = int(open(t + "/runs").read()) + 1 if os.path.exists(t + "/runs") else 1
open(t + "/runs", "w").write(str(n))
cost = 4.0 if os.path.exists(t + "/die") else float(open(t + "/cost").read())
stamp = time.strftime("%Y-%m-%dT%H:%M:%S.500Z", time.gmtime())
usage = {{"input_tokens": int(cost * 250000), "output_tokens": 0}}
with open(f, "a") as out:
    out.write(json.dumps({{"timestamp": stamp, "message": {{"id": f"m{{n}}", "model": "claude-opus-5-5", "usage": usage}}}}) + "\\n")
cum = float(open(t + "/cum").read()) if os.path.exists(t + "/cum") else 0.0
open(t + "/cum", "w").write(str(cum + cost))
PYEOF
[ ! -e {t}/die ] || exit 1
# A resumed run's total_cost_usd is the whole session's so far (Claude Code 2.1.348, measured).
{py} -c 'import json,os,sys; cut=open(sys.argv[3]).read() if os.path.exists(sys.argv[3]) else ""; print(json.dumps({{"total_cost_usd": float(open(sys.argv[1]).read()), "result": open(sys.argv[2]).read(), "is_error": cut == "error", "subtype": cut if cut.startswith("error_") else "success"}}))' {t}/cum {t}/say {t}/cut
"""
PY = """#!/bin/sh
case "$2" in *lead_spend) [ ! -e {t}/spend-unread ] || {{ echo "Traceback: invented"; exit 0; }} ;; esac
case "$2" in *still_ours|*lead_spend|*row_recipe|*lead_says|*matter_copies|*lead_stuck) PYTHONPATH={root}:{root}/runners/jobs exec {py} "$@" ;; esac
echo "$2 $3 $4${{5:+ $5}}" >> {t}/py
echo "${{FLY_API_TOKEN:-none}}" > {t}/py-fly
ans() {{ if [ -s "{t}/$1" ]; then head -n 1 "{t}/$1"; sed -i.b 1d "{t}/$1"; else echo "$2"; fi; }}
case "$2" in
  *row_tools) case "$3" in seat) echo "SEAT $4 $(ans seat ok)" ;; *) echo "NEW $4 $(ans new 0)" ;; esac ;;
  *handover_from_worker) echo "STAGED $3 $(ans stage staged_for_check)" ;;
  *seat_job) echo "WORKRUNNER_END $3 $(ans finish delivered)" ;;
  *lead_seat) echo "QUIET $4 $(ans quiet ok)" ;;
  *handover_job) [ ! -e "{t}/conv-$4" ] || cp "{t}/conv-$4" "$HOME/workrunner/$4/conversation"
    echo "REFRESHED $4 $(ans refresh 0)" ;;
esac
"""


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _env(t: Path, monitor: dict | None = None) -> dict:
    home, repo, fake = t / "home", t / "repo", t / "bin"
    (home / "inbox").mkdir(parents=True)
    (home / ".ops-secrets").write_text("OPS_SEAT_APP=hermes-x\nOPS_HC_URL=https://hc.invalid/x\n")
    ws = {"workspaces": {"x": {"seat_app": "hermes-x", "monitor": monitor or {"lead": True, "model": "model-x"}}}}
    (repo / "operator" / "ops-machine").mkdir(parents=True)
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps(ws))
    _exe(fake / "flock", "#!/bin/sh\nexit 0\n")
    _exe(fake / "curl", f'#!/bin/sh\necho "$@" >> {t}/pages\n')
    _exe(fake / "ops-job", '#!/bin/sh\nexec "$@"\n')
    (fake / "checkout-lib.sh").write_text(f"checkout_to_main() {{ echo refreshed >> {t}/refreshed; }}\n")
    _exe(fake / "claude", CLAUDE.format(t=t, py=sys.executable))
    _exe(fake / "python", PY.format(t=t, py=sys.executable, root=BIN.parents[1]))
    (t / "cost").write_text("1.5")
    (t / "say").write_text("")
    return {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_REPO": str(repo),
        "OPS_JOB": str(fake / "ops-job"),
        "OPS_CLAUDE_SHIM": str(fake / "claude"),
        "OPS_PY": str(fake / "python"),
        "OPS_WORKSPACE_SLUG": "x",
        "OPS_MONITOR_WAIT": "1",
        "OPS_CHECKOUT_LIB": str(fake / "checkout-lib.sh"),
        "FLY_API_TOKEN": "fly-invented",
    }


def _request(env: dict, row: str = ROW, conv: str | None = CONV, cap: str = "200.00", result: bool = True) -> None:
    home = Path(env["HOME"])
    (home / "inbox" / f"monitor-20261215T000000-{row}.md").write_text("A firm request.\n")
    rh = home / "workrunner" / row
    rh.mkdir(parents=True)
    (rh / "cap_usd").write_text(cap + "\n")
    if conv:
        (rh / "conversation").write_text(conv + "\n")
    if result:
        out = home / "work" / "x" / f"handover-{row}"
        out.mkdir(parents=True)
        (out / "result.json").write_text('{"form": "answer", "message": "Invented answer."}')


def _tick(env: dict) -> None:
    subprocess.run([str(BIN / "ops-monitor")], env=env, check=True, timeout=30)  # noqa: S603 - the script under test


def _lines(p: Path) -> list[str]:
    return p.read_text().splitlines() if p.exists() else []


def _say(t: Path, text: str) -> None:
    (t / "say").write_text(text)


def _closed(env: dict, row: str = ROW) -> list[str]:
    outs = list((Path(env["HOME"]) / "outbox").glob(f"task-monitor-*-{row}.md"))
    return _lines(outs[0]) if outs else []


def _answers(t: Path, name: str, *lines: str) -> None:
    (t / name).write_text("".join(f"{x}\n" for x in lines))


def test_a_new_request_is_done_by_its_lead_and_filed_once(tmp_path: Path) -> None:
    """FALSIFIER: stage before reading the thread, or finish twice, and the py log differs."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"Done.\nOUTCOME: READY TO FILE {ROW}")
    _tick(env)
    (start,) = _lines(tmp_path / "agents")
    assert start.startswith("-p ") and "lead-brief.md" in start and f"task-monitor-20261215T000000-{ROW}.md" in start
    assert "--session-id " in start and "--max-budget-usd 200.00" in start and "--model model-x" in start
    assert "lead-settings.json" in start and "--permission-mode auto" in start
    # From the repo: its notes load and resume finds the session there (its CLAUDE.md pages are left out).
    assert (tmp_path / "cwd").read_text().strip() == str(Path(env["OPS_REPO"]).resolve())
    _tick(env)
    calls = [c.split()[0] for c in _lines(tmp_path / "py")]
    assert calls == [
        "workrunner_adapters.row_tools",  # seat: the seat's own turn on the email is over
        "workrunner_adapters.row_tools",
        "workrunner_adapters.handover_from_worker",
        "workrunner_adapters.row_tools",
        "workrunner_adapters.seat_job",
    ]
    assert any(f"MONITOR {ROW} filed" in x for x in _closed(env))
    assert list((Path(env["HOME"]) / "inbox").glob("closed-monitor-*")) and len(_lines(tmp_path / "agents")) == 1
    _tick(env)
    assert len(_lines(tmp_path / "py")) == 5 and _lines(tmp_path / "pages") == []


def test_a_plain_question_with_no_matter_and_no_conversation_is_answered(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env, conv=None)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _tick(env)
    _tick(env)
    assert any(f"MONITOR {ROW} filed" in x for x in _closed(env))


def test_a_check_finding_resumes_the_same_lead_with_it(tmp_path: Path) -> None:
    """FALSIFIER: start a fresh session on a finding and the lead loses what it read."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed")
    _tick(env)
    _tick(env)
    first, again = _lines(tmp_path / "agents")
    sid = first.split("--session-id ")[1].split()[0]
    assert f"--resume {sid}" in again and "check_failed" in again and "check.json" in again
    assert not any("seat_job" in c for c in _lines(tmp_path / "py")) and _closed(env) == []


def test_a_finding_the_lead_cannot_fix_is_smds_with_one_page_and_the_lead_is_not_resumed(tmp_path: Path) -> None:
    """FALSIFIER: resume the lead on every check_failed and a chronology no measured recipe run can bring loops until
    the runaway stop (result_bar.py ``chronology_not_measured``, fixable false)."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed", "check_failed")
    check = {"ok": False, "findings": [{"code": "date_not_cited", "fixable": True},
                                       {"code": "chronology_not_measured", "fixable": False}]}  # fmt: skip
    (Path(env["HOME"]) / "workrunner" / ROW / "check.json").write_text(json.dumps(check))
    for _ in range(3):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1  # started once, never resumed for it
    (page,) = _lines(tmp_path / "pages")
    assert ROW in page and "chronology_not_measured" in page
    assert list((Path(env["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md"))
    assert any("person:chronology_not_measured" in x for x in _closed(env))
    assert not any("seat_job" in c for c in _lines(tmp_path / "py"))  # nothing filed, nothing sent


def test_a_reply_still_asking_past_its_bound_is_smds_with_its_sentences_and_nothing_is_filed(tmp_path: Path) -> None:
    """FALSIFIER: resume the lead on a reply the reader keeps finding asks in and the row pays a read per round
    until the runaway stop (reply_question.py ``reply_asks_bound``, fixable false)."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed", "check_failed")
    home = Path(env["HOME"]) / "workrunner" / ROW
    check = {"ok": False, "findings": [{"code": "reply_asks_bound", "fixable": False, "part": "reply"}]}
    (home / "check.json").write_text(json.dumps(check))
    (home / "facts-check.txt").write_text("1. the reply, sentence 2: Please confirm the invented date.\n")
    for _ in range(3):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1  # never resumed for it
    (page,) = _lines(tmp_path / "pages")
    assert "reply_asks_bound" in page
    (task,) = (Path(env["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md")
    assert "Please confirm the invented date." in task.read_text()
    assert not any("seat_job" in c for c in _lines(tmp_path / "py"))  # nothing filed, nothing sent


def test_a_reply_unread_on_a_row_whose_reply_asked_before_is_smds(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed", "check_failed")
    check = {"ok": False, "findings": [{"code": "reply_not_reread", "fixable": False, "part": "reply"}]}
    (Path(env["HOME"]) / "workrunner" / ROW / "check.json").write_text(json.dumps(check))
    for _ in range(2):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1 and any("person:reply_not_reread" in x for x in _closed(env))
    assert not any("seat_job" in c for c in _lines(tmp_path / "py"))


def test_a_restaged_reply_that_asks_resumes_the_lead_and_past_its_bound_is_smds(tmp_path: Path) -> None:
    """FALSIFIER: take every ``reply_`` code as a reply the finish sends next tick and an asking reply waits
    unseen: the lead is never told, and the row never reaches SMD."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "reply_asks", "reply_asks_bound")
    _tick(env)
    _tick(env)
    assert "was not sent" in _lines(tmp_path / "agents")[1]
    _tick(env)
    assert list((Path(env["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md"))
    assert any("person:reply_asks_bound" in x for x in _closed(env))


def test_a_crashed_check_on_a_drafting_row_resumes_the_lead_as_before(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed")
    crashed = {"ok": False, "findings": [{"code": "check_crashed", "fixable": False}]}
    (Path(env["HOME"]) / "workrunner" / ROW / "check.json").write_text(json.dumps(crashed))
    _tick(env)
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 2 and "check_failed" in _lines(tmp_path / "agents")[1]
    assert _lines(tmp_path / "pages") == [] and _closed(env) == []


def test_a_read_that_could_not_be_had_waits_and_the_lead_is_not_resumed(tmp_path: Path) -> None:
    """FALSIFIER: treat ``verify_unavailable`` as any code and the lead is resumed to fix a document with nothing
    wrong in it; the next tick tries the stage again and files."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "verify_unavailable", "verify_unavailable")
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1  # started once, never resumed for it
    assert _lines(tmp_path / "pages") == []
    assert sum("handover_from_worker" in c for c in _lines(tmp_path / "py")) == 3  # tried again each tick
    assert any("filed" in x for x in _closed(env))  # the third try staged, and the finish filed once


def test_a_statement_that_differs_from_its_page_resumes_the_lead_as_any_finding(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed")
    check = {"ok": False, "findings": [{"code": "fact_differs_from_page", "fixable": True, "paragraph": 4,
                                        "reference": "invented.pdf", "page": 2, "what": "amount"}]}  # fmt: skip
    (Path(env["HOME"]) / "workrunner" / ROW / "check.json").write_text(json.dumps(check))
    _tick(env)
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 2 and "check_failed" in _lines(tmp_path / "agents")[1]
    assert _lines(tmp_path / "pages") == [] and _closed(env) == []


def test_a_row_already_filed_is_never_closed_by_the_person_path(tmp_path: Path) -> None:
    """FALSIFIER: take the person path before the gone and filed checks and a delivered row is closed unfinished."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed")
    _answers(tmp_path, "refresh", "row_already_delivered")
    home = Path(env["HOME"]) / "workrunner" / ROW
    (home / "check.json").write_text(json.dumps({"ok": False, "findings": [
        {"code": "chronology_not_measured", "fixable": False}]}))  # fmt: skip
    (home / "delivered.json").write_text("{}")
    _tick(env)
    _tick(env)
    assert any("filed" in x and "person" not in x for x in _closed(env)), _closed(env)
    assert not list((Path(env["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md"))
    assert _lines(tmp_path / "pages") == []


def test_a_finish_code_resumes_the_lead(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "finish", "deliver_invented_refusal")
    _tick(env)
    _tick(env)
    assert "deliver_invented_refusal" in _lines(tmp_path / "agents")[1] and _closed(env) == []


def test_a_filing_cut_short_resumes_the_lead_with_the_finishs_own_words(tmp_path: Path) -> None:
    """FALSIFIER: resume with the check.json words and the lead, finding nothing there, ends READY TO FILE with the
    same staging again (matter_copies ``CUT_SAY``, lead_says ``BY_VERB``)."""
    from workrunner_adapters import lead_says, matter_copies

    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "finish", matter_copies.CUT_SHORT)
    _tick(env)
    _tick(env)
    resumed = _lines(tmp_path / "agents")[1]
    assert lead_says.BY_VERB["finish", matter_copies.CUT_SHORT] in resumed and "check.json" not in resumed
    assert _closed(env) == []


def test_folders_unread_past_their_bound_are_smds_and_a_wait_for_them_is_not(tmp_path: Path) -> None:
    """matter_folders ``WAIT`` waits with the lead not resumed; ``UNREAD`` is SMD's with one page, nothing filed by
    name. FALSIFIER: leave ``file_folders_unread`` to the resume branch and the lead re-ends READY TO FILE forever."""
    from workrunner_adapters import matter_folders

    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "finish", matter_folders.WAIT, matter_folders.UNREAD)
    _tick(env)
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1 and _closed(env) == []
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1
    (page,) = _lines(tmp_path / "pages")
    assert matter_folders.UNREAD in page
    assert any(f"person:{matter_folders.UNREAD}" in x for x in _closed(env))


def test_the_cut_short_staging_sent_again_unchanged_twice_is_smds_and_nothing_more_is_filed(tmp_path: Path) -> None:
    """FALSIFIER: leave ``restage_unchanged_after_cut_short`` out of ``unfixable`` and the lead is sent back with the
    same files forever."""
    from workrunner_adapters import matter_copies

    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "stage", "check_failed", "check_failed")
    check = {"ok": False, "findings": [{"code": matter_copies.UNCHANGED, "fixable": False}]}
    (Path(env["HOME"]) / "workrunner" / ROW / "check.json").write_text(json.dumps(check))
    for _ in range(3):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1
    (page,) = _lines(tmp_path / "pages")
    assert matter_copies.UNCHANGED in page
    assert any(f"person:{matter_copies.UNCHANGED}" in x for x in _closed(env))
    assert not any("seat_job" in c for c in _lines(tmp_path / "py"))


def test_a_new_firm_email_resumes_the_lead_and_nothing_is_staged(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "new", "1")
    _tick(env)
    _tick(env)
    assert "a new email arrived in this conversation since you last read" in _lines(tmp_path / "agents")[1]
    assert [c.split()[:2] for c in _lines(tmp_path / "py")] == [["workrunner_adapters.row_tools", "seat"]] + [
        ["workrunner_adapters.row_tools", "new"]
    ]


def test_a_firm_email_while_the_result_is_checked_stops_the_finish(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "new", "0", "2")
    _tick(env)
    _tick(env)
    assert not any("seat_job" in c for c in _lines(tmp_path / "py"))
    assert "while your result was checked" in _lines(tmp_path / "agents")[1]


def test_a_lead_that_died_with_no_outcome_is_resumed_and_charged_what_its_transcript_shows(tmp_path: Path) -> None:
    """FALSIFIER: charge a dead run all it was given and a killed $300 run leaves nothing; read no transcript and
    it is charged $300 instead of the $4 it spent."""
    env = _env(tmp_path)
    _request(env, cap="300.00")
    (tmp_path / "die").write_text("")
    _tick(env)
    (tmp_path / "die").unlink()
    _tick(env)
    first, again = _lines(tmp_path / "agents")
    assert "--resume " in again and "no OUTCOME line" in again
    assert "--max-budget-usd 300.00" in first and "--max-budget-usd 296.00" in again  # every run is given all left


def test_the_runaway_stop_is_a_persons_with_one_page(tmp_path: Path) -> None:
    """FALSIFIER: ignore what the runs spent and the lead is resumed past the stop."""
    env = _env(tmp_path)
    _request(env, cap="2.00")
    _tick(env)  # spends 1.50 of 2.00, ends with no outcome
    _tick(env)  # resumed with 0.50 left; spends 1.50 more
    (Path(env["HOME"]) / "workrunner" / ROW / "worked.txt").write_text("Invented.\n")  # it did work: not unchanged
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 2
    (page,) = _lines(tmp_path / "pages")
    assert ROW in page and "runaway_stop" in page
    assert list((Path(env["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md"))
    assert any("person:runaway_stop" in x for x in _closed(env))


def test_a_held_row_is_never_started_and_once_lifted_an_answered_thread_closes_quietly(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    seat = Path(env["HOME"]) / "work" / "x" / "seat" / ROW
    seat.mkdir(parents=True)
    _tick(env)
    assert _lines(tmp_path / "agents") == []
    seat.rmdir()
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW} msg-sent-1")
    _tick(env)
    _tick(env)
    assert _lines(tmp_path / "py") == [
        f"workrunner_adapters.handover_job refresh {ROW} --row-only",  # while held: is it still open?
        f"workrunner_adapters.lead_seat quiet {ROW} msg-sent-1",
    ]
    assert any("closed:already_answered" in x for x in _closed(env))


def test_a_held_row_the_seat_has_closed_is_closed_here_and_one_still_open_is_left(tmp_path: Path) -> None:
    """The hold is a folder someone left behind. FALSIFIER: return on the hold before asking, and ROW stays open."""
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2, conv="c0ffee0000000000bbbb")
    for row in (ROW, ROW2):
        (Path(env["HOME"]) / "work" / "x" / "seat" / row).mkdir(parents=True)
    # Asked in the conversations' order: ROW's, then ROW2's.
    _answers(tmp_path, "refresh", "row_already_delivered", "0")
    _tick(env)
    assert any("closed:elsewhere" in x for x in _closed(env, ROW)) and _closed(env, ROW2) == []
    asked = _lines(tmp_path / "py")
    assert [a.split()[2:4] for a in asked] == [[ROW, "--row-only"], [ROW2, "--row-only"]]
    _tick(env)
    assert _lines(tmp_path / "py") == asked and _lines(tmp_path / "agents") == []  # within the hour: not asked again


def test_a_held_row_is_not_closed_by_a_seat_that_cannot_be_read(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    (Path(env["HOME"]) / "work" / "x" / "seat" / ROW).mkdir(parents=True)
    _answers(tmp_path, "refresh", "row_seat_unreachable")
    _tick(env)
    assert _closed(env) == [] and _lines(tmp_path / "agents") == []


def test_a_hold_mid_run_stops_staging_and_the_finish(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _tick(env)
    hand = Path(env["HOME"]) / "inbox" / "task-20261215T010000-4242.md"
    hand.write_text(f"Take row {ROW} by hand.\n")
    _tick(env)
    assert (
        _lines(tmp_path / "py") == [f"workrunner_adapters.handover_job refresh {ROW} --row-only"]
        and len(_lines(tmp_path / "agents")) == 1
    )


def test_a_refused_quiet_ending_resumes_the_lead(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW} msg-sent-1")
    _answers(tmp_path, "quiet", "not_answered_after_firm")
    _tick(env)
    _tick(env)
    assert "not_answered_after_firm" in _lines(tmp_path / "agents")[1] and _closed(env) == []


def test_two_rows_of_one_conversation_have_one_lead_and_a_hold_on_either_holds_it(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2)
    (Path(env["HOME"]) / "work" / "x" / "seat" / ROW2).mkdir(parents=True)
    _tick(env)
    assert _lines(tmp_path / "agents") == []
    (Path(env["HOME"]) / "work" / "x" / "seat" / ROW2).rmdir()
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    (start,) = _lines(tmp_path / "agents")
    assert ROW in start and ROW2 in start
    _tick(env)  # ROW filed; ROW2 still open on the seat: the lead is resumed with it
    assert any("filed" in x for x in _closed(env, ROW))
    assert f"Still open in this conversation: {ROW2}" in _lines(tmp_path / "agents")[1]


def test_a_row_the_one_delivery_answered_is_closed_and_the_lead_not_resumed(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _answers(tmp_path, "refresh", "row_already_delivered")
    _tick(env)
    _tick(env)
    assert any("closed:elsewhere" in x for x in _closed(env, ROW2)) and len(_lines(tmp_path / "agents")) == 1


def test_the_seat_out_of_reach_waits_with_no_resume(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "stage", "seat_unreachable")
    _tick(env)
    _tick(env)
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1 and any("filed" in x for x in _closed(env))


def test_a_monitor_entry_naming_no_lead_starts_nothing(tmp_path: Path) -> None:
    env = _env(tmp_path, monitor={"model": "model-x"})
    _request(env)
    done = subprocess.run([str(BIN / "ops-monitor")], env=env, timeout=30, check=False)  # noqa: S603 - the script under test, a fixed path
    assert done.returncode == 1  # no monitor.lead named at all: said, never a quiet exit
    assert _lines(tmp_path / "agents") == [] and list((Path(env["HOME"]) / "inbox").glob("monitor-*"))


def test_the_leads_settings_turn_off_the_repos_hooks_and_leave_only_the_notes_folder_writable() -> None:
    """FALSIFIER: keep a deny on all of ~/.claude/projects and the lead can never save a note; drop the hooks
    switch and the repo's reply-format hook bounces the lead's final message and buries its OUTCOME line."""
    import re

    def hits(path: str, glob: str) -> bool:  # gitignore-style, as Claude Code reads a path rule: * stops at /
        rx = re.escape(glob).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
        return re.fullmatch(rx, path) is not None

    got = json.loads((BIN.parent / "finisher" / "lead-settings.json").read_text())
    assert got["disableAllHooks"] is True
    edits = [r[5:-1] for r in got["permissions"]["deny"] if r.startswith(("Edit(", "Write("))]
    note = "~/.claude/projects/-home-ops-dev-ss-console/memory/note_invented.md"
    talk = "~/.claude/projects/-home-ops-dev-ss-console/0000-invented.jsonl"
    assert not any(hits(note, g) for g in edits)
    assert any(hits(talk, g) for g in edits) and any(hits("~/.claude/settings.json", g) for g in edits)


def test_the_leads_settings_leave_out_every_page_written_for_smds_own_sessions() -> None:
    """The lead read the repo's CLAUDE.md pages and rules on every handed request, twice its own brief and in
    places against it (2026-12-23). Every such page the repo tracks is left out by the lead's settings, at the
    workspace's checkout and a rehearsal's. FALSIFIER: drop a claudeMdExcludes line, or track a CLAUDE.md, AGENTS.md
    or rules page no line covers."""
    import re

    def hits(path: str, glob: str) -> bool:  # ** crosses folders, * stops at /
        rx = re.escape(glob).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
        return re.fullmatch(rx, path) is not None

    repo = BIN.parents[2]
    globs = json.loads((BIN.parent / "finisher" / "lead-settings.json").read_text())["claudeMdExcludes"]
    tracked = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True, check=True).stdout.split(
        "\n"
    )
    names = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")  # AGENTS.md is read in place of a left-out CLAUDE.md
    pages = [p for p in tracked if p.rsplit("/", 1)[-1] in names or p.startswith(".claude/rules/")]
    assert {"CLAUDE.md", "AGENTS.md"} <= set(pages) and any(p.startswith(".claude/rules/") for p in pages)  # not blind
    # The workspace's checkout, and a rehearsal's copy of it, which Claude Code sees by its real path.
    for checkout in ("/home/ops/dev/ss-console", "/home/ops/rehearsal/ss-console"):
        assert [p for p in pages if not any(hits(f"{checkout}/{p}", g) for g in globs)] == []
        assert not any(hits(f"{checkout}/operator/ops-machine/finisher/lead-brief.md", g) for g in globs)
    assert not any(hits("/home/ops/.claude/projects/-home-ops-dev-ss-console/memory/MEMORY.md", g) for g in globs)


def test_a_follow_up_after_a_delivery_gets_the_whole_stop_again(tmp_path: Path) -> None:
    """FALSIFIER: add up the conversation for ever and a thread of ordinary follow-ups reaches the stop."""
    env = _env(tmp_path)
    (tmp_path / "cost").write_text("150")
    _request(env, cap="200.00")
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    _tick(env)  # filed: 150 of 200 spent on the first request
    assert any("filed" in x for x in _closed(env))
    _request(env, row=ROW2)  # the attorney's follow-up, same conversation
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW2}")
    _tick(env)
    assert "--max-budget-usd 200.00" in _lines(tmp_path / "agents")[-1]


def test_an_answer_with_no_files_is_a_delivery_too(tmp_path: Path) -> None:
    """An answer with no files ends as a delivery, as a document does: its spend counts afresh after it."""
    env = _env(tmp_path)
    _request(env, conv=None)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _tick(env)
    _tick(env)
    assert any(f"delivered {ROW}" in x for x in _lines(Path(env["HOME"]) / "logs" / "monitor.log"))


def test_the_same_ending_again_with_nothing_changed_pages_once_and_the_lead_carries_on(tmp_path: Path) -> None:
    """FALSIFIER: no repeat mark and a code that keeps coming back spends the stop while nobody hears of it."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "stage", *["check_failed"] * 4)
    for _ in range(5):
        _tick(env)
    pages = _lines(tmp_path / "pages")
    assert len(pages) == 1 and "same_ending_again" in pages[0]
    assert len(_lines(tmp_path / "agents")) == 5  # started, then resumed every time


def test_an_already_answered_that_names_no_message_is_sent_back_to_name_it(tmp_path: Path) -> None:
    """FALSIFIER: accept a bare ALREADY ANSWERED and a row closes on no evidence that anything answered it."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW}")
    _tick(env)
    _tick(env)
    assert _lines(tmp_path / "py") == [] and _closed(env) == []
    assert "names no message" in _lines(tmp_path / "agents")[1]


def test_an_email_that_asks_nothing_closes_with_no_reply_and_no_page(tmp_path: Path) -> None:
    """FALSIFIER: drop the ending and a thank-you is answered, or paged, as the lead's only ways out."""
    env = _env(tmp_path)
    _request(env, result=False)
    _say(tmp_path, f"OUTCOME: NOTHING ASKED {ROW}")
    _tick(env)
    _tick(env)
    assert _lines(tmp_path / "py") == [f"workrunner_adapters.lead_seat nothing-asked {ROW} --seat-app"]
    assert any("closed:nothing_asked" in x for x in _closed(env))
    assert _lines(tmp_path / "pages") == [] and len(_lines(tmp_path / "agents")) == 1


def test_of_two_rows_only_the_one_named_closes_and_a_bare_ending_closes_neither(tmp_path: Path) -> None:
    """FALSIFIER: take the first row when the ending names none and a real request closes unanswered."""
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2)
    _say(tmp_path, "OUTCOME: NOTHING ASKED")
    _tick(env)
    _tick(env)
    assert _closed(env) == [] and _closed(env, ROW2) == [] and _lines(tmp_path / "py") == []
    assert "names no row" in _lines(tmp_path / "agents")[1]
    _say(tmp_path, f"OUTCOME: NOTHING ASKED {ROW2}")
    _tick(env)
    _tick(env)
    assert any("nothing_asked" in x for x in _closed(env, ROW2)) and _closed(env) == []
    assert f"Still open in this conversation: {ROW}." in _lines(tmp_path / "agents")[-1]


def test_a_nothing_asked_the_seat_refuses_or_does_not_know_goes_back_to_be_answered(tmp_path: Path) -> None:
    """A refusal on the seat's facts, then a seat on an older release: the lead is told to answer it as a request, and
    the ending it gives next is acted on. The same ending again pages SMD once, as every other does."""
    for code in ("asks_a_question", "nothing_asked_not_taken"):
        t = tmp_path / code
        t.mkdir()
        env = _env(t)
        _request(env)
        _say(t, f"OUTCOME: NOTHING ASKED {ROW}")
        _answers(t, "quiet", *[code] * 4)
        _tick(env)
        _tick(env)
        told = _lines(t / "agents")[1]
        assert code in told and "take the email as a request" in told and _closed(env) == []
        _tick(env)
        _tick(env)
        assert len(_lines(t / "pages")) == 1
        _say(t, f"OUTCOME: READY TO FILE {ROW}")
        _tick(env)
        _tick(env)
        assert any("filed" in x for x in _closed(env))


def test_a_nothing_asked_the_seat_could_not_check_now_waits_and_writes_to_nobody(tmp_path: Path) -> None:
    """FALSIFIER: hand a busy mailbox back to the lead as a refusal and the thank-you gets a reply after all."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: NOTHING ASKED {ROW}")
    _answers(tmp_path, "quiet", "mailbox_unread", "seat_unreachable", "ok")
    for _ in range(3):
        _tick(env)
    assert _closed(env) == [] and len(_lines(tmp_path / "agents")) == 1
    _tick(env)
    assert any("nothing_asked" in x for x in _closed(env)) and len(_lines(tmp_path / "agents")) == 1


def test_a_delivery_closes_only_its_row_and_the_lead_ends_the_other_naming_the_reply(tmp_path: Path) -> None:
    """FALSIFIER: close every claimed row of the conversation on one delivery and a second email's own ask is
    closed unanswered."""
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    _tick(env)  # filed and replied for the first row; the second is still open
    assert any("filed" in x for x in _closed(env)) and _closed(env, ROW2) == []
    again = _lines(tmp_path / "agents")[-1]
    assert f"Still open in this conversation: {ROW2}" in again and "ALREADY ANSWERED <row> <message id>" in again
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW2} msg-our-reply")
    _tick(env)
    _tick(env)
    assert f"workrunner_adapters.lead_seat quiet {ROW2} msg-our-reply" in _lines(tmp_path / "py")
    assert any("already_answered" in x for x in _closed(env, ROW2))


def test_a_row_the_lead_was_never_given_is_never_ended_by_naming_its_reply(tmp_path: Path) -> None:
    """The unseen variation of a reply that answers several rows: the lead names, as already answered, a request of
    its conversation it was never given (the seat holds it, this workspace has no task for it). FALSIFIER: act on
    an OUTCOME for any row the lead names and a request no lead read is closed by a reply never written for it."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW2} msg-our-reply")
    _tick(env)
    _tick(env)
    assert not [x for x in _lines(tmp_path / "py") if "lead_seat" in x]
    assert _closed(env) == [] and _closed(env, ROW2) == []
    assert (
        f"Your OUTCOME named {ROW2}, which is not an open row of this conversation" in _lines(tmp_path / "agents")[-1]
    )


def test_a_filing_refused_on_an_unconfirmed_case_resumes_the_lead(tmp_path: Path) -> None:
    """The seat's file check refuses a filing on a case only guessed (unproven_on_matter): the lead confirms the
    case and ends again, never closed."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "finish", "unproven_on_matter")
    _tick(env)
    _tick(env)
    assert "unproven_on_matter" in _lines(tmp_path / "agents")[1] and _closed(env) == []


def _givens(t: Path) -> list[str]:
    return [a.split("--max-budget-usd ")[1].split()[0] for a in _lines(t / "agents")]


def test_three_resumed_runs_are_charged_once_each_from_the_transcript(tmp_path: Path) -> None:
    """FALSIFIER: add up each run's JSON total_cost_usd (the whole session's) and the third run is given 170."""
    env = _env(tmp_path)
    (tmp_path / "cost").write_text("10")
    _request(env, cap="200.00")
    for n in range(3):
        _tick(env)
        (Path(env["HOME"]) / "workrunner" / ROW / "worked.txt").write_text(f"Invented {n}.\n")  # each run works
    assert _givens(tmp_path) == ["200.00", "190.00", "180.00"]


def test_a_filed_row_whose_reply_failed_is_finished_again_and_pages_once(tmp_path: Path) -> None:
    """FALSIFIER: let the refresh decide a reply_* code and the filed row closes with no reply, silently."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    _answers(tmp_path, "finish", "reply_transport_error", "reply_transport_error", "reply_transport_error")
    _answers(tmp_path, "refresh", "row_already_delivered", "row_already_delivered", "row_already_delivered")
    for _ in range(3):
        _tick(env)
    assert (
        _closed(env) == []
        and [c.split()[0] for c in _lines(tmp_path / "py")].count("workrunner_adapters.seat_job") == 3
    )
    assert not any("handover_job" in c for c in _lines(tmp_path / "py"))
    (page,) = _lines(tmp_path / "pages")
    assert "reply_transport_error" in page
    _tick(env)  # the finish sends it
    assert any("filed" in x for x in _closed(env))


def test_a_finish_whose_answer_was_lost_counts_as_delivered_once_the_row_is_gone(tmp_path: Path) -> None:
    """FALSIFIER: read a non-number from `new` as a wait and the conversation never moves again."""
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2)
    _say(tmp_path, f"Done.\nOUTCOME: READY TO FILE {ROW}")
    _tick(env)
    _answers(tmp_path, "finish", "timeout_expired")
    _tick(env)  # filed and replied on the seat, but the answer timed out
    finish = Path(env["HOME"]) / "workrunner" / ROW / "finish"
    finish.mkdir(parents=True)
    (finish / "record-sent.json").write_text("{}")  # every filing done and the reply asked, before the timeout
    _answers(tmp_path, "new", "handover_row_already_delivered")
    _answers(tmp_path, "refresh", "row_already_delivered")
    _tick(env)
    assert any("filed" in x for x in _closed(env)) and _closed(env, ROW2) == []
    assert f"Still open in this conversation: {ROW2}" in _lines(tmp_path / "agents")[-1]


def test_a_row_whose_conversation_the_seat_names_late_joins_that_conversations_lead(tmp_path: Path) -> None:
    """FALSIFIER: re-key a row to its conversation only once it is gone, and a second email of the conversation
    whose conversation the seat named late gets a lead of its own, the two answered apart."""
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2, conv=None)  # the seat named no conversation at its claim
    (tmp_path / f"conv-{ROW2}").write_text(CONV + "\n")  # it names it now
    _say(tmp_path, "Working.")
    for _ in range(3):
        _tick(env)
    leads = _lines(tmp_path / "agents")
    assert any(x.startswith(f"workrunner_adapters.handover_job refresh {ROW2}") for x in _lines(tmp_path / "py"))
    (first,) = [a for a in leads if "You are the lead" in a]
    assert ROW in first and ROW2 in first
    assert len({p.name for p in (Path(env["HOME"]) / "state" / "monitor").glob("lead-*")}) == 1


def test_a_row_named_after_its_own_lead_ran_joins_the_conversations_lead_which_is_told(tmp_path: Path) -> None:
    """FALSIFIER: move the row with no word to the lead it joins and that lead finishes its own rows only."""
    env = _env(tmp_path)
    _request(env)
    _request(env, row=ROW2, conv=None)
    _say(tmp_path, "Working.")
    _tick(env)
    (tmp_path / f"conv-{ROW2}").write_text(CONV + "\n")
    for _ in range(2):
        _tick(env)
    leads = _lines(tmp_path / "agents")
    assert any(f"joined this conversation since you last ran: {ROW2}" in a and "--resume" in a for a in leads)
    assert len([a for a in leads if "You are the lead" in a]) == 2  # before the seat named it: one each


def test_a_row_that_leaves_mid_filing_without_this_finishs_receipts_is_closed_not_filed(tmp_path: Path) -> None:
    """FALSIFIER: count any row gone after a pending file as filed and a could-not ending, or a row a person
    took, is logged delivered and resets the conversation's spend."""
    env = _env(tmp_path)
    for row, seat_said, ending in (
        (ROW, "row_already_delivered", "closed:help_filing_unproven"),
        (ROW2, "row_not_the_workspaces", "closed:elsewhere"),
    ):
        _request(env, row=row, conv=None)
        _say(tmp_path, f"OUTCOME: READY TO FILE {row}")
        _tick(env)
        _answers(tmp_path, "finish", "help_filing_unproven")
        _answers(tmp_path, "refresh", seat_said)
        _tick(env)
        (closed,) = _closed(env, row)
        assert ending in closed and "filed" not in closed
    assert not any(" delivered " in x for x in _lines(Path(env["HOME"]) / "logs" / "monitor.log"))


def test_a_later_request_after_a_runaway_stop_gets_the_whole_stop_again(tmp_path: Path) -> None:
    """FALSIFIER: reset the spend only on a filed delivery and every later request in the thread is a person's."""
    env = _env(tmp_path)
    _request(env)
    (tmp_path / "cost").write_text("199.8")
    _tick(env)
    _tick(env)
    assert any("runaway_stop" in x for x in _closed(env))
    (tmp_path / "cost").write_text("1")
    _request(env, row=ROW2, result=False)
    _tick(env)
    assert _closed(env, ROW2) == [] and _givens(tmp_path)[-1] == "200.00"


def test_a_job_finished_at_its_stop_is_still_filed(tmp_path: Path) -> None:
    """FALSIFIER: check the stop before the lead's ending and a finished job goes to a person."""
    env = _env(tmp_path)
    (tmp_path / "cost").write_text("199.8")
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    _tick(env)
    assert any("filed" in x for x in _closed(env)) and _lines(tmp_path / "pages") == []


def test_runs_that_keep_ending_with_no_outcome_page_once_and_carry_on(tmp_path: Path) -> None:
    """Each run changes the row's files (the lead working on): never "unchanged", so carried on."""
    env = _env(tmp_path)
    _request(env)
    for n in range(5):
        _tick(env)
        (Path(env["HOME"]) / "work" / "x" / f"handover-{ROW}" / "draft.txt").write_text(f"Invented draft {n}.\n")
    assert len(_lines(tmp_path / "agents")) == 5
    (page,) = _lines(tmp_path / "pages")
    assert "no_outcome_again" in page


def test_an_ending_that_waits_over_an_hour_pages_once(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    _answers(tmp_path, "finish", "seat_unreachable", "seat_unreachable", "seat_unreachable")
    _tick(env)
    (pending,) = (Path(env["HOME"]) / "state" / "monitor").glob("lead-*/pending")
    os.utime(pending, (pending.stat().st_atime - 3700, pending.stat().st_mtime - 3700))
    _tick(env)
    _tick(env)
    (page,) = _lines(tmp_path / "pages")
    assert "pending_over_an_hour seat_unreachable" in page and _closed(env) == []  # what the seat last answered


def test_a_nothing_asked_waiting_over_an_hour_pages_the_code_the_seat_last_gave(tmp_path: Path) -> None:
    """The wait's other cause, a seat that answers but cannot look: the page names that code, not the restart's."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: NOTHING ASKED {ROW}")
    _answers(tmp_path, "quiet", "mailbox_unread", "mailbox_unread")
    _tick(env)
    _tick(env)
    (pending,) = (Path(env["HOME"]) / "state" / "monitor").glob("lead-*/pending")
    os.utime(pending, (pending.stat().st_atime - 3700, pending.stat().st_mtime - 3700))
    _tick(env)
    (page,) = _lines(tmp_path / "pages")
    assert "pending_over_an_hour mailbox_unread" in page


def test_the_lead_runs_without_the_seat_token_and_code_keeps_it(tmp_path: Path) -> None:
    """FALSIFIER: start the lead with the monitor's environment and its tools hold the seat token."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: READY TO FILE {ROW}")
    _tick(env)
    assert (tmp_path / "lead-env").read_text().split() == ["none", "1"]
    _tick(env)
    assert (tmp_path / "py-fly").read_text().strip() == "fly-invented"


def test_the_leads_tool_environment_drops_the_seat_token_and_row_tools_reads_it_itself(tmp_path: Path) -> None:
    """FALSIFIER: drop the OPS_LEAD line from ops-tool-env and a lead's Bash command holds the seat token."""
    from workrunner_adapters import row_tools

    secrets = tmp_path / ".ops-secrets"
    secrets.write_text("export FLY_API_TOKEN=FlyV1\\ fm2_invented,more\nexport OPS_SEAT_APP=hermes-x\n")
    probe = f'. {BIN / "ops-tool-env"}; printf %s "${{FLY_API_TOKEN:-none}}"'
    for lead, want in (("1", "none"), ("", "FlyV1 fm2_invented,more")):
        got = subprocess.run(  # noqa: S603 - bash sources the env file under test
            ["/bin/bash", "-c", probe], env={"HOME": str(tmp_path), "OPS_LEAD": lead}, capture_output=True, text=True
        )
        assert got.stdout == want
    name = row_tools.SEAT_TOKEN
    saved = os.environ.pop(name, None)
    try:
        row_tools.seat_token(secrets)
        assert os.environ.get(name) == "FlyV1 fm2_invented,more"
    finally:
        os.environ.pop(name, None)
        if saved is not None:
            os.environ[name] = saved


def test_the_lead_cannot_write_its_stop_its_spend_or_the_finish_and_no_adapter_spelling_slips_past() -> None:
    got = json.loads((BIN.parent / "finisher" / "lead-settings.json").read_text())["permissions"]["deny"]
    for sub in ("cap_usd", "worker-runs/**", "staged/**", "finish/**"):
        assert f"Write(~/workrunner/*/{sub})" in got and f"Edit(//home/ops/workrunner/*/{sub})" in got
    assert not any("workrunner_adapters." in r for r in got)  # the bare module name matches the slash spelling too
    assert {
        "Bash(*seat_job*)",
        "Bash(*finish_from*)",
        "Bash(*ops-secrets*)",
        "Bash(*cap_usd*)",
        "Bash(*recipe-run*)",
    } <= set(got)


def test_with_no_lead_running_the_checkout_is_brought_to_main_first(tmp_path: Path) -> None:
    """FALSIFIER: never refresh in the monitor and a merged brief or row_tools change waits for a job to run."""
    env = _env(tmp_path)
    _request(env)
    _tick(env)
    assert _lines(tmp_path / "refreshed") == ["refreshed"]


def test_the_checkout_is_left_alone_while_a_lead_runs(tmp_path: Path) -> None:
    """FALSIFIER: refresh under a running lead and its briefs and row_tools change beneath it."""
    env = _env(tmp_path)
    lead = Path(env["HOME"]) / "state" / "monitor" / f"lead-{CONV}"
    lead.mkdir(parents=True)
    run = subprocess.Popen(["/bin/sh", "-c", "sleep 30"])  # a stand-in for a running lead
    try:
        ps = ["ps", "-o", "lstart=", "-p", str(run.pid)]
        at = subprocess.run(ps, capture_output=True, text=True, check=True)  # noqa: S603 - a fixed ps command line, no input
        (lead / "pid").write_text(f"{run.pid} {' '.join(at.stdout.split())}\n")
        _tick(env)
        assert _lines(tmp_path / "refreshed") == []
    finally:
        run.kill()
        run.wait()


def test_a_failed_refresh_is_logged_and_the_tick_goes_on(tmp_path: Path) -> None:
    env = _env(tmp_path)
    Path(env["OPS_CHECKOUT_LIB"]).write_text(
        'checkout_to_main() { CHECKOUT_WHY="fetch failed, invented"; return 1; }\n'
    )
    _request(env)
    _tick(env)
    log = _lines(Path(env["HOME"]) / "logs" / "monitor.log")
    assert any("checkout not refreshed (fetch failed, invented)" in x for x in log)
    assert len(_lines(tmp_path / "agents")) == 1  # the lead still started, on the tree as it is


INSTALLER = """#!/bin/sh
echo "$1 ${{FLY_API_TOKEN:-none}}" >> {t}/installs
[ {rc} -eq 0 ] || exit {rc}
{py} -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' \\
  "$1/operator/requirements/jobs.txt" > "$1/operator/runners/jobs/.venv/.jobs-pins.sha256"
"""
IDLE = "/usr/sbin/cron -f\n"


def _behind(t: Path, rc: int = 0) -> tuple[dict, Path, Path]:
    """(a workspace whose jobs venv was installed from older pins, the venv, the pins): a stand-in installer, no
    network, that stamps the checkout's pins when it works, and a process list with nothing of ours in it."""
    made = _env(t)
    op = Path(made["OPS_REPO"]) / "operator"
    pins, venv = op / "requirements" / "jobs.txt", op / "runners" / "jobs" / ".venv"
    pins.parent.mkdir()
    pins.write_text("invented==2\n")
    venv.mkdir(parents=True)
    (venv / ".jobs-pins.sha256").write_text("older\n")
    _exe(t / "bin" / "jobs-venv", INSTALLER.format(t=t, rc=rc, py=sys.executable))
    _exe(t / "bin" / "ps-all", f"#!/bin/sh\ncat {t}/ps-out\n")
    (t / "ps-out").write_text(IDLE)
    made.update(OPS_JOBS_VENV_TOOL=str(t / "bin" / "jobs-venv"), OPS_PS=str(t / "bin" / "ps-all"))
    return made, venv, pins


def _installs(t: Path) -> int:
    return len(_lines(t / "installs"))


def _log(made: dict) -> str:
    return (Path(made["HOME"]) / "logs" / "monitor.log").read_text()


def test_a_venv_behind_the_checkouts_pins_is_installed_once(tmp_path: Path) -> None:
    """FALSIFIER: without it a merged dependency (a HEIC reader) waits for someone to run ops-jobs-venv by hand."""
    made, _venv, _pins = _behind(tmp_path)
    _request(made)
    _tick(made)
    _tick(made)
    assert _lines(tmp_path / "installs") == [f"{made['OPS_REPO']} none"]  # once, and with no seat token
    assert len(_lines(tmp_path / "agents")) >= 1 and _lines(tmp_path / "pages") == []


def test_pins_that_this_ticks_own_refresh_brings_are_installed_in_it(tmp_path: Path) -> None:
    made, _venv, pins = _behind(tmp_path)
    _tick(made)
    Path(made["OPS_CHECKOUT_LIB"]).write_text(f"checkout_to_main() {{ echo 'invented==3' > {pins}; }}\n")
    _tick(made)
    assert _installs(tmp_path) == 2


def test_the_venv_is_left_alone_while_anything_runs_on_it_and_tried_on_the_next_tick(tmp_path: Path) -> None:
    """FALSIFIER: install then, and packages change under a job, or under a side run that outlived its lead."""
    made, venv, _pins = _behind(tmp_path)
    running = (
        f"/bin/bash /opt/ops/bin/ops-workrunner-run {ROW} 1\n",
        f"{venv}/bin/python -m workrunner_adapters.row_tools recipe-run {ROW}\n",
        "runners/jobs/.venv/bin/python -m workrunner_adapters.seat_job new\n",  # a hand filing, by its short path
        "",  # a process list that could not be read
    )
    for said in running:
        (tmp_path / "ps-out").write_text(said)
        _tick(made)
        assert _installs(tmp_path) == 0
    (tmp_path / "ps-out").write_text(IDLE)
    _tick(made)
    assert _installs(tmp_path) == 1


def test_the_venv_is_left_alone_while_a_lead_runs(tmp_path: Path) -> None:
    made, _venv, _pins = _behind(tmp_path)
    lead = Path(made["HOME"]) / "state" / "monitor" / f"lead-{CONV}"
    lead.mkdir(parents=True)
    run = subprocess.Popen(["/bin/sh", "-c", "sleep 30"])  # a stand-in for a running lead
    try:
        ps = ["ps", "-o", "lstart=", "-p", str(run.pid)]
        at = subprocess.run(ps, capture_output=True, text=True, check=True)  # noqa: S603 - a fixed ps command line, no input
        (lead / "pid").write_text(f"{run.pid} {' '.join(at.stdout.split())}\n")
        _tick(made)
        assert _installs(tmp_path) == 0
    finally:
        run.kill()
        run.wait()


FLOCK = """#!{py}
import fcntl, sys
try:
    fcntl.flock(int(sys.argv[2]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
"""


def test_the_work_runners_lock_is_never_waited_for(tmp_path: Path) -> None:
    """The lock bin/ops-workrunner-run takes (fcntl.flock on .venv.lock), held here by this test."""
    made, venv, _pins = _behind(tmp_path)
    _exe(tmp_path / "bin" / "flock", FLOCK.format(py=sys.executable))  # the kernel's lock, on a machine with no flock
    _request(made)
    with (venv.parent / ".venv.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        _tick(made)
        assert _installs(tmp_path) == 0 and _lines(tmp_path / "pages") == []
        assert len(_lines(tmp_path / "agents")) == 1  # the request's lead starts all the same
    _tick(made)
    assert _installs(tmp_path) == 1


def test_an_install_that_fails_is_logged_paged_once_and_the_lead_still_starts(tmp_path: Path) -> None:
    made, _venv, pins = _behind(tmp_path, rc=3)
    _request(made)
    _tick(made)
    assert len(_lines(tmp_path / "agents")) == 1
    assert "jobs venv not brought up to date (exit 3)" in _log(made)
    _tick(made)
    assert _installs(tmp_path) == 1  # not again within the hour: a failing install never holds up every tick
    hour_ago = time.time() - 3700
    os.utime(Path(made["HOME"]) / "state" / "monitor" / "venv-failed", (hour_ago, hour_ago))
    _tick(made)
    assert _installs(tmp_path) == 2
    pins.write_text("invented==3\n")
    _tick(made)
    assert _installs(tmp_path) == 3  # at once for newer pins
    assert len([x for x in _lines(tmp_path / "pages") if "jobs_venv_install_failed" in x]) == 1


def test_an_install_that_hangs_is_stopped_and_the_tick_goes_on(tmp_path: Path) -> None:
    made, _venv, _pins = _behind(tmp_path)
    _exe(tmp_path / "bin" / "jobs-venv", "#!/bin/sh\nsleep 60\n")
    made["OPS_WORKRUNNER_REFRESH_SECONDS"] = "1"
    _request(made)
    _tick(made)  # itself bounded at 30 seconds
    assert len(_lines(tmp_path / "agents")) == 1
    assert "(exit 124)" in _log(made)


def test_a_checkout_that_names_no_monitor_lead_is_logged_and_exits_non_zero(tmp_path: Path) -> None:
    """FALSIFIER: read a missing monitor.lead as "off" and every tick exits 0 with nothing said (2026-12-16)."""
    env = _env(tmp_path, monitor={"model": "model-x"})
    _request(env)
    done = subprocess.run([str(BIN / "ops-monitor")], env=env, timeout=30, check=False)  # noqa: S603 - the script under test, a fixed path
    assert done.returncode == 1
    log = _lines(Path(env["HOME"]) / "logs" / "monitor.log")
    assert any("names no monitor.lead for hermes-x" in x for x in log)
    off = _env(tmp_path / "off", monitor={"lead": False, "model": "model-x"})
    assert subprocess.run([str(BIN / "ops-monitor")], env=off, timeout=30, check=False).returncode == 0  # noqa: S603 - the script under test, a fixed path


def test_a_row_with_no_conversation_file_writes_nothing_to_the_log(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env, conv=None)
    done = subprocess.run([str(BIN / "ops-monitor")], env=env, timeout=30, check=True, capture_output=True, text=True)  # noqa: S603 - the script under test, a fixed path
    assert "conversation: No such file" not in done.stderr


def test_a_quiet_close_the_seat_made_but_whose_answer_was_lost_ends_closed_on_the_next_tick(tmp_path: Path) -> None:
    """The seat DID close the row and the answer was lost (a restart mid-answer): the next tick's close is refused
    as already done, the row is read as the seat's no more, and it ends closed, never delivered or resumed."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW} msg-sent-1")
    _answers(tmp_path, "quiet", "seat_unreachable:no_deliver_answer_from_the_seat", "row_not_open")
    _answers(tmp_path, "refresh", "row_already_delivered")
    for _ in range(3):
        _tick(env)
    quiet = [x for x in _lines(tmp_path / "py") if "lead_seat quiet" in x]
    closed = _closed(env)
    assert len(quiet) == 2 and len(_lines(tmp_path / "agents")) == 1
    assert any("closed:row_not_open" in x for x in closed) and not any("filed" in x for x in closed)
    assert not any("seat_job" in x for x in _lines(tmp_path / "py"))


def test_a_lead_with_no_pid_file_yet_or_any_more_and_no_spend_base_says_nothing(tmp_path: Path) -> None:
    """FALSIFIER: put the error redirect after the input redirect again and every tick prints `pid: No such file`
    (2026-12-22, a lead's run removing its pid file), or `base: No such file` while spend is unread."""
    env = _env(tmp_path)
    _request(env)
    (tmp_path / "spend-unread").write_text("")  # counted from the files (given_all), no delivery base yet
    said, cmd = "", [str(BIN / "ops-monitor")]
    for _ in range(3):  # no lead yet; its run ended (pid file removed); resumed
        done = subprocess.run(cmd, env=env, timeout=30, check=True, capture_output=True, text=True)  # noqa: S603 - the script under test, a fixed path
        said += done.stderr
    assert _lines(tmp_path / "agents") and "No such file" not in said, said


def test_a_quiet_close_the_restarting_seat_never_answered_waits_with_no_resume(tmp_path: Path) -> None:
    """The adapter's code for a put that never reached the seat (seat_calls ``_placed``): a plain wait, no lead run."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, f"OUTCOME: ALREADY ANSWERED {ROW} msg-sent-1")
    _answers(tmp_path, "quiet", "seat_unreachable:no_answer_from_the_seat_placing_a_file",
             "seat_unreachable:no_deliver_answer_from_the_seat", "ok")  # fmt: skip
    for _ in range(3):
        _tick(env)
    assert _closed(env) == [] and len(_lines(tmp_path / "agents")) == 1
    _tick(env)
    assert any("closed:already_answered" in x for x in _closed(env)) and len(_lines(tmp_path / "agents")) == 1


def test_a_lead_that_ended_while_its_recipe_runs_is_left_and_resumed_with_its_ending(tmp_path: Path) -> None:
    """FALSIFIER: resume the lead at once and it is woken every tick to wait; stop the recipe when the lead ends and
    a walled run it began pays on unread while its row's half is lost."""
    from workrunner_adapters import side_run

    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "The chronology recipe is running.")  # no OUTCOME: the lead ends while it runs
    rh = Path(env["HOME"]) / "workrunner" / ROW
    child = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        side_run._write(rh, child.pid, "recipe", "recipe-1", new=False)
        _tick(env)
        _tick(env)
        _tick(env)
        assert len(_lines(tmp_path / "agents")) == 1 and child.poll() is None  # left alone, and nothing stopped it
    finally:
        child.kill()
        child.wait()
    (rh / "recipe" / "recipe-1").mkdir(parents=True)
    (rh / "recipe" / "recipe-1" / "unit").write_text("person")
    (rh / "recipe" / "recipe-1" / "ending").write_text("done /invented/Chron.docx")
    _tick(env)
    assert f"The chronology recipe finished: {ROW} person done /invented/Chron.docx." in _lines(tmp_path / "agents")[1]


def test_spend_that_cannot_be_read_never_stops_the_request_and_pages_smd_once(tmp_path: Path) -> None:
    """FALSIFIER (review 4): start nothing while spend is unread and a request waits on a cost control; page each
    tick and SMD is paged every five minutes."""
    env = _env(tmp_path)
    _request(env)
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "recipe-1.given").write_text("20.000000\n")
    (runs / "recipe-1.json").write_text('{"total_cost_usd": 5.0}\n')  # counted at its whole 20 while unread
    (runs / "read-1.json").write_text('{"total_cost_usd": 2.5}\n')
    (tmp_path / "spend-unread").write_text("")
    _tick(env)  # started: 200 less the 22.50 on the row
    (first,) = _lines(tmp_path / "agents")
    assert "--max-budget-usd 177.50" in first
    _tick(env)  # its first run counted at the whole 177.50 it was given: the runaway stop, as on main
    pages = _lines(tmp_path / "pages")
    assert len([p for p in pages if "spend_unread" in p]) == 1 and ROW in pages[0]
    lead = next((Path(env["HOME"]) / "state" / "monitor").glob("lead-*"))
    assert (lead / "spend-unread").exists()  # the side runs refuse while it stands (side_ceiling)


def test_a_recipe_or_prepare_still_running_is_counted_whole_in_the_leads_budget(tmp_path: Path) -> None:
    """FALSIFIER: give the lead the cap less settled spend alone and it and an unsettled recipe pass the cap."""
    env = _env(tmp_path)
    _request(env)
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "recipe-1.given").write_text("20.000000\n")
    (runs / "prepare-1.given").write_text("30.000000\n")
    (runs / "prepare-1.json").write_text('{"total_cost_usd": 5.0}\n')
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _tick(env)
    assert "--max-budget-usd 175.00" in _lines(tmp_path / "agents")[0]


def test_while_the_seats_turn_on_the_email_runs_code_waits_and_never_resumes_the_lead(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "seat", "open", "open", "ok")
    for _ in range(3):  # the lead's start, then two ticks while the seat's turn runs
        _tick(env)
    assert not any("seat_job" in c for c in _lines(tmp_path / "py")) and _closed(env) == []
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1 and any("filed" in x for x in _closed(env))
    assert sum("seat_job" in c for c in _lines(tmp_path / "py")) == 1


def test_a_seat_note_that_arrived_after_the_lead_read_resumes_it_once(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "seat", "new 0a1b2c3d4e5f6a7b", "ok")
    for _ in range(3):
        _tick(env)
    agents = _lines(tmp_path / "agents")
    assert len(agents) == 2 and "own note on this email arrived after you read the thread" in agents[1]
    assert any("filed" in x for x in _closed(env))


def test_a_lead_that_never_reads_the_seats_note_is_resumed_once_for_it_then_filed(tmp_path: Path) -> None:
    """A second ``new`` for the same notes files the lead's reply as it stands: never a paid resume per tick."""
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "seat", "new 0a1b2c3d4e5f6a7b", "new 0a1b2c3d4e5f6a7b", "new 0a1b2c3d4e5f6a7b")
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 2
    assert any("filed" in x for x in _closed(env)) and sum("seat_job" in c for c in _lines(tmp_path / "py")) == 1


def test_a_later_seat_note_resumes_the_lead_again(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "seat", "new 0a1b2c3d4e5f6a7b", "new 7b6a5f4e3d2c1b0a", "ok")
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 3 and any("filed" in x for x in _closed(env))


def test_a_finish_refused_while_the_seats_turn_runs_waits_with_no_resume(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "finish", "seat_turn_open", "delivered")
    for _ in range(3):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1 and any("filed" in x for x in _closed(env))


#: What a say claims of who has the request next: SMD handed it, or the lead not the one to fix it.
_HANDS = __import__("re").compile(r"\bSMD\b[^.]*\b(handed|takes|is paged)\b|handed (on )?to SMD|not yours to fix")
#: The endings the lead may end a row with (the OUTCOME lines this script reads).
_OUTCOMES = {"READY TO FILE", "ALREADY ANSWERED", "NOTHING ASKED"}


def _handed_to_smd(t: Path, code: str) -> bool:
    """Whether this script hands a row whose check refused with ``code`` (fixable false) to SMD, by running it."""
    t.mkdir()
    env = _env(t)
    _request(env)
    _say(t, f"OUTCOME: READY TO FILE {ROW}")
    _answers(t, "stage", "check_failed", "check_failed")
    check = {"ok": False, "findings": [{"code": code, "fixable": False}]}
    (Path(env["HOME"]) / "workrunner" / ROW / "check.json").write_text(json.dumps(check))
    _tick(env)
    _tick(env)
    return bool(list((Path(env["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md")))


def test_every_say_that_hands_the_request_on_is_one_this_script_hands_on(tmp_path: Path) -> None:
    """FALSIFIER (the review's first high finding): tell the lead "SMD is handed the request" for a code this script
    resumes the lead on, and the lead stops while nobody takes the request. The script is run, never read as text.
    No say today tells the lead SMD takes the request, so the per-code loop is empty by design: the two controls prove
    the detector and the run can each fail, and a say that gains those words is run through this script."""
    from workrunner_adapters import check_exits, lead_says, result_bar

    says = [*lead_says.SAYS.items(), *((c, w) for (_v, c), w in lead_says.BY_VERB.items())]
    says += [*result_bar.SAY.items(), *check_exits.SAYS.items()]  # a verb's own words are scanned beside the code's
    assert _HANDS.search("This is not yours to fix: SMD is handed the request.")  # the detector sees the old words
    assert _handed_to_smd(tmp_path / "control-yes", "chronology_not_measured")  # the run can answer yes
    assert not _handed_to_smd(tmp_path / "control-no", "check_crashed")  # and no
    for code in sorted({c for c, say in says if _HANDS.search(say)}):
        assert _handed_to_smd(tmp_path / code.replace(":", "-"), code), code


def test_a_quiet_ending_the_seat_refuses_resumes_the_lead_with_its_words(tmp_path: Path) -> None:
    """FALSIFIER: resume with the code alone and the lead reads only check.json, which says nothing of a quiet end."""
    import re

    from workrunner_adapters import lead_says

    for code in ("not_answered", "filed_needs_reply", "answered_by_missing", "refused", "invented_quiet_code"):
        t = tmp_path / code
        t.mkdir()
        env = _env(t)
        _request(env)
        _say(t, f"OUTCOME: ALREADY ANSWERED {ROW} msg-sent-1")
        _answers(t, "quiet", code)
        _tick(env)
        _tick(env)
        told = _lines(t / "agents")[1]
        words = told.split(f"({code}): ", 1)[1]
        assert words.split(" --", 1)[0].strip() and _closed(env) == []
        named = set(re.findall(r"\bend (?:OUTCOME: )?([A-Z]{2,}(?: [A-Z]{2,})+)", words))
        assert named <= _OUTCOMES and (named or code == "invented_quiet_code"), (code, named)
        assert code != "refused" or lead_says.BY_VERB["quiet", "refused"] in words  # never the keep's words


def _quiet_end(t: Path, form: str) -> dict:
    t.mkdir()
    e = _env(t)
    _request(e)
    _say(t, f"OUTCOME: ALREADY ANSWERED {ROW} msg-sent-1" if form == "quiet" else f"OUTCOME: NOTHING ASKED {ROW}")
    return e


def _smd_tasks(e: dict) -> list[Path]:
    return list((Path(e["HOME"]) / "inbox").glob(f"pending-*-{ROW}-person.md"))


def _age_pending(e: dict) -> None:
    (pending,) = (Path(e["HOME"]) / "state" / "monitor").glob("lead-*/pending")
    os.utime(pending, (pending.stat().st_atime - 3700, pending.stat().st_mtime - 3700))


def test_a_seat_with_no_mailbox_waits_then_hands_the_quiet_ending_to_smd_once_and_starts_no_lead(
    tmp_path: Path,
) -> None:
    """no_mailbox is a broker that started without its mailbox, which a respawn mends: it waits (no lead paid, no
    page, no task) and goes to SMD only past the hour a wait is paged at. FALSIFIER (2026-12-23 review): hand it to SMD
    on its first tick, and a respawn's few minutes become a person's task; never hand it, and it waits forever."""
    for form in ("quiet", "nothing"):
        t = tmp_path / form
        e = _quiet_end(t, form)
        _answers(t, "quiet", "no_mailbox", "no_mailbox", "no_mailbox", "no_mailbox")
        _tick(e)
        _tick(e)
        _tick(e)
        assert _smd_tasks(e) == [] and _closed(e) == [] and _lines(t / "pages") == [], form
        _age_pending(e)
        _tick(e)
        _tick(e)
        assert len(_smd_tasks(e)) == 1 and len(_lines(t / "agents")) == 1, form
        assert any("person:no_mailbox" in x for x in _closed(e)) and len(_lines(t / "pages")) == 1, form


def test_a_mailbox_back_after_a_respawn_closes_the_quiet_ending_and_a_row_taken_back_meanwhile_is_elsewhere(
    tmp_path: Path,
) -> None:
    """FALSIFIER: skip ``gone`` on no_mailbox and a row a person took back waits the hour for nothing."""
    t = tmp_path / "back"
    e = _quiet_end(t, "quiet")
    _answers(t, "quiet", "no_mailbox", "no_mailbox", "ok")
    _tick(e)
    _tick(e)
    _tick(e)
    assert _closed(e) == [] and _smd_tasks(e) == []
    _tick(e)
    assert any("closed:already_answered" in x for x in _closed(e)) and _smd_tasks(e) == []
    t = tmp_path / "taken"
    e = _quiet_end(t, "quiet")
    _answers(t, "quiet", "no_mailbox", "no_mailbox")
    _answers(t, "refresh", "0", "row_not_the_workspaces")
    _tick(e)
    _tick(e)
    assert _closed(e) == []
    _tick(e)
    assert any("closed:elsewhere" in x for x in _closed(e)) and _smd_tasks(e) == []


def test_a_quiet_ending_the_seat_could_not_read_waits_then_closes_when_it_answers(tmp_path: Path) -> None:
    """FALSIFIER: resume on mailbox_unread and the lead is woken to end with no OUTCOME, paid each tick; map every
    code to a wait and a refusal the lead must act on is lost (not_answered still resumes)."""
    t = tmp_path / "unread"
    e = _quiet_end(t, "quiet")
    _answers(t, "quiet", "mailbox_unread", "mailbox_unread", "ok")
    _tick(e)
    _tick(e)
    _tick(e)
    assert _closed(e) == [] and len(_lines(t / "agents")) == 1 and _smd_tasks(e) == []
    _tick(e)
    assert any("closed:already_answered" in x for x in _closed(e)) and len(_lines(t / "agents")) == 1
    t = tmp_path / "control"
    e = _quiet_end(t, "quiet")
    _answers(t, "quiet", "not_answered", "not_answered")
    _tick(e)
    _tick(e)
    _tick(e)
    assert len(_lines(t / "agents")) > 1  # a refusal the lead acts on resumes it


def test_a_row_taken_back_while_its_quiet_ending_waits_is_closed_as_elsewhere(tmp_path: Path) -> None:
    """FALSIFIER (review 4, first finding): return on the wait before reading the row and a row a person took back
    answers mailbox_unread every tick and is never closed."""
    t = tmp_path / "taken"
    e = _quiet_end(t, "quiet")
    _answers(t, "quiet", "mailbox_unread", "mailbox_unread")
    _answers(t, "refresh", "0", "row_not_the_workspaces")
    _tick(e)
    _tick(e)
    assert _closed(e) == []
    _tick(e)
    assert any("closed:elsewhere" in x for x in _closed(e)) and len(_lines(t / "agents")) == 1


def test_a_recipe_that_ended_failed_resumes_the_lead_with_the_words_for_its_why_json(tmp_path: Path) -> None:
    """FALSIFIER (review 3, third finding): give the why.json line at the recipe's start and a start failure, which
    writes none, sends the lead to a file that is not there; give it nowhere and a run that wrote one is not read."""
    from workrunner_adapters import lead_says

    words = lead_says.FAILED_BY_VERB["recipe-run"]
    for ending, told in (("failed:stalled", True), ("done /invented/Chron.docx", False)):
        t = tmp_path / ending.split()[0].replace(":", "-")
        t.mkdir()
        env = _env(t)
        _request(env)
        _say(t, "The chronology recipe is running.")
        rh = Path(env["HOME"]) / "workrunner" / ROW
        (rh / "recipe" / "recipe-1").mkdir(parents=True)
        (rh / "recipe" / "recipe-1" / "unit").write_text("person")
        (rh / "recipe" / "recipe-1" / "ending").write_text(ending)
        _tick(env)
        _tick(env)
        resumed = _lines(t / "agents")[1]
        assert f"{ROW} person {ending}" in resumed and (words in resumed) == told, (ending, resumed)


# -- a lead that keeps ending unchanged: code stops resuming it ----------------------------------------------------


def _person(env: dict) -> list[str]:
    return [x for f in sorted((Path(env["HOME"]) / "inbox").glob("pending-*-person.md")) for x in _lines(f)]


def test_a_lead_that_ends_unchanged_with_no_outcome_twice_is_a_persons(tmp_path: Path) -> None:
    """FALSIFIER: resume a no-OUTCOME end whatever changed and the lead is paid every five minutes for nothing."""
    env = _env(tmp_path)
    _request(env)
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 2  # started, resumed once, then SMD's: never resumed again
    assert "Ending: lead_no_outcome_unchanged" in _person(env)
    assert any("person:lead_no_outcome_unchanged" in x for x in _closed(env))
    assert any("lead_no_outcome_unchanged" in p for p in _lines(tmp_path / "pages"))


def _hold(env: dict) -> None:
    from workrunner_adapters import side_run

    pid = os.getpid()  # alive for the whole test, as a running prepare or recipe is
    (Path(env["HOME"]) / "workrunner" / ROW / side_run.CLAIM).write_text(
        f"{pid}|{side_run.started_at(pid)}|prepare|r1\n"
    )


def test_a_lead_waiting_on_its_side_run_is_resumed_however_unchanged(tmp_path: Path) -> None:
    """FALSIFIER: count a row a prepare holds as unchanged and the lead waiting on it is handed to SMD."""
    env = _env(tmp_path)
    _request(env)
    _hold(env)
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 4 and not _person(env)


def test_a_lead_whose_read_waits_out_its_retry_window_is_resumed_however_unchanged(tmp_path: Path) -> None:
    """FALSIFIER: ignore verify_wait's mark and a lead whose independent read is retried is handed to SMD."""
    from workrunner_adapters import verify_wait

    env = _env(tmp_path)
    _request(env)
    (Path(env["HOME"]) / "workrunner" / ROW / verify_wait.MARK).touch()
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 4 and not _person(env)


def test_a_read_window_that_has_closed_no_longer_holds_the_rule_off(tmp_path: Path) -> None:
    """FALSIFIER: count any mark as a wait, however old, and the lead is resumed unchanged forever."""
    from workrunner_adapters import verify_wait

    env = _env(tmp_path)
    _request(env)
    mark = Path(env["HOME"]) / "workrunner" / ROW / verify_wait.MARK
    mark.touch()
    old = time.time() - verify_wait.WAIT_S - 60
    os.utime(mark, (old, old))
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 2 and "Ending: lead_no_outcome_unchanged" in _person(env)


def test_runs_that_crash_are_never_counted_unchanged(tmp_path: Path) -> None:
    """An outage: every run dies with no final message and changes nothing; each is resumed, never SMD's.
    FALSIFIER: drop ``finished`` from ``no_change`` and the second crash closes the row to SMD."""
    env = _env(tmp_path)
    _request(env)
    (tmp_path / "die").write_text("")
    for _ in range(4):
        _tick(env)
    assert len(_lines(tmp_path / "agents")) == 4 and not _person(env) and _closed(env) == []


def test_a_cut_run_between_two_unchanged_ends_is_not_one_of_them(tmp_path: Path) -> None:
    """A normal end, a crash, a normal end: the crash neither counts nor resets, so the second normal end is the
    repeat. FALSIFIER: count the crash and SMD gets the row one run early."""
    env = _env(tmp_path)
    _request(env)
    _tick(env)
    (tmp_path / "die").write_text("")
    _tick(env)
    (tmp_path / "die").unlink()
    _tick(env)
    _tick(env)
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 3 and "Ending: lead_no_outcome_unchanged" in _person(env)


def test_the_unchanged_ending_names_the_staged_documents(tmp_path: Path) -> None:
    """Code stops resuming and the SMD task names what is staged. FALSIFIER: leave the staged list out of ``to_smd``
    and SMD must hunt for the documents."""
    env = _env(tmp_path)
    _request(env)
    home = Path(env["HOME"]) / "workrunner" / ROW
    (home / "staged" / "filed").mkdir(parents=True)
    (home / "staged" / "filed" / "Invented Draft.txt").write_text("x")
    for _ in range(4):
        _tick(env)
    person = _person(env)
    assert "Ending: lead_no_outcome_unchanged" in person and "Staged documents: Invented Draft.txt" in person
    assert len(_lines(tmp_path / "agents")) == 2


def test_runs_cut_off_by_their_budget_are_never_counted_unchanged(tmp_path: Path) -> None:
    """A run that returned an error result (an API error, or cut by its budget) is not a normal end. FALSIFIER: drop
    the ``is_error`` or the ``subtype`` test from ``finished`` and the second cut run closes the row to SMD."""
    for how in ("error", "error_max_budget_usd"):  # an API error's result; a run its budget cut off
        env = _env(tmp_path / how)
        _request(env)
        (tmp_path / how / "cut").write_text(how)
        for _ in range(4):
            _tick(env)
        assert len(_lines(tmp_path / how / "agents")) == 4 and not _person(env), how


def test_the_eight_components_agents_reach_the_seat_through_their_one_tool_only() -> None:
    """By operator/eight/settings.json. FALSIFIER: drop the deny of eight.save, or of the
    adapters, and an agent can save and reply by itself beside the one finish."""
    from fnmatch import fnmatchcase

    lead = json.loads((BIN.parent / "finisher" / "lead-settings.json").read_text())
    got = json.loads((BIN.parents[1] / "eight" / "settings.json").read_text())
    assert [got[k] for k in ("disableAllHooks", "claudeMdExcludes")] == [
        lead[k] for k in ("disableAllHooks", "claudeMdExcludes")
    ]
    deny = [r[5:-1] for r in got["permissions"]["deny"] if r.startswith("Bash(")]
    allow = [r[5:-1] for r in got["permissions"]["allow"] if r.startswith("Bash(")]
    assert len(allow) == 2 and all(a.endswith("python -m eight.tool *") for a in allow)
    py = "cd /home/ops/dev/ss-console/operator && runners/jobs/.venv/bin/python"
    for verb in ("thread", "library", "ready"):
        assert not any(fnmatchcase(f"{py} -m eight.tool {verb} {ROW}", d) for d in deny)
    for words in (
        *(
            f"-m eight.{m} {ROW}"
            for m in ("coordinator", "supervisor", "finish", "save", "reply", "record", "plumbing.take")
        ),
        f"-m workrunner_adapters.row_tools thread {ROW}",
        "-c 'from eight import finish'",
        "-c 'from eight.plumbing import seat'",
        "-m jobs.seat",
        "eight/save.py",
    ):
        assert any(fnmatchcase(f"{py} {words}", d) for d in deny), words
    assert any(fnmatchcase("fly ssh console -a hermes-x", d) for d in deny)


REAL_FLOCK = f"""#!{sys.executable}
import fcntl, sys
try:
    fcntl.flock(int(sys.argv[2]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
"""


def _switched(t: Path, value: object, taken: bool = False, held: bool = False, **others: object) -> tuple[bool, ...]:
    """One tick with this seat's monitor.eight at ``value`` (None: absent) and other firms' at ``others``: whether the
    eight components' Supervisor ran, a lead started, and the checkout was refreshed. ``taken``: the request is one
    the standalone route took; ``held``: its ready-made run is still going."""
    t.mkdir()
    env = _env(t)
    _exe(t / "bin" / "flock", REAL_FLOCK)
    firms = {"hermes-x": value} | {f"hermes-{k}": v for k, v in others.items()}
    base = {"lead": True, "model": "model-x"}
    ws = {
        app: {"seat_app": app, "monitor": base | ({} if v is None else {"eight": v})}
        for app, v in reversed(firms.items())  # another firm's stands first
    }
    (t / "repo" / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps({"workspaces": ws}))
    _request(env)
    home = Path(env["HOME"])
    if taken:
        mark = home / "state" / "monitor" / "eight" / ROW / "route"
        mark.parent.mkdir(parents=True)
        mark.write_text("standalone\n")
    ready = home / "workrunner" / ROW / "ready" / "lock"
    ready.parent.mkdir()
    with ready.open("w") as lock:
        if held:
            fcntl.flock(lock, fcntl.LOCK_EX)
        _tick(env)
    ran = any(line.startswith("eight.supervisor --model model-x") for line in _lines(t / "py"))
    return ran, bool(_lines(t / "agents")), bool(_lines(t / "refreshed"))


def test_the_supervisor_runs_only_where_this_seats_own_switch_names_a_route_of_the_eight(tmp_path: Path) -> None:
    """FALSIFIER: read any word as on, or any firm's switch as this one's."""
    supervisor, lead = (True, False, True), (False, True, True)
    for n, value in enumerate((True, "standalone")):
        assert _switched(tmp_path / f"on{n}", value) == supervisor, value
    for n, value in enumerate((None, False, "Standalone")):
        assert _switched(tmp_path / f"off{n}", value) == lead, value
    assert _switched(tmp_path / "other", None, y="standalone") == lead


def test_a_request_ends_on_the_route_it_was_taken_on_and_no_lead_starts_on_it(tmp_path: Path) -> None:
    """FALSIFIER: go by the switch alone: a lead starts on a request the standalone route may have saved already, and
    saves and replies again."""
    for n, value in enumerate((None, False, True)):
        assert _switched(tmp_path / f"taken{n}", value, taken=True) == (True, False, True), value


def test_nothing_is_refreshed_and_no_lead_starts_while_a_ready_made_run_goes_on(tmp_path: Path) -> None:
    """FALSIFIER: look at the requests' own locks alone, and the checkout changes beneath the run."""
    assert _switched(tmp_path / "on", "standalone", taken=True, held=True) == (True, False, False)
    assert _switched(tmp_path / "off", None, held=True) == (False, False, False)
