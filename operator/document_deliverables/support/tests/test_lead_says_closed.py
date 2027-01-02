"""Codes that reach the lead from a closed set the code itself defines, each with its own words (2026-12-23 review).

WHY. The test that lists every end a row verb returns (test_lead_says) let three kinds of end through unworded,
because a return it could not read as a literal was accepted with a note: the seat's hold code (``library --for``),
a keep refused for a reason after its first word (``refused set_type_required``), and a seat call that failed on its
way (``matter`` and ``cases`` pass the code through). Each of those comes from a set code defines: the holds
``Whose`` is built with, the literal reasons the keep's checks return, and the codes a seat call gives when it is
caught (seat_errors ``transport_codes``). This reads each set from the code that makes it, never from a typed list,
and holds every member to words that are not the generic.
"""

from __future__ import annotations

import ast
import importlib
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from document_deliverables.library.by_hand import library_choice, library_who
from document_deliverables.library.keeper import library_find
from document_deliverables.support import lead_says
from document_deliverables.seat.calls import seat_calls, seat_errors
from document_deliverables.library.keeper import library_signed
from document_deliverables.support import finish_from, matter_copies
from document_deliverables.seat.calls import seat_handed
from document_deliverables.support.tests.test_lead_says import RESOLVED

OPERATOR = Path(__file__).resolve().parents[3]


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _named(node: ast.expr, module: ModuleType) -> set[str]:
    """A returned or passed value read as codes: a literal, a module constant, or each side of a conditional."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value} if lead_says.CODE.fullmatch(node.value) else set()
    if isinstance(node, ast.Name) and isinstance(value := getattr(module, node.id, None), str):
        return {value}
    if isinstance(node, ast.IfExp):
        return _named(node.body, module) | _named(node.orelse, module)
    if isinstance(node, ast.Tuple):
        return {c for e in node.elts for c in _named(e, module)}
    return set()


def _caller() -> ModuleType:
    return importlib.import_module("operator_connector_sdk.library.caller")


def holds() -> set[str]:
    """Every hold a ``Whose`` is built with (library_who, library_choice), the matter attorney's own holds (caller
    ``MatterAttorney``'s second argument) where one is passed through as ``found.hold``."""
    out: set[str] = set()
    for module in (library_who, library_choice):
        for call in ast.walk(_tree(Path(module.__file__))):
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "Whose":
                for kw in call.keywords:
                    out |= _named(kw.value, module) if kw.arg == "hold" else set()
    caller = _caller()
    for call in ast.walk(_tree(Path(caller.__file__))):
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "MatterAttorney" and len(call.args) > 1:
            out |= _named(call.args[1], caller)
    return out


#: The keep's refusals: what ``keep`` returns after ``refused`` and the checks it runs return (library_find,
#: library_signed), and the seat's own set rule read before it (tasks/library_setup/stock ``set_type_refusal``).
#: Not ``firm_checks``: only the reader pass keeps a paper no attorney signs, so its refusals never reach the lead.
KEEP_CHECKS = [
    (library_find, ("keep", "resolve", "checks", "_the_file", "_room", "_held", "kind_problem")),
    (library_signed, ("signed_check",)),
    (None, ("set_type_refusal",)),
]
STOCK = OPERATOR / "runners" / "tasks" / "tasks" / "library_setup" / "stock.py"


def keep_refusals() -> set[str]:
    out: set[str] = set()
    for module, names in KEEP_CHECKS:
        tree = _tree(Path(module.__file__) if module else STOCK)
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name in names:
                for r in ast.walk(fn):
                    if isinstance(r, ast.Return) and r.value is not None:
                        out |= _named(r.value, module or ModuleType("stock"))
    return out - {"kept"}


#: The seat op each verb asks (seat_handover), whose own refusals of its arguments reach the lead as the end.
SEAT_OP = {"cases": "op_cases", "matter": "op_handover_matter"}


def seat_op(verb: str) -> set[str]:
    """Every literal ``"error"`` the verb's seat op returns before it asks anything (seat_handover)."""
    out: set[str] = set()
    for fn in ast.walk(_tree(Path(seat_handed.__file__))):
        if isinstance(fn, ast.FunctionDef) and fn.name == SEAT_OP[verb]:
            for d in ast.walk(fn):
                if isinstance(d, ast.Dict):
                    for k, v in zip(d.keys, d.values, strict=True):
                        if isinstance(k, ast.Constant) and k.value == "error":
                            out |= _named(v, seat_handed)
    return out


#: A ``closed: <set> [<set>...]`` note in test_lead_says ``RESOLVED``: the sets of codes that return can give.
CLOSED: dict[str, Callable[[str], set[str] | frozenset[str]]] = {
    "holds": lambda _verb: holds(),
    "transport": lambda _verb: seat_errors.transport_codes(),
    "seat_op": seat_op,
}
#: The verb each scanned function's ends are given for.
VERB_OF = {("row_tools", "matter"): "matter", ("row_tools", "cases"): "cases", ("row_library", "library"): "library"}


def _closed() -> list[tuple[str, str, str]]:
    """(verb, set name, code) for every ``closed:`` return in RESOLVED."""
    out = []
    for (module, fn), returns in RESOLVED.items():
        for why in returns.values():
            if why.startswith("closed: "):
                verb = VERB_OF[module, fn]
                for name in why.removeprefix("closed: ").split(" (", 1)[0].split():
                    out += [(verb, name, code) for code in sorted(CLOSED[name](verb))]
    return out


def test_every_closed_set_is_read_from_code_and_is_not_empty() -> None:
    """FALSIFIER: a closed set that reads nothing (a renamed ``Whose``, a moved check) passes nothing unworded."""
    assert {name for _v, name, _c in CASES} == set(CLOSED)
    assert {"signer_not_one_attorney", "roster_unreadable", "attorney_not_rostered"} <= holds()
    assert {"set_type_required", "set_type_not_for_kind", "signed_as_needed"} <= keep_refusals()
    assert seat_op("cases") == {"bad_words"} and seat_op("matter") == {"bad_id"}


#: Read once: the transport set holds each loaded type, so a later read can hold more.
CASES = _closed()


@pytest.mark.parametrize(("verb", "name", "code"), CASES, ids=[f"{v}.{c}" for v, _n, c in CASES])
def test_every_code_of_a_closed_set_has_its_own_words(verb: str, name: str, code: str) -> None:
    """FALSIFIER: take ``("library", "signer_not_one_attorney")`` out of lead_says_rows ``ROW_BY_VERB``."""
    line = lead_says.row_words(code, verb, [])
    assert line.strip() and lead_says.ROW_GENERIC not in line, (verb, name, code)


@pytest.mark.parametrize("code", sorted(keep_refusals()))
def test_every_reason_a_keep_is_refused_has_its_own_words(code: str) -> None:
    """row_examples ``keep`` prints ``row_line`` of the reason after ``EXAMPLE refused <reason>``. FALSIFIER: take
    ``set_type_required`` out of lead_says_rows ``ROW_SAYS``."""
    line = lead_says.row_line(code)
    assert lead_says.ROW_GENERIC not in line, code


def test_a_seat_call_that_fails_on_its_way_gives_a_code_of_the_transport_set() -> None:
    """The set is the one the seat call really gives: each type it catches, raised in a call, comes back as a code
    ``transport_codes`` holds, said with the transport words. FALSIFIER: catch one more type in seat_calls without it
    in seat_errors ``CAUGHT``."""
    for kind in seat_errors.CAUGHT:

        def boom(**_a: Any) -> dict[str, Any]:
            raise kind("invented")  # called inside this iteration

        seat = SimpleNamespace(op_invented_write=boom, log=lambda _line: None)
        got = seat_calls.RealSeat.__call__(seat, "invented_write", {})  # pyright: ignore[reportArgumentType]
        code = str(got["error"])
        assert code.split(":", 1)[0] in seat_errors.transport_codes(), code
        assert lead_says.known(code, "matter") == lead_says.known(code, "cases"), code


@pytest.mark.parametrize("caught", seat_errors.CAUGHT, ids=lambda kind: kind.__name__)
@pytest.mark.parametrize("verb", ["cases", "matter"])
def test_an_error_type_loaded_from_anywhere_has_the_transport_words(verb: str, caught: type[BaseException]) -> None:
    """``CASES`` holds only the types loaded with this file, which depends on what else the run collects; this holds
    the rule for any type, loaded later and two classes down. FALSIFIER: read ``transport_codes`` once at import, or
    only the direct subclasses."""
    kind = type("InventedElsewhereError", (type("InventedBetween", (caught,), {}),), {})
    line = lead_says.row_words(seat_errors.type_code(kind), verb, [])
    assert line.strip() and lead_says.ROW_GENERIC not in line, (verb, caught)


def test_a_verbs_own_crash_is_said_as_a_crash_whatever_a_finding_of_that_name_says() -> None:
    """row_tools prints ``<verb>_failed <code>`` when the verb raised (``CRASHED``); a check finding ``check_failed``
    keeps its own words. FALSIFIER: look the exact code up before the verb's crash."""
    crash = lead_says.known("check_failed", "check")
    assert crash == lead_says.FAILED_SUFFIX[1] and crash != lead_says.known("check_failed")


def test_a_fact_refusal_asks_for_a_fresh_reader_of_every_fact() -> None:
    """The brief no longer says it, so the refusal must. FALSIFIER: drop FRESH from the fact_differs_from_page say."""
    assert lead_says.FRESH in lead_says.SAYS["fact_differs_from_page"]


def _returned(module: ModuleType, fn_name: str) -> set[str]:
    """Every code ``fn_name`` in ``module`` returns, read as :func:`_named` reads it, through a call to ``_cut``."""
    out: set[str] = set()
    for fn in ast.walk(_tree(Path(module.__file__))):  # type: ignore[arg-type]
        if isinstance(fn, ast.FunctionDef) and fn.name == fn_name:
            for r in ast.walk(fn):
                if isinstance(r, ast.Return) and r.value is not None:
                    v = r.value
                    out |= _named(v.args[-1], module) if isinstance(v, ast.Call) and v.args else _named(v, module)
    return out


def test_every_ending_a_filing_leaves_for_the_lead_has_its_own_words() -> None:
    """The finish's help endings (finish_from ``file_all``) and the matter refusals (matter_copies ``CODES``), read
    from the code that makes them. FALSIFIER: drop the ``("finish", ...)`` entries from lead_says ``BY_VERB``, or
    return a new help code from ``file_all``."""
    helps = {c for c in _returned(finish_from, "file_all") if c.startswith("help_")}
    assert helps == set(matter_copies.CUT_ENDS)
    for code in helps:
        assert lead_says.BY_VERB.get(("finish", code)), code
    for code in matter_copies.CODES:
        said = lead_says.said({"code": code, "what": '"Invented.pdf"'})["say"]
        assert said and lead_says.ROW_GENERIC not in said and '"Invented.pdf"' in said, code
