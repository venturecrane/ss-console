"""Every refusal a workspace plan read can raise reaches the workspace's ending as its own fixed code.

WHY (the 12-14 replay): a records request replayed at $0 ended ``plan_refused:refused``, and nobody could tell
a correct refusal from our fault. ``workspace_plan.run`` turned every refusal raised without a code (the
records read's own: inputs unusable, a listing that did not end, a file in no listed folder, which matter is
meant) and every OS, value or broker error into the one code ``refused``, and printed the refusal's words.
Now each refusal carries its code from where it is raised (``PlanRefused``), only the code crosses to the
workspace, an error no read raises on purpose is ``error_broker``/``error_os``/``error_value``, and a bare
``Refused`` is ``unlabelled``. Every code is in ONE closed registry (records_contract/plan_refusals.py), checked
at both ends: ``PlanRefused`` rejects a code it lacks, and the workspace reads a code it lacks as ``unlabelled``.

The guard (``test_no_plan_read_module_raises_a_refusal_without_a_code``) reads the plan reads' own modules:
a new unlabelled raise there fails it. Made-up matters, files and words only (``records_ws_kit``).
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest
from records_ws_kit import M1, M2, NUMBER, Seat, pdf

from records_contract import plan_refusals

from jobs import workspace_plan
from jobs.broker_client import BrokerError
from jobs.hand_delivery import Refused
from jobs.records import firm as firm_mod, matter as matter_mod, plan_by_workspace as pbw, seat_view

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from workrunner_adapters import records_sitting, seat_records

ASK = f"Matter {NUMBER}: please send the Police Report. Thanks"
JOBS = Path(workspace_plan.__file__).resolve().parent


def _seat(tmp_path, monkeypatch) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.file(1, "Police Report.pdf", pdf(2))
    return seat


def _ending(tmp_path: Path, job: str, rc: int, line: str) -> tuple[dict, str]:
    """The seat's line as the workspace reads it (seat_records ``op_records_plan``), and the sitting's ending
    (records_sitting ``read_plan``)."""

    class Ops(seat_records.RecordsOps):
        layout = {"JOBS_PYTHON": "/py"}

        def _root(self, argv, stdin=b""):
            return subprocess.CompletedProcess(argv, rc, (line + "\n").encode(), b"")

    got = Ops().op_records_plan(job)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    ending = records_sitting.read_plan(lambda _op, _args: got, home, job)
    return got, str(ending)


def _refusal(seat: Seat, job: str, capsys, tmp_path: Path) -> tuple[str, dict, str]:
    rc = workspace_plan.run(seat.lane, job, pbw.READER, by="workrunner")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    out = json.loads(line)
    assert rc == workspace_plan.REFUSED, out
    got, ending = _ending(tmp_path, job, rc, line)
    assert set(out) == {"ok", "refused", "code"} and out["refused"] == out["code"], out  # the code alone crosses
    assert got == {"ok": False, "error": f"plan_refused:{out['code']}"}
    return out["code"], out, ending


def _records_inputs_unusable(seat: Seat, monkeypatch) -> None:
    def broken(_dir):
        raise firm_mod.RecordsConfigError("made-up: the firm's records settings do not parse")

    monkeypatch.setattr(firm_mod, "load", broken)


def _listing_incomplete(seat: Seat, monkeypatch) -> None:
    from smokeball_connector import matter_files as mf

    real = mf._all_files
    monkeypatch.setattr(mf, "_all_files", lambda c, m: (real(c, m)[0], False))


def _folder_not_listed(seat: Seat, monkeypatch) -> None:
    from smokeball_connector import matter_files as mf

    seat.sb.rows[-1]["folderId"] = "d-gone"  # a folder the matter's folder list does not hold
    monkeypatch.setattr(mf, "_folder_id", lambda r: r.get("folderId"))
    monkeypatch.setattr(seat_view, "marks_of", lambda lane: ((), ("Attorney Work",)))


def _number_ambiguous(seat: Seat, monkeypatch) -> None:
    seat.sb.open.append({"id": "77777777-2222-3333-4444-555555555555", "number": NUMBER})


CASES = {
    seat_view.INPUTS_UNUSABLE: _records_inputs_unusable,
    seat_view.LISTING_INCOMPLETE: _listing_incomplete,
    seat_view.FOLDER_NOT_LISTED: _folder_not_listed,
    matter_mod.NUMBER_AMBIGUOUS: _number_ambiguous,
}


@pytest.mark.parametrize("code", list(CASES))
def test_each_records_refusal_reaches_the_ending_as_its_own_code(tmp_path, monkeypatch, capsys, code):
    """FALSIFIER: raise any of these as a bare ``Refused`` (as before): the code is ``unlabelled``, not its own."""
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK, subject="Records please")
    CASES[code](seat, monkeypatch)
    got, _out, ending = _refusal(seat, job, capsys, tmp_path)
    assert got == code
    assert ending == f"plan_refused:{code}"


def test_a_thread_bound_to_two_matters_is_its_own_code_unseen(tmp_path, monkeypatch):
    """The variation the fix was not built from: the THREAD's two matters (``matter.from_thread``), not one
    number naming two open matters, reach the read as their own code, never the other's and never words."""
    rows = [{"id": M1, "number": NUMBER}, {"id": M2, "number": "24-0999"}]
    monkeypatch.setattr(seat_view.thread_mod, "matters", lambda env: [NUMBER, "24-0999"])
    with pytest.raises(workspace_plan.PlanRefused) as caught:
        seat_view._from_thread({}, rows)
    assert caught.value.code == matter_mod.THREAD_MANY_MATTERS
    line = workspace_plan.refusal_line(caught.value)
    assert NUMBER not in line and "24-0999" not in line and "thread is bound" not in line


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (OSError("disk"), "error_os"),
        (FileNotFoundError("a path"), "error_os"),
        (BrokerError("socket"), "error_broker"),
        (ValueError("bad"), "error_value"),
        (Refused("a raise site left unlabelled"), workspace_plan.UNLABELLED),
        (workspace_plan.PlanRefused("no_job", "words"), "no_job"),
    ],
)
def test_the_catch_all_is_only_for_errors_no_read_raises_and_says_which(tmp_path, monkeypatch, capsys, exc, code):
    """An unexpected error is its kind's fixed code (never one built from its class name), a bare ``Refused`` is ``unlabelled``: never the old ``refused``,
    which could not be told from a lane's correct "no". Its words never cross."""
    seat = _seat(tmp_path, monkeypatch)
    job = seat.submit(ASK, subject="Records please")

    def boom(lane, job_id, env):
        raise exc

    rc = workspace_plan.run(
        seat.lane, job, workspace_plan.Reader(binding=pbw.READER.binding, read=boom), by="workrunner"
    )
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert rc == workspace_plan.REFUSED and json.loads(line)["code"] == code and str(exc) not in line
    got, ending = _ending(tmp_path, job, rc, line)
    assert got["error"] == f"plan_refused:{code}" and ending == f"plan_refused:{code}"


def test_an_unregistered_code_at_the_raise_site_fails():
    """The seat's end of the closed set: a code the registry lacks is refused where it is raised, whatever its
    shape. FALSIFIER: accept any snake_case code: the first two raise nothing."""
    for code in ("listing_did_not_end_on_matter_24_0417", "refused", "Two Matters in one thread", "x" * 33):
        with pytest.raises(TypeError):
            workspace_plan.PlanRefused(code, "words")
    for code in plan_refusals.CODES:
        assert workspace_plan.PlanRefused(code, "words").code == code


@pytest.mark.parametrize("sent", ["matter_24_0417_has_two_files", "refused", "Not A Code", 7, None])
def test_an_unknown_code_from_a_seat_reads_as_unlabelled(tmp_path, sent):
    """The workspace's end of the closed set: a code the registry lacks (built from data, an older seat's
    catch-all, not a code at all) is never passed through: it reads as ``unlabelled``."""
    line = json.dumps({"ok": False, "refused": "words of the refusal", "code": sent})
    got, ending = _ending(tmp_path, "01HZZZZZZZZZZZZZZZZZZZZZZZ", workspace_plan.REFUSED, line)
    assert got == {"ok": False, "error": "plan_refused:unlabelled"} and ending == "plan_refused:unlabelled"


def test_every_registered_code_fits_the_ledgers_could_not_code():
    """``plan_refused_<code>`` must fit the ledger's 48-character could-not code (workspace_take ``_CODE``)."""
    from jobs.workspace_take import _CODE

    assert all(_CODE.match(f"plan_refused_{c}") for c in plan_refusals.CODES)


#: The modules a plan read runs on the seat: the shared plan, and each lane's reader. A ``Refused`` raised in
#: them must be a ``PlanRefused`` with a code (a literal from the registry, a constant, or ``exc.code``).
PLAN_READ_MODULES = (
    "workspace_plan.py",
    "records/plan_by_workspace.py",
    "records/seat_view.py",
    "negotiation/plan_by_workspace.py",
)


def _name(call: ast.Call) -> str:
    fn = call.func
    return fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")


def _unregistered(path: Path, call: ast.Call) -> list[str]:
    first = call.args[0] if call.args else None
    if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value not in plan_refusals.CODES:
        return [f"{path.name}:{call.lineno} code {first.value!r} is not in the registry"]
    return []


def _bare_refusals(path: Path) -> list[str]:
    bad: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
            continue
        name = _name(node.exc)
        if name in ("Refused", "ValueError", "RuntimeError"):
            bad.append(f"{path.name}:{node.lineno} raises {name} with no code")
        elif name == "PlanRefused":
            bad += _unregistered(path, node.exc)
    return bad


def test_no_plan_read_module_raises_a_refusal_without_a_code():
    """FALSIFIER: put back ``raise Refused("the matter's listing did not end")`` in seat_view: this fails."""
    bad = [b for rel in PLAN_READ_MODULES for b in _bare_refusals(JOBS / rel)]
    assert bad == []


def test_every_literal_plan_refusal_code_in_the_jobs_tree_is_registered():
    """Any lane's ``PlanRefused("<code>", ...)``, wherever it is raised (demand, negotiation's send path too)."""
    bad: list[str] = []
    for f in sorted(JOBS.rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _name(node) == "PlanRefused":
                bad += _unregistered(f, node)
    assert bad == []


def test_the_guard_sees_a_bare_refusal(tmp_path):
    """The guard can fail: a module with a bare ``Refused`` and an unregistered code is caught."""
    f = tmp_path / "mod.py"
    f.write_text('def a():\n    raise Refused("no")\n\ndef b():\n    raise PlanRefused("not_registered", "no")\n')
    assert len(_bare_refusals(f)) == 2
