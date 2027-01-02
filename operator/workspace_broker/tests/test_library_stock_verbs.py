"""SMD's stocking of one example into a firm's library (library_stock_verbs.py): root only,
example only, checked, spooled in the root writer's shape, its answer read once.
Every id, kind choice and byte here is made up."""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import library_stock_verbs as V
from workspace_broker.tests.test_library_setup_choose import _intake_answers, _store
from workspace_broker.tests.test_library_setup_verbs import call, seat  # noqa: F401 - the fixture, used by name

OVERLAY = Path(__file__).resolve().parents[2] / "hermes-smd-overlay"
DATA = b"PK\x03\x04 a made-up finished paper"
SHA = hashlib.sha256(DATA).hexdigest()


def _req(**over):
    req = {
        "kind": "discovery_response",
        "attorney": "attorney-q",
        "set_type": "requests_for_admission",
        "source_file_id": "file-7001",
        "source_version": "ver-7001",
        "source_matter_id": "matter-3001",
        "sha256": SHA,
        "data_b64": base64.b64encode(DATA).decode(),
    }
    return {**req, **over}


@pytest.fixture
def broker(seat, tmp_path, monkeypatch):
    b, *_ = seat
    b.establishment = _store(tmp_path, b)
    monkeypatch.setattr(V, "ledger_path", lambda: tmp_path / "specs" / "library" / "accepted.json")
    return b


def _in_overlay(code: str, *args: str) -> dict | list:
    """``code``'s printed JSON, run by this interpreter in the overlay's directory, where its packages import."""
    argv = [sys.executable, "-c", code, *args]
    got = subprocess.run(argv, cwd=OVERLAY, capture_output=True, text=True, check=True)  # noqa: S603 - this interpreter and a fixed probe, no shell
    return json.loads(got.stdout)


def _submit(broker, uid=0, **over):
    return call(broker, "library_stock_submit", pid=1, uid=uid, **_req(**over))


def _ledger(tmp_path: Path, entries=(), superseded=()) -> None:
    path = tmp_path / "specs" / "library" / "accepted.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "entries": list(entries), "superseded": list(superseded)}))


def test_an_example_is_spooled_in_the_writers_shape_and_its_answer_read(broker):
    out = _submit(broker)
    assert out["spooled"] is True
    run = broker.establishment.runs_dir / out["run_id"]
    assert (run / "file.docx").read_bytes() == DATA
    acc = json.loads((run / "submission.json").read_text())["acceptance"]
    assert acc["contract"] == "example" and acc["replaces"] is None
    assert acc["accepted_by"] == "smd:from-firm-filing:file-7001"
    assert (acc["file_id"], acc["version"], acc["set_type"]) == ("file-7001", "ver-7001", "requests_for_admission")
    pending = call(broker, "library_stock_status", pid=1, uid=0, run_id=out["run_id"])
    assert pending == {"ok": True, "run_id": out["run_id"], "state": "pending"}
    _intake_answers(broker.establishment, out["run_id"], "accepted_pending_install")
    done = call(broker, "library_stock_status", pid=1, uid=0, run_id=out["run_id"])
    assert (done["state"], done["status"], done["reasons"]) == ("complete", "accepted_pending_install", [])


def test_the_spooled_run_is_one_the_root_writer_reads(broker):
    """The run, read by the intake's own parser in its own interpreter (the overlay's package names
    are not put on this suite's path): an Acceptance with the set type, and no source matter."""
    out = _submit(broker, kind="memo", set_type=None, attorney=None)
    run = broker.establishment.runs_dir / out["run_id"]
    probe = (
        "import json, sys; from pathlib import Path; from establish_intake import library_accept as A; "
        "r = Path(sys.argv[1]); acc, problems = A.parse_submission(json.loads((r / 'submission.json').read_text()), "
        "(r / 'file.docx').read_bytes()); "
        "print(json.dumps({'problems': problems, 'set_type': acc and acc.set_type, "
        "'matter': acc and acc.source_matter_id, 'contract': acc and acc.contract, 'kind': acc and acc.kind}))"
    )
    assert _in_overlay(probe, str(run)) == {
        "problems": [], "set_type": None, "matter": None, "contract": "example", "kind": "memo"}  # fmt: skip
    out = _submit(broker, source_file_id="file-7002", sha256=SHA)
    run = broker.establishment.runs_dir / out["run_id"]
    assert _in_overlay(probe, str(run))["set_type"] == "requests_for_admission"


@pytest.mark.parametrize(
    "over, code",
    [
        ({"contract": "styles"}, "bad_request"),
        ({"contract": "marked"}, "bad_request"),
        ({"sha256": "b" * 64}, "sha_mismatch"),
        ({"data_b64": "not base64!"}, "not_base64"),
        (
            {"kind": "demand_letter", "set_type": None},
            "kind_has_no_examples",
        ),  # a variant takes them, never the bare kind
        ({"kind": "x" * 60, "set_type": None}, "kind_has_no_examples"),  # longer than a kind's key: never a slot
        ({"kind": "discovery_set", "set_type": None}, "set_type_required"),
        ({"kind": "discovery_response", "set_type": None}, "set_type_required"),
        ({"kind": "discovery_set", "set_type": "form_interrogatories"}, "set_type_not_for_kind"),
        ({"kind": "memo", "set_type": "requests_for_admission"}, "set_type_not_for_kind"),
        ({"source_file_id": ""}, "bad_request"),
        ({"source_matter_id": "two words"}, "bad_request"),
        ({"attorney": 7}, "bad_request"),
    ],
)
def test_each_refusal_spools_nothing(broker, over, code):
    out = _submit(broker, **over)
    assert (out["spooled"], out["code"]) == (False, code)
    assert not list(broker.establishment.runs_dir.iterdir())


def test_a_file_too_large_for_the_frame_is_refused(broker, monkeypatch):
    monkeypatch.setattr(V, "max_bytes", lambda: len(DATA) - 1)
    out = _submit(broker)
    assert (out["spooled"], out["code"]) == (False, "too_large")


def test_only_root_may_stock(broker):
    for uid in (1000, 4242):
        with pytest.raises(Exception):
            _submit(broker, uid=uid)
    assert not list(broker.establishment.runs_dir.iterdir())


def test_a_file_the_ledger_holds_or_retired_is_refused(broker, tmp_path):
    other = "c" * 64
    _ledger(tmp_path, entries=[{"file_id": "file-7001", "sha256": other}])
    assert _submit(broker)["code"] == "already_held"
    _ledger(tmp_path, entries=[{"file_id": "file-9", "sha256": SHA}])
    assert _submit(broker)["code"] == "already_held"
    gone = {"file_id": "file-7001", "sha256": other, "retired": {"by": "smd", "at": "x", "why": "y"}}
    _ledger(tmp_path, superseded=[gone])
    assert _submit(broker)["code"] == "retired"
    # a replaced base that was not retired does not stand in the way
    _ledger(tmp_path, superseded=[{"file_id": "file-7001", "sha256": other}])
    assert _submit(broker)["spooled"] is True


def test_a_ledger_that_cannot_be_read_refuses(broker, tmp_path):
    path = tmp_path / "specs" / "library" / "accepted.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert _submit(broker)["code"] == "ledger_unreadable"


def test_the_registry_is_the_root_writers_own():
    """Read from the writer's source, not restated: the same tuple the writer imports."""
    probe = "import json; from establish_intake import library_accept as A; "
    kinds, types = _in_overlay(probe + "print(json.dumps([A.EXAMPLE_KINDS, A.EXAMPLE_SET_TYPES]))")
    registry = V.example_registry()
    assert registry is not None
    assert list(registry[0]) == kinds and {k: list(v) for k, v in registry[1].items()} == types


def test_a_kind_the_firms_papers_named_goes_through_to_the_writer(broker):
    """An example of a well-formed kind no list names is the writer's to take (its OPEN_EXAMPLE_KIND, read from
    its source like the kinds): the firm's papers decide which kinds exist. The name is invented."""
    out = _submit(broker, kind="notice_of_lien_example", set_type=None)
    assert out["spooled"] is True, out
    assert V.open_kind("notice_of_lien_example") and not V.open_kind("demand_letter")


def test_with_no_registry_to_read_the_writer_decides(monkeypatch, tmp_path):
    monkeypatch.setattr(V, "registry_sources", lambda: [tmp_path / "missing.py"])
    assert V.kind_refusal("a_kind_nobody_drafts", None) is None


#: An attorney key as ``operator_connector_sdk.library.caller.attorney_key`` makes one from a roster
#: name (what own_papers.Pick carries): case folded, one space, with a hyphen, an apostrophe and a
#: letter outside ASCII. Invented.
ATTORNEY_KEY = "renée o'hara-vance"


def test_a_per_attorney_example_goes_through_to_the_writer(broker):
    out = _submit(broker, attorney=ATTORNEY_KEY)
    assert out["spooled"] is True, out
    run = broker.establishment.runs_dir / out["run_id"]
    probe = (
        "import json, sys; from pathlib import Path; from establish_intake import library_accept as A; "
        "r = Path(sys.argv[1]); acc, problems = A.parse_submission(json.loads((r / 'submission.json').read_text()), "
        "(r / 'file.docx').read_bytes()); print(json.dumps({'problems': problems, 'attorney': acc and acc.attorney}))"
    )
    assert _in_overlay(probe, str(run)) == {"problems": [], "attorney": ATTORNEY_KEY}


@pytest.mark.parametrize("bad", ["", "   ", "a/b", "a\\b", "line\nbreak", "x" * 129, 7])
def test_an_attorney_key_that_is_not_one_is_refused(broker, bad):
    assert _submit(broker, attorney=bad)["code"] == "bad_request"


def test_the_source_matter_is_checked_and_never_written(broker):
    """An older image refuses a whole ledger holding a key it does not know (rollback)."""
    out = _submit(broker)
    acc = json.loads((broker.establishment.runs_dir / out["run_id"] / "submission.json").read_text())["acceptance"]
    assert "source_matter_id" not in acc
    assert _submit(broker, source_matter_id="two words")["code"] == "bad_request"


def test_a_run_the_broker_never_spooled_is_a_definite_unknown(broker):
    for run_id in ("01jzzzzzzzzzzzzzzzzzzzzzzz", "../etc"):
        got = call(broker, "library_stock_status", pid=1, uid=0, run_id=run_id)
        assert got["state"] == "unknown_run"
    out = _submit(broker)
    _intake_answers(broker.establishment, out["run_id"], "installed")
    assert call(broker, "library_stock_status", pid=1, uid=0, run_id=out["run_id"])["state"] == "complete"


def test_the_copy_ceiling_is_the_appliers_own():
    got = _in_overlay("import json; from core.caretaker import firm_library as L; print(json.dumps(L.MAX_COPY_BYTES))")
    assert got == V.MAX_COPY_BYTES and V.max_bytes() <= V.MAX_COPY_BYTES
