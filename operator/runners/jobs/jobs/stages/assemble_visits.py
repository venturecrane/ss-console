"""`assemble` in the visit-first form: fragments grouped by the visit their packet holds. $0.

In the per-window form a fragment joins a cluster on its date and the first
28 letters of the provider the writer named (``assemble.norm_provider``),
so one visit named two ways became two entries. In the visit-first form
(``runs/<unit>/visits.json``, ``stages/visit_cut``) code knows which visit
each answer is about: the answer of a visit packet (and of every part of a
large visit) is a fragment of that visit. Its first two lines are written
again from the visit's key, date of service and facility (plan: code writes
the date and provider lines, the writer the body), so every fragment of one
visit carries one date and one provider and ``merge`` joins them at $0.

A residual window's fragment joins a visit when its date and its provider,
as the firm's canon spells it, are that visit's date and facility; any
other is grouped as before.

A HISTORY visit (``relation.json``) has no packet: its whole entry is code's
(``layout.history_fragments``) and is a group of its own. A residual
window's fragment never joins it, so the short entry stays code's word for
word (``build_doc`` tells it by its lines) and the window's text is an entry
of its own.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..medchron.visits import layout as LY, record as R
from ..medchron.visits import signals as S
from ..medchron.visits.packets import VISIT, us_date
from .assemble import MAP_FILE, norm_provider


def applies(slug_dir: Path, unit: str, d: Path) -> bool:
    return R.is_visit_first(slug_dir, unit) and R.read(d) is not None


def history_fragments(d: Path) -> list[dict[str, Any]]:
    """The code-written entries of the unit's HISTORY visits, as fragments."""
    return LY.history_fragments(d)


def _rewrite(e: dict[str, Any], date: str, label: str) -> None:
    lines = e["text"].splitlines()
    lines[0] = us_date(date) + lines[0][10:] if len(lines[0]) >= 10 else us_date(date)
    if label and len(lines) > 1:
        head = lines[1]
        lines[1] = f"{label} |{head.split('|', 1)[1]}" if "|" in head else f"{label} | {head.strip()}"
        e["provider"] = label
    e["text"] = "\n".join(lines)
    e["date"] = date
    e["key"] = norm_provider(e["provider"])


def regroup(d: Path, entries: list[dict[str, Any]], canon: Any) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """(date, cluster key) -> fragments, one group per visit."""
    rec = R.read(d) or {}
    visits = R.visits_by_id(rec)
    by_key: dict[tuple[str, str], str] = {}
    hist = {str(e["vid"]) for e in entries if e.get("src") == LY.SRC}
    for vid, v in visits.items():
        if v.get("facility") and vid not in hist:
            by_key.setdefault((v["date"], S.facility_key(v["facility"])), vid)
    by_visit: dict[str, list[dict[str, Any]]] = {}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for e in entries:
        if e.get("src") == LY.SRC:
            groups.setdefault((e["date"], f"{norm_provider(e['provider'])}\x00{e['vid']}"), []).append(e)
            continue
        m = MAP_FILE.match(e["src"])
        row = R.packet_of(rec, int(m.group(1))) if m else None
        vid = str(row["vid"]) if row and row.get("kind") == VISIT else None
        if vid is None:
            prov = canon(e["provider"]) if canon is not None and e["provider"] else e["provider"]
            vid = by_key.get((e["date"], S.facility_key(prov)))
        if vid is not None and vid in visits:
            by_visit.setdefault(vid, []).append(e)
        else:
            groups.setdefault((e["date"], e["key"]), []).append(e)
    labels: dict[str, str] = {}
    for vid, frags in by_visit.items():
        v = visits[vid]
        # A visit no letterhead names keeps the provider its first fragment's writer named.
        label = v.get("facility") or frags[0]["provider"]
        labels[vid] = label
        for e in frags:
            _rewrite(e, v["date"], label)
        groups.setdefault((v["date"], f"{norm_provider(label)}\x00{vid}"), []).extend(frags)
    write_labels(d, labels)
    return groups


#: Each visit's provider line as assemble wrote it, by visit id (``visit_check.match``).
LABELS = "visit_labels.json"


def write_labels(d: Path, labels: dict[str, str]) -> None:
    """The provider line every fragment of each visit was given, so a reader of
    the entries ties an entry to the visit whose packet it was written from,
    a visit with no facility on its letterhead too, never re-matched by
    facility."""
    (Path(d) / LABELS).write_text(json.dumps(labels, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def read_labels(d: Path) -> dict[str, str]:
    try:
        got = json.loads((Path(d) / LABELS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def cluster_key(key: str) -> str:
    """The key a cluster header names (``merge`` compares a fragment's provider with it)."""
    return key.split("\x00", 1)[0]
