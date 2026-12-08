"""A stand-in runner for the matter_records kind, on the invented matter 24-118 (fixtures/records).

Each step runs in declared order through the kind's job, seeing only the inputs its ``reads`` declare and
the results of the steps in its ``after``; results go through JSON. The select and check agents are
stand-ins that answer what a test scripts. The rules are the real ones, records_contract's
(:func:`real_rules`), as the kind's plugin.py wires them.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from packs.law_ca.records import job as records_job
from packs.law_ca.records import rules
from packs.law_ca.records.rules import Rules
from workrunner.api import Done
from workrunner.core import declaration

OPERATOR = Path(__file__).resolve().parents[3]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "records"
KIND = Path(__file__).resolve().parents[1] / "kinds" / "matter_records"


def real_rules() -> Rules:
    """The rules the kind's plugin.py wires: records_contract's own."""
    return rules.from_contract()


def find_pages(shown: dict[str, Any], kept: dict[str, bytes]) -> dict[str, Any]:
    """A correct pages reader: for each item, the runs of shown pages whose words (text, or the words on the
    page's picture) carry the item's date of service as it is written in the item."""
    import re

    out = []
    for it in shown["items"]:
        date = re.search(r"\d{1,2}/\d{1,2}/\d{2,4}", it["asked"])
        hits = []
        for p in shown["pages"]:
            words = p["text"] if "text" in p else kept[p["image"]].decode()
            if date and date.group(0) in words:
                hits.append(p["page"])
        ranges: list[str] = []
        for n in hits:
            if ranges and int(ranges[-1].split("-")[-1]) == n - 1:
                ranges[-1] = f"{ranges[-1].split('-')[0]}-{n}"
            else:
                ranges.append(f"{n}-{n}")
        out.append({"n": it["n"], "ranges": ranges})
    return {"items": out}


def combined(folder: Path, pages: list[tuple[str, str]]) -> Path:
    """A combined file's pages as the seat lays them out: ("text" | "image", words) per page."""
    folder.mkdir(parents=True)
    for n, (kind, words) in enumerate(pages, start=1):
        (folder / f"page-{n:05d}.{'txt' if kind == 'text' else 'jpg'}").write_text(words)  # as the seat renders
    return folder


def item(
    asked: str, reason: str = "found", files: list[Any] | None = None, candidates: list[str] | None = None
) -> dict:
    """One item of a select answer: files as ids, or (id, pages) for a cut."""
    rows = [{"file_id": f} if isinstance(f, str) else {"file_id": f[0], "pages": f[1]} for f in files or []]
    return {
        "asked": asked,
        "reason": reason,
        "files": rows,
        "candidates": candidates or [],
        "for_another_person": False,
    }


class Ctx:
    def __init__(self, tmp: Path, ask: str, select: list[Any], **over: Any) -> None:
        self.tmp = tmp
        self.inputs_all = {"matter": "24-118", "ask": ask, "cap_left_micros": over.pop("cap", 10_000_000)}
        self.answers: list[Any] = select  # one select answer per select run, in order
        self.check_answer: Any = over.pop("check", {"findings": []})
        self.marks = over.pop("marks", {"words": [], "folders": ["Internal"]})
        self.listing = over.pop("listing", FIXTURE / "listing.json")
        self.counts: dict[str, int] = over.pop("counts", {})  # what the seat counts when asked (page_count)
        self.page_text: dict[str, Path | None] = over.pop("page_text", {})  # page_text read, by file id
        self.pages_answer: Any = over.pop("pages", find_pages)
        self.counted: list[str] = []
        self.blobs: dict[str, bytes] = {}
        self.calls: list[tuple[str, int | None]] = []
        self.briefs: dict[str, str] = {}
        self.effects: list[dict[str, Any]] = []
        self.results: dict[str, Any] = {}
        self.allowed_inputs: tuple[str, ...] = ()
        self.allowed_after: tuple[str, ...] = ()

    def inputs(self) -> dict[str, Any]:
        return {k: v for k, v in self.inputs_all.items() if k in self.allowed_inputs}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        assert query.get("matter") == "24-118", query
        if target == "page_count":
            self.counted.append(query["file"])
            return {"page_count": self.counts.get(query["file"])}
        if target == "page_text":
            folder = self.page_text.get(query["file"])
            return {"path": str(folder) if folder else None}
        if target == "listing":
            return {"path": str(self.listing)}
        if target == "firm_marks":
            return self.marks
        if target == "matter_files":
            return {"path": str(self.tmp)}
        raise KeyError(target)

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.blobs[ref["sha256"]]

    def work(
        self, key: str, brief: str, *, reads: list[Any], timeout_s: int, max_cost_micros: int | None = None
    ) -> dict:
        self.calls.append((key, max_cost_micros))
        self.briefs[key] = brief
        kept = {r["name"]: self.blobs[r["sha256"]] for r in reads if isinstance(r, dict) and "sha256" in r}
        if key.startswith("select:pages"):
            made = {"pages.json": self.pages_answer(json.loads(kept["pages.json"]), kept)}
        elif key.startswith("select"):
            runs = sum(1 for k, _ in self.calls if k in ("select", "select:again"))
            made = {"select.json": self.answers[runs - 1]}
        else:
            made = {"check.json": self.check_answer} if self.check_answer is not None else {}
        files = [self.keep(n, json.dumps(v).encode()) for n, v in made.items()]
        return {"ok": True, "files": files, "usage_micros": 1000}

    def result_of(self, step_id: str) -> Any:
        assert step_id in self.allowed_after, step_id
        return copy.deepcopy(self.results[step_id])

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self.effects.append({"key": key, "target": target, "payload": json.loads(json.dumps(payload))})

    def should_pause(self) -> bool:
        return False


def run(ctx: Ctx, rules: Rules | None = None) -> tuple[str, Any]:
    decl = declaration.load(KIND / "kind.toml")
    kind = records_job.Records(KIND, rules or real_rules())
    outcome: Any = None
    step_id = ""
    for step_id in decl.order:
        step = decl.step(step_id)
        ctx.allowed_inputs, ctx.allowed_after = step.reads, step.after
        outcome = kind.run_step(step_id, ctx)
        if not isinstance(outcome, Done):
            return step_id, outcome
        ctx.results[step_id] = json.loads(json.dumps(outcome.result))
    return step_id, outcome


def sent(ctx: Ctx) -> dict[str, Any]:
    (only,) = ctx.effects
    return only["payload"]
