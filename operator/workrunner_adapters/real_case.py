"""Real papers into the neutral case shape the case-folder Doorway reads, a key template, and an image check.

    python -m workrunner_adapters.real_case build --src <dir> --out <case folder> --matter <number>
        --ask "<words>" --client "<name>" [--party "<role>=<name>" ...]
    python -m workrunner_adapters.real_case key-template --case <case folder>
    python -m workrunner_adapters.real_case check-image --work <dir> [--model-cmd "<command>"]

Every command prints JSON lines of codes and counts only: a matter's words never
reach the output. It runs in the client's workspace, where the papers are;
pymupdf (and python-docx, for a Word file) are imported inside the commands
that need them, so this module imports with the standard library alone.

BUILD. Each PDF or DOCX under ``--src`` (any depth, sorted by path), and each
PDF or DOCX attached to a saved email there (``.eml`` read with the standard
library; ``.msg`` with extract-msg, imported inside the command: without it
every .msg is counted in ``msg_skipped`` and the summary says so), becomes
``files/<id>/`` with ``meta.json`` (name, folder as found under --src or, for
an attachment, the email it came in, date of the file or of the email, page
count), the paper itself as ``source.pdf`` (so any page can be rendered as an
image when the reader asks: a form's checked boxes show only on the image) and
one file per page:

- ``pages/<n>.txt``: a page WITH a text layer, its text in reading order
  (pymupdf ``get_text("text", sort=True)``). The pleading line numbers come out
  at line starts or as a block of their own; the pack's margin rule strips both.
- ``pages/<n>.scan``: an empty marker for a page with NO usable text layer, so
  code can never treat it as text.

Every other file is skipped and counted by type (``skipped_by_type``).

The text-layer rule is the reading's own (packs/law_ca/discovery/pages.py,
``usable_text_layer``): at least 200 letters, and a page 60% or more covered by
an image needs 600, so a scanned paper with an e-filing stamp or a header over
it is a scan. The reading applies the same rule to every page it is given, so a
page this command keeps as text is a page the agent is shown as text.

A DOCX has no pages; its paragraphs and table cells become one page, with a
closing footer line added so the margin rule never takes its last real line.
Anything else is skipped and counted.

KEY TEMPLATE. ``key.todo.json`` lists what a reader must fill from the served
papers alone, never from a rehearsal's output, to make ``key.json``.

CHECK IMAGE. One trivial check, run once in the workspace before a rehearsal:
a page image holding a made-up code is shown to the model the way a scan is,
and the model must finish with the code. It proves the command sees images and
answers in the one-object shape.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import secrets
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# The one rule for a usable text layer, shared with what the reading shows the agent (pages.py).
from packs.law_ca.discovery.pages import usable_text_layer

RENDER_DPI = 150
DOCX_FOOTER = "END OF WORD DOCUMENT TEXT - 1"
ROLES = ("plaintiff", "defendant", "other")
FIRST_WORDS = 8


def _image_cover(page: Any) -> float:
    area = abs(page.rect)
    if not area:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        box = page.rect & info["bbox"]
        covered += abs(box) if not box.is_empty else 0.0
    return min(covered / area, 1.0)


def extract_pdf(source: Path, pages_dir: Path) -> tuple[int, int]:
    """One file per page beside the kept source PDF; returns (pages with text, pages with none)."""
    import pymupdf  # pyright: ignore[reportMissingImports] - here, not at the top: CI collects this module without it

    texts = scans = 0
    with pymupdf.open(source) as doc:
        for number, page in enumerate(doc, start=1):
            text = page.get_text("text", sort=True)
            if usable_text_layer(text, _image_cover(page)):
                (pages_dir / f"{number}.txt").write_text(text, encoding="utf-8")
                texts += 1
            else:
                # A marker only: the case-folder Doorway renders the page from source.pdf when it is asked.
                (pages_dir / f"{number}.scan").write_bytes(b"")
                scans += 1
    return texts, scans


def extract_docx(source: Path, pages_dir: Path) -> tuple[int, int]:
    import docx  # pyright: ignore[reportMissingImports] - python-docx, here for the same reason as pymupdf

    document = docx.Document(str(source))
    lines = [p.text for p in document.paragraphs]
    lines += [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    text = "\n".join(line for line in lines if line.strip())
    (pages_dir / "1.txt").write_text(f"{text}\n{DOCX_FOOTER}\n", encoding="utf-8")
    return 1, 0


EXTRACTORS = {".pdf": extract_pdf, ".docx": extract_docx}
EMAILS = (".eml", ".msg")


@dataclass
class Paper:
    """One paper to become a file of the case: a file under --src, or an attachment of a saved email."""

    name: str
    folder: str
    date: str
    data: bytes

    @property
    def suffix(self) -> str:
        return Path(self.name).suffix.lower()


@dataclass
class Found:
    papers: list[Paper] = field(default_factory=list)
    skipped_by_type: dict[str, int] = field(default_factory=dict)
    msg_skipped: int = 0
    attachments: int = 0

    def skip(self, kind: str) -> None:
        self.skipped_by_type[kind] = self.skipped_by_type.get(kind, 0) + 1

    def attach(self, name: str, data: Any, folder: str, date: str) -> None:
        """An email attachment: a PDF or DOCX becomes a paper; anything else is counted by its type."""
        kind = Path(name or "").suffix.lower() or "(none)"
        if kind in EXTRACTORS and isinstance(data, bytes):
            self.papers.append(Paper(name, folder, date, data))
            self.attachments += 1
        else:
            self.skip(f"attachment {kind}")


def _file_date(path: Path) -> str:
    return dt.date.fromtimestamp(path.stat().st_mtime).isoformat()


def _from_eml(path: Path, folder: str, found: Found) -> None:
    import email
    import email.policy
    import email.utils

    message = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    try:
        date = email.utils.parsedate_to_datetime(str(message["Date"])).date().isoformat()
    except (TypeError, ValueError):
        date = _file_date(path)
    for part in message.walk():
        name = part.get_filename()
        if name:
            found.attach(name, part.get_payload(decode=True), folder, date)


def _from_msg(path: Path, folder: str, found: Found) -> None:
    try:
        import extract_msg  # pyright: ignore[reportMissingImports] - here: CI imports this module without it
    except ImportError:
        found.msg_skipped += 1
        return
    message = extract_msg.openMsg(str(path))
    try:
        when = getattr(message, "date", None)
        date = when.date().isoformat() if isinstance(when, dt.datetime) else _file_date(path)
        for att in message.attachments:
            name = getattr(att, "longFilename", None) or getattr(att, "shortFilename", None) or ""
            found.attach(str(name), getattr(att, "data", None), folder, date)
    finally:
        message.close()


def gather(src: Path) -> Found:
    """Every paper under --src, emails opened for their attachments; what is left out, counted by type."""
    found = Found()
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = str(path.parent.relative_to(src)) if path.parent != src else ""
        kind = path.suffix.lower()
        if kind in EXTRACTORS:
            found.papers.append(Paper(path.name, rel, _file_date(path), path.read_bytes()))
        elif kind in EMAILS:
            # An attachment's folder is the email it came in, so a person can find the paper again.
            in_email = f"{rel}/{path.name}" if rel else path.name
            try:
                (_from_eml if kind == ".eml" else _from_msg)(path, in_email, found)
            except Exception:  # noqa: BLE001 - one unreadable email is counted; the rest of the matter still builds
                found.skip(f"unreadable {kind}")
        else:
            found.skip(kind or "(none)")
    return found


def _parties(client: str, parties: list[str]) -> list[dict[str, Any]]:
    out = []
    for given in parties:
        role, sep, name = given.partition("=")
        if not sep or role not in ROLES or not name.strip():
            raise SystemExit(f"--party takes <role>=<name> with role one of {', '.join(ROLES)}")
        out.append({"name": name.strip(), "role": role, "client": _same(name, client)})
    if not any(p["client"] for p in out):
        out.append({"name": client, "role": "other", "client": True})
    return out


def _same(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def _write_paper(paper: Paper, folder: Path) -> tuple[int, int] | None:
    """The paper's pages beside its kept source; None when it cannot be read."""
    (folder / "pages").mkdir(parents=True)
    source = folder / f"source{paper.suffix}"
    source.write_bytes(paper.data)
    try:
        return EXTRACTORS[paper.suffix](source, folder / "pages")
    except Exception:  # noqa: BLE001 - one broken or locked file is counted; the rest of the matter still builds
        return None


def build(src: Path, out: Path, *, matter: str, ask: str, client: str, parties: list[str]) -> dict[str, Any]:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; a case is built into a new folder")
    out.mkdir(parents=True, exist_ok=True)  # a matter with no paper still gets its case.json
    found = gather(src)
    width = max(2, len(str(len(found.papers))))
    counts = {"files": 0, "pages": 0, "text_pages": 0, "scan_pages": 0, "unreadable": 0}
    for i, paper in enumerate(found.papers, start=1):
        folder = out / "files" / f"f{i:0{width}d}"
        pages = _write_paper(paper, folder)
        texts, scans = pages if pages is not None else (0, 0)
        counts["unreadable"] += pages is None
        meta = {"name": paper.name, "folder": paper.folder, "date": paper.date, "pages": texts + scans}
        (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        counts["files"] += 1
        counts["pages"] += texts + scans
        counts["text_pages"] += texts
        counts["scan_pages"] += scans
    case = {"matter": matter, "ask": ask, "our_client": client, "parties": _parties(client, parties)}
    (out / "case.json").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
    return {
        "built": out.name,
        **counts,
        "attachments": found.attachments,
        "skipped": sum(found.skipped_by_type.values()),
        "skipped_by_type": dict(sorted(found.skipped_by_type.items())),
        "msg_skipped": found.msg_skipped,
    }


# -- the key template ------------------------------------------------------------------------------

KEY_INSTRUCTIONS = [
    "Write key.json beside this file from the served papers in files/ alone. Do not read any rehearsal output.",
    "candidates: one entry per discovery paper on the matter, the other side's and our client's, and responses.",
    "owed: true when served on our client by another party, not itself a response, and no response is on the matter.",
    "not_owed_because: propounded_by_our_client, already_answered or is_a_response when owed is false; else null.",
    "set_type: special_interrogatories, form_interrogatories, requests_for_production, requests_for_admission, "
    "or null for a paper on no list (then owed is null).",
    "owed_sets: one per owed set. Each request: its number as served (never renumbered), the page its text begins "
    "on, read_from_scan true when that page is pages/<n>.png, and first_words: the first eight words of its text "
    "after its heading, line numbers left out. For a form set: the checked item numbers ('2.1'), first_words null.",
    "caption: copied from a court filing (not a discovery paper): file, page, court lines, case_number, "
    "plaintiffs, defendants, exactly as printed.",
    "caption_differences: each record party (record_parties below, plaintiff or defendant) whose name matches no "
    "caption name of its role, ignoring letter case and spacing only: {role, record, court}.",
    "outcome: {kind: read} for one owed set (or an ask naming one); {kind: question, code: which_set} for more "
    "than one and an ask naming none; {kind: question, code: served_missing} for none; {kind: help, code: "
    "party_unmatched | set_type_unknown | numbering_irregular} when a person must decide.",
]


def _file_listing(case: Path) -> list[dict[str, Any]]:
    out = []
    for d in sorted((case / "files").iterdir()):
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        scans = sorted(int(p.name.split(".")[0]) for p in (d / "pages").iterdir() if p.suffix in (".scan", ".png"))
        out.append(
            {"id": d.name, "name": meta["name"], "folder": meta["folder"], "pages": meta["pages"], "scan_pages": scans}
        )
    return out


def key_template(case: Path) -> dict[str, Any]:
    info = json.loads((case / "case.json").read_text(encoding="utf-8"))
    template = {
        "instructions": KEY_INSTRUCTIONS,
        "ask": info["ask"],
        "our_client": info["our_client"],
        "record_parties": info["parties"],
        "files": _file_listing(case),
        "outcome": {"kind": "TODO", "code": None},
        "candidates": [
            {
                "file": "TODO",
                "propounded_by": "TODO",
                "propounded_to": "TODO",
                "set_type": "TODO",
                "set_number": 0,
                "date_served": "TODO",
                "response_on_matter": False,
                "owed": None,
                "not_owed_because": None,
            }
        ],
        "owed_sets": [
            {
                "file": "TODO",
                "set_type": "TODO",
                "set_number": 0,
                "request_count": 0,
                "requests": [{"number": 1, "page": 1, "first_words": "TODO", "read_from_scan": False}],
            }
        ],
        "caption": {"file": "TODO", "page": 1, "court": [], "case_number": "TODO", "plaintiffs": [], "defendants": []},
        "caption_differences": [],
    }
    (case / "key.todo.json").write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
    return {"key_template": case.name, "files": len(template["files"])}


# -- the image check -------------------------------------------------------------------------------


def _code_image(code: str) -> bytes:
    import pymupdf  # pyright: ignore[reportMissingImports] - here, not at the top: CI collects this module without it

    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 200), code, fontsize=48)
    data = page.get_pixmap(dpi=RENDER_DPI, colorspace=pymupdf.csGRAY).tobytes("png")
    doc.close()
    return data


def check_image(model: Any, image: bytes, code: str) -> dict[str, Any]:
    """Show ``image`` as a scan's page is shown and ask for the code on it; ok only for that exact code."""
    ref = {"name": "check-page.png", "sha256": hashlib.sha256(image).hexdigest(), "size": len(image)}
    request = {
        "brief": "The page image below shows one code of capital letters and digits. Finish with that code as a string.",
        "tools": [
            {"name": "page_image", "description": "Show a page as an image.", "input_schema": {"type": "object"}}
        ],
        "messages": [
            {"role": "assistant", "tool_call": {"id": "t1", "name": "page_image", "input": {}}},
            {"role": "tool", "tool_call_id": "t1", "result": {"ref": ref}},
        ],
    }
    try:
        reply = model.call("0:1:check", request)
    except Exception:  # noqa: BLE001 - any failure of the command is the check failing, reported by its code
        return {"check": "image_read", "ok": False, "code": getattr(model, "unusable", "") or "command_failed"}
    finish = reply.content.get("finish") if isinstance(reply.content, dict) else None
    ok = isinstance(finish, str) and "".join(finish.split()) == code
    return {"check": "image_read", "ok": ok, "code": "" if ok else "wrong_answer", "usage": reply.usage}


def _run_check_image(args: argparse.Namespace) -> dict[str, Any]:
    from workrunner_adapters.model_cli import CliModel

    code = "".join(secrets.choice(string.ascii_uppercase) for _ in range(4)) + str(secrets.randbelow(9000) + 1000)
    image = _code_image(code)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    (work / "check-page.png").write_bytes(image)  # kept so a person can look at what was shown
    model = CliModel(command=args.model_cmd, kept=lambda idem_key, ref: image)
    return check_image(model, image, code)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.real_case")
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="real papers into a case folder")
    b.add_argument("--src", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--matter", required=True)
    b.add_argument("--ask", required=True)
    b.add_argument("--client", required=True, help="our client's name as the practice system records it")
    b.add_argument("--party", action="append", default=[], help="<role>=<name>, role plaintiff, defendant or other")
    k = sub.add_parser("key-template", help="write key.todo.json in a case folder")
    k.add_argument("--case", required=True)
    c = sub.add_parser("check-image", help="check the model command can read a page image")
    c.add_argument("--work", required=True, help="a folder for the check's page image")
    c.add_argument("--model-cmd", default=None)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    if args.command == "build":
        line = build(
            Path(args.src), Path(args.out), matter=args.matter, ask=args.ask, client=args.client, parties=args.party
        )
    elif args.command == "key-template":
        line = key_template(Path(args.case))
    else:
        line = _run_check_image(args)
    print(json.dumps(line, sort_keys=True))
    if line.get("msg_skipped"):
        # Loud, not a quiet count: served papers often arrive only as attachments to saved emails.
        print(f"msg_skipped: {line['msg_skipped']} .msg emails were not opened: install extract-msg", file=sys.stderr)
    return 0 if line.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
