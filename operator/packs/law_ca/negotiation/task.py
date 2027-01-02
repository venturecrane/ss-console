"""The negotiation watch as a kind of work: readers, each working alone, return the finished list of every offer,
demand and acceptance of each matter that has a new document. The pack never decides what is entered: the seat's
own code holds each entry to the papers and counts the votes, on bytes it fetches again
(runners/tasks/tasks/negotiation/votes.py, run inside the seat writer ``enter_by_workspace``).

Steps (kind.toml declares them):

1. ``documents`` (code, unpaid): the slot's new documents as the seat planned them, each matter's earlier letters
   about offers and its tabs as they stand (the doorway's ``documents`` read, laid out by
   document_deliverables/support/negotiation_sitting.py), kept for the readers in batches of one matter each, with its
   index and what the seat knows of it (batches.py says what goes in and what is cut), and the job's route
   recorded (``calls``, chronology/direct.py ``planned``). Reads expected to cost more than the job may still spend
   leave earlier documents out, then leave matters for the next sitting (``later``); when not one matter fits, the
   declared stop ``over_cap``, before anything is read. What is then left pays for the look at the slot's
   other new emails, and at the earlier emails nobody ever looked at of each matter being read (sift.py). A matter
   with such an email is not batched here: its documents are kept whole (``open``) for the next step.
2. ``read`` (paid): first, on a job planned on direct calls, the look at those emails (sift.py), whose failure
   stops nothing, and which stops before a call that could take the day's looks past what the seat gave. Each open matter is then batched, with the earlier documents a yes puts in front of its readers
   (``opened``); one whose yes what is left cannot pay for waits for the next slot (``later``), which has it as any
   earlier paper. A run taken up again has the same answers, so the same batches. Then as many readers as the seat
   asks for (its plan's ``readers``) on the same documents and the same brief, keys ``read:<r>:<batch>``, none seeing another's answer, a batch's reads one after another so the
   later ones find its inputs still cached. On a job planned on direct calls each is ONE direct model call
   (chronology/direct.py ``work``): the brief the cached system prompt, the inputs in the message and cached too; the
   answer is the reply. On a workspace that cannot make direct calls each read is an agent session under its own
   ceiling. A run that left no usable lists.json is run once more (``read:<r>:<batch>:again``). A second one, or a
   run that failed, fails THAT MATTER alone: its other reads are not paid for, and the other matters go on. When not
   one matter was read and every failure was a run that never answered (the model or the session is down, which
   says nothing of the documents), the declared stop ``work_failed``: the next slot reads the same documents, no
   try of theirs spent.
3. ``stage`` (code, unpaid): the kind's one effect, the staged record: each new document's file id and the sha256
   of the bytes read (or that its matter's reads failed, which the seat counts as one of its three tries, or that it is left for
   later), and each matter's lists, reader by reader, what the look answered of each email, and what the looks cost
   (``look_micros``, for a seat that counts a day's looks). The lane's delivery sends it through the seat writer (dry run, then the digest confirmed).

A job laid out for other instructions than this release's (a seat, or a job planned, on another release) is stopped
``work_failed`` before it is read or staged: the next slot reads the same documents.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, direct
from packs.law_ca.negotiation import batches, reads, sift
import document_deliverables.coordinator.limit as limit
from document_deliverables.runs.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: The instructions the readers are given, which the seat names in its plan (tasks/negotiation/votes.py ``ASKS``).
BRIEFS = "v5"
#: What the seat knows of the firm and of each matter, its tabs among it, for the readers to read by.
ABOUT = "about.json"
#: What a reader sees of a document's index entry, as when the instructions were tried.
SHOWN = ("doc", "file", "matter", "earlier", "part", "parts", "first_message", "last_message")
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
#: The keys a read's runs go under, per read and batch: its first, and the one more run a run that left no
#: result gets.
READ_KEYS = ("read:{r}:{b}", "read:{r}:{b}:again")
#: One read run's own ceiling.
READ_CEILING_MICROS = limit.micros(limit.NEGOTIATION_READ_LIMIT_USD)
#: The characters one batch may carry, its index and what is known of its matters included: what the read
#: ceiling buys (batches.py ``budget``).
BATCH_CHARS = batches.budget(READ_CEILING_MICROS)
#: The task's own cap (kind.toml ``[cost]``), where the sitting passes no ``cap_left_micros``.
TASK_CAP_MICROS = limit.micros(limit.NEGOTIATION_TASK_LIMIT_USD)
OVER_CAP = "over_cap"
READ_TIMEOUT_S = 3600
WORK_FAILED = "work_failed"
#: Why a matter was not read, as the record names it: a run that never answered, or answers that are no lists.
NOT_RUN, UNUSABLE = "read_failed", "read_unusable"
#: The kind's one effect: the record the lane's delivery sends to the seat writer.
STAGE = "stage_record"
ANSWER = "lists.json"
OTHER_RELEASE = f"laid out for other instructions than {BRIEFS}: the seat or this task is on another release"


def _task(ctx: Ctx) -> str:
    return str(ctx.inputs()["job"])


def _cap_left(ctx: Ctx) -> int:
    left = ctx.inputs().get("cap_left_micros")
    return left if type(left) is int and left > 0 else TASK_CAP_MICROS


def _about(about: dict[str, Any], index: list[dict[str, Any]]) -> dict[str, Any]:
    """What the seat knows, of the batch's own matter."""
    mid = index[0]["matter"]
    return {"firm": about["firm"], "matters": [m for m in about["matters"] if m["matter"] == mid]}


def _shown(index: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The index as the reader sees it. Its file ids, names and hashes stay with the job: a name can mislead."""
    return [{k: e[k] for k in SHOWN if k in e} for e in index]


def _kept(ctx: Ctx, about: dict[str, Any], calls: list[list[batches.Item]], first: int) -> list[dict[str, Any]]:
    """The batches kept for the readers, numbered from ``first``."""
    kept: list[dict[str, Any]] = []
    for b, batch in enumerate(calls, start=first):
        index = [e for e, _t in batch]
        kept.append(
            {
                "index": index,
                "index_ref": common.keep_json(ctx, f"index-{b}.json", _shown(index)),
                "about_ref": common.keep_json(ctx, f"about-{b}.json", _about(about, index)),
                "texts": [dict(ctx.keep(e["file"], t.encode("utf-8"))) for e, t in batch],
            }
        )
    return kept


def documents_step(ctx: Ctx) -> Outcome:
    """The matters with a new document kept for the readers, one matter a batch: each document's numbered text, the
    batch's index naming them, and what the seat knows of the matter."""
    folder = Path(str(ctx.read("documents", {"job": _task(ctx)})["path"]))
    laid = json.loads((folder / "documents.json").read_text(encoding="utf-8"))
    readers = laid.get("readers")
    if laid.get("asks") != BRIEFS or type(readers) is not int or readers < 1:
        return NeedHelp(WORK_FAILED, tried=OTHER_RELEASE)
    about, calls, left = laid["about"], direct.planned(ctx), _cap_left(ctx)
    room = BATCH_CHARS - len(json.dumps(about, ensure_ascii=False))
    matters = batches.matters_of(laid["documents"])
    read, later = batches.fit(matters, room, readers, left)
    if matters and not read:
        sizes = [batches.size_of(b) for b in batches.calls_of(matters[0], room)]
        return NeedHelp(
            OVER_CAP,
            tried=f"{len(matters)} matters, the first of {sum(sizes)} characters: its {readers} reads alone are "
            f"expected to cost ${batches.estimate_micros(sizes, readers) / 1e6:.2f}, over the ${left / 1e6:.2f} the "
            "job may spend, and no other fits",
        )
    # Rounded down once, over every batch: once for each matter would leave a few micros more, and one email more.
    left -= batches.estimate_micros([batches.size_of(c) for m in read for c in batches.calls_of(m, room)], readers)
    emails = sift.asked(laid, {m.id for m in read}, BATCH_CHARS, left) if calls == direct.DIRECT else []
    asked = {e["file_id"] for call in emails for e in call}
    back = {m.id: [d for d in laid.get("back") or [] if d["matter"] == m.id and asked & set(d["when"])] for m in read}
    kept = _kept(ctx, about, [c for m in read if not back[m.id] for c in batches.calls_of(m, room)], 1)
    whole = [{"new": m.new, "earlier": m.earlier, "back": back[m.id]} for m in read if back[m.id]]
    opened = {"room": room, "left": left, "about": about, "matters": whole}
    new = [
        {"file_id": str(d["file_id"]), **({"later": OVER_CAP} if m.id in later else {"sha256": str(d["sha256"])})}
        for m in matters
        for d in m.new
    ]
    planned = {"briefs": BRIEFS, "readers": readers, "batches": kept, "documents": new, "calls": calls}
    looks = {"emails": sift.kept(ctx, emails), "look_left": laid.get("look_left_micros")}  # None: an older seat's
    return Done({**planned, **looks, "open": common.keep_json(ctx, "open.json", opened) if whole else None})


def opened(
    ctx: Ctx, planned: dict[str, Any], looked: dict[str, bool | None], spent: int
) -> tuple[list[dict[str, Any]], list[str]]:
    """(the batches of the matters ``documents`` left open, the new documents of those that wait for the next slot),
    now that the looks are answered and ``spent`` on."""
    if not planned.get("open"):
        return [], []
    held = json.loads(ctx.kept(planned["open"]))
    room, left, readers = held["room"], held["left"] - spent, planned["readers"]
    built: list[dict[str, Any]] = []
    later: list[str] = []
    for each in held["matters"]:
        m = batches.Matter(str(each["new"][0]["matter"]), each["new"], each["earlier"])
        found = [d for d in each["back"] if any(looked.get(fid) for fid in d["when"])]
        full = batches.joined(m, found) if found else m
        alone = batches.cost_of(m, room, readers)
        more = batches.cost_of(full, room, readers) - alone
        if more > max(left, 0):
            later += [str(d["file_id"]) for d in m.new]
            left += alone  # fitted, and not read
            continue
        left -= more
        first = len(planned["batches"]) + len(built) + 1
        built += _kept(ctx, held["about"], batches.calls_of(full, room), first)
    return built, later


def _usable(ctx: Ctx, reply: dict[str, Any], index: list[dict[str, Any]]) -> dict[str, list[Any]] | None:
    try:
        return reads.parse(common.json_out(ctx, reply, ANSWER), index)
    except reads.ReadUnusable:
        return None


def read_batch(
    ctx: Ctx, r: int, b: int, brief: str, batch: dict[str, Any], calls: bool = False
) -> tuple[dict[str, Any], int]:
    """Read ``r`` of batch ``b``: its lists, or ``{"code", "why"}`` when it gave none; and what its runs cost.
    ``calls``: each run is one direct model call (else an agent session)."""
    spent = 0
    inputs = [
        common.ref(batch["index_ref"], "index.json"),
        common.ref(batch["about_ref"], ABOUT),
        *(common.ref(t) for t in batch["texts"]),
    ]
    reply: dict[str, Any] = {}
    for key in READ_KEYS:
        reply = direct.work(
            ctx, key.format(r=r, b=b), brief, reads=inputs, answer=ANSWER, timeout_s=READ_TIMEOUT_S,
            max_cost_micros=READ_CEILING_MICROS, direct=calls, cache_inputs=True,
        )  # fmt: skip
        spent += common.usage(reply)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return {"code": NOT_RUN, "why": f"read {r} of batch {b}: {reply.get('error_code') or 'failed'}"}, spent
        got = _usable(ctx, reply, batch["index"])
        if got is not None:
            return got, spent
    if reply.get("no_reply"):
        return {"code": NOT_RUN, "why": f"read {r} of batch {b}: the model did not answer"}, spent
    return {"code": UNUSABLE, "why": f"read {r} of batch {b}: no usable {ANSWER} after one more run"}, spent


def _looked(ctx: Ctx, planned: dict[str, Any], brief: str) -> tuple[dict[str, bool | None], int] | None:
    """(the answer of each email asked about, what the calls really cost); None when the run is to pause. On a seat
    that counts a day's looks, no call that could take them past what it gave (sift.py ``most``) and none after it. A
    settled call costs again what it cost, so a run taken up again stops at the same one."""
    looked: dict[str, bool | None] = {}
    spent, today = 0, planned.get("look_left")
    for c, call in enumerate(planned.get("emails") or [], start=1):
        if ctx.should_pause():
            return None
        if today is not None and spent + sift.most(ctx, call, c, brief) > today:
            break
        said, cost = sift.look(ctx, call, c, brief, READ_TIMEOUT_S)
        looked, spent = {**looked, **said}, spent + cost
    return looked, spent


def read_step(ctx: Ctx) -> Outcome:
    """The look at the emails, the matters left open for its answers batched, then each reader's list of each matter,
    every batch by every reader in a row (its inputs stay cached between them); a matter read over several batches has each reader's lists of them joined. A matter one read of which
    gave no list is ``failed`` and read no further; the others go on. A pause between runs is not an attempt
    (settled runs replay)."""
    planned = ctx.result_of("documents")
    try:
        brief = common.brief("read", planned["briefs"], BRIEF_DIR, BRIEFS)
    except FileNotFoundError:  # an earlier release's instructions, which this one no longer carries
        return NeedHelp(WORK_FAILED, tried=OTHER_RELEASE)
    lists: dict[str, list[dict[str, list[Any]]]] = {}
    failed: dict[str, dict[str, Any]] = {}
    calls = direct.on(ctx, planned)
    sifting = common.brief("sift", planned["briefs"], BRIEF_DIR, BRIEFS)
    answered = _looked(ctx, planned, sifting) if calls else ({}, 0)
    if answered is None:
        return Retry()
    looked, look_micros = answered
    spent = look_micros
    built, later = opened(ctx, planned, looked, spent)
    for b, batch in enumerate([*planned["batches"], *built], start=1):
        mid = str(batch["index"][0]["matter"])
        for r in range(1, planned["readers"] + 1):
            if mid in failed:
                break
            if ctx.should_pause():
                return Retry()
            got, cost = read_batch(ctx, r, b, brief, batch, calls)
            spent += cost
            mine = lists.setdefault(mid, [{k: [] for k in reads.LISTS} for _ in range(planned["readers"])])[r - 1]
            for k in reads.LISTS:
                mine[k] += got.get(k) or []
            if "code" in got:
                failed[mid] = got
            elif any(len(mine[k]) > reads.MAX_ENTRIES for k in reads.LISTS):
                why = f"read {r} lists more than {reads.MAX_ENTRIES} entries for the matter"
                failed[mid] = {"code": UNUSABLE, "why": why}
    if failed and set(failed) == set(lists) and all(f["code"] == NOT_RUN for f in failed.values()):
        return NeedHelp(WORK_FAILED, tried=f"no matter was read: {next(iter(failed.values()))['why']}")
    read = {mid: each for mid, each in lists.items() if mid not in failed}
    done = {"lists": read, "failed": failed, "looked": looked, "look_micros": look_micros, "usage_micros": spent}
    return Done({**done, "built": [b["index"] for b in built], "later": later})


def stage_step(ctx: Ctx) -> Outcome:
    """The staged record: every new document, read, failed with its matter or left for later, the lists of
    each matter that was read, and the look's answers and cost."""
    planned = ctx.result_of("documents")
    if planned["briefs"] != BRIEFS:
        return NeedHelp(WORK_FAILED, tried=OTHER_RELEASE)
    got = ctx.result_of("read")
    read = [*(b["index"] for b in planned["batches"]), *(got.get("built") or [])]
    failed = {
        e["file_id"]: got["failed"][e["matter"]]["code"]
        for index in read
        for e in index
        if e["matter"] in got["failed"]
    }
    unread = {fid: {"failed": code} for fid, code in failed.items()}
    unread |= {fid: {"later": OVER_CAP} for fid in got.get("later") or []}
    documents = [
        {"file_id": d["file_id"], **unread[d["file_id"]]} if d["file_id"] in unread else d for d in planned["documents"]
    ]
    matters = [{"matter": mid, "reads": each} for mid, each in got["lists"].items()]
    record = {"job": _task(ctx), "asks": BRIEFS, "documents": documents, "matters": matters}
    looks = {"looked": got["looked"]} if got.get("looked") else {}
    looks |= {"look_micros": got["look_micros"]} if looks and planned.get("look_left") is not None else {}
    ctx.effect(STAGE, "seat", {**record, **looks})
    return Done({"documents": len(documents)})


STEPS = {"documents": documents_step, "read": read_step, "stage": stage_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing a reader listed: the seat's own checks and count are the check."""
    return CheckVerdict(ok=True)


__all__ = [
    "ANSWER",
    "BATCH_CHARS",
    "BRIEFS",
    "OVER_CAP",
    "READ_KEYS",
    "STAGE",
    "check_step",
    "documents_step",
    "opened",
    "read_step",
    "run_step",
    "stage_step",
]
