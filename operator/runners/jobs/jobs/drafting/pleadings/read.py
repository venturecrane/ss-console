"""The paid read of a matter's pleadings, over its pulled, wall-passed files only.

**The privilege wall comes first** (the critic's point 6, 2026-12-03). The
litigation lane's ``MatterContext`` hands a read every file on the matter and
fetches any it names from the seat. This read never does: :func:`context`
builds it from the drafting pull's corpus AFTER the wall (``extracted.jsonl``
once ``wall-transcribed`` has run: walled ``.msg`` mail never enters it, and a
printed email the wall holds is moved out of it), with no seat, so a document
outside that list cannot be opened, searched or seen as a page. A counsel name
or a date that appears only in a walled email is not in the read's reach, and
so can never reach the chart.

The loop is the litigation lane's (``litigation/tools.run_loop``): bounded,
metered through the job's doorway, and a read that records no result inside
its cap raises ``ReadIncomplete`` (the job fails to SMD; never a partial
chart). Every value comes back with its document number and page; code keeps
it only if the page carries it (``check.py``). The one second pass is code's:
:func:`stamp_reader` reads a filed stamp off a page image, independently, for
a date the first read took from the image alone.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ...filing import full_name
from ...litigation import tools as lit_tools
from ...litigation.extract import render_png
from ...litigation.tools import MatterContext, ReadIncomplete

STAGE = "pleadings-read"
STAMP_STAGE = "pleadings-stamp"
RESULT_FILE = "pleadings-read.json"
MAX_ITERATIONS = 60
CHUNK_CHARS = 40_000
#: A name that is likely a court paper, listed first in the read's opening message.
COURT_PAPER = re.compile(
    r"(?i)complaint|cross|amend|answer|summons|proof\s+of\s+service|\bpos\b|appearance|substitut|association|"
    r"notice|pleading|doe|roe"
)
PAPERS = ("pleading", "answer", "notice_of_appearance", "substitution", "proof_of_service", "other")

_CITE = {"doc": {"type": "integer"}, "page": {"type": "integer"}}
_NAME = {"type": "object", "properties": {"name": {"type": "string"}, **_CITE}, "required": ["name", "doc", "page"]}
RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "pleadings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    **_CITE,
                    "filed": {
                        "type": "object",
                        "properties": {
                            "date": {"type": ["string", "null"]},
                            "from_image": {"type": "boolean"},
                            **_CITE,
                        },
                    },
                    "filed_by": {"type": "array", "items": _NAME},
                    "against": {"type": "array", "items": _NAME},
                    "causes": {"type": "array", "items": {"type": "string"}},
                    "doe": {
                        "type": "object",
                        "properties": {
                            "fictitious_name": {"type": "string"},
                            "true_name": {"type": "string"},
                            **_CITE,
                        },
                    },
                },
                "required": ["title", "doc", "page"],
            },
        },
        "counsel": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "party": {"type": "string"},
                    "firm": {"type": ["string", "null"]},
                    "attorney": {"type": ["string", "null"]},
                    "paper": {"type": "string", "enum": list(PAPERS)},
                    "date": {"type": ["string", "null"]},
                    **_CITE,
                },
                "required": ["party", "paper", "doc", "page"],
            },
        },
    },
    "required": ["pleadings", "counsel"],
}
FINAL_TOOL = {
    "name": "record_pleadings",
    "description": "Record every pleading and every counsel paper found, each value with its doc and page.",
    "input_schema": RESULT_SCHEMA,
}
SYSTEM = """You read one lawsuit's court papers to list its pleadings and who represents each party.

PLEADINGS: every complaint, cross-complaint, amended complaint or cross-complaint, and every amendment to a
complaint that names a true name for a Doe (or Roe) defendant. Not answers, motions, summonses or proofs of service.
For each: its title exactly as captioned, the doc and page the title is on; the filed date from the clerk's stamp
or the conformed copy (doc and page; from_image true only when you read it off the page image with view_page);
who filed it and whom it is against, each name exactly as the caption writes it, with its doc and page; its causes
of action as its own headings name them; for a Doe amendment, the fictitious name and the true name, as written.

COUNSEL: for each party, every paper that names its attorneys: the pleading's attorney block, an answer, a notice of
appearance, a substitution of attorney, a proof of service's service list. The party's name, the firm, the attorney,
the kind of paper, the date written on the paper, and its doc and page.

Every page of a document's text starts with a [p.N] marker: cite that N. Write dates as YYYY-MM-DD. Copy names and
titles exactly; never correct, expand or guess one. A value you cannot find, leave out. Open each candidate paper
with fetch_doc; do not report a paper you did not open."""


@dataclass
class PulledContext(MatterContext):
    """A ``MatterContext`` over the job's pulled, wall-passed rows only: no
    seat, no fetch, no file outside them."""

    def text(self, n: int) -> str:
        f = self.refs[n]
        p = f.get("text_path")
        if f.get("unextractable") or not p or not Path(p).is_file():
            why = str(f.get("unextractable") or "no text").split(":")[0]
            return f"This file could not be read ({why}); do not treat it as absent."
        return Path(p).read_text(encoding="utf-8", errors="replace")

    def opened(self) -> dict[int, str]:
        return {n: self.text(n) for n in self.refs}

    def view_page(self, args: dict[str, Any]) -> list[dict[str, Any]] | str:
        try:
            n, page = int(args.get("doc") or 0), int(args.get("page") or 0)
            f = self.refs[n]
        except (TypeError, ValueError, KeyError):
            return "unknown doc or page"
        src = f.get("source_path") or f.get("path")
        if not src or Path(str(src)).suffix.lower() != ".pdf" or not Path(str(src)).is_file():
            return "only a PDF page can be viewed as an image"
        try:
            png = render_png(Path(str(src)), page)
        except Exception:  # noqa: BLE001 - an unrenderable page is said, never guessed at
            return "that page could not be rendered"
        import base64

        b64 = base64.standard_b64encode(png).decode()
        return [
            {"type": "text", "text": f"{self.line(n)} page {page}"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
        ]


def wall_passed(data: Path) -> list[dict[str, Any]]:
    """The job's corpus after the privilege wall: ``extracted.jsonl`` as the
    wall left it, with the listing's dates joined on by file id."""
    listed = {str(r.get("id")): r for r in _json(data / "manifest.json", [])}
    rows = []
    for line in (data / "extracted.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        meta = listed.get(str(r.get("id"))) or {}
        rows.append({**{k: meta[k] for k in ("modified", "created") if k in meta}, **r})
    walled = {str(w.get("id")) for w in _json(data / "walled.json", [])}
    return [r for r in rows if str(r.get("id")) not in walled]


def _json(p: Path, default: Any) -> Any:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def context(run: Any) -> PulledContext:
    """The read's files: the pulled, wall-passed rows of this job only."""
    return PulledContext(run.job.matter_id, wall_passed(run.data), run.data, CHUNK_CHARS, seat=None, log=run.log)


def _opening(ctx: MatterContext) -> str:
    likely = [n for n, f in ctx.refs.items() if COURT_PAPER.search(full_name(f))]
    lines = [ctx.line(n) for n in likely] or ["(no file name looks like a court paper; list the files)"]
    return (
        f"The matter has {len(ctx.refs)} readable files. Files whose names look like court papers:\n"
        + "\n".join(lines)
        + "\nUse list_files for the rest. Record the result with record_pleadings."
    )


def texts(ctx: MatterContext) -> dict[int, str]:
    """Every readable document's text by its doc number: what code checks cites against."""
    return {n: ctx.text(n) for n in ctx.refs}


def read(run: Any, ctx: MatterContext, loop: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """The read's result, saved; a resume returns the saved one and pays nothing."""
    p = run.data / RESULT_FILE
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    got = (loop or lit_tools.run_loop)(
        run.doorway,
        STAGE,
        model=run.firm.model("digest"),
        system=SYSTEM,
        user=_opening(ctx),
        ctx=ctx,
        final_tool=FINAL_TOOL,
        max_iterations=MAX_ITERATIONS,
    )
    if not isinstance(got.get("pleadings"), list):
        raise ReadIncomplete(f"{STAGE}: the result has no pleadings list")
    run._atomic(RESULT_FILE, json.dumps(got, indent=1))
    return got


STAMP_SYSTEM = (
    "You see one page of a court paper. Read the date of the clerk's FILED stamp on it, and nothing else. "
    'Reply with JSON only: {"date": "YYYY-MM-DD"} or {"date": null} when the page carries no readable filed stamp.'
)


def stamp_reader(run: Any, ctx: PulledContext) -> Callable[[int, int], str | None]:
    """A second, independent read of one page image's filed date (``check.StampRead``)."""

    def one(doc: int, page: int) -> str | None:
        shown = ctx.view_page({"doc": doc, "page": page})
        if isinstance(shown, str):
            return None
        r = run.doorway.call(
            STAMP_STAGE,
            model=run.firm.model("transcription"),
            system=STAMP_SYSTEM,
            messages=[{"role": "user", "content": shown}],
            max_tokens=200,
            custom_id=f"{STAMP_STAGE}-{doc}-{page}",
        )
        got = lit_tools._json_answer(r.message)
        return str(got["date"]) if isinstance(got, dict) and isinstance(got.get("date"), str) else None

    return one


__all__ = [
    "FINAL_TOOL",
    "MAX_ITERATIONS",
    "RESULT_FILE",
    "RESULT_SCHEMA",
    "PulledContext",
    "ReadIncomplete",
    "context",
    "read",
    "stamp_reader",
    "texts",
    "wall_passed",
]
