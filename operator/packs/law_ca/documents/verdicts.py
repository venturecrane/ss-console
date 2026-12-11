"""A checker's check.json read into findings: the shared document job's reading of one document's verdict.

Moved out of documents/job.py (2026-12-09) when the demand kind's hooks took that module past its size
ceiling; the rules are unchanged. A finding is ``{file, request, code, rule}`` and, for the drafter's next
brief only, ``say``.
"""

from __future__ import annotations

from typing import Any

#: The most of a reviewer's own words one finding carries back to the drafter.
SAY_MAX = 600
#: A finding the checker names by any other word is kept as this, never dropped and never a reason to
#: throw the whole check away (a real matter's check used a word of its own, 2026-12-06).
UNCLASSIFIED = "unclassified"


def as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def names(value: Any) -> list[str] | None:
    """A list of names as given, or None for anything that is not a list (a string is not read letter by letter)."""
    return [str(x) for x in value] if isinstance(value, list) else None


def finding(codes: tuple[str, ...], file: Any, request: Any, raw: Any) -> dict[str, Any] | None:
    """One finding in its closed form, or None when it is not a finding at all (not an object).

    A code outside the kind's list is kept as unclassified; a broken rule with no number stays a broken
    rule, named by no number. Either is noted for the attorney, so one odd word never loses the check.
    """
    if not isinstance(raw, dict):
        return None
    code, rule = raw.get("code"), raw.get("rule")
    if code not in codes:
        code = UNCLASSIFIED
    out = {"file": file, "request": request, "code": code, "rule": rule if type(rule) is int else None}
    say = raw.get("say")
    if isinstance(say, str) and say.strip():
        out["say"] = " ".join(say.split())[:SAY_MAX]  # for the drafter's next brief only; the note never carries it
    return out


def document_findings(
    codes: tuple[str, ...], numbered: bool, want: dict[str, Any], got: dict[str, Any]
) -> list[dict[str, Any]] | None:
    """One document's findings, or None when the check left a numbered request of it without a verdict.

    Only a kind whose documents carry numbered requests holds the check to a verdict on each; any other
    kind's findings are the document's own.
    """
    file = want["file"]
    listed = set(names(want.get("requests")) or []) if numbered else set()
    rows = as_list(got.get("requests"))
    # A verdict counts only for a request the document lists: the checker's own words never become a request
    # the note names.
    verdicts = {str(r.get("request")): r for r in rows if isinstance(r, dict) and str(r.get("request")) in listed}
    if not listed <= set(verdicts):
        return None
    # A kind with no numbered requests keeps what the checker filed under requests, as the document's own.
    raws = [(n, f) for n, r in verdicts.items() for f in as_list(r.get("findings"))]
    raws += [(None, f) for r in rows if isinstance(r, dict) and not numbered for f in as_list(r.get("findings"))]
    raws += [(None, f) for f in as_list(got.get("document_findings"))]
    found = [finding(codes, file, n, f) for n, f in raws]
    return None if any(f is None for f in found) else [f for f in found if f is not None]
