"""What the Lead runs while it works on a request:

    python -m control.workspace.tools <verb> <request> [...]

The work is done by the functions the workspace already has (workrunner_adapters); this module gives them the control's
own folder. They were written for ``~/workrunner/<row>``, and here is every place that shows:

- the row they are given is made of the pass, never asked of the seat: the pass is what the tick keeps in step with it;
- what is kept once for the whole workspace beside the rows (the page readings, the read matters, the Library's keeper)
  is reached by a link beside the control's folders, so there is one of each, and one way to purge them;
- the paid reading asks before each call whether the row is still the workspace's; it is answered from the pass;
- the older exhibit code opens every exhibit with a cover of its own making. That page is taken off and the firm's own
  cover, from the request's Library, put in its place; where the Library has none, there is none.

A verb runs only while the request is the Lead's. It prints paths, ids, counts and codes, and last
``<VERB> <request> <how it ended>``. ``prepare`` spends the firm's money, on a figure of its own.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import os
import re
import shutil
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from control.items import code_look
from control.reasoners import refuse_in_rehearsal
from control.workspace import home as hm
from control.workspace import lead as ld
from control.workspace import limits, runs
from workrunner_adapters.seat_home import write_whole

if TYPE_CHECKING:
    from control.workspace.home import Pass

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]

MATTER = "case-files"
#: Kept once for the whole workspace. The last is linked only where the workspace has one.
SHARED, KEEPER = ("page-store", "prepared-cache"), "library-keeper"
#: The verb the paid reading runs under, as a program of its own; never the Lead's to run.
IN_ITS_OWN_TIME = "prepare-run"
NOT_THE_LEADS = "not_the_leads_now"
USAGE = "usage"


@dataclass(frozen=True)
class Desk:
    """What the verbs work with. None of it has a value of its own."""

    root: Path  # passes/ and homes/
    seat: SeatCall  # the seat's reads (seat_calls ``RealSeat``)
    prepare_usd: float  # the most the paid reading may spend on one request
    client: Any = None  # the paid reading's; None: the workspace's own


@dataclass(frozen=True)
class Asked:
    desk: Desk
    p: Pass
    rest: list[str]
    more: dict[str, Any]

    @property
    def home(self) -> Path:
        return self.p.home

    @property
    def row(self) -> dict[str, Any]:
        """The request as the older functions know a row."""
        matter = str(self.p.get("matter_id") or "")
        return {"id": self.p.request_id, "matter_id": matter, "delivered": bool(self.p.get("delivered"))}


def _link(root: Path) -> None:
    homes, whole = root / "homes", root.parent
    homes.mkdir(parents=True, exist_ok=True)
    for name in (*SHARED, KEEPER):
        if name in SHARED:
            (whole / name).mkdir(parents=True, exist_ok=True)
        if (whole / name).is_dir() and not (homes / name).exists():
            with contextlib.suppress(FileExistsError):
                (homes / name).symlink_to(whole / name, target_is_directory=True)


# -- the Library -----------------------------------------------------------------------------------------------


@contextlib.contextmanager
def _shelf_kept(home: Path) -> Iterator[Callable[[], None]]:
    """The older call empties a kind's shelf before it asks for it again. Unless the caller says it went well, the
    shelf is put back as it was."""
    shelf, was = home / "library", home / "library.was"
    shutil.rmtree(was, ignore_errors=True)
    if shelf.is_dir():
        shutil.copytree(shelf, was)
    done: list[bool] = []
    try:
        yield lambda: done.append(True)
    finally:
        if not done:
            shutil.rmtree(shelf, ignore_errors=True)
            if was.is_dir():
                was.rename(shelf)
        shutil.rmtree(was, ignore_errors=True)


def library(a: Asked) -> str:
    """A kind's papers, with those of others that hold it where whoever signs has none; with no kind, what is laid."""
    from workrunner_adapters import row_library

    if not a.rest:
        laid = sorted((a.home / "library").rglob("*.docx"))
        for path in laid:
            print(path)
        return str(len(laid))
    with _shelf_kept(a.home) as well:
        end = row_library.library(a.desk.seat, a.home, a.row, a.rest, _signer(a))
        if end[:1].isdigit():
            well()
    return end


def _signer(a: Asked) -> str:
    return str(a.more.get("signer") or a.p.get("signer_name") or "")


def examples(verb: str, a: Asked) -> str:
    from workrunner_adapters import row_examples

    with _shelf_kept(a.home) as well:
        end = row_examples.run(verb, a.desk.seat, a.home, a.row, a.rest, {**a.more, "signer": _signer(a)})
        well()  # a refused paper leaves the shelf as it was, and the papers found stay to choose from
    return end


def rules(a: Asked) -> str:
    """The recorded rules of one kind, or of exhibits, and where the numbered lines are."""
    from workrunner_adapters import row_library

    if len(a.rest) != 1 or not re.fullmatch(r"[\w.-]+", a.rest[0]) or a.rest[0].startswith("."):
        return USAGE
    print(a.home / "inputs" / "profile.json")
    dest = a.home / "library" / a.rest[0] / "rules.txt"
    if a.rest[0] == "exhibits":
        said = row_library.exhibit_rules(a.desk.seat, a.home, a.row)
        if said is None:
            return "rules_unread"
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        who = str(a.p.get("signer") or "")
        whose = {"key": who, "name": str(a.p.get("signer_name") or "")} if who else None
        got = a.desk.seat("rules", {"kind": a.rest[0], "dest": str(dest), "whose": whose, "every": True})
        if not got.get("ok") or got.get("unread"):
            return f"rules_{got.get('error') or 'unread'}"
    if dest.is_file():
        print(dest)
    return "ok"


# -- the matter ------------------------------------------------------------------------------------------------


def cases(a: Asked) -> str:
    from workrunner_adapters import row_tools

    return row_tools.cases(a.desk.seat, a.home, a.rest)


def fetch(a: Asked) -> str:
    from workrunner_adapters import row_tools

    return row_tools.fetch(a.desk.seat, a.home, a.row, a.rest) if a.rest else USAGE


def read(a: Asked) -> str:
    """The pages saved before, then the paid reading of those that were not, within what is left for it."""
    from workrunner_adapters import row_tools
    from workrunner_adapters.prepare_ondemand import parse_pages

    if len(a.rest) != 2 or not (pages := parse_pages(a.rest[1])):
        return USAGE
    refuse_in_rehearsal()
    _money(a)
    return row_tools.read(a.desk.seat, a.home, a.rest[0], pages)


def save(a: Asked) -> str:
    from workrunner_adapters import row_tools

    return row_tools.save(a.home, a.rest[0], a.rest[1], Path(a.rest[2])) if len(a.rest) == 3 else USAGE


# -- the paid reading of the whole matter ----------------------------------------------------------------------


def _money(a: Asked) -> None:
    """Written afresh each time: what the folder says of it is never taken for the figure."""
    write_whole(a.home / "cap_usd", f"{a.desk.prepare_usd}\n")


def prepare_run_of(p: Pass) -> Path:
    return p.path.parent / "runs" / p.request_id / "prepare"


def prepare(a: Asked) -> str:
    """Begun and left; asked again, how it stands."""
    from workrunner_adapters import prepare_reads

    if not a.row["matter_id"]:
        return "no_matter"
    if (a.home / prepare_reads.PREPARED / prepare_reads.READY).exists():
        return "ready"
    run = prepare_run_of(a.p)
    if (run / "pid.json").is_file():
        if runs.ended(run) is None:
            return "running"
        ended = (hm.read_json(run / "how.json") or {}).get("end")
        (run / "pid.json").unlink()  # told once; asked again, it is begun again
        if ended is None or not str(ended).startswith("continue"):
            return str(ended or "prepare_lost")
    refuse_in_rehearsal()
    argv = [sys.executable, "-m", "control.workspace.tools", IN_ITS_OWN_TIME, a.p.request_id]
    (run / "how.json").unlink(missing_ok=True)
    runs.start(run, argv, "", runs.OPERATOR, limits.PREPARE_S, os.environ)
    return "started"


def _of_the_pass(a: Asked) -> SeatCall:
    """The seat, but for the one question the older reading asks of a row before it pays."""
    matter = a.row["matter_id"]

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op != "handover_row":
            return a.desk.seat(op, args)
        a.p.load()
        if a.p.step not in hm.AT_WORK or a.row["matter_id"] != matter:
            return {"ok": False, "error": "not_the_workspaces"}
        return {"ok": True, "row": a.row}

    return seat


def prepare_run(a: Asked) -> str:
    """The matter pulled and every page of it read, at the half price of a batch."""
    from workrunner_adapters import prepare_matter, prepare_reads

    refuse_in_rehearsal()
    _money(a)
    seat, matter, folder = _of_the_pass(a), a.row["matter_id"], a.home / "inputs" / "matter"
    end = prepare_reads.pulled(seat, folder, matter) if not any(folder.glob("*")) else ""
    if not end:
        got = prepare_matter.prepare(
            a.home, folder, seat, a.row, a.desk.prepare_usd, client=a.desk.client,
            deadline=time.monotonic() + limits.PREPARE_S - limits.PREPARE_LAST_S,
        )  # fmt: skip
        end = got["state"] if got["state"] == "ready" else f"{got['state']}:{got['code'] or got['marker']}"
    a.p.load()
    if a.row["matter_id"] != matter:  # settled otherwise while it read: none of this is that matter's
        hm.drop_matter(a.p)
        end = "continue:another_matter"
    hm.write_json(prepare_run_of(a.p) / "how.json", {"end": end})
    return end


# -- exhibits --------------------------------------------------------------------------------------------------

#: The words of a page that is an exhibit's cover, and how few there are of them.
_COVER = re.compile(r"\bexhibit\b\W{0,3}(?:no\.?|number)?\W{0,3}\b([A-Z]{1,2}|[1-9][0-9]{0,2})\b[^\w\n]*$",
                    re.IGNORECASE | re.MULTILINE)  # fmt: skip
COVER_WORDS = 40
NO_COVER, NOT_DRAWN = "NO COVER: the library holds none of ours", "cover_not_drawn"


def cover_on_shelf(home: Path) -> dict[str, Any] | None:
    """The first page in the request's Library that is an exhibit's cover: ``{"path", "page", "mark"}``."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

    for path in sorted((home / "library").rglob("*.pdf")):
        try:
            doc = pymupdf.open(str(path))
        except (RuntimeError, ValueError, OSError):
            continue
        with doc:
            for n in range(len(doc)):
                said = str(doc[n].get_text())
                if len(said.split()) <= COVER_WORDS and (found := _COVER.search(said)):
                    return {"path": str(path.resolve().relative_to(home.resolve())), "page": n + 1, "mark": found[1]}
    return None


def _marked(page: Any, mark: str) -> dict[str, Any] | None:
    """The piece of the page that bears the mark: the largest one that does, as the check looks for it."""
    find = re.compile(rf"(?<!\w){re.escape(mark)}(?!\w)")
    said = [s for b in page.get_text("dict")["blocks"] for ln in b.get("lines") or [] for s in ln["spans"]]
    return max((s for s in said if find.search(s["text"])), key=lambda s: s["size"], default=None)


def _letters(doc: Any, page: Any, span: dict[str, Any], text: str) -> tuple[Any, bytes | None] | None:
    """The span's own letters, and their file when the page carries one; None when they have not all the text needs."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

    for xref, _ext, _kind, base, *_ in page.get_fonts(full=True):
        if base.rpartition("+")[2] == span["font"]:
            data = doc.extract_font(xref)[3] or None
            if data is None and span["font"] not in pymupdf.Base14_fontnames:
                return None
            font = pymupdf.Font(fontbuffer=data) if data else pymupdf.Font(span["font"])
            return (font, data) if all(font.has_glyph(ord(c)) for c in text) else None
    return None


def _put(page: Any, span: dict[str, Any], text: str, letters: tuple[Any, bytes | None]) -> None:
    """``text`` where the span was, in its letters, size and colour, about the same middle."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

    font, data = letters
    page.add_redact_annot(pymupdf.Rect(span["bbox"]), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    name = str(span["font"])
    if data:
        name = "covermark"
        page.insert_font(fontname=name, fontbuffer=data)
    x0, _, x1, _ = span["bbox"]
    left = (x0 + x1) / 2 - font.text_length(text, span["size"]) / 2
    colour = tuple(((span["color"] >> shift) & 255) / 255 for shift in (16, 8, 0))
    page.insert_text((left, span["origin"][1]), text, fontname=name, fontsize=span["size"], color=colour)


def _firms_cover(home: Path, cover: dict[str, Any], mark: str) -> Any | None:
    """The firm's cover, one page, bearing this mark; None when it cannot be made to look as theirs does."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

    out = pymupdf.open()
    with pymupdf.open(str(home / cover["path"])) as theirs:
        out.insert_pdf(theirs, from_page=cover["page"] - 1, to_page=cover["page"] - 1)
    if mark == cover["mark"]:
        return out
    page = out[0]
    span = _marked(page, cover["mark"])
    text = re.sub(rf"(?<!\w){re.escape(cover['mark'])}(?!\w)", mark, span["text"]) if span else ""
    letters = _letters(out, page, span, text) if span else None
    if span is None or letters is None:
        return None
    _put(page, span, text, letters)
    return out


def _as_theirs(home: Path, pdf: Path, cover: dict[str, Any], mark: str) -> bool:
    """Read as the check will read it."""
    mine, firms = code_look._cover(pdf), code_look._cover(home / cover["path"], cover["page"])
    return mine is not None and firms is not None and not code_look._differs(mine, mark, firms, cover["mark"])


def exhibit(a: Asked) -> str:
    """One exhibit of the files that were fetched, opened by the firm's own cover, and kept in ``exhibits.json``."""
    from workrunner_adapters import exhibit_check, exhibit_tool

    end = exhibit_tool.exhibit(a.desk.seat, a.home, a.row, a.rest)
    if not end[:1].isdigit():
        return end
    mark = a.rest[1]
    pdf = a.home / exhibit_check.EXHIBITS / mark / f"Exhibit {mark}.pdf"
    cover = cover_on_shelf(a.home)
    pages = _covered(a.home, pdf, cover, mark)
    if pages is None:
        pdf.unlink()
        return NOT_DRAWN
    if cover is None:
        print(NO_COVER)
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    kept = [e for e in (hm.read_json(a.home / ld.EXHIBITS) or {}).get("files") or [] if e.get("mark") != mark]
    record: dict[str, Any] = {"files": [*kept, {"sha256": sha, "mark": mark, "pages": pages}]}
    hm.write_json(a.home / ld.EXHIBITS, record | ({"cover": cover} if cover else {}))
    return f"{pages} pages"


def _covered(home: Path, pdf: Path, cover: dict[str, Any] | None, mark: str) -> int | None:
    """The built file with its first page, the older code's own cover, taken off and the firm's in its place. What
    was read of its pages is kept under the file as it is now. How many pages it has; None when it was not made."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

    from workrunner_adapters.result_cites import filed_key

    was = home / "pages" / filed_key(hashlib.sha256(pdf.read_bytes()).hexdigest())
    with pymupdf.open(str(pdf)) as built, pymupdf.open() as out:
        first = _firms_cover(home, cover, mark) if cover else None
        if cover and first is None:
            return None
        if first is not None:
            out.insert_pdf(first)
            first.close()
        if len(built) > 1:
            out.insert_pdf(built, from_page=1)
        pages, data = len(out), out.tobytes(garbage=3, deflate=True)
    write_bytes(pdf, data)
    if cover and not _as_theirs(home, pdf, cover, mark):
        return None
    now = home / "pages" / filed_key(hashlib.sha256(data).hexdigest())
    for page in sorted(was.glob("*.txt")) if was.is_dir() else []:
        n = int(page.stem) if cover else int(page.stem) - 1
        head, _, text = page.read_text(encoding="utf-8").partition("\n")
        now.mkdir(parents=True, exist_ok=True)
        write_whole(now / f"{n}.txt", f"{re.sub(r'page [0-9]+', f'page {n}', head)}\n{text}")
    shutil.rmtree(was, ignore_errors=True)
    return pages


def write_bytes(path: Path, data: bytes) -> None:
    made = path.with_suffix(".part")
    made.write_bytes(data)
    made.replace(path)


# -- the command -----------------------------------------------------------------------------------------------

VERBS: dict[str, Callable[[Asked], str]] = {
    "cases": cases,
    "fetch": fetch,
    "read": read,
    "save": save,
    "prepare": prepare,
    IN_ITS_OWN_TIME: prepare_run,
    "library": library,
    "examples-find": lambda a: examples("examples-find", a),
    "examples-keep": lambda a: examples("examples-keep", a),
    "rules": rules,
    "exhibit": exhibit,
}
_KEEP = ("attorney", "signed_as", "authored_because", "why", "describe", "set_type", "id")


def run(desk: Desk, verb: str, request: str, rest: Sequence[str], **more: Any) -> str:
    p = hm.Pass(desk.root, request)
    if p.step != hm.LEAD and not (verb == IN_ITS_OWN_TIME and p.step in hm.AT_WORK):
        return NOT_THE_LEADS
    _link(desk.root)
    return VERBS[verb](Asked(desk, p, list(rest), more))


def _said(text: str, request: str) -> str:
    """What the older functions print names their own command."""
    return text.replace("examples-keep <row>", f"examples-keep {request}").replace("row_tools ", "tools ")


def main(argv: list[str] | None = None, desk: Desk | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m control.workspace.tools")
    ap.add_argument("verb", choices=sorted(VERBS))
    ap.add_argument("request")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--for", dest="signer", default="")
    for name in _KEEP:
        ap.add_argument(f"--{name.replace('_', '-')}", default="")
    ap.add_argument("--new-kind", action="store_true")
    ap.add_argument("--patient-of-record", default="")
    a = ap.parse_args(argv)
    rest = [*a.rest, *(["--patient-of-record", a.patient_of_record] if a.patient_of_record else [])]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            at = desk or live()
            more = {k: getattr(a, k) for k in (*_KEEP, "signer", "new_kind")}
            end = NOT_SET_UP if at is None else run(at, a.verb, a.request, rest, **more)
    except Exception as exc:  # noqa: BLE001 - the last line is what the Lead reads: it is printed whatever broke
        end = f"failed {getattr(exc, 'code', None) or type(exc).__name__}"
    sys.stdout.write(_said(out.getvalue(), a.request))
    print(f"{a.verb.upper()} {a.request} {end}")
    well = end[:1].isdigit() or end.startswith(("ok", "saved", "started", "running", "ready"))
    return 0 if well else 1


NOT_SET_UP = "no_control_set_up"


def live() -> Desk | None:
    """This workspace's own; None where the control is not set up."""
    from control.live import workspace

    return workspace.desk()


if __name__ == "__main__":
    sys.exit(main())

__all__ = ["VERBS", "Asked", "Desk", "cover_on_shelf", "main", "prepare_run_of", "run"]
