"""The document's two sections and the pages left out of it, as relation.json decided them. $0, no model.

In the visit-first form ``visit_cut`` decides each visit's relation to the
accident in the request (``relation``) and the listing of residual pages
(``listing``), and writes both to ``runs/<unit>/relation.json``. A HISTORY
visit is never sent to the writer: its whole entry is code's (``relation.entry``)
and joins the entries at ``assemble`` (``history_fragments``), so its
citations are numbered and remapped like every other entry's.

``build_doc`` prints the treatment entries first, by date, then the heading
``## Other Medical History`` with the code note NOTE, then the history entries
by date; an entry relation.json does not name as history is treatment.

Administrative and billing pages are left out (the firm's own words, 12-02:
admin pages can be left out; a medication list and aftercare are wanted). A
residual page of a listed kind other than KEPT_KINDS, and every billing page,
is written in no window (``left_out``, ``packets.build``); Limitations states
their counts in one code sentence (``limitations_lines``). The per-page record
stays in ``relation.json`` (``listed``, ``left_out``) and ``pages.jsonl``, for
SMD, never in the document.

Readers of the finished markdown split its body here (``split_body``,
``treatment_only``): the timeline, its gap bars and the Diagnostic
Highlights read the treatment entries only; the provider table reads every
entry. The update lane does not carry either section yet and refuses a
delivered chronology that has one (``update/body.TwoSections``).

A history entry is told by its first three lines (date, provider, code line)
with every citation taken out: the stages between ``assemble`` and
``build_doc`` change its citations (exhibit numbers, remapped pages) and
nothing else.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import listing as LS
from . import record as R
from . import relation as RL

HEADING = "Other Medical History"
HEAD_LINE = f"## {HEADING}"
NOTE = "Visits before the incident, and visits whose records name an unrelated reason. Each is listed with its pages."
#: Listed kinds the writer still reads in a window: the firm wants a
#: medication list and aftercare, an intake form carries the history, and the
#: diagnosis index points at pages. Every other listed kind is left out.
KEPT_KINDS = frozenset({"Medication list", "Patient education", "Intake form", LS.INDEX_OF_DIAGNOSES})
#: The one Limitations sentence on the pages left out (counts by code).
LEFT_OUT = (
    "{admin} administrative page{a} (consents, authorizations, court and insurer papers, blank pages) and "
    "{billing} billing page{b} in the records are not summarised."
)
#: The coverage gate's account of a file every residual page of which is left out.
LEFT_OUT_REASON = "every page of it is an administrative or billing page, left out by rule and counted in Limitations"
#: The src a history fragment carries through ``assemble``.
SRC = RL.NAME
#: A citation, a file name's own parentheses included ("Records (re-sent).pdf").
_CITE = re.compile(r"\((?:FILE:|Exhibit \d)(?:[^()]|\([^()]*\))*\)")
_HEAD = re.compile(rf"(?m)^{re.escape(HEAD_LINE)}\s*$")


def relation(run_dir: Path) -> dict[str, Any] | None:
    """``relation.json`` of a visit-first unit, or None (the per-window form, or no cut yet)."""
    p = Path(run_dir) / RL.NAME
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def _sent(run_dir: Path) -> set[str]:
    rec = R.read(Path(run_dir)) or {}
    return {str(p.get("vid")) for p in rec.get("packets") or [] if p.get("kind") == R.VISIT and p.get("vid")}


def history_rows(run_dir: Path) -> list[dict[str, Any]]:
    """relation.json's HISTORY visits written by code: an entry, and no visit packet sent to the writer."""
    rel = relation(run_dir)
    if rel is None:
        return []
    sent = _sent(run_dir)
    return [r for r in rel.get("visits") or []
            if r.get("relation") == RL.HISTORY and r.get("entry") and str(r.get("vid")) not in sent]  # fmt: skip


def key(text: str) -> str:
    """An entry's first three non-empty lines, citations out, whitespace collapsed."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()][:3]
    return " ".join(" ".join(_CITE.sub("", ln).split()) for ln in lines).lower()


def history_keys(run_dir: Path) -> set[str]:
    return {key(str(r["entry"])) for r in history_rows(run_dir)}


def history_fragments(run_dir: Path) -> list[dict[str, Any]]:
    """Each code-written history entry as an ``assemble`` fragment (``assemble.parse_maps``' shape).
    Its ``seen`` names the file id of each file its citations spell, as a
    chunk's FILE headers do, so a name two unit files share (one already
    ending in its extension) resolves to the visit's own file."""
    rec = R.read(Path(run_dir)) or {}
    out = []
    for r in history_rows(run_dir):
        text = str(r["entry"])
        prov = text.splitlines()[1].split("|", 1)[0].strip()
        seen: dict[str, set[str]] = {}
        for v in rec.get("visits") or []:
            if str(v.get("vid")) == str(r["vid"]):
                for w in v.get("kept") or []:
                    seen.setdefault(str(w.get("file")), set()).add(str(w.get("file_id")))
        out.append({"date": str(r["date"]), "provider": prov, "key": "", "text": text, "src": SRC, "seen": seen,
                    "vid": str(r["vid"])})  # fmt: skip
    return out


def split_body(body: str) -> tuple[str, str]:
    """(treatment part, history part) of a chronology body; the heading and its note belong to neither."""
    m = _HEAD.search(body)
    if m is None:
        return body, ""
    rest = body[m.end() :].lstrip("\n")
    if rest.startswith(NOTE):
        rest = rest[len(NOTE) :]
    return body[: m.start()].rstrip() + "\n", rest.lstrip("\n")


def treatment_only(md: str) -> str:
    """The whole chronology markdown with the Other Medical History section taken out."""
    m = _HEAD.search(md)
    if m is None:
        return md
    nxt = re.search(r"(?m)^## ", md[m.end() :])
    return md[: m.start()] + (md[m.end() + nxt.start() :] if nxt else "")


def body_lines(treatment: list[str], history: list[str]) -> list[str]:
    """``build_doc``'s body: the treatment entries, then the heading, its note and the history entries."""
    out = [e + "\n" for e in treatment]
    if history:
        out += [HEAD_LINE + "\n", NOTE + "\n", *(e + "\n" for e in history)]
    return out


def left_out(c: Any, listed: list[Any]) -> dict[str, Any]:
    """``{"admin": n, "billing": m, "pages": [[file id, page], ...]}``: the
    residual pages no window carries, for ``relation.json``. A listed page of a
    kind outside KEPT_KINDS is administrative; a page ``listing`` or the cut
    marked billing is billing. The counts are ``listing.kinds_left_out``'s
    (called after ``listing``, which marks itemization pages billing)."""
    kinds, n_billing = LS.kinds_left_out(c, listed)
    billing = LS.billing_left_out(c)  # a billing page carrying care is written in its window
    if not getattr(getattr(c, "switches", None), "billing_left_out", True):  # switched off: windows write them
        billing, n_billing = set(), 0
    admin = {(r.file_id, p) for r in listed if r.kind not in KEPT_KINDS for p in r.pages}
    return {"admin": sum(n for k, n in kinds.items() if k not in KEPT_KINDS), "billing": n_billing,
            "pages": sorted([f, p] for f, p in admin | billing)}  # fmt: skip


def left_out_pages(rel: dict[str, Any] | None) -> set[tuple[str, int]]:
    """The (file id, page) set ``left_out`` recorded in ``relation.json``."""
    lo = (rel or {}).get("left_out") or {}
    return {(str(f), int(p)) for f, p in lo.get("pages") or []}


def left_out_files(run_dir: Path) -> set[str]:
    """Files no visit keeps a page of and every residual page of which is left
    out: the writer never sees them (``coverage``: explained, not lost)."""
    gone = left_out_pages(relation(run_dir))
    rec = R.read(Path(run_dir)) if gone else None
    if not rec:
        return set()
    kept = {
        str(w.get("file_id")) for v in rec.get("visits") or [] for w in (v.get("kept") or []) + (v.get("addenda") or [])
    }
    return {
        str(r.get("file_id"))
        for r in rec.get("residual") or []
        if str(r.get("file_id")) not in kept
        and all((str(r.get("file_id")), int(p)) in gone for p in r.get("pages") or [])
    }


def limitations_lines(rel: dict[str, Any] | None, n_history: int) -> list[str]:
    """Limitations' lines on the split: the history count, and the one
    sentence on the pages left out; nothing when neither applies."""
    if rel is None:
        return []
    out: list[str] = []
    if n_history:
        out += ["", f"{HEADING} holds {n_history} visit{'' if n_history == 1 else 's'}, each listed with its pages."]
    lo = rel.get("left_out") or {}
    admin, billing = int(lo.get("admin") or 0), int(lo.get("billing") or 0)
    if admin or billing:
        line = LEFT_OUT.format(admin=admin, a="" if admin == 1 else "s", billing=billing, b="" if billing == 1 else "s")
        out += ["", line]
    return out


__all__ = ["HEADING", "HEAD_LINE", "KEPT_KINDS", "LEFT_OUT", "LEFT_OUT_REASON", "NOTE", "body_lines",
           "history_fragments", "history_keys", "history_rows", "key", "left_out", "left_out_files",
           "left_out_pages", "limitations_lines", "relation", "split_body", "treatment_only"]  # fmt: skip
