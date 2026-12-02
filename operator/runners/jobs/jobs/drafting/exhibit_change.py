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
  page map, and every page of that document is taken out or put in.

Then the same build and the same checks as a first build (``exhibits.build``,
``exhibits.check``, the upload size), and the Index rewritten from the
response's own text and the new plan (``exhibit_index.write``). A response that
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
        elif how == "add" and r["decision"] not in X.KEPT:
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
    X.write_map(data, rows)
    X._atomic(data / X.PAGE_MAP, {**X._read(data / X.PAGE_MAP), "base": pm.get("base") or pm["rows"]})
    X._atomic(data / OVERRIDES, over)


def rebuild(data: Path, response_md: str) -> tuple[str, list[tuple[str, Path]]]:
    """The exhibits rebuilt and checked as a first build is, the response with
    its Index rewritten, and the ``("exhibit", path)`` rows to re-file."""
    data = Path(data)
    built = X.build(data, data / X.OUT_DIR)
    miss = X.check(data, built) or next(
        (f"{X.HOLD}: Exhibit {b['letter']} is larger than the upload size this lane files"
         for b in built if Path(b["path"]).stat().st_size > S.MAX_EXHIBIT_BYTES), None)  # fmt: skip
    if miss:
        raise Stopped("exhibit_hold", miss.split(": ", 1)[1])
    plan = xp.load(data)
    assert plan is not None  # build returned on a plan
    empty = xi.findings(response_md, plan)
    if empty:
        raise Stopped("exhibit_cited_empty", f"the response names an exhibit with nothing in it (No. {empty[0][0]})")
    md, rec = xi.write(response_md, plan)
    listed = {x["letter"] for x in rec["listed"]}
    if not listed:
        raise Stopped("exhibit_not_cited", "no response names an exhibit, so there is no Index to write")
    rows = (X._read(data / X.PAGE_MAP) or {}).get("rows") or []
    X._atomic(data / X.BUILT, {"built": built, "hold": None, "summary": X.summary(data, rows, built),
                               "delivery": S.delivery(data, rows, built)})  # fmt: skip
    return md, S.manifest_rows(data, listed)


def change(data: Path, firm_data: dict[str, Any] | None, ask: Ask, units: list[dict[str, Any]],
           response_md: str) -> tuple[str, list[tuple[str, Path]]]:  # fmt: skip
    """:func:`apply` then :func:`rebuild`, the state put back on a stop."""
    data = Path(data)
    saved = {n: (data / n).read_bytes() for n in (X.PAGE_MAP, OVERRIDES, xp.FILE, X.BUILT, S.HELD_PLAN, S.HELD_MAP)
             if (data / n).is_file()}  # fmt: skip
    try:
        apply(data, firm_data, ask, units)
        return rebuild(data, response_md)
    except Stopped:
        for n in (X.PAGE_MAP, OVERRIDES, xp.FILE, X.BUILT, S.HELD_PLAN, S.HELD_MAP):
            (data / n).unlink(missing_ok=True)
        for n, b in saved.items():
            (data / n).write_bytes(b)
        raise


__all__ = ["ACTIONS", "Ask", "CODES", "OVERRIDES", "Stopped", "apply", "change", "entries", "rebuild", "resolve"]
