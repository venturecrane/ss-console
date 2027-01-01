"""CI coverage conformance (#1688) — the forcing-function culture applied to
the CI wiring itself.

The 2026-07-04 strategic review found five bin/tests suites (including the
skill-frontmatter gate and the seat-timezone regression test), the per-skill
pre_run tests, the migration tests, and templates/tests running NOWHERE in CI:
the workflow's pytest invocation was a hand-named list and its `paths:` filter
omitted whole directories, so a regression in those areas merged green.

This test pins the contract so the gap cannot silently reopen:

  1. Every ``test_*.py`` under ``operator/`` (excluding ``connectors/``,
     which the workflow's dedicated per-connector-venv conformance step
     covers) must fall under exactly one directory of one `substrate-tests`
     part.
  2. Every test file's path must be matched by at least one entry in
     ``.github/operator-substrate-paths.txt`` — otherwise a change to that
     area does not make the job run its suites. (Until 2026-09-09 this list
     was the workflow's ``on.pull_request.paths`` filter. It moved into the
     job because operator-substrate became a REQUIRED check on main, and a
     path-filtered workflow reports nothing on the PRs it skips, which
     strands them at "Expected". The matcher is imported from the detect
     script so this test and the workflow cannot disagree about a path.)
  3. The list must keep covering the mechanism itself (workflow, list, script),
     and the workflow must NOT regrow a trigger path filter.
  3b. Every step after the detect step must be gated on its output, except
     the final "nothing changed" report; an ungated heavy step would run on
     every PR, a gated report step would leave the job silent.
  4. ``operator/pytest.ini``'s ``testpaths`` must equal the workflow's pytest
     directories, so a bare local ``pytest`` runs exactly what CI runs. Drift
     here (found 2026-08-09: testpaths listed 3 of the 10 CI directories)
     means the local suite is quietly a subset and the gap surfaces on a red
     PR instead of on the developer's machine.

Stdlib + PyYAML only (the workflow's bare env installs exactly pytest+pyyaml,
and this file runs inside that env).
"""

from __future__ import annotations

import configparser
import importlib.util
import itertools
import json
import re
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

OPERATOR_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = OPERATOR_DIR.parent
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "operator-substrate.yml"
PATHS_FILE = REPO_ROOT / ".github" / "operator-substrate-paths.txt"
DETECT_SCRIPT = OPERATOR_DIR / "bin" / "substrate-paths-changed.py"
PYTEST_INI_PATH = OPERATOR_DIR / "pytest.ini"

# The detect script owns the matcher and the list loader; import them so the
# test's notion of "which files run the suites" is the workflow's, not a copy.
_spec = importlib.util.spec_from_file_location("substrate_paths_changed", DETECT_SCRIPT)
assert _spec is not None and _spec.loader is not None
_detect = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_detect)

DETECT_STEP_NAME = "Detect substrate-relevant changes"
SKIP_STEP_NAME = "No substrate paths changed"
GUARD = "steps.changes.outputs.relevant == 'true'"

# Directories whose tests are deliberately NOT part of the bare pytest step.
# connectors/ runs in the workflow's per-connector uv-venv conformance step
# (real installed artifact + live stdio MCP), never in the bare env.
# runners/ (ss#2613, the task runner) runs in its own job, `runner` (since
# 2026-11-04, in parallel with `substrate`), in its own uv venv for the same
# reason: it installs the connector client and needs its deps.
# hermes-smd-overlay/ (the seat runtime, in-tree since the 2026-10-22 fold, ADR
# 0095) runs as its own job, `overlay`: the seat interpreter, its own venv and
# the pinned Hermes source; test_overlay_job_runs_the_seat_runtime_suite pins it.
PYTEST_EXEMPT_TOPDIRS = {"connectors", "runners", "hermes-smd-overlay"}

# Cache/build dirs that legitimately contain no first-class tests. `.venv` is
# here because operator/'s own test instructions create one at operator/.venv,
# and site-packages ships thousands of third-party `test_*.py` files — so
# following the documented setup made this conformance check fail locally with a
# list of matplotlib and jsonschema tests. CI never sees it (it pip-installs into
# the runner's system Python), which is exactly why it went unnoticed. Added
# 2026-09-11, same shape as the `**/.venv/**` ignore added to eslint.config.js.
IGNORED_PARTS = {".pytest_cache", ".ruff_cache", "__pycache__", ".rendered", "node_modules", ".venv"}


def _load_workflow() -> dict:
    with WORKFLOW_PATH.open() as f:
        return yaml.safe_load(f)


def _on_block(wf: dict) -> dict:
    # PyYAML parses the bare `on:` key as boolean True.
    on = wf.get("on") or wf.get(True)
    assert on is not None, "workflow has no `on:` block"
    return on


def _trigger_paths(wf: dict) -> list[str]:
    """The substrate path list. Named for what it used to be (the trigger
    filter); it now lives in PATHS_FILE and gates the job's steps instead."""
    del wf  # kept for call-site symmetry; the list no longer lives in the workflow
    return _detect.load_patterns(PATHS_FILE)


def _pytest_parts(wf: dict) -> list[list[str]]:
    """The directories each part of the `substrate-tests` matrix runs, read from the
    matrix the pytest step takes its arguments from."""
    job = wf["jobs"]["substrate-tests"]
    (step,) = [s for s in job["steps"] if "-m pytest" in s.get("run", "")]
    assert step.get("working-directory") == "operator"
    assert step["env"]["SUITES"] == "${{ matrix.suites }}"
    assert 'read -ra suites <<< "$SUITES"' in step["run"] and '-m pytest "${suites[@]}" ' in step["run"]
    return [str(part["suites"]).split() for part in job["strategy"]["matrix"]["include"]]


def _pytest_dirs(wf: dict) -> list[str]:
    """Every directory the workflow's pytest parts run."""
    return [d for part in _pytest_parts(wf) for d in part]


def _matches(pattern: str, path: str) -> bool:
    """The detect script's matcher, not a copy of it."""
    return _detect.matches(pattern, path)


def _operator_test_files() -> list[Path]:
    out = []
    for p in OPERATOR_DIR.rglob("test_*.py"):
        rel = p.relative_to(OPERATOR_DIR)
        if IGNORED_PARTS.intersection(rel.parts):
            continue
        out.append(rel)
    return sorted(out)


def test_every_test_file_is_run_by_exactly_one_pytest_part() -> None:
    """Falsifier: a suite left out of every part would run nowhere and merge green;
    one named twice, or a directory inside another part's, would run twice."""
    wf = _load_workflow()
    invoked = _pytest_dirs(wf)
    assert all(_pytest_parts(wf)), "a part with no directories would run nothing"
    uncovered, doubled = [], []
    for rel in _operator_test_files():
        top = rel.parts[0]
        if top in PYTEST_EXEMPT_TOPDIRS:
            continue
        posix = rel.as_posix()
        runs = sum(posix == d or posix.startswith(d.rstrip("/") + "/") for d in invoked)
        if runs == 0:
            uncovered.append(posix)
        elif runs > 1:
            doubled.append(posix)
    assert not uncovered, (
        "test files not run by any part (add their dir to the lightest part of "
        f"`substrate-tests` in {WORKFLOW_PATH.name}): {uncovered}"
    )
    assert not doubled, f"test files run by two directories of `substrate-tests`: {doubled}"


def test_pytest_ini_testpaths_match_the_ci_invocation() -> None:
    cfg = configparser.ConfigParser()
    cfg.read(PYTEST_INI_PATH)
    testpaths = cfg["pytest"]["testpaths"].split()
    invoked = _pytest_dirs(_load_workflow())
    assert sorted(testpaths) == sorted(invoked), (
        "operator/pytest.ini testpaths and the workflow's pytest arguments have "
        f"drifted. testpaths-only: {sorted(set(testpaths) - set(invoked))}; "
        f"workflow-only: {sorted(set(invoked) - set(testpaths))}"
    )


def test_every_test_file_area_triggers_the_workflow() -> None:
    wf = _load_workflow()
    paths = _trigger_paths(wf)
    untriggered = []
    for rel in _operator_test_files():
        repo_rel = f"operator/{rel.as_posix()}"
        if not any(_matches(pat, repo_rel) for pat in paths):
            untriggered.append(repo_rel)
    assert not untriggered, (
        f"test files whose changes would NOT run the substrate suites (extend {PATHS_FILE.name}): {untriggered}"
    )


# Folders of operator/ whose change runs no suite here, each with why. Anything else must be on a path list.
NO_SUITE = {
    "assessment-eval": "TypeScript, run by the repo's own vitest and tsc",
    "bundles": "a page",
    "fleet": "which seats run which release: read by the release workflows, pinned in tests/ and bin/tests",
    "grading": "dated grading runs and their rubric",
    "observability": "pages",
    "references": "pages",
    "ops-machine": "the workspace's image and settings: ops-image.yml builds and boots it; its programs are listed one by one",
}


def _unlisted(folders: dict[str, str], patterns: list[str]) -> list[str]:
    """Folders of operator/ (each with one file of it) that no pattern takes and nothing excuses."""
    return [f for f, one in folders.items() if f not in NO_SUITE and not any(_matches(p, one) for p in patterns)]


def test_every_folder_is_on_a_path_list_or_excused() -> None:
    """A folder that moves keeps its suites: on 2026-12-30 three became operator/document_deliverables, and a list
    that still said only the old names would have run none of them on a change to the new one."""
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", "operator"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    folders = {p.split("/")[1]: p for p in tracked if p.count("/") > 1}
    patterns = _detect.load_patterns(PATHS_FILE)
    assert len(folders) > 20 and "document_deliverables" in folders
    assert _unlisted(folders, patterns) == []
    assert set(NO_SUITE) <= set(folders), "an excuse for a folder that is gone"
    # FALSIFIER: the same folders on the list as it was before the move, and a folder nobody listed.
    before = [p for p in patterns if "document_deliverables" not in p]
    assert _unlisted(folders, before) == ["document_deliverables"]
    assert _unlisted({"brand_new": "operator/brand_new/a.py"}, patterns) == ["brand_new"]


def test_path_list_covers_the_mechanism_itself() -> None:
    paths = _trigger_paths(_load_workflow())
    for repo_rel in (
        ".github/workflows/operator-substrate.yml",
        ".github/operator-substrate-paths.txt",
        ".github/operator-artifact-paths.txt",
        ".github/operator-bundle-paths.txt",
        "operator/bin/substrate-paths-changed.py",
    ):
        assert any(_matches(p, repo_rel) for p in paths), (
            f"{repo_rel} is part of the substrate gate and must be in {PATHS_FILE.name}, "
            "so a change to the mechanism runs the mechanism"
        )


def test_workflow_has_no_trigger_path_filter() -> None:
    # A required check must report on every PR. `paths:` or `paths-ignore:`
    # under pull_request would skip the workflow entirely on some PRs, and a
    # skipped required check strands the PR at "Expected". The path decision
    # belongs to the detect step, never to the trigger.
    on = _on_block(_load_workflow())
    pr = on.get("pull_request")
    assert "pull_request" in on, "workflow must trigger on pull_request"
    if isinstance(pr, dict):
        assert "paths" not in pr and "paths-ignore" not in pr, (
            "operator-substrate is a required check; move any path decision into "
            f"{PATHS_FILE.name}, never back onto the trigger"
        )
    assert "push" in on and "main" in (on["push"] or {}).get("branches", []), (
        "workflow must also run on push to main so main itself is proven"
    )


def test_every_suite_step_is_gated_on_the_detect_step() -> None:
    jobs = _load_workflow()["jobs"]
    for job_name in ("substrate-checks", "substrate-tests", "runner-half"):
        assert job_name in jobs, f"operator-substrate.yml has no `{job_name}` job"
        _assert_gated_on_the_detect_step(jobs[job_name]["steps"])


def _assert_gated_on_the_detect_step(steps: list[dict]) -> None:
    names = [s.get("name") for s in steps]
    assert DETECT_STEP_NAME in names, f"missing the '{DETECT_STEP_NAME}' step"
    detect_idx = names.index(DETECT_STEP_NAME)
    detect = steps[detect_idx]
    assert detect.get("id") == "changes"
    assert "substrate-paths-changed.py" in (detect.get("run") or "")
    assert names[-1] == SKIP_STEP_NAME, "the last step must be the legible skip report"
    assert steps[-1].get("if") == "steps.changes.outputs.relevant != 'true'"
    ungated = [s.get("name") for s in steps[detect_idx + 1 : -1] if (s.get("if") or "").strip() != GUARD]
    assert not ungated, (
        f"steps after the detect step must carry `if: {GUARD}` so an unrelated PR does not run the suites: {ungated}"
    )
    # And the steps before it are exactly the checkout, with full history so
    # base...head resolves.
    assert names[:detect_idx] == ["Checkout"], names[:detect_idx]
    assert (steps[0].get("with") or {}).get("fetch-depth") == 0


def test_detect_script_fails_closed_and_matches_the_list(tmp_path: Path) -> None:
    patterns = _detect.load_patterns(PATHS_FILE)
    # A change under a listed dir is relevant; a docs-only change is not.
    assert _detect.relevant_paths(["operator/skills/x/pre_run.py"], patterns)
    assert not _detect.relevant_paths(["docs/reviews/x.md", "src/pages/index.astro"], patterns)
    # Exact-file patterns match only themselves.
    assert _detect.relevant_paths(["operator/ruff.toml"], patterns)
    assert not _detect.relevant_paths(["operator/ruff.toml.bak"], patterns)
    # An empty list is an error, not "nothing is relevant".
    empty = tmp_path / "empty.txt"
    empty.write_text("# nothing\n")
    try:
        _detect.load_patterns(empty)
    except ValueError:
        pass
    else:
        raise AssertionError("an empty pattern list must raise, not silently skip every suite")
    # No base sha means run everything (push to main).
    import io
    import contextlib

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _detect.main(["--base", "", "--paths", str(PATHS_FILE)])
    assert rc == 0 and "relevant=true" in buf.getvalue()
    # An unresolvable sha means run everything too.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _detect.main(["--base", "0" * 40, "--head", "HEAD", "--paths", str(PATHS_FILE)])
    assert rc == 0 and "relevant=true" in buf.getvalue()


_PATH_LITERAL = re.compile(
    r"""["'](?P<p>(?:operator/)?(?:fixtures|customers|contracts|templates|skills|verticals)/[A-Za-z0-9_./\-]+)["']"""
)


def _paths_a_test_reaches(test_file: Path) -> list[str]:
    """Repo-relative paths a substrate test opens or executes, read from its
    string literals. Not every literal is a path, so only the shapes the
    tree uses are matched (a known area, then a slash-separated tail)."""
    out = []
    for m in _PATH_LITERAL.finditer(test_file.read_text(encoding="utf-8")):
        lit = m.group("p")
        repo_rel = lit if lit.startswith("operator/") else f"operator/{lit}"
        out.append(repo_rel)
    return out


def test_every_path_a_substrate_test_reaches_triggers_the_workflow() -> None:
    """2026-09-10 review, top action item 4. `operator/tests/test_closeout_seed.py`
    executes a script under `operator/fixtures/` by subprocess, and that
    directory was not in the list: a fixture-only PR reported "No substrate
    paths changed" and merged green, while the break surfaced on the next
    unrelated PR. The test-file check above cannot see this; this one walks
    each substrate test for the paths it reaches."""
    paths = _trigger_paths(_load_workflow())
    untriggered = []
    for rel in _operator_test_files():
        if rel.parts[0] in PYTEST_EXEMPT_TOPDIRS:
            continue
        for reached in _paths_a_test_reaches(OPERATOR_DIR / rel):
            if not any(_matches(pat, reached) for pat in paths):
                untriggered.append(f"{rel.as_posix()} -> {reached}")
    assert not untriggered, (
        "substrate tests reach paths whose change would NOT run the suites "
        f"(extend {PATHS_FILE.name}): {sorted(set(untriggered))}"
    )
    # The instrument must see the case it exists for.
    seed = OPERATOR_DIR / "tests" / "test_closeout_seed.py"
    assert any(p.startswith("operator/fixtures/") for p in _paths_a_test_reaches(seed)), (
        "the closeout seed test no longer references operator/fixtures/; re-check the matcher"
    )


def test_connector_tests_are_covered_by_the_conformance_step_trigger() -> None:
    # connectors/ is pytest-exempt above, so pin its trigger path explicitly:
    # if it left the filter, connector regressions would merge green too.
    wf = _load_workflow()
    assert any(_matches(p, "operator/connectors/smokeball/server.py") for p in _trigger_paths(wf))


_half_spec = importlib.util.spec_from_file_location("runner_half", OPERATOR_DIR / "bin" / "runner-half.py")
assert _half_spec is not None and _half_spec.loader is not None
_runner_half = importlib.util.module_from_spec(_half_spec)
_half_spec.loader.exec_module(_runner_half)


def test_runner_tests_are_covered_by_their_own_step_and_trigger() -> None:
    """runners/ is pytest-exempt above (ss#2613). Since 2026-11-04 the task
    runner suite is its own job, so its run no longer stretches the `substrate`
    wall clock; since 2026-11-21 it runs as two halves (`runner-half`, a
    two-cell matrix). Pin the trigger path, the halves' gating shape, the
    seat-identical install, the parallel run over the half's files, and that
    the suite left `substrate` (two copies would run it twice)."""
    wf = _load_workflow()
    assert any(_matches(p, "operator/runners/tasks/tasks/medchron/work_kind.py") for p in _trigger_paths(wf))
    job = wf["jobs"].get("runner-half")
    assert job, "operator-substrate.yml has no `runner-half` job"
    assert job["strategy"]["matrix"]["half"] == [1, 2], "two halves, numbered as bin/runner-half.py numbers them"
    assert job["strategy"].get("fail-fast") is False, "a failing half must not cancel the other"
    assert _runner_half.HALVES == 2
    steps = job["steps"]
    names = [s.get("name") for s in steps]
    assert names[:2] == ["Checkout", DETECT_STEP_NAME], names[:2]
    assert steps[1].get("id") == "changes"
    assert names[-1] == SKIP_STEP_NAME and steps[-1].get("if") == "steps.changes.outputs.relevant != 'true'"
    ungated = [s.get("name") for s in steps[2:-1] if (s.get("if") or "").strip() != GUARD]
    assert not ungated, f"runner-half steps must carry `if: {GUARD}`: {ungated}"
    pytest_step = next(s for s in steps if "-m pytest" in (s.get("run") or ""))
    assert str((pytest_step.get("env") or {}).get("HALF")) == "${{ matrix.half }}"
    runs = "\n".join(s.get("run") or "" for s in steps)
    for needle in (
        "./runners/tasks",
        'python3 bin/runner-half.py "$HALF"',
        '"${files[@]}"',
        "--require-hashes -r requirements/jobs.txt",
        "-c runners/tasks/pyproject.toml",
        "--numprocesses=4 --dist=loadfile",
        "bin/goldens/wire-census.py",
    ):
        assert needle in runs, f"the runner-half job's run text is missing {needle!r}"
    # The runner conftest subclasses xdist's LoadFileScheduling (a private
    # _split_scope), so both suites install one pinned version.
    substrate_text = "\n".join(s.get("run") or "" for s in wf["jobs"]["substrate-tests"]["steps"])
    pins = {m for t in (runs, substrate_text) for m in re.findall(r"pytest-xdist==(\S+)", t)}
    assert len(pins) == 1, f"pytest-xdist must be pinned, to one version, in both suites: {pins}"
    assert "pytest-xdist==" in runs and "pytest-xdist==" in substrate_text
    assert not [d for d in _pytest_dirs(wf) if d.startswith("runners")], (
        "the jobs runner suite moved to the `runner-half` jobs; `substrate-tests` must not run it too"
    )


def _runner_pytest_python_files() -> list[str]:
    """`python_files` as pytest itself resolves it for the runner's config
    (`-c runners/tasks/pyproject.toml`, as CI passes it), defaults included."""
    from _pytest.config import Config

    cfg = Config.fromdictargs(
        {}, ["-c", str(OPERATOR_DIR / "runners" / "tasks" / "pyproject.toml"), "-p", "no:cacheprovider"]
    )
    return list(cfg.getini("python_files"))


def _pytest_collects(name: str, patterns: list[str]) -> bool:
    from _pytest.pathlib import fnmatch_ex

    return any(fnmatch_ex(pat, name) for pat in patterns)


def test_the_runner_halves_cover_every_runner_test_file_exactly_once() -> None:
    """Falsifier: a file in neither half would run nowhere and merge green; a
    file in both would run twice. The halves are read from the script the
    workflow calls; the whole is every file pytest's OWN `python_files` setting
    collects (not the script's patterns restated), so a `foo_test.py` that the
    script missed would show here."""
    patterns = _runner_pytest_python_files()
    assert _runner_half.python_files() == patterns, "runner-half.py reads a different python_files than pytest"
    every = sorted(
        p.relative_to(OPERATOR_DIR).as_posix()
        for p in (OPERATOR_DIR / "runners" / "tasks" / "tests").rglob("*.py")
        if not IGNORED_PARTS.intersection(p.parts) and _pytest_collects(p.name, patterns)
    )
    halves = [_runner_half.files_in(h) for h in range(1, _runner_half.HALVES + 1)]
    assert all(halves), "a half with no files would run nothing"
    flat = [f for h in halves for f in h]
    assert len(flat) == len(set(flat)), "a test file is in both halves"
    assert sorted(flat) == every, sorted(set(every) ^ set(flat))


def test_a_foo_test_py_file_is_assigned_a_half(tmp_path: Path) -> None:
    """pytest collects `*_test.py` by default; the split must too."""
    tests = tmp_path / "runners" / "tasks" / "tests"
    tests.mkdir(parents=True)
    for name in ("x_test.py", "test_y.py", "helper.py"):
        (tests / name).write_text("", encoding="utf-8")
    got = _runner_half.runner_test_files(tests, root=tmp_path)
    assert got == ["runners/tasks/tests/test_y.py", "runners/tasks/tests/x_test.py"], got
    assert _runner_half.half_of("runners/tasks/tests/x_test.py", []) in (1, 2)


def test_the_matrix_files_spread_by_the_runner_conftest_exist() -> None:
    """runners/tasks/tests/spread-files.txt names the matrix files the runner
    conftest spreads one cell per worker; a renamed file would silently fall
    back to one worker, and two in one half would undo the split (one since
    2026-12-12, when the chronology lifecycle matrix went with its run)."""
    files = _runner_half.spread_files()
    assert files, files
    for f in files:
        assert (OPERATOR_DIR / f).is_file(), f
    halves = [_runner_half.half_of(f) for f in files]
    assert len(set(halves)) == min(len(files), 2), "the matrix files must sit in different halves"


#: Each required check that only reads the jobs it waits on, and the variable each
#: job's result reaches its script by.
SUMMARIES = {
    "runner": {"runner-half": "HALVES"},
    "substrate": {"substrate-checks": "CHECKS", "substrate-tests": "TESTS"},
}


def _summary_step(check: str) -> dict:
    jobs = _load_workflow()["jobs"]
    job, waits_on = jobs[check], SUMMARIES[check]
    assert job.get("needs") == list(waits_on), f"the `{check}` check must wait on every one of its jobs"
    assert sorted(waits_on) == sorted(j for j in jobs if j.startswith(f"{check}-")), f"a `{check}-` job nobody reads"
    assert job.get("if") == "always()", f"`{check}` must run when a job it reads failed, was skipped or was cancelled"
    assert "name" not in job, f"the job's check name must stay `{check}`, the required check"
    assert "strategy" not in job
    (step,) = job["steps"]
    assert step.get("env") == {var: f"${{{{ needs.{needed}.result }}}}" for needed, var in waits_on.items()}
    assert "if" not in step
    return step


@pytest.mark.parametrize("check", sorted(SUMMARIES))
def test_a_required_summary_is_green_only_when_every_job_it_reads_succeeded(check: str, tmp_path: Path) -> None:
    """The summary's own script, run with every result GitHub can hand it for each
    job it reads: only all `success` passes. Falsifier: a skipped or cancelled job
    that read as green would let a PR whose suite never ran merge."""
    script = tmp_path / "summary.sh"
    script.write_text(_summary_step(check)["run"], encoding="utf-8")
    variables = list(SUMMARIES[check].values())
    for results in itertools.product(("success", "failure", "cancelled", "skipped", ""), repeat=len(variables)):
        env = {"PATH": "/usr/bin:/bin", **dict(zip(variables, results, strict=True))}
        got = subprocess.run(["bash", "-e", str(script)], env=env, capture_output=True, text=True, check=False)  # noqa: S603 - a fixed bash over the workflow's own step
        assert (got.returncode == 0) == (set(results) == {"success"}), (results, got.stdout)


def test_a_failing_part_does_not_cancel_the_others() -> None:
    jobs = _load_workflow()["jobs"]
    parts = jobs["substrate-tests"]["strategy"]
    assert parts.get("fail-fast") is False
    numbers = [part["part"] for part in parts["matrix"]["include"]]
    assert numbers == list(range(1, len(numbers) + 1))
    assert jobs["substrate-tests"]["name"].endswith(f"of {len(numbers)}"), "the name says how many parts there are"


def test_every_detect_step_reads_the_queue_base_on_merge_group() -> None:
    """A merge-queue run carries no pull_request base, so a detect step that
    reads only `pull_request.base.sha` fails closed there and runs every suite.
    Each job's detect step must read `merge_group.base_sha` first and
    `merge_group.head_sha` for the head. Falsifier: drop it in one job and that
    job is back to 21 minutes on every queued PR. It must never read
    `github.event.before`, which a push carries: `push: main` must keep
    failing closed, the gate before the image build."""
    jobs = _load_workflow()["jobs"]
    for job_name in ("substrate-checks", "substrate-tests", "runner-half", "overlay", "overlay-e2e"):
        assert job_name in jobs, f"operator-substrate.yml has no `{job_name}` job"
        detect = [s for s in jobs[job_name]["steps"] if s.get("id") == "changes"]
        assert len(detect) == 1, f"{job_name}: expected exactly one `changes` step"
        run = detect[0].get("run") or ""
        assert re.search(r"github\.event\.merge_group\.base_sha \|\|\s*github\.event\.pull_request\.base\.sha", run), (
            f"{job_name}: the detect step must read merge_group.base_sha before pull_request.base.sha"
        )
        assert "github.event.merge_group.head_sha ||" in run, (
            f"{job_name}: the detect step must read merge_group.head_sha"
        )
        assert "github.event.before" not in run, f"{job_name}: push must carry no base (fails closed)"


GOLDENS_BASE_SHA = "${{ github.event.pull_request.base.sha || github.event.merge_group.base_sha }}"
GOLDENS_BASE_LINE = 'GOLDENS_BASE="$(git merge-base "${BASE_SHA:-HEAD}" HEAD)"'


def test_the_golden_readers_take_the_goldens_jobs_base() -> None:
    """The golden readers (golden_diff.reviewed) tell a change's own allowed
    entries from inherited ones by GOLDENS_BASE. Falsifier: a pytest step that
    leaves it unset reads `git merge-base origin/main HEAD`, which in a merge
    group with a PR ahead is main, not the queue parent the `goldens` job uses,
    so the PR ahead's entry excuses this PR's unreviewed change. A push to main
    has neither sha, falls back to HEAD and honours no entry."""
    jobs = _load_workflow()["jobs"]
    for job_name in ("substrate-tests", "runner-half"):
        steps = [
            s
            for s in jobs[job_name]["steps"]
            if "-m pytest" in (s.get("run") or "") and s.get("working-directory") == "operator"
        ]
        assert steps, f"{job_name}: no pytest step from operator/"
        for step in steps:
            where = f"{job_name}/{step.get('name')}"
            assert (step.get("env") or {}).get("BASE_SHA") == GOLDENS_BASE_SHA, where
            run = step["run"]
            assert GOLDENS_BASE_LINE in run and "export GOLDENS_BASE" in run, where
            assert run.index("export GOLDENS_BASE") < run.index("-m pytest"), f"{where}: export it before pytest runs"


def test_overlay_job_runs_the_seat_runtime_suite() -> None:
    """ADR 0095 (2026-10-22): the seat runtime is operator/hermes-smd-overlay and
    its suite runs as the `overlay` job. hermes-smd-overlay is pytest-exempt
    above, so pin here what makes that exemption honest: the job exists, is
    gated the way `substrate` is (detect step, every suite step guarded, a
    legible skip report last), runs pytest FROM the overlay directory on the
    seat interpreter, fetches Hermes at the sha the image installs (read from
    the Dockerfile, not typed), and a change under the overlay triggers it."""
    wf = _load_workflow()
    assert any(_matches(p, "operator/hermes-smd-overlay/shared/heartbeat.py") for p in _trigger_paths(wf))
    job = wf["jobs"].get("overlay")
    assert job, "operator-substrate.yml has no `overlay` job"
    steps = job["steps"]
    names = [s.get("name") for s in steps]
    assert names[:2] == ["Checkout", DETECT_STEP_NAME], names[:2]
    assert steps[1].get("id") == "changes"
    assert names[-1] == SKIP_STEP_NAME and steps[-1].get("if") == "steps.changes.outputs.relevant != 'true'"
    ungated = [s.get("name") for s in steps[2:-1] if (s.get("if") or "").strip() != GUARD]
    assert not ungated, f"overlay job steps must carry `if: {GUARD}`: {ungated}"
    pytest_steps = [
        s
        for s in steps
        if "-m pytest" in (s.get("run") or "") and s.get("working-directory") == "operator/hermes-smd-overlay"
    ]
    assert len(pytest_steps) == 1, "exactly one pytest step runs from operator/hermes-smd-overlay"
    runs = "\n".join(s.get("run") or "" for s in steps)
    assert "uv venv --python 3.14" in runs, "the overlay suite runs on the Hermes venv interpreter (3.14)"
    assert "ARG HERMES_UPSTREAM_SHA" in runs and "NousResearch/hermes-agent" in runs, (
        "the pinned Hermes must be read from the Dockerfile and fetched from upstream"
    )
    assert "HERMES_AGENT_SRC=" in runs
    assert "operator/requirements/compile.sh" in runs and "hermes-overlay.txt" in runs, (
        "the overlay job must prove hermes-overlay.txt is current (compile.sh no-diff)"
    )


def test_overlay_e2e_job_runs_the_harness_at_the_image_pin() -> None:
    """ss W3: `overlay-e2e` runs operator/hermes-smd-overlay/tests_e2e against the
    pinned Hermes. Pin what makes it an instrument rather than a decoration: it
    is gated like `overlay` (detect step, every later step guarded, the scope
    summary allowed to run after a failure, a legible skip report last); the
    Hermes sha comes from the Dockerfile's ARG HERMES_UPSTREAM_SHA, never typed,
    and a dispatch override is accepted only as a full 40-hex commit; Hermes is
    installed with its [mcp,anthropic] extras on the seat interpreter; the harness runs
    from the overlay directory with -x and a per-test timeout; and the workflow
    can be dispatched with a candidate sha."""
    wf = _load_workflow()
    job = wf["jobs"].get("overlay-e2e")
    assert job, "operator-substrate.yml has no `overlay-e2e` job"
    steps = job["steps"]
    names = [s.get("name") for s in steps]
    assert names[:2] == ["Checkout", DETECT_STEP_NAME], names[:2]
    assert (steps[0].get("with") or {}).get("fetch-depth") == 0
    assert steps[1].get("id") == "changes"
    assert names[-1] == SKIP_STEP_NAME and steps[-1].get("if") == "steps.changes.outputs.relevant != 'true'"
    summary_guard = f"always() && {GUARD}"
    ungated = [s.get("name") for s in steps[2:-1] if (s.get("if") or "").strip() not in (GUARD, summary_guard)]
    assert not ungated, f"overlay-e2e steps must carry `if: {GUARD}`: {ungated}"

    pin = next((s for s in steps if s.get("id") == "pin"), None)
    assert pin is not None, "overlay-e2e must resolve the Hermes sha in a step with id `pin`"
    pin_run = pin.get("run") or ""
    assert "ARG HERMES_UPSTREAM_SHA" in pin_run and "operator/templates/Dockerfile" in pin_run, (
        "the Hermes sha must be read from the Dockerfile's ARG, not typed into the workflow"
    )
    assert "[0-9a-f]{40}" in pin_run, "a dispatch override must be validated as a 40-hex commit"
    assert "hermes_sha" in str((pin.get("env") or {}).get("CANDIDATE", ""))

    runs = "\n".join(s.get("run") or "" for s in steps)
    assert "NousResearch/hermes-agent" in runs and "steps.pin.outputs.sha" in str(steps), (
        "Hermes must be fetched from upstream at the resolved sha"
    )
    assert "HERMES_AGENT_SRC=" in runs, "the harness skips without HERMES_AGENT_SRC"
    assert "uv venv --python 3.14" in runs, "the harness runs on the Hermes venv interpreter (3.14)"
    assert '[mcp,anthropic]"' in runs and "hermes-smd-overlay[e2e]" in runs, (
        "Hermes needs its anthropic extra: the seat adapter (anthropic_messages) imports the SDK"
    )
    harness = [
        s
        for s in steps
        if "-m pytest tests_e2e" in (s.get("run") or "") and s.get("working-directory") == "operator/hermes-smd-overlay"
    ]
    assert len(harness) == 1, "exactly one step runs tests_e2e from operator/hermes-smd-overlay"
    assert "-x" in harness[0]["run"] and "--timeout=" in harness[0]["run"]

    on = _on_block(wf)
    dispatch = on.get("workflow_dispatch") or {}
    hermes_input = (dispatch.get("inputs") or {}).get("hermes_sha")
    assert hermes_input is not None, "workflow_dispatch must accept a hermes_sha candidate"
    assert hermes_input.get("required") is False, "a blank hermes_sha runs at the Dockerfile pin"


# -- the release controller (ADR 0096) ----------------------------------------------------

RELEASE_TICK_PATH = REPO_ROOT / ".github" / "workflows" / "release-tick.yml"
DEPLOY_PATH = REPO_ROOT / ".github" / "workflows" / "deploy.yml"
RINGS_PATH = OPERATOR_DIR / "fleet" / "rings.yaml"
FLEET_RELEASE_ENVIRONMENT = "fleet-release"


def _job_runs(job: dict) -> str:
    return "\n".join(s.get("run") or "" for s in job.get("steps") or [])


def _ringed_seats() -> list[str]:
    doc = yaml.safe_load(RINGS_PATH.read_text(encoding="utf-8")) or {}
    return [seat for ring in doc.get("rings") or [] for seat in ring.get("seats") or []]


def test_release_tick_installs_every_tool_a_seat_render_needs() -> None:
    """The tick renders each seat's fly.toml with operator/bin/lib/render-fly-toml.sh,
    which calls `uv run --with pyyaml`. The first live tick (2026-10-26) ran on a
    runner without uv: every render failed and the tick halted at ring 0 as
    tooling_error. The unit tests stub the renderer, so only this pin catches it."""
    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    steps = wf["jobs"]["tick"]["steps"]
    uses = [str(s.get("uses") or "") for s in steps]
    names = [str(s.get("name") or "") for s in steps]
    assert any(u.startswith("astral-sh/setup-uv@") for u in uses), "the tick job must set up uv"
    assert names.index("Set up uv") < names.index("Tick"), "uv must be installed before the tick runs"


def test_release_tick_checks_out_full_history_for_the_latest_resolution() -> None:
    """`fleet release latest --tick` keeps only image releases whose commit is an
    ancestor of main (cli._built_from_main, `git merge-base --is-ancestor`). On a
    shallow clone any commit but main's head is missing, git exits 128, and every
    tick halts as a tooling error once main has moved (run 40362697118)."""
    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    checkout = next(s for s in wf["jobs"]["tick"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert (checkout.get("with") or {}).get("fetch-depth") == 0, "the tick needs main's full history"


def test_release_tick_runs_protected_serialized_and_on_schedule() -> None:
    """The tick reads the per-app Fly tokens, so it runs only in the protected
    environment, on main, one at a time, and on a schedule plus build completion."""
    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    on = _on_block(wf)
    assert (on.get("schedule") or [{}])[0].get("cron"), "release-tick must run on a schedule"
    # Deploy's publish jobs dispatch the tick the moment an artifact exists (test
    # below); a completion trigger on top only replaced the pending run in the
    # kind of work and left cancelled runs behind (four on 2026-11-05, 03:01 to 03:38Z).
    assert "workflow_run" not in on, "the tick is started by Deploy's publish jobs, not by Deploy's completion"
    assert "workflow_dispatch" in on
    concurrency = wf.get("concurrency") or {}
    assert concurrency.get("group") and concurrency.get("cancel-in-progress") is False, (
        "ticks must never overlap, and a running tick must never be cancelled mid-deploy"
    )
    job = wf["jobs"]["tick"]
    assert job.get("environment") == FLEET_RELEASE_ENVIRONMENT
    assert "refs/heads/main" in str(job.get("if")), "a tick runs only from main"
    runs = _job_runs(job)
    assert "--tick" in runs and "operator/bin/fleet" in runs


def test_the_scheduled_tick_runs_latest_so_skills_releases_roll_too() -> None:
    """Skills releases are stepped only by a `latest` tick (cli.cmd_release_tick):
    a tick for a named image release steps that image alone. Until 2026-10-28 no
    tick stepped skills at all, and five published skills releases reached no
    seat. FALSIFIER: default the workflow's release to a fixed id and this fails.
    That the `latest` tick steps skills (and in what order) is proven by running
    it: test_fleet_tick.py::test_a_latest_tick_gives_client_rings_every_release_before_the_last_ring."""
    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    job = wf["jobs"]["tick"]
    assert job["env"]["RELEASE"] == "${{ inputs.release || 'latest' }}", "a scheduled tick must run `latest`"
    assert _on_block(wf)["workflow_dispatch"]["inputs"]["release"]["default"] == "latest"
    assert 'release "$RELEASE" --tick' in _job_runs(job)


def test_the_urgent_one_seat_release_offers_every_ringed_seat_and_nothing_else() -> None:
    """The dispatch dropdown is the only way to name a seat from a phone. A seat
    added to rings.yaml without a line here could not get an urgent fix; a stale
    line names a seat that no longer exists."""
    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    seat = _on_block(wf)["workflow_dispatch"]["inputs"]["seat"]
    assert seat.get("type") == "choice" and seat.get("default") == "none"
    assert seat["options"][0] == "none"
    assert sorted(seat["options"][1:]) == sorted(_ringed_seats())


def test_the_urgent_one_seat_release_keeps_the_seat_safeguards_and_its_own_lane() -> None:
    """One seat, now, judged by its own self-test with no ssh fallback, a running
    client task waited for. It runs in a per-seat concurrency lane so it never
    queues behind a tick (the seat lease stops a double deploy)."""
    text = RELEASE_TICK_PATH.read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    runs = _job_runs(wf["jobs"]["tick"])
    urgent = runs.split('if [ "$SEAT" != "none" ]; then', 1)[1].split("\nfi\n", 1)[0]
    for flag in ('--only "$SEAT"', "--verify selftest", "--no-ssh-fallback", "--max-idle-wait"):
        assert flag in urgent, f"the urgent release must pass {flag}"
    assert "--tick" not in urgent
    group = str((wf.get("concurrency") or {}).get("group"))
    assert "release-seat-" in group and "inputs.seat" in group and "'release-tick'" in group, (
        "an urgent run needs its own lane per seat; every tick shares one"
    )


def test_release_automation_never_forces_a_busy_seat_or_accepts_work_kind_inputs() -> None:
    for path in (RELEASE_TICK_PATH, DEPLOY_PATH):
        text = path.read_text(encoding="utf-8")
        body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        assert "--force-mid-task" not in body, f"{path.name} must never pass --force-mid-task"
        assert "--accept-kind-inputs" not in body, f"{path.name} must never pass --accept-kind-inputs"


ENABLE_GATE = "vars.FLEET_RELEASE_ENABLED == 'true'"


def test_every_job_that_enters_fleet_release_is_gated_on_the_enable_variable_at_job_level() -> None:
    """A job `if:` is evaluated before the environment is entered, so a disabled
    run never touches fleet-release, and never makes GitHub auto-create it
    without its main-only branch policy (ADR 0096). FALSIFIER: drop the variable
    from either job's `if:` and this fails."""
    gated = []
    for path in (RELEASE_TICK_PATH, DEPLOY_PATH):
        wf = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in wf["jobs"].items():
            if job.get("environment") == FLEET_RELEASE_ENVIRONMENT:
                assert ENABLE_GATE in str(job.get("if") or ""), f"{path.name} job {name} must gate on {ENABLE_GATE}"
                gated.append(name)
            else:
                assert "secrets." not in str(job) or "FLY_" not in str(job), (
                    f"{path.name} job {name} reads a Fly secret outside the fleet-release environment"
                )
    assert sorted(gated) == ["build-seat-image", "publish-bundle", "tick"]
    disabled = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))["jobs"].get("disabled") or {}
    assert disabled.get("if") == "vars.FLEET_RELEASE_ENABLED != 'true'" and "environment" not in disabled, (
        "a disabled run says why, without entering the environment"
    )


def test_release_tick_carries_one_token_per_ringed_seat_named_as_the_cli_reads_it() -> None:
    from bin.lib.fleet.fly import REGISTRY_TOKEN_ENV, seat_token_env_name

    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    job = wf["jobs"]["tick"]
    env: dict[str, str] = {}
    for step in job["steps"]:
        env.update(step.get("env") or {})
    wanted = {seat_token_env_name(f"hermes-{seat}") for seat in _ringed_seats()} | {REGISTRY_TOKEN_ENV}
    missing = sorted(name for name in wanted if env.get(name) != f"${{{{ secrets.{name} }}}}")
    assert not missing, f"release-tick.yml must pass these from the fleet-release secrets: {missing}"
    assert not any("FLY_API_TOKEN" in k for k in env), "no ambient Fly token: the CLI picks one per app"
    assert "toJSON(secrets)" not in RELEASE_TICK_PATH.read_text(encoding="utf-8")


def test_build_seat_image_job_builds_at_the_merge_from_the_protected_environment() -> None:
    wf = yaml.safe_load(DEPLOY_PATH.read_text(encoding="utf-8"))
    job = wf["jobs"].get("build-seat-image")
    assert job, "deploy.yml has no build-seat-image job"
    assert job.get("environment") == FLEET_RELEASE_ENVIRONMENT
    assert ((job.get("concurrency") or {}).get("cancel-in-progress")) is False
    steps = job["steps"]
    assert (steps[0].get("with") or {}).get("fetch-depth") == 0, "the build guard needs full history"
    detect = next(s for s in steps if s.get("id") == "changes")
    assert "substrate-paths-changed.py" in detect["run"] and "operator-substrate-paths.txt" in detect["run"]
    # ADR 0100 W3: the image list comes from image_patterns (--image), the one
    # definition base(S) reads too, never from a list the step builds itself.
    assert "--image" in detect["run"] and "grep" not in detect["run"], (
        "build-seat-image must ask substrate-paths-changed.py --image for the image path list"
    )
    build = next(s for s in steps if "fleet build" in (s.get("run") or ""))
    assert build.get("if") == "steps.changes.outputs.relevant == 'true'"
    assert '"$rc" -eq 4' in build["run"] and "HEAD..origin/main" in build["run"], (
        "exit 4 is a clean skip only when main has moved past this commit"
    )
    assert (build.get("env") or {}).get("FLY_REGISTRY_TOKEN") == "${{ secrets.FLY_REGISTRY_TOKEN }}"
    assert not any(k.startswith("FLY_DEPLOY_TOKEN__") for k in build.get("env") or {}), (
        "the build touches the registry app only; it never holds a seat token"
    )


# -- every file the seat image copies is on the image-path list ---------------------------

BUILD_PY_PATH = OPERATOR_DIR / "bin" / "lib" / "fleet" / "build.py"
FLEET_TOML_DIR = OPERATOR_DIR / ".rendered" / "_fleet"


def _image_dockerfile() -> Path:
    """The Dockerfile `fleet build` hands Fly, resolved from build.py's generated
    fly.toml (written to operator/.rendered/_fleet/), so the test parses the file
    the seat image is actually built from rather than a path typed in here."""
    m = re.search(r'^\s*dockerfile\s*=\s*"([^"]+)"', BUILD_PY_PATH.read_text(encoding="utf-8"), re.MULTILINE)
    assert m, "build.py's BUILD_TOML no longer names a dockerfile; update this test with it"
    path = (FLEET_TOML_DIR / m.group(1)).resolve()
    assert path.is_file(), f"the image Dockerfile {path} does not exist"
    return path


ARTIFACT_PATHS_FILE = REPO_ROOT / ".github" / "operator-artifact-paths.txt"
BUNDLE_PATHS_FILE = REPO_ROOT / ".github" / "operator-bundle-paths.txt"


def _image_path_patterns() -> tuple[list[str], list[str]]:
    """deploy.yml's build-seat-image list (`--image`): the substrate list minus its
    .github/ lines, minus the artifact paths. (include, exclude)."""
    return _detect.image_patterns(PATHS_FILE, ARTIFACT_PATHS_FILE)


def _is_image_path(path: str) -> bool:
    include, exclude = _image_path_patterns()
    return bool(_detect.relevant_paths([path], include, exclude))


def _dockerfile_context_sources(dockerfile: Path) -> list[str]:
    """Every build-context source of every COPY/ADD instruction. Continuation
    lines are joined; `--from=<stage>` copies read another stage, not the
    context, and are skipped; flags (`--chmod=`, `--chown=`) are dropped; both
    the shell form and the JSON-array form are parsed; the last operand is the
    destination."""
    logical: list[str] = []
    buf = ""
    for raw in dockerfile.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if not buf and (not line.strip() or line.lstrip().startswith("#")):
            continue
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        logical.append(buf + line)
        buf = ""
    if buf:
        logical.append(buf)

    sources: list[str] = []
    for instr in logical:
        parts = instr.strip().split(None, 1)
        if len(parts) < 2 or parts[0].upper() not in {"COPY", "ADD"}:
            continue
        rest = parts[1].strip()
        flags: list[str] = []
        while rest.startswith("--"):
            flag, _, rest = rest.partition(" ")
            flags.append(flag)
            rest = rest.strip()
        if any(f.startswith("--from=") for f in flags):
            continue
        operands = json.loads(rest) if rest.startswith("[") else shlex.split(rest)
        assert len(operands) >= 2, f"cannot parse {instr!r}"
        sources.extend(operands[:-1])
    return sources


def _context_files(source: str) -> list[str]:
    """The repo-relative files a COPY source pulls from the build context (the
    repo root). A directory source yields every file under it."""
    hits = sorted(REPO_ROOT.glob(source.rstrip("/"))) if any(c in source for c in "*?[") else [REPO_ROOT / source]
    out: list[str] = []
    for hit in hits:
        if hit.is_dir():
            for f in hit.rglob("*"):
                rel = f.relative_to(REPO_ROOT)
                if f.is_file() and not IGNORED_PARTS.intersection(rel.parts):
                    out.append(rel.as_posix())
        elif hit.is_file():
            out.append(hit.relative_to(REPO_ROOT).as_posix())
    return out


def test_dockerfile_source_parser_reads_every_copy_shape(tmp_path: Path) -> None:
    """The parser is the whole guard, so pin the shapes it must read."""
    df = tmp_path / "Dockerfile"
    df.write_text(
        "FROM x AS a\n"
        "COPY --from=a /src/ /opt/\n"
        "COPY --chmod=0755 operator/one.sh /app/\n"
        "COPY operator/two/ \\\n    /app/two/\n"
        "ADD operator/three.txt operator/four.txt /app/\n"
        'COPY ["operator/five.json", "/app/"]\n'
        'COPY --chown=1:1 ["operator/six.json", "/app/"]\n'
        "# COPY operator/commented/ /nowhere/\n"
        "RUN echo COPY operator/not-an-instruction /x\n",
        encoding="utf-8",
    )
    assert _dockerfile_context_sources(df) == [
        "operator/one.sh",
        "operator/two/",
        "operator/three.txt",
        "operator/four.txt",
        "operator/five.json",
        "operator/six.json",
    ]


def test_every_file_the_seat_image_copies_is_on_the_image_path_list() -> None:
    """deploy.yml's build-seat-image job builds a seat image only when a merge
    touches a path on the image list, and operator-substrate runs its suites on
    the same list. A file the Dockerfile COPYs that no pattern matches can change
    on main with no image built and no suite run, and no seat runs the change
    until some unrelated substrate merge. Found 2026-10-27: operator/roles/ (the
    ADR 0093 role policy layer) and operator/npm/clio-mcp/ were both copied into
    the image and both off the list. Every context file every COPY/ADD reaches
    must match, by the detect script's own matcher.

    ADR 0100 W3: or be a declared ARTIFACT path (.github/operator-artifact-paths.txt).
    The image still COPYs operator/skills/ as the seed a seat with no pointer
    runs, but a skills change ships as a skills release, not an image, so a COPY
    source on the artifact list is covered by its artifact's own publisher."""
    dockerfile = _image_dockerfile()
    artifacts = _detect.load_patterns(ARTIFACT_PATHS_FILE)
    sources = _dockerfile_context_sources(dockerfile)
    assert sources, f"parsed no COPY/ADD sources from {dockerfile}"

    missing_sources: list[str] = []
    uncovered: dict[str, list[str]] = {}
    for source in sources:
        files = _context_files(source)
        if not files:
            missing_sources.append(source)
            continue
        off = [f for f in files if not _is_image_path(f) and not any(_matches(p, f) for p in artifacts)]
        if off:
            uncovered[source] = off[:5]
    assert not missing_sources, f"{dockerfile.name} copies sources that do not exist in the tree: {missing_sources}"
    assert not uncovered, (
        "these seat-image COPY sources reach files no image-path pattern in "
        f".github/operator-substrate-paths.txt matches (add a `dir/**` entry): {uncovered}"
    )


# -- ADR 0100 W3: artifacts leave the image trigger; base(S) reads the same list ----------


def test_the_work_runner_runs_the_suites_and_builds_no_image() -> None:
    """The workspace's runner (docs/plans/document-deliverables/piece-1-frame.md) ships to no seat until
    piece 2 gives it a publisher, so a change to it runs the suites and builds no image.
    FALSIFIER: drop operator/document_deliverables/runs/** from the artifact list and the first assertion
    fails; drop it from the substrate list and the second does."""
    path = "operator/document_deliverables/runs/core/runner.py"
    assert not _is_image_path(path)
    assert _detect.relevant_paths([path], _detect.load_patterns(PATHS_FILE))


def test_skills_left_the_image_trigger_but_not_the_suites() -> None:
    """A skills-only merge builds no image (a skills release ships it) and still runs
    the suites. FALSIFIER: drop operator/skills/** from the artifact list and the
    first assertion fails; drop it from the substrate list and the second does."""
    assert not _is_image_path("operator/skills/demand-letter-drafter/SKILL.md")
    assert _detect.relevant_paths(["operator/skills/x/SKILL.md"], _detect.load_patterns(PATHS_FILE))
    assert _is_image_path("operator/templates/Dockerfile")
    assert not _is_image_path(".github/workflows/deploy.yml")


def test_the_cut_runner_and_connector_changes_build_no_image() -> None:
    """ADR 0100 W3, the cut: the contract's six tasks-bundle trigger paths each
    publish a bundle; the runner, the Smokeball connector and their two pins build
    NO image (only the seats that author a kind of work take them, as a bundle), while
    the SDK and the pricing table stay image paths because the image's other
    connectors and the overlay use them too. FALSIFIER: drop the four lines from
    operator-artifact-paths.txt and every runner merge restarts all six seats
    again; add the SDK and ga4/msgraph-mail stop getting rebuilt with it."""
    patterns = _detect.load_patterns(BUNDLE_PATHS_FILE)
    contract = [
        "operator/runners/tasks/**",
        "operator/connectors/smokeball/**",
        "operator/connectors/_sdk/**",
        "operator/requirements/jobs.txt",
        "operator/requirements/connector-smokeball.txt",
        "operator/adapter/cost_telemetry/anthropic_pricing.json",
    ]
    assert set(contract) <= set(patterns)
    samples = [
        "operator/runners/tasks/tasks/daemon.py",
        "operator/connectors/smokeball/pyproject.toml",
        "operator/connectors/_sdk/pyproject.toml",
        "operator/requirements/jobs.txt",
        "operator/requirements/connector-smokeball.txt",
        "operator/adapter/cost_telemetry/anthropic_pricing.json",
    ]
    bundle_only = {
        "operator/runners/tasks/tasks/daemon.py",
        "operator/connectors/smokeball/pyproject.toml",
        "operator/requirements/jobs.txt",
        "operator/requirements/connector-smokeball.txt",
    }
    for path in samples:
        assert _detect.relevant_paths([path], patterns), path
        if path in bundle_only:
            assert not _is_image_path(path), f"{path} ships in the jobs bundle, never in an image"
        else:
            assert _is_image_path(path), f"{path} is used by the image itself and must build one"
    assert not _detect.relevant_paths(["operator/connectors/ga4/pyproject.toml"], patterns)
    assert _is_image_path("operator/connectors/ga4/pyproject.toml")


def test_base_of_s_and_the_image_trigger_read_the_same_list() -> None:
    """ordering.base_commit asks git for the last commit touching an image path; the
    build-seat-image step asks substrate-paths-changed.py --image. Both come from
    image_patterns, and git's pathspec match equals the detect script's matcher on
    every tracked file, so "an image path" means one thing. FALSIFIER: give
    ordering.py its own list, or drop the exclude pathspecs, and this fails."""
    from bin.lib.fleet import ordering

    include, exclude = _image_path_patterns()
    specs = ordering.image_pathspecs(REPO_ROOT)
    assert specs == _detect.git_pathspecs(include, exclude)
    assert any(sp.startswith(":(glob,exclude)") for sp in specs), "the artifact paths must be excluded"
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    listed = subprocess.run(  # noqa: S603 - a fixed git argv list, never a shell
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True, env=env
    ).stdout.split("\0")
    tracked = [p for p in listed if p]
    by_git = subprocess.run(  # noqa: S603 - a fixed git argv list, never a shell
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", *specs],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout.split("\0")
    assert sorted(p for p in by_git if p) == sorted(_detect.relevant_paths(tracked, include, exclude))
    assert ordering.ARTIFACT_PATHS == str(ARTIFACT_PATHS_FILE.relative_to(REPO_ROOT))
    assert ordering.SUBSTRATE_PATHS == str(PATHS_FILE.relative_to(REPO_ROOT))


def test_publish_bundle_builds_after_the_image_from_the_protected_environment() -> None:
    wf = yaml.safe_load(DEPLOY_PATH.read_text(encoding="utf-8"))
    job = wf["jobs"].get("publish-bundle")
    assert job, "deploy.yml has no publish-bundle job"
    assert job.get("environment") == FLEET_RELEASE_ENVIRONMENT
    # The migrations job, not the web deploy: seat artifacts need the schema only.
    assert "build-seat-image" in job.get("needs") and "migrate" in job.get("needs")
    assert "deploy" not in job.get("needs"), "the bundle must not wait on the web deploy"
    assert "!cancelled()" in job.get("if") and "needs.migrate.result == 'success'" in job.get("if")
    assert ((job.get("concurrency") or {}).get("cancel-in-progress")) is False
    steps = job["steps"]
    assert (steps[0].get("with") or {}).get("fetch-depth") == 0
    detect = next(s for s in steps if s.get("id") == "changes")
    assert "substrate-paths-changed.py" in detect["run"] and "operator-bundle-paths.txt" in detect["run"]
    build = next(s for s in steps if "ci-publish-bundle.sh" in (s.get("run") or ""))
    assert build.get("if") == "steps.changes.outputs.relevant == 'true'"
    env = build.get("env") or {}
    assert env.get("FLY_REGISTRY_TOKEN") == "${{ secrets.FLY_REGISTRY_TOKEN }}"
    assert env.get("AFTER_SHA") == "${{ github.sha }}"
    assert not any(k.startswith("FLY_DEPLOY_TOKEN__") for k in env), "the bundle build never holds a seat token"


def test_seat_artifacts_need_the_migrations_job_not_the_web_deploy() -> None:
    """Skills, the image and the bundle need the migrated D1 schema, never the
    Cloudflare web build, so they wait on `migrate` alone and the migrations run
    nowhere else. FALSIFIER: put `deploy` back in publish-skills' needs and a skill
    edit waits for the web build again; move the migrations back into `deploy` and
    the artifacts run against an unmigrated schema."""
    wf = yaml.safe_load(DEPLOY_PATH.read_text(encoding="utf-8"))
    jobs = wf["jobs"]
    for name in ("publish-skills", "build-seat-image", "publish-bundle"):
        needs = jobs[name].get("needs")
        needs = [needs] if isinstance(needs, str) else list(needs or [])
        assert "migrate" in needs and "deploy" not in needs, f"{name} must need migrate, not deploy"
    assert jobs["deploy"].get("needs") == "migrate", "the web deploy runs after the migrations"
    assert "d1 migrations apply" in yaml.safe_dump(jobs["migrate"])
    for name, job in jobs.items():
        if name != "migrate":
            assert "d1 migrations apply" not in yaml.safe_dump(job), f"{name} must not apply migrations"


#: How a workflow starts another run on main: the one script that holds the rule for
#: a run already waiting (tests/ci-start-workflow.test.ts runs it, and fails if a
#: workflow writes its own copy).
START_TICK = "bash scripts/ci-start-workflow.sh release-tick.yml"
START_DEPLOY = "bash scripts/ci-start-workflow.sh deploy.yml"


def _dispatches(job: dict) -> list[str]:
    return [s.get("run") or "" for s in job.get("steps") or [] if START_TICK in (s.get("run") or "")]


def test_the_tick_re_dispatches_itself_after_progress_and_deploy_dispatches_it_on_publish() -> None:
    """A tick advances one ring per run. The run that advanced one starts the next
    run, and Deploy's publish jobs start a run the moment an artifact is published,
    so A&P follows staging in minutes and no artifact waits for the whole Deploy run.
    Every start goes through scripts/ci-start-workflow.sh, which skips it while a run
    is really waiting. FALSIFIER: drop the chain
    and A&P waits for the cron; drop the publish-job dispatch and an artifact waits
    for the web deploy and the rest of Deploy."""
    tick_wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    tick = tick_wf["jobs"]["tick"]
    assert (tick.get("permissions") or {}).get("actions") == "write"
    assert (tick.get("permissions") or {}).get("contents") == "read"
    runs = _job_runs(tick)
    assert runs.index("--tick") < runs.index(START_TICK), "the chain runs after the tick"
    chain = next(s for s in tick["steps"] if START_TICK in (s.get("run") or ""))
    assert "steps.tick.outputs.fleet_rc == '0'" in str(chain.get("if")), "chain only after progress (exit 0)"
    assert "env.DRY_RUN == ''" in str(chain.get("if")) and "env.SEAT == 'none'" in str(chain.get("if"))
    tick_step = next(s for s in tick["steps"] if s.get("name") == "Tick")
    assert tick_step.get("id") == "tick" and 'echo "fleet_rc=$rc" >> "$GITHUB_OUTPUT"' in tick_step["run"]
    deploy_jobs = yaml.safe_load(DEPLOY_PATH.read_text(encoding="utf-8"))["jobs"]
    dispatching = [deploy_jobs["publish-skills"], deploy_jobs["build-seat-image"], deploy_jobs["publish-bundle"], tick]
    for job in dispatching:
        assert (job.get("permissions") or {}).get("actions") == "write"
        assert _dispatches(job), "this job must start the release tick"
    publish = _dispatches(deploy_jobs["publish-skills"])[0]
    steps = deploy_jobs["publish-skills"]["steps"]
    names = [s.get("run") or "" for s in steps]
    assert names.index(publish) > next(i for i, r in enumerate(names) if "ci-publish-skills.sh" in r)
    build_steps = deploy_jobs["build-seat-image"]["steps"]
    build_runs = [s.get("run") or "" for s in build_steps]
    start = next(s for s in build_steps if START_TICK in (s.get("run") or ""))
    assert start.get("if") == "steps.changes.outputs.relevant == 'true'"
    assert build_runs.index(start["run"]) > next(i for i, r in enumerate(build_runs) if "fleet build" in r)
    assert "FLY_" not in str(deploy_jobs["publish-skills"]), "publish-skills holds no Fly secret"
    # An image waits for its bundle (#3871): the bundle publish starts the tick too,
    # after the publish and only when one ran.
    bundle_steps = deploy_jobs["publish-bundle"]["steps"]
    bundle_runs = [s.get("run") or "" for s in bundle_steps]
    bstart = next(s for s in bundle_steps if START_TICK in (s.get("run") or ""))
    assert bstart.get("if") == "steps.changes.outputs.relevant == 'true'"
    assert bundle_runs.index(bstart["run"]) > next(i for i, r in enumerate(bundle_runs) if "ci-publish-bundle.sh" in r)


def test_the_tick_rolls_bundles_only_behind_the_switch_and_the_urgent_path_can_send_one() -> None:
    """ADR 0100 W3: the tick's bundle step reads BUNDLE_RELEASE_ENABLED from the repo
    variable, and the urgent one-seat dispatch can send a bundle (ARTIFACT=bundle)
    with the seat safeguards. FALSIFIER: drop the env line, the artifact input, or
    --only from the bundle branch, and this fails."""
    from bin.lib.fleet.artifact_tick import BUNDLE_SWITCH

    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    tick = next(s for s in wf["jobs"]["tick"]["steps"] if s.get("name") == "Tick")
    assert (tick.get("env") or {}).get(BUNDLE_SWITCH) == f"${{{{ vars.{BUNDLE_SWITCH} }}}}"
    artifact = _on_block(wf)["workflow_dispatch"]["inputs"]["artifact"]
    assert artifact.get("type") == "choice" and artifact.get("default") == "image"
    assert artifact["options"] == ["image", "bundle"]
    assert wf["jobs"]["tick"]["env"]["ARTIFACT"] == "${{ inputs.artifact || 'image' }}"
    runs = _job_runs(wf["jobs"]["tick"])
    urgent = runs.split('if [ "$SEAT" != "none" ]; then', 1)[1].split("\nfi\n", 1)[0]
    branch = urgent.split('if [ "$ARTIFACT" = "bundle" ]; then', 1)[1].split("else", 1)[0]
    assert '--bundle "$RELEASE"' in branch and '--only "$SEAT"' in branch and "--max-idle-wait" in branch
    assert "--tick" not in branch


def test_a_tick_that_decided_a_seat_starts_the_seat_spec_republish() -> None:
    """A release that lands an image leaves the seat's signed spec compiled against
    the older image until something republishes it (2026-11-04: "spec unverified" on
    a client seat for hours). The fleet CLI names every seat it decided in
    FLEET_LANDED_FILE (landed.py) and the tick dispatches Deploy after any run that
    named one, halted or not; a dispatched Deploy runs only the migrations and the
    spec publisher, from main. FALSIFIER: drop the env from the Tick
    step, the step, its always(), or point it at another workflow, and this fails."""
    from bin.lib.fleet import landed

    wf = yaml.safe_load(RELEASE_TICK_PATH.read_text(encoding="utf-8"))
    steps = wf["jobs"]["tick"]["steps"]
    names = [s.get("name") for s in steps]
    tick = steps[names.index("Tick")]
    repub = steps[names.index("Republish the seat specs")]
    assert names.index("Republish the seat specs") > names.index("Tick")
    sink = (tick.get("env") or {}).get(landed.ENV)
    assert sink and (repub.get("env") or {}).get(landed.ENV) == sink, "both steps must name the same file"
    cond = str(repub.get("if"))
    assert "always()" in cond and "env.DRY_RUN == ''" in cond
    run = repub["run"]
    assert START_DEPLOY in run
    deploy = yaml.safe_load(DEPLOY_PATH.read_text(encoding="utf-8"))
    assert "workflow_dispatch" in _on_block(deploy)
    for name, job in deploy["jobs"].items():
        cond = str(job.get("if"))
        if name == "publish-customer-configs":
            assert "github.event_name == 'push'" not in cond, "the dispatch exists to run this job"
        elif name == "migrate":
            assert "github.ref == 'refs/heads/main'" in cond, "a dispatch migrates only from main"
        else:
            assert "github.event_name == 'push'" in cond, f"{name} must not run on the spec dispatch"
    env = next(
        s["env"]
        for s in deploy["jobs"]["publish-customer-configs"]["steps"]
        if "ci-publish-customer-configs" in (s.get("run") or "")
    )
    assert env["BEFORE_SHA"] == "${{ github.event.before || github.sha }}", "a dispatch publishes over an empty range"
