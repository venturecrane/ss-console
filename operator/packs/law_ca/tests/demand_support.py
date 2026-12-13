"""A stand-in Ctx and a made-up matter's lay-out for the demand kind's tests. Every name, number and sentence
is invented (Example / Exampletown / CLM-0001)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from packs.law_ca.demand import fill
from packs.law_ca.discovery import companion

KIND_DIR = Path(__file__).resolve().parents[1] / "kinds" / "demand_letter"
NAMES = {
    "folder": "Demand Prep 12-09-26 (Operator 000001)",
    "gap_audit": "Gap Audit - 100001 - 12-09-26.docx",
    "coverage_report": "Coverage Posture Report - 100001 - 12-09-26.docx",
    "demand": "Demand.Example Client.docx",
    "attorney_notes": "Demand.Example Client - attorney notes.docx",
}
RECORD = {
    "client": "Example Client", "date_of_loss": "01/02/2026", "claim_number": None, "carrier": "Example Mutual",
    "addressee": "Example Mutual", "signer": "Example A. Lawyer", "figure": "FULL AVAILABLE POLICY LIMITS",
}  # fmt: skip
BILL = "[p.1]\nExample Imaging Center\nDate of service 01/05/2026\nAmount billed $1,200.00\nReferred to Example Spine Group.\n"
CARRIER = "[p.1]\nDear Counsel:\nRe: our insured. Claim number CLM-0001.\nWe have your letter.\n"
WALLED = "From: atty@firm.example\nTo: client@mail.example\nThe client said the pain kept her awake every single night for weeks.\n"


def lay_out(tmp: Path, **over: Any) -> Path:
    """A made-up matter's lay-out folder: a bill, a carrier letter, a scanned page and a walled email."""
    folder = tmp / "layout"
    (folder / "text").mkdir(parents=True)
    (folder / "email").mkdir()
    (folder / "scan").mkdir()
    (folder / "text" / "doc-bill.txt").write_text(BILL)
    (folder / "text" / "doc-carrier.txt").write_text(CARRIER)
    (folder / "text" / "doc-scan.txt").write_text("[p.1]\n\n[p.2]\nPage two words.\n")
    (folder / "scan" / "doc-scan.pdf").write_bytes(b"%PDF made up")
    (folder / "email" / "doc-mail.txt").write_text(WALLED)
    docs = [
        {"id": "doc-bill", "name": "Imaging bill.pdf", "folder": "/Medical/Example Imaging", "kind": "file",
         "pages": 1, "transcribe": [], "text": "text/doc-bill.txt"},
        {"id": "doc-carrier", "name": "Carrier letter.pdf", "folder": "/Correspondence", "kind": "file",
         "pages": 1, "transcribe": [], "text": "text/doc-carrier.txt"},
        {"id": "doc-scan", "name": "Scanned page.pdf", "folder": "/Correspondence", "kind": "file",
         "pages": 2, "transcribe": [1], "text": "text/doc-scan.txt", "source": "scan/doc-scan.pdf"},
    ]  # fmt: skip
    laid = {
        "version": 1, "pulled_on": "2026-12-09", "today": "December 9, 2026", "wants": ["gap_audit", "demand"],
        "stop": None, "coverage_md": None, "variant": "pre_suit", "figure_cents": None, "record": dict(RECORD),
        "signer": {"who": "Example Lawyer", "named": False, "signer": "Example A. Lawyer"}, "names": dict(NAMES),
        "domains": {"firm": ["firm.example"], "consumer": ["mail.example"]}, "client_emails": ["client@mail.example"],
        "premise": {"passed": True, "gates": [], "premise_facts": []}, "documents": docs,
        "walled": [{"id": "doc-mail", "name": "Email to client.msg", "reason": "between the firm and the client",
                    "text": "email/doc-mail.txt"}],
    }  # fmt: skip
    laid.update(over)
    (folder / "laid_out.json").write_text(json.dumps(laid))
    return folder


def transcripts(pages: dict[str, str], handwritten: tuple[str, ...] = ()) -> dict[str, Any]:
    """The page reader's answer (the chronology's transcripts.json) for ``{"<doc id>#<page>": text}``."""
    rows = []
    for key, text in pages.items():
        file, _, page = key.rpartition("#")
        rows.append(
            {"file": file, "page": int(page), "handwriting": "yes" if key in handwritten else "no", "text": text}
        )
    return {"pages": rows}


def read_by_session(pages: dict[str, str]) -> dict[str, Any]:
    """A page reader's session answer as the stand-in Ctx's ``work`` takes it."""
    return {"transcripts.json": transcripts(pages)}


def letter(*paragraphs: str) -> bytes:
    return companion.plain([(p, False) for p in paragraphs])


def good_letter() -> bytes:
    t = fill.TOKENS
    return letter(
        f"{t['addressee']}",
        f"Re: {t['client']}; Claim number {t['claim_number']}; Date of loss {t['date_of_loss']}; {t['carrier']}",
        "Example Imaging Center | 01/05/2026 | $1,200.00",
        "Total medical specials: $1,200.00",
        f"We demand {t['figure']}.",
        f"Very truly yours, {t['signer']}",
    )


def bills_read(amount: str = "$1,200.00") -> dict[str, Any]:
    file = "doc-bill Imaging bill.pdf.txt"
    return {
        "bills": [{"provider": "Example Imaging Center", "from": "01/05/2026", "amount": amount, "file": file, "page": 1}],
        "providers": [{"name": "Example Imaging Center", "file": file}, {"name": "Example Spine Group", "file": file}],
    }  # fmt: skip


class Ctx:
    """The runner's Ctx as the demand job uses it: each work run answers with the files the test scripted."""

    def __init__(self, tmp: Path, runs: dict[str, Any], *, wants: list[str] | None = None, library: int = 1) -> None:
        self.tmp, self.runs, self.library = tmp, runs, library
        self.folder = tmp / "layout"
        self.blobs: dict[str, bytes] = {}
        self.results: dict[str, Any] = {}
        self.effects: list[dict[str, Any]] = []
        self.calls: list[str] = []
        self.briefs: dict[str, str] = {}
        self.reads_of: dict[str, list[Any]] = {}
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.given = {"matter": "100001", "ask": "Please prepare the gap audit and a demand.", "wants": wants}
        (tmp / "rules.txt").write_text("1. Write plainly.\n")

    def inputs(self) -> dict[str, Any]:
        return dict(self.given)

    #: The workspace's store of read pages, ``{"<doc id>#<page>": text}`` (the read ``stored_pages``).
    store: dict[str, str] | None = None
    #: Whether the workspace makes direct model calls (the read ``model_route``); each is answered by ``answers``.
    direct = False
    #: A direct call's answer by its key: the reply's JSON, or a callable of the request.
    answers: dict[str, Any] | None = None

    def read(self, target: str, query: dict[str, Any]) -> Any:
        self.asked.append((target, dict(query)))
        if target == "demand_layout":
            return {"path": str(self.folder)}
        if target == "model_route":
            return {"direct": self.direct, "plan": self.direct, "batch": []}
        if target == "stored_pages":
            if self.store is None:
                raise KeyError("no page store here")
            return {
                "pages": {f"{f}#{p}": self.store[f"{f}#{p}"] for f, p in query["pages"] if f"{f}#{p}" in self.store}
            }
        if target == "page_image":
            pic = self.tmp / "pictures" / f"{query['file']}-{query['page']}.png"
            pic.parent.mkdir(exist_ok=True)
            pic.write_bytes(f"picture of {query['file']} page {query['page']}".encode())
            return {"path": str(pic)}
        if target == "library":
            return {"base": self.library, "examples": self.library}
        return {"path": str(self.tmp / ("rules.txt" if target == "rules" else target))}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.blobs[ref["sha256"]]

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **_: Any) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs[call_key] = brief
        self.reads_of[call_key] = reads
        made = self.runs[call_key]
        made = made(self, reads) if callable(made) else made
        files = [self.keep(n, d if isinstance(d, bytes) else json.dumps(d).encode()) for n, d in made.items()]
        return {"ok": True, "files": files, "usage_micros": 10}

    def model(self, call_key: str, request: dict[str, Any]) -> Any:
        """One direct call, answered from ``answers`` by its key (the stub model)."""
        from workrunner.ports.model import ModelReply

        self.calls.append(call_key)
        self.reads_of[call_key] = list(request["messages"][0]["content"])
        made = (self.answers or {})[call_key]
        made = made(request) if callable(made) else made
        return ModelReply(content={"json": made, "stop_reason": "end_turn"}, cost_micros=7, usage={})

    def model_batch(self, calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
        return [self.model(k, q) for k, q in calls]

    def answer(self, code: str) -> None:
        return None

    def second_note(self) -> None:
        return None

    def result_of(self, step_id: str) -> Any:
        return self.results[step_id]

    def save(self, value: Any) -> None:
        self.saved = value

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self.effects.append(payload)

    def should_pause(self) -> bool:
        return False


STEPS = ("layout", "library", "transcribe", "wall", "bills", "notes", "gap", "draft", "check", "file")


def run_all(ctx: Ctx, job: Any, until: str = "file") -> Any:
    """Each step in the kind's order, each result kept for the next, up to ``until``; the first outcome that is
    not Done is returned."""
    from workrunner.api import Done

    out: Any = None
    for step in STEPS:
        out = job.run_step(step, ctx)
        if not isinstance(out, Done):
            return out
        ctx.results[step] = out.result
        if step == until:
            break
    return out


Runs = dict[str, Any]
Maker = Callable[[Ctx, list[Any]], dict[str, Any]]
