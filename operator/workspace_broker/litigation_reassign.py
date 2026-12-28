"""What a person asked for when they asked to move a colleague's cases (2026-12-28).

THE AGENT READS THE EMAIL and passes what it asks for as values, each with the person's exact words: whose cases, to
whom, an attorney, litigation cases only, which statuses, every calendar event, the cases to leave, the cases to keep
to, and when. CODE BOUNDS THE ACT: every quote must be in what the sender wrote (``asked_words``); a request for later,
or with a limit nothing here can apply, queues nothing and says which words stopped it; and nothing moves on a reading,
because the first run only makes the list of what would move and an administrator says yes to that list
(``litigation_asks``). Until 2026-12-28 patterns read the email here, and "Move all of Pat Doe's cases to Dana Roe. Do
not touch the Lopez matter" moved Lopez too.

THE SPEC (:func:`validate`, the same in ``runners/jobs/jobs/litigation/reassign/spec.py``) is the names and cases as the
person gave them, and ``approved``: null on a first run, else exactly what the yes approved, by id. The key is required,
so a runner from before it refuses the job instead of moving every case. No name is resolved here: the broker holds no
copy of the practice system's lists.
"""

from __future__ import annotations

import re
from typing import Any

from .asked_words import MAX_WORDS, one_line, require, said

#: The skill setting that authorizes this kind on a seat. Unauthored, refused
#: (ADR 0035: omission is refusal). It is a setting, not a new skill.
REASSIGN_KEY = "staff_reassignment"
REASSIGN_ON = "enabled"
STATUSES = ("Open", "Pending", "Closed")
DEFAULT_STATUSES = ("Open", "Pending")
MAX_FROM = 6
MAX_ATTORNEYS = 6
MAX_NAME = 100
#: The values the agent passes (``staff_reassign``). Each left out is a thing the person did not say.
ASKED = frozenset(
    "from to attorneys litigation_only litigation_only_words statuses statuses_words all_events all_events_words "
    "leave keep_to also_move when when_words other_limit_words list".split()
)
_KEYS = frozenset(
    "from_names to_name attorney_names litigation_only statuses all_events leave keep_to approved".split()
)
_APPROVED = frozenset("from_ids to_id cases events seen".split())
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class Unasked(ValueError):
    """The values cannot be queued as given. The message is the sentence the turn relays."""


# ---- the stored spec --------------------------------------------------------------
def _name_list(raw: Any, key: str, cap: int, allow_empty: bool) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise ValueError(f"reassign.{key} must be a list of names")
    names = [" ".join(n.split()) for n in raw]
    if (not names and not allow_empty) or len(names) > cap or any(not n or len(n) > MAX_NAME for n in names):
        raise ValueError(
            f"reassign.{key} must hold {'0' if allow_empty else '1'} to {cap} names of at most {MAX_NAME} characters"
        )
    return names


def _case_list(raw: Any, key: str) -> list[dict[str, str]]:
    """The cases a person named, each as they named it (a number or a client's name) with their words."""
    out = []
    for item in raw if isinstance(raw, list) else [None]:
        if not isinstance(item, dict) or set(item) != {"case", "words"}:
            raise ValueError(f"reassign.{key} must be a list of {{case, words}}")
        case, words = one_line(item["case"]), one_line(item["words"])
        if not case or len(case) > MAX_NAME or not words or len(words) > MAX_WORDS:
            raise ValueError(f"reassign.{key} names each case in 1 to {MAX_NAME} characters, with the person's words")
        out.append({"case": case, "words": words})
    return out


def _approved(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != _APPROVED:
        raise ValueError(f"reassign.approved carries exactly {sorted(_APPROVED)}, or null")
    out: dict[str, Any] = {"to_id": raw["to_id"]}
    for key in ("from_ids", "cases", "events", "seen"):
        if not isinstance(raw[key], list):
            raise ValueError(f"reassign.approved.{key} must be a list of ids")
        out[key] = list(raw[key])
    ids = [out["to_id"], *(i for k in ("from_ids", "cases", "events", "seen") for i in out[k])]
    if not out["from_ids"] or not all(isinstance(i, str) and _ID.match(i) for i in ids):
        raise ValueError("reassign.approved holds ids only")
    return out


def validate(raw: Any) -> dict[str, Any]:
    """The envelope's ``reassign`` block, checked (broker and runner alike)."""
    if not isinstance(raw, dict) or set(raw) != _KEYS:
        raise ValueError(f"reassign carries exactly {sorted(_KEYS)}")
    to = one_line(raw["to_name"])
    if not to or len(to) > MAX_NAME:
        raise ValueError("reassign.to_name must be one name")
    for key in ("litigation_only", "all_events"):
        if not isinstance(raw[key], bool):
            raise ValueError(f"reassign.{key} must be true or false")
    st = raw["statuses"]
    if not (isinstance(st, list) and st and set(st) <= set(STATUSES) and len(set(st)) == len(st)):
        raise ValueError(f"reassign.statuses must be a non-empty subset of {list(STATUSES)}")
    return {
        "from_names": _name_list(raw["from_names"], "from_names", MAX_FROM, False),
        "to_name": to,
        "attorney_names": _name_list(raw["attorney_names"], "attorney_names", MAX_ATTORNEYS, True),
        "litigation_only": raw["litigation_only"],
        "statuses": [s for s in STATUSES if s in st],
        "all_events": raw["all_events"],
        "leave": _case_list(raw["leave"], "leave"),
        "keep_to": _case_list(raw["keep_to"], "keep_to"),
        "approved": _approved(raw["approved"]),
    }


# ---- the values the agent passed --------------------------------------------------
def _people(asked: dict[str, Any], key: str, what: str, own: str) -> list[str]:
    raw = asked.get(key) or []
    names = []
    for person in raw if isinstance(raw, list) else [raw]:
        if not isinstance(person, dict) or not one_line(person.get("name")):
            raise Unasked(f"{what} needs a name and the person's own words; nothing was queued")
        require(own, person.get("words"), what)
        names.append(one_line(person["name"]))
    return list(dict.fromkeys(names))


def _cases(asked: dict[str, Any], key: str, what: str, own: str) -> list[dict[str, str]]:
    out = []
    for item in asked.get(key) or []:
        if not isinstance(item, dict) or not one_line(item.get("case")):
            raise Unasked(f"{what} needs the case's number or its client's name; nothing was queued")
        out.append({"case": one_line(item["case"]).lstrip("# "), "words": require(own, item.get("words"), what)})
    return out


def _switch(asked: dict[str, Any], key: str, was: bool, what: str, own: str) -> bool:
    value = asked.get(key)
    if value is None or value is was:
        return was
    if not isinstance(value, bool):
        raise Unasked(f"{key} must be true or false; nothing was queued")
    require(own, asked.get(f"{key}_words"), what)
    return value


def _statuses(asked: dict[str, Any], was: list[str], own: str) -> list[str]:
    value = asked.get("statuses") or was
    if set(value) != set(was):
        require(own, asked.get("statuses_words"), "which cases by status")
    return list(value)


def _now_only(asked: dict[str, Any], own: str) -> None:
    """A move for later, or with a limit nothing here applies, is not queued: the words that stopped it are named."""
    if asked.get("when") not in ("now", "later"):
        raise Unasked('when must be "now" or "later"; nothing was queued')
    if asked["when"] == "later":
        words = require(own, asked.get("when_words"), "when to move them")
        raise Unasked(
            f'nothing was queued: "{words}" asks for the move at a later time, and cases can only be moved at the '
            "time of asking. Ask again when they should move"
        )
    if one_line(asked.get("other_limit_words")):
        words = require(own, asked["other_limit_words"], "the limit")
        raise Unasked(
            f'nothing was queued: "{words}" is a limit that cannot be applied to moving cases. The cases can be '
            "limited by number, client's name, responsible attorney, litigation only, or open, pending and closed"
        )


def _left(asked: dict[str, Any], before: list[dict[str, str]], own: str) -> list[dict[str, str]]:
    """The earlier list's exceptions, less those the person now says move as well, and the ones they named now."""
    kept = list(before)
    for item in _cases(asked, "also_move", "a case that moves after all", own):
        still = [c for c in kept if not (said(c["case"], item["case"]) or said(item["case"], c["case"]))]
        if len(still) == len(kept):
            raise Unasked(f"the earlier list does not leave {item['case']} alone; nothing was queued")
        kept = still
    return [*kept, *_cases(asked, "leave", "a case to leave alone", own)]


def read(asked: Any, own: str, before: dict[str, Any] | None = None) -> dict[str, Any]:
    """The spec of a first run, from the values the agent passed and the email's own words. ``before`` is the spec of
    the list this email answers ("yes, but leave 2291 with her"): what the email does not change stays as it was."""
    if not isinstance(asked, dict) or not set(asked) <= ASKED:
        raise Unasked(f"a staff reassignment carries only {sorted(ASKED)}; nothing was queued")
    was = before or {}
    _now_only(asked, own)
    to = _people(asked, "to", "who the cases go to", own)
    if len(to) > 1 or not (to or before):
        raise Unasked("the cases can go to one person, and the email must say who; nothing was queued")
    spec = {
        "from_names": _people(asked, "from", "whose cases move", own) or was.get("from_names") or [],
        "to_name": to[0] if to else was["to_name"],
        "attorney_names": _people(asked, "attorneys", "the responsible attorney", own)
        or was.get("attorney_names")
        or [],
        "litigation_only": _switch(
            asked, "litigation_only", was.get("litigation_only", False), "litigation cases", own
        ),
        "statuses": _statuses(asked, was.get("statuses") or list(DEFAULT_STATUSES), own),
        "all_events": _switch(asked, "all_events", was.get("all_events", False), "every calendar event", own),
        "leave": _left(asked, was.get("leave") or [], own),
        "keep_to": _cases(asked, "keep_to", "the cases to keep to", own) or was.get("keep_to") or [],
        "approved": None,
    }
    if not spec["from_names"]:
        raise Unasked("the email must say whose cases move; nothing was queued")
    if spec["to_name"].lower() in {n.lower() for n in spec["from_names"]}:
        raise Unasked("the request moves cases to the same person they come from; nothing was queued")
    return validate(spec)


__all__ = [
    "ASKED",
    "DEFAULT_STATUSES",
    "REASSIGN_KEY",
    "REASSIGN_ON",
    "STATUSES",
    "Unasked",
    "read",
    "validate",
]
