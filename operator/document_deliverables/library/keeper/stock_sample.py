"""Which of the firm's Word papers the reader pass reads, in two stages, and the count of the kinds the firm files
(2026-12-22).

A firm holds tens of thousands of Word files, most of them the same few hundred kinds of name over and over, so
the reader never reads everything. A file's **signature** is the words of its NAME that recur across matters:
lowercased, digits, dates and one-letter words gone, and every word found in fewer than :data:`COMMON_MATTERS`
matters dropped (a party's name drops out by its rarity, never by a list). A signature seen in at least
:data:`COMMON_MATTERS` matters is **common**; every other file is **rare**. The exclusions are
library_find.candidates' own (the Operator's uploads, the Document Library's matter, non-Word files, the byte
ceiling, held and retired files).

**Stage 1, count** (learn the kinds): per common signature, never split by owner, the newest :data:`COUNT_PER`
files not yet judged; and the rare pool, newest first, one file per distinct whole name, at most
:data:`RARE_MAX` in all (judged ones count against it). The reader names each file's kind and may keep a good
one there and then; a kind it says the firm does not make is recorded with its reason. A signature IS the kind most of its judged files were said to be (more than half); one with no such
kind is **mixed** and gets :data:`COUNT_PER` more on the next pass, at most :data:`MIXED_ROUNDS` times, then
stays mixed.

**Stage 2, fill** (stock per attorney): only once stage 1 has nothing left, and only for kinds not marked never
worth an example. Per kind and file owner (the ``ownerId`` mapped to a roster attorney where the papers kept so
far show whose that owner's papers are; else the owner as it is, and the reader names the signer), the newest
:data:`FILL_PER` files not yet judged from the signatures that are that kind, until that attorney holds
:data:`library_find.PER_ATTORNEY` of the kind, :data:`FILL_MAX` of the group were judged, or none are left. A kind
whose examples are all the firm's own (nobody's by name: its staff or a client signs it) is full for every owner once
the firm's one slot holds that many (:func:`firm_full`).

A pass takes at most :data:`PASS_MAX`. The **count** (:func:`report`, ``library-keeper/kinds-report.json``, read
by ``stock_keeper kinds``): the stage, per kind its description, the matters its signatures were seen in and
the examples held per attorney, the kinds never worth an example with their reasons, the mixed signatures, and
how many common signatures nobody has judged yet. Kind keys, descriptions, reasons and counts only.
"""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper_state as S

#: Stage 1: files judged per common signature in one round, newest first.
COUNT_PER = 3
#: Stage 1: the extra rounds a mixed signature gets before it stays mixed.
MIXED_ROUNDS = 2
#: Stage 1: the most rare files ever read, one per distinct whole name.
RARE_MAX = 300
#: Stage 2: files judged per kind and owner in one round, and in all.
FILL_PER = 4
FILL_MAX = 12
#: A signature, or a word of one, seen in fewer matters than this is rare.
COMMON_MATTERS = 5
#: The most files one pass gives the reader.
PASS_MAX = 20
REPORT = "kinds-report.json"
MIXED = "mixed"

Verdicts = Mapping[str, Mapping[str, Any]]


def tokens(name: str) -> list[str]:
    """A file name's words, in order, each once: lowercase letters only (a word with a digit is a date or a number)."""
    stem = re.sub(r"\.[a-z0-9]{1,5}$", "", str(name or "").casefold())
    return list(dict.fromkeys(t for t in re.findall(r"[a-z0-9]+", stem) if t.isalpha() and len(t) > 1))


def signatures(rows: Iterable[Mapping[str, Any]], common: int = COMMON_MATTERS) -> dict[str, str]:
    """Each file id's signature: its name's words found in at least ``common`` matters."""
    rows = list(rows)
    seen: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        for t in tokens(str(r.get("name") or "")):
            seen[t].add(str(r.get("matter_id")))
    return {str(r["id"]): " ".join(t for t in tokens(str(r.get("name") or "")) if len(seen[t]) >= common) for r in rows}


def sig_matters(rows: Iterable[Mapping[str, Any]], sig: Mapping[str, str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        out[sig.get(str(r["id"]), "")].add(str(r.get("matter_id")))
    return out


def by_id(judged: Verdicts) -> dict[str, Mapping[str, Any]]:
    """The verdicts by file id (any version): what was said of each file."""
    return {tag.split("|", 1)[0]: v for tag, v in judged.items() if isinstance(v, Mapping)}


class Sample:
    """The listing as the two stages see it: signatures, which are common, and what was said of each."""

    def __init__(self, rows: list[dict[str, Any]], judged: Verdicts, common: int = COMMON_MATTERS) -> None:
        self.rows = sorted(rows, key=lambda r: str(r.get("dateModified") or ""), reverse=True)
        self.sig = signatures(rows, common)
        self.where = sig_matters(rows, self.sig)
        self.common = {s for s, m in self.where.items() if s and len(m) >= common}
        self.said = by_id(judged)
        self.matter = {str(r["id"]): str(r.get("matter_id")) for r in rows}
        self.judged_n: Counter[str] = Counter()
        self.kinds_said: dict[str, Counter[str]] = defaultdict(Counter)
        for r in self.rows:
            fid = str(r["id"])
            if fid in self.said:
                s = self.sig[fid]
                self.judged_n[s] += 1
                if kind := str(self.said[fid].get("kind") or ""):
                    self.kinds_said[s][kind] += 1
        for fid, v in self.said.items():  # a judged file no longer a candidate (kept, held) still counts by its mark
            if fid not in self.matter and (s := str(v.get("signature") or "")):
                self.judged_n[s] += 1
                if kind := str(v.get("kind") or ""):
                    self.kinds_said[s][kind] += 1

    def is_common(self, fid: str) -> bool:
        return self.sig.get(fid, "") in self.common

    def kind_of(self, s: str) -> str:
        """The signature's kind (more than half of its named files said it), :data:`MIXED`, or '' (too few read)."""
        said = self.kinds_said.get(s) or Counter()
        if said:
            kind, n = said.most_common(1)[0]
            if 2 * n > sum(said.values()):
                return kind
        return MIXED if self.judged_n[s] >= COUNT_PER else ""

    def count_room(self, s: str) -> int:
        """How many more of the signature stage 1 reads now: up to the next round's quota, none once settled."""
        n, kind = self.judged_n[s], self.kind_of(s)
        if kind and kind != MIXED or n >= COUNT_PER * (1 + MIXED_ROUNDS):
            return 0
        return COUNT_PER * (n // COUNT_PER + 1) - n

    def count_plan(self) -> list[dict[str, Any]]:
        """Stage 1, in order: each common signature's newest unjudged, round by round across signatures, then the
        rare pool (module doc)."""
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        rare: dict[str, dict[str, Any]] = {}
        rare_done = {" ".join(tokens(str(r.get("name") or ""))) for r in self.rows
                     if str(r["id"]) in self.said and not self.is_common(str(r["id"]))}  # fmt: skip
        for r in self.rows:
            fid = str(r["id"])
            if fid in self.said:
                continue
            if self.is_common(fid):
                groups[self.sig[fid]].append(r)
            else:
                whole = " ".join(tokens(str(r.get("name") or "")))
                if whole not in rare_done:
                    rare.setdefault(whole, r)  # one of each whole name, its newest
        order = sorted(groups, key=lambda s: (-len(self.where[s]), s))
        room = {s: self.count_room(s) for s in order}
        picks = [groups[s][i] for i in range(COUNT_PER) for s in order if i < min(len(groups[s]), room[s])]
        return picks + list(rare.values())[: max(0, RARE_MAX - len(rare_done))]

    def fill_plan(self, owners: Mapping[str, str], held: Mapping[str, Counter[str]],
                  no_example: Mapping[str, Any]) -> list[dict[str, Any]]:  # fmt: skip
        """Stage 2, in order: per kind and owner the newest unjudged of that kind's signatures (module doc)."""
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        done: Counter[tuple[str, str]] = Counter()
        kinds = {s: self.kind_of(s) for s in self.common}
        for r in self.rows:
            fid = str(r["id"])
            kind = kinds.get(self.sig[fid], "")
            if not kind or kind == MIXED or kind in no_example or firm_full(kind, held.get(kind, Counter())):
                continue
            owner = str(r.get("ownerId") or "")
            key = (kind, owners.get(owner) or f"owner:{owner}")
            if fid in self.said:
                done[key] += 1
            else:
                groups[key].append(r)
        order = sorted(k for k in groups if held.get(k[0], Counter())[k[1]] < F.PER_ATTORNEY and done[k] < FILL_MAX)
        room = {k: min(FILL_PER, FILL_MAX - done[k]) for k in order}
        return [groups[k][i] for i in range(FILL_PER) for k in order if i < min(len(groups[k]), room[k])]


def firm_full(kind: str, held: Counter[str]) -> bool:
    """The kind is one no attorney's papers are held of, and the firm's own slot (the key '') is full: no owner's
    files are read for more of it. Never a registry slot: the Operator drafts those for an attorney, whose own are
    still looked for beside the firm's."""
    if kind in F.registry_slots():
        return False
    return held[""] >= F.PER_ATTORNEY and not any(n for who, n in held.items() if who)


_DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}")


def day_of(value: Any) -> str:
    """A listing date as its UTC day (``YYYY-MM-DD``), or '': ISO 8601 with ``Z``, an offset or a fraction, or a
    date alone. A time with an offset is moved to UTC; one with none is read as UTC."""
    text = str(value or "").strip()
    if not _DAY.match(text):
        return ""
    try:
        when = datetime.fromisoformat(text.replace("z", "Z"))
    except ValueError:
        return ""
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.strftime("%Y-%m-%d")


def recent(rows: list[dict[str, Any]], months: int, now: float,
           counts: dict[str, int] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """Only the files saved (``dateModified``, else ``dateCreated``) within ``months`` of ``now``; one with no
    readable date is counted ``undated`` and left out, one before the line ``too_old``."""
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(now - months * 30.44 * 86400))
    tally = counts if counts is not None else {}
    tally.update(too_old=0, undated=0)
    out = []
    for r in rows:
        day = next((d for d in (day_of(r.get("dateModified")), day_of(r.get("dateCreated"))) if d), "")
        code = "undated" if not day else "too_old" if day < cutoff else ""
        if code:
            tally[code] += 1
        else:
            out.append(r)
    tally["recent"] = len(out)
    return out


def newness(sample: Sample, now: float) -> str:
    """How many common signatures were FIRST seen (earliest ``dateCreated``) within the last 365 days, how many
    before, and per year: how often the firm starts a new kind of name."""
    first: dict[str, str] = {}
    for r in sample.rows:
        s, made = sample.sig[str(r["id"])], str(r.get("dateCreated") or "")
        if s in sample.common and made and (s not in first or made < first[s]):
            first[s] = made
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(now - 365 * 86400))
    recent = sum(1 for d in first.values() if d[:10] >= cutoff)
    per_year = ",".join(f"{y}:{n}" for y, n in sorted(Counter(d[:4] for d in first.values()).items()))
    return (
        f"STOCKREADER newness signatures_common {len(sample.common)} first_seen_last_365d {recent} "
        f"older {len(first) - recent} undated {len(sample.common) - len(first)} by_year {per_year or 'none'}"
    )


def _akey(name: str) -> str:
    from operator_connector_sdk.library.caller import attorney_key

    return attorney_key(name)


def held_by_attorney(keeper: Path) -> dict[str, Counter[str]]:
    """Examples held per kind and attorney key, from what the keeper and the readers kept (no seat call)."""
    from document_deliverables.library.keeper.stock_plan import HOLDING

    out: dict[str, Counter[str]] = defaultdict(Counter)
    for s in S.read_json(keeper / "submitted.json", {}).values():
        if isinstance(s, dict) and s.get("status") in HOLDING:
            out[str(s.get("kind") or "")][str(s.get("attorney_key") or "")] += 1
    for k in S.read_json(keeper / F.KEPT, {}).values():
        if isinstance(k, dict):
            out[str(k.get("kind") or "")][_akey(str(k.get("attorney") or ""))] += 1
    return out


def owners(keeper: Path, rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Each file owner whose papers kept so far name ONE attorney: owner id -> that attorney key. An owner whose
    kept papers name more than one (a staff member saving for several attorneys) is matched to none: its papers
    are filled as its own group, never as one attorney's."""
    owner_of = {str(r["id"]): str(r.get("ownerId") or "") for r in rows}
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    for fid, s in S.read_json(keeper / "submitted.json", {}).items():
        if isinstance(s, dict) and owner_of.get(fid) and s.get("attorney_key"):
            votes[owner_of[fid]][str(s["attorney_key"])] += 1
    for fid, k in S.read_json(keeper / F.KEPT, {}).items():
        if isinstance(k, dict) and owner_of.get(fid) and k.get("attorney"):
            votes[owner_of[fid]][_akey(str(k["attorney"]))] += 1
    return {o: next(iter(c)) for o, c in votes.items() if len(c) == 1}


def plan(keeper: Path, rows: list[dict[str, Any]], judged: Verdicts, no_example: Mapping[str, Any],
         skip: set[str] = frozenset(), limit: int | None = PASS_MAX) -> tuple[str, list[dict[str, Any]]]:  # type: ignore[assignment]  # fmt: skip
    """(the stage, the files to read): stage 1 while it has any, then stage 2. ``skip``: ids passed over now
    (the seat behind). ``limit``: None for the whole stage."""
    sample = Sample(rows, judged)
    picks = [r for r in sample.count_plan() if str(r["id"]) not in skip]
    stage = "count"
    if not picks:
        stage = "fill"
        found = sample.fill_plan(owners(keeper, rows), held_by_attorney(keeper), no_example)
        picks = [r for r in found if str(r["id"]) not in skip]
    return (stage if picks else "done"), picks if limit is None else picks[:limit]


def _reason(mark: Any) -> str:
    """A kind's never-an-example reasons, as one line (stock_reader_answer: one per paper said so)."""
    mark = mark if isinstance(mark, Mapping) else {}
    return "; ".join(str(r) for r in mark.get("reasons") or () if r)[:400]


def report(keeper: Path, rows: list[dict[str, Any]], judged: Verdicts, no_example: Mapping[str, Any],
           named: Mapping[str, str] | None = None) -> dict[str, Any]:  # fmt: skip
    """The count (module doc). ``judged``: the reader's verdicts by ``id|version``; ``no_example``: kind ->
    {reason}; ``named``: descriptions readers gave kinds that hold no example yet."""
    sample = Sample(rows, judged)
    matters: dict[str, set[str]] = defaultdict(set)
    mixed = 0
    for s in sample.common:
        kind = sample.kind_of(s)
        mixed += kind == MIXED
        if kind and kind != MIXED:
            matters[kind] |= sample.where[s]
    for fid, v in sample.said.items():  # a rare file's kind counts its own matter
        if v.get("kind") and fid in sample.sig and not sample.is_common(fid):
            matters[str(v["kind"])].add(sample.matter[fid])
    held = held_by_attorney(keeper)
    described = {**dict(named or {}), **{k: d for k, d in F.held_kinds(keeper) if d}}
    keys = sorted({*matters, *(k for k, c in held.items() if k and sum(c.values()))})
    stage, _picks = plan(keeper, rows, judged, no_example, limit=1)
    return {
        "at": int(time.time()),
        "stage": stage,
        "kinds": {
            k: {
                "describe": described.get(k, ""),
                "matters": len(matters.get(k, ())),
                "examples": dict(sorted(held.get(k, Counter()).items())),
                **({"no_example": _reason(no_example.get(k))} if k in no_example else {}),
            }
            for k in keys
        },
        "no_example": {k: _reason(v) for k, v in sorted(no_example.items())},
        "signatures": len(sample.common),
        "mixed_signatures": mixed,
        "unjudged_signatures": sum(1 for s in sample.common if not sample.judged_n[s]),
    }


def triage_line(doc: Mapping[str, Any]) -> str:
    kinds = doc.get("kinds") or {}
    with_examples = sum(1 for v in kinds.values() if sum((v.get("examples") or {}).values()))
    return f"STOCKKINDS {len(kinds)} {with_examples} {int(doc.get('unjudged_signatures') or 0)}"


def table(doc: Mapping[str, Any]) -> str:
    """The count as the Captain's reading of it: the stage, kind keys, descriptions, reasons and counts only."""
    lines = [triage_line(doc), f"stage {doc.get('stage', '')} mixed_signatures {doc.get('mixed_signatures', 0)}",
             "kind | matters | examples (per attorney) | description"]  # fmt: skip
    for k, v in sorted((doc.get("kinds") or {}).items(), key=lambda kv: -int(kv[1].get("matters") or 0)):
        per = sorted((v.get("examples") or {}).values(), reverse=True)
        never = f" [no example: {v['no_example']}]" if "no_example" in v else ""
        lines.append(
            f"{k} | {v.get('matters', 0)} | {sum(per)} ({','.join(map(str, per)) or '0'}) | {v.get('describe', '')}"
            f"{never}"
        )
    return "\n".join(lines)


__all__ = ["COMMON_MATTERS", "COUNT_PER", "FILL_MAX", "FILL_PER", "MIXED", "MIXED_ROUNDS", "PASS_MAX", "RARE_MAX",
           "REPORT", "Sample", "newness", "owners", "plan", "recent", "report", "signatures", "table", "tokens"]  # fmt: skip
