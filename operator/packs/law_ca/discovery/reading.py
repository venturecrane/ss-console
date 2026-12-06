"""Code's half of ``read_served``: what happens to the values the reader returned.

The reader found papers and named anchors; this module decides. In order:
a finish that is not the shape asked for; a set type on no list, or a
responding party that names nobody in the record (help, since no reading can
settle them); a question for the firm (a named paper not awaiting our client,
which set, or none served); then the checks a re-read can fix (an anchor, a
heading, a caption entry), which fail the step's check so the frame retries
once with these findings saved and then opens help; then the stops a person
must settle on a correct reading (a propounding party on no court filing,
numbering the set type does not allow). A person who clears one of those two
with ``{"accept": "as_read"}`` turns it into a flag carried in the result.
Every ending saves the reading first, so a retry names exactly what failed and
a person sees what was read.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from packs.law_ca.discovery import owed as rules
from packs.law_ca.discovery import pages as paging
from packs.law_ca.discovery import served
from workrunner.api import Ask, Ctx, Done, NeedHelp, Outcome

PageReader = Callable[[str], served.Pages | None]

_CANDIDATE_FIELDS = ("file", "title", "propounded_by", "propounded_to", "set_number", "date_served", "response_file")
# Why a paper the request named is not awaiting our client's response, in the question's declared codes.
_NOT_AWAITING = {
    "propounded_by_our_client": "our_own_set",
    "already_answered": "already_answered",
    "served_on_another_party": "served_on_another_party",
    "is_a_response": "is_a_response",
}
# The stops a person may clear "as read", and the flag each becomes.
ACCEPTABLE = {"numbering_irregular": "numbering_accepted_as_read", "party_unmatched": "party_accepted_as_read"}


@dataclass(frozen=True)
class Clearance:
    """What the helper said when clearing this step: an acceptance of the reading, or a correction for the reader."""

    accept_as_read: bool
    ident: str
    correction: str


def parse_clearance(text: str | None) -> Clearance | None:
    if not text:
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = None
    ident = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    if isinstance(value, dict) and value.get("accept") == "as_read":
        return Clearance(True, str(value.get("id") or ident), "")
    return Clearance(False, ident, text)


def page_reader(ctx: Ctx, survey: dict[str, Any]) -> PageReader:
    """Every page of a file through the Doorway, read once per step; None for a file not on the matter."""
    sizes = {f["id"]: int(f["pages"]) for f in survey["files"]}
    cache: dict[str, served.Pages] = {}

    def read(file_id: str) -> served.Pages | None:
        if file_id not in sizes:
            return None
        if file_id not in cache:
            cache[file_id] = paging.read_file_pages(ctx, survey["matter"], file_id, sizes[file_id])
        return cache[file_id]

    return read


def _shape_ok(finding: Any) -> bool:
    if not isinstance(finding, dict):
        return False
    lists = ("ask_names", "candidates", "sets")
    return all(isinstance(finding.get(k, []), list) for k in lists) and isinstance(finding.get("candidates"), list)


@dataclass
class _Candidates:
    rows: list[dict[str, Any]]
    unknown_type: list[str]
    unknown_party: list[str]


def _candidates(finding: dict[str, Any], survey: dict[str, Any]) -> _Candidates:
    """The candidates on the matter with code's verdict on each, and what to stop on."""
    on_matter = {f["id"] for f in survey["files"]}
    given = [c for c in finding["candidates"] if isinstance(c, dict) and c.get("file") in on_matter]
    by_file = {c["file"]: c for c in reversed(given)}
    found = _Candidates([], [], [])
    for c in [by_file[f] for f in dict.fromkeys(c["file"] for c in given)]:
        response = by_file.get(c.get("response_file"))
        answered = response is not None and rules.answers(response, c)  # the response file is checked, not trusted
        decision = rules.decide(c, survey["our_client"], survey["parties"], answered)
        row = {k: c.get(k) for k in _CANDIDATE_FIELDS}
        row.update(
            set_type=rules.set_type_of(c.get("set_type")),
            is_response=bool(c.get("is_response")),
            response_on_matter=answered,
            owed=decision.owed,
            not_owed_because=decision.not_owed_because,
        )
        found.rows.append(row)
        if decision.party_unknown:
            found.unknown_party.append(f"{c['file']}: responding party read as '{c.get('propounded_to')}'")
        elif decision.owed is None and not decision.excluded:
            found.unknown_type.append(c["file"])
    return found


def _owed_sets(finding: dict[str, Any], candidates: list[dict[str, Any]], pages: PageReader) -> list[served.SetReading]:
    """Code's reading of every owed set; one the reader did not read carries that as its failure."""
    by_file = {s.get("file"): s for s in finding["sets"] if isinstance(s, dict)}
    readings = []
    for c in candidates:
        if not c["owed"]:
            continue
        found = by_file.get(c["file"])
        if found is None:
            missing = served.SetReading({"file": c["file"]}, [f"{c['file']}: an owed set whose requests were not read"])
            readings.append(missing)
            continue
        reading = served.read_set({**found, "set_number": c["set_number"]}, c["set_type"], pages(c["file"]) or {})
        reading.result.update(
            {k: c[k] for k in ("file", "set_number", "propounded_by", "propounded_to", "date_served")}
        )
        readings.append(reading)
    return readings


def _caption(finding: dict[str, Any], survey: dict[str, Any], pages: PageReader) -> tuple[Any, list, list]:
    found = finding.get("caption")
    file_id = found.get("file") if isinstance(found, dict) else None
    caption, failures = served.read_caption(found, pages(str(file_id)) if file_id is not None else None)
    diffs = served.differences(caption, survey["parties"]) if caption and not failures else []
    return caption, diffs, failures


def _irregular_tried(reading: served.SetReading) -> str:
    runs = "; ".join(f"'{r['heading']}' {r['first']} to {r['last']}" for r in reading.result["runs"])
    return f"{reading.result['file']}: {reading.irregular}" + (f" (runs: {runs})" if runs else "")


def conclude(ctx: Ctx, survey: dict[str, Any], finding: Any, clearance: Clearance | None = None) -> Outcome:
    """Turn the reader's finish into one of the step's endings. Saves the reading before every ending."""
    try:
        return _conclude(ctx, survey, finding, clearance)
    except paging.Unreadable as exc:
        return NeedHelp("served_unreadable", tried=f"could not open {exc}")


def _not_awaiting(rows: list[dict[str, Any]], files: tuple[str, ...]) -> list[dict[str, Any]]:
    by_file = {r["file"]: r for r in rows}
    return [
        {
            "file": f,
            "set_type": by_file[f]["set_type"],
            "set_number": by_file[f]["set_number"],
            "why": _NOT_AWAITING.get(by_file[f]["not_owed_because"] or "", "not_awaiting"),
        }
        for f in files
    ]


def _conclude(ctx: Ctx, survey: dict[str, Any], finding: Any, clearance: Clearance | None) -> Outcome:
    if not _shape_ok(finding):
        failures = ["the finish was not one JSON object with candidates, sets and caption"]
        ctx.save({"reading": None, "failed": failures})
        return Done({"failed": failures})
    pages = page_reader(ctx, survey)
    found = _candidates(finding, survey)
    readings = _owed_sets(finding, found.rows, pages)
    caption, diffs, failures = _caption(finding, survey, pages)
    selection = rules.select(
        [c["file"] for c in found.rows if c["owed"]],
        [c["file"] for c in found.rows if c["owed"] is False],
        [str(x) for x in finding.get("ask_names") or []],
    )
    # Only the sets the job goes on with must read cleanly; before a question, every owed set is shown.
    chosen = [r for r in readings if r.result["file"] in selection.files] if not selection.question else readings
    failures += [f for r in chosen for f in r.failures]
    reading: dict[str, Any] = {
        "candidates": found.rows,
        "owed_sets": [r.result for r in chosen],
        "caption": caption,
        "caption_differences": diffs,
        "failed": failures,
    }
    if selection.named_not_owed:
        reading["named_not_awaiting"] = _not_awaiting(found.rows, selection.named_not_owed)
    return _ending(ctx, reading, found, selection, chosen, clearance)


def _stop(ctx: Ctx, reading: dict[str, Any], code: str, tried: str, stopped: str = "") -> Outcome:
    ctx.save({"reading": reading, "failed": reading["failed"], "stopped": stopped})
    return NeedHelp(code, tried=tried)


def _accepted(ctx: Ctx, clearance: Clearance | None, stop: str) -> bool:
    """Whether the helper cleared this very stop by accepting the reading as read."""
    saved = ctx.saved() or {}
    return clearance is not None and clearance.accept_as_read and saved.get("stopped") == stop


def _ending(
    ctx: Ctx,
    reading: dict[str, Any],
    found: _Candidates,
    selection: rules.Selection,
    chosen: list[served.SetReading],
    clearance: Clearance | None,
) -> Outcome:
    if found.unknown_type:
        return _stop(ctx, reading, "set_type_unknown", f"papers of a type on no list: {', '.join(found.unknown_type)}")
    if found.unknown_party:
        return _stop(ctx, reading, "party_unmatched", " | ".join(found.unknown_party))
    if selection.question:
        ctx.save({"reading": reading, "failed": reading["failed"]})
        return Ask(selection.question)
    if reading["failed"]:
        ctx.save({"reading": reading, "failed": reading["failed"]})
        return Done(reading)  # the check fails it: the frame retries once with these findings, then help
    names = served.caption_names(reading["caption"])
    strangers = [
        r.result["file"] for r in chosen if not any(rules.names_party(r.result["propounded_by"], n) for n in names)
    ]
    if strangers:
        if not _accepted(ctx, clearance, "party_unmatched"):
            tried = f"propounding party on no court filing: {', '.join(strangers)}"
            return _stop(ctx, reading, "party_unmatched", tried, "party_unmatched")
        reading[ACCEPTABLE["party_unmatched"]] = clearance.ident if clearance else ""
    irregular = [r for r in chosen if r.irregular]
    if irregular:
        if not _accepted(ctx, clearance, "numbering_irregular"):
            tried = " | ".join(_irregular_tried(r) for r in irregular)
            return _stop(ctx, reading, "numbering_irregular", tried, "numbering_irregular")
        reading[ACCEPTABLE["numbering_irregular"]] = clearance.ident if clearance else ""
    ctx.save({"reading": reading, "failed": []})
    return Done(reading)
