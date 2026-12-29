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

SAVED ANSWERS THROUGH THE SEAT'S OWN CODE, for new instructions or new checks: no model call, no seat, no job,
nothing written anywhere.

    python -m workrunner_adapters.negotiation_check <folder> [--keys <keys.json>] [--text]

A case is any folder under ``<folder>`` (or itself) that holds the readers' inputs, in it or in its ``inputs``:
``index.json``, ``about.json`` and the texts the index names, in the layout the readers' instructions describe
(packs/law_ca/negotiation/briefs). In the case folder too, at any depth, is each reader's answer, a
``lists*.json``. A case with more answers than an entry needs readers is checked once for every set of them; an
answer the job would not take is a line of its own (``unusable``) and is left out. Each case goes through the
job's own parser
(packs/law_ca/negotiation/reads.py), the seat's record (``enter_record``) and what the seat makes of it
(``enter_outcomes``), every tab taken as one the Operator keeps. Printed, one JSON line each: every matter's
rows entered and already there, the questions SMD would get with their reasons and how many emails the firm would
get (``--text``: the emails too), then the totals. What needs more than one matter's papers (one file on two
matters) is not tried here.

``keys.json`` is the right answers, one entry a matter, named by its id in ``index.json`` or its case folder's name:

    {"<matter>": {"events": [{"side": "theirs", "amount": 15000, "date": "2026-10-05", "tab": 1, "row": null}],
                  "question": false}}

An event is held only to the fields given (``kind`` may be given too); ``amount`` null when none is stated; ``row``
null for one that must be entered and the row's number for one already there. An event of earlier papers alone is
never entered, so leave it out. ``question``, when given, is whether SMD must be told of the matter. A matter with
no entry is printed and not scored.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from collections.abc import Callable
from itertools import combinations
from pathlib import Path
from typing import Any

from workrunner.ports.worker import Worker
from workrunner_adapters import sitting_lanes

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


# -- saved answers through the seat's own code (the module's docstring) -----------------------------------------

_HEAD = re.compile(
    r"^=== MESSAGE (\d+) \| (\w+) \| from: (.*?) \| to: (.*) \| dated: (\d{4}-\d\d-\d\d|not shown)"
    r"(?: \| subject: (.*))? ===$",
    re.MULTILINE,
)


def _messages(text: str) -> list[Any]:
    """A document's messages read back from its numbered text (the seat's ``messages.render``): its headers are
    the ones numbered 0, 1, 2 ... in order."""
    from jobs.negotiation import messages as msgs  # pyright: ignore[reportMissingImports] - the jobs runner

    heads: list[re.Match[str]] = []
    for m in _HEAD.finditer(text):
        if int(m.group(1)) == len(heads):
            heads.append(m)
    ends = [m.start() for m in heads[1:]] + [len(text)]

    def shown(raw: str) -> str:
        return "" if raw == "not shown" else raw

    return [
        msgs.Message(
            n, m.group(2), shown(m.group(3)), shown(m.group(4)), shown(m.group(5)) or None,
            text[m.end() + 1 : end].rstrip("\n"), m.group(6) or "",
        )
        for n, (m, end) in enumerate(zip(heads, ends, strict=True))
    ]  # fmt: skip


def _inputs(case: Path) -> Path:
    return case / "inputs" if (case / "inputs" / "index.json").is_file() else case


def _case(folder: Path) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    """A case's index (a document with no file id named by its number), what was known, and its texts by file id."""
    inputs = _inputs(folder)
    raw = json.loads((inputs / "index.json").read_text(encoding="utf-8"))
    index = [
        {**d, "file_id": str(d.get("file_id") or f"doc-{d['doc']}"), "matter": str(d["matter"]),
         "name": str(d.get("name") or d["file"])}
        for d in raw
    ]  # fmt: skip
    about = json.loads((inputs / "about.json").read_text(encoding="utf-8"))
    texts = {d["file_id"]: (inputs / str(d["file"]).removeprefix("inputs/")).read_text(encoding="utf-8") for d in index}
    return index, about, texts


def _tabs(shown: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tabs the readers were shown (jobs/negotiation/view.py ``shown``) as the seat holds them."""
    from jobs.negotiation import rows  # pyright: ignore[reportMissingImports]

    return [
        {"plaintiff_index": int(t["tab"]) - 1, "name": str(t.get("name") or ""), "details": rows.OPERATOR_MARK,
         "rows": [{**r, "row": int(r["row"]) - 1} for r in t.get("rows") or []]}
        for t in shown
    ]  # fmt: skip


def _of(raw: Any, mid: str, index: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """One saved answer's lists for one matter, as the job takes them (``reads.parse``)."""
    from packs.law_ca.negotiation import reads

    said = raw.get("matters") if isinstance(raw, dict) else None
    own = (
        [{**m, "matter": mid} for m in said if isinstance(m, dict) and str(m.get("matter")) == mid]
        if isinstance(said, list)
        else []
    )
    return reads.parse({"matters": own}, [d for d in index if d["matter"] == mid])


def _answers(case: Path, index: list[dict[str, Any]]) -> tuple[list[tuple[str, Any]], list[dict[str, Any]]]:
    """(each usable answer saved in the case, by its path there; a line for each the job would not take)."""
    good, bad = [], []
    for p in sorted(case.rglob("lists*.json")):
        name = str(p.relative_to(case))
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            for mid in {d["matter"] for d in index}:
                _of(raw, mid, index)
            good.append((name, raw))
        except ValueError as exc:
            bad.append({"case": case.name, "unusable": name, "why": str(exc)[:200]})
    return good, bad


def decided(index: list[dict[str, Any]], about: dict[str, Any], texts: dict[str, str], said: list[Any]) -> list[dict]:
    """What the seat would do with these answers, matter by matter: its own plan of each
    (``enter_outcomes.matter_plan``)."""
    from jobs.negotiation import enter_outcomes, enter_record, quotes, scan, votes  # pyright: ignore[reportMissingImports]

    firm = quotes.Firm(frozenset(about["firm"].get("domains") or []), tuple(about["firm"].get("names") or []))
    out = []
    for mid in dict.fromkeys(d["matter"] for d in index):
        mine = [d for d in index if d["matter"] == mid]
        given = [_of(raw, mid, index) for raw in said]
        known = about["matters"].get(mid) or {}
        docs, messages = {}, {}
        for d in mine:
            ms = messages[d["file_id"]] = _messages(texts[d["file_id"]])
            words = "\n\n".join(m.body for m in ms)
            docs[d["file_id"]] = quotes.Doc(d["file_id"], str(d["name"]), Path(str(d["name"])).suffix.lower(), words)
        new = [d["file_id"] for d in mine if not d.get("earlier")]
        rec = {"job": "check", "asks": votes.ASKS, "seen": "0" * 16,
               "documents": [{"file_id": f, "sha256": "0" * 64} for f in new],
               "matters": [{"matter": mid, "reads": given}]}  # fmt: skip
        fields = enter_record.parse(rec, "check", {})
        files = [{"id": f, "name": Path(d.name).stem, "ext": d.ext} for f, d in docs.items()]
        row = {"id": mid, "number": known.get("number") or "", "title": known.get("title") or ""}
        papers = votes.Papers(docs, messages, frozenset(new), _tabs(known.get("tabs") or []), firm)
        ctx = enter_outcomes.Context(state=Path("/nonexistent"), today="2000-01-01")
        matter = scan.Matter(row, files, {})
        out.append(enter_outcomes.matter_plan(ctx, matter, fields["documents"], fields["matters"][0]["reads"], papers))
    return out


def score(key: dict[str, Any], plan: dict[str, Any]) -> Counter[str]:
    """One matter's right answers against what the seat would do."""

    def is_it(event: dict[str, Any], o: dict[str, Any]) -> bool:
        got = {**o, "amount": None if o["cents"] is None else o["cents"] / 100}
        want = {k: v for k, v in event.items() if k in ("tab", "side", "kind", "amount", "date")}
        row = event.get("row")
        there = o["status"] == "enter" if row is None else (o["status"], o["row"]) == ("already_present", row)
        return there and all(got.get(k) == v for k, v in want.items())

    left = [o for o in plan["outcomes"] if o["status"] in ("enter", "already_present")]
    n: Counter[str] = Counter()
    for event in key.get("events") or []:
        hit = next((o for o in left if is_it(event, o)), None)
        n["right" if hit else "missed"] += 1
        if hit:
            left.remove(hit)
    n["wrong"] += sum(o["status"] == "enter" for o in left)
    if "question" in key:
        n["question_right" if bool(plan["held"]) == bool(key["question"]) else "question_wrong"] += 1
    return n


def _line(plan: dict[str, Any], text: bool) -> dict[str, Any]:
    from jobs.negotiation import enter_apply  # pyright: ignore[reportMissingImports]

    done = {
        g["key"]: {"entries": [{"status": "written", "row": e["row"]} for e in g["entries"]], "summary_stale": False}
        for g in plan["groups"]
    }
    mails = [n["text"] for n in enter_apply.notices(plan, done)]
    about = ("tab", "row", "side", "kind", "cents", "date", "files")
    rows = {s: [{k: o[k] for k in about} for o in plan["outcomes"] if o["status"] == s]
            for s in ("enter", "already_present")}  # fmt: skip
    asks = [{k: h[k] for k in ("reason", "cents", "files")} for h in plan["held"]]
    return {**rows, "questions": asks, "emails": mails if text else len(mails)}


def check(folder: Path, keys: dict[str, Any], text: bool = False) -> list[dict[str, Any]]:
    """Every case under ``folder``: a line per matter and set of answers, then the totals."""
    from jobs.negotiation import votes  # pyright: ignore[reportMissingImports]

    lines: list[dict[str, Any]] = []
    total: Counter[str] = Counter()
    found = [p.parent for p in folder.rglob("index.json")]
    for case in sorted({p.parent if p.name == "inputs" else p for p in found}):
        index, about, texts = _case(case)
        answers, unusable = _answers(case, index)
        lines += unusable
        total["unusable"] += len(unusable)
        if len(answers) + len(unusable) < votes.READERS:
            raise SystemExit(f"{case}: {len(answers)} answers saved; an entry needs {votes.READERS} readers")
        for some in combinations(answers, votes.READERS):
            for plan in decided(index, about, texts, [raw for _name, raw in some]):
                mid = plan["matter"]["id"]
                line = {"case": case.name, "matter": mid, "answers": [name for name, _raw in some],
                        **_line(plan, text)}  # fmt: skip
                key = keys.get(mid) or keys.get(case.name)
                if key is not None:
                    line["score"] = dict(got := score(key, plan))
                    total += got
                total.update(matters=1, entered=len(line["enter"]), already_there=len(line["already_present"]),
                             questions=len(line["questions"]), matters_asked=int(bool(line["questions"])))  # fmt: skip
                lines.append(line)
    return [*lines, {"total": dict(total)}]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.negotiation_check")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--keys", type=Path)
    ap.add_argument("--text", action="store_true", help="print the emails the firm would get")
    a = ap.parse_args(argv)
    keys = json.loads(a.keys.read_text(encoding="utf-8")) if a.keys else {}
    for line in check(a.folder, keys, a.text):
        print(json.dumps(line, ensure_ascii=False))
    return 0


__all__ = ["SLOT", "SYNTHETIC", "check", "decided", "given_slots", "held_slots", "hold_and_check", "main", "score",
           "slots_of"]  # fmt: skip


if __name__ == "__main__":
    raise SystemExit(main())
