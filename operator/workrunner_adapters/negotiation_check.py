"""A HOLD-AND-CHECK of the negotiation watch over the seat's held documents, at no cost, writing nothing.

    python -m workrunner_adapters.seat_job --dry --negotiation --held [<job_id>] --seat-app hermes-<slug>
        --repo <checkout> --out <dir> [--worker stub|subscription|walled]
    python -m workrunner_adapters.seat_job --dry --negotiation --files <id,id,...> --seat-app hermes-<slug>
        --repo <checkout> --out <dir> [--worker stub|subscription|walled]

The bar before the kind is switched on (docs/plans/job-runner/remaining-kinds.md, "Negotiation"): the held
documents, three times, against the two-reader answer key kept in the firm's workspace. Each run here is the
real slot's own code (the lane's row in sitting_lanes.py, the real kind, the real runner) behind dry_sitting
``DrySeat``, and the seat's own writer deciding in its dry run (``enter_by_workspace --dry-run``, which
writes nothing): every other write is logged as the command it would have sent, never sent.

PAGED, NEVER READ WHOLE. The held set is first read as ids alone (``plan_by_workspace --held --ids-only``:
each held file's id, its matter and its counters from the lane's state, nothing fetched from Smokeball), and
each slot then plans only its own documents (``--files``). The held set fetched and read in one call (every
held document's bytes and text) ran past the workspace's 900 s seat-call timeout three times on the firm's
seat (2026-12-13), with no way to count the held set from outside: a call's size must be bounded by the
slot, never by how much the seat happens to hold.

A CAPPED REHEARSAL (``--files``) needs no held set and no job home: exactly the documents named, at most
one slot's worth (``SLOT``), planned and run through the real slot as one slot.

SLOTS BY WHOLE MATTERS. The held set is read in slots of at most twenty documents (the seat's own
``max_docs``), as production slots are, each under the kind's own cap. A slot holds whole matters, every held
document of a matter in the same slot, oldest first, slots filled up to twenty; a matter with more than
twenty held documents is a slot of its own (if the cap stops it, its ending says so; it is never split).
WHY: a dry run enters nothing, so a later slot reads the tab without the rows an earlier slot would have
entered, and two files of one event split across two slots would each enter a row: a fault the proof would
score that production does not have. Within one slot the seat's code makes the two files one row.

What is written to ``<out>``:

- ``outcomes.json``: every slot's dry-run outcome list as the seat printed it, concatenated in slot order;
- ``slots.json``: each slot's file ids and the ending it reached, so a stopped slot is visible;
- ``negotiation/<job>.json``: the staged record each slot sent to the writer's dry run.

A FREE TRIAL OF THE READERS' INSTRUCTIONS on saved documents: no model call, no seat, nothing written outside
the folder named, and only counts and codes printed.

    python -m workrunner_adapters.negotiation_check collect --state <a saved run's state folder> [--state ...]
        --matters <matters.json> --to <saved.json>
    python -m workrunner_adapters.negotiation_check give --saved <saved.json> --to <folder>
    python -m workrunner_adapters.negotiation_check decide --saved <saved.json> --to <folder> [--right <right.json>]

``saved.json`` is the seat's plan in shape: ``firm`` ({"domains", "names"}), ``matters`` (each ``matter_id``,
``number``, ``title``, ``tabs`` and ``known`` {"parties", "claims", "losses", "other_matters": [{"number",
"title"}, the same client's]}) and ``documents`` (each ``file_id``, ``matter_id``, ``name``, ``ext``, ``saved``,
its words as ``text``, or in ``file``, a path beside it, and ``scan`` true for a scan). A
document's words may be already numbered (``=== MESSAGE 0 | ...``), as a saved run keeps them: ``collect`` makes
``saved.json`` from the documents saved runs kept (the folder holding ``state.db`` and ``kept``), with the
``firm`` and ``matters`` of ``matters.json``.

``give`` writes ``read-<1..3>/batch-<n>/system.txt`` and ``message.txt``: exactly what each read is given. A
reader answers each on its own with one JSON object, saved beside them as ``events.json``. ``decide`` holds the
answers to the seat's own code, on each matter's first tab, and leaves what it decided per document in
``decided.json`` in the folder. ``right.json`` is the right answers, ``{"documents": [{"file_id": "...",
"events": [{"side": "theirs", "kind": "offer", "amount": 15000, "date": "2026-10-05"}]}]}``: an event is held
only to the keys given (``amount`` null: no figure), and a document with no events must enter nothing.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.ports.worker import Worker
from workrunner_adapters import negotiation_sitting, sitting_lanes

#: Documents per slot: as many as the seat plans for one (plan_by_workspace).
SLOT = 20
SYNTHETIC = "dry-sitting-negotiation"


def slots_of(documents: list[dict[str, Any]], most: int = SLOT) -> list[list[str]]:
    """The held documents' ids in slots of whole matters (the module's docstring says why), each matter's
    oldest first, matters in the order of their oldest document; a slot is filled up to ``most`` documents and
    a matter with more is a slot of its own. A held id the lane's state names no matter for (``matter_id``
    "") is put with the others the state names none for."""
    matters: dict[str, list[dict[str, Any]]] = {}
    for doc in sorted(documents, key=lambda d: str(d.get("saved") or "")):  # stable: a tie keeps the given order
        matters.setdefault(str(doc.get("matter_id") or ""), []).append(doc)
    slots: list[list[str]] = []
    for docs in matters.values():
        ids = [str(d["file_id"]) for d in docs]
        if slots and len(slots[-1]) + len(ids) <= most:
            slots[-1].extend(ids)
        else:
            slots.append(ids)
    return slots


def held_slots(dry: Any, job_id: str | None = None) -> list[list[str]]:
    """The held set's slots from its ids alone (``--held --ids-only``: nothing fetched), by whole matters as
    ``slots_of`` makes them, each at most the seat's own ``max_docs`` (a larger matter excepted). The order
    within a slot is the seat's, oldest first, when the slot plans its files."""
    held = dry.inner("negotiation_plan", {"job": job_id or SYNTHETIC, "held": True})
    if not held.get("ok") or not isinstance(held.get("held"), list):
        raise SystemExit(
            f"the seat's held set could not be read as ids ({held.get('error') or 'no held list'}): "
            "the seat's release must carry plan_by_workspace --held --ids-only"
        )
    most = held.get("max_docs")
    rows = [r for r in held["held"] if isinstance(r, dict) and r.get("file_id")]
    return slots_of(rows, int(most) if isinstance(most, int) and most > 0 else SLOT)


def given_slots(files: list[str]) -> list[list[str]]:
    """A capped rehearsal's one slot: exactly the documents named, each once, at most ``SLOT``."""
    ids = list(dict.fromkeys(str(f).strip() for f in files if str(f).strip()))
    if not ids:
        raise SystemExit("--files names no document")
    if len(ids) > SLOT:
        raise SystemExit(f"--files names {len(ids)} documents: a rehearsal slot reads at most {SLOT}")
    return [ids]


def hold_and_check(
    dry: Any,
    out: Path,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    job_id: str | None = None,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """The held set (or, with ``files``, exactly those documents) through the real slot behind ``dry`` (a
    DrySeat), a slot at a time, each slot planning only its own documents; ``outcomes.json`` and
    ``slots.json`` written, and the slots returned."""
    paged = given_slots(files) if files is not None else held_slots(dry, job_id)
    lane = next(row for row in sitting_lanes.LANE_JOBS if row.lane == "negotiation")
    slots, outcomes = [], []
    for n, ids in enumerate(paged, start=1):
        job = job_id or f"{SYNTHETIC}-{n}"
        dry.negotiation_files, dry.negotiation_outcomes = ids, None
        env = {"kind": "negotiation", "job_id": job}
        home = out / "home" / f"slot-{n}"
        ending = lane.run(job, home=home, seat=dry, make_worker=make_worker, cap_usd=cap_usd, envelope=env)
        outcomes.extend(dry.negotiation_outcomes or [])
        slots.append({"slot": n, "job": job, "files": ids, "ending": ending})
    (out / "outcomes.json").write_text(json.dumps(outcomes, indent=1), encoding="utf-8")
    (out / "slots.json").write_text(json.dumps(slots, indent=1), encoding="utf-8")
    return {"slots": slots, "outcomes": len(outcomes), "documents": sum(len(s["files"]) for s in slots)}


# -- the free trial of the readers' instructions (the module's docstring) ----------------------------------------

_NUMBERED = re.compile(
    r"^=== MESSAGE (\d+) \| (\w+) \| from: (.*?) \| to: (.*) \| dated: (\d{4}-\d\d-\d\d|not shown)"
    r"(?: \| subject: (.*))? ===$",
    re.MULTILINE,
)


def _messages(doc: dict[str, Any]) -> list[Any]:
    """The document's messages: split by the seat's code, or read back from the numbered words a run kept (a
    header repeated for one message's next piece, batches.py ``_cut``, joins that message)."""
    from jobs.negotiation import messages as msgs  # pyright: ignore[reportMissingImports] - the jobs runner

    text = str(doc.get("text") or "")
    if not text.startswith("=== MESSAGE 0 | "):
        return list(msgs.split(text, str(doc.get("ext") or "")))
    found: list[list[Any]] = []
    for m in _NUMBERED.finditer(text):
        n = int(m.group(1))
        if n == len(found) or (found and n == len(found) - 1):
            found.append([m]) if n == len(found) else found[-1].append(m)
    heads = [m for ms in found for m in ms]
    ends = {m: after.start() for m, after in zip(heads, heads[1:], strict=False)}

    def shown(raw: str) -> str:
        return "" if raw == "not shown" else raw

    return [
        msgs.Message(
            n, ms[0].group(2), shown(ms[0].group(3)), shown(ms[0].group(4)), shown(ms[0].group(5)) or None,
            "\n".join(text[m.end() + 1 : ends.get(m, len(text))].rstrip("\n") for m in ms),
            ms[0].group(6) or "",
        )
        for n, ms in enumerate(found)
    ]  # fmt: skip


def _saved(path: Path) -> dict[str, Any]:
    """The saved documents as a plan the seat's current code would give, each with its words in hand."""
    from jobs.negotiation import messages as msgs, named  # pyright: ignore[reportMissingImports]

    plan = {**json.loads(path.read_text(encoding="utf-8")), "asks": named.ASKS}
    for doc in plan["documents"]:
        if doc.get("file"):
            doc["text"] = (path.parent / str(doc["file"])).read_text(encoding="utf-8")
        ms = _messages(doc)
        doc["laid"] = {"messages": len(ms), "text": msgs.render(ms)}
    return plan


def _batches(plan: dict[str, Any]) -> tuple[str, Any, list[list[tuple[dict[str, Any], str]]]]:
    from packs.law_ca.negotiation import job

    laid = negotiation_sitting.laid_out(plan)
    words = {str(d["file_id"]): d["laid"] for d in plan["documents"]}
    laid["documents"] = [{**d, **words[d["file_id"]]} for d in laid["documents"]]
    version, packed = job.batched(laid)
    return version, laid["about"], packed


def give(saved: Path, to: Path) -> dict[str, int]:
    """Each read's system words and message for each batch, written where its answer goes beside them."""
    from packs.law_ca.chronology import common, direct
    from packs.law_ca.negotiation import job

    version, about, packed = _batches(_saved(saved))
    brief = common.brief("read", version, job.BRIEF_DIR, job.BRIEFS)
    for b, batch in enumerate(packed, start=1):
        files = {"index.json": json.dumps([e for e, _t in batch], sort_keys=True, ensure_ascii=False)}
        files[job.ABOUT] = json.dumps(about, sort_keys=True, ensure_ascii=False)
        files |= {e["file"]: t for e, t in batch}
        refs = [{"name": name, "sha256": name, "size": len(text)} for name, text in files.items()]
        asked = direct.request(None, "read", brief, refs, job.EVENTS, dict(files))
        assert asked is not None  # every input is a text already in hand
        for r in range(1, job.READS + 1):
            folder = to / f"read-{r}" / f"batch-{b}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "system.txt").write_text(asked["system"], encoding="utf-8")
            message = "\n\n".join(block["text"] for block in asked["messages"][0]["content"])
            (folder / "message.txt").write_text(message, encoding="utf-8")
    return {"documents": len({e["file_id"] for batch in packed for e, _t in batch}), "batches": len(packed)}


def _answers(plan: dict[str, Any], to: Path) -> dict[str, list[list[dict[str, Any]]]]:
    """file_id -> its three reads' namings, from the answers put beside what ``give`` wrote."""
    from packs.law_ca.negotiation import job, reads

    _version, _about, packed = _batches(plan)
    out: dict[str, list[list[dict[str, Any]]]] = {
        e["file_id"]: [[] for _r in range(job.READS)] for batch in packed for e, _t in batch
    }
    for b, batch in enumerate(packed, start=1):
        for r in range(job.READS):
            path = to / f"read-{r + 1}" / f"batch-{b}" / job.EVENTS
            if not path.is_file():
                raise SystemExit(f"answer_missing: read {r + 1}, batch {b}")
            try:
                got = reads.parse(json.loads(path.read_text(encoding="utf-8")), [e for e, _t in batch], judges=True)
            except (ValueError, reads.ReadUnusable):
                raise SystemExit(f"answer_unusable: read {r + 1}, batch {b}") from None
            for file_id, named in got.items():
                out[file_id][r].extend(named)
    return out


def _decided(plan: dict[str, Any], answers: dict[str, list[list[dict[str, Any]]]]) -> dict[str, list[dict[str, Any]]]:
    """file_id -> what the seat's code decides of it, on its matter's first tab."""
    from jobs.negotiation import decide, named  # pyright: ignore[reportMissingImports] - the jobs runner

    told = plan.get("firm") or {}
    firm = decide.Firm(frozenset(told.get("domains") or []), tuple(told.get("names") or []))
    tabs = {str(m["matter_id"]): (m.get("tabs") or [{"rows": []}])[0] for m in plan.get("matters") or []}
    out: dict[str, list[dict[str, Any]]] = {str(d["file_id"]): [] for d in plan["documents"]}
    batches: dict[str, Any] = {}
    for d in sorted(plan["documents"], key=lambda d: (str(d.get("saved") or ""), str(d["file_id"]))):
        fid = str(d["file_id"])
        doc = decide.Doc(
            fid, str(d.get("name") or ""), str(d.get("ext") or ""), str(d.get("text") or ""), str(d.get("saved") or ""),
            tuple(d.get("transcriptions") or ()), bool(d.get("scan")) and not d.get("transcriptions"),
        )  # fmt: skip
        judged = decide.judge_messages(doc, _messages(d), named.named_from_json(answers.get(fid)), firm)
        batch = batches.setdefault(str(d.get("matter_id") or ""), decide.Batch())
        batch.judged.extend((doc, j) for j in judged)
    for mid, batch in batches.items():
        for o in batch.on(tabs.get(mid) or {"rows": []})[1]:
            out[o.file_id].append(o.to_json())
    return out


def _is(event: dict[str, Any], o: dict[str, Any]) -> bool:
    """Whether a decided event is the right one, on the keys the right answer gives."""
    got = {**o, "amount": None if o["cents"] is None else o["cents"] / 100}
    return all(got.get(k) == v for k, v in event.items() if k in ("side", "kind", "amount", "date"))


def score(right: dict[str, Any], decided: dict[str, list[dict[str, Any]]]) -> Counter[str]:
    """The right answers against what was decided. An event already on the tab, from an earlier copy, counts as
    entered."""
    n: Counter[str] = Counter({"right": 0, "wrong": 0, "missed": 0, "left_alone": 0, "not_given": 0})
    for doc in right["documents"]:
        if str(doc["file_id"]) not in decided:
            n["not_given"] += 1
            continue
        on = [o for o in decided[str(doc["file_id"])] if o["status"] in ("enter", "already_present")]
        n["left_alone"] += not on and not doc.get("events")
        for event in doc.get("events") or []:
            hit = next((o for o in on if _is(event, o)), None)
            n["right" if hit else "missed"] += 1
            if hit:
                on.remove(hit)
        n["wrong"] += len(on)
    return n


def collect(states: list[Path], matters: Path, to: Path) -> dict[str, int]:
    """``saved.json`` from what saved runs kept: each document once, by its file and matter, as last read."""
    from workrunner.core import kept, store

    docs: dict[tuple[str, str], dict[str, Any]] = {}
    for state in states:
        st = store.Store(state / "state.db")
        rows = st.conn.execute(
            "SELECT job_id, result_json FROM step_results WHERE step = 'documents' ORDER BY generation"
        )
        for row in rows.fetchall():
            for batch in (json.loads(row["result_json"] or "{}")).get("batches") or []:
                for e, ref in zip(batch["index"], batch["texts"], strict=True):
                    text = kept.read_kept(state, row["job_id"], dict(ref)).decode("utf-8")
                    key = (str(e["matter"]), str(e["file_id"]))
                    if e.get("part", 1) > 1 and key in docs:
                        own = text.find(f"=== MESSAGE {int(e['first_message'])} |")  # past the email it repeats
                        docs[key]["text"] += "\n\n" + text[max(own, 0) :]
                        continue
                    docs[key] = {"file_id": key[1], "matter_id": key[0], "name": e["name"],
                                 "ext": Path(e["name"]).suffix.lower(), "saved": "", "text": text}  # fmt: skip
    told = json.loads(matters.read_text(encoding="utf-8"))
    plan = {"firm": told.get("firm") or {}, "matters": told.get("matters") or [], "documents": list(docs.values())}
    to.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return {"documents": len(docs), "runs": len(states)}


def main(argv: list[str] | None = None) -> int:
    """The free trial (the module's docstring): prints one line of counts and codes."""
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.negotiation_check")
    ap.add_argument("mode", choices=("collect", "give", "decide"))
    ap.add_argument("--state", action="append", type=Path, default=[])
    ap.add_argument("--matters", type=Path)
    ap.add_argument("--saved", type=Path)
    ap.add_argument("--right", type=Path)
    ap.add_argument("--to", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.mode == "collect":
        if not a.state or a.matters is None:
            ap.error("collect needs --state and --matters")
        print(json.dumps(collect(a.state, a.matters, a.to)))
        return 0
    if a.saved is None:
        ap.error(f"{a.mode} needs --saved")
    if a.mode == "give":
        print(json.dumps(give(a.saved, a.to)))
        return 0
    plan = _saved(a.saved)
    decided = _decided(plan, _answers(plan, a.to))
    (a.to / "decided.json").write_text(json.dumps(decided, indent=1, ensure_ascii=False), encoding="utf-8")
    codes = Counter(f"{o['status']}:{o['stop']}".rstrip(":") for outs in decided.values() for o in outs)
    line: dict[str, Any] = {"documents": len(decided), "named_nothing": sum(not outs for outs in decided.values())}
    line["outcomes"] = dict(sorted(codes.items()))
    if a.right is not None:
        line["score"] = dict(score(json.loads(a.right.read_text(encoding="utf-8")), decided))
    print(json.dumps(line))
    return 0


__all__ = [
    "SLOT", "SYNTHETIC", "collect", "give", "given_slots", "held_slots", "hold_and_check", "main",
    "score", "slots_of",
]  # fmt: skip


if __name__ == "__main__":
    raise SystemExit(main())
