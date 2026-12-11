"""pytest fixtures for the jobs runner tests. Data and helpers live in
jobs_testkit.py (see its docstring for why they are not here)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs_testkit import FIRM_CONFIG, PRICING, job_yaml

#: The matrix files whose cells run one per worker instead of one file per
#: worker (spread-files.txt says why). Every other file keeps loadfile.
SPREAD_FILES = frozenset(
    ln.strip()
    for ln in (Path(__file__).parent / "spread-files.txt").read_text(encoding="utf-8").splitlines()
    if ln.strip() and not ln.startswith("#")
)


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_make_scheduler(config: pytest.Config, log: Any) -> Any:
    """loadfile, except that each test in SPREAD_FILES is its own scope."""
    if config.getoption("dist", None) != "loadfile":
        return None
    from xdist.scheduler import LoadFileScheduling

    class _SpreadMatrixCells(LoadFileScheduling):
        def _split_scope(self, nodeid: str) -> str:
            if nodeid.split("::", 1)[0].rsplit("/", 1)[-1] in SPREAD_FILES:
                return nodeid
            return super()._split_scope(nodeid)

    return _SpreadMatrixCells(config, log)


@pytest.fixture(autouse=True)
def _litigation_textcache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own litigation text cache (never the volume's
    default, never one shared across tests)."""
    d = tmp_path / "litigation-textcache"
    monkeypatch.setenv("JOBS_LITIGATION_TEXTCACHE_DIR", str(d))
    return d


@pytest.fixture(autouse=True)
def _spec_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test reads an empty spec store of its own (firm_rules.py), never
    the seat's install path."""
    d = tmp_path / "spec-store"
    monkeypatch.setenv("JOBS_SPEC_DIR", str(d))
    return d


@pytest.fixture
def firm_config_path(tmp_path: Path) -> Path:
    p = tmp_path / "firm.yaml"
    p.write_text(yaml.safe_dump(FIRM_CONFIG, sort_keys=False), encoding="utf-8")
    return p


@pytest.fixture
def pricing_path(tmp_path: Path) -> Path:
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    (root / "example-matter").mkdir(parents=True)
    return root


@pytest.fixture
def job_dir(tmp_path: Path, data_root: Path) -> Path:
    d = tmp_path / "job"
    d.mkdir()
    (d / "job.yaml").write_text(job_yaml(data_root), encoding="utf-8")
    return d


@pytest.fixture
def fake_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A pipeline directory whose scripts record their argv and env, exit per
    an optional per-script `exit_<name>` file, and write the artifacts the
    driver reads. Nothing paid ever runs."""
    pdir = tmp_path / "pipeline"
    pdir.mkdir()
    script = (
        "import json, os, sys, pathlib\n"
        "name = pathlib.Path(sys.argv[0]).name\n"
        "log = pathlib.Path(os.environ['SMD_MC_DATA']) / 'calls.jsonl'\n"
        "with log.open('a') as fh:\n"
        "    fh.write(json.dumps({'script': name, 'argv': sys.argv[1:], 'cwd': os.getcwd(),\n"
        "        'env': {k: os.environ.get(k) for k in ('SMD_MC_DATA','SMD_SLUG','SMD_UNIT','SMD_INCIDENT_DATE','SMD_BATCH_STAGES','SMD_MODEL_AUDIT')}}) + '\\n')\n"
        "code_file = pathlib.Path(sys.argv[0]).parent / ('exit_' + name)\n"
        "if name == 'extract.py':\n"
        "    d = pathlib.Path(os.environ['SMD_MC_DATA']) / os.environ['SMD_SLUG']\n"
        "    (d / 'extracted.jsonl').write_text(json.dumps({'id': 'f1', 'name': 'f1', 'pages': 7, 'chars': 9000}) + '\\n')\n"
        "if name == 'index_msg.py' and not any(a.startswith('--fold') for a in sys.argv[1:]):\n"
        "    d = pathlib.Path(os.environ['SMD_MC_DATA']) / os.environ['SMD_SLUG']\n"
        "    (d / 'msg_attachments.json').write_text(json.dumps({'attachments': [\n"
        "        {'sha12': 'aaaaaaaaaaaa', 'ext': '.pdf', 'status': 'NEW'},\n"
        "        {'sha12': 'bbbbbbbbbbbb', 'ext': '.rpmsg', 'status': 'NEW'},\n"
        "        {'sha12': 'cccccccccccc', 'ext': '.png', 'status': 'NEW'}]}))\n"
        "if name == 'build_doc.py':\n"
        "    rd = pathlib.Path(os.environ['SMD_MC_DATA']) / os.environ['SMD_SLUG'] / 'runs' / os.environ['SMD_UNIT']\n"
        "    rd.mkdir(parents=True, exist_ok=True)\n"
        "    (rd / 'final-chronology.md').write_text('# Chronology\\n## Medical Chronology\\n\\n## Exhibit List\\n')\n"
        "if code_file.is_file():\n"
        "    sys.exit(int(code_file.read_text().strip()))\n"
        "sys.exit(0)\n"
    )
    names = [
        "download.py",
        "extract.py",
        "index_msg.py",
        "vision_scan.py",
        "billing_extract.py",
        "build_units.py",
        "check_unit_identity.py",
        "map_run.py",
        "repair_truncated.py",
        "assemble.py",
        "merge_code.py",
        "group_providers.py",
        "filter_preincident.py",
        "build_exhibits.py",
        "condense_entries.py",
        "summarize_preincident.py",
        "build_doc.py",
        "classify_nonrecord.py",
        "classify_scanned.py",
        "strip_nonrecord.py",
        "coverage_gate.py",
        "billing_chart.py",
        "billing_docx.py",
        "audit_repair_loop.py",
        "md_to_docx_v4.py",
        "make_manifest.py",
    ]
    for n in names:
        (pdir / n).write_text(script, encoding="utf-8")
    (pdir / "fetch_icd.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    monkeypatch.setenv("MEDCHRON_PIPELINE_DIR", str(pdir))
    return pdir


@pytest.fixture
def real_lane_gate() -> None:
    """Ask for this to run a daemon test against the REAL lane-proof gate
    (test_lane_proof.py). Every other daemon test predates the gate and is
    about its own lane's behavior, so it sees every lane proven."""


@pytest.fixture(autouse=True)
def _every_lane_proven(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if "real_lane_gate" in request.fixturenames:
        return
    from jobs import lane_proof

    monkeypatch.setattr(lane_proof, "admits", lambda *a, **k: True)


#: The switches under which a test writes goldens rather than checks them.
GOLDEN_WRITERS = (
    "JOBS_GOLDENS_OUT",
    "JOBS_WRITE_FILING_FROZEN",
    "JOBS_WRITE_HOST_GOLDENS",
    "JOBS_WRITE_KIT_GOLDENS",
    "JOBS_WRITE_LANE_GOLDENS",
    "JOBS_WRITE_LIFECYCLE_GOLDENS",
    "JOBS_WRITE_WIRE",
)


class RequestBehindTheDoor:
    """A drafting job whose request cannot be read while its door is open
    (``request_additions.py``): an attorney's addition the daemon answers
    ``applied`` must reach every decision the job takes from the request. Every
    other attribute is the job's own."""

    def __init__(self, job: Any) -> None:
        object.__setattr__(self, "_job", job)

    def __getattr__(self, name: str) -> Any:
        job = object.__getattribute__(self, "_job")
        if name == "request_text":
            from jobs import request_additions

            if not (Path(job.job_dir) / request_additions.DOOR).exists():
                raise AssertionError(
                    "a drafting stage read the request while its door was open: words the daemon answers "
                    "'applied' after this never reach what it decided (close the door first: run._close_request)"
                )
        return getattr(job, name)


@pytest.fixture(autouse=True)
def _request_read_only_behind_the_door(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every DraftingRun a test builds or walks reads its request only behind a
    closed door. The class of the 2026-12-04 review's DC1: a discovery set's plan
    was frozen from the request before the door closed, so an attorney's "also
    requests for admission" was told it reached the job and was never drafted.
    The job is guarded while the run is built and while it walks, across every
    end-to-end test in the suite; a test that calls one stage directly is not a
    walk and reads freely. ReviseRun walks by its own ``_walk`` and closes its
    door first (``test_drafting_door_in_the_walk.py``).

    A golden writer stands it down: the goldens job lays this suite over the
    merge-base tree to RECORD the base's behaviour (``bin/goldens/
    integrity_families.OVERLAY``), and a guard that ended the base's walks would
    record a failure the base never had. A writer asserts nothing; the suite run
    on this tree is where the guard holds."""
    if any(os.environ.get(k) for k in GOLDEN_WRITERS):
        return
    import contextvars

    from jobs.drafting import run as run_mod

    walking: contextvars.ContextVar[bool] = contextvars.ContextVar("walking", default=False)
    load = run_mod.job_mod.load

    def guarded_load(job_dir: Any) -> Any:
        job = load(job_dir)
        return RequestBehindTheDoor(job) if walking.get() else job

    def scoped(fn: Any) -> Any:
        def inner(self: Any, *a: Any, **k: Any) -> Any:
            token = walking.set(True)
            try:
                if fn.__name__ == "_walk" and not isinstance(self.job, RequestBehindTheDoor):
                    self.job = RequestBehindTheDoor(self.job)
                return fn(self, *a, **k)
            finally:
                walking.reset(token)
                if isinstance(self.__dict__.get("job"), RequestBehindTheDoor):
                    self.job = object.__getattribute__(self.job, "_job")

        inner.__name__ = fn.__name__
        # The same dict: a test that sets a keyword default on the class's
        # __init__ (test_paid_call_goldens.py: ``today``) still reaches it.
        inner.__kwdefaults__ = fn.__kwdefaults__
        return inner

    monkeypatch.setattr(run_mod.job_mod, "load", guarded_load)
    monkeypatch.setattr(run_mod.DraftingRun, "__init__", scoped(run_mod.DraftingRun.__init__))
    monkeypatch.setattr(run_mod.DraftingRun, "_walk", scoped(run_mod.DraftingRun._walk))


os.environ.setdefault("JOBS_TEST", "1")


@pytest.fixture(autouse=True)
def _demand_example(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The demand job takes its letter's format from the firm's own finished
    demand in the library (``library_pick.pick_example``). A test about anything
    else is given its own reference as that demand: it carries no letter's
    lines, so the format it gives is the reference's own and the letter is
    unchanged. A test marked ``real_demand_example`` reads the library."""
    if request.node.get_closest_marker("real_demand_example"):
        return
    from jobs.demand import library_pick

    def pick(run: Any) -> Path:
        return run._reference or run.firm.input_path("house_reference")

    # raising=False: the goldens job runs this conftest over the merge-base tree, which has none
    monkeypatch.setattr(library_pick, "pick_example", pick, raising=False)
