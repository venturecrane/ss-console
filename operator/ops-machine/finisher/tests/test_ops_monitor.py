"""bin/ops-monitor: one lead per email conversation, and code that does only what follows the lead's ending. Each
test is one ending of the one path: a request row arrives, its lead starts, ends READY TO FILE, the thread is read,
the result staged and checked, filed once and replied once, and the row closed; or the lead is resumed with what
code found; or one of the two endings that go to a person. The claude, the adapters and the seat are stubs; the
person's hold is the real still_ours. Every value is invented."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"
ROW2 = "01HNNNNNNNNNNNNNNNNNNNNNNN"
CONV = "c0ffee0000000000aaaa"

CLAUDE = """#!/bin/sh
echo "$@" >> {t}/agents
pwd -P > {t}/cwd
sid=""; prev=""
for a in "$@"; do [ "$prev" = --session-id ] && sid="$a"; prev="$a"; done
[ -z "$sid" ] || {{ mkdir -p "$HOME/.claude/projects/p"; : > "$HOME/.claude/projects/p/$sid.jsonl"; }}
if [ -e {t}/die ]; then  # killed mid-run: no JSON, only what the transcript recorded (1M tokens in: $4)
  for f in "$HOME"/.claude/projects/p/*.jsonl; do
    echo '{{"timestamp": "'"$(date -u +%Y-%m-%dT%H:%M:%S.500Z)"'", "message": {{"id": "m1", "model": "claude-opus-5-5", "usage": {{"input_tokens": 1000000, "output_tokens": 0}}}}}}' >> "$f"
  done
  exit 1
fi
{py} -c 'import json,sys; print(json.dumps({{"total_cost_usd": float(open(sys.argv[1]).read()), "result": open(sys.argv[2]).read()}}))' {t}/cost {t}/say
"""
PY = """#!/bin/sh
case "$2" in *still_ours|*lead_spend) PYTHONPATH={root}:{root}/runners/jobs exec {py} "$@" ;; esac
echo "$2 $3 $4${{5:+ $5}}" >> {t}/py
ans() {{ if [ -s "{t}/$1" ]; then head -n 1 "{t}/$1"; sed -i.b 1d "{t}/$1"; else echo "$2"; fi; }}
case "$2" in
  *row_tools) echo "NEW $4 $(ans new 0)" ;;
  *handover_from_worker) echo "STAGED $3 $(ans stage staged_for_check)" ;;
  *seat_job) echo "WORKRUNNER_END $3 $(ans finish delivered)" ;;
  *lead_seat) echo "QUIET $4 $(ans quiet ok)" ;;
  *handover_job) echo "REFRESHED $4 $(ans refresh 0)" ;;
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
    # From the repo, as the hand sessions run: its CLAUDE.md and notes load, and resume finds the session there.
    assert (tmp_path / "cwd").read_text().strip() == str(Path(env["OPS_REPO"]).resolve())
    _tick(env)
    calls = [c.split()[0] for c in _lines(tmp_path / "py")]
    assert calls == [
        "workrunner_adapters.row_tools",
        "workrunner_adapters.handover_from_worker",
        "workrunner_adapters.row_tools",
        "workrunner_adapters.seat_job",
    ]
    assert any(f"MONITOR {ROW} filed" in x for x in _closed(env))
    assert list((Path(env["HOME"]) / "inbox").glob("closed-monitor-*")) and len(_lines(tmp_path / "agents")) == 1
    _tick(env)
    assert len(_lines(tmp_path / "py")) == 4 and _lines(tmp_path / "pages") == []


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


def test_a_finish_code_resumes_the_lead(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "finish", "deliver_invented_refusal")
    _tick(env)
    _tick(env)
    assert "deliver_invented_refusal" in _lines(tmp_path / "agents")[1] and _closed(env) == []


def test_a_new_firm_email_resumes_the_lead_and_nothing_is_staged(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _answers(tmp_path, "new", "1")
    _tick(env)
    _tick(env)
    assert "new email from the firm" in _lines(tmp_path / "agents")[1]
    assert [c.split()[0] for c in _lines(tmp_path / "py")] == ["workrunner_adapters.row_tools"]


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
    assert _lines(tmp_path / "py") == [f"workrunner_adapters.lead_seat quiet {ROW} msg-sent-1"]
    assert any("closed:already_answered" in x for x in _closed(env))


def test_a_hold_mid_run_stops_staging_and_the_finish(tmp_path: Path) -> None:
    env = _env(tmp_path)
    _request(env)
    _say(tmp_path, "OUTCOME: READY TO FILE")
    _tick(env)
    hand = Path(env["HOME"]) / "inbox" / "task-20261215T010000-4242.md"
    hand.write_text(f"Take row {ROW} by hand.\n")
    _tick(env)
    assert _lines(tmp_path / "py") == [] and len(_lines(tmp_path / "agents")) == 1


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


def test_an_earlier_monitors_row_waits_for_its_running_worker_then_gets_a_lead(tmp_path: Path) -> None:
    """The go-live window: a task the earlier monitor claimed is picked up as it is."""
    env = _env(tmp_path)
    _request(env)
    inbox = Path(env["HOME"]) / "inbox"
    (inbox / f"monitor-20261215T000000-{ROW}.md").rename(inbox / f"task-monitor-20261215T000000-{ROW}.md")
    st = Path(env["HOME"]) / "state" / "monitor"
    st.mkdir(parents=True)
    worker = subprocess.Popen(  # noqa: S603 - a stand-in process whose command line names the task
        ["/bin/sh", "-c", "sleep 30; true", f"task-monitor-20261215T000000-{ROW}.md"]
    )
    try:
        (st / f"worker-{ROW}.pid").write_text(f"{worker.pid}\n")
        _tick(env)
        assert _lines(tmp_path / "agents") == []
    finally:
        worker.kill()
        worker.wait()
    _tick(env)
    assert len(_lines(tmp_path / "agents")) == 1


def test_the_earlier_monitors_switch_alone_starts_nothing(tmp_path: Path) -> None:
    env = _env(tmp_path, monitor={"enabled": True, "model": "model-x"})
    _request(env)
    _tick(env)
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
