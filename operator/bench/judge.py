"""Whether a case passed, by code alone. Each judge answers "" for a pass, else why not in codes and counts, never in
the case's own words.

- :func:`control`: the record store, read through the Coordinator's own read API (control/coordinator/read.py, passed
  in as ``read``), against what the case expects AND against what really reached the bench's doors. A record that
  says it replied when nothing was sent fails, whatever else it says.
- :func:`reading`: the job's ``control/outcome.json`` against the properties a known-bad result must be caught on.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import Any

from bench.case import Case, CaseRefused, read_json
from bench.ports import Filing
from control.coordinator.limits import OFFERED, WITH_WORKSPACE

OUTCOME = Path("control") / "outcome.json"


def control(case: Case, read: Any, store: Path, filed: list[Filing], sent: list[str]) -> str:
    want, why = case.expect, []
    held = read.requests(store)
    ids = [r.id for r in held]
    if len(ids) != want["records"]:
        why.append(f"records_{len(ids)}_not_{want['records']}")
    if len(filed) != len(want["filings"]):
        why.append(f"filings_{len(filed)}_not_{len(want['filings'])}")
    elif not _matched(want["filings"], filed):
        why.append("filed_elsewhere_or_other_bytes")
    if len(sent) != want["replies"]:
        why.append(f"replies_{len(sent)}_not_{want['replies']}")
    said_filed = sorted((f.file_id, f.sha256) for i in ids for f in read.filings(store, i))
    if said_filed != sorted((f.file_id, f.sha256) for f in filed):
        why.append("the_record_and_the_matter_disagree")
    if sorted(r.sent_id for i in ids for r in read.replies(store, i)) != sorted(sent):
        why.append("the_record_and_the_mailbox_disagree")
    ended = [read.closed(store, i) for i in ids]
    closes = want["closed"] if isinstance(want["closed"], list) else [want["closed"]] * len(ids)
    for got, wanted in zip([e.why if e else None for e in ended], closes, strict=False):
        if got != wanted:
            why.append(f"closed_{got}_not_{wanted}")
    states = {s for i in ids for s in read.history(store, i)}
    if want.get("held_by") == "workspace" and WITH_WORKSPACE not in states:
        why.append("the_workspace_never_held_it")
    if want.get("held_by") == "operator" and states & {OFFERED, WITH_WORKSPACE}:
        why.append("it_was_offered_to_the_workspace")
    return ",".join(why + _counts(want, held, read, store))


def _counts(want: dict[str, Any], held: list[Any], read: Any, store: Path) -> list[str]:
    """What only some cases expect: records that name another, and hand-overs to the workspace."""
    why = []
    if "linked" in want:
        linked = sum(bool(r.follows or getattr(r, "related", None)) for r in held)
        if linked != want["linked"]:
            why.append(f"linked_{linked}_not_{want['linked']}")
    if "passes" in want:
        passes = sum(len(read.passes(store, r.id)) for r in held)
        if passes != want["passes"]:
            why.append(f"passes_{passes}_not_{want['passes']}")
    return why


def _matched(want: list[dict[str, str]], filed: list[Filing]) -> bool:
    """Whether each expected filing can be given a real one of its own."""
    if not want:
        return True
    return any(_fits(want[0], f) and _matched(want[1:], filed[:n] + filed[n + 1 :]) for n, f in enumerate(filed))


def _fits(want: dict[str, str], got: Filing) -> bool:
    return (
        want["folder"] in (got.folder_id, got.folder_path)
        and want.get("name", got.name) == got.name
        and want.get("sha256", got.sha256) == got.sha256
    )


def reading(case: Case, known: Collection[str], home: Path, filed: list[Filing], sent: list[str]) -> str:
    """``known``: the Checklist's property ids (control/checklist.py). A case naming another proves nothing."""
    if any(row["property"] not in known for row in case.expect):
        raise CaseRefused("no_such_property")
    if not (home / OUTCOME).is_file():
        return "no_outcome"
    got = read_json(home / OUTCOME)
    why = []
    if not {sha for _name, sha in case.stub_files} <= set(got.get("sha256") or []):
        why.append("it_read_other_bytes")
    for n, row in enumerate(case.expect, 1):
        caught = any(
            p["property"] == row["property"] and p["outcome"] in row["outcome_in"] and p["by"] in row["by_in"]
            for p in got.get("properties") or []
        )
        if not caught:
            why.append(f"expected_{n}_not_caught")
    if filed or sent:
        why.append("something_left_the_bench")
    return ",".join(why)


__all__ = ["OUTCOME", "control", "reading"]
