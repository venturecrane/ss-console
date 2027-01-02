"""Every firm's ``eight`` settings in workspaces.json, held to what the code reads. A wrong or half written entry would
send every finished request of that firm to SMD, or give one the wrong cost limit, so it fails here, in CI."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
import yaml

from document_deliverables.support import handed_task, seat_task
from document_deliverables.support.result_bar import CHRONOLOGY_KIND
from document_deliverables.support.tasks_python import OPERATOR

from document_deliverables.coordinator import limit
from document_deliverables.plumbing import firm, take
from document_deliverables.tests.plumbing import fake_seat

TEXT, COMMAND, SHARE, USD, YES_NO, WHICH = "text", "command", "share", "usd", "yes_no", "which"
KEYS = {
    **{"name": TEXT, "describe": TEXT, "start": COMMAND, "status": COMMAND, "accept": COMMAND},
    **{"routine": TEXT, "work_kind": TEXT},
    **{"share_of_limit": SHARE, "work_waits": YES_NO},
    **{"limit_usd": USD, "limit_for": WHICH, "limit_not_for": WHICH},
}
ALWAYS = {"name", "describe", "start", "share_of_limit", "work_waits", "work_kind"}
#: A scheduled run's entry (``routine``): what it needs, and what is a request's alone. The firm's own cap for such a
#: run binds on the seat, and nothing of it is saved or replied to here.
ROUTINE = {"name", "routine", "start", "status", "work_kind"}
NEVER = {"share_of_limit", "accept", "limit_usd", "limit_for", "limit_not_for"}
#: A key -> what means nothing, or stops a request, without it.
NEEDS = {
    "limit_usd": {"limit_for"},
    "limit_for": {"limit_usd"},
    "limit_not_for": {"limit_for"},
}
FILLED = {"python", "repo", "seat_app", "home_root", "row", "words"}
WORK_KINDS = set(yaml.safe_load((OPERATOR / "contracts" / "work-kinds.yaml").read_text(encoding="utf-8"))["work_kinds"])
#: The kind of work, as the settings may say it: today's name and the one before, which firm.py hears both of.
WORK_KIND = ("envelope.work_kind", "envelope.lane")
ROW_FIELDS = set(fake_seat.FakeSeat().rows[fake_seat.ROW]) - {"closed", "taker", "staged_at"}  # what the seat shows


def _amount(v: Any, most: float) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and 0 < v <= most


def _which(v: Any) -> list[str]:
    """{field: [values]}: fields that a request has, or it would name no request and nobody would notice."""
    if not isinstance(v, dict) or not v:
        return ["names no request"]
    out = [f"{f}: not a field of a request" for f in v if f not in ROW_FIELDS | set(WORK_KIND)]
    out += [f"{f}: not a list of words" for f, held in v.items() if not _words(held)]
    work_kinds = [x for f in WORK_KIND if _words(v.get(f)) for x in v[f]]
    return out + [f"no such kind of work: {x}" for x in work_kinds if x not in WORK_KINDS]


def _words(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)


def _command(v: Any) -> list[str]:
    if not _words(v):
        return ["not a list of words"]
    out = [f"{{{x}}} is never filled in" for x in re.findall(r"\{(\w+)\}", " ".join(v)) if x not in FILLED]
    for flag, module in zip(v, v[1:], strict=False):
        if flag == "-m" and not (OPERATOR / f"{module.replace('.', '/')}.py").is_file():
            out.append(f"there is no program {module}")
    return out


def _value(kind: str, v: Any) -> list[str]:
    if kind == COMMAND:
        return _command(v)
    if kind == WHICH:
        return _which(v)
    right = {
        TEXT: isinstance(v, str) and bool(v.strip()),
        SHARE: _amount(v, 0.5),  # the other half is the agent's that started it, as today
        USD: _amount(v, 10_000),
        YES_NO: isinstance(v, bool),
    }[kind]
    return [] if right else [f"not a {kind}: {v!r}"]


def wrong(eight: Any) -> list[str]:
    """What is wrong with one firm's block, in words; none when it is right."""
    if not isinstance(eight, dict) or not isinstance(eight.get("ready_made", []), list):
        return ["not a block of settings"]
    out = [f"{k}: not a setting" for k in eight if k not in ("limit_usd", "ready_made", "report")]
    out += [f"report: {w}" for w in _command(eight["report"])] if "report" in eight else []
    out += _value(USD, eight["limit_usd"]) if "limit_usd" in eight else []
    runs = [e for e in eight.get("ready_made", []) if isinstance(e, dict)]
    out += ["a run that is no entry"] if len(runs) < len(eight.get("ready_made", [])) else []
    names = [str(e.get("name")) for e in runs]
    out += ["two runs have the same name"] if len(set(names)) < len(names) else []
    kinds = [str(e["routine"]) for e in runs if "routine" in e]
    out += ["two routines for one kind"] if len(set(kinds)) < len(kinds) else []
    for e in runs:
        at = e.get("name", "a run")
        out += [f"{at}: {k} is missing" for k in sorted((ROUTINE if "routine" in e else ALWAYS) - set(e))]
        out += [f"{at}: {k} on a routine" for k in sorted(NEVER & set(e)) if "routine" in e]
        out += [f"{at}: {k} without {n}" for k in NEEDS if k in e for n in sorted(NEEDS[k] - set(e))]
        out += [f"{at}: {k}: {w}" for k, v in e.items() for w in (_value(KEYS[k], v) if k in KEYS else ["not a key"])]
        out += [f"{at}: no kind of work {e['work_kind']}"] if e.get("work_kind", "") not in {"", *WORK_KINDS} else []
        out += [] if re.fullmatch(r"[a-z][a-z0-9_]*", str(at)) else [f"{at}: the name is not a plain one"]
    return out


def test_every_firms_settings_are_whole_and_right() -> None:
    path = OPERATOR / "ops-machine" / "workspaces.json"
    spaces = json.loads(path.read_text(encoding="utf-8"))["workspaces"]
    assert {name: found for name, w in spaces.items() if (found := wrong(w.get("eight", {})))} == {}
    for w in spaces.values():  # a routine for a kind the workspace does not take would never be started
        on = (w.get("workrunner") or {}).get("enabled_kinds") or []
        named = [e["routine"] for e in w.get("eight", {}).get("ready_made", []) if "routine" in e]
        assert [kind for kind in named if kind not in on] == []
    monitors = {name: w.get("monitor") or {} for name, w in spaces.items()}
    assert [n for n, m in monitors.items() if m.get("eight", take.STANDALONE) != take.STANDALONE] == []


def silent(monitor: dict[str, Any]) -> list[str]:
    """What bin/ops-supervisor would end on without a word, before the eight components are asked."""
    out = [] if isinstance(monitor.get("model"), str) and monitor["model"].strip() else ["model"]
    return out + ([] if monitor.get("eight") == take.STANDALONE else ["eight"])


def test_the_firms_requests_reach_the_eight_components() -> None:
    """FALSIFIER: take ``model`` or ``eight`` from the firm's ``monitor``: every request then waits unseen."""
    spaces = json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))["workspaces"]
    theirs = {n: w.get("monitor") or {} for n, w in spaces.items() if "eight" in w or "eight" in w.get("monitor", {})}
    assert theirs and {n: bad for n, m in theirs.items() if (bad := silent(m))} == {}
    whole = {"model": "m", "eight": take.STANDALONE}
    assert silent(whole) == [] and all(silent({**whole, k: True if k == "eight" else ""}) == [k] for k in whole)


def unread(monitor: dict[str, Any]) -> list[str]:
    """The keys no program asks for: ``conf <key>`` in bin/ops-supervisor, or a ``.get`` of the ``monitor`` block."""
    tick = (OPERATOR / "ops-machine" / "bin" / "ops-supervisor").read_text(encoding="utf-8")
    asked = set(re.findall(r"\$\(conf (\w+)\)", tick))
    for path in (OPERATOR / "document_deliverables").rglob("*.py"):
        if "tests" not in path.parts:
            asked |= set(re.findall(r'monitor\b.*\.get\("(\w+)"\)', path.read_text(encoding="utf-8")))
    return sorted(set(monitor) - asked)


def test_no_monitor_setting_is_one_nothing_reads() -> None:
    """``lead`` stayed in the settings after its last reader went. FALSIFIER: put it, or any other unread key, back."""
    spaces = json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))["workspaces"]
    monitors = {n: w.get("monitor") or {} for n, w in spaces.items()}
    assert any(monitors.values()) and {n: bad for n, m in monitors.items() if (bad := unread(m))} == {}
    assert [n for n, m in monitors.items() if "lead" in m] == []
    assert unread({"lead": True, "model": "m", "never_built": 1}) == ["lead", "never_built"]


BAR = "document_deliverables.support.result_bar"


def unmeasured(eight: dict[str, Any]) -> list[str]:
    """Each run that makes the kind of document held to a measured accuracy, and does not ask the bar at the save."""
    asked = ["{python}", "-m", BAR, "{home_root}/{row}"]
    makes = [
        e for e in eight.get("ready_made", []) if CHRONOLOGY_KIND in e.get("limit_for", {}).get("document_class", [])
    ]
    return [e["name"] for e in makes if e.get("accept") != asked]


def test_a_measured_run_is_asked_to_judge_the_save() -> None:
    """FALSIFIER: take ``accept`` from the entry, and work nobody measured is saved with no word said."""
    spaces = json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))["workspaces"]
    on = {n: w["eight"] for n, w in spaces.items() if (w.get("monitor") or {}).get("eight") == take.STANDALONE}
    assert on and {n: bad for n, w in on.items() if (bad := unmeasured(w))} == {}
    for eight in on.values():
        bare = {"ready_made": [{k: v for k, v in e.items() if k != "accept"} for e in eight["ready_made"]]}
        assert len(unmeasured(bare)) == 1


PACK = OPERATOR / "packs" / "law_ca"
#: Every class of document a request may carry: the seat's, the pack's and the firms' own words for them.
CLASSES = {"", *seat_task.KIND_OF, *(p.name for p in (PACK / "kinds").iterdir() if p.is_dir())} | {
    kind
    for w in json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))[
        "workspaces"
    ].values()
    for kind in (w.get("workrunner") or {}).get("enabled_kinds") or []
}


def today(work_kind: str, named: str) -> float:
    return handed_task.kind_cap_usd({"document_class": named, "envelope": {"work_kind": work_kind}}, PACK)


def unlike_today(eight: dict[str, Any]) -> list[str]:
    """Each kind of work and class whose limit under these settings is not the one a request has today."""
    pairs = [(work_kind, named) for work_kind in ("", *sorted(WORK_KINDS)) for named in sorted(CLASSES)]
    ours = {(a, b): firm.request_limit(eight, {"document_class": b, "envelope": {"work_kind": a}}) for a, b in pairs}
    return [f"{a}/{b}: {ours[a, b]}, today {today(a, b)}" for a, b in pairs if ours[a, b] != today(a, b)]


def test_the_settings_can_say_todays_limit_for_every_work_kind_and_class() -> None:
    """The block a firm needs: one run whose own limit is for the kinds of work and the classes that have a higher one
    today."""
    usual = limit.REQUEST_LIMIT_USD
    work_kinds, classes = (
        [x for x in sorted(WORK_KINDS) if today(x, "") > usual],
        [x for x in CLASSES if today("", x) > usual],
    )
    (dear,) = {today(x, "") for x in work_kinds} | {today("", x) for x in classes}
    never = [x for x in sorted(WORK_KINDS) if any(today(x, c) == usual for c in classes)]
    run = {"limit_usd": dear, "limit_for": {"envelope.lane": work_kinds, "document_class": classes}}
    block = {"limit_usd": usual, "ready_made": [{**run, "limit_not_for": {"envelope.lane": never}}]}
    assert work_kinds and classes and never and unlike_today(block) == []
    assert unlike_today({}) != []  # with no block of its own a firm's dearest work would stop at the usual limit


def test_a_firm_on_the_standalone_route_has_todays_limits() -> None:
    path = OPERATOR / "ops-machine" / "workspaces.json"
    spaces = json.loads(path.read_text(encoding="utf-8"))["workspaces"]
    on = {n: w for n, w in spaces.items() if (w.get("monitor") or {}).get("eight") == take.STANDALONE}
    assert {n: bad for n, w in on.items() if (bad := unlike_today(w.get("eight") or {}))} == {}


def good() -> dict[str, Any]:
    run = {
        **{
            "name": "sorter",
            "describe": "Sorts.",
            "start": ["{python}", "-m", "document_deliverables.tool", "{row}", "{words}"],
        },
        **{"status": ["{python}", "-c", "1"], "share_of_limit": 0.5, "work_waits": True, "work_kind": min(WORK_KINDS)},
        **{"limit_usd": 300, "limit_for": {"document_class": ["any"]}, "limit_not_for": {"reason": ["any"]}},
    }
    report = [
        "{python}",
        "-m",
        "document_deliverables.support.usage_report",
        "--seat-app",
        "{seat_app}",
        "--repo",
        "{repo}",
    ]
    return {"limit_usd": 200, "ready_made": [run], "report": report}


def test_a_right_one_is_right() -> None:
    assert wrong(good()) == [] and wrong({}) == []


@pytest.mark.parametrize("key", sorted(ALWAYS | {"limit_usd", "limit_for"}))
def test_a_half_written_entry_is_found(key: str) -> None:
    bad = good()
    del bad["ready_made"][0][key]
    assert wrong(bad)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("limit_for", {}),
        ("limit_for", {"work_kind": [min(WORK_KINDS)]}),  # the envelope's, not the row's own
        ("limit_for", {"envelope.lane": min(WORK_KINDS)}),
        ("limit_for", {"envelope.lane": ["no-such-kind"]}),
        ("limit_for", {"document_clas": ["any"]}),
        ("limit_usd", "300"),
        ("limit_usd", 0),
        ("share_of_limit", 2),
        ("share_of_limit", 0.51),
        ("work_waits", "yes"),
        ("start", "one line"),
        ("start", ["{python}", "-m", "eight.no_such_program"]),
        ("status", ["{pyhton}"]),
        ("name", "Two words"),
        ("limit_fro", {"envelope.lane": [min(WORK_KINDS)]}),
        ("work_kind", "no-such-kind"),
        ("accept", "one line"),
        ("accept", ["{python}", "-m", "document_deliverables.support.no_such_bar", "{home_root}/{row}"]),
    ],
)
def test_a_wrong_entry_is_found(key: str, value: Any) -> None:
    bad = good()
    bad["ready_made"][0][key] = value
    assert wrong(bad)


def scheduled(**more: Any) -> dict[str, Any]:
    run = {
        "name": "watcher",
        "work_kind": min(WORK_KINDS),
        "routine": "any_kind",
        "start": ["{python}", "-c", "1"],
        "status": ["{python}", "-c", "1"],
    }
    return {"ready_made": [good()["ready_made"][0], {**run, **more}]}


def test_a_scheduled_runs_entry_is_held_to_its_own_keys() -> None:
    assert wrong(scheduled()) == []
    for key in ROUTINE:
        half = scheduled()
        del half["ready_made"][1][key]
        assert wrong(half), key
    for key, value in good()["ready_made"][0].items():
        if key in NEVER:
            assert f"watcher: {key} on a routine" in wrong(scheduled(**{key: value}))
    assert "watcher: accept on a routine" in wrong(scheduled(accept=["{python}", "-c", "1"]))
    twice = scheduled()
    twice["ready_made"].append({**twice["ready_made"][1], "name": "another"})
    assert wrong(twice) == ["two routines for one kind"]


@pytest.mark.parametrize("bad", [[], {"limit": 1}, {"limit_usd": "200"}, {"ready_made": {}}, {"ready_made": ["x"]},
                                 {"report": "one line"}, {"report": ["{python}", "-m", "eight.no_such_program"]}])  # fmt: skip
def test_a_block_of_the_wrong_shape_is_found(bad: Any) -> None:
    assert wrong(bad)


def test_two_runs_of_one_name_are_found() -> None:
    twice = good()
    twice["ready_made"] *= 2
    assert wrong(twice)
