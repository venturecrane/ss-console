"""The voice a firm's document is written in: the firm's baseline, varied for the attorney it is for
(the Captain, 2026-12-10; ADR 0083's layers: firm base voice, then the person the document is written as).

ONE SELECTION, BOTH ROUTES. The seat's drafting kind (runners/tasks/tasks/drafting/library_examples.py) and
the client workspace's route (document_deliverables/library/by_hand/voice_inputs.py) both call :func:`select` and both say
the result to their drafter with :func:`brief`, so the same matter, kind and attorney give the same voice
whichever route drafts it. Which attorney is not decided here: the caller passes the one its route decides
(the matter's responsible attorney unless the request names another, resolver.choose_signer).

THE TWO LAYERS, each from the firm's own documents and records, never from words SMD wrote:

* ``firm``: the firm's baseline. Its own finished documents of this kind accepted into the Document Library
  for no attorney, and its firm-wide wording rules.
* ``own``: the attorney's variation. That attorney's own finished documents of this kind, the wording rules
  that name that attorney, and the preferences that attorney recorded
  about their own work (the seat's root-installed ``preferences/``, matched by the roster's emails for the
  attorney; spec_applier/preferences.py installs them, shared/person_prefs.py names the manifest).

WHAT A MISSING LAYER DOES. An attorney with no finished document of their own of this kind gets the firm's
baseline alone for the voice, and the record says so (:data:`BASELINE_ONLY`); their rules and preferences
still apply, because the firm or the attorney recorded them. No attorney: the firm's baseline
(:data:`NO_ATTORNEY`). No finished document at all, the firm's or the attorney's: :data:`NO_FINALS`, and
:func:`brief` says nothing (each route's own fallback stands).

NO WRITTEN SUMMARY OF A VOICE. :func:`brief` names the files the drafter is given and quotes the
attorney's preferences verbatim; it never states a trait of anybody's style, so nothing in it can be
unsupported by the files it cites. The finished documents themselves carry the voice.

The record (:meth:`Voice.to_json`) holds ids, digests and codes only, never a document's or a preference's
words. STANDARD LIBRARY ONLY.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import pick

#: The attorney has finished documents of their own of this kind: both layers carry finals.
OWN = "attorney_own_finals"
#: The attorney has none of this kind: the firm's baseline alone carries the voice.
BASELINE_ONLY = "attorney_has_no_finals"
#: No attorney is known for the document: the firm's baseline.
NO_ATTORNEY = "no_attorney"
#: Neither the firm nor the attorney has a finished document of this kind.
NO_FINALS = "no_finals"
CODES = (OWN, BASELINE_ONLY, NO_ATTORNEY, NO_FINALS)

#: The seat's installed preferences (shared/person_prefs.py PREFS_MANIFEST_NAME), under the spec store.
PREFS_MANIFEST = "preferences-manifest.json"
PREFS_NONE, PREFS_OK, PREFS_UNUSABLE = "none", "ok", "unusable"

HEADING = (
    "## THE VOICE (chosen by code: the firm's own finished documents, and the attorney's own; "
    "follow their wording and voice, never their facts)"
)

_RECORD_KEYS = frozenset({"attorney", "code", "firm", "own"})
_LAYER_KEYS = frozenset({"finals", "rules", "preferences"})


@dataclass(frozen=True)
class Pref:
    """One person's installed preferences: the file's digest (what the record keeps) and its body."""

    slug: str
    sha256: str
    body: str


@dataclass(frozen=True)
class Prefs:
    status: str
    items: tuple[Pref, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class Layer:
    """One layer's sources by id: library file ids, wording rule ids, preference file digests."""

    finals: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    preferences: tuple[str, ...] = ()

    def to_json(self) -> dict[str, list[str]]:
        return {"finals": list(self.finals), "rules": list(self.rules), "preferences": list(self.preferences)}


@dataclass(frozen=True)
class Voice:
    attorney: str | None
    code: str
    firm: Layer
    own: Layer

    def to_json(self) -> dict[str, Any]:
        return {"attorney": self.attorney, "code": self.code, "firm": self.firm.to_json(), "own": self.own.to_json()}


def _get(item: Any, name: str) -> Any:
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def _key(item: Any) -> tuple[str | None, str | None]:
    return _get(item, "set_type"), _get(item, "attorney")


def finals(examples: Iterable[Any], set_type: str | None, attorney: str | None) -> tuple[list[Any], list[Any]]:
    """(the firm's baseline finals, the attorney's own) for a document of this kind of set (None for a kind with
    none), each in the falling order: the files a drafter reads (pick.drafted_from, the one rule both routes
    take), split by whose each file is, never by a tier's name. A file accepted for no attorney is the firm's;
    one accepted for the attorney is theirs. ``examples`` are ledger entries or dicts with ``set_type`` and
    ``attorney`` (the attorney's key, None for the firm's own)."""
    firm: list[Any] = []
    own: list[Any] = []
    for _tier, found in pick.drafted_from(list(examples), set_type, attorney, _key):
        for item in found:
            (own if _key(item)[1] is not None else firm).append(item)
    return firm, own


def select(
    examples: Iterable[Any],
    set_type: str | None,
    attorney: str | None,
    rules: Iterable[dict[str, Any]] = (),
    prefs: Iterable[Pref] = (),
    file_id: Callable[[Any], str] = lambda x: str(_get(x, "file_id")),
) -> Voice:
    """The voice of one document for ``attorney`` (a key; None for nobody). ``rules`` are the wording rules
    already in scope for this document (wording_rules_store.applicable or the workspace's firm_rules), split
    here only by whom they name; ``prefs`` are the attorney's installed preferences (:func:`preferences`)."""
    firm, own = finals(examples, set_type, attorney)
    rules = list(rules)
    firm_rules = tuple(str(r.get("rule_id")) for r in rules if r.get("attorney") is None)
    own_rules = tuple(str(r.get("rule_id")) for r in rules if r.get("attorney") is not None)
    if not firm and not own:
        code = NO_FINALS
    elif not attorney:
        code = NO_ATTORNEY
    else:
        code = OWN if own else BASELINE_ONLY
    return Voice(
        attorney or None,
        code,
        Layer(tuple(file_id(x) for x in firm), firm_rules),
        Layer(tuple(file_id(x) for x in own), own_rules, tuple(p.sha256 for p in prefs) if attorney else ()),
    )


def preferences(spec_dir: str | Path, emails: Iterable[str]) -> Prefs:
    """The installed preferences of the person with any of ``emails`` (the roster's for the attorney), read
    from the seat's spec store at ``spec_dir`` (:func:`preferences_from`)."""
    root = Path(spec_dir)

    def read(rel: str) -> bytes | None:
        try:
            return (root / rel).read_bytes()
        except FileNotFoundError:
            return None

    return preferences_from(read, emails)


def preferences_from(read: Callable[[str], bytes | None], emails: Iterable[str]) -> Prefs:
    """The installed preferences of the person with any of ``emails``, with ``read`` giving a file of the spec
    store by its path under it (None when it is not there; a route that reads the seat from a workspace
    passes its own reader).

    ``none``: no preferences are installed, or none is that person's. ``unusable``: the manifest or a file it
    names for that person cannot be read or does not match its digest, which is never read as "none"."""
    want = {e.strip().casefold() for e in emails if isinstance(e, str) and e.strip()}
    try:
        blob = read(PREFS_MANIFEST)
        doc = json.loads(blob.decode("utf-8")) if blob is not None else None
    except (OSError, ValueError) as exc:
        return Prefs(PREFS_UNUSABLE, reason=f"the preferences manifest cannot be read ({type(exc).__name__})")
    if doc is None:
        return Prefs(PREFS_NONE)
    raw = doc.get("preferences") if isinstance(doc, dict) else None
    if not isinstance(raw, dict):
        return Prefs(PREFS_UNUSABLE, reason="the preferences manifest has no preferences map")
    out = []
    for slug, meta in sorted(raw.items()):
        if not isinstance(meta, dict) or str(meta.get("person") or "").strip().casefold() not in want:
            continue
        try:
            got = read(str(meta.get("rel_path")))
            body = json.loads(got.decode("utf-8")).get("body") if got is not None else None
        except (OSError, ValueError, AttributeError) as exc:
            return Prefs(PREFS_UNUSABLE, reason=f"a preferences file cannot be read ({type(exc).__name__})")
        if got is None or hashlib.sha256(got).hexdigest() != meta.get("sha256"):
            return Prefs(PREFS_UNUSABLE, reason="a preferences file does not match its manifest")
        if not isinstance(body, str) or not body.strip():
            return Prefs(PREFS_UNUSABLE, reason="a preferences file has no body")
        out.append(Pref(str(slug), str(meta["sha256"]), body.strip()))
    return Prefs(PREFS_OK if out else PREFS_NONE, tuple(out))


def _said(labels: dict[str, str], ids: tuple[str, ...]) -> str:
    return "; ".join(labels.get(i, i) for i in ids)


def _finals_line(voice: Voice, who: str, labels: dict[str, str]) -> str:
    firm = _said(labels, voice.firm.finals)
    if voice.code == OWN:
        return (
            f"This document is {who}'s. Write it in the firm's voice as the firm's own finished documents show it "
            f"({firm or 'none of this kind'}), varied the way {who}'s own finished documents are "
            f"({_said(labels, voice.own.finals)}). Where the two differ, follow {who}'s."
        )
    if voice.code == BASELINE_ONLY:
        return (
            f"This document is {who}'s. The firm's library holds no finished document of {who}'s of this kind, so "
            f"write it in the firm's voice as the firm's own finished documents show it ({firm})."
        )
    if voice.code == NO_ATTORNEY:
        return f"Write it in the firm's voice as the firm's own finished documents show it ({firm})."
    return ""


def brief(
    voices: Voice | list[tuple[str, Voice]], name: str | None, labels: dict[str, str], prefs: Iterable[Pref] = ()
) -> str:
    """The voice as a drafter is told it: which of the files it is given carry the firm's baseline and which
    the attorney's own, and the attorney's preferences in their own words. "" when there is nothing to say.
    ``voices`` is one document's voice, or ``(what it covers, voice)`` for each kind of set one task writes;
    ``labels`` maps a file id to the name the drafter sees it by. The words are fixed here: both routes tell
    their drafter the same thing for the same selection."""
    who = name or "the attorney"
    items = [("", voices)] if isinstance(voices, Voice) else list(voices)
    lines = []
    for said, voice in items:
        line = _finals_line(voice, who, labels)
        if line:
            lines.append(f"For {said}: {line}" if said and len(items) > 1 else line)
    shared = {d for _s, v in items for d in v.own.preferences}
    kept = [p for p in prefs if p.sha256 in shared]
    if kept:
        lines.append(
            f"{who} recorded these preferences for their own work, in their words; they refine the firm's voice:"
        )
        lines += [f"> {ln}" if ln.strip() else ">" for p in kept for ln in p.body.splitlines()]
    return "\n".join([HEADING, "", *lines]) if lines else ""


def record_problems(block: Any) -> list[str]:
    """Every reason ``block`` (unit key -> :meth:`Voice.to_json`) is not a record's ``voice`` block."""
    if not isinstance(block, dict):
        return ["voice is a map of unit key to its voice"]
    out = []
    for unit, v in block.items():
        ok = isinstance(v, dict) and set(v) == _RECORD_KEYS and v["code"] in CODES
        ok = ok and all(
            isinstance(v[layer], dict)
            and set(v[layer]) == _LAYER_KEYS
            and all(isinstance(x, list) and all(isinstance(i, str) for i in x) for x in v[layer].values())
            for layer in ("firm", "own")
        )
        if not ok:
            out.append(f"voice.{unit} is not {{attorney, code: {'|'.join(CODES)}, firm, own}} of ids")
    return out


__all__ = [
    "BASELINE_ONLY",
    "CODES",
    "HEADING",
    "NO_ATTORNEY",
    "NO_FINALS",
    "OWN",
    "PREFS_MANIFEST",
    "PREFS_NONE",
    "PREFS_OK",
    "PREFS_UNUSABLE",
    "Layer",
    "Pref",
    "Prefs",
    "Voice",
    "brief",
    "finals",
    "preferences",
    "preferences_from",
    "record_problems",
    "select",
]
