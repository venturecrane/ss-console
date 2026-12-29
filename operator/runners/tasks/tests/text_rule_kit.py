"""The text checkers wave 2 folds into one set of text rules, and how their inputs are stored.

``TARGETS`` names every checker the text-rule goldens pin: date reading and
writing, money, citations, "the system's own words", markers, garbled-text and
text-layer tests, RTF/HTML stripping. Each is called by its module and name,
so the goldens run the real code. Their inputs are what the existing tests
feed them (``text_rule_harvest.py`` records it) plus one fictional sample
deliverable (``test_text_rule_goldens.py``).

Inputs are stored in a small tagged JSON form so they can be replayed exactly:
a tuple, a dict, a date, a set, bytes and a citation ``Policy`` each keep their
type. A call whose arguments cannot be stored that way (a path, an open file,
a live object) is not recorded.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
from typing import Any, Callable

#: (module, function). Only checkers whose arguments are plain values.
TARGETS: tuple[tuple[str, str], ...] = (
    ("tasks.proof.checks", "system_vocabulary"),
    ("tasks.proof.checks", "extraction_vocabulary"),
    ("tasks.proof.checks", "sentinels"),
    ("tasks.proof.checks", "money"),
    ("tasks.proof.checks", "money_in_sources"),
    ("tasks.proof.checks", "money_not_in"),
    ("tasks.proof.checks", "dates"),
    ("tasks.proof.checks", "dates_not_in"),
    ("tasks.proof.checks", "future"),
    ("tasks.proof.checks", "fmt_cents"),
    ("tasks.proof.review", "parse"),
    ("tasks.proof.review", "complete"),
    ("tasks.drafting.citations", "kind_of"),
    ("tasks.drafting.citations", "validate"),
    ("tasks.drafting.citations", "policy_for"),
    ("tasks.drafting.citations", "apply"),
    ("tasks.drafting.citations", "check"),
    ("tasks.demand.gapaudit", "firm_words"),
    ("tasks.demand.review", "firm_banned"),
    ("tasks.demand.review", "malformed_markers"),
    ("tasks.demand.review", "wording"),
    ("tasks.litigation.extract", "garbled"),
    ("tasks.litigation.extract", "strip_rtf"),
    ("tasks.litigation.extract", "rtf_text"),
    ("tasks.litigation.extract", "ocr_pages"),
    ("tasks.litigation.extract", "html_text"),
    ("tasks.negotiation.text", "ocr_pages"),
    ("tasks.negotiation.text", "html_text"),
)
#: A stored call's arguments may not exceed this many characters of JSON.
MAX_ARG_CHARS = 10_000
#: At most this many distinct calls per checker are kept (the first by sha).
MAX_CALLS = 200


def modules() -> dict[str, Any]:
    """The target modules, each imported by name here (never a computed import)."""
    from tasks.demand import gapaudit, review as demand_review
    from tasks.drafting import citations
    from tasks.litigation import extract as litigation_extract
    from tasks.negotiation import text as negotiation_text
    from tasks.proof import checks, review as proof_review

    got = {
        "tasks.proof.checks": checks,
        "tasks.proof.review": proof_review,
        "tasks.drafting.citations": citations,
        "tasks.demand.gapaudit": gapaudit,
        "tasks.demand.review": demand_review,
        "tasks.litigation.extract": litigation_extract,
        "tasks.negotiation.text": negotiation_text,
    }
    assert set(got) == {m for m, _ in TARGETS}
    return got


def module(name: str) -> Any:
    return modules()[name]


def target(mod: str, fn: str) -> Callable[..., Any]:
    return getattr(module(mod), fn)


class Unstorable(TypeError):
    pass


def encode(x: Any) -> Any:
    from tasks.drafting.citations import Policy

    if x is None or isinstance(x, (bool, int, float, str)):
        return x
    if isinstance(x, list):
        return [encode(v) for v in x]
    if isinstance(x, tuple):
        return {"__tuple": [encode(v) for v in x]}
    if isinstance(x, dict):
        if not all(isinstance(k, str) for k in x):
            raise Unstorable("a map with non-string keys")
        return {"__dict": {k: encode(v) for k, v in x.items()}}
    if isinstance(x, dt.datetime):
        raise Unstorable("a datetime")
    if isinstance(x, dt.date):
        return {"__date": x.isoformat()}
    if isinstance(x, (set, frozenset)):
        items = [encode(v) for v in x]
        return {"__frozenset" if isinstance(x, frozenset) else "__set": sorted(items, key=json.dumps)}
    if isinstance(x, (bytes, bytearray)):
        return {"__b64": base64.b64encode(bytes(x)).decode("ascii")}
    if isinstance(x, Policy):
        return {"__policy": sorted(x.allow)}
    raise Unstorable(type(x).__name__)


def decode(x: Any) -> Any:
    from tasks.drafting.citations import Policy

    if isinstance(x, list):
        return [decode(v) for v in x]
    if isinstance(x, dict):
        if len(x) != 1:
            raise ValueError(f"untagged map in a stored input: {sorted(x)}")
        tag, body = next(iter(x.items()))
        if tag == "__tuple":
            return tuple(decode(v) for v in body)
        if tag == "__dict":
            return {k: decode(v) for k, v in body.items()}
        if tag == "__date":
            return dt.date.fromisoformat(body)
        if tag == "__frozenset":
            return frozenset(decode(v) for v in body)
        if tag == "__set":
            return {decode(v) for v in body}
        if tag == "__b64":
            return base64.b64decode(body)
        if tag == "__policy":
            return Policy(frozenset(body))
        raise ValueError(f"untagged map in a stored input: {sorted(x)}")
    return x


def call(mod: str, fn: str, stored: dict[str, Any]) -> Any:
    """The checker's answer for one stored call, as plain JSON (or what it raised)."""
    import goldens_kit as gk

    args = decode(stored.get("args") or [])
    kwargs = decode(stored.get("kwargs") or {"__dict": {}})
    try:
        return {"out": gk.plain(target(mod, fn)(*args, **kwargs))}
    except Exception as exc:  # noqa: BLE001 - a checker that raises on an input is a fact to pin
        return {"raises": f"{type(exc).__name__}: {exc}"}
