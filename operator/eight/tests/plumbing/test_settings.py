"""Every firm's ``eight`` settings in workspaces.json, held to what the code reads. A wrong or half written entry would
send every finished request of that firm to SMD, or give one the wrong cost limit, so it fails here, in CI."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
import yaml

from eight.plumbing import cost, take
from eight.tests.plumbing import fake_seat

TEXT, COMMAND, SHARE, USD, YES_NO, WHICH = "text", "command", "share", "usd", "yes_no", "which"
KEYS = {
    **{"name": TEXT, "describe": TEXT, "start": COMMAND, "status": COMMAND, "accept": COMMAND, "record": TEXT},
    **{"record_for": WHICH, "share_of_limit": SHARE, "work_waits": YES_NO},
    **{"limit_usd": USD, "limit_for": WHICH, "limit_not_for": WHICH},
}
ALWAYS = {"name", "describe", "start", "share_of_limit", "work_waits"}
#: A key -> what means nothing, or stops a request, without it.
NEEDS = {
    "record": {"record_for", "accept"},
    "record_for": {"record"},
    "limit_usd": {"limit_for"},
    "limit_for": {"limit_usd"},
    "limit_not_for": {"limit_for"},
}
FILLED = {"python", "repo", "seat_app", "home_root", "row", "words"}
LANES = set(yaml.safe_load((cost.OPERATOR / "contracts" / "job-lanes.yaml").read_text(encoding="utf-8"))["lanes"])
ROW_FIELDS = set(fake_seat.FakeSeat().rows[fake_seat.ROW]) - {"closed", "taker", "staged_at"}  # what the seat shows


def _amount(v: Any, most: float) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and 0 < v <= most


def _which(v: Any) -> list[str]:
    """{field: [values]}: fields that a request has, or it would name no request and nobody would notice."""
    if not isinstance(v, dict) or not v:
        return ["names no request"]
    out = [f"{f}: not a field of a request" for f in v if f not in ROW_FIELDS | {"envelope.lane"}]
    out += [f"{f}: not a list of words" for f, held in v.items() if not _words(held)]
    lanes = v.get("envelope.lane")
    return out + ([f"no such lane: {x}" for x in lanes if x not in LANES] if _words(lanes) else [])


def _words(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)


def _command(v: Any) -> list[str]:
    if not _words(v):
        return ["not a list of words"]
    out = [f"{{{x}}} is never filled in" for x in re.findall(r"\{(\w+)\}", " ".join(v)) if x not in FILLED]
    for flag, module in zip(v, v[1:], strict=False):
        if flag == "-m" and not (cost.OPERATOR / f"{module.replace('.', '/')}.py").is_file():
            out.append(f"there is no program {module}")
    return out


def _value(kind: str, v: Any) -> list[str]:
    if kind == COMMAND:
        return _command(v)
    if kind == WHICH:
        return _which(v)
    right = {
        TEXT: isinstance(v, str) and bool(v.strip()),
        SHARE: _amount(v, 1),
        USD: _amount(v, 10_000),
        YES_NO: isinstance(v, bool),
    }[kind]
    return [] if right else [f"not a {kind}: {v!r}"]


def wrong(eight: Any) -> list[str]:
    """What is wrong with one firm's block, in words; none when it is right."""
    if not isinstance(eight, dict) or not isinstance(eight.get("ready_made", []), list):
        return ["not a block of settings"]
    out = [f"{k}: not a setting" for k in eight if k not in ("limit_usd", "ready_made")]
    out += _value(USD, eight["limit_usd"]) if "limit_usd" in eight else []
    runs = [e for e in eight.get("ready_made", []) if isinstance(e, dict)]
    out += ["a run that is no entry"] if len(runs) < len(eight.get("ready_made", [])) else []
    for one in ("name", "record"):
        given = [e[one] for e in runs if one in e]
        out += [f"two runs have the same {one}"] if len({str(g) for g in given}) < len(given) else []
    for e in runs:
        at = e.get("name", "a run")
        out += [f"{at}: {k} is missing" for k in sorted(ALWAYS - set(e))]
        out += [f"{at}: {k} without {n}" for k in NEEDS if k in e for n in sorted(NEEDS[k] - set(e))]
        out += [f"{at}: {k}: {w}" for k, v in e.items() for w in (_value(KEYS[k], v) if k in KEYS else ["not a key"])]
        out += [] if re.fullmatch(r"[a-z][a-z0-9_]*", str(at)) else [f"{at}: the name is not a plain one"]
        out += [] if e.get("record") in (None, fake_seat._block_name()) else [f"{at}: the seat knows no such record"]
    return out


def test_every_firms_settings_are_whole_and_right() -> None:
    path = cost.OPERATOR / "ops-machine" / "workspaces.json"
    spaces = json.loads(path.read_text(encoding="utf-8"))["workspaces"]
    assert {name: found for name, w in spaces.items() if (found := wrong(w.get("eight", {})))} == {}
    switches = {name: (w.get("monitor") or {}).get("eight", False) for name, w in spaces.items()}
    assert [n for n, v in switches.items() if v not in (True, False, take.STANDALONE)] == []


def good() -> dict[str, Any]:
    run = {
        **{"name": "sorter", "describe": "Sorts.", "start": ["{python}", "-m", "eight.tool", "{row}", "{words}"]},
        **{"accept": ["{python}", "-c", "1"], "record": fake_seat._block_name()},
        **{"record_for": {"envelope.lane": [min(LANES)]}, "share_of_limit": 0.5, "work_waits": True},
        **{"limit_usd": 300, "limit_for": {"document_class": ["any"]}, "limit_not_for": {"reason": ["any"]}},
    }
    return {"limit_usd": 200, "ready_made": [run]}


def test_a_right_one_is_right() -> None:
    assert wrong(good()) == [] and wrong({}) == []


@pytest.mark.parametrize("key", sorted(ALWAYS | {"record_for", "accept", "record", "limit_usd", "limit_for"}))
def test_a_half_written_entry_is_found(key: str) -> None:
    bad = good()
    del bad["ready_made"][0][key]
    assert wrong(bad)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("record_for", {}),
        ("record_for", {"lane": [min(LANES)]}),  # the envelope's, not the row's own
        ("record_for", {"envelope.lane": min(LANES)}),
        ("record_for", {"envelope.lane": ["no-such-lane"]}),
        ("record", "another"),
        ("limit_for", {"document_clas": ["any"]}),
        ("limit_usd", "300"),
        ("limit_usd", 0),
        ("share_of_limit", 2),
        ("work_waits", "yes"),
        ("start", "one line"),
        ("start", ["{python}", "-m", "eight.no_such_program"]),
        ("accept", ["{pyhton}"]),
        ("name", "Two words"),
        ("recrod_for", {"envelope.lane": [min(LANES)]}),
    ],
)
def test_a_wrong_entry_is_found(key: str, value: Any) -> None:
    bad = good()
    bad["ready_made"][0][key] = value
    assert wrong(bad)


@pytest.mark.parametrize("bad", [[], {"limit": 1}, {"limit_usd": "200"}, {"ready_made": {}}, {"ready_made": ["x"]}])
def test_a_block_of_the_wrong_shape_is_found(bad: Any) -> None:
    assert wrong(bad)


def test_two_runs_of_one_name_are_found() -> None:
    twice = good()
    twice["ready_made"] *= 2
    assert wrong(twice)
