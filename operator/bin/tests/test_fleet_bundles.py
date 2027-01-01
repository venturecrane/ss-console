"""The tasks bundle step of the release controller (ADR 0100 W3).

A tasks bundle reaches only the seats whose customer.yaml authors a kind of work,
ring by ring, and only once a seat's image descends from base(S). On a seat the
pointer is written, the Machine restarts behind the busy gate, and the heartbeat
must report the version; anything else puts the previous pointer back and
restarts again. Each test names its falsifier.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from bin.lib.fleet import bundles, cli, ordering
from bin.lib.fleet.bundles import BundleRollout, authoring_rings, authoring_seats, judge_bundle_row
from bin.lib.fleet.busy import BusyGate
from bin.lib.fleet.r2 import POINTER_KEY_RE, bundle_manifest_key, bundle_pointer_key, bundle_tarball_key, image_key
from bin.lib.fleet.rings import Ring
from bin.lib.fleet.runner import CommandRunner, Result, ToolingError
from bin.lib.fleet.tick import TICK_PROGRESS, TICK_WAITING, Ticker
from bin.tests.fleet_fakes import DIGEST, FakeFly, FakeR2, FakeStore, fresh_status, release, selftest_json

REPO = Path(__file__).resolve().parents[3]
V1 = "202610310100-11111111"
V2 = "202610310200-22222222"
T0 = datetime(2026, 10, 31, tzinfo=timezone.utc).timestamp()
WORK_KIND_YAML = """personas:
  - name: operator
    skills:
      - name: medical-chronology-maintainer
"""
NO_WORK_KIND_YAML = """personas:
  - name: operator
    skills:
      - name: email-triage
"""


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def bundle_rel(version: str, sha: str = "1" * 40) -> dict[str, Any]:
    return {"release_id": f"bnd-{version}", "kind": "bundle", "artifact_name": "jobs", "artifact_version": version,
            "ss_console_sha": sha, "image_ref": release()["image_ref"]}  # fmt: skip


class World:
    """One seat set against fakes. A restarted seat reports what its pointer says, unless told to fail."""

    def __init__(self, seats: list[str], caps: dict[str, Any] | None = None) -> None:
        self.store, self.r2, self.fly, self.clock = FakeStore(), FakeR2(), FakeFly(), Clock()
        self.logs: list[str] = []
        self.store.insert_release(release())
        self.r2.put_json(image_key(DIGEST, "image-capabilities.json"), caps or {"schema_version": 1})
        for seat in seats:
            self.store.status[seat] = {**fresh_status(), "bundles_json": json.dumps({"jobs": "image"})}
        # What a restarted seat ends up mounting: the pointer's version unless the seat refuses it.
        self.refuses: set[str] = set()
        self.selftest_failed: set[str] = set()
        self.fly.on_restart = self._booted
        self.gate = BusyGate(self.fly, "t", self.clock.sleep, self.clock)  # type: ignore[arg-type]
        self.roll = BundleRollout(self.store, self.r2, self.fly, self.gate, self.logs.append,  # type: ignore[arg-type]
                                  self.clock.sleep, self.clock, max_idle_wait=60)  # fmt: skip

    def _booted(self, app: str) -> None:
        seat = app.removeprefix("hermes-")
        pointer = self.r2.get_json(bundle_pointer_key(seat, "jobs"))
        version = (pointer or {}).get("version") or "image"
        if seat in self.refuses and pointer:
            version = "image"
        row = self.store.status[seat]
        row["bundles_json"] = json.dumps({"jobs": version})
        doc = json.loads(selftest_json(finished_at="2099-01-02T00:00:00Z"))
        if seat in self.selftest_failed:
            doc.update(failed_count=1, failed=["lane:medchron"])
        row["selftest_json"] = json.dumps(doc)

    def publish(self, version: str, sha: str = "1" * 40) -> dict[str, Any]:
        manifest = {"name": "jobs", "version": version, "sha256": "e" * 64, "size": 10, "ss_console_sha": sha,
                    "base_image_ref": release()["image_ref"], "python": "3.13.9"}  # fmt: skip
        self.r2.put_bytes(bundle_manifest_key("jobs", version), json.dumps(manifest).encode())
        self.r2.put_bytes(bundle_tarball_key("jobs", version), b"zstd")
        rel = bundle_rel(version, sha)
        self.store.insert_release(rel)
        return rel

    def run(self, seat: str, version: str) -> Any:
        rel = self.store.releases[f"bnd-{version}"]
        manifest, key, sha = self.roll.load_manifest("jobs", version)
        return self.roll.run(seat, 0, rel, manifest, key, sha, False)

    def pointer(self, seat: str) -> str | None:
        return (self.r2.get_json(bundle_pointer_key(seat, "jobs")) or {}).get("version")


# -- which seats ----------------------------------------------------------------------
def _repo_with(tmp_path: Path, seats: dict[str, str | None]) -> Path:
    for seat, text in seats.items():
        d = tmp_path / "operator/customers" / seat
        d.mkdir(parents=True)
        if text is not None:
            (d / "customer.yaml").write_text(text)
    return tmp_path


def test_only_seats_that_author_a_work_kind_are_in_the_bundle_rings(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, {"lane-a": WORK_KIND_YAML, "core-b": NO_WORK_KIND_YAML, "lane-c": WORK_KIND_YAML})
    rings = [Ring(0, ["lane-a", "core-b"], None, 0), Ring(1, ["core-b"], None, 0), Ring(2, ["lane-c"], 1, 0)]
    authoring = authoring_seats(repo, ["lane-a", "core-b", "lane-c"])
    assert authoring == {"lane-a", "lane-c"}
    assert [r.seats for r in authoring_rings(rings, authoring)] == [["lane-a"], [], ["lane-c"]]


def test_an_unreadable_customer_yaml_is_a_tooling_error_not_a_seat_left_out(tmp_path: Path) -> None:
    # FALSIFIER: read "cannot read" as "authors nothing" and the seat silently never gets a bundle.
    repo = _repo_with(tmp_path, {"lane-a": WORK_KIND_YAML, "gone": None})
    with pytest.raises(ToolingError, match="cannot read"):
        authoring_seats(repo, ["lane-a", "gone"])


def test_the_real_fleet_splits_by_authored_work_kinds() -> None:
    """The repo's own seats: the law-firm kinds are authored where the persona enables them."""
    got = authoring_seats(REPO, ["ap-staging", "ashton-price", "brokery", "captain-mark"])
    assert {"ap-staging", "ashton-price"} <= got
    assert not {"brokery", "captain-mark"} & got


def test_a_seat_that_authors_no_work_kind_never_blocks_completion() -> None:
    """Filtered, not deferred. FALSIFIER: defer the non-authoring seat instead of
    filtering it out and the release never completes (tick.plan_tick)."""
    w = World(["lane-a", "core-b"])
    rel = w.publish(V1)
    rings = [Ring(0, ["lane-a", "core-b"], None, 0)]
    filtered = authoring_rings(rings, {"lane-a"})
    ticker = Ticker(w.store, w.logs.append, w.clock)  # type: ignore[arg-type]

    def do_seat_for(r: dict[str, Any]) -> Any:
        return lambda seat, ring: w.run(seat, r["artifact_version"])

    assert ticker.run_promoting(filtered, [rel], do_seat_for, "h") == TICK_PROGRESS
    assert rel["release_id"] in w.store.completed
    assert w.fly.restarts == ["hermes-lane-a"], "a seat that authors no lane is never touched"
    assert w.pointer("core-b") is None
    # The defect shape: the same seat deferred keeps the release open.
    w2 = World(["lane-a", "core-b"])
    rel2 = w2.publish(V1)
    deferring = Ticker(w2.store, w2.logs.append, w2.clock, defer=lambda r: {"core-b": "authors no lane"})  # type: ignore[arg-type]
    deferring.run_promoting(rings, [rel2], lambda r: lambda seat, ring: w2.run(seat, V1), "h")
    assert rel2["release_id"] not in w2.store.completed


# -- one seat ---------------------------------------------------------------------------
def test_a_seat_takes_the_bundle_when_its_heartbeat_reports_it() -> None:
    w = World(["lane-a"])
    w.publish(V1)
    out = w.run("lane-a", V1)
    assert out.state == "done", out.detail
    assert w.pointer("lane-a") == V1 and w.fly.restarts == ["hermes-lane-a"]
    assert ("lane-a", "clear") in w.fly.quiesce_calls
    written = w.r2.get_json(bundle_pointer_key("lane-a", "jobs"))
    assert written["manifest_key"] == bundle_manifest_key("jobs", V1) and len(written["manifest_sha256"]) == 64


def test_a_seat_that_never_reports_the_version_is_rolled_back_to_its_previous_pointer() -> None:
    """FALSIFIER: leave the pointer after a failed read-back and the seat's next
    boot mounts a bundle nothing verified."""
    w = World(["lane-a"])
    w.publish(V1)
    w.publish(V2)
    assert w.run("lane-a", V1).state == "done"
    w.refuses.add("lane-a")
    out = w.run("lane-a", V2)
    assert out.state == "rolled_back", out.detail
    assert w.pointer("lane-a") == V1, "the previous pointer is restored"
    assert w.fly.restarts == ["hermes-lane-a"] * 3, "deploy restart, then a rollback restart"
    assert "pointer restored to " + V1 in out.detail and out.halts


def test_a_bundle_rollback_keeps_the_marker_until_its_read_back_decides() -> None:
    """2026-11-22: the marker was cleared in a `finally` before the rollback, so a
    kind of work claimed a task the rollback restart then killed. FALSIFIER: put
    gate.clear back in that `finally` and a clear lands between the two restarts."""
    w = World(["lane-a"])
    w.publish(V1)
    w.publish(V2)
    assert w.run("lane-a", V1).state == "done"
    w.refuses.add("lane-a")
    events: list[str] = []
    restart, run_python = w.fly.restart, w.fly.run_python

    def recording_restart(app: str, machine_id: str | None = None) -> Any:
        events.append("restart")
        return restart(app, machine_id)

    def recording_run_python(app: str, source: str, timeout: float = 90) -> Any:
        if "SMD_QUIESCE" in source and "ARGS = json.loads" in source:
            events.append("set" if '\\"action\\": \\"set\\"' in source else "clear")
        else:
            events.append("probe")
        return run_python(app, source, timeout)

    w.fly.restart = recording_restart  # type: ignore[method-assign]
    w.fly.run_python = recording_run_python  # type: ignore[method-assign]
    out = w.run("lane-a", V2)
    assert out.state == "rolled_back", out.detail
    assert events.count("restart") == 2, events
    first, second = events.index("restart"), events.index("restart", events.index("restart") + 1)
    assert "clear" not in events[first:second], events
    assert events[first - 2 : first] == ["set", "probe"] and events[second - 2 : second] == ["set", "probe"], events
    assert events[-1] == "clear" and events.count("clear") == 1, events


def test_a_bundle_rollback_is_not_deferred_by_the_rejected_bundles_own_symptoms() -> None:
    """FALSIFIER (fails on ff4e5898c): the rollback gate judged with the full
    busy rule, so a gateway crash-looping on the rejected bundle ("still
    starting", a new pid each time) deferred the rollback restart."""
    w = World(["lane-a"])
    w.publish(V1)
    w.publish(V2)
    assert w.run("lane-a", V1).state == "done"
    w.refuses.add("lane-a")
    starting = {"lanes": [], "children": [], "crons": [], "errors": [], "gateways": [],
                "gateway_processes": [{"pid": 913, "age_s": 20}]}  # fmt: skip
    w.fly.probe_facts["lane-a"] = [{"lanes": [], "children": [], "crons": [], "errors": []}, starting]
    out = w.run("lane-a", V2)
    assert out.state == "rolled_back", out.detail
    assert "restart deferred" not in out.detail
    assert w.fly.restarts == ["hermes-lane-a"] * 3, "the rollback restart was made"


def test_a_seat_with_no_previous_pointer_has_it_removed_on_rollback() -> None:
    w = World(["lane-a"])
    w.publish(V1)
    w.refuses.add("lane-a")
    out = w.run("lane-a", V1)
    assert out.state == "rolled_back"
    assert w.pointer("lane-a") is None and bundle_pointer_key("lane-a", "jobs") in w.r2.deletes
    assert "read-back of jobs image: pass" in out.detail


def test_a_failing_self_test_rolls_the_seat_back_on_an_image_that_carries_it() -> None:
    w = World(["lane-a"], caps={"schema_version": 1, "selftest": True})
    w.publish(V1)
    w.selftest_failed.add("lane-a")
    out = w.run("lane-a", V1)
    assert out.state == "rolled_back" and "failed" in out.detail
    assert w.pointer("lane-a") is None
    w.selftest_failed.clear()
    assert w.run("lane-a", V1).state == "done"


def test_a_busy_seat_is_never_restarted_and_its_pointer_never_written() -> None:
    w = World(["lane-a"])
    w.publish(V1)
    busy = {"lanes": [{"file": "medchron", "running": "job-1", "age_s": 5, "daemon_alive": True}],
            "children": [], "crons": [], "errors": []}  # fmt: skip
    w.fly.probe_facts["lane-a"] = [busy]
    out = w.run("lane-a", V1)
    assert out.state == "waiting_idle"
    assert w.fly.restarts == [] and w.pointer("lane-a") is None


def test_a_restart_that_fails_restores_the_pointer() -> None:
    """The Machine reads back still started with no new event: the restart did not happen.
    A slow restart that did happen is test_fleet_bundle_restart.py."""
    w = World(["lane-a"])
    w.publish(V1)
    w.fly.restart_results = [Result(1, "", "machine not found")]
    out = w.run("lane-a", V1)
    assert out.state == "tooling_error" and w.pointer("lane-a") is None
    assert out.detail.startswith("restart did not happen: Machine stayed started for 120 s with no new event")
    assert w.fly.restarts == ["hermes-lane-a"], "no second restart"


def test_a_seat_that_already_reports_the_version_gets_its_pointer_without_a_restart() -> None:
    """ADR 0103: a new-layout image adopted layout-<n>/latest.json at boot, so the
    seat already runs the release. FALSIFIER: restart anyway and every seat that
    took a new layout restarts once more for nothing (behind the busy gate, so a
    client's running task waits for it)."""
    w = World(["lane-a"])
    w.publish(V1)
    w.publish(V2)
    assert w.run("lane-a", V1).state == "done"
    w.fly.restarts.clear()
    w.store.status["lane-a"]["bundles_json"] = json.dumps({"jobs": V2})  # the boot adopted V2
    out = w.run("lane-a", V2)
    assert out.state == "done", out.detail
    assert "no restart" in out.detail
    assert w.fly.restarts == [], "nothing restarted"
    assert w.pointer("lane-a") == V2
    written = w.r2.get_json(bundle_pointer_key("lane-a", "jobs"))
    assert written["manifest_key"] == bundle_manifest_key("jobs", V2) and len(written["manifest_sha256"]) == 64
    # The dry run says the same and writes nothing.
    w.r2.put_json(bundle_pointer_key("lane-a", "jobs"), {"version": V1})
    rel = w.store.releases[f"bnd-{V2}"]
    manifest, key, sha = w.roll.load_manifest("jobs", V2)
    dry = w.roll.run("lane-a", 0, rel, manifest, key, sha, True)
    assert dry.state == "pending" and "without a restart" in dry.detail and w.pointer("lane-a") == V1


def test_a_seat_that_stops_reporting_the_version_gets_its_pointer_back_and_no_restart() -> None:
    """The read-back is kept: a seat whose fresh beat no longer reports the version is not done."""
    w = World(["lane-a"])
    w.publish(V1)
    w.publish(V2)
    assert w.run("lane-a", V1).state == "done"
    w.fly.restarts.clear()
    row = w.store.status["lane-a"]
    row["bundles_json"] = json.dumps({"jobs": V2})
    real = w.store.seat_status
    calls = {"n": 0}

    def status(seat: str) -> Any:
        calls["n"] += 1
        got = real(seat)
        if calls["n"] > 1:  # every read after the step's own: the seat runs the image copy now
            return {**got, "bundles_json": json.dumps({"jobs": "image"})}
        return got

    w.store.seat_status = status  # type: ignore[method-assign]
    out = w.run("lane-a", V2)
    assert out.state == "rolled_back", out.detail
    assert w.pointer("lane-a") == V1 and "pointer restored to " + V1 in out.detail
    assert w.fly.restarts == []


def test_a_manifest_without_its_tarball_is_refused() -> None:
    w = World(["lane-a"])
    w.publish(V1)
    del w.r2.objects[bundle_tarball_key("jobs", V1)]
    with pytest.raises(ToolingError, match="tarball is not"):
        w.roll.load_manifest("jobs", V1)


def test_the_bundle_pointer_is_the_only_new_key_the_controller_may_write() -> None:
    assert POINTER_KEY_RE.match(bundle_pointer_key("ashton-price", "jobs"))
    assert not POINTER_KEY_RE.match("vaults/ashton-price/bundles/jobs.tar.zst")
    assert not POINTER_KEY_RE.match("vaults/ashton-price/bundles/../skills-pointer.json")


def test_the_judge_waits_on_a_stale_or_different_report() -> None:
    since = datetime(2026, 10, 31, tzinfo=timezone.utc)
    row = {**fresh_status(), "bundles_json": json.dumps({"jobs": V1})}
    assert judge_bundle_row(row, since, "jobs", V1).cls == "pass"  # type: ignore[union-attr]
    assert judge_bundle_row(row, since, "jobs", V2) is None
    assert judge_bundle_row({**row, "last_heartbeat_ts": "2026-10-30T00:00:00Z"}, since, "jobs", V1) is None
    assert judge_bundle_row({**row, "bundles_json": "not json"}, since, "jobs", V1) is None
    renamed = {**row, "bundles_json": json.dumps({"tasks": V1})}
    assert judge_bundle_row(renamed, since, "jobs", V1) == judge_bundle_row(row, since, "jobs", V1)
    assert judge_bundle_row({**row, "bundles_json": json.dumps({"tasks": V2})}, since, "jobs", V1) is None


# -- base(S), on real git -----------------------------------------------------------------
def _git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, dict[str, str]]:
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(key)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "HOME": str(tmp_path), "PATH": os.environ["PATH"]}  # fmt: skip

    def git(*args: str) -> str:
        out = subprocess.run(["git", "-C", str(tmp_path), *args], env=env, check=True, capture_output=True, text=True)  # noqa: S603 - argv list of fixed git args, never a shell
        return out.stdout.strip()

    for rel in (ordering.SUBSTRATE_PATHS, ordering.ARTIFACT_PATHS, ordering.DETECT_SCRIPT):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, tmp_path / rel)
    git("init", "-q", "-b", "main")
    shas: dict[str, str] = {}

    def commit(label: str, path: str) -> str:
        f = tmp_path / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(label)
        git("add", "-A")
        git("commit", "-q", "-m", label)
        shas[label] = git("rev-parse", "HEAD")
        return shas[label]

    commit("image-1", "operator/templates/Dockerfile")
    commit("skills-only", "operator/skills/x/SKILL.md")
    commit("docs-only", "docs/readme.md")
    commit("ci-only", ".github/workflows/deploy.yml")
    commit("runner", "operator/runners/tasks/x.py")
    commit("core", "operator/hermes-smd-overlay/x.py")
    commit("skills-after-core", "operator/skills/y/SKILL.md")
    git("update-ref", "refs/remotes/origin/main", shas["skills-after-core"])
    return git, shas


def test_base_of_s_skips_artifact_docs_and_ci_commits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: base(S) = S (the pre-W3 rule) and a skills-only merge waits for an
    image that merge never builds; drop the artifact exclude and base(skills-only)
    is skills-only itself. Since the cut a runner-only merge builds no image either,
    so its base is the image before it (put the runner back among the image paths
    and base(runner) is runner)."""
    _, shas = _git_repo(tmp_path, monkeypatch)
    runner = CommandRunner()
    assert ordering.base_commit(runner, tmp_path, shas["skills-only"]) == shas["image-1"]
    assert ordering.base_commit(runner, tmp_path, shas["ci-only"]) == shas["image-1"]
    assert ordering.base_commit(runner, tmp_path, shas["runner"]) == shas["image-1"]
    assert ordering.base_commit(runner, tmp_path, shas["core"]) == shas["core"]
    assert ordering.base_commit(runner, tmp_path, shas["skills-after-core"]) == shas["core"]
    assert ordering.base_commit(runner, tmp_path, "9" * 40) is None


def test_skills_and_runner_only_merges_go_to_a_seat_on_the_image_before_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the CLI's own reads (cli._skills_defer and cli._bundles_defer), on real git."""
    _, shas = _git_repo(tmp_path, monkeypatch)
    store = FakeStore()
    store.insert_release(release(release_id="img-202610310000-aaaaaaaa", ss_console_sha=shas["image-1"]))
    store.status = {"on-image-1": fresh_status()}
    ctx = cli.Ctx(tmp_path, CommandRunner(), store, FakeR2(), FakeFly())  # type: ignore[arg-type]
    skills = {"ss_console_sha": shas["skills-only"], "skills_version": "202610310100-" + shas["skills-only"][:8]}
    assert cli._skills_defer(ctx, ["on-image-1"])(skills) == {}
    later = {"ss_console_sha": shas["skills-after-core"], "skills_version": "202610310200-abcdef12"}
    assert "need an image at or after" in cli._skills_defer(ctx, ["on-image-1"])(later)["on-image-1"]
    # The cut: a runner-only bundle goes to the seat on the image before it.
    runner_bundle = bundle_rel("202610310250-" + shas["runner"][:8], shas["runner"])
    assert cli._bundles_defer(ctx, ["on-image-1"])(runner_bundle) == {}
    # A bundle built after a core change waits for that core's image.
    bundle = bundle_rel("202610310300-" + shas["core"][:8], shas["core"])
    assert "waiting for the image" in cli._bundles_defer(ctx, ["on-image-1"])(bundle)["on-image-1"]
    store.insert_release(release(release_id="img-202610310400-bbbbbbbb", image_ref="registry.fly.io/hermes-fleet:r",
                                 image_digest="sha256:" + "c" * 64, ss_console_sha=shas["core"]))  # fmt: skip
    store.status = {"on-core": fresh_status(image="registry.fly.io/hermes-fleet:r@sha256:" + "c" * 64)}
    assert cli._bundles_defer(ctx, ["on-core"])(bundle) == {}


def test_a_seat_already_on_a_newer_bundle_is_not_moved_back() -> None:
    status = {"a": {**fresh_status(), "bundles_json": json.dumps({"jobs": V2})}}
    got = bundles.deferrals(bundle_rel(V1), ["a"], status, lambda ref: "1" * 40, lambda o, n: True, lambda s: s)
    assert "already runs newer bundle jobs" in got["a"]


# -- the CLI ----------------------------------------------------------------------------------
def test_bundle_record_writes_a_bundle_row_and_base_prefers_this_merges_image(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    sha = "1" * 40
    store.insert_release(release(ss_console_sha=sha))
    ctx = cli.Ctx(REPO, CommandRunner(), store, FakeR2(), FakeFly(), log=lambda m: None)  # type: ignore[arg-type]
    assert (
        cli.main(["bundle-record", "--version", V1, "--sha", sha, "--image-ref", release()["image_ref"]], ctx=ctx) == 0
    )
    row = store.releases[f"bnd-{V1}"]
    assert row["kind"] == "bundle" and row["artifact_name"] == "jobs" and row["artifact_version"] == V1
    assert cli.main(["bundle-record", "--version", "nope", "--sha", sha, "--image-ref", "x"], ctx=ctx) == 2
    capsys.readouterr()
    assert cli.main(["bundle-base", "--sha", sha], ctx=ctx) == 0
    assert capsys.readouterr().out.strip() == f"{release()['image_ref']}@{DIGEST}"
    # No image built at this commit and none completed: refused, never a guess.
    assert cli.main(["bundle-base", "--sha", "2" * 40], ctx=ctx) == 4
    # Held seats keep every image incomplete; an image a seat finished its
    # rollout on is the base for a merge that built no image of its own.
    from bin.lib.fleet import artifact_tick

    monkeypatch.setattr(artifact_tick, "_built_from_main", lambda ctx, sha: True)
    rid = release()["release_id"]
    store.start_rollout({"rollout_id": "ro-1", "release_id": rid, "customer_slug": "ap-staging"})
    store.update_rollout("ro-1", "done")
    capsys.readouterr()
    assert cli.main(["bundle-base", "--sha", "2" * 40], ctx=ctx) == 0
    assert capsys.readouterr().out.strip() == f"{release()['image_ref']}@{DIGEST}"


def test_fleet_status_shows_what_each_seat_runs_its_bundles_at() -> None:
    from bin.lib.fleet import status

    store = FakeStore()
    store.status = {
        "lane-a": {**fresh_status(), "bundles_json": json.dumps({"jobs": V1})},
        "lane-b": {**fresh_status(), "bundles_json": json.dumps({"jobs": "image"})},
        "core-c": fresh_status(),
    }
    rows = status.seat_rows(store, [Ring(0, ["lane-a", "lane-b", "core-c"], None, 0)])  # type: ignore[arg-type]
    assert [r["bundles"] for r in rows] == [f"jobs={V1}", "jobs=image", "-"]
    table = status.render_table(rows).splitlines()
    assert "bundles" in table[0] and f"jobs={V1}" in table[1]
    assert status.bundles_cell("not json") == "?"
    assert [r["firm_inputs_cell"] for r in rows] == ["-", "-", "-"]
    rel = [{"release_id": f"bnd-{V1}", "kind": "bundle", "artifact_name": "jobs", "artifact_version": V1}]
    assert f"bundle jobs {V1}" in status.render_releases(rel, False)


def test_a_latest_tick_with_no_bundle_in_flight_waits(tmp_path: Path) -> None:
    ctx = cli.Ctx(tmp_path, CommandRunner(), FakeStore(), FakeR2(), FakeFly(), log=lambda m: None)  # type: ignore[arg-type]
    args = cli._parser().parse_args(["release", "latest", "--tick"])
    assert cli._bundles_tick(ctx, args) == TICK_WAITING


# -- the off switch and the urgent one-seat path -------------------------------------------
class _MainGit:
    """git as a clone of main where every commit is on main and every commit touches an image path."""

    def run(self, argv: list[str], **_kw: Any) -> Result:
        if "log" in argv:
            return Result(0, argv[argv.index("--format=%H") + 1] + "\n", "")
        return Result(0, "", "")


class _CliWorld:
    """cli.main against fakes, on a repo whose seats are lane-a, lane-b (both author a kind) and core-c."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.repo = _repo_with(
            tmp_path, {"lane-a": WORK_KIND_YAML, "lane-b": WORK_KIND_YAML, "core-c": NO_WORK_KIND_YAML}
        )
        for rel in (ordering.SUBSTRATE_PATHS, ordering.ARTIFACT_PATHS, ordering.DETECT_SCRIPT):
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, tmp_path / rel)
        self.w = World(["lane-a", "lane-b", "core-c"])
        self.rel = self.w.publish(V1)
        self.ctx = cli.Ctx(self.repo, _MainGit(), self.w.store, self.w.r2, self.w.fly,  # type: ignore[arg-type]
                           self.w.clock.sleep, self.w.clock, self.w.logs.append)  # fmt: skip
        self.ctx.rings = lambda: [Ring(0, ["lane-a"], None, 30), Ring(1, ["core-c", "lane-b"], 1, 0)]  # type: ignore[method-assign]
        monkeypatch.delenv("BUNDLE_RELEASE_ENABLED", raising=False)
        # A rollout finishes at the tick's own time, so ring 0's 30-minute bake is real.
        self.w.store.now_iso = datetime.fromtimestamp(T0, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def pointers(self) -> list[str]:
        return sorted({k for k in self.w.r2.writes if k.startswith("vaults/") and "/bundles/" in k})


def test_with_the_switch_off_the_tick_writes_no_bundle_pointer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: drop the switch check in _bundles_tick and lane-a gets a pointer."""
    cw = _CliWorld(tmp_path, monkeypatch)
    args = cli._parser().parse_args(["release", "latest", "--tick"])
    assert cli._bundles_tick(cw.ctx, args) == TICK_WAITING
    assert cw.pointers() == [] and cw.w.fly.restarts == []
    assert any("bundle releases not enabled" in line for line in cw.w.logs)
    for off in ("false", "1", "TRUE", ""):
        monkeypatch.setenv("BUNDLE_RELEASE_ENABLED", off)
        assert cli._bundles_tick(cw.ctx, args) == TICK_WAITING and cw.pointers() == []
    monkeypatch.setenv("BUNDLE_RELEASE_ENABLED", "true")
    assert cli._bundles_tick(cw.ctx, args) == TICK_PROGRESS
    assert cw.pointers() == [bundle_pointer_key("lane-a", "jobs")], "on: ring 0 first, nothing else"


def test_the_urgent_bundle_release_touches_only_the_named_seat_and_ignores_the_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`fleet release --bundle latest --only lane-b` (release-tick.yml ARTIFACT=bundle):
    the ring-1 seat, before ring 0, with the switch off. FALSIFIER: walk the rings
    without --only and lane-a gets a pointer too."""
    cw = _CliWorld(tmp_path, monkeypatch)
    assert cli.main(["release", "--bundle", "latest", "--only", "lane-b"], ctx=cw.ctx) == 0
    assert cw.pointers() == [bundle_pointer_key("lane-b", "jobs")]
    assert cw.w.fly.restarts == ["hermes-lane-b"] and cw.w.pointer("lane-b") == V1
    assert ("lane-b", "clear") in cw.w.fly.quiesce_calls, "behind the busy gate"
    assert cw.w.store.states() == {"lane-b": "done"}
    assert cli.main(["release", "--bundle", V1, "--only", "lane-a", "--dry-run"], ctx=cw.ctx) == 0
    assert cw.w.pointer("lane-a") is None, "a dry run writes nothing"


def test_the_urgent_bundle_release_refuses_a_seat_that_authors_no_work_kind_and_a_release_it_cannot_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cw = _CliWorld(tmp_path, monkeypatch)
    assert cli.main(["release", "--bundle", "latest", "--only", "core-c"], ctx=cw.ctx) == 4
    assert cli.main(["release", "--bundle", "latest"], ctx=cw.ctx) == 4
    assert cli.main(["release", "--bundle", "202601010000-00000000", "--only", "lane-a"], ctx=cw.ctx) == 4
    assert cli.main(["release", "latest", "--bundle", V1, "--only", "lane-a"], ctx=cw.ctx) == 4
    assert cw.pointers() == [] and cw.w.fly.restarts == []


def test_a_bundle_the_urgent_seat_never_reports_is_rolled_back_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cw = _CliWorld(tmp_path, monkeypatch)
    cw.w.refuses.add("lane-b")
    assert cli.main(["release", "--bundle", "latest", "--only", "lane-b"], ctx=cw.ctx) == 1
    assert cw.w.pointer("lane-b") is None and cw.w.store.states() == {"lane-b": "rolled_back"}


def test_fleet_status_reads_back_each_work_kinds_firm_inputs_version() -> None:
    """A publish is confirmed on the seat by `fleet status` (firm inputs adopt live, 0149).

    FALSIFIER: drop the cell or the refused marker and a seat running an older
    version than the vault holds reads as current.
    """
    from bin.lib.fleet import status

    good = {"etag8": "1a2b3c4d", "verdict": "fetched", "applied_at": "2026-11-04T12:00:00Z"}
    refused = {**good, "verdict": "rejected", "rejected_etag8": "badbadba"}
    store = FakeStore()
    store.status = {
        "lane-a": {**fresh_status(), "firm_inputs_json": json.dumps({"records": good, "demand": refused})},
        "core-c": fresh_status(),
    }
    rows = status.seat_rows(store, [Ring(0, ["lane-a", "core-c"], None, 0)])  # type: ignore[arg-type]
    assert rows[0]["firm_inputs_cell"] == "demand=1a2b3c4d(refused badbadba),records=1a2b3c4d"
    assert rows[0]["firm_inputs"]["records"]["etag8"] == "1a2b3c4d"
    assert rows[1]["firm_inputs"] is None and rows[1]["firm_inputs_cell"] == "-"
    table = status.render_table(rows).splitlines()
    assert "firm inputs" in table[0] and "records=1a2b3c4d" in table[1]
    assert status.firm_inputs_cell("not json") == "?"
