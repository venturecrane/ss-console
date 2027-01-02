"""A seat is not put back on an image that lacks what its present skills need (lib/fleet/pointed_skills.py).

Found in review, 2026-12-30: the skills step asks what the image has, and an image put back by hand asked nothing,
so the later skills' scheduled runs sent verbs the earlier image did not know and nothing said so. FALSIFIER for each
refusal: drop the check from ``SettingsNames.image_refusal`` and the deploy appears.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bin.lib.fleet import artifact_tick, bundles, cli, ordering
from bin.lib.fleet.r2 import image_key, pointer_key, skills_manifest_key
from bin.lib.fleet.runner import CommandRunner
from bin.lib.fleet.settings_names import SettingsNames
from bin.lib.fleet.skills import SkillsRollout
from bin.lib.fleet.smoke import Check
from bin.tests.fleet_fakes import DIGEST, OLD_DIGEST, FakeFly, FakeR2, FakeStore, fresh_status
from bin.tests.test_fleet_parts import ScriptRunner
from bin.tests.test_fleet_settings_names import BAD, OLD, SEAT, ImageWorld

NOW, BEFORE = "202612301200-cccccccc", "202612291200-bbbbbbbb"
NOW_SHA, BEFORE_SHA = "c" * 40, "b" * 40
#: One need of one skill each: a verb a scheduled run sends, a tool the router asks for, a file a skill opens.
NEEDS = [
    ("litigation-status", "verbs", "litigation_task_submit"),
    ("matter-inbox-router", "tools", "records_task_submit"),
    ("invented-skill", "paths", "/opt/invented/added_later.py"),
]


#: What each was called in the release before, as an image that answers to both names of a renamed thing says.
WAS = {"litigation_task_submit": "litigation_older_submit", "records_task_submit": "records_older_submit"}


def older_name(need: str) -> str:
    return WAS.get(need, need)


def _also_heard(names: list[str]) -> list[str]:
    return sorted({*names, *map(older_name, names)})


def _skills(w: ImageWorld, version: str, sha: str, needs: dict[str, Any]) -> None:
    doc = {"version": version, "source_sha": sha, "needs": needs}
    w.r2.objects[skills_manifest_key(version)] = json.dumps(doc).encode()
    w.w.store.insert_release(
        {"release_id": f"skl-{version}", "kind": "skills", "skills_version": version, "ss_console_sha": sha}
    )


def _point(w: ImageWorld, version: str) -> None:
    w.r2.objects[pointer_key(SEAT)] = json.dumps(
        {"version": version, "manifest_key": skills_manifest_key(version), "manifest_sha256": "0" * 64}
    ).encode()


def _has(w: ImageWorld, digest: str, kind: str, names: list[str]) -> None:
    w.r2.objects[image_key(digest, "image-capabilities.json")] = json.dumps({kind: names}).encode()


def _world(skill: str, kind: str, need: str, *checks: Check, target: list[str], running: list[str],
           carries: bool = False, pointed: str = NOW) -> ImageWorld:  # fmt: skip
    """The image released has ``target``, the one running ``running``; ``carries``: it holds the skills' commit."""
    w = ImageWorld(*checks, raw=OLD)
    was = older_name(need)
    _skills(w, NOW, NOW_SHA, {skill: {kind: [need]}})
    _skills(w, BEFORE, BEFORE_SHA, {skill: {kind: [was]} if was != need else {}})
    _point(w, pointed)
    _has(w, DIGEST, kind, target)
    _has(w, OLD_DIGEST, kind, running)
    w.w.roll.names = SettingsNames(w.w.store, w.r2, lambda _older, _newer: carries)  # type: ignore[arg-type]
    return w


@pytest.mark.parametrize("skill, kind, need", NEEDS)
@pytest.mark.parametrize("dry_run", [False, True])
def test_going_back_under_the_later_skills_is_refused_and_says_what_goes_first(
    skill: str, kind: str, need: str, dry_run: bool
) -> None:
    w = _world(skill, kind, need, target=[older_name(need)] if older_name(need) != need else [], running=[need])
    out = w.run(dry_run=dry_run)
    assert out.state == "failed" and w.ev.log == [], out.detail
    assert f"{skill}: {kind[:-1]} {need}" in out.detail
    assert f"fleet release --skills {BEFORE} --only {SEAT}" in out.detail


@pytest.mark.parametrize("skill, kind, need", NEEDS)
def test_the_order_it_names_works(skill: str, kind: str, need: str) -> None:
    """The skills go back on the later image, which answers to the older names, and then the image goes back."""
    was = older_name(need)
    w = _world(skill, kind, need, target=[was] if was != need else [], running=_also_heard([need]))
    assert w.run().state == "failed"
    store, args = w.w.store, cli._parser().parse_args(["release", "--skills", BEFORE, "--only", SEAT])
    assert (args.skills, args.only) == (BEFORE, SEAT)
    ref = store.release("img-old")["image_ref"]
    store.status_script.pop(SEAT, None)
    store.status[SEAT] = {**fresh_status(skills=BEFORE), "image_ref": ref}
    skills = SkillsRollout(store, w.r2, lambda _m: None, lambda _s: None, lambda: 0.0)  # type: ignore[arg-type]
    manifest, key, sha = skills.load_manifest(BEFORE)
    done = skills.run(SEAT, 0, store.skills_release(BEFORE), manifest, key, sha, False)
    assert done.state == "done", done.detail
    assert w.w.roll.names.image_refusal(SEAT, w.w.rel["image_ref"], None) == ""


@pytest.mark.parametrize("skill, kind, need", NEEDS)
def test_an_ordinary_release_is_not_held(skill: str, kind: str, need: str) -> None:
    """The image comes first: the seat still has the skills of the release before, whose names the image answers to,
    or whose need it dropped on purpose."""
    was = older_name(need)
    heard = _world(skill, kind, need, target=_also_heard([need]), running=[was], pointed=BEFORE)
    assert heard.run().state == "done" and len(heard.deploys) == 1
    dropped = _world(skill, kind, need, target=[], running=[need], carries=True)
    assert dropped.run().state == "done" and len(dropped.deploys) == 1


def test_the_automatic_way_back_is_not_held() -> None:
    """The self-test fails before the skills step, so the seat goes back to the image it ran these skills on."""
    skill, kind, need = NEEDS[0]
    w = _world(skill, kind, need, *BAD, target=_also_heard([need]), running=[older_name(need)], pointed=BEFORE)
    assert w.run().state == "rolled_back" and len(w.deploys) == 2


def test_what_cannot_be_told_is_refused_and_a_seat_with_no_pointer_is_not_asked() -> None:
    skill, kind, need = NEEDS[0]
    unlisted = _world(skill, kind, need, target=[need], running=[need])
    del unlisted.r2.objects[image_key(DIGEST, "image-capabilities.json")]
    assert "cannot be told whether image" in unlisted.run().detail and unlisted.ev.log == []
    gone = _world(skill, kind, need, target=[need], running=[need])
    del gone.r2.objects[skills_manifest_key(NOW)]
    assert "cannot be told what the seat's skills" in gone.run().detail and gone.ev.log == []
    undated = _world(skill, kind, need, target=[], running=[need], carries=True)  # no commit is not the same commit
    _skills(undated, NOW, "", {skill: {kind: [need]}})
    assert need in undated.run().detail and undated.ev.log == []
    none = _world(skill, kind, need, target=[], running=[need])
    del none.r2.objects[pointer_key(SEAT)]
    assert none.run().state == "done"


def test_the_release_command_asks_git_which_image_carries_the_skills_commit() -> None:
    """FALSIFIER: build the rollout without it, and an image that dropped a need on purpose is held for ever."""
    ctx = cli.Ctx(cli.REPO, ScriptRunner(), FakeStore(), FakeR2(), FakeFly(), log=lambda m: None)  # type: ignore[arg-type]
    names = cli._image_rollout(ctx, "h", False).names
    assert names is not None and isinstance(names.at_or_after.__self__, cli._Reads)  # type: ignore[attr-defined]
    assert names.left_main.__self__ is names.at_or_after.__self__  # type: ignore[attr-defined]


# -- main's history rewritten after the skills were published (2027-01-02) ------------------
# The test seat could not take a newer image: its skills named a commit main no longer held, git answered "not an
# ancestor", and that was read as "earlier". Asked of a real repository whose main was rewritten.
LATER, EARLIER = "202612301300", "202612301100"  # either side of NOW's own stamp
MERGED, MERGED_BEFORE = "2026-12-30T12:30:00Z", "2026-12-30T11:30:00Z"  # and the image's commit, either side


class Rewritten:
    """A clone whose main held ``skills_old`` when NOW was published and now holds its twin ``skills``."""

    def __init__(self, tmp: Path) -> None:
        self.origin, self.clone = tmp / "origin", tmp / "clone"
        self.git(tmp, "init", "-q", "-b", "main", str(self.origin))
        before = self.commit("before")
        self.skills_old = self.commit("skills, as published")
        self.image_old = self.commit("image, as published")
        self.git(self.origin, "reset", "-q", "--hard", before)
        self.before, self.skills, self.image = before, self.commit("skills"), self.commit("image")
        self.git(tmp, "clone", "-q", str(self.origin), str(self.clone))

    def git(self, where: Path, *args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        done = CommandRunner().run(["git", *who, *args], cwd=str(where))
        assert done.ok, done.text
        return done.stdout.strip()

    def commit(self, message: str) -> str:
        self.git(self.origin, "commit", "-q", "--allow-empty", "-m", message)
        return self.git(self.origin, "rev-parse", "HEAD")

    def hold_the_old_commits(self) -> None:
        """As a laptop's clone does, and CI's does not."""
        for sha in (self.skills_old, self.image_old):
            self.git(self.origin, "update-ref", f"refs/heads/old-{sha[:8]}", sha)
        self.git(self.clone, "fetch", "-q", "origin")

    def ctx(self) -> Any:
        return SimpleNamespace(
            runner=CommandRunner(), repo=self.clone, log=lambda _m: None, store=FakeStore(), r2=FakeR2()
        )


@pytest.fixture
def repo(tmp_path: Path) -> Rewritten:
    return Rewritten(tmp_path)


def _forward(repo: Rewritten, skills: str, image: str, stamp: str, merged: str | None = MERGED) -> ImageWorld:
    """NOW was published at ``skills``; the image, built at ``image`` at ``stamp``, dropped what it needs."""
    skill, kind, need = NEEDS[0]
    w = _world(skill, kind, need, target=[older_name(need)], running=[need])
    _skills(w, NOW, skills, {skill: {kind: [need]}})
    w.w.store.releases.pop(w.w.rel["release_id"], None)
    w.w.rel.update(release_id=f"img-{stamp}-{image[:8]}" if stamp else "img-undated", ss_console_sha=image)
    w.w.rel["merged_at"] = merged
    w.w.store.insert_release(w.w.rel)
    w.w.roll.align = None  # which bundle an image takes is asked below, not here
    reads = cli._Reads(repo.ctx())
    w.w.roll.names = SettingsNames(w.w.store, w.r2, reads.at_or_after, reads.left_main)  # type: ignore[arg-type]
    return w


@pytest.mark.parametrize("held", [False, True])
def test_a_forward_release_over_skills_from_before_the_rewrite_is_not_held(repo: Rewritten, held: bool) -> None:
    """FALSIFIER: ask ancestry alone and the image is refused for a need it dropped on purpose."""
    if held:
        repo.hold_the_old_commits()
    out = _forward(repo, repo.skills_old, repo.image, LATER).run()
    assert out.state == "done", out.detail


@pytest.mark.parametrize("published, built, stamp, merged", [
    ("skills_old", "image", EARLIER, MERGED),  # an earlier image, by the two publish times
    ("skills_old", "image", "", MERGED),  # no publish time to order by
    ("skills_old", "image_gone", LATER, MERGED),  # an image off main may carry older code than its stamp says
    ("skills_old", "before", LATER, MERGED_BEFORE),  # an old commit of main, built again today
    ("skills_old", "image", LATER, None),  # no merge time to order by
    ("skills", "before", LATER, MERGED),  # main holds both: an older commit built again is still a step back
    ("skills", "before", EARLIER, MERGED),
])  # fmt: skip
def test_what_is_not_forward_is_refused_as_before(
    repo: Rewritten, published: str, built: str, stamp: str, merged: str | None
) -> None:
    image = "9" * 40 if built == "image_gone" else getattr(repo, built)
    w = _forward(repo, getattr(repo, published), image, stamp, merged)
    out = w.run()
    assert out.state == "failed" and w.ev.log == []
    assert "lacks what the seat's skills" in out.detail and f"fleet release --skills {BEFORE}" in out.detail


@pytest.mark.parametrize("stamp", [EARLIER, LATER])
def test_main_holding_both_is_decided_by_ancestry_whatever_the_stamps(repo: Rewritten, stamp: str) -> None:
    assert _forward(repo, repo.skills, repo.image, stamp).run().state == "done"


def test_a_clone_that_is_only_behind_fetches_main_before_it_says_a_commit_left_it(repo: Rewritten) -> None:
    """FALSIFIER: drop the fetch and a commit merged a minute ago is taken for a rewritten one."""
    merged = repo.commit("merged since the clone")
    assert not cli._Reads(repo.ctx()).left_main(merged)
    assert cli._Reads(repo.ctx()).left_main(repo.skills_old)


def test_main_that_cannot_be_fetched_decides_nothing_and_the_seat_is_asked_again(repo: Rewritten) -> None:
    """FALSIFIER: answer no instead, and the seat is ``failed``: the release halts until a person acts."""
    w = _forward(repo, repo.skills_old, repo.image, LATER)
    repo.git(repo.clone, "remote", "set-url", "origin", str(repo.clone / "nowhere"))
    out = w.run()
    assert out.state == "tooling_error" and "main could not be fetched" in out.detail and w.ev.log == []
    repo.git(repo.clone, "remote", "set-url", "origin", str(repo.origin))
    assert w.run().state == "done"


def test_an_image_from_before_the_rewrite_is_given_the_bundle_of_its_own_history(
    repo: Rewritten, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Going back by hand across the rewrite: main's bundles need a newer image, and the image's own is off main.

    FALSIFIER: offer it main's bundles only and the seat waits for a bundle that will never be published.
    """
    repo.hold_the_old_commits()
    ctx = repo.ctx()
    ctx.rings = lambda: []
    for stamp, sha in ((EARLIER, repo.skills_old), (LATER, repo.skills)):
        ctx.store.insert_release({"release_id": f"bnd-{stamp}-{sha[:8]}", "kind": "bundle", "artifact_name": bundles.TASKS,
                                  "artifact_version": f"{stamp}-{sha[:8]}", "ss_console_sha": sha})  # fmt: skip
    ctx.store.releases = dict(reversed(ctx.store.releases.items()))  # newest first, as D1 answers
    floors = {repo.image_old: repo.skills_old, repo.image: repo.skills}
    monkeypatch.setattr(ordering, "bundle_floor", lambda _run, _repo, sha: floors.get(sha))
    monkeypatch.setattr(ordering, "base_commit", lambda _run, _repo, sha: sha)
    align = artifact_tick.bundle_align_for(ctx, True)
    assert align is not None
    for image, bundle in floors.items():
        rel, why = align.choose(image)
        assert rel and rel["ss_console_sha"] == bundle, why
