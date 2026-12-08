"""Documents from one matter, sent to the firm member who asked: the steps of the ``matter_records`` kind.

1. ``inventory`` (code, unpaid): the envelope's one matter's own listing (file id, name, folder, size,
   page count) and the firm's internal-paper marks. Nothing is selected from any other listing.
2. ``select`` (agent): one run reads the request and the listing (and opens a file only to settle a
   doubt) and returns VALUES per requested item (selection.py). An answer code cannot hold to the request
   and the listing is asked once more with code's reason, then holds the job.
3. ``check`` (a second, separate agent): reads the same request and listing and the selection as values,
   and returns findings. A finding that doubts a chosen file, its matter, an internal paper or whose record
   it is, or a check that did not finish, holds the send for SMD's review (the payload's ``held``); it
   never changes what code chose.
4. ``send`` (code): decides every item's outcome and the reply's sentences (decide.py) and stages ONE
   send effect carrying only values. The seat fetches each file by id from the matter, confirms its
   matter and size, cuts, and sends to the envelope's requester; nothing here names a recipient.

No word an agent writes reaches the firm: an item's ``asked`` is the request's own words, held so by code,
and the reply's sentences are the seat's, written from the effect's values in the words records_contract
fixes. The only words here are code's note to the select agent on a refused answer (notes.toml).
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.law_ca.records import decide, narrow, selection
from packs.law_ca.records.rules import Rules
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

BRIEFS = Path(__file__).resolve().parent / "briefs"
BRIEF_VERSION = "v1"
SELECT_CEILING_MICROS = 4_000_000
CHECK_CEILING_MICROS = 3_000_000
RUN_TIMEOUT_S = 1800
CHECK_CODES = ("wrong_file", "missed_item", "another_matter", "internal_paper", "about_another_person", "unclassified")


def brief(name: str) -> str:
    return (BRIEFS / f"{name}_{BRIEF_VERSION}.txt").read_text(encoding="utf-8")


def words_of(kind_dir: Path) -> dict[str, str]:
    raw = tomllib.loads((kind_dir / "notes.toml").read_text(encoding="utf-8"))
    return {k: str(v) for k, v in raw["words"].items()}


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def _json_out(ctx: Ctx, reply: dict[str, Any], name: str) -> Any:
    if not reply.get("ok"):
        return None
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    try:
        return None if ref is None else json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None


def _keep(ctx: Ctx, name: str, value: Any) -> dict[str, Any]:
    data = value.encode("utf-8") if isinstance(value, str) else json.dumps(value, sort_keys=True).encode("utf-8")
    kept = dict(ctx.keep(name, data))
    return {"name": name, "sha256": kept["sha256"], "size": kept["size"]}


class Records:
    """The kind's steps, its words, and the rules it holds a selection to (rules.py)."""

    def __init__(self, kind_dir: Path, rules: Rules) -> None:
        self.words = words_of(kind_dir)
        self.rules = rules
        self.steps: dict[str, Callable[[Ctx], Outcome]] = {
            "inventory": self.inventory,
            "select": self.select,
            "check": self.check,
            "send": self.send,
        }

    def run_step(self, step_id: str, ctx: Ctx) -> Outcome:
        if ctx.should_pause():
            return Retry()
        return self.steps[step_id](ctx)

    def check_step(self, step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
        """The runner checks nothing an agent read: code's own checks and the separate check run are the check."""
        return CheckVerdict(ok=True)

    def inventory(self, ctx: Ctx) -> Outcome:
        try:
            raw = json.loads(Path(str(ctx.read("listing", _matter(ctx))["path"])).read_text(encoding="utf-8"))
            files = selection.listing(raw)
        except (OSError, ValueError) as exc:  # selection.Refused is a ValueError
            return NeedHelp("listing_unreadable", tried=str(exc)[:300])
        marks = ctx.read("firm_marks", _matter(ctx))
        marks = (
            {k: [str(x) for x in marks.get(k) or []] for k in ("words", "folders")} if isinstance(marks, dict) else {}
        )
        shown = [{k: f[k] for k in ("file_id", "name", "folder", "size", "page_count")} for f in files.values()]
        refs = {
            "listing": _keep(ctx, "listing.json", {"files": shown}),
            "request": _keep(ctx, "request.txt", ctx.inputs()["ask"]),
        }
        return Done({"files": files, "marks": marks, "refs": refs})

    def _reads(self, listed: dict[str, Any]) -> list[Any]:
        return [listed["refs"]["listing"], listed["refs"]["request"]]

    def select(self, ctx: Ctx) -> Outcome:
        listed = ctx.result_of("inventory")
        reads = [*self._reads(listed), {"source": "matter_files", "query": _matter(ctx), "as": "files"}]
        why, spent = "", 0
        counter = _Counter(ctx)
        for key in ("select", "select:again"):
            text = brief("select") + (self.words["select_refused"].format(why=why) if why else "")
            reply = ctx.work(key, text, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=SELECT_CEILING_MICROS)
            spent += int(reply.get("usage_micros") or 0)
            if not reply.get("ok"):
                return NeedHelp("work_failed", tried=f"select: {reply.get('error_code') or 'failed'}")
            try:
                files = dict(listed["files"])
                items = selection.parse(
                    _json_out(ctx, reply, "select.json"), ctx.inputs()["ask"], files, self.rules, counter
                )
            except selection.Refused as exc:
                why = str(exc)
                continue
            try:
                room = int(ctx.inputs()["cap_left_micros"]) - spent - CHECK_CEILING_MICROS
                items, paid, read_counts = narrow.resolve(ctx, items, brief("select_pages"), room)
            except narrow.Unusable as exc:
                return NeedHelp("selection_unusable", tried=f"pages: {exc}"[:300])
            counts = {fid: f["page_count"] for fid, f in files.items() if f != listed["files"][fid]}
            counts |= read_counts  # a narrowed file's count is its own pages, whatever the listing said
            return Done({"items": items, "counts": counts, "usage_micros": spent + paid})
        return NeedHelp("selection_unusable", tried=why[:300])

    def check(self, ctx: Ctx) -> Outcome:
        listed, chosen = ctx.result_of("inventory"), ctx.result_of("select")
        reads = [*self._reads(listed), _keep(ctx, "selection.json", {"items": chosen["items"]})]
        for key in ("check", "check:again"):  # a run that leaves no check.json is run once more
            reply = ctx.work(
                key, brief("check"), reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=CHECK_CEILING_MICROS
            )
            got = _json_out(ctx, reply, "check.json")
            if isinstance(got, dict) and isinstance(got.get("findings"), list):
                return Done({"findings": _findings(got["findings"], len(chosen["items"]))})
        return Done({"findings": [{"n": None, "code": "could_not_read"}]})

    def send(self, ctx: Ctx) -> Outcome:
        listed, chosen = ctx.result_of("inventory"), ctx.result_of("select")
        matter = str(ctx.inputs()["matter"])
        files = {
            fid: {**f, "page_count": chosen["counts"].get(fid, f["page_count"])} for fid, f in listed["files"].items()
        }
        decided = decide.outcomes(chosen["items"], files, listed["marks"], self.rules)
        payload = decide.payload(matter, decided, files, self.rules)
        # What holds the send for SMD's review on the seat: it can only add a hold, never lift one.
        payload["held"] = decide.held(chosen["items"], files, ctx.result_of("check")["findings"], self.rules)
        ctx.effect("send_records:0", matter, payload)
        return Done({"outcomes": [i["outcome"] for i in payload["items"]], "attached": len(payload["attach"])})


class _Counter:
    """A file's page count from the Doorway's ``page_count`` read (the seat pulls that one file), once a file."""

    def __init__(self, ctx: Ctx) -> None:
        self.ctx, self.held = ctx, {}

    def __call__(self, file_id: str) -> int | None:
        if file_id not in self.held:
            try:
                got = self.ctx.read("page_count", {**_matter(self.ctx), "file": file_id})
            except KeyError:
                got = {}
            count = got.get("page_count") if isinstance(got, dict) else None
            self.held[file_id] = count if type(count) is int and count > 0 else None
        return self.held[file_id]


def _findings(raw: list[Any], count: int) -> list[dict[str, Any]]:
    out = []
    for f in raw:
        if isinstance(f, dict):
            n = f.get("n") if type(f.get("n")) is int and 1 <= f["n"] <= count else None
            out.append({"n": n, "code": f.get("code") if f.get("code") in CHECK_CODES else "unclassified"})
    return out
