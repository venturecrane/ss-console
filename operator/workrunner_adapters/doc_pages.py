"""Pages of a document job's files served on request: a PDF of some of their pages, and a PDF's size.

A revision's exhibit (packs/law_ca/documents/revise/exhibits.py) is cut by code, never built by the agent:

- ``pdf_facts`` ``{matter, file}`` -> ``{"bytes", "pages"}``: what code estimates an exhibit's size from
  before any cut.
- ``cut_pages`` ``{matter, file, pages}``, or ``{matter, pieces: [{file, pages}, ...]}`` (a delivered
  exhibit with pages added after it) -> ``{"path"}``: the pages copied as they are, through the one cut
  (chron_pages.py ``cut_pieces``), kept under the job's home.
- ``file_text`` ``{matter, file}`` -> ``{"path"}``: a matter file's text (a PDF's text layer, pages split by
  a form feed; a Word file's; a saved email's head and body; a text file as it is), so code can confirm a
  value the revision copies occurs in the file it cites. A page with no usable text layer is the reading the
  seat's page store already holds for it (``transcribed``: a scanned pleading a litigation or drafting job
  transcribed), and blank when it holds none; nothing is transcribed here. A first page whose layer names
  neither side is read the same way, its text the layer and the reading. The answer also names the pages with
  no text layer (``no_layer``), so the planner never drops a scan as a copy of a text file.

- ``exhibit_cover`` ``{matter, exhibit, title}`` -> ``{"path"}``: a one-page PDF that opens each exhibit, made
  by the drafting lane's own cover maker (jobs/drafting/exhibits.py ``_cover``: "EXHIBIT B", as the firm
  receives its exhibits today; the title is the index's, not the cover's). Made once per letter. A
  ``cut_pages`` piece ``{"cover": "<letter>"}`` puts that cover in the cut, so code never passes a path.

``file`` is a name as the job's inputs show it: a file of the matter (``matter_files``, laid out as
"<id> <name>" on the seat) or a delivered document (``delivered``, a revision's). Any other is refused.
"""

from __future__ import annotations

import email
import email.message
import email.policy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from records_contract import order_rules
from records_contract import page_reading as PR

from workrunner_adapters import chron_pages, chron_records

TARGETS = ("cut_pages", "pdf_facts", "file_text", "exhibit_cover")
#: An exhibit's letter or number, as a cover may print it and a file name may carry it.
_EXHIBIT = re.compile(r"^[A-Z0-9]{1,4}$")
#: The folders a document job's pages may come from.
SOURCES = ("matter_files", "delivered")
#: A saved email: its text is its head and body (``email_text``), one page.
EMAILS = (".msg", ".eml")


def find(folders: dict[str, Path], name: str) -> Path:
    """The file ``name`` names in the matter's files or the delivered documents (its laid-out name, a path
    inside one of them, or its name after the "<id> " prefix); KeyError for any other, or two."""
    want = Path(str(name))
    if not str(name) or want.is_absolute() or ".." in want.parts:
        raise KeyError("a file of the job's inputs, by its name")
    found: list[Path] = []
    for key in SOURCES:
        root = folders.get(key)
        if root is None or not Path(root).is_dir():
            continue
        exact = Path(root) / want
        if exact.is_file():
            return exact
        found += [p for p in Path(root).rglob("*") if p.is_file() and want.name in (p.name, p.name.partition(" ")[2])]
    if len(found) != 1:
        raise KeyError(f"no one file named {want.name} in the job's inputs")
    return found[0]


def transcribed(path: Path, texts: list[str], store: Any = None, filled: list[int] | None = None,
                inked: list[int] | None = None) -> list[str]:  # fmt: skip
    """Each page with no usable text layer (the court lanes' rule, jobs/matter/readable ``litigation_no_text``)
    as the jobs runner's page store already read it: any lane's finished reading of this page of these bytes
    (jobs/matter/store ``any_reading``), cleaned as the drafting lane's transcription is (the handwriting field
    and a pleading's margin numbers removed, demand/transcribe ``_merge``). Every other page, and a page the
    store holds nothing for, is its layer. ``store``: a page store (jobs/matter/store ``PageStore``), else the
    seat's own (``JOBS_TEXTCACHE_DIR``); off, or no jobs runner here, the layers as they are. Nothing is paid.
    ``filled``: a list the pages a store filled are added to. ``inked``: the pages whose ink their layer does not
    account for (records_contract.page_reading: a header line over a scan), read as a thin page is."""
    try:
        from jobs.matter import paid, readable  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.matter import store as page_store  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.stages.pleading_margin import strip_page  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.stages.vision import split_handwriting_field  # pyright: ignore[reportMissingImports] - the jobs runner
    except ImportError:
        return texts
    blank = [n for n, t in enumerate(texts, 1) if readable.litigation_no_text(t)]
    thin = sorted({*thin_pages(texts, blank), *(n for n in inked or [] if n not in blank)})
    held = store if store is not None else page_store.from_env("drafting", read_only=True, log=lambda _m: None)
    if not (blank or thin) or not held.on:
        return texts
    sha, out = paid.sha_file(path), list(texts)
    # A store that answers many pages at once (the seat's, read from a workspace: seat_order.SeatPageStore) is
    # asked once per file.
    many = getattr(held, "readings", None)
    asked = sorted(blank + thin)
    hits = many(sha, asked) if many is not None else {n: held.any_reading(sha, n) for n in asked}
    for n in asked:
        hit = hits.get(n)
        if hit is not None:
            reading = strip_page(split_handwriting_field(hit)[1])
            out[n - 1] = f"{texts[n - 1].rstrip()}\n{reading}" if n in thin else reading
            if filled is not None:
                filled.append(n)
    return out


def thin_pages(texts: list[str], blank: list[int]) -> list[int]:
    """The pages (from 1) with a layer too thin to be their words, read like a scan, their text the layer and
    the reading: any page whose layer holds fewer than ``order_rules.THIN_LAYER_WORDS`` words (a scan's printed
    court header and footer over an image), and a first page whose layer names neither side (its caption box an
    image, ``order_rules.caption_thin``) or holds a dismissal with no filed mark (an e-filed request whose stamp
    is only an image, ``order_rules.unstamped_dismissal``). ``blank``: the pages with no layer, never thin."""
    return [
        n for n, t in enumerate(texts, 1)
        if n not in blank and (order_rules.layer_thin(t) or (n == 1 and (
            order_rules.caption_thin(t) or order_rules.unstamped_dismissal(t))))
    ]  # fmt: skip


def no_layer(texts: list[str]) -> list[int]:
    """The pages (from 1) with no usable text layer: none (``transcribed``'s rule; outside the jobs runner, the
    empty pages), or one too thin to be their words (``thin_pages``)."""
    try:
        from jobs.matter import readable  # pyright: ignore[reportMissingImports] - the jobs runner
    except ImportError:
        blank = [n for n, t in enumerate(texts, 1) if not t.strip()]
    else:
        blank = [n for n, t in enumerate(texts, 1) if readable.litigation_no_text(t)]
    return sorted(blank + thin_pages(texts, blank))


def forget(path: Path, dest: Path) -> None:
    """Drop a file's text kept under ``dest`` (``file_text``), so its next read takes the page store's newest
    readings (a page the planner just paid to read, kept: packs/law_ca/work_order/page_read.py)."""
    out = dest / f"text-{hashlib.sha256(str(path).encode()).hexdigest()[:24]}.txt"
    for p in (out, layer_record(out)):
        p.unlink(missing_ok=True)


def _current(text_file: Path) -> bool:
    """A PDF's kept text made under this page rule (records_contract.page_reading ``READING_VERSION``): one made
    before it read a header line over a scan as the page, and is made again."""
    try:
        return json.loads(layer_record(text_file).read_text(encoding="utf-8")).get("rule") == PR.READING_VERSION
    except (OSError, ValueError, AttributeError):
        return False


def layer_record(text_file: Path) -> Path:
    """Where a PDF's text file records its pages with no text layer: beside it."""
    return text_file.with_name(text_file.name + ".layer.json")


def file_answer(text_file: Path) -> dict[str, Any]:
    """The ``file_text`` answer: the text file, the pages it read with no usable text layer (a scan's), which of
    those a page store filled, and the pages whose ink their text layer does not account for (``inked``,
    records_contract.page_reading: a header line over a scan), absent for a file that is no PDF."""
    try:
        held = json.loads(layer_record(text_file).read_text(encoding="utf-8"))
        pages, filled = list(held["no_layer"]), list(held.get("filled") or [])
        inked = [int(p) for p in held["inked"]] if isinstance(held.get("inked"), list) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pages, filled, inked = [], [], None
    out: dict[str, Any] = {
        "path": str(text_file),
        "no_layer": [int(p) for p in pages],
        "filled": [int(p) for p in filled],
    }
    if inked is not None:
        out["inked"] = inked
    return out


def email_text(path: Path) -> str:
    """A saved email as one page: its subject, parties and date, then its body. A .msg through the connector's
    one reader of a saved email (smokeball_connector.msg_read), an .eml through the standard library; its
    attachments by name only. KeyError when no reader is here."""
    if path.suffix.lower() != ".eml":
        try:
            from smokeball_connector.msg_read import email_text as msg_text, open_msg  # pyright: ignore[reportMissingImports]
        except ImportError as exc:
            raise KeyError("no email reader here") from exc
        return msg_text(open_msg(str(path)), lambda _a: "[attachment not read here]")
    message = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    body = (
        message.get_body(preferencelist=("plain", "html")) if isinstance(message, email.message.EmailMessage) else None
    )
    content = body.get_content() if isinstance(body, email.message.EmailMessage) else ""
    names = "; ".join(str(p.get_filename()) for p in message.walk() if p.get_filename()) or "none"
    head = [f"Email: {message.get('subject', '')}", f"From: {message.get('from', '')}", f"To: {message.get('to', '')}",
            f"Date: {message.get('date', '')}", f"Attachments: {names}"]  # fmt: skip
    return "\n".join(head) + "\n\n" + str(content).strip()


def file_text(path: Path, dest: Path, tools: Any, store: Any = None) -> Path:
    """A file's text as a text file: a PDF's page by page (pages split by a form feed, through the records' own
    reader, chron_records ``Poppler.page_texts``; a page with no usable layer as ``transcribed`` holds it), a
    Word file's through the jobs runner's one Word reader, a saved email's (``email_text``), a text file as it
    is. Made once and kept beside the cuts. KeyError for any other kind."""
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md"):
        return path
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"text-{hashlib.sha256(str(path).encode()).hexdigest()[:24]}.txt"
    if out.is_file() and (suffix != ".pdf" or _current(out)):
        return out
    if suffix == ".pdf":
        count = tools.page_count(path)
        layers = list(tools.page_texts(path, count, dest))
        measure = getattr(tools, "page_inks", None)  # PDF tools that measure no ink: the letters alone decide
        inks = list(measure(path, count)) if measure is not None else []
        ink = [inks[n - 1] if n <= len(inks) else None for n in range(1, len(layers) + 1)]
        inked = [n for n in range(1, len(layers) + 1) if PR.ink_unaccounted(ink[n - 1])]
        filled: list[int] = []
        text = "\f".join(transcribed(path, layers, store, filled, inked))
        held = {"no_layer": no_layer(layers), "filled": filled, "inked": inked, "rule": PR.READING_VERSION}
        layer_record(out).write_text(json.dumps(held), encoding="utf-8")
    elif suffix in EMAILS:
        text = email_text(path)
    elif suffix == ".docx":
        try:
            from jobs.matter.word import record_docx_text  # pyright: ignore[reportMissingImports] - the jobs runner
        except ImportError as exc:
            raise KeyError("no Word reader here") from exc
        text = record_docx_text(path)
    else:
        raise KeyError(f"no text read for a {suffix or 'nameless'} file")
    out.write_text(text, encoding="utf-8")
    return out


def exhibit_cover(letter: str, dest: Path) -> Path:
    """The one-page cover that opens an exhibit, by the drafting lane's own maker; KeyError for a bad letter."""
    if not _EXHIBIT.match(letter):
        raise KeyError("an exhibit's letter or number")
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"cover-{letter}.pdf"
    if not out.is_file():
        from jobs.drafting.exhibits import _cover  # pyright: ignore[reportMissingImports] - the jobs runner

        doc = _cover(letter)
        try:
            partial = dest / f".cover-{letter}.pdf"
            doc.save(str(partial))
            partial.replace(out)
        finally:
            doc.close()
    return out


def serve(
    target: str, query: dict[str, Any], folders: dict[str, Path], dest: Path, tools: Any, store: Any = None
) -> dict[str, Any]:
    """``store``: where a page with no text layer is read (``transcribed``); None, the seat's own."""
    if target == "exhibit_cover":
        return {"path": str(exhibit_cover(str(query.get("exhibit") or "").upper(), dest))}
    if target == "file_text":
        try:
            return file_answer(file_text(find(folders, str(query.get("file") or "")), dest, tools, store))
        except chron_records.ToolFailed as exc:
            # A file the readers cannot open (a damaged PDF): the step is told there is no text, as for a kind
            # of file code reads none from. Every drafting job reads every matter file's text (the prepared set,
            # packs/law_ca/documents/prepared.py), so one bad file must never stop the runner.
            raise KeyError(f"no text could be read from {query.get('file')!r}") from exc
    if target == "pdf_facts":
        path = find(folders, str(query.get("file") or ""))
        return {"bytes": path.stat().st_size, "pages": tools.page_count(path)}
    asked = query.get("pieces") or [{"file": query.get("file"), "pages": query.get("pages")}]
    pieces: list[tuple[Path, list[int]]] = []
    for piece in asked:
        if piece.get("cover"):  # an exhibit's cover (``exhibit_cover``), first in the exhibit
            pieces.append((exhibit_cover(str(piece["cover"]).upper(), dest), [1]))
            continue
        path = find(folders, str(piece.get("file") or ""))
        pieces.append((path, [int(p) for p in piece.get("pages") or []]))
    return chron_pages.made(lambda: cut(pieces, dest, tools))


def cut(pieces: list[tuple[Path, list[int]]], dest: Path, tools: Any) -> Path:
    """One PDF of the pieces' pages in order, cut once per (file, its size, pages) and kept in ``dest``: the
    chronology's one cut (chron_pages ``cut_pieces``), which asks for room first, weighs the cut after and
    refuses a page a file lacks before anything is cut."""
    asked = [[str(path), path.stat().st_size, pages] for path, pages in pieces]
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"cut-{hashlib.sha256(json.dumps(asked).encode()).hexdigest()[:24]}.pdf"
    if out.is_file():
        return out
    return chron_pages.cut_pieces(pieces, out, tools)


def default_tools() -> Any:
    return chron_records.Poppler()
