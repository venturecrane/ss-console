"""Every refusal a workspace plan read can raise reaches the workspace's ending as its own fixed code.

WHY (the 12-14 replay): a request replayed at $0 ended ``plan_refused:refused``, and nobody could tell a
correct refusal from our fault. ``workspace_plan.run`` turned every refusal raised without a code and every
OS, value or broker error into the one code ``refused``, and printed the refusal's words.
Now each refusal carries its code from where it is raised (``PlanRefused``), only the code crosses to the
workspace, an error no read raises on purpose is ``error_broker``/``error_os``/``error_value``, and a bare
``Refused`` is ``unlabelled``. Every code is in ONE closed registry (records_contract/plan_refusals.py), checked
at both ends: ``PlanRefused`` rejects a code it lacks, and the workspace reads a code it lacks as ``unlabelled``.

The guard (``test_no_plan_read_module_raises_a_refusal_without_a_code``) reads the plan reads' own modules:
a new unlabelled raise there fails it. Made-up matters, files and words only (``negotiation_ws_kit``).
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest
from negotiation_ws_kit import Seat

from records_contract import plan_refusals

from tasks import workspace_plan
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.hand_delivery import Refused
from tasks.negotiation import plan_by_workspace as pbw

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from document_deliverables.support import sitting
from document_deliverables.seat.calls import seat_negotiation

TASKS = Path(workspace_plan.__file__).resolve().parent


def _seat(tmp_path, monkeypatch) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter()
    return seat


def _ending(task: str, rc: int, line: str) -> tuple[dict, str]:
    """The seat's line as the workspace reads it (seat_negotiation ``op_negotiation_plan``), and the sitting's
    ending."""

    class Ops(seat_negotiation.NegotiationOps):
        layout = {"TASKS_PYTHON": "/py"}

        def _root(self, argv, stdin=b""):
            return subprocess.CompletedProcess(argv, rc, (line + "\n").encode(), b"")

    got = Ops().op_negotiation_plan(task)
    return got, sitting.read_ending("plan", got["error"])


#: What each of the negotiation read's own refusals needs in the run's envelope.
CASES = {"no_firm_domain": {"firm_domains": []}, "seed_unusable": {"seed_saved_before": "the day before"}}


@pytest.mark.parametrize("code", list(CASES))
def test_each_work_kind_refusal_reaches_the_ending_as_its_own_code(tmp_path, monkeypatch, capsys, code):
    """FALSIFIER: raise either of these as a bare ``Refused``: the code is ``unlabelled``, not its own."""
    seat = _seat(tmp_path, monkeypatch)
    task = seat.submit()
    path = seat.queue / f"{task}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **CASES[code]}))
    rc = workspace_plan.run(seat.work_kind, task, pbw.READER, by="workrunner")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert rc == workspace_plan.REFUSED
    assert json.loads(line) == {"ok": False, "refused": code, "code": code}  # the code alone crosses
    assert _ending(task, rc, line) == ({"ok": False, "error": f"refused:{code}"}, f"plan_refused:{code}")


def test_every_code_of_the_work_kind_has_a_case():
    assert set(CASES) == plan_refusals.NEGOTIATION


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
    which could not be told from a kind's correct "no". Its words never cross."""
    seat = _seat(tmp_path, monkeypatch)
    task = seat.submit()

    def boom(work_kind, task_id, env):
        raise exc

    rc = workspace_plan.run(
        seat.work_kind, task, workspace_plan.Reader(binding=pbw.READER.binding, read=boom), by="workrunner"
    )
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert rc == workspace_plan.REFUSED and json.loads(line)["code"] == code and str(exc) not in line
    got, ending = _ending(task, rc, line)
    assert got["error"] == f"refused:{code}" and ending == f"plan_refused:{code}"


def test_an_unregistered_code_at_the_raise_site_fails():
    """The seat's end of the closed set: a code the registry lacks is refused where it is raised, whatever its
    shape. FALSIFIER: accept any snake_case code: the first two raise nothing."""
    for code in ("listing_did_not_end_on_matter_24_0417", "refused", "Two Matters in one thread", "x" * 33):
        with pytest.raises(TypeError):
            workspace_plan.PlanRefused(code, "words")
    for code in plan_refusals.CODES:
        assert workspace_plan.PlanRefused(code, "words").code == code


@pytest.mark.parametrize("sent", ["matter_24_0417_has_two_files", "refused", "Not A Code", 7, None])
def test_an_unknown_code_from_a_seat_reads_as_unlabelled(sent):
    """The workspace's end of the closed set: a code the registry lacks (built from data, an older seat's
    catch-all, not a code at all) is never passed through: it reads as ``unlabelled``."""
    line = json.dumps({"ok": False, "refused": "words of the refusal", "code": sent})
    got, ending = _ending("01HZZZZZZZZZZZZZZZZZZZZZZZ", workspace_plan.REFUSED, line)
    assert got == {"ok": False, "error": "refused:unlabelled"} and ending == "plan_refused:unlabelled"


def test_every_registered_code_fits_the_ledgers_could_not_code():
    """``plan_refused_<code>`` must fit the ledger's 48-character could-not code (workspace_take ``_CODE``)."""
    from tasks.workspace_take import _CODE

    assert all(_CODE.match(f"plan_refused_{c}") for c in plan_refusals.CODES)


#: The modules a plan read runs on the seat: the shared plan, and each kind's reader. A ``Refused`` raised in
#: them must be a ``PlanRefused`` with a code (a literal from the registry, a constant, or ``exc.code``).
PLAN_READ_MODULES = (
    "workspace_plan.py",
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
    """FALSIFIER: put back ``raise Refused("...")`` in workspace_plan ``gate``: this fails."""
    bad = [b for rel in PLAN_READ_MODULES for b in _bare_refusals(TASKS / rel)]
    assert bad == []


def test_every_literal_plan_refusal_code_in_the_tasks_tree_is_registered():
    """Any kind's ``PlanRefused("<code>", ...)``, wherever it is raised (demand, negotiation's send path too)."""
    bad: list[str] = []
    for f in sorted(TASKS.rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _name(node) == "PlanRefused":
                bad += _unregistered(f, node)
    assert bad == []


def test_the_guard_sees_a_bare_refusal(tmp_path):
    """The guard can fail: a module with a bare ``Refused`` and an unregistered code is caught."""
    f = tmp_path / "mod.py"
    f.write_text('def a():\n    raise Refused("no")\n\ndef b():\n    raise PlanRefused("not_registered", "no")\n')
    assert len(_bare_refusals(f)) == 2
