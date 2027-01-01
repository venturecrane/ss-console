"""Which kinds of task are PROVEN on this seat, and the hold an unproven one
waits in.

THE RULE (the Captain, 2026-10-13). No new kind of task goes live on a real firm
request until it has passed a full dry run on a real matter of that client, and
SMD hears about the request immediately so the proof happens within hours, not
a day. Evidence: about 45 of A&P's 52 defects from 09-01 to 10-13 happened in a
kind's first one to three live uses (ss-console PR "lane-proof gate").

A KIND KEY names a kind of task: the skill that queues it, plus the document
class for the drafting kind of work, whose classes are different tasks (the first
discovery set, 2026-10-12, failed in ways the mediation brief never had):
``medical-chronology-maintainer``, ``demand-letter-drafter``,
``document-drafter.discovery_set``, ``litigation-status``,
``negotiation-watch``. The overlay's request cards read the same keys.

THE PROVEN SET is two files in the medchron tree, both root-owned on the
volume, so neither the agent uid nor the broker can prove a kind of work:

* ``kind-proofs.yaml``: the AUTHORED seed and revocations, reviewed in git
  (``operator/customers/<slug>/kind-proofs.yaml``), staged to the vault by the
  provisioner and fetched by the entrypoint every boot;
* ``kind-proofs.runtime.json``: events appended on the seat by
  ``tasks lane-proof accept`` (a passed proof run plus SMD's verify id) and
  ``revoke``, so a proof takes effect without a reprovision, which would kill
  a running task.

A key is proven when the authored file does not revoke it and either its last
runtime event is ``proven`` or it has no runtime event and the authored file
proves it. An unreadable file proves nothing: the kind holds and SMD is paged,
which is loud and recoverable; the opposite failure would deliver unproven work.

THE HOLD. ``Daemon.claim_next`` asks :func:`admits` before claiming each
envelope. An unproven one is skipped (the kind of work keeps claiming proven tasks
behind it) and stays ``submitted``/``queued``: not ``held``, which on most
ledgers can only move to ``failed``. The ledger row gets one same-state note,
``task_for_workspace: <key>``, which is what the overlay's request cards page SMD
on. When the kind of work is proven, the note is cleared BEFORE the task is claimed (a
reason left on a delivered row once told a requester false things,
2026-10-08), and the task runs exactly as it would have.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import work_kinds, work_kind_takers
from .seat_probes import sticky_level

logger = logging.getLogger("tasks.daemon")

AUTHORED_NAME = "kind-proofs.yaml"
RUNTIME_NAME = "kind-proofs.runtime.json"
HOLDS_DIR = "kind-holds"
HOLD_PREFIX = "task_for_workspace: "
#: Both words of it: the one above, and the one on rows noted before 2026-12-30.
HOLD_PREFIXES = (HOLD_PREFIX, "lane_unproven: ")
#: The reason on a waiting task's row while the client has the Operator paused (:func:`seat_paused`). It writes no
#: audit row, so the ops machine's pickup never offers the task (workspace_broker/work_kind_take.py ``note_kind``).
SEAT_PAUSED = "seat_paused"
#: A task the firm's workspace took (``medchron/workspace_task.py``, 2026-12-07): its daemon
#: state. ``admits`` never admits it, proven or not, so a kind proof re-opened by a
#: rollback cannot put the seat's own route on it too; with ``claimed`` false no
#: restart resumes it, and with no ``finished_at`` no wipe ends it.
WORKSPACE_STATE = "workrunner"

#: The skill that queues each daemon kind's tasks (the kind's ``WORK_KIND``).
SKILLS = {work_kind: work_kinds.KIND_SKILL[work_kind] for work_kind in work_kinds.QUEUED_KINDS}
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}(?:\.[a-z0-9_]{1,40})?$")
_CLASS_RE = re.compile(r"^[a-z_]{1,40}$")
UPDATE_CLASS = "update_delivered"
DEADLINES_CLASS = "deadlines"
REASSIGN_CLASS = "reassign"
DISCOVERY12_CLASS = "discovery12"
REVISE_PREFIX = "revise_"
#: Amended discovery responses (``drafting/amended.py``).
AMENDED_CLASS = "amended_discovery_response"
#: Responses with the exhibit PDFs built and filed (``drafting/exhibit_stage.py``).
EXHIBITS_CLASS = "discovery_response_exhibits"
#: A drafting-kind "set up our ..." task (``library_setup_work_kind``): its own proof,
#: never a document class's. A dark one (``live`` false) sends and writes
#: nothing, so it is admitted without one; a live one waits for its proof.
LIBRARY_SETUP_CLASS = "library_setup"
#: The administrator's choice from that list (``library_setup/accept.py``): it
#: WRITES the firm's library file, so it waits for a proof of its own, never the
#: read-only list's.
LIBRARY_ACCEPT_CLASS = "library_setup_accept"
VERIFY_RE = re.compile(r"^vfy_[0-9A-HJKMNP-TV-Z]{26}$")


def work_kind_key(work_kind: str, envelope: dict[str, Any]) -> str:
    """The kind of task an envelope asks for. A drafting envelope with no
    readable class is ``document-drafter.unknown``: never proven, so held."""
    skill = SKILLS.get(work_kind)
    if skill is None:
        return f"unknown-lane.{re.sub(r'[^a-z_]', '_', work_kind.lower())[:40] or 'none'}"
    if work_kind == "drafting" and envelope.get("kind") == LIBRARY_SETUP_CLASS:
        accept = envelope.get("mode") == "accept"
        return f"{skill}.{LIBRARY_ACCEPT_CLASS if accept else LIBRARY_SETUP_CLASS}"
    if work_kind == "drafting":
        cls = str(envelope.get("document_class") or "")
        cls = cls if _CLASS_RE.match(cls) else "unknown"
        if cls == "discovery_response" and envelope.get("amended") is True:
            # 2026-11-23: amended responses after the other side's letter are their
            # own kind of task; the runner marks the envelope when it takes that path
            # (drafting/amended.py), so the proof result and any re-admission read it.
            return f"{skill}.{AMENDED_CLASS}"
        if cls == "discovery_response" and envelope.get("exhibits") is True:
            # 2026-12-02: building and filing the exhibit PDFs reads every page and
            # files more on the matter; the runner marks the envelope when it takes
            # that path (drafting/exhibit_stage.py), so the proof result reads this key.
            return f"{skill}.{EXHIBITS_CLASS}"
        if isinstance(envelope.get("revise"), dict):
            # 2026-11-04: revising a filed brief in place WRITES new versions
            # over the firm's files, so it waits for its own proof run, never
            # riding the class's fresh-draft proof.
            return f"{skill}.{REVISE_PREFIX}{cls}"
        return f"{skill}.{cls}"
    if work_kind == "litigation" and envelope.get("report") == "deadlines":
        # 2026-10-15: the deadlines report is a different task from the status
        # list (no model, two workbooks, another folder), so it waits for its
        # own proof run on the seat, never riding the status list's.
        return f"{skill}.{DEADLINES_CLASS}"
    if work_kind == "litigation" and envelope.get("report") == "reassign":
        # 2026-10-15: the staff reassignment WRITES to the firm's matters and
        # tasks, so its first live request waits for its own proof run (which
        # stops before the first write and reports what it would move).
        return f"{skill}.{REASSIGN_CLASS}"
    if work_kind == "litigation" and envelope.get("report") == DISCOVERY12_CLASS:
        # 2026-10-29: the 12-section discovery breakdown is a paid read of
        # every case's discovery papers, so its first live request waits for
        # its own proof run, never riding the status list's.
        return f"{skill}.{DISCOVERY12_CLASS}"
    if work_kind == "medchron" and isinstance(envelope.get("update"), dict):
        # 2026-10-13: an update INTO the delivered chronology is its own kind of
        # task (it reads the delivered document and deletes the one it replaces),
        # so it waits for its own proof run on the seat, never riding the run's.
        return f"{skill}.{UPDATE_CLASS}"
    return skill


@dataclass
class Proofs:
    """The effective proven set; ``problems`` says what could not be read."""

    proven: dict[str, dict[str, Any]] = field(default_factory=dict)
    revoked: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    #: Who takes a kind the authored file revokes (``taken_by``: ``workrunner`` only).
    revoked_taken: dict[str, str] = field(default_factory=dict)
    #: Keys whose LAST runtime event is ``revoked``: ``{key: {"why", "at"}}``. A runtime
    #: revocation already takes the key out of ``proven``; this keeps why and when, so a
    #: task waiting on a kind of work SMD closed on purpose is never paged as a new kind of ask.
    revoked_runtime: dict[str, dict[str, str]] = field(default_factory=dict)

    def is_proven(self, key: str) -> bool:
        return key in self.proven and key not in self.revoked

    def revocation(self, key: str) -> dict[str, str] | None:
        """Why and when ``key``'s proof was revoked (the authored file's ``revoked``
        list, or the last runtime event), or None when it never was."""
        if key in self.revoked:
            taken = self.revoked_taken.get(key, "")
            return {"why": self.revoked[key], "at": "", "taken_by": taken, "source": "authored"}
        got = self.revoked_runtime.get(key)
        return {**got, "source": "runtime"} if got else None


def _authored(path: Path, out: Proofs) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        out.problems.append(f"{path.name} absent")
        return {}
    try:
        import yaml

        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        work_kinds = doc.get("lanes") or {}
        revoked = doc.get("revoked") or []
        if not isinstance(work_kinds, dict) or not isinstance(revoked, list):
            raise ValueError("lanes must be a mapping and revoked a list")
    except Exception as exc:  # noqa: BLE001 - an unreadable seed proves nothing, said once per read
        out.problems.append(f"{path.name} unreadable: {type(exc).__name__}")
        return {}
    for item in revoked:
        key = str((item or {}).get("key") or "") if isinstance(item, dict) else ""
        if KEY_RE.match(key):
            out.revoked[key] = str(item.get("why") or "")
            if item.get("taken_by") in TAKERS:
                out.revoked_taken[key] = str(item["taken_by"])
    return {k: dict(v or {}, source="authored") for k, v in work_kinds.items() if KEY_RE.match(str(k))}


def read_events(run_dir: Path) -> list[dict[str, Any]]:
    path = Path(run_dir) / RUNTIME_NAME
    if not path.is_file():
        return []
    doc = json.loads(path.read_text(encoding="utf-8"))
    events = doc.get("events") if isinstance(doc, dict) else None
    if not isinstance(events, list):
        raise ValueError(f"{RUNTIME_NAME} carries no events list")
    return [e for e in events if isinstance(e, dict)]


def load(run_dir: Path) -> Proofs:
    out = Proofs()
    proven = _authored(Path(run_dir) / AUTHORED_NAME, out)
    try:
        events = read_events(Path(run_dir))
    except Exception as exc:  # noqa: BLE001 - see the module note: unreadable proves nothing
        out.problems.append(f"{RUNTIME_NAME} unreadable: {type(exc).__name__}")
        return out
    for e in events:
        key = str(e.get("key") or "")
        if not KEY_RE.match(key):
            continue
        if e.get("event") == "proven":
            proven[key] = {**e, "source": "runtime"}
            out.revoked_runtime.pop(key, None)
        elif e.get("event") == "revoked":
            proven.pop(key, None)
            taken = str(e.get("taken_by") or "") if e.get("taken_by") in TAKERS else ""
            out.revoked_runtime[key] = {"why": str(e.get("why") or ""), "at": str(e.get("at") or ""), "taken_by": taken}
    out.proven = proven
    return out


def append_event(run_dir: Path, event: dict[str, Any]) -> dict[str, Any]:
    """Append one runtime event, atomically, root-owned 0644. Root only: the
    file's directory is the medchron tree, which no other uid can write."""
    run_dir = Path(run_dir)
    events = read_events(run_dir)
    row = {**event, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
    events.append(row)
    tmp = run_dir / f".{RUNTIME_NAME}.tmp"
    tmp.write_text(json.dumps({"events": events}, indent=1) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(run_dir / RUNTIME_NAME)
    return row


# ---------------------------------------------------------------------------
# The hold at claim
# ---------------------------------------------------------------------------


def _hold_path(d: Any, task_id: str) -> Path:
    return Path(d.run_dir) / HOLDS_DIR / f"{d.WORK_KIND}-{task_id}.json"


def holds(run_dir: Path) -> list[dict[str, Any]]:
    """Every task currently waiting on its kind's proof, oldest first."""
    folder = Path(run_dir) / HOLDS_DIR
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.glob("*.json")):
        try:
            out.append(both_names.read_json(p))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda h: float(h.get("held_at") or 0))


def set_aside_hold(d: Any, task_id: str, dest: Path) -> Path | None:
    """Move a task's hold marker out of ``kind-holds/`` to ``dest`` (a file
    path), for a task that ended without running: ``holds`` then no longer
    lists it as waiting on a proof, and the marker is kept beside the task for
    whoever reads it later. None when the task had no hold."""
    marker = _hold_path(d, task_id)
    if not marker.is_file():
        return None
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        marker.replace(dest)
    except FileNotFoundError:
        return None
    return dest


def seat_verbs() -> frozenset[str]:
    """The commands ``jobs`` registers on this build (``seat_verbs.VERBS``, held equal to the CLI's tree)."""
    from .seat_verbs import VERBS

    return VERBS


def runs_on_seat(d: Any, env: dict[str, Any]) -> bool:
    """Whether a task of this envelope has a run of its own on this seat: the kind says it does
    (``RUNS_ON_SEAT``, false for the chronology since 2026-12-12) and the ``jobs`` command its child
    would run is one this build still has. One rule for every kind: a kind whose seat run was removed
    (the drafting, demand and records runs, 2026-12-12; the negotiation run, 2026-12-14) never starts a
    child for a command that is gone, a proof run's included; its tasks wait for the firm's workspace."""
    if not getattr(d, "RUNS_ON_SEAT", True):
        return False
    verb = d.child_verb(env) if hasattr(d, "child_verb") else None
    return verb is None or verb in seat_verbs()


def nothing_takes(d: Any, env: dict[str, Any]) -> bool:
    """Whether this queued task is taken by nothing: no run of its own on the seat (``runs_on_seat``) and no
    workspace that takes its kind (``work_kind_takers``, generated from the workspace's switched-on kinds). It waits
    for good, whatever is repaired, so SMD is told it needs a hand finish."""
    return not runs_on_seat(d, env) and work_kind_takers.nothing_takes(work_kind_key(d.WORK_KIND, env))


def hand_finish_note(key: str, proofs: Proofs) -> str:
    """Why a task nothing takes needs a hand finish, short enough to survive an alert (``task_notes.ALERT_MAX``)."""
    if proofs.problems:
        return (
            f"needs a hand finish ({key}): the seat's switch file could not be read, so this request was not handed "
            "to the workspace; repairing the file does not release it"
        )
    return f"needs a hand finish ({key}): nothing on the seat or in the workspace takes this queued task"


def _page_hand_finish(d: Any, task_id: str, key: str, proofs: Proofs, marker: Path) -> None:
    """Page SMD once about a task nothing takes. The marker says it was paged, so a task noted while something
    still took its kind is paged when that stops, and none is paged twice."""
    from . import task_notes

    try:
        hold = both_names.read_json(marker)
    except (OSError, ValueError):
        hold = {}
    if not isinstance(hold, dict) or hold.get("hand_finish"):
        return
    why = hand_finish_note(key, proofs)
    marker.write_text(json.dumps(both_names.stored({**hold, "why": why, "hand_finish": True})), encoding="utf-8")
    task_notes.tell(d, task_id, why=why, hand_finish=True)


def seat_paused(d: Any) -> bool:
    """Whether the client has the Operator paused: HARD_STOP, or a stop file that cannot be read. No file is
    a fresh Machine, not a pause."""
    return sticky_level(str(getattr(d, "sticky_db", None) or "")) in ("HARD_STOP", "unknown")


def _wait_out_pause(d: Any, task_id: str, state: str, row: dict[str, Any]) -> None:
    """A waiting task under a pause: its row says so once, and it gets no kind-hold note, which is what offers a
    task to the firm's workspace. The first tick after the pause lifts writes that note over this one."""
    if row.get("reason") == SEAT_PAUSED:
        return
    try:
        d.broker.record(task_id, state, {"reason": SEAT_PAUSED})
    except Exception as exc:  # noqa: BLE001 - retried next tick; the task waits either way
        logger.warning("could not note the pause on %s: %s", task_id, exc)
        return
    logger.info("%s task %s waits: the Operator is paused", d.WORK_KIND, task_id)


def admits(d: Any, task_id: str, env_path: Path, row: dict[str, Any]) -> bool:
    """True when the daemon may claim this envelope now. Records the hold once,
    and clears it once, through the kind's own broker ``record``. Never a task the
    firm's workspace has taken (``WORKSPACE_STATE``)."""
    if d._daemon_state(task_id).get("state") == WORKSPACE_STATE:
        return False
    try:
        env = both_names.read_json(env_path)
    except (OSError, ValueError):
        env = {}
    env = env if isinstance(env, dict) else {}
    if d.WORK_KIND == "drafting" and env.get("kind") == LIBRARY_SETUP_CLASS and env.get("live") is False:
        return True  # dark: it reads and counts, and nothing reaches anyone
    key = work_kind_key(d.WORK_KIND, env)
    proofs = load(Path(d.run_dir))
    marker = _hold_path(d, task_id)
    state = str(row.get("state") or "")
    # A task with no run of its own on the seat (``runs_on_seat``) is never admitted: it waits for the
    # firm's workspace, whatever the proofs say.
    if proofs.is_proven(key) and runs_on_seat(d, env):
        if marker.is_file():
            try:
                d.broker.record(task_id, state, {"reason": ""})
            except Exception as exc:  # noqa: BLE001 - the note must be gone before the task runs; next tick retries
                logger.warning("could not clear the kind hold on %s, not claiming yet: %s", task_id, exc)
                return False
            marker.unlink(missing_ok=True)
            logger.info("%s task %s released: kind of work %s is proven", d.WORK_KIND, task_id, key)
        return True
    stranded = nothing_takes(d, env)
    if not marker.is_file():
        if seat_paused(d):
            _wait_out_pause(d, task_id, state, row)
            return False
        closed = proofs.revocation(key)
        why = "; ".join(proofs.problems) or (closed_note(closed) if closed else "never proven on this seat")
        if not closed and proofs.is_proven(key):
            # Proven, but the seat has no run of its own for it any more (``runs_on_seat``): said as such,
            # never as an unproven kind of work.
            verb = d.child_verb(env) if hasattr(d, "child_verb") else None
            why = f"no run of its own on this seat (tasks {verb or 'run'} is removed)"
        try:
            d.broker.record(task_id, state, {"reason": f"{HOLD_PREFIX}{key}"})
        except Exception as exc:  # noqa: BLE001 - retried next tick; the task is not claimed either way
            logger.warning("could not note the kind hold on %s: %s", task_id, exc)
            return False
        marker.parent.mkdir(mode=0o700, exist_ok=True)
        marker.write_text(
            json.dumps(
                both_names.stored(
                    {"work_kind": d.WORK_KIND, "task_id": task_id, "key": key, "why": why, "held_at": d.clock()}
                )
            ),
            encoding="utf-8",
        )
        logger.warning(
            "%s task %s HELD: kind of work %s is not proven on this seat (%s)", d.WORK_KIND, task_id, key, why
        )
        if not stranded:
            # A waiting task of a kind of work in task_notes.WORK_KINDS pages SMD once; the
            # requester is told nothing (task_notes, Captain 2026-11-06).
            from . import task_notes

            page = (
                f"{closed_head(closed)}: {why}"
                if closed
                else (f"waiting: {why}" if proofs.is_proven(key) else f"waiting on the {key} proof run")
            )
            task_notes.tell(d, task_id, why=page)
    if stranded:
        _page_hand_finish(d, task_id, key, proofs, marker)
    return False


def claim_move(src: Path, dst: Path) -> bool:
    """The claim's rename of a queued envelope into its task dir; False when it is
    gone: the workspace's take made the same atomic rename first, so of the two
    exactly one holds the envelope."""
    try:
        Path(src).replace(dst)
    except FileNotFoundError:
        return False
    return True


#: Who may take a kind whose seat route is closed (a revocation's ``taken_by``).
TAKERS = frozenset({"workrunner"})
#: The switch that hands requests to the workspace (workspace_broker/handed.py ``SWITCH_KEY``, ``REASONS``; the broker reads it,
#: this file only checks it, and workspace_broker/tests/test_handed.py keeps the two in step).
HANDED_KEY = "handed_reasons"
HANDED_REASONS = frozenset(
    {"change_to_filed", "could_not_reply", "unfamiliar_request", "task_stopped", "no_reply", "request"}
)
#: How a request is handed (handed.py ``OPTIONS_KEY``, ``OPTIONS``; kept in step the same way).
HANDED_OPTIONS_KEY = "handed_options"
HANDED_OPTIONS = frozenset({"whole_email", "tasks"})
#: The reasons ``whole_email`` needs beside it (handed.py ``WHOLE_EMAIL_NEEDS``, kept in step the same way):
#: without ``request`` a kind submit after the bound handed the request would run the task on the seat while the lead
#: does the email too; without ``no_reply`` the bound has no row to open.
WHOLE_EMAIL_NEEDS = frozenset({"request", "no_reply"})


def closed_head(closed: dict[str, str]) -> str:
    """How a revoked kind's waiting task is paged: the workspace's, or a closed kind. Never asked for a task
    nothing takes (``nothing_takes``), whose ``taken_by`` may outlive the workspace kind it named."""
    return "waiting for the Document Deliverables System" if closed.get("taken_by") == "workrunner" else "waiting"


def closed_note(closed: dict[str, str]) -> str:
    """A revoked kind's hold, in words: the seat's route for this kind was closed, when
    and why (``Proofs.revocation``), and, only when the revocation says so
    (``taken_by: workrunner``), that the firm's workspace takes it. Never "proof run":
    re-opening a closed kind is a decision, not a command."""
    when = f" on {closed['at'][:10]}" if closed.get("at") else ""
    why = f' ("{closed["why"]}")' if closed.get("why") else ""
    if closed.get("taken_by") == "workrunner":
        return f"the seat's older route for this kind was closed{when}{why}; the firm's workspace takes it"
    return f"this kind is closed on this seat{when}{why}"


def validate(path: Path) -> list[str]:
    """Problems with an authored ``kind-proofs.yaml``; empty when it is good.
    The provisioner refuses to stage a file with any: a typo in a key would
    otherwise hold a kind of work the author meant to prove, silently."""
    import yaml

    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        return [f"unreadable: {type(exc).__name__}: {exc}"]
    if not isinstance(doc, dict):
        return ["the file is not a mapping"]
    known = ("schema", "lanes", "revoked", *both_names.SWITCHES, *both_names.SWITCHES.values())
    problems = [f"unknown top-level key {k!r}" for k in doc if k not in known]
    if doc.get("schema") != 1:
        problems.append("schema must be 1")
    problems += [
        f"{new} and {was} say different things"
        for new, was in both_names.SWITCHES.items()
        if new in doc and was in doc and doc[new] != doc[was]
    ]
    reasons, options = ([] if (v := both_names.switch(doc, k)) is None else v for k in (HANDED_KEY, HANDED_OPTIONS_KEY))
    if not isinstance(reasons, list) or not set(reasons) <= HANDED_REASONS:
        problems.append(f"{HANDED_KEY} must be a list of {sorted(HANDED_REASONS)}")
    if not isinstance(options, list) or not set(options) <= HANDED_OPTIONS:
        problems.append(f"{HANDED_OPTIONS_KEY} must be a list of {sorted(HANDED_OPTIONS)}")
    elif "whole_email" in options and not (isinstance(reasons, list) and WHOLE_EMAIL_NEEDS <= set(reasons)):
        problems.append(
            f"{HANDED_OPTIONS_KEY}: whole_email needs {' and '.join(sorted(WHOLE_EMAIL_NEEDS))} in {HANDED_KEY}"
            " too, or a task could run on the seat while the workspace also answers the email"
        )
    work_kinds, revoked = doc.get("lanes"), doc.get("revoked")
    if not isinstance(work_kinds, dict):
        return [*problems, "lanes must be a mapping (use {} for none)"]
    for key, entry in work_kinds.items():
        if not KEY_RE.match(str(key)):
            problems.append(f"kind key {key!r} is not a kind key")
        if not isinstance(entry, dict) or not str(entry.get("evidence") or "").strip():
            problems.append(f"{key}: every proven kind names its evidence")
    if not isinstance(revoked, list):
        return [*problems, "revoked must be a list (use [] for none)"]
    for item in revoked:
        if not isinstance(item, dict) or not KEY_RE.match(str(item.get("key") or "")) or not item.get("why"):
            problems.append(f"revoked entry {item!r} needs a lane key and a why")
        elif "taken_by" in item and item["taken_by"] not in TAKERS:
            problems.append(f"revoked entry {item.get('key')}: taken_by must be one of {sorted(TAKERS)}")
    return problems


def older_copy(text: str) -> str:
    """An authored file as the vault holds it under its older name: each handed request switch under both its keys, for a
    seat on a release that knows only the older one. The vault's copy under the new name is the file as reviewed."""
    import yaml

    doc = yaml.safe_load(text)
    also = {was: doc[new] for new, was in both_names.SWITCHES.items() if new in doc and was not in doc}
    return text if not also else text.rstrip("\n") + "\n" + yaml.safe_dump(also)


__all__ = [
    "AUTHORED_NAME",
    "HANDED_KEY",
    "HANDED_OPTIONS",
    "HANDED_OPTIONS_KEY",
    "WHOLE_EMAIL_NEEDS",
    "HANDED_REASONS",
    "HOLD_PREFIX",
    "HOLD_PREFIXES",
    "WORKSPACE_STATE",
    "closed_head",
    "closed_note",
    "claim_move",
    "KEY_RE",
    "Proofs",
    "RUNTIME_NAME",
    "SEAT_PAUSED",
    "SKILLS",
    "VERIFY_RE",
    "admits",
    "append_event",
    "holds",
    "work_kind_key",
    "load",
    "read_events",
    "seat_paused",
    "set_aside_hold",
    "older_copy",
    "validate",
]


if __name__ == "__main__":  # the publisher's check: python -m tasks.work_kind_proof <file> [copy]
    import sys

    found = validate(Path(sys.argv[1]))
    for p in found:
        print(f"{sys.argv[1]}: {p}", file=sys.stderr)
    if not found and len(sys.argv) > 2:  # the publisher's: and write the copy it keeps under the older name
        Path(sys.argv[2]).write_text(older_copy(Path(sys.argv[1]).read_text(encoding="utf-8")), encoding="utf-8")
    sys.exit(1 if found else 0)
