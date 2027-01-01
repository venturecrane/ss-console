"""The finder's copies and earlier drafts, by code (split from ``served_find``, 2026-11-30).

Moved unchanged when the per-paper holds took ``served_find`` past the
module-size ceiling; ``served_find`` re-exports every name:

* ``fold_copies``: copies of one served set with different bytes (an emailed
  copy beside the filed one) are one candidate before any read;
* ``prior_drafts`` and ``with_priors``: a draft of a set already on the matter.
  The Operator's own delivered draft is named, not drafted again; any other
  draft of one set HOLDS that set for SMD (``served_holds.HAND_DRAFT``), where
  it once stopped the whole task.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import parties, served as served_mod, served_holds as holds, served_papers as papers
from .served import OPERATOR, SET_TYPES, ServedSet
from .served_docs import Doc, load as _load
from .served_page import _ASKING, _WORDS, _value, norm, set_numbers
from .served_slice import RESPONDING as _RESPONDING
from .served_slice import slice_requests as _slice

_DISCOVERY_FOLDER = re.compile(r"(?i)\b(?:discovery|def|deposition)")


Key = tuple[str, int, str, str, str]


def _set_key(d: Doc, kind: str) -> Key:
    """(type, set number, asking party, a signature of its requests, responding
    party), by code. Co-plaintiffs are each served the same requests: two papers
    whose responding lines name different parties are two sets, never copies.
    The signature is the numbering with the first and last request's opening
    words when code slices requests and reads the SET line and the asking
    party; else the paper's whole text."""
    nums, asking, responding = set_numbers(d.first), _value(_ASKING, d.first), _value(_RESPONDING, d.first)
    found = served_mod.numbered(_slice(d.pages, kind)[0]) if nums and asking else {}
    if found:
        ends = [norm(found[n])[:80] for n in (min(found), max(found))]
        return kind, nums[0], asking, ",".join(map(str, sorted(found))) + "|" + "|".join(ends), responding
    # No SET line: never folded (two form sets differ only in their boxes, which are not text).
    return kind, nums[0] if nums else 0, asking, norm(d.text) if nums else "", responding


def _home_rank(d: Doc) -> int:
    """A copy in the matter's discovery folder first, an email attachment last."""
    return 2 if d.kind == "attachment" else 0 if _DISCOVERY_FOLDER.search(d.folder) else 1


def fold_copies(f: Any, served: list[tuple[Doc, str]]) -> list[tuple[Doc, str]]:
    """Copies of one set with different bytes (an emailed copy beside the
    filed one, measured 2026-11-20) are one candidate, by code's own reading of
    type, set number and asking party, before any read, when the requests code
    slices number alike (else the paper's whole text matches). A candidate code
    cannot key stays its own, and two different papers under one label are both
    held at the read (``served_holds.TWO``)."""
    keys = {id(d): _fold_key(d, kind, served) for d, kind in served}
    groups: list[list[tuple[Doc, str]]] = []
    for d, kind in served:
        home = next((g for g in groups if _same_set(keys[id(d)], keys[id(g[0][0])])), None)
        if home is None:
            groups.append([(d, kind)])
        else:
            home.append((d, kind))
    out: list[tuple[Doc, str]] = []
    for g in groups:
        keep = min(g, key=lambda x: _home_rank(x[0]))
        for d, kind in g:
            if d is not keep[0]:
                keep[0].copies.append(f"{d.folder}/{d.name}")
                f.note(d, "served", False, f"a copy of {keep[0].name!r} (same type, set and asking party); not read",
                       set_type=kind, verdict="copy")  # fmt: skip
        out.append(keep)
    return out


def _fold_key(d: Doc, kind: str, served: list[tuple[Doc, str]]) -> Key:
    """A form beside another form keys by the $0 pixel read (checked numbers and
    revision, ``served_papers.form_signature``): its text cannot tell an emailed
    copy from a different form set. Every other candidate keys by ``_set_key``."""
    if kind == "form_interrogatories" and sum(k == kind for _d, k in served) > 1:
        sig = papers.form_signature(d.path)
        if sig:
            return kind, 0, "", sig, _value(_RESPONDING, d.first)
    return _set_key(d, kind)


def _same_set(key: Key, ok: Key) -> bool:
    """One set only when code reads one responding party on both papers: the other side
    serves the same set, word for word, on each party it sues (2026-12-03, a form and a
    special set to our client were folded into the twins served on the plaintiff and
    never read). A responding party code cannot read on either paper is no copy: both are read."""
    if ok[:2] != key[:2] or not key[3] or ok[3] != key[3]:
        return False
    if not (ok[4] and key[4] and parties.same(ok[4], key[4])):
        return False
    return _same_party(ok[2], key[2])


def _same_party(a: str, b: str) -> bool:
    return parties.same(a, b) if a and b else a == b


def _stem(name: str) -> str:
    return re.sub(r"(?i)\.docx?$", "", " ".join(name.split())).casefold()


def prior_drafts(data: Path, title: str) -> dict[tuple[str, int], list[str]]:
    """(set type, set number) -> the names of the drafts of it already on the
    matter, one per distinct name: the Operator's ("<title> - Responses to
    <kind>, Set <n> - ...", ``finish._names``) or any file named "DRAFT ...
    Responses to <kind>, Set <n>". A copy of one name in a second folder is
    one draft."""
    kinds = {label.lower(): k for k, (label, _r) in SET_TYPES.items()}
    rx = re.compile(rf"^{re.escape(title)} - Responses to (?P<kind>.+?), Set (?P<n>\w+) - ")
    out: dict[tuple[str, int], list[str]] = {}

    def add(key: tuple[str, int], name: str) -> None:
        got = out.setdefault(key, [])
        if _stem(name) not in {_stem(n) for n in got}:
            got.append(name)

    rows = [r for r in _load(Path(data) / "manifest.json", []) if isinstance(r, dict)]
    for r in rows:
        name = str(r.get("name") or "")
        m = rx.match(name)
        if m and m.group("kind").lower() in kinds:
            w = m.group("n")
            n = int(w) if w.isdigit() else _WORDS.get(w.lower())
            if n:
                add((kinds[m.group("kind").lower()], n), name)
                continue
        got = papers.draft_of(name)
        if got:
            add(got, name)
    return out


def with_priors(f: Any, prior: dict[tuple[str, int], list[str]], delivered: list[Any]) -> list[ServedSet]:
    """The kept sets, each with the draft of it an earlier Operator task
    delivered for the SAME served set (type, number and asking party) and that
    is on the matter as its only draft: named in the reply, revised from the
    delivery's thread, never drafted again (2026-11-23). Any other draft of a
    kept set (a hand "DRAFT ...", a draft for another party's set, a second
    draft) HOLDS that set for SMD (2026-11-30; it once stopped the task,
    ``served_prior_draft``, still the stop when every set is held). A task whose
    every Operator set already has a delivered draft stops."""
    out = []
    for s in f.keep:
        names = [] if s.held else prior.get((s.set_type, s.set_number)) or []
        if not names:
            out.append(s)
            continue
        ours = [
            d for d in delivered
            if (d.set_type, d.set_number) == (s.set_type, s.set_number)
            and parties.same(d.propounding_party, s.propounding_party) and _stem(d.document) == _stem(names[0])
        ]  # fmt: skip
        if len(names) == 1 and ours:
            out.append(replace(s, prior_draft=names[0], prior_task=ours[-1].task_id))
            f.note(None, "prior_draft", True, f"{s.label}: the Operator's delivered draft is on the matter; named, "
                   "not drafted", document=names[0], job=ours[-1].task_id)  # fmt: skip
            continue
        detail = f"a draft the Operator did not deliver for this set is on the matter: {' and '.join(map(repr, names))}"
        out.append(f.held(s, holds.HAND_DRAFT.format(names=", ".join(f'"{n}"' for n in names)), "served_prior_draft",
                          detail))  # fmt: skip
    if any(s.prior_draft for s in out) and not any(s.drafted_by == OPERATOR and not s.prior_draft for s in out):
        if not any(s.held for s in out):
            named = "; ".join(f"{s.label} ({s.prior_draft!r})" for s in out if s.prior_draft)
            raise holds.Stop(
                "served_prior_draft", f"every set the Operator drafts has a draft on the matter: {named}; a revision"
            )
    return out
