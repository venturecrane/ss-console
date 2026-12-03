"""Every demand reason opens with a code from ``demand/outcome.REASON_CODES``
(2026-12-02). The plain-sentence holds and the catch-all each read as a new
cause in the miss collector; the sentence after the code is unchanged, and no
reason reaches the firm (``demand_lane._compose_wake`` carries only the stage).

Read from the source: every ``DemandHold(...)``, ``DemandFailed(...)`` and
``GateQuotesLeft(...)`` in the lane, and every verdict reason ``run()``
writes, must lead with a listed code."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

from jobs.demand import outcome as oc
from jobs.demand import run as demand_run

DEMAND = Path(demand_run.__file__).resolve().parent
RAISES = {"DemandHold", "DemandFailed", "GateQuotesLeft"}
CODES = set(oc.REASON_CODES) | {demand_run.FINAL_PASS_UNSETTLED}
#: Reasons whose text another stage already coded, each site counted (review
#: r30 L4: a pattern let any new ``str(exc)`` pass uncoded). In run.py: the
#: upload stage's ``readback_mismatch: ...`` line (``rec["said"]`` checked to
#: start with it); in ``run()``'s handlers, a LimitHold's reason (opens with its
#: setting), a RequestTooLarge's, a GateQuotesLeft's, a ReviewHeld's
#: (``review_held: ...``), a DemandFailed's and a DemandHold's, all coded where
#: they were raised (the raise sites are checked here too).
PASSED_THROUGH = Counter({("run.py", "str(rec['said'])"): 1, ("run.py", "hold.reason"): 1,
                          ("run.py", "str(exc)"): 4, ("run.py", "str(h)"): 1})  # fmt: skip


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _leads_with_code(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp):
        return _leads_with_code(node.left)
    if isinstance(node, ast.Call) and _name(node.func) == "coded":
        first = node.args[0]
        return _name(first) in {k for k, v in vars(oc).items() if isinstance(v, str) and v in CODES} or (
            isinstance(first, ast.Constant) and first.value in CODES
        )
    text = ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        text = node.value
    elif isinstance(node, ast.JoinedStr) and node.values:
        head = node.values[0]
        if isinstance(head, ast.FormattedValue) and _name(head.value) in {"FINAL_PASS_UNSETTLED"}:
            return True
        text = head.value if isinstance(head, ast.Constant) else ""
    return str(text).split(":", 1)[0] in CODES


def _sites() -> list[tuple[str, int, ast.AST]]:
    out = []
    for path in sorted(DEMAND.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _name(node.func) in RAISES and node.args:
                out.append((path.name, node.lineno, node.args[0]))
            if isinstance(node, ast.Call) and _name(node.func) == "Verdict":
                for kw in node.keywords:
                    if kw.arg == "reason":
                        out.append((path.name, node.lineno, kw.value))
    return out


def test_every_demand_reason_leads_with_a_listed_code():
    sites = _sites()
    passed = Counter((f, ast.unparse(arg)) for f, _line, arg in sites if not _leads_with_code(arg))
    assert len(sites) >= 20 and passed == PASSED_THROUGH


def test_the_upload_exit_has_its_own_code():
    assert oc.UPLOAD_UNFINISHED in oc.REASON_CODES and oc.UPLOAD_UNFINISHED != oc.STAGE_UNFINISHED
    firsts = [arg.args[0] for f, _line, arg in _sites() if f == "run.py" and isinstance(arg, ast.Call) and arg.args]
    assert [a for a in firsts if _name(a) == "UPLOAD_UNFINISHED"]  # the upload stage's exit raises it


def test_the_catch_all_names_the_class_after_its_code():
    reason = oc.coded(oc.CRASHED, f"{RuntimeError.__name__}: boom")
    assert reason == "crashed: RuntimeError: boom"


def test_the_check_can_fail_on_a_plain_sentence():
    assert not _leads_with_code(ast.parse('"the matter id does not carry it"', mode="eval").body)
    assert _leads_with_code(ast.parse('oc.coded(oc.NO_SIGNATURE, "x")', mode="eval").body)
