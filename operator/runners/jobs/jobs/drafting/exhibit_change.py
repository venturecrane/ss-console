"""A change to a delivered response's exhibits: add them, or take one document out or put one in.

WHY (owner, 2026-12-02: a deliverable includes its changes). Three asks,
a closed list (:data:`ACTIONS`); which one the attorney made, and the words
naming a document, come to this module from the change lane. Everything after
that is code:

* ``add_all``: a delivered production response with no exhibits (held, or the
  build off at the time). The held plan and page map are put back; when every
  page is already decided the exhibits are rebuilt at $0, else the change job
  runs the paid readings (``exhibit_stage.stage``) as a first build does.
* ``remove`` / ``add``: one document, named in the attorney's words, resolved by
  code against the job's own Index entries (:func:`resolve`: the exact file
  name, the one name the words are part of, or the reply's own "the third
  document listed for Exhibit A" / "Exhibit A, document 3"). Anything else, or
  more than one match, is a stop for SMD: never a model's guess. The choice is
  saved (:data:`OVERRIDES`) so a later change keeps it, laid over the decided
  page map, and every page of that document is taken out or put in, except
  that another person's page is never put in (a document that is all another
  person's is a stop).

Then the same holds, build and checks as a first build (a joint matter, an
exhibit losing most of its client pages, ``exhibits.build``, ``exhibits.check``,
the upload size), and the Index rewritten from the response's own text and the
new plan, where the firm places it (``exhibit_index.write`` or ``alone``). A response that
names an exhibit the change emptied, or that names none at all, is a stop: the
response's words are the drafting lane's to change, not this module's.

A stop is :class:`Stopped`, its ``code`` one of :data:`CODES`; nothing is
re-filed. The files to re-file are ``exhibit_stage.manifest_rows``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import exhibit_index as xi, exhibit_plan as xp, exhibit_stage as S, exhibits as X

ACTIONS = ("add_all", "remove", "add")
OVERRIDES = "exhibit-overrides.json"
#: The stop codes: the words name no Index entry or more than one; the
#: document still needs a paid read; the response names an exhibit with
#: nothing in it, or none; the rebuilt exhibits failed a first build's checks.
CODES = ("exhibit_unnamed", "exhibit_ambiguous", "exhibit_readings_needed", "exhibit_cited_empty",
         "exhibit_not_cited", "exhibit_hold")  # fmt: skip
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_BY_PLACE = (
    re.compile(r"\b(?P<ord>" + "|".join(_ORDINALS) + r")\s+document\b.*?\bexhibit\s+(?P<letter>[a-z])\b", re.I),
    re.compile(r"\bexhibit\s+(?P<letter>[a-z])\s*,?\s*(?:document|doc\.?|item|no\.?|#)\s*(?P<num>\d{1,3})\b", re.I),
)


class Stopped(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass(frozen=True)
class Ask:
    action: str
    document: str | None = None

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"action {self.action!r} is not one of {ACTIONS}")
        if (self.action == "add_all") != (self.document is None):
            raise ValueError("add_all names no document; remove and add name one")


# ---- naming the document --------------------------------------------------------------------
def _norm(s: str) -> str:
    s = re.sub(r"\.(pdf|docx?|jpe?g|png|tiff?)\b", " ", s.lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def entries(data: Path, indexed: bool = True) -> list[dict[str, Any]]:
    """The documents with their letter and position: as the delivered Index lists
    them (``indexed``, what "take out" names), else as the firm's table placed
    them, a document left out whole included (what "put in" names)."""
    placed = xp.load(Path(data), pages=indexed) or {"exhibits": []}
    return [{"id": str(f["id"]), "name": str(f.get("name") or f["id"]), "letter": e["letter"], "position": i}
            for e in placed["exhibits"] for i, f in enumerate(e["files"], 1)]  # fmt: skip


def resolve(data: Path, words: str, indexed: bool = True) -> str:
    """The file id the attorney's words name, by code; else ``Stopped``."""
    rows = entries(data, indexed)
    for pat in _BY_PLACE:
        m = pat.search(words)
        if m:
            n = _ORDINALS.index(m["ord"].lower()) + 1 if m.groupdict().get("ord") else int(m["num"])
            hit = [r for r in rows if r["letter"] == m["letter"].upper() and r["position"] == n]
            if len(hit) == 1:
                return hit[0]["id"]
            raise Stopped("exhibit_unnamed", f"Exhibit {m['letter'].upper()} lists no document {n}")
    said = _norm(words)
    if not said:
        raise Stopped("exhibit_unnamed", "the ask names no document")
    # Whole words only (review 2026-12-02): "ER records" is not part of "Banner Records.pdf".
    for match in (lambda r: _norm(r["name"]) == said, lambda r: f" {said} " in f" {_norm(r['name'])} "):
        hit = {r["id"] for r in rows if match(r)}
        if len(hit) == 1:
            return hit.pop()
        if len(hit) > 1:
            raise Stopped("exhibit_ambiguous", f"the words match {len(hit)} documents in the Index")
    raise Stopped("exhibit_unnamed", "the words match no document in the Index")


# ---- applying the ask -----------------------------------------------------------------------
def _overrides(data: Path) -> dict[str, str]:
    got = X._read(Path(data) / OVERRIDES)
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def _unhold(data: Path) -> None:
    """Put a held plan and page map back, so the exhibits can be built."""
    for held, live in ((S.HELD_PLAN, xp.FILE), (S.HELD_MAP, X.PAGE_MAP)):
        if (data / held).is_file():
            (data / held).replace(data / live)
    (data / X.BUILT).unlink(missing_ok=True)


def _laid(rows: list[dict[str, Any]], over: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        how = over.get(str(r["id"]))
        if how == "remove":
            r = {**r, "decision": "leave_out_named", "kind": "removed"}
        elif how == "add" and r["decision"] not in X.KEPT and r.get("whose") != "other":
            # Never another person's page (review r32, 2026-12-02): "put the
            # ER records in" puts the client's pages in, not a stranger's.
            if r["decision"] == "needs_read":
                raise Stopped("exhibit_readings_needed", f"document {r['id']} has a page not yet read")
            r = {**r, "decision": "keep_named"}
        out.append(r)
    return out


def apply(data: Path, firm_data: dict[str, Any] | None, ask: Ask, units: list[dict[str, Any]]) -> None:
    """The ask laid over the saved page map (``remove`` / ``add``), or the held
    exhibits put back (``add_all``). Raises ``Stopped``; writes nothing on a stop."""
    data = Path(data)
    if ask.action == "add_all":
        _unhold(data)
        if xp.load(data, pages=False) is None:
            xp.run(data, firm_data, units)
        pm = X._read(data / X.PAGE_MAP)
        if pm is None or any(r["decision"] == "needs_read" for r in pm["rows"]):
            raise Stopped("exhibit_readings_needed", "the pages are not all read: run exhibit_stage.stage")
        return
    pm = X._read(data / X.PAGE_MAP)
    if pm is None:
        raise Stopped("exhibit_readings_needed", "this job has no decided page map")
    fid = resolve(data, str(ask.document), indexed=ask.action == "remove")
    over = {**_overrides(data), fid: ask.action}
    rows = _laid(pm.get("base") or pm["rows"], over)
    if ask.action == "add" and not any(r["id"] == fid and r["decision"] in X.KEPT for r in rows):
        raise Stopped("exhibit_hold", f"document {fid} has no page to put in: another person's pages never are")
    X.write_map(data, rows)
    X._atomic(data / X.PAGE_MAP, {**X._read(data / X.PAGE_MAP), "base": pm.get("base") or pm["rows"]})
    X._atomic(data / OVERRIDES, over)


def _first_build_holds(data: Path) -> None:
    """The holds a first build makes before it builds (``exhibit_stage.stage``):
    a joint matter, and an exhibit that would lose most of its client pages.
    A document the attorney took out is theirs, not a loss. WHY (review r32,
    2026-12-02): a change rebuilt past both, so it could file an exhibit a
    first build would have held for SMD."""
    facts = X._read(data / "facts.json")
    if isinstance(facts, dict) and S._joint(facts):
        raise Stopped("exhibit_hold", "a matter with more than one client")
    rows = (X._read(data / X.PAGE_MAP) or {}).get("rows") or []
    lost = S._lost([r for r in rows if r.get("kind") != "removed"])
    if lost:
        raise Stopped("exhibit_hold", lost)


def rebuild(data: Path, response_md: str, firm_data: dict[str, Any] | None = None,
            unit_data: Path | None = None) -> tuple[str, list[tuple[str, Path]]]:  # fmt: skip
    """The exhibits rebuilt and checked as a first build is, the response with
    its Index rewritten where the firm places it, and the rows to re-file:
    ``("exhibit", path)`` each, and ``("exhibit_index", path)`` for the
    stand-alone index's markdown when the firm files the index as its own
    document (``exhibit_plan.index_alone``; written in ``unit_data``, default
    ``data``). WHY (review r32, 2026-12-02): a change always wrote the index
    into the response, against the firm's placement."""
    data = Path(data)
    built = build_checked(data)
    return index_rows(data, response_md, firm_data, unit_data, built)


def build_checked(data: Path) -> list[dict[str, Any]]:
    """The build half of :func:`rebuild`: the exhibits built and held to a first
    build's checks; ``Stopped`` (``exhibit_hold``) when one fails."""
    data = Path(data)
    _first_build_holds(data)
    built = X.build(data, data / X.OUT_DIR)
    miss = X.check(data, built) or next(
        (f"{X.HOLD}: Exhibit {b['letter']} is larger than the upload size this lane files"
         for b in built if Path(b["path"]).stat().st_size > S.MAX_EXHIBIT_BYTES), None)  # fmt: skip
    if miss:
        raise Stopped("exhibit_hold", miss.split(": ", 1)[1])
    return built


def index_rows(data: Path, response_md: str, firm_data: dict[str, Any] | None, unit_data: Path | None = None,
               built: list[dict[str, Any]] | None = None) -> tuple[str, list[tuple[str, Path]]]:  # fmt: skip
    """The index half of :func:`rebuild`, on exhibits already built: the Index
    written from the letters ``response_md`` cites, where the firm places it,
    and the rows to file (``exhibit_stage.manifest_rows``: every letter the
    Index lists has its built file). ``built`` given: the build record is
    written from it (a rebuild); None: the record the build stage wrote is kept
    (a revision's, ``revise/exhibits_run.py``), so nothing is built twice."""
    data = Path(data)
    plan = xp.load(data)
    if plan is None:
        raise Stopped("exhibit_hold", "the exhibit plan is gone")
    empty = xi.findings(response_md, plan)
    if empty:
        raise Stopped("exhibit_cited_empty", f"the response names an exhibit with nothing in it (No. {empty[0][0]})")
    alone = xp.index_alone(firm_data)
    unit = Path(unit_data) if unit_data is not None else data
    md, rec = xi.alone(response_md, plan, unit) if alone else xi.write(response_md, plan)
    listed = {x["letter"] for x in rec["listed"]}
    if not listed:
        raise Stopped("exhibit_not_cited", "no response names an exhibit, so there is no Index to write")
    if built is not None:
        rows = (X._read(data / X.PAGE_MAP) or {}).get("rows") or []
        X._atomic(data / X.BUILT, {"built": built, "hold": None, "summary": X.summary(data, rows, built),
                                   "delivery": S.delivery(data, rows, built)})  # fmt: skip
    else:
        xi.keep(unit, rec)
    out = S.manifest_rows(data, listed)
    return md, [*out, ("exhibit_index", unit / xi.ALONE_MD)] if alone else out


#: The job's exhibit files a change may write, put back as they were on any failure.
_STATE = (X.PAGE_MAP, OVERRIDES, xp.FILE, X.BUILT, S.HELD_PLAN, S.HELD_MAP)


def change(data: Path, firm_data: dict[str, Any] | None, ask: Ask, units: list[dict[str, Any]],
           response_md: str, unit_data: Path | None = None) -> tuple[str, list[tuple[str, Path]]]:  # fmt: skip
    """:func:`apply` then :func:`rebuild`, the state put back on any failure,
    a stop or an error. WHY (review r32, 2026-12-02): only a stop put it back,
    so a crash mid-build left a half-changed page map the next change read."""
    data = Path(data)
    saved = {n: (data / n).read_bytes() for n in _STATE if (data / n).is_file()}
    done = False
    try:
        apply(data, firm_data, ask, units)
        got = rebuild(data, response_md, firm_data, unit_data)
        done = True
        return got
    finally:
        if not done:
            for n in _STATE:
                (data / n).unlink(missing_ok=True)
            for n, b in saved.items():
                (data / n).write_bytes(b)


__all__ = ["ACTIONS", "Ask", "CODES", "OVERRIDES", "Stopped", "apply", "build_checked", "change", "entries",
           "index_rows", "rebuild", "resolve"]  # fmt: skip
