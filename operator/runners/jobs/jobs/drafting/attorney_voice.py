"""Whose voice a drafted document is written in, on the seat's drafting lane (2026-12-10).

THE ATTORNEY. The matter's responsible attorney (``library_pick.matter_attorney_or_stop``, checked against
the firm's roster), unless the request names another of the firm's attorneys (``demand.terms.
named_attorney``, the demand lane's reading of a request, and ``resolver.choose_signer``): the decision the
client workspace's route makes the same way (workrunner_adapters/library_choice.py ``decide``). Who sent the
request never decides it: a paralegal asking on an attorney's matter gets that attorney's voice. The same
attorney picks the job's wording rules (``firm_wording.freeze_or_hold``, :func:`rules_facts`), its examples
(``library_examples.choose``) and its voice.

THE VOICE is the SDK's one selection (``operator_connector_sdk.library.voice``): the firm's baseline finals
and the attorney's own, the rules by whom they name, and the attorney's recorded preferences. It is chosen
once per unit and kept beside it (:data:`CHOICE`), told to the compose call as one block
(``voice.brief``), and its ids and codes are added to the job's record (``caller.VOICE``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from operator_connector_sdk.library import roster as roster_mod, voice as voice_mod
from operator_connector_sdk.library.caller import known_attorneys
from operator_connector_sdk.library.resolver import Attorney, choose_signer

from ..attorneys.seat import roster_for

#: The unit's voice, kept in its data folder.
CHOICE = "voice.json"


def named(run: Any) -> str | None:
    """The roster attorney the request names, by staff name; None when it names none, no roster is read, or
    the request's door is still open (``DraftingRun._close_request``): the request is read only behind it, so
    a stage before it (the rules' freeze, the exemplar gate) takes the matter's attorney."""
    from ..demand import terms

    if getattr(run, "_door_closed", True) is False:
        return None
    roster = roster_for(run)
    if roster.status != roster_mod.OK:
        return None
    request = str(getattr(getattr(run, "job", None), "request_text", "") or "")
    return terms.named_attorney(request, {p.name: [p.name] for p in roster.attorneys})


def refreeze_for_named(run: Any, state: dict[str, Any]) -> bool:
    """Behind the request's door and before anything is composed: when the request names an attorney other
    than the one the job's wording rules were frozen for (the matter's, before the door), that attorney's
    rules are frozen instead (``firm_wording.refreeze``). True when they were."""
    from .. import firm_wording

    who = named(run)
    return bool(who) and firm_wording.refreeze(run.data, who, state)


def whose(run: Any) -> Attorney | None:
    """The attorney the document is for (module docstring); None for nobody. A matter attorney the roster does
    not list holds the job, as it already does before anything is paid (``matter_attorney_or_stop``)."""
    from .library_pick import matter_attorney_or_stop

    matter = matter_attorney_or_stop(run)
    said = named(run)
    if not said:
        return matter
    signer, refused = choose_signer(matter, said, known_attorneys(roster_for(run), []))
    return Attorney(signer.key, signer.name) if signer is not None and not refused else matter


def _emails(run: Any, who: Attorney | None) -> tuple[str, ...]:
    roster = roster_for(run)
    name = getattr(who, "name", None)
    person = roster.by_name(name) if name and roster.status == roster_mod.OK else None
    return person.emails if person is not None else ()


def choose(run: Any, examples: list[Any], set_type: str | None, spec_dir: Path) -> dict[str, Any]:
    """The unit's voice and what the brief needs: ``{"voice", "name", "prefs"}``. ``examples`` are the
    library's example entries of the unit's class. Raises ``brief_base.unfit`` when the attorney's preferences
    are installed and cannot be trusted ("could not look" is never "none")."""
    from .. import firm_wording
    from .brief_base import unfit

    who = whose(run)
    key, name = getattr(who, "key", None), getattr(who, "name", None)
    prefs = voice_mod.preferences(spec_dir, _emails(run, who)) if key else voice_mod.Prefs(voice_mod.PREFS_NONE)
    if prefs.status == voice_mod.PREFS_UNUSABLE:
        raise unfit(f"the attorney's recorded preferences cannot be read ({prefs.reason})")
    rules = in_scope(run.cls, name, firm_wording.switched_on(), spec_dir)
    v = voice_mod.select(examples, set_type, key, rules, prefs.items)
    return {
        "voice": v.to_json(),
        "name": name,
        "prefs": [{"slug": p.slug, "sha256": p.sha256, "body": p.body} for p in prefs.items],
    }


def in_scope(kind: str, name: str | None, on: bool, spec_dir: Path) -> list[dict[str, Any]]:
    """The wording rules in scope for a document of ``kind`` for attorney ``name``, as both routes select them
    for the voice (``wording_rules_store.applicable`` on the installed store): none while the lane's switch is
    off, since none is then told to the drafter."""
    from operator_connector_sdk.library import readers

    from .. import wording_rules_store

    if not on:
        return []
    store = wording_rules_store.read(spec_dir)
    return wording_rules_store.applicable(store.rules, kind, name, readers.reader_for(kind))


def kept(data: Path) -> dict[str, Any] | None:
    path = Path(data) / CHOICE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def keep(data: Path, choice: dict[str, Any]) -> None:
    path = Path(data) / CHOICE
    tmp = path.with_name(f".{CHOICE}.tmp")
    tmp.write_text(json.dumps(choice, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def as_voice(raw: dict[str, Any]) -> voice_mod.Voice:
    def layer(d: dict[str, Any]) -> voice_mod.Layer:
        return voice_mod.Layer(*(tuple(d[k]) for k in ("finals", "rules", "preferences")))

    return voice_mod.Voice(raw["attorney"], raw["code"], layer(raw["firm"]), layer(raw["own"]))


def brief(choice: dict[str, Any], labels: dict[str, str]) -> str:
    """The compose call's voice block for the unit's kept choice."""
    prefs = [voice_mod.Pref(p["slug"], p["sha256"], p["body"]) for p in choice.get("prefs") or []]
    return voice_mod.brief(as_voice(choice["voice"]), choice.get("name"), labels, prefs)


__all__ = ["CHOICE", "brief", "choose", "keep", "kept", "named", "refreeze_for_named", "whose"]
