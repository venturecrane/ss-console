"""The settings answer key: what each settings file allows, and what its Operator boots with, captured from the code.

``answer_key_settings.json`` holds it, for the ten customer.yaml files and the three presets. The realignment's later
pieces rewrite the settings reader and the permission model and reshape every file; each must give these answers
unchanged, with a file written in every shape in :func:`shapes`. Its parts, and who recomputes them:

* ``seat``    file > kind of action > the client's saved change (none, and each of the four levels) > the answer.
              ``test_settings_names_readers.py``.
* ``boot``    file > the generated Hermes config, SOUL.md, routines and enabled skills. The same.
* ``portal``  as ``seat``, for the client portal. ``tests/settings-answer-key.test.ts``.
* ``fill``    an invented value for each blank a preset leaves, so that it validates and boots. Written by hand.

A row of ``seat`` reads: ``level`` in force at the gate; the gate's ``decision``, and what it is once a person has
``approved`` the act in that turn; whether the gate ``accepts`` the change; ``outside``, the save made around the gate
(``operator_connector_sdk.seat_limit``); ``broker``, whether the broker would put such an act to a person ("-": it
never looks). Levels are in the Product Definition's words.

THE SEAM. A later piece repoints the body of one of these and changes nothing else:

* :func:`shapes`   the same file in every shape a reader must take. The next shape is one more entry.
* :func:`operator` whose permissions they are (today ``personas[0].slug``; the Operator's ``profile`` next).
* :func:`answers`  the four readers, asked about one seat with one change saved.
* :func:`boot`     the boot's output. A skill's content pin is held still and every secret is an invented one, so that
                   editing a skill moves nothing here.
* ``SAY``          today's stored word for each level.

A file is named by a digest of its folder (:func:`name`); a failure prints the folder.

Recapture, for a reviewed change to what a client is allowed or an Operator boots with, never to make a rename pass::

    SMD_ANSWER_KEY_WRITE=1 python -m pytest bin/tests/test_settings_names_readers.py -k answer_key   # no -n
    SMD_ANSWER_KEY_WRITE=1 npx vitest run tests/settings-answer-key.test.ts
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import webhook_gate
import yaml

from bin.tests import settings_words as words
from bin.tests import test_seat_limit_parity as parity
from bootstrap import translate
from safety_substrate.invariants import trust_plugin
from shared import exposure_override
from workspace_broker import act_call_payloads, act_event_set, send_as_acts
from workspace_broker.establishment_acts import EstablishmentValidationError

KEY = Path(__file__).with_name("answer_key_settings.json")
WRITE = os.environ.get("SMD_ANSWER_KEY_WRITE") == "1"
#: The definition's word for each level -> the word the seat stores today.
SAY = {"handles_it": "autonomous", "asks_first": "confirm", "prepares_it": "draft_for_review", "refused": "refused"}
SAID = {stored: word for word, stored in SAY.items()}
CHANGES = ("none", *SAY)
KINDS = sorted(exposure_override._OVERRIDABLE_ACTIONS)


def name(path: Path) -> str:
    folder = path.parent.relative_to(words.CUSTOMERS).as_posix()
    preset = folder.removeprefix("_template/presets/")
    return f"preset {preset}" if preset != folder else f"seat {hashlib.sha256(folder.encode()).hexdigest()[:8]}"


def load() -> dict[str, Any]:
    return json.loads(KEY.read_text(encoding="utf-8"))


def save(part: str, file: str, captured: Any) -> None:
    key = load()
    key[part] = dict(sorted({**key[part], file: captured}.items()))
    KEY.write_text(json.dumps(key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def shapes(path: Path) -> dict[str, str]:
    """The file's text in every shape a reader must take, a preset's blanks filled."""
    written = path.read_text(encoding="utf-8")
    for blank, value in sorted(load()["fill"].items(), key=lambda pair: -len(pair[0])):
        written = written.replace(blank, value)
    old = words.in_old_words(yaml.safe_load(written))
    return {"as written": written, "old words": words.text(old), "new words": words.text(words.in_new_words(old))}


def operator(text: str) -> tuple[str, str]:
    """(the seat's name, the name its Operator runs under)."""
    doc = yaml.safe_load(text)
    (only,) = doc["personas"]
    return doc["customer_id"], only["slug"]


def _asks(check: Callable[..., Any], *args: Any) -> bool:
    try:
        return check(*args) is not False
    except EstablishmentValidationError:
        return False


def _broker(settings: Path) -> dict[str, bool]:
    """By kind of action, whether the broker would put such an act to a person. Every check of one kind must agree."""
    doc = send_as_acts._seat(settings)
    said = {"external_send_as_staff": {_asks(send_as_acts._authors_confirm, doc)}}
    for home in (act_call_payloads, act_event_set):
        for tool, kind in home.CALL_PAYLOAD_ACTS.items():
            said.setdefault(kind, set()).add(_asks(home.require_exposure, doc, tool))
    return {kind: answer for kind, (answer,) in said.items()}


def answers(text: str, change: str, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """By kind of action, the row for one settings file with ``change`` saved for every kind."""
    seat, who = operator(text)
    env = {"HERMES_ACTIVE_PROFILE": who, "SMD_CUSTOMER_SLUG": seat}
    level = SAY.get(change)
    rows = tuple((seat, who, kind, level) for kind in KINDS) if level else None
    laid = parity.Seat(tmp, monkeypatch, parity.Case("", "", rows=rows, text=text, gateway=env))
    laid._env(env)
    gate = trust_plugin.enforce_module()
    permitted, floors = gate._resolve_persona_exposure(who), gate._resolve_vertical_floors()
    asked = _broker(laid.yaml)
    out = {}
    for kind in KINDS:
        now, approved = (
            gate.enforce(
                action=gate.ActionClass(kind),
                exposure=permitted,
                tool_name="t",
                vertical_floors=floors,
                current_turn_approval=yes,
            )
            for yes in (False, True)
        )
        laid.case.kind = kind
        outside = laid.reader(env) or "allowed"
        out[kind] = (
            f"level={SAID[now.effective_ceiling.value]} decision={now.audit_action} approved={approved.audit_action} "
            f"accepts={{accepts}} outside={outside} broker={_yes(asked.get(kind))}"
        )
    for kind in KINDS:  # last: an accepted change is saved over the one above
        out[kind] = out[kind].format(accepts=_yes(_accepts(who, kind, level) if level else None))
    return out


def _accepts(who: str, kind: str, level: str) -> bool:
    change = {"action_class": kind, "ceiling": level}
    status, _ = webhook_gate._entitlement_set({"persona": who, "changes": [change], "actor_id": "a", "reason": "r"})
    assert status in (200, 409)
    return status == 200


def _yes(answer: bool | None) -> str:
    return "-" if answer is None else "yes" if answer else "no"


class _Routines:
    """Hermes' cron store, as far as the boot uses it."""

    def __init__(self) -> None:
        self.made: list[dict[str, Any]] = []

    def list_jobs(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        return []

    def create_job(self, **routine: Any) -> dict[str, Any]:
        self.made.append(routine)
        return {"id": str(len(self.made)), **routine}

    def remove_job(self, job_id: str) -> bool:
        return False


def _digest(value: Any) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def boot(text: str, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What this file's Operator boots with. Each generated file by its digest, and by a short one per section, which
    says where to look when it moves: the files themselves are left in ``tmp``."""
    monkeypatch.setenv("SMD_SPEC_ROOT", str(tmp / "no-specs"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "invented")
    monkeypatch.setattr(translate, "get_secret", lambda name: f"invented-{name}")
    monkeypatch.setattr(translate, "_skill_content_hash", lambda folder: "0" * 64)
    source, home, routines = tmp / "customer.yaml", tmp / "hermes", _Routines()
    source.write_text(text, encoding="utf-8")
    (who,) = translate.translate_customer_yaml(
        customer_yaml_path=str(source),
        hermes_home=str(home),
        skills_dir=str(words.OPERATOR / "skills"),
        roles_dir=str(words.OPERATOR / "roles"),
        cron_store_for=lambda slug: routines,
    )
    config, soul = ((home / "profiles" / who / file).read_bytes() for file in ("config.yaml", "SOUL.md"))
    parts = ("## " + part for part in ("\n" + soul.decode()).split("\n## ")[1:])
    parsed = yaml.safe_load(config)
    made = {f"{n} {' '.join(r['skills'])}": f"{r['schedule']} {_digest(r)[:12]}" for n, r in enumerate(routines.made)}
    return {
        "config.yaml": {"sha256": _digest(config), **{key: _digest(value)[:12] for key, value in parsed.items()}},
        "SOUL.md": {"sha256": _digest(soul), **{part.split("\n")[0]: _digest(part)[:12] for part in parts}},
        "routines": made,
        "skills": {skill["name"]: _starts(skill) for skill in parsed["skills"]},
    }


def _starts(skill: dict[str, Any]) -> str:
    return ", ".join(way for way, on in skill["initiation"].items() if on) or "never"
