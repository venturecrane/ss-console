"""The miss collector (``bin/miss-collect.py``, ``bin/lib/miss_*.py``): the
signature and its closed sub-codes, a fix found on a seat by git, misses from
ledger rows, one code-rendered report per signature, closing by code, and the
``--history`` proof with its two self-checks.

Every value is invented. No test reads a seat, a workspace or a model; the git
questions run against a throwaway repository built here."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from bin.lib import miss_channel as ch
from bin.lib import miss_derive as md
from bin.lib import miss_fixes as mf
from bin.lib import miss_history as mh
from bin.lib import miss_signature as ms

OPERATOR = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
J1, J2, J3 = "01KTJ0BX0000000000000000A1", "01KTJ0BX0000000000000000B2", "01KTJ0BX0000000000000000C3"
SECRET = "Smithfield v. Ornery Holdings"  # an invented stand-in for client text


def _spec():
    spec = importlib.util.spec_from_file_location("miss_collect", OPERATOR / "bin" / "miss-collect.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _row(action: str, minutes: float, **meta) -> dict:
    return {
        "id": f"{action}-{minutes}",
        "ts": (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "action_type": action,
        "metadata": json.dumps(meta),
    }


def _task(task: str, reason: str, *, mode: str = "draft", stage: str = "set-2:audit", t: float = 0, **extra) -> list:
    klass = "discovery_response"
    return [
        _row("DRAFTING_TASK_SUBMITTED", t, task_id=task, document_class=klass, mode=mode, request_ref=f"<{task}@x>"),
        _row("DRAFTING_TASK_PROGRESS", t + 1, task_id=task, stage=stage),
        _row("DRAFTING_TASK_FAILED", t + 2, task_id=task, document_class=klass, reason=reason, **extra),
    ]


def _delivered(task: str, release: str, t: float = 50, **extra) -> list:
    return [
        _row("DRAFTING_TASK_SUBMITTED", t, task_id=task, document_class="discovery_response", mode="draft"),
        _row("DRAFTING_TASK_DELIVERED", t + 1, task_id=task, run={"event": "end", "by": "code", "release": release},
             **extra),
    ]  # fmt: skip


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


#: A replay planted for the tests of the replay path: no kind of work registers one since the
#: drafting response replay went with the seat's drafting run (2026-12-14). The module
#: name is invented; only its argv is built, never run.
PLANTED_REPLAY = {
    "work_kind": "drafting",
    "kind": "discovery_response",
    "module": "jobs.example_replay",
    "stages": ["find", "scope"],
}


def _with_replay() -> ms.Registry:
    r = ms.load()
    r.replays = [*r.replays, PLANTED_REPLAY]
    return r


def _miss(**kw) -> ms.Miss:
    return ms.Miss(**{"work_kind": "drafting", "kind": "discovery_response", "event": "stop", **kw})


# -- a throwaway repository: what a fix commit and a release look like ----------------


def _git(repo: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(repo)}  # fmt: skip
    cmd = ["git", "-C", str(repo), *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True, env=env).stdout  # noqa: S603 - git in a temp repo the test built; args are literals


def _commit(repo: Path, path: str, msg: str) -> str:
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(msg, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture()
def repo(tmp_path: Path) -> dict[str, str]:
    """base -> fix (runner path, names the slug) -> broker (image path)."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    base = _commit(r, "README", "base")
    slug = _miss(stage="find", code="served_none", sub="none_found").slug
    fix = _commit(r, "operator/runners/tasks/tasks/drafting/served_find.py", f"fix find\n\n{ms.FIX_TRAILER} {slug}")
    broker = _commit(r, "operator/workspace_broker/x.py", f"broker fix\n\n{ms.FIX_TRAILER} drafting--x--held--x--y--x")
    return {"path": str(r), "base": base, "fix": fix, "broker": broker, "slug": slug}


def _rel(img: str, bundle: str = "") -> str:
    return f"img:{img[:12]}" + (f"+jobs:202612021500-{bundle[:8]}" if bundle else "")


# -- the signature and its registry --------------------------------------------------


def test_every_registered_sub_names_a_site_that_exists(reg):
    doc = __import__("yaml").safe_load(ms.REGISTRY.read_text(encoding="utf-8"))
    tasks = OPERATOR / "runners" / "tasks" / "tasks"
    for code, entry in doc["sub_codes"].items():
        sites = entry["emitted_by"]
        derived = set(entry.get("derived_by") or {})
        named = set(sites) | derived
        assert named >= set(entry["subs"]) or "all" in sites, code
        assert derived <= set(entry["subs"]) and set(entry.get("means") or {}) <= set(entry["subs"]), code
        for where in sites.values():
            name = where.split(":")[0].split(" ")[0]
            assert list(tasks.rglob(Path(name).name)), f"{code}: {name} is not a file in the runner"


def test_the_slug_is_built_by_code_and_an_unregistered_sub_is_dropped(reg):
    assert reg.sub("audit_unrepaired", "stalled") == "stalled"
    assert reg.sub("audit_unrepaired", "the bar number again") == ""
    assert reg.sub("served_none", "stalled") == ""
    m = _miss(stage="audit", code="audit_unrepaired", sub=reg.sub("audit_unrepaired", "unplaced"))
    assert m.slug == "drafting--discovery_response--stop--audit--audit_unrepaired--unplaced"
    assert _miss().slug == "drafting--discovery_response--stop--x--x--x"
    assert ms.clean("kind", SECRET) == "" and ms.clean("stage", "set 2: audit!") == ""


def test_a_release_id_names_both_commits():
    assert ms.release_parts("img:abcdef123456+jobs:202612021500-0123abcd") == ("abcdef123456", "0123abcd")
    assert ms.release_parts("jobs:202612021500-0123abcd") == (None, "0123abcd")
    assert ms.release_parts("unknown") == (None, None)


def test_the_fix_is_found_on_main_by_its_trailer_and_on_the_seat_by_ancestry(repo):
    git = ms.Git(Path(repo["path"]))
    assert git.fix_commit(repo["slug"]) == repo["fix"]
    assert git.fix_commit("drafting--nothing--stop--x--x--x") is None
    # on the image
    assert ms.contains(git, repo["fix"], _rel(repo["fix"])) is True
    assert ms.contains(git, repo["fix"], _rel(repo["base"])) is False
    # a runner-only fix rides the tasks bundle ahead of the image; a broker fix never does
    assert ms.contains(git, repo["fix"], _rel(repo["base"], repo["broker"])) is True
    assert ms.contains(git, repo["broker"], _rel(repo["base"], repo["broker"])) is False
    # unknown is never read as older or newer
    assert ms.contains(git, repo["fix"], "unknown") is None


# -- misses from rows ------------------------------------------------------------------


def test_a_stop_takes_its_kind_stage_code_and_registered_sub_and_never_its_words(reg):
    rows = [
        *_task(J1, f"audit_unrepaired: findings left in {SECRET}", mode="revise", sub_code="stalled"),
        *_task(J2, "audit_unrepaired: again", t=10, run={"event": "stop", "by": "code", "stage": "audit",
                                                         "code": "audit_unrepaired", "sub": "not_a_sub"}),
        _row("DRAFTING_TASK_HELD", 20, task_id=J2, reason="audit_unrepaired: again"),
    ]  # fmt: skip
    got = md.misses_from_rows(rows, reg)
    assert [m.slug for m in got] == [
        "drafting--discovery_response.revise--stop--audit--audit_unrepaired--stalled",
        "drafting--discovery_response--stop--audit--audit_unrepaired--x",
        "drafting--discovery_response--held--audit--audit_unrepaired--x",
    ]
    assert SECRET not in repr(got)


def test_request_level_endings_and_our_own_hand_filing_are_misses_and_nothing_is_inferred(reg):
    rows = [
        _row("DELIVERY_PROOF_FAILED", 1, work_kind="drafting", code="smd_owed", kind="drafting_refused",
             detail=f"discovery_response for matter 9 refused on our side: prior_filed_by_smd ({SECRET})",
             request_ref="<a@x>"),
        _row("DELIVERY_PROOF_FAILED", 2, work_kind="operator", code="smd_owed", kind="rule_stated", detail="a rule"),
        _row("REQUEST_CARD_ENDED", 3, request_ref="<b@x>", document_class="discovery_set",
             run={"event": "stop", "by": "code", "code": "lane_unproven"}),
        *_task(J1, "served_none: nothing", stage="find", t=4),
        _row("DRAFTING_TASK_REQUEST_ADDED", 8, task_id=J1, result="compose_started"),
        _row("DRAFTING_TASK_DELIVERED", 9, task_id=J3, run={"event": "hand_delivery", "by": "smd", "stage": "deliver"}),
        _row("MATTER_FILE_ADDED", 10, task_id=J2),  # a new file on a matter is never a hand finish
    ]  # fmt: skip
    events = sorted((m.event, m.code, m.task or m.request) for m in md.misses_from_rows(rows, reg))
    assert events == [
        ("added_dropped", "compose_started", J1),
        ("helped", "uncoded", J3),
        ("refused", "prior_filed_by_smd", "<a@x>"),
        ("stop", "lane_unproven", "<b@x>"),
        ("stop", "served_none", J1),
    ]


def test_a_clean_delivery_is_a_pass_and_one_a_person_stepped_into_is_not(reg):
    rows = [*_delivered(J1, "img:abcdef123456"), *_delivered(J2, "img:abcdef123456", t=60),
            _row("DRAFTING_TASK_PROGRESS", 70, task_id=J2, run={"event": "resume", "by": "smd"})]  # fmt: skip
    d = md.Deriver(reg).feed(rows)
    assert [p.task for p in d.passes()] == [J1] and d.latest == "img:abcdef123456"


# -- the report file --------------------------------------------------------------------


def test_a_report_renders_from_tokens_and_any_other_line_makes_it_unreadable(tmp_path):
    rep = mf.Report.of(_miss(stage="find", code="served_none", sub="none_found", task=J1))
    rep.count, rep.tasks, rep.seats = 1, [J1], ["seat-a"]
    name = mf.write(tmp_path, rep, T0)
    assert mf.NAME.match(name) and name.endswith(f"-{rep.slug}.txt")
    back, bad = mf.read_all(tmp_path)
    assert back[rep.slug].tasks == [J1] and bad == []
    (tmp_path / name).write_text((tmp_path / name).read_text() + f"note: {SECRET}\n")
    (tmp_path / "20261202T1500.txt").write_text("FIXES\n- a triage proposal\n")
    back, bad = mf.read_all(tmp_path)
    assert back == {} and bad == [name]
    with pytest.raises(ValueError):
        mf.Report.of(_miss()).__class__(slug="x", sig={}, status="new", release=SECRET).render()


def test_what_is_already_on_smd_ops_is_read_and_what_its_programs_read_says_the_same_names(tmp_path):
    """The report files there say ``lane:``, and ops-triage, which an image brings, takes ``.lane`` from each queue line
    and drops a line without it."""
    rep = mf.Report.of(m := _miss(stage="find", code="served_none", sub="none_found", task=J1))
    said = rep.render().splitlines()
    assert "lane: drafting" in said and not any(line.startswith("work_kind:") for line in said)
    assert mf.parse("\n".join(said) + "\n").sig == rep.sig
    ch._queue(queue := [], "save", "seat-a", m)
    assert (queue[0]["lane"], queue[0]["job"]) == ("drafting", J1)


# -- the hourly channel -------------------------------------------------------------------


def _hour(tmp_path, repo, seats, state=None, queue=None, results=None, now=T0, registry=None):
    state = state if state is not None else ch.State()
    queue = queue if queue is not None else []
    out = ch.run_once(seats, registry or ms.load(), ms.Git(Path(repo["path"])), tmp_path / "fixes", state, queue,
                      results or [], now)  # fmt: skip
    reps, bad = mf.read_all(tmp_path / "fixes")
    assert bad == []
    return out, reps, state, queue


def test_one_report_per_signature_and_a_repeat_read_counts_nothing_twice(tmp_path, repo, reg):
    rows = [*_task(J1, "audit_unrepaired: x", sub_code="stalled"), *_task(J2, "audit_unrepaired: y", t=5,
            sub_code="unplaced"), *_task(J3, f"served_none: {SECRET}", stage="find", t=10)]  # fmt: skip
    seat = ch.Seat(md.misses_from_rows(rows, reg), [], "img:" + repo["base"][:12])
    (tmp_path / "fixes").mkdir()
    (tmp_path / "fixes" / "20261201T0900.txt").write_text("triage's own proposal\n")
    out, reps, state, q = _hour(tmp_path, repo, {"seat-a": seat})
    assert out == {"opened": 3} and len(reps) == 3
    assert {r.status for r in reps.values()} == {"open"}  # every code is registered: known causes
    assert sum(1 for i in q if i["op"] == "save") == 3
    out, reps, _, _ = _hour(tmp_path, repo, {"seat-a": seat}, state=state, queue=q)
    assert out == {} and {r.status for r in reps.values()} == {"open"}
    assert (tmp_path / "fixes" / "20261201T0900.txt").read_text() == "triage's own proposal\n"
    assert not any(SECRET in p.read_text() for p in (tmp_path / "fixes").iterdir())
    assert all(SECRET not in json.dumps(i) for i in q)


def _stall(repo, release: str, task: str = J1, t: float = 0) -> ms.Miss:
    return _miss(stage="find", code="served_none", sub="none_found", task=task, release=release, at=str(t))


def test_a_fix_on_the_seat_asks_one_replay_and_exit_0_on_it_closes(tmp_path, repo):
    old = ch.Seat([_stall(repo, _rel(repo["base"]))], [], _rel(repo["base"]))
    _, reps, state, q = _hour(tmp_path, repo, {"seat-a": old}, registry=_with_replay())
    rep = reps[repo["slug"]]
    assert rep.status == "fix_pending" and rep.fixed_in == repo["fix"]
    assert [i for i in q if i["op"] == "replay"] == []  # the fix is not on the seat yet
    new = ch.Seat([], [], _rel(repo["broker"]))
    _, reps, state, q = _hour(tmp_path, repo, {"seat-a": new}, state=state, queue=[], registry=_with_replay())
    assert [(i["op"], i["job"]) for i in q] == [("replay", J1)]
    assert reps[repo["slug"]].queued == [f"replay:{J1}(waiting-on-workspace)"]
    _, _, state, q2 = _hour(tmp_path, repo, {"seat-a": new}, state=state, queue=[], registry=_with_replay())
    assert q2 == []  # asked once per (task, fix)
    exit2 = [{"job": J1, "exit": 2, "release": _rel(repo["broker"])}]
    out, reps, state, _ = _hour(tmp_path, repo, {"seat-a": new}, registry=_with_replay(), state=state, results=exit2)
    assert "closed" not in out and repo["slug"] in reps  # exit 2 is never clean
    older0 = [{"job": J1, "exit": 0, "release": _rel(repo["base"])}]
    out, _, state, _ = _hour(tmp_path, repo, {"seat-a": new}, registry=_with_replay(), state=state, results=older0)
    assert "closed" not in out  # a pass on a release without the fix proves nothing
    ok = [{"job": J1, "exit": 0, "release": _rel(repo["broker"])}]
    out, reps, _, _ = _hour(tmp_path, repo, {"seat-a": new}, registry=_with_replay(), state=state, results=ok)
    assert out.get("closed") == 1 and reps == {}


def test_the_next_real_request_delivered_clean_on_the_fix_also_closes(tmp_path, repo, reg):
    _, _, state, _ = _hour(tmp_path, repo, {"seat-a": ch.Seat([_stall(repo, _rel(repo["base"]))], [],
                                                             _rel(repo["base"]))})  # fmt: skip
    passes = md.Deriver(reg).feed(_delivered(J2, _rel(repo["broker"]))).passes()
    out, reps, _, _ = _hour(tmp_path, repo, {"seat-a": ch.Seat([], passes, _rel(repo["broker"]))}, state=state)
    assert out.get("closed") == 1 and reps == {}


def test_a_miss_on_a_release_that_holds_the_fix_is_recurred_and_never_closes(tmp_path, repo):
    on_fix = _rel(repo["broker"])
    seat = ch.Seat([_stall(repo, on_fix)], [], on_fix)
    _, reps, state, _ = _hour(tmp_path, repo, {"seat-a": seat})
    rep = reps[repo["slug"]]
    assert rep.status == "recurred" and rep.headline().startswith("- RECURRED ")
    ok = [{"job": J1, "exit": 0, "release": on_fix}]
    out, reps, _, _ = _hour(tmp_path, repo, {"seat-a": seat}, state=state, results=ok)
    assert "closed" not in out and reps[repo["slug"]].status == "recurred"


# -- the --history proof -------------------------------------------------------------------


def _history_inputs(tmp: Path) -> None:
    rows = [
        *_task(J1, "audit_unrepaired: a", sub_code="stalled"),
        *_task(J2, "audit_unrepaired: b", t=10),
        *_task(J3, "audit_unrepaired: c", t=20),
        _row("DELIVERY_PROOF_FAILED", 30, work_kind="drafting", code="smd_owed", kind="drafting_refused",
             detail="discovery_response for matter 123 refused on our side: prior_filed_by_smd (sender)",
             request_ref="<n@x>", document_class="discovery_response"),
    ]  # fmt: skip
    (tmp / "ledger.json").write_text(json.dumps(rows))
    census = [
        {"row_id": "r-1", "job_ids": [J1], "kind": "discovery_response",
         "first_stop": {"stage": "audit", "code": "audit_unrepaired"}},
        {"row_id": "r-2", "job_ids": [J2], "kind": "discovery_response"},
        {"row_id": "r-3", "job_ids": [J3], "kind": "discovery_response"},
        {"row_id": "r-4", "job_ids": [], "request_ref": "<n@x>"},
        {"row_id": "r-5", "job_ids": [], "kind": "discovery_set", "first_stop": "gate/lane_unproven"},
        {"row_id": "r-6", "job_ids": []},
        {"row_id": "r-7", "job_ids": [J3], "kind": "brief"},  # not in the key: out of the proof
    ]  # fmt: skip
    (tmp / "rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in census))
    key = [("r-1", ["c05"]), ("r-2", ["c08"]), ("r-3", ["c09"]), ("r-4", ["c18"]), ("r-5", ["c11"]),
           ("r-6", ["c10"])]  # fmt: skip
    (tmp / "key.jsonl").write_text("".join(json.dumps({"row": r, "causes": c}) + "\n" for r, c in key))


def _run_history(tmp: Path, capsys, *extra: str) -> tuple[int, str]:
    rc = _spec().main(["--history", "--ledger", str(tmp / "ledger.json"), "--census", str(tmp / "rows.jsonl"),
                       "--key", str(tmp / "key.jsonl"), *extra])  # fmt: skip
    return rc, capsys.readouterr().out


def test_history_keeps_apart_what_the_signature_separates_and_names_what_needs_a_sub(tmp_path, capsys):
    _history_inputs(tmp_path)
    rc, out = _run_history(tmp_path, capsys)
    assert "REQUESTS read=6 sorted=6 dropped=0" in out
    assert "CAUSE c05 hand=1 own=1 SEPARATED" in out  # its stop carries a sub
    assert "CAUSE c08 hand=1 own=0 SHARED with c09" in out  # one code, no sub: two causes look alike
    assert "SPLIT drafting--discovery_response--stop--audit--audit_unrepaired--x causes=c08,c09" in out
    assert "emit its registered sub-codes" in out
    assert "DERIVED audit_unrepaired with_sub=1/3 stalled=1" in out
    assert "NEW causes=0 requests=0" in out and "CLASSIFIER mode=off eligible=2 asked=0" in out
    assert "CAUSE c18 hand=1 own=1 SEPARATED" in out and "CAUSE c11 hand=1 own=1 SEPARATED" in out
    assert "CAUSE c10 hand=1 own=0 UNSEEN" in out and "UNRECORDED requests=1" in out
    assert "SELFCHECK planted 3 invented signatures: 3/3 separated PASS" in out
    assert "SELFCHECK one code, two subs: with subs SEPARATED/SEPARATED, without SHARED/SHARED PASS" in out
    assert "SELFCHECK an unlisted code prints NEW PASS" in out
    assert "BAR diagnostic causes separated 3/23" in out
    # r-5 (c11) has no task, only the census's first stop: the seat never has it, so the bar drops it
    assert "BAR live-equivalent causes separated 2/23 DESIGN COMES BACK" in out and rc == 1
    assert SECRET not in out and "sender" not in out


def test_history_knows_the_census_own_stop_codes_the_live_registry_does_not(tmp_path, capsys):
    """r38 P3. FALSIFIER: judge history with the live registry alone and a
    request the census says never became a task prints as a NEW cause."""
    _history_inputs(tmp_path)
    with (tmp_path / "rows.jsonl").open("a") as f:
        f.write(json.dumps({"row_id": "r-8", "job_ids": [], "kind": "discovery_set",
                            "first_stop": "intake/no_task_created"}) + "\n")  # fmt: skip
    with (tmp_path / "key.jsonl").open("a") as f:
        f.write(json.dumps({"row": "r-8", "causes": ["c16"]}) + "\n")
    _rc, out = _run_history(tmp_path, capsys)
    assert "CAUSE c16 hand=1 own=1 SEPARATED" in out
    assert "NEW causes=0 requests=0" in out
    assert not ms.load().known("drafting", "no_task_created")


def test_a_key_row_the_census_lacks_is_dropped_and_fails_the_bar(tmp_path, capsys):
    _history_inputs(tmp_path)
    with (tmp_path / "key.jsonl").open("a") as f:
        f.write(json.dumps({"row": "r-9", "causes": ["c01"]}) + "\n")
    rc, out = _run_history(tmp_path, capsys)
    assert "REQUESTS read=7 sorted=6 dropped=1" in out and "BAR none dropped FAIL" in out and rc == 1


def test_history_says_so_when_its_check_cannot_fail(tmp_path, capsys, monkeypatch):
    _history_inputs(tmp_path)
    monkeypatch.setattr(mh, "judge", lambda reqs, sigs: ([mh.Verdict(c, 1, 1, "SEPARATED", []) for c in
                                                          mh.CENSUS_CAUSES + ("p1", "p2", "p3", "p4", "p5")], {}))  # fmt: skip
    monkeypatch.setattr(mh, "report", lambda *a: ([], True))
    rc, out = _run_history(tmp_path, capsys)
    assert rc == 3 and "SHARED/SHARED" not in out and "FAIL" in out


def test_history_reads_a_sqlite_ledger_read_only(tmp_path):
    db = tmp_path / "audit.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE audit_log (id TEXT, ts TEXT, action_type TEXT, actor TEXT, matter_ref TEXT, metadata TEXT)"
    )
    for r in _task(J1, "served_none: x", stage="find"):
        con.execute("INSERT INTO audit_log VALUES (?,?,?,?,?,?)", (r["id"], r["ts"], r["action_type"], "a", "m",
                                                                       r["metadata"]))  # fmt: skip
    con.commit()
    con.close()
    assert [r["action_type"] for r in mh.read_ledger(db)][-1] == "DRAFTING_TASK_FAILED"


def test_replay_argv_names_the_registered_replay_or_the_gap(tmp_path, capsys):
    import yaml

    case = tmp_path / "case"
    (case / "job").mkdir(parents=True)
    doc = yaml.safe_load(ms.REGISTRY.read_text(encoding="utf-8"))
    doc["replays"] = [PLANTED_REPLAY]
    registry = tmp_path / "miss-signatures.yaml"
    registry.write_text(yaml.safe_dump(doc), encoding="utf-8")
    (case / "miss.json").write_text(json.dumps({"lane": "drafting", "kind": "discovery_response", "stage": "find",
                                                "code": "served_none", "job": J1}))  # fmt: skip
    assert _spec().main(["--registry", str(registry), "--replay-argv", str(case)]) == 0
    assert json.loads(capsys.readouterr().out) == ["-m", "jobs.example_replay", str(case / "job"),
                                                   "--stage", "find"]  # fmt: skip
    (case / "miss.json").write_text(
        json.dumps({"work_kind": "drafting", "kind": "discovery_response", "stage": "compose"})
    )
    assert _spec().main(["--registry", str(registry), "--replay-argv", str(case)]) == 4
    assert capsys.readouterr().out.startswith("REPLAY_GAP drafting--discovery_response--x--compose")


def test_a_task_whose_submission_aged_out_of_the_window_is_never_counted_again(tmp_path, repo, reg):
    # review r30 M1: hour 1 sees the whole task; hour 2's 7-day window has lost its SUBMITTED and
    # PROGRESS rows, so the deriver reads a worse kind and stage. The cache signs it the same, once.
    rows = _task(J1, "audit_unsettled: x", stage="draft")
    full = ch.Seat(md.misses_from_rows(rows, reg), [], "img:" + repo["base"][:12])
    edge = ch.Seat(md.misses_from_rows(rows[2:], reg), [], "img:" + repo["base"][:12])
    assert full.misses[0].slug != edge.misses[0].slug  # what the window alone does
    out, reps, state, q = _hour(tmp_path, repo, {"seat-a": full})
    assert out == {"opened": 1}
    out, reps, state, _ = _hour(tmp_path, repo, {"seat-a": edge}, state=state, queue=q, now=T0 + timedelta(hours=1))
    assert out == {} and len(reps) == 1
    path = tmp_path / "seen.json"
    state.save(path)
    kept = ch.State.load(path).tasks[J1]
    assert (
        kept[f"stage:stop|{full.misses[0].code}"] == full.misses[0].stage != "" and kept["kind"] == full.misses[0].kind
    )
    state.prune(T0 + timedelta(days=31))
    assert state.tasks == {}


@pytest.mark.parametrize("said", ["job_stopped", "task_stopped"])
def test_a_miss_the_release_before_counted_is_not_counted_again(tmp_path, repo, said):
    """What that release left on smd-ops: its cache, and its report, whose name and fix trailers say the word before.
    MUTATION: key either by today's word, and one stop opens a second report, counted anew."""
    (found,) = md.misses_from_rows(_task(J1, f"{said}: x"), ms.load())
    assert found.code == "task_stopped"
    assert ch.miss_key(found) == f"{J1}|{found.event}|job_stopped"
    release = _rel(repo["base"])
    out, reps, state, _ = _hour(tmp_path, repo, {"seat-a": ch.Seat([found], [], release)})
    ((slug, report),) = reps.items()
    assert out == {"opened": 1} and "--job_stopped--" in slug and report.sig["code"] == "task_stopped"
    text = report.render()
    assert "\ncode: job_stopped\n" in text and mf.parse(text).sig == report.sig and report.status == "open"
    kept = json.dumps({"seen": sorted(state.seen), "jobs": state.tasks})
    assert "job_stopped" in kept and "task_stopped" not in kept
    out, reps, _, _ = _hour(tmp_path, repo, {"seat-a": ch.Seat([found], [], release)}, state=state)
    assert out == {} and len(reps) == 1


def test_a_report_that_cannot_be_written_never_stops_the_hour(tmp_path, repo, monkeypatch):
    def refuse(*_a, **_k):
        raise OSError("name too long")

    monkeypatch.setattr(mf, "write", refuse)
    out, _reps, state, _ = _hour(tmp_path, repo, {"seat-a": ch.Seat([_stall(repo, _rel(repo["base"]))], [], "x")})
    assert out.get("unwritable") == 1 and state.seen
