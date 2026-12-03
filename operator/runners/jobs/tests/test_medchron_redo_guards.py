"""What keeps a redo of a delivered chronology from filing the wrong thing
(2026-12-02, two reviews of the redo). Each test is a fault the reviews found:

* a firm update delivered while the redo ran, read again just before filing
  and before the delivery is recorded (``redo_live``, ``upload``, the lane);
* the base is the chronology as it sits in the matter, fetched and proven to
  be the bytes filed (``redo_form.filed_base``);
* the saved work is the delivered job's own (``redo_form.check_saved_work``),
  and a hand-filed chronology is redone only from work holding what it cites;
* the redo's progress and counts never read the delivered job's side copy;
* a delivered job holding any recorded decision is refused before anything is
  queued, and every file a decision command writes is named
  (``redo_seed.DECISIONS``, ``NOT_CARRIED``);
* the staged copy of the firm's records goes on every exit.

Synthetic values throughout."""

from __future__ import annotations

import fnmatch
import inspect
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jobs.hand_delivery import Refused
from jobs.medchron import dag, redo_form, redo_live, redo_reuse, redo_seed
from jobs.medchron import (
    allowance,
    audit_decide,
    coverage_decide,
    deliver_by_smd,
    identity_decide,
    redo_doc,
    update_decide,
    update_decide_review,
    update_retire,
)
from jobs.medchron.lane import MedchronLane
from test_medchron_redo import (  # noqa: F401 - ``filed`` is a fixture
    FILED,
    OLD,
    PAGE_MAP,
    SEAT,
    TOKEN,
    _base,
    _delivered_work,
    _fake_convert,
    _redo_d,
    _seeded,
    filed,
)

NEWER = "01M8TBR8000000000000000009"


# -- S1: a newer delivery, read live just before filing ------------------------------


def test_the_child_asks_and_the_lane_answers_with_a_read_made_after_the_ask(tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    jd = jobs / "J2"
    jd.mkdir(parents=True)
    reads: list[str] = []

    def read(job_id: str) -> str:
        reads.append(job_id)
        return NEWER

    # The child's wait is where the lane's poll runs: it answers the ask now.
    got = redo_live.ask(jd, clock=iter(range(100)).__next__, sleep=lambda _s: redo_live.answer(jobs, read))
    assert got == NEWER and reads == ["J2"]
    assert not (jd / redo_live.ASK).exists() and not (jd / redo_live.ANSWER).exists()
    assert (
        redo_live.ask(jd, clock=iter(range(100)).__next__, sleep=lambda _s: redo_live.answer(jobs, lambda _j: "none"))
        == "none"
    )
    # No answer in time, or an empty one, is "unknown": never "none newer".
    assert redo_live.ask(jd, wait=3, clock=iter(range(100)).__next__, sleep=lambda _s: None) == "unknown"
    assert (
        redo_live.ask(jd, clock=iter(range(100)).__next__, sleep=lambda _s: redo_live.answer(jobs, lambda _j: ""))
        == "unknown"
    )
    # A stale answer from an earlier ask is not this ask's.
    (jd / redo_live.ANSWER).write_text(json.dumps({"nonce": "old", "newer": "none"}))
    assert redo_live.ask(jd, wait=3, clock=iter(range(100)).__next__, sleep=lambda _s: None) == "unknown"


def _upload_sr(tmp_path: Path, redo_of: str | None) -> Any:
    jd = tmp_path / "job"
    jd.mkdir(exist_ok=True)
    job = SimpleNamespace(redo_of=redo_of, path=jd / "job.yaml", matter_id="m-1", redo_newer="none")
    return SimpleNamespace(
        job=job, slug_dir=tmp_path, unit=SimpleNamespace(unit="alpha"), seat=None, log=lambda _m: None
    )


def test_upload_files_a_redo_only_when_no_newer_chronology_is_read_just_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jobs import filing
    from jobs.stages import upload

    filed_calls: list[str] = []
    monkeypatch.setattr(filing, "file_into_new_folder", lambda *a, **k: filed_calls.append("filed") or 0)
    sr = _upload_sr(tmp_path, OLD)
    # The run started with "none" (sr.job.redo_newer); the firm's update landed since.
    assert upload.run(sr, ask_newer=lambda _jd: NEWER) == upload.EXIT_REDO_NOT_NEWEST
    assert upload.run(sr, ask_newer=lambda _jd: "unknown") == upload.EXIT_REDO_NOT_NEWEST
    assert filed_calls == []
    assert upload.run(sr, ask_newer=lambda _jd: "none") == 0 and filed_calls == ["filed"]
    asked: list[Path] = []
    assert upload.run(_upload_sr(tmp_path, None), ask_newer=lambda jd: asked.append(jd) or NEWER) == 0
    assert asked == []  # an ordinary chronology is never asked
    outcome, reason = dag.BY_NAME["upload"].exit_map[upload.EXIT_REDO_NOT_NEWEST]
    assert outcome == dag.HELD and reason.startswith("redo_refused:not_newest: ") and "nothing was filed" in reason


def test_the_lane_records_a_redo_delivered_only_while_it_is_still_the_newest() -> None:
    from jobs.proof import watch

    d = MedchronLane.__new__(MedchronLane)
    for newer, want in (("none", "delivered"), (NEWER, "held"), ("unknown", "unconfirmed")):
        d._redo_newer = lambda _j, n=newer: n  # type: ignore[method-assign]
        fields: dict[str, Any] = {"delivery": {"files": [], "redo": {"of": OLD}}}
        state = d._redo_still_newest("J2", "delivered", fields)
        assert state == want
        if want == "held":
            assert fields["reason"].startswith("redo_refused:not_newest: ")
            assert watch.wake_owed(d, state, fields["reason"]) is False  # held with no wake
    fields = {"delivery": {"files": []}}  # not a redo: never asked
    d._redo_newer = lambda _j: NEWER  # type: ignore[method-assign]
    assert d._redo_still_newest("J1", "delivered", fields) == "delivered" and "reason" not in fields


def test_the_lane_answers_a_running_redos_ask_on_every_poll() -> None:
    src = inspect.getsource(MedchronLane.poll_requests)
    assert "redo_live.answer(self.jobs, self._redo_newer)" in src


# -- S4: the base is the filed chronology, proven ------------------------------------


def test_a_base_edited_in_the_matter_after_filing_is_a_note_and_the_redo_goes_on(
    tmp_path: Path, filed: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-03: the attorney opened and saved the delivered chronology in the
    matter. A redo files a new document and never touches that one, so the
    changed bytes are said in one line and the redo goes on."""
    monkeypatch.setenv("SMD_AUDIT_DB_PATH", str(tmp_path / "no-audit.db"))
    filed["bytes"] = b"the chronology, edited in place by the firm"
    doc, base = redo_form.filed_base(_redo_d(tmp_path), OLD, tmp_path, seat_factory=SEAT)
    assert doc.read_bytes() == filed["bytes"] and base["file_id"]
    assert capsys.readouterr().err.strip() == redo_form.EDITED_NOTE
    assert redo_form.EDITED_NOTE == (
        "note: the delivered chronology was changed in the matter after filing; it stays as it is, "
        "and the redo files a new document beside it"
    )
    filed["bytes"] = FILED
    redo_form.filed_base(_redo_d(tmp_path), OLD, tmp_path, seat_factory=SEAT)
    assert capsys.readouterr().err == ""  # the bytes filed: nothing to say


_AUDIT_TABLE = (
    "CREATE TABLE audit_log (id TEXT PRIMARY KEY, ts TEXT NOT NULL, action_type TEXT NOT NULL, actor TEXT NOT NULL, "
    "actor_role TEXT, skill_name TEXT, matter_ref TEXT, input_digest TEXT, output_digest TEXT, diff_digest TEXT, "
    "trust_ceiling TEXT, metadata TEXT, prev_hash TEXT, row_hash TEXT)"
)


def _audit(db: Path, rows: list[tuple[str, str, dict[str, Any]]]) -> None:
    """A seat audit log holding SMOKEBALL_WRITE rows (actor, body sha, metadata)."""
    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute(_AUDIT_TABLE)
    for n, (actor, sha, meta) in enumerate(rows):
        conn.execute(
            "INSERT INTO audit_log (id, ts, action_type, actor, input_digest, metadata) VALUES (?, ?, ?, ?, ?, ?)",
            (f"r{n}", "2026-12-01T00:00:00.000Z", "SMOKEBALL_WRITE", actor, sha, json.dumps(meta)),
        )
    conn.commit()
    conn.close()


def test_a_base_smd_refiled_itself_says_so_in_the_note(
    tmp_path: Path, filed: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-03: the later version was SMD's own root re-file (a root
    SMOKEBALL_WRITE for the file whose body sha is the current bytes). The note
    says so; any other writer, sha or file leaves the plain note."""
    import hashlib

    filed["bytes"] = b"the chronology, re-filed by SMD"
    now = hashlib.sha256(filed["bytes"]).hexdigest()
    put = {"phase": "result", "method": "PUT", "path": "/matters/m-1/documents/files/doc-9/content", "peer_uid": 0}
    plain = redo_form.EDITED_NOTE
    own = f"{plain}. The change was SMD's own re-file."
    for n, (rows, want) in enumerate(
        [
            ([("captain", now, put)], own),
            ([("operator", now, put)], plain),
            ([("captain", "b" * 64, put)], plain),
            ([("captain", now, {**put, "peer_uid": 1000})], plain),
            ([("captain", now, {**put, "path": "/matters/m-1/documents/files/doc-8/content"})], plain),
            ([("captain", now, {**put, "error": "HTTPError"})], plain),
            ([("captain", now, {**put, "phase": "intent"})], plain),
        ]
    ):
        db = tmp_path / f"audit-{n}.db"
        _audit(db, rows)
        monkeypatch.setenv("SMD_AUDIT_DB_PATH", str(db))
        redo_form.filed_base(_redo_d(tmp_path), OLD, tmp_path, seat_factory=SEAT)
        assert capsys.readouterr().err.strip() == want, n


def test_the_base_must_be_proven_the_matters_copy(tmp_path: Path, filed: dict[str, Any]) -> None:
    def measured(_d: Path, _o: Path) -> Path:
        raise AssertionError("nothing is measured from a base that is not proven")

    filed["bytes"] = FILED
    for missing in ("file_id", "sha256"):
        with pytest.raises(Refused, match=r"^redo_refused:base_unproven: "):
            redo_form.plan(
                _redo_d(tmp_path, _base(**{missing: None})), OLD, by="Sam", source="x", cap=150, convert=measured,
                seat_factory=SEAT,
            )  # fmt: skip
    with pytest.raises(Refused, match=r"^redo_refused:not_delivered: "):
        redo_form.plan(_redo_d(tmp_path, state="held"), OLD, by="S", source="x", cap=1, convert=measured)


def test_a_filed_chronology_that_cannot_be_read_is_unproven(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jobs.drafting.outcome import DraftingFailed
    from jobs.drafting.revise import fetch_filed

    def gone(*_a: Any, **_k: Any) -> None:
        raise DraftingFailed("stage_unfinished: revise-base: no download could be minted")

    monkeypatch.setattr(fetch_filed, "fetch", gone)
    with pytest.raises(Refused, match=r"^redo_refused:base_unproven: "):
        redo_form.filed_base(_redo_d(tmp_path), OLD, tmp_path, seat_factory=SEAT)


# -- S2: the saved work is the delivered job's own ---------------------------------


_N = iter(range(10_000))


def _work(tmp_path: Path, ids: tuple[str, ...] = ("f1",), sha: str = "a" * 64, surname: str = "Example") -> Path:
    w = tmp_path / f"saved-{next(_N)}"
    w.mkdir()
    (w / "units.json").write_text(json.dumps({"alpha": {"surname": surname}}))
    (w / "raw_manifest.jsonl").write_text("".join(json.dumps({"id": i, "ok": True, "sha256": sha}) + "\n" for i in ids))
    return w


def test_saved_work_from_another_matter_client_or_file_set_is_refused(tmp_path: Path) -> None:
    env = {"matter": {"id": "m-1"}}
    redo_form.check_saved_work(_work(tmp_path), ["alpha"], _base(), env)
    cases = (
        (_work(tmp_path), _base(), {"matter": {"id": "m-OTHER"}}),
        (_work(tmp_path, surname="Stranger"), _base(), env),
        (_work(tmp_path, ids=("g-other-1", "g-other-2")), _base(), env),  # another job's pull
        (_work(tmp_path), _base(document_ids=None), env),
    )
    for saved, base, e in cases:
        with pytest.raises(Refused, match=r"^redo_unseeded: "):
            redo_form.check_saved_work(saved, ["alpha"], base, e)
    bare = _work(tmp_path)
    (bare / "raw_manifest.jsonl").unlink()
    with pytest.raises(Refused, match=r"^redo_unseeded: "):
        redo_form.check_saved_work(bare, ["alpha"], _base(), env)


def test_saved_work_holding_files_the_lane_set_aside_is_the_delivered_jobs_own(tmp_path: Path) -> None:
    """2026-12-03: a delivered job's pull held files it set aside (in neither
    covered nor uncovered) and its coverage named a file its pull did not. Its
    own directory, and a copy of it, are its saved work; another job's copy,
    or one on another matter or for other clients, is not."""
    env = {"matter": {"id": "m-1"}}
    recorded = [f"r{n}" for n in range(10)]
    pulled = (*recorded[:9], *(f"aside{n}" for n in range(4)))  # r9 recorded but not pulled
    base = _base(document_ids=recorded)
    redo_form.check_saved_work(_work(tmp_path, ids=pulled), ["alpha"], base, env, own=True)
    redo_form.check_saved_work(_work(tmp_path, ids=pulled), ["alpha"], base, env)  # a --saved-work copy
    for saved, e, own in (
        (_work(tmp_path, ids=("x1", "x2", "r0")), env, False),  # another job's pull
        (_work(tmp_path, ids=pulled), {"matter": {"id": "m-OTHER"}}, True),
        (_work(tmp_path, ids=pulled, surname="Stranger"), env, True),
    ):
        with pytest.raises(Refused, match=r"^redo_unseeded: "):
            redo_form.check_saved_work(saved, ["alpha"], base, e, own=own)


def test_the_plan_treats_the_delivered_jobs_own_directory_as_its_own() -> None:
    src = inspect.getsource(redo_form.plan)
    assert "own = saved.resolve() == saved_work(d, old, None).resolve()" in src
    assert "check_saved_work(saved, units, base, env, own=own)" in src


def test_a_hand_filed_chronology_is_redone_only_from_work_holding_what_it_cites(tmp_path: Path) -> None:
    env = {"matter": {"id": "m-1"}}
    hand = _base(hand_delivered=True, cited_sources={"alpha": {"f1": "a" * 64}})
    redo_form.check_saved_work(_work(tmp_path), ["alpha"], hand, env)
    for saved, base in (
        (_work(tmp_path, sha="b" * 64), hand),  # another copy of the cited file
        (_work(tmp_path), _base(hand_delivered=True, cited_sources=None)),  # nothing recorded to prove against
    ):
        with pytest.raises(Refused, match=r"^redo_refused:hand_delivered: "):
            redo_form.check_saved_work(saved, ["alpha"], base, env)


# -- W2: the redo's own runs only -------------------------------------------------------


def test_progress_and_counts_never_read_the_delivered_jobs_side_copy(tmp_path: Path) -> None:
    from jobs.medchron import core_counts, progress

    jd = tmp_path / "J2"
    own = jd / "data" / "example" / "runs" / "alpha"
    side = jd / "data" / redo_reuse.PRIOR_DIR / "runs" / "alpha"
    for d in (own, side):
        d.mkdir(parents=True)
        (d / "state.json").write_text("{}")
    assert core_counts.own_runs(jd, "state.json") == [own / "state.json"]
    assert "own_runs(job_dir" in inspect.getsource(progress.current)
    assert inspect.getsource(core_counts.derived).count("own_runs(") == 2


# -- a delivered job holding a decision is refused, never carried --------------------


@pytest.mark.parametrize(
    "rel,body",
    [
        ("drops.json", {"manual_drops": {"1": [[2, "duplicate fax page"]]}, "citation_edits": []}),
        ("lien_report.json", {"Clinic": {"balance": 10}}),
        ("runs/alpha/billed_dates_explained.json", [{"date": "2026-01-02"}]),
        ("coverage_decisions.json", "{not json"),  # cannot be read: refused, never assumed empty
    ],
)
def test_a_recorded_decision_stops_the_redo_before_anything_is_staged(tmp_path: Path, rel: str, body: Any) -> None:
    src = _delivered_work(tmp_path)
    (src / rel).write_text(body if isinstance(body, str) else json.dumps(body))
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    with pytest.raises(redo_seed.SeedMissing, match=rf"^redo_refused:decision_present:{re.escape(rel)}: "):
        redo_seed.stage(src, staged, ["alpha"])
    assert not staged.exists()


def test_the_withheld_list_is_carried_and_the_redo_names_the_same_withheld_documents(tmp_path: Path) -> None:
    from jobs.medchron.gates import foreign_identity as FI
    from jobs.stages import limitations

    src = _delivered_work(tmp_path)
    rows = [{"id": "d-1", "name": "Clinic", "ext": ".pdf"}, {"id": "d-2", "name": "Other Person Labs", "ext": ".pdf"},
            {"id": "d-3", "name": "Stranger Visit", "ext": ".pdf"}]  # fmt: skip
    (src / "raw_manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (src / FI.RELEASE_FILE).write_text(json.dumps({
        "release": [], "withhold": ["d-2", "d-3"],
        "decisions": [{"action": "withhold", "ids": ["d-2", "d-3"], "by": "smd", "source": "firm", "at": "2026-01-05"}],
    }))  # fmt: skip
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, staged, ["alpha"])
    redo = tmp_path / "redo" / "data" / "example"
    redo.mkdir(parents=True)
    assert redo_seed.seed(staged, redo, ["alpha"], [])
    assert (redo / FI.RELEASE_FILE).read_bytes() == (src / FI.RELEASE_FILE).read_bytes()
    byid = {r["id"]: r for r in rows}
    before = limitations._withheld_names(src, byid, set())
    assert [n for n, _ in before] == ["Other Person Labs.pdf", "Stranger Visit.pdf"]
    assert limitations._withheld_names(redo, byid, set()) == before
    assert FI.withheld(redo) == FI.withheld(src) == {"d-2", "d-3"}


def test_an_empty_decision_file_is_no_decision_and_is_not_seeded(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    (src / "drops.json").write_text(json.dumps({}))
    (src / "provider_match.json").write_text("")
    (src / "lien_report.json").write_text("[]")
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, staged, ["alpha"])
    seeded = {p.relative_to(staged / "seed").as_posix() for p in (staged / "seed").rglob("*") if p.is_file()}
    assert not seeded & {"drops.json", "provider_match.json", "lien_report.json"}


#: What each root decision command writes into a job (relative to its matter
#: directory; ``<u>`` a unit), and the file names it only reads. Read off each
#: command's code (2026-12-02); the scan below holds this table to the code.
WRITES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "identity_decide": (("identity_release.json",), ("raw_manifest.jsonl",)),
    "coverage_decide": (("coverage_decisions.json",), ("coverage_unexplained.json",)),
    "audit_decide": (("out/<u>/audit-retired-controls.json",), ()),
    "allowance": (("allowance-approval.json",), ("envelope.json",)),
    "deliver_by_smd": ((), ()),
    "update_decide": (
        (
            "runs/<u>/final-chronology.md",
            "runs/<u>/entries_scoped_final.md",
            "out/<u>/audit-results.jsonl",
            "out/<u>/update-review-settled.json",
            "runs/<u>/update/review_repair.json",
        ),
        ("audit-dropped-claims.json", "base.md"),
    ),
    "update_decide_review": (
        (),
        ("base.md", "delivery.json", "final-chronology.md", "state.json", "upload_manifest.json"),
    ),
    "redo_doc": ((), ("final-chronology.md",)),
    "update_retire": (("runs/<u>/update/superseded.json",), ()),
}
COMMANDS: dict[str, Any] = {
    "identity_decide": identity_decide,
    "coverage_decide": coverage_decide,
    "audit_decide": audit_decide,
    "allowance": allowance,
    "deliver_by_smd": deliver_by_smd,
    "update_decide": update_decide,
    "update_decide_review": update_decide_review,
    "redo_doc": redo_doc,
    "update_retire": update_retire,
}
EXPLAIN_DATE = "runs/<u>/billed_dates_explained.json"
_NAME = re.compile(r"""["']([A-Za-z0-9_./-]+\.(?:json|jsonl|md))["']""")


def _covered(rel: str) -> bool:
    path = rel.replace("<u>", "alpha")
    if redo_seed.decision(Path(path)) is not None:
        return True
    return any(fnmatch.fnmatchcase(path, pat) and path.count("/") == pat.count("/") for pat, _ in redo_seed.NOT_CARRIED)


def test_every_file_a_decision_command_writes_is_named() -> None:
    from jobs import __main__ as cli
    from jobs.medchron import dos_check
    from jobs.medchron.audit import retired
    from jobs.medchron.gates import foreign_identity

    # The names the commands write through, held to the table.
    assert foreign_identity.RELEASE_FILE == "identity_release.json"
    assert retired.FILE == "audit-retired-controls.json"
    assert dos_check.EXPLAINED_FILE == EXPLAIN_DATE.rsplit("/", 1)[1]
    assert "dos_check.EXPLAINED_FILE" in inspect.getsource(cli._cmd_explain_date)
    for name, (writes, reads) in WRITES.items():
        src = inspect.getsource(COMMANDS[name])
        named = set(_NAME.findall(src))
        known = {w.rsplit("/", 1)[-1] for w in writes} | set(reads)
        assert named <= known, f"{name} names a file this table does not classify: {sorted(named - known)}"
    for rel in [w for writes, _ in WRITES.values() for w in writes] + [EXPLAIN_DATE]:
        assert _covered(rel), f"{rel} is neither in redo_seed.DECISIONS nor in redo_seed.NOT_CARRIED"
    # Every row says why, and no file is both carried and not.
    assert all(why.strip() for *_, why in redo_seed.DECISIONS) and all(r.strip() for _, r in redo_seed.NOT_CARRIED)
    assert not {p for p, *_ in redo_seed.DECISIONS} & {p for p, _ in redo_seed.NOT_CARRIED}


# -- F12: the staged copy goes on every exit ------------------------------------------


def _main_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, submit: Any) -> Path:
    from jobs import hand_delivery
    from jobs.medchron import lane as lane_mod

    work = _delivered_work(tmp_path)
    run_dir = tmp_path / "run"
    broker = SimpleNamespace(
        _request=lambda _r: {"ok": True, "jobs": [], "checked": True}, allowance=lambda: {"cents_used": 0}
    )
    d = SimpleNamespace(run_dir=run_dir, broker=broker)
    req = {"work": {"source": str(work), "units": ["alpha"]}, "redo": {"staging": TOKEN}, "action": "x"}
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(hand_delivery, "daemon_env", lambda _names: {})
    monkeypatch.setattr(lane_mod, "build", lambda: d)
    monkeypatch.setattr(redo_form, "plan", lambda *a, **k: req)
    monkeypatch.setattr(redo_form, "submit", submit)
    from jobs.medchron import config as config_mod, redo_plan

    d.firm_config = "firm.yaml"  # type: ignore[attr-defined]
    monkeypatch.setattr(config_mod, "load", lambda _p: None)
    monkeypatch.setattr(redo_plan, "project", lambda *a, **k: {"refused": None, "total_usd": 40.0})
    return redo_seed.staging(run_dir, TOKEN)


@pytest.mark.parametrize("why", ["refused", "broker", "crash"])
def test_no_staged_copy_is_left_when_the_broker_does_not_queue_the_redo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    from jobs.broker_client import BrokerError

    def submit(_d: Any, _r: Any) -> Any:
        assert staged.is_dir()  # staged before it asked
        raise {"refused": Refused("not one"), "broker": BrokerError("socket gone"), "crash": KeyError("x")}[why]

    staged = _main_with(tmp_path, monkeypatch, submit)
    args = [OLD, "--by", "Sam", "--source", "x", "--cap", "150"]
    if why == "refused":
        assert redo_form.main(args) == 2
    else:
        with pytest.raises((BrokerError, KeyError)):
            redo_form.main(args)
    assert not staged.exists()


def test_a_queued_redo_keeps_its_staged_copy_for_the_seed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staged = _main_with(tmp_path, monkeypatch, lambda _d, _r: {"accepted": True, "job_id": "J2"})
    assert redo_form.main([OLD, "--by", "Sam", "--source", "x", "--cap", "150"]) == 0
    assert staged.is_dir()


def test_the_lane_removes_what_is_left_of_a_staged_copy_at_any_ending(tmp_path: Path) -> None:
    d = MedchronLane.__new__(MedchronLane)
    d.run_dir = tmp_path / "run"
    staged = redo_seed.staging(d.run_dir, TOKEN)
    redo_seed.stage(_delivered_work(tmp_path), staged, ["alpha"])
    jd = tmp_path / "jobs" / "J2"
    jd.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps({"redo_of": OLD, "redo_staging": TOKEN}))
    d.job_dir = lambda _j: jd  # type: ignore[method-assign]
    d._discard_redo_staging("J2")
    assert not staged.exists()
    assert "self._discard_redo_staging(job_id)" in inspect.getsource(MedchronLane._report)


def test_retention_wipes_a_staged_copy_nothing_else_removed(tmp_path: Path) -> None:
    from jobs import retention

    run_dir = tmp_path / "run"
    old, fresh = redo_seed.staging(run_dir, TOKEN), redo_seed.staging(run_dir, f"{OLD}-0002")
    src = _delivered_work(tmp_path)
    for s in (old, fresh):
        redo_seed.stage(src, s, ["alpha"])
    assert retention.REDO_STAGING_DIR == redo_seed.SEED_DIR
    now = old.stat().st_mtime
    os.utime(old, (now - 100 * 3600, now - 100 * 3600))
    d = SimpleNamespace(run_dir=run_dir, wipe_hours=72.0, clock=lambda: now, jobs=tmp_path / "no-jobs", LANE="medchron")
    retention._wipe_stale_staging(d)
    assert not old.exists() and fresh.is_dir()
    assert "_wipe_stale_staging(d)" in inspect.getsource(retention.wipe_expired)


# -- F9: an update finds the chronology the firm holds now ----------------------------


def test_a_tie_of_same_day_chronologies_is_settled_by_the_live_delivery() -> None:
    """A redo filed the same day as the chronology it replaced: an update
    takes the one a live delivered row filed, and still holds when no record
    settles it."""
    from jobs.medchron.update import locate as L
    from jobs.stages import update_base
    from test_update_base import FOLDERS, TEMPLATE, _row

    docs = [
        _row("c-old", "Alpha Example - Medical Chronology 09-01-26", "fold-old"),
        _row("c-redo", "Alpha Example - Medical Chronology 09-01-26", "fold-chron"),
    ]
    got = L.locate(
        docs, FOLDERS, template=TEMPLATE, client="Alpha Example", file_id=None, held_ids=frozenset({"c-redo"})
    )
    assert got["chronology"]["id"] == "c-redo"
    for live in (frozenset(), frozenset({"c-old", "c-redo"}), frozenset({"elsewhere"})):
        with pytest.raises(L.LocateHold, match="newest date"):
            L.locate(docs, FOLDERS, template=TEMPLATE, client="Alpha Example", file_id=None, held_ids=live)
    assert "held_ids=frozenset(sr.job.delivered_files)" in inspect.getsource(update_base._locate)
