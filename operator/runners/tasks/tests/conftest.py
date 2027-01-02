"""pytest fixtures for the task runner tests. Data and helpers live in
jobs_testkit.py (see its docstring for why they are not here)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs_testkit import FIRM_CONFIG, PRICING, task_yaml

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
    home = tmp_path / "text-store-home"
    monkeypatch.setattr("tasks.textcache.DEFAULT_DATA_DIR", str(home))
    return home / "litigation" / "textcache"


@pytest.fixture(autouse=True)
def _own_case_turns(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test's listing turns are its own (seat/wire/case_turn.py), never this account's real ones."""
    monkeypatch.setenv("SMD_CASE_TURNS_DIR", str(tmp_path_factory.mktemp("turns")))


@pytest.fixture(scope="session")
def _a_seats_settings(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("seat") / "customer.yaml"
    exposure = {"exposure": {"internal_write": "autonomous"}}
    personas = [{"slug": "operator", "status": "active", "entitlements": exposure}]
    path.write_text(yaml.safe_dump({"customer_id": "example-seat", "personas": personas}), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _on_a_seat_whose_limit_allows_saves(
    _a_seats_settings: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every test's connector is on a seat of the shape every live one has, whose saves run. In the reader's own
    defaults, so a test that names a settings file of its own still does."""
    try:
        from operator_connector_sdk import seat_limit
    except ImportError:  # the goldens job lays these tests over the merge base, whose saves ask no limit
        return

    monkeypatch.setattr(seat_limit, "SETTINGS", str(_a_seats_settings))
    monkeypatch.setattr(seat_limit, "STORE", str(tmp_path / "no-change.db"))


@pytest.fixture(autouse=True)
def _spec_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test reads an empty spec store of its own (firm_rules.py), never
    the seat's install path."""
    d = tmp_path / "spec-store"
    monkeypatch.setenv("TASKS_SPEC_DIR", str(d))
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
def task_dir(tmp_path: Path, data_root: Path) -> Path:
    d = tmp_path / "job"
    d.mkdir()
    (d / "job.yaml").write_text(task_yaml(data_root), encoding="utf-8")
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
def real_work_kind_gate() -> None:
    """Ask for this to run a daemon test against the REAL kind-proof gate
    (test_work_kind_proof.py). Every other daemon test predates the gate and is
    about its own kind's behavior, so it sees every kind of work proven."""


@pytest.fixture(autouse=True)
def _every_work_kind_proven(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if "real_work_kind_gate" in request.fixturenames:
        return
    from tasks import work_kind_proof

    monkeypatch.setattr(work_kind_proof, "admits", lambda *a, **k: True)


os.environ.setdefault("TASKS_TEST", "1")
