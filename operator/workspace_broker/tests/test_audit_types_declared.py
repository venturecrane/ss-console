"""Every audit type the workspace broker writes is declared (2026-12-07).

The broker appends to the seat's ledger directly, so nothing validates a type at
the write. A type it writes reaches a client ledger, the console's projection and
the portal; if it is missing from ``adapter.audit_log.ACCEPTED_ACTION_TYPES``
(which ``src/lib/portal/operator/audit.ts`` mirrors, and the portal's
client-language decision and the producer manifest key off) and from the
vocabulary contract, the row renders as nothing and reads as no event at all. The
old records task wrote nine types none of which was declared anywhere, and the
chronology three (its backfills and recompute), before this test.

The types are read from the broker's source by its shape, not from a list kept
by hand: a string constant handed to any call whose name says audit, assigned
to a name that says it is an audit type (``AUDIT_TYPES``, ``WORK_KIND_HELD_AUDIT_TYPE``
and the like, dict values included), or written as an ``"action_type"`` value.
A new type written any of those ways is held to the declarations the day it is
added.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from adapter.audit_log import ACCEPTED_ACTION_TYPES  # noqa: E402 - needs the operator root on sys.path, set just above
from adapter.work_kinds import both_actions  # noqa: E402 - needs the operator root on sys.path too

BROKER = OPERATOR / "workspace_broker"
#: Where its modules go when they move to their component.
CORE = OPERATOR / "core"
VOCABULARY = OPERATOR / "contracts" / "audit-action-vocabulary.json"
TYPE = re.compile(r"\A[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\Z")
TYPE_NAME = re.compile(r"AUDIT.*TYPE|ACTION_TYPE", re.IGNORECASE)


def _types_in(node: ast.AST) -> set[str]:
    return {
        n.value
        for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and TYPE.match(n.value)
    }


def written_types(source: str) -> set[str]:
    """The audit types one module of the broker writes, by the three shapes above."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if node.value is not None and any(isinstance(t, ast.Name) and TYPE_NAME.search(t.id) for t in targets):
                found |= _types_in(node.value)
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if "audit" in name.lower():
                for arg in [*node.args, *(k.value for k in node.keywords)]:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and TYPE.match(arg.value):
                        found.add(arg.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "action_type" and value is not None:
                    found |= _types_in(value)
    return found


def _core_named(source: str) -> set[Path]:
    """The files of ``core`` a module loads: by an import, anywhere in it, or by the name a moved module's pointer
    hands to ``import_module``. A name in a docstring or a comment loads nothing."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
            names |= {arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)}
    paths = {OPERATOR.joinpath(*name.split(".")).with_suffix(".py") for name in names if name.startswith("core.")}
    return {path for path in paths if path.is_file()}


def broker_modules() -> list[Path]:
    """The Broker's own modules, and those of ``core`` they reach. The rest of ``core`` runs in the gateway, whose types
    the overlay's ``tests/test_audit_vocabulary_completeness.py`` holds."""
    found: set[Path] = set()
    waiting = set(BROKER.glob("*.py"))
    while waiting:
        path = waiting.pop()
        found.add(path)
        waiting |= _core_named(path.read_text(encoding="utf-8")) - found
    return sorted(found)


def broker_types() -> dict[str, list[str]]:
    """type -> the broker modules that write it."""
    out: dict[str, list[str]] = {}
    for path in broker_modules():
        for t in written_types(path.read_text(encoding="utf-8")):
            out.setdefault(t, []).append(path.name)
    return out


def test_the_scan_reads_the_work_kinds_it_must():
    """FALSIFIER for the scan itself: a reader that finds nothing passes every check below."""
    types = broker_types()
    assert len(types) > 60
    for t in ("MEDCHRON_TASK_RELEASED", "MEDCHRON_TASK_PROGRESS",
              "MEDCHRON_UNITS_BACKFILLED", "DRAFTING_TASK_KIND_HELD", "NOTE_TASK_RECORDED"):  # fmt: skip
        assert t in types, t


def test_a_broker_module_that_moved_is_still_read():
    """A hand filing with nothing to match is written by ``core.recorder.verbs``, which the Broker reaches through its old name."""
    assert broker_types()["HAND_FILING_NONE"] == ["verbs.py"]


def test_every_type_the_broker_writes_is_an_accepted_action_type():
    missing = {t: where for t, where in broker_types().items() if t not in ACCEPTED_ACTION_TYPES}
    assert missing == {}, (
        "the broker writes these and adapter/audit_log.py DECLARED_ACTION_TYPES does not name them: add each "
        "there, to src/lib/portal/operator/audit.ts, a client-language decision in activity-language.ts and "
        "the producer manifest operator/contracts/audit-action-type-producers.json"
    )


def test_every_type_the_broker_writes_is_in_the_vocabulary_contract():
    vocab = json.loads(VOCABULARY.read_text(encoding="utf-8"))
    known = {n for t in [*vocab["overlayTypes"], *vocab["consoleOnly"]] for n in both_actions(t)}
    missing = {t: where for t, where in broker_types().items() if t not in known}
    assert missing == {}, "declare each in operator/contracts/audit-action-vocabulary.json consoleOnly, with why"


def test_each_shape_is_read():
    """FALSIFIER per shape: drop any of the three readers and its type goes unseen."""
    src = (
        'A_AUDIT_TYPE = "LANE_ONE_TYPE"\n'
        'AUDIT_TYPES = {"x": "LANE_TWO_TYPE"}\n'
        'self._audit("LANE_THREE_TYPE", {})\n'
        'audit(broker, "LANE_FOUR_TYPE")\n'
        'row = {"action_type": "LANE_FIVE_TYPE"}\n'
        'ENV_NAME = "NOT_A_TYPE_ENV"\n'
    )
    assert written_types(src) == {f"LANE_{n}_TYPE" for n in ("ONE", "TWO", "THREE", "FOUR", "FIVE")}
