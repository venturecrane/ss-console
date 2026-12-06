"""Code's half of ``read_served``: what happens to the values the reader returned.

The reader found papers and named anchors; this module decides. In order:
a finish that is not the shape asked for, or a set type on no list, or a
question for the firm (which set, or none served), comes first because no
reading can settle it; then the checks a re-read can fix (an anchor not found
or found twice, a caption entry not on its page), which fail the step's check
so the frame retries once with these findings saved and then opens help; then
the stops a person must settle on a correct reading (a propounding party on no
court filing, numbering the set type does not allow). Every ending saves the
reading first, so a retry names exactly what failed and a person sees what
was read.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from packs.law_ca.discovery import owed as rules
from packs.law_ca.discovery import served
from packs.law_ca.discovery.tools import PAGE_TEXT
from workrunner.api import Ask, Ctx, Done, NeedHelp, Outcome

PageReader = Callable[[str], served.Pages | None]


class Unreadable(Exception):
    """A page the reading needs could not be opened through the Doorway: help, never a guess."""


_CANDIDATE_FIELDS = ("file", "title", "propounded_by", "propounded_to", "set_number", "date_served")


def page_reader(ctx: Ctx, survey: dict[str, Any]) -> PageReader:
    """Every page of a file through the Doorway, read once per step; None for a file not on the matter."""
    sizes = {f["id"]: f["pages"] for f in survey["files"]}
    cache: dict[str, served.Pages] = {}

    def read(file_id: str) -> served.Pages | None:
        if file_id not in sizes:
            return None
        if file_id not in cache:
            query = {"matter": survey["matter"], "file": file_id}
            pages: served.Pages = {}
            for p in range(1, int(sizes[file_id]) + 1):
                got = ctx.read(PAGE_TEXT, {**query, "page": p})
                if not isinstance(got, dict) or not isinstance(got.get("text"), str | None) or got.get("error"):
                    raise Unreadable(f"{file_id} page {p}")
                pages[p] = got["text"]
            cache[file_id] = pages
        return cache[file_id]

    return read


def _shape_ok(finding: Any) -> bool:
    if not isinstance(finding, dict):
        return False
    lists = ("ask_names", "candidates", "sets")
    return all(isinstance(finding.get(k, []), list) for k in lists) and isinstance(finding.get("candidates"), list)


def _candidates(finding: dict[str, Any], survey: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """The candidates on the matter with code's verdict on each, and the files of unknown type to stop on."""
    on_matter = {f["id"] for f in survey["files"]}
    out, unknown, seen = [], [], set()
    for c in finding["candidates"]:
        if not isinstance(c, dict) or c.get("file") not in on_matter or c.get("file") in seen:
            continue
        seen.add(c["file"])
        decision = rules.decide(c, survey["our_client"])
        row = {k: c.get(k) for k in _CANDIDATE_FIELDS}
        row.update(
            set_type=rules.set_type_of(c.get("set_type")),
            is_response=bool(c.get("is_response")),
            response_on_matter=bool(c.get("response_on_matter")),
            owed=decision.owed,
            not_owed_because=decision.not_owed_because,
        )
        out.append(row)
        if decision.owed is None and not decision.excluded:
            unknown.append(c["file"])
    return out, unknown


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


def conclude(ctx: Ctx, survey: dict[str, Any], finding: Any) -> Outcome:
    """Turn the reader's finish into one of the step's endings. Saves the reading before every ending."""
    try:
        return _conclude(ctx, survey, finding)
    except Unreadable as exc:
        return NeedHelp("served_unreadable", tried=f"could not open {exc}")


def _conclude(ctx: Ctx, survey: dict[str, Any], finding: Any) -> Outcome:
    if not _shape_ok(finding):
        failures = ["the finish was not one JSON object with candidates, sets and caption"]
        ctx.save({"reading": None, "failed": failures})
        return Done({"failed": failures})
    pages = page_reader(ctx, survey)
    candidates, unknown = _candidates(finding, survey)
    readings = _owed_sets(finding, candidates, pages)
    caption, diffs, failures = _caption(finding, survey, pages)
    ask_names = [str(x) for x in finding.get("ask_names") or []]
    selection = rules.select([c["file"] for c in candidates if c["owed"]], ask_names)
    # Only the sets the job goes on with must read cleanly; before a question, every owed set is shown.
    chosen = [r for r in readings if r.result["file"] in selection.files] if not selection.question else readings
    failures += [f for r in chosen for f in r.failures]
    reading = {
        "candidates": candidates,
        "owed_sets": [r.result for r in chosen],
        "caption": caption,
        "caption_differences": diffs,
        "failed": failures,
    }
    ctx.save({"reading": reading, "failed": failures})
    if unknown:
        return NeedHelp("set_type_unknown", tried=f"papers of a type on no list: {', '.join(unknown)}")
    if selection.question:
        return Ask(selection.question)
    if failures:
        return Done(reading)  # the check fails it: the frame retries once with these findings, then help
    names = served.caption_names(caption)
    strangers = [r.result["file"] for r in chosen if rules.norm(r.result["propounded_by"]) not in names]
    if strangers:
        return NeedHelp("party_unmatched", tried=f"propounding party on no court filing: {', '.join(strangers)}")
    irregular = [r for r in chosen if r.irregular]
    if irregular:
        return NeedHelp("numbering_irregular", tried=" | ".join(_irregular_tried(r) for r in irregular))
    return Done(reading)
