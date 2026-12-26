"""The cost limit of one request: every paid run takes its share before it starts and is settled after.

On disk under the request's home: ``cap_usd``, its limit, written once when it is taken; and for each paid run
``worker-runs/<kind>-<n>.given``, what it was given, with ``<kind>-<n>.json`` beside it once what it spent is known.
A run that left no spend counts at all it was given, so a death never makes money look unspent. Whatever ran for the
request counts: an earlier agent, a ready-made run, a run before a restart. Spend that cannot be read leaves nothing.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from eight.plumbing.thread import whole

LIMIT, RUNS = "cap_usd", "worker-runs"
#: What a request may cost where the firm's settings name no ``limit_usd``: today's (handover_job.py ``DEFAULT_CAP_USD``).
DEFAULT_LIMIT_USD = 200.0
OPERATOR = Path(__file__).resolve().parents[2]
PRICES = OPERATOR / "adapter" / "cost_telemetry" / "anthropic_pricing.json"


def workspace(repo: Path, seat_app: str) -> dict[str, Any]:
    """This firm's own entry of workspaces.json; empty for a seat it does not name."""
    path = repo / "operator" / "ops-machine" / "workspaces.json"
    spaces = json.loads(path.read_text(encoding="utf-8"))["workspaces"].values()
    return next((w for w in spaces if w.get("seat_app") == seat_app), {})


def settings(repo: Path, seat_app: str) -> dict[str, Any]:
    """Its ``eight`` block, with the checkout and the seat its programs are started with."""
    return {**(workspace(repo, seat_app).get("eight") or {}), "repo": str(repo), "seat_app": seat_app}


def limit(settings: dict[str, Any], raw: dict[str, Any]) -> float:
    """What this request may cost: the firm's one number, or a ready-made run's own where that is higher and a task has a
    field as its ``limit_for`` says ({field: values}) and none as its ``limit_not_for``: the largest, never a sum."""
    most, far = _usd(settings.get("limit_usd", DEFAULT_LIMIT_USD)), elsewhere(raw)
    for run in settings.get("ready_made") or []:
        if "limit_usd" in run:
            named, never = run["limit_for"], run.get("limit_not_for") or {}
            can = [r for t, r in by_task(raw).items() if t not in far or not run.get("own_matter")]
            if any(is_named(r, named) and not is_named(r, never) for r in can):
                most = max(most, _usd(run["limit_usd"]))
    return most


def elsewhere(raw: dict[str, Any]) -> set[str]:
    """The tasks on another matter than the request's own, which no run marked ``own_matter`` can do anything for."""
    own = raw.get("matter_id")
    return {t["id"] for t in raw.get("tasks") or [] if own and (t.get("matter_id") or own) != own}


def by_task(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The request as each of its tasks alone would be, by the task's id. The row's document class is its first's."""
    env, first = raw.get("envelope") or {}, raw.get("document_class")
    tasks = raw.get("tasks") or [{"id": "", "lane": env.get("lane")}]
    return {t["id"]: {**raw, "envelope": {**env, "lane": t["lane"]}, "document_class": "" if n else first}
            for n, t in enumerate(tasks)}  # fmt: skip


def is_named(raw: dict[str, Any], named: dict[str, list[str]]) -> bool:
    """Whether the settings mean this request: one field of it holds one of the values named, {field: [values]}. A
    field is the row's own, or its envelope's when it says so (``envelope.<field>``): never one for the other."""
    has = {**raw, **{f"envelope.{k}": v for k, v in (raw.get("envelope") or {}).items()}}
    return any(has.get(field) in values for field, values in named.items())


def _usd(given: Any) -> float:
    if isinstance(given, bool) or not isinstance(given, int | float) or not 0 < given < math.inf:
        raise ValueError("a cost limit in the settings is not an amount")
    return float(given)


def spent(home: Path) -> float:
    """Everything the request's paid runs cost, one not settled at all it was given."""
    runs = home / RUNS
    total = 0.0
    for stem in sorted({p.stem for p in runs.iterdir() if p.suffix in (".json", ".given")}) if runs.is_dir() else []:
        usd = _settled(runs / f"{stem}.json")
        total += _given(runs / f"{stem}.given") if usd is None else usd
    return total


def _settled(path: Path) -> float | None:
    """What a run cost, None when its file does not say. NaN and a minus are no amounts: either would lift the limit."""
    try:
        lines = [x for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("{")]
        usd = [float(json.loads(x)["total_cost_usd"]) for x in lines]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return sum(usd) if usd and all(0 <= x < math.inf for x in usd) else None


def _given(path: Path) -> float:
    try:
        text = path.read_text(encoding="utf-8").strip()
        usd = float(text or 0)  # empty: cut short before its run was started
    except FileNotFoundError:
        return 0.0
    except (OSError, ValueError):
        return math.inf
    return usd if 0 <= usd < math.inf else math.inf


def left(home: Path) -> float:
    """What the request may still cost; 0 when its limit or its spend cannot be read."""
    try:
        rest = float((home / LIMIT).read_text(encoding="utf-8")) - spent(home)
    except (OSError, ValueError):
        return 0.0
    return rest if 0 < rest < math.inf else 0.0


class Reserved(NamedTuple):
    result: Path  # where :func:`settle` writes
    usd: float


def beside(home: Path, kinds: Iterable[str]) -> float:
    """The most a run of ``kinds`` may be given where a lead (bin/ops-monitor ``launch``) has run for the request's
    conversation: half of what that lead's newest run was given (``runs/<n>.given``), less what runs of these kinds on
    its requests (``homes``) took since it began (``runs/<n>.since``). No bound where none ran; 0 when it does not read."""
    try:
        at = home / "conversation"
        key = re.sub(r"[^a-z0-9:]", "", at.read_text(encoding="utf-8")) if at.exists() else ""
        lead = home.parent.parent / "state" / "monitor" / f"lead-{key or home.name}"
        newest = max((int(p.stem) for p in (lead / "runs").glob("*.given") if p.stem.isdigit()), default=None)
        if newest is None:
            return math.inf
        given = float((lead / "runs" / f"{newest}.given").read_text(encoding="utf-8"))
        since = datetime.fromisoformat((lead / "runs" / f"{newest}.since").read_text(encoding="utf-8").strip())
        listed = (lead / "homes").read_text(encoding="utf-8").split() if (lead / "homes").exists() else []
        taken = 0.0
        for run in {p for h in listed or [home] for k in kinds for p in (Path(h) / RUNS).glob(f"{k}-*.given")}:
            if run.stat().st_mtime >= since.timestamp():
                usd = _settled(run.with_suffix(".json"))
                taken += _given(run) if usd is None else usd
    except (OSError, ValueError):
        return 0.0
    most = given / 2 - taken
    return most if 0 < most < math.inf else 0.0


def reserve(home: Path, kind: str, share: float, least: float = 0.0, most: float = math.inf) -> Reserved | None:
    """``share`` of what is left, at most ``most``, set aside before a run starts. None, when that is nothing or less than
    ``least`` is left: start nothing. A share, so that a run which starts another leaves it a part."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", kind) or not 0 < share <= 1:
        raise ValueError("a paid run needs a plain name and a share of at most the whole")
    runs = home / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    with (runs / ".lock").open("a") as lock:  # two starters at once would each be given a share of the same money
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (given := min((rest := left(home)) * share, most)) <= 0 or rest < least:
            return None
        taken = (re.fullmatch(rf"{kind}-(\d+)\.(?:given|json)", p.name) for p in runs.iterdir())
        n = max((int(m.group(1)) for m in taken if m), default=0) + 1
        whole(runs / f"{kind}-{n}.given", f"{given:.6f}\n")
    return Reserved(runs / f"{kind}-{n}.json", given)


def settle(result: Path, usd: float) -> None:
    whole(result, json.dumps({"total_cost_usd": round(usd, 6)}) + "\n")


def settle_agent(result: Path, session: str, projects: Path | None = None) -> None:
    """A killed agent's run settled from its transcript; with none it stays counted at all it was given."""
    if (usd := transcript_usd(session, projects)) is not None and 0 <= usd < math.inf:
        settle(result, usd)


def transcript_usd(session: str, projects: Path | None = None) -> float | None:
    """What a session cost, by its own transcript and those of the agents it started. None when there is no transcript,
    or it used a model without a price: that is never nothing."""
    at = projects or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    found = [*at.glob(f"*/{session}.jsonl"), *at.glob(f"*/{session}/subagents/*.jsonl")]
    used: dict[str, tuple[str, dict[str, Any]]] = {}  # a message comes over several lines, its last one whole
    for path in found:
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines()):
            try:
                message = json.loads(line)["message"]
                usage, model = message["usage"], str(message.get("model") or "")
            except (ValueError, KeyError, TypeError):
                continue
            if usage and model != "<synthetic>":
                used[str(message.get("id") or f"{path}:{n}")] = (model, usage)
    try:
        card = json.loads(PRICES.read_text(encoding="utf-8"))
        return sum(_price(card, model, usage) for model, usage in used.values()) if found else None
    except (KeyError, ValueError, TypeError, AttributeError):
        return None


def _price(card: dict[str, Any], model: str, usage: dict[str, Any]) -> float:
    """One message in dollars. The card is in cents a million; a dated model name is priced as the name it begins with."""
    times = card["_meta"]["multipliers"]
    names = [m for m in card["models"] if model.startswith(m)]
    if not names:
        raise KeyError(model)
    rate = card["models"][max(names, key=len)]
    hour = int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    tokens = int(usage.get("input_tokens") or 0) + hour * (times["cache_write_1h"] - times["cache_write_5m"])
    tokens += int(usage.get("cache_creation_input_tokens") or 0) * times["cache_write_5m"]
    tokens += int(usage.get("cache_read_input_tokens") or 0) * rate.get("cache_read_multiplier", times["cache_read"])
    out = int(usage.get("output_tokens") or 0) * rate["output_per_million_cents"]
    return (tokens * rate["input_per_million_cents"] + out) / 100_000_000
