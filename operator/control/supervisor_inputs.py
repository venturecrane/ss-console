"""What the Supervisor reads, laid out in one folder from the row's home (docs/plans/job-runner/control/
supervisor-critique.md "What the Supervisor must be given").

Every text is a PAPER: entries ``[<place>] <words>``, so a quote given at a file and a place can be looked up in the
very file that was read (:func:`read_paper`). A paper belongs to one group:

    finished   the bytes to be filed (``.txt`` its words, ``.look.txt`` how each paragraph looks once styles and
               defaults are resolved, ``.hidden.txt`` what a reader does not see) and the reply
    thread, fields, matter, email, example, base   what a finding may rest on (:data:`EVIDENCE`)
    told       everything else: context, never evidence

Code lays out and says what it left out; it judges nothing. A file held out of the matter's prepared texts (the
privilege wall) is named and never laid. Pictures go through :class:`Eyes`, so nothing here starts a converter.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from control import checklist_run as cr
from control.supervisor_word import Paper, word

FINISHED, THREAD, FIELDS, MATTER, EMAIL, EXAMPLE, BASE, TOLD = (
    "finished", "thread", "fields", "matter", "email", "example", "base", "told",
)  # fmt: skip
#: The groups a finding may rest on.
EVIDENCE = frozenset({FINISHED, THREAD, FIELDS, MATTER, EMAIL, EXAMPLE, BASE})
REPLY = "reply"

#: Pictures: the first pages of a finished file that is no Word file (every page of a Word file); how many examples
#: are drawn; how many pages of the matter. What is past these is named in index.txt, never dropped unsaid.
FIRST_PAGES, EXAMPLES_DRAWN, MATTER_DRAWN = 3, 4, 60


def _nothing(_path: Path) -> None:
    return None


@dataclass(frozen=True)
class Eyes:
    """How a file is seen. ``draw``: page number to PNG, of the pages asked for (None: every page). ``pages``: the
    text of each page of a file that is no Word file, None when it has none to read. ``hidden``: what such a file
    carries that no page shows."""

    draw: Callable[[Path, Sequence[int] | None], Mapping[int, bytes]]
    pages: Callable[[Path], list[str] | None]
    hidden: Callable[[Path], Mapping[str, str] | None] = _nothing


# -- papers --


def write_paper(path: Path, paper: Iterable[tuple[str, str]]) -> None:
    """A line of the words that would read as a place's own mark is set in by one space."""
    path.parent.mkdir(parents=True, exist_ok=True)
    said = [f"[{' '.join(p.split()).replace(']', ')')}] " + re.sub(r"(?m)^\[", " [", w) + "\n" for p, w in paper]
    path.write_text("".join(said), encoding="utf-8")


def read_paper(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    marks = list(re.finditer(r"(?m)^\[([^\]\n]+)\] ", text))
    ends = [m.start() for m in marks[1:]] + [len(text)]
    out: dict[str, str] = {}
    for mark, end in zip(marks, ends, strict=True):
        out[mark[1]] = out.get(mark[1], "") + text[mark.end() : end]
    return out


class Change(NamedTuple):
    was_at: str  # "" for what is new
    at: str  # "" for what is gone
    was: str
    now: str


def changes(was: Mapping[str, str], now: Mapping[str, str]) -> list[Change]:
    """All that is not the same in both, spacing aside."""
    a, b = [(p, " ".join(t.split())) for p, t in was.items()], [(p, " ".join(t.split())) for p, t in now.items()]
    out = []
    matcher = difflib.SequenceMatcher(None, [t for _, t in a], [t for _, t in b], autojunk=False)
    for tag, i, i2, j, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for n in range(max(i2 - i, j2 - j)):
            old, new = a[i + n] if i + n < i2 else ("", ""), b[j + n] if j + n < j2 else ("", "")
            out.append(Change(old[0], new[0], old[1], new[1]))
    return out


def change_paper(found: Mapping[str, list[Change]]) -> Paper:
    return [
        (f"{name} | {c.at or f'was {c.was_at}'}", f"\n  WAS: {c.was or '(nothing)'}\n  NOW: {c.now or '(nothing)'}")
        for name, every in found.items()
        for c in every
    ]


# -- the folder --


@dataclass(frozen=True)
class Told:
    """What is not in the row's home: the paper the Lead started from, the profile lines still open, the memory and
    the instructions, each as text or a path the caller found."""

    starting: Path | None = None
    lines: Mapping[str, str] = field(default_factory=dict)
    memory: str = ""
    brief: str = ""


def _json(path: Path, empty: Any) -> Any:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    return got if isinstance(got, type(empty)) else empty


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.is_file() else ""


def _plain_name(name: str) -> str:
    return re.sub(r"[^\w .,()&+-]", "_", name).strip(" .")[:120] or "file"


class Folder:
    """The folder while it is laid: every paper's group and the name its file has outside it, and what was left out."""

    def __init__(self, root: Path, eyes: Eyes) -> None:
        self.root, self.eyes = root, eyes
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        self.papers: dict[str, dict[str, str]] = {}
        self.sources: list[str] = []  # the sha256 of all that was laid, the pictures and the memory aside
        self.index: list[str] = []

    def name(self, sub: str, name: str) -> str:
        """A path of its own for this name."""
        n, base = 1, f"{sub}/{_plain_name(name)}"
        while f"{(at := base if n == 1 else f'{base} ({n})')}.txt" in self.papers:
            n += 1
        return at

    def paper(self, rel: str, group: str, name: str, paper: Paper, what: str = "", counts: bool = True) -> None:
        if not paper:
            if group in (MATTER, EMAIL):
                self.index.append(f"{name} | on the matter, none of its words were read")
            return
        write_paper(self.root / rel, paper)
        self.papers[rel] = {"group": group, "name": name}
        if counts:
            self.sources.append(hashlib.sha256(rel.encode() + b"\0" + (self.root / rel).read_bytes()).hexdigest())
        self.index.append(f"{rel} | {what or name}")

    def pictures(self, rel: str, path: Path, pages: Sequence[int] | None = None) -> None:
        got = self.eyes.draw(path, pages) if pages is None or pages else {}
        for n, png in sorted(got.items()):
            at = self.root / f"{rel} page {n}.png"
            at.write_bytes(png)
            self.index.append(f"{at.relative_to(self.root)} | picture of page {n}")
        if missing := sorted(set(pages or ()) - set(got)) or (["every page"] if pages is None and not got else []):
            self.index.append(f"{rel} | no picture could be made of: {', '.join(map(str, missing))}")

    def document(self, sub: str, group: str, name: str, path: Path, drawn: bool, what: str = "") -> str:
        """A whole file: its words, its look, what is hidden in it and its pictures."""
        data = path.read_bytes()
        self.sources.append(hashlib.sha256(data).hexdigest())
        rel, doc = self.name(sub, name), word(data)
        if doc is not None:
            self.paper(f"{rel}.txt", group, name, doc.words() or [("P1", "")], what)
            self.paper(f"{rel}.look.txt", group, name, doc.look(), f"how {name} looks, styles and defaults resolved")
            self.paper(f"{rel}.hidden.txt", group, name, doc.hidden(), f"what {name} carries that no page shows")
            if drawn:
                self.pictures(rel, path)
            return rel
        texts = self.eyes.pages(path) or []
        self.paper(f"{rel}.txt", group, name, [(f"page {n}", t) for n, t in enumerate(texts, 1)] or [("page 1", "")], what)  # fmt: skip
        self.paper(f"{rel}.hidden.txt", group, name, list((self.eyes.hidden(path) or {}).items()), f"what {name} carries that no page shows")  # fmt: skip
        if drawn:
            bare = {n for n, t in enumerate(texts, 1) if not t.strip()}
            self.pictures(rel, path, sorted({*range(1, min(len(texts), FIRST_PAGES) + 1), *bare}) or None)
        return rel

    def read(self, rel: str) -> dict[str, str]:
        return read_paper(self.root / rel)

    def done(self) -> None:
        (self.root / "index.txt").write_text("".join(f"{line}\n" for line in self.index), encoding="utf-8")


def _thread(home: Path, folder: Folder) -> None:
    request = home / "inputs" / "request"
    said = [p for p in _text(request / "thread.txt").split("\n\n---\n\n") if p.strip()] + [
        _text(request / "request.txt")
    ]
    later = _json(home / "thread" / "after-claim.json", {}).get("messages") or []
    for m in sorted((m for m in later if isinstance(m, dict)), key=lambda m: str(m.get("received_at") or "")):
        said.append(f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\nSubject: {m.get('subject')}\n\n{str(m.get('text') or '').strip()}")  # fmt: skip
    paper = [(f"message {n}", t) for n, t in enumerate(dict.fromkeys(t.strip() for t in said if t.strip()), 1)]
    notes = sorted(request.glob("*.txt")) if request.is_dir() else []
    paper += [(p.stem, t) for p in notes if p.name not in ("thread.txt", "request.txt") and (t := _text(p))]
    folder.paper("thread.txt", THREAD, "thread", paper, "the whole thread, oldest first")


_PAGE = re.compile(r"(?m)^=== .* \| page (\d+) ===$")


def _pages(text: str) -> Paper:
    marks = list(_PAGE.finditer(text))
    ends = [m.start() for m in marks[1:]] + [len(text)]
    return [(f"page {m[1]}", text[m.end() : e].strip("\n")) for m, e in zip(marks, ends, strict=True)]


def _email(name: str, paper: Paper) -> tuple[Paper, str]:
    """A saved email as one message, and its sender and date for the index."""
    text = "\n".join(t for _, t in paper)
    head = {k: v.strip() for k, v in re.findall(r"(?m)^(From|Date): (.*)$", text.split("\n\n", 1)[0])}
    sender, date = head.get("From") or "sender not read", head.get("Date") or "date not read"
    return [("sender", sender), ("date", date), ("message", text)], f"saved email from {sender}, {date}: {name}"


def _source(home: Path, name: str, file_id: str) -> Path | None:
    """The matter file's own bytes where the row has them, laid as ``<id> <name>``."""
    for root in (home / "case-files" / "files", home / "inputs" / "matter"):
        for p in sorted(root.iterdir()) if root.is_dir() else ():
            fid, _, rest = p.name.partition(" ")
            if p.is_file() and (fid == file_id if file_id else rest == name):
                return p
    return None


def _matter(ctx: cr.Ctx, folder: Folder) -> None:
    home, wanted, out, held = ctx.row_home, [], {}, set()
    entries = _json(home / "prepared" / "index.json", {}).get("files") or []
    for e in (e for e in entries if isinstance(e, dict) and not e.get("duplicate_of")):
        name, fid = str(e.get("name") or ""), str(e.get("file_id") or "")
        if e.get("walled"):
            held.add(fid)
            folder.index.append(f"(held out, not to be read) | {name}")
            continue
        paper = _pages(_text(home / "prepared" / str(e["text"]))) if e.get("text") else []
        out[fid] = (name, paper, e.get("kind") == "email")
        wanted += [(fid, name, int(n)) for n in e.get("no_text") or []]
    for sub in sorted((home / "pages").iterdir()) if (home / "pages").is_dir() else ():
        if sub.name in held:
            continue
        saved = sorted((p for p in sub.glob("*.txt") if p.stem.isdigit()), key=lambda p: int(p.stem))
        read = [x for p in saved for x in _pages(_text(p))]
        name, had, mail = out.get(sub.name) or ("", [], False)
        source = _source(home, "", sub.name)
        name = name or (source.name.partition(" ")[2] if source else sub.name)
        mail = mail or name.lower().endswith((".eml", ".msg"))
        out[sub.name] = (name, [*{**dict(had), **dict(read)}.items()], mail)
    for name, paper, mail in out.values():
        if mail and paper:
            message, what = _email(name, paper)
            folder.paper(f"{folder.name('emails', name)}.txt", EMAIL, name, message, what)
        else:
            folder.paper(f"{folder.name('matter', name)}.txt", MATTER, name, paper)
    ids = {name: fid for fid, (name, _, _) in out.items()}
    for c in [*(ctx.result.get("claims") or []), *(ctx.result.get("bills") or [])]:
        if isinstance(c, dict) and str(c.get("page") or "").isdigit() and c.get("file"):
            name = str(c["file"])
            fid = ids.get(name) or (name if name in out else "")
            wanted.insert(0, (fid, out[fid][0] if fid else name, int(c["page"])))
    _matter_pictures(home, folder, list(dict.fromkeys(wanted)), {_source(home, "", h) for h in held if h})


def _matter_pictures(home: Path, folder: Folder, wanted: list[tuple[str, str, int]], held: set[Path | None]) -> None:
    """The pages the Lead cited first, then the pages with no words to read."""
    by_file: dict[tuple[str, str], list[int]] = {}
    for fid, name, n in wanted[:MATTER_DRAWN]:
        by_file.setdefault((fid, name), []).append(n)
    for (fid, name), pages in by_file.items():
        path = _source(home, name, fid)
        if path is None or path in held:
            folder.index.append(
                f"{name} | no picture of page {', '.join(map(str, sorted(pages)))}: the file is not here"
            )
            continue
        (folder.root / "matter").mkdir(exist_ok=True)
        folder.pictures(f"matter/{_plain_name(name)}", path, sorted(pages))
    for _, name, n in wanted[MATTER_DRAWN:]:
        folder.index.append(f"{name} | page {n} was not drawn: past the first {MATTER_DRAWN}")


def _examples(home: Path, folder: Folder, starting: Path | None) -> None:
    library = home / "library"
    shelf = [p for sub in ("examples", "base") for p in sorted(library.glob(f"*/{sub}/**/*.docx"))]
    first = [starting] if starting is not None and starting.is_file() else []
    seen: set[str] = set()
    drawn = 0
    for path in [*first, *shelf]:
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if sha in seen:
            continue
        seen.add(sha)
        what = "THE PAPER THE WORK STARTED FROM" if path in first else (
            "a blank form" if "base" in path.relative_to(library).parts else "a finished example")  # fmt: skip
        close = path in first or path.parent.name == "examples"  # deeper ones are there for the voice alone
        folder.document("examples", EXAMPLE, path.name, path, close and drawn < EXAMPLES_DRAWN, f"{what}: {path.name}")
        if close and drawn == EXAMPLES_DRAWN:
            folder.index.append(f"{path.name} | not drawn: past the first {EXAMPLES_DRAWN} examples")
        drawn += close and drawn < EXAMPLES_DRAWN


def _delivered(ctx: cr.Ctx, folder: Folder) -> None:
    """What this person was last given on this matter, from the kept homes beside this one."""
    home = ctx.row_home
    who, matter = _text(home / "requester"), str(ctx.row.get("matter_number") or ctx.row.get("matter_id") or "")
    matter = matter or _text(home / "matter")
    if not who or not matter:
        return
    for other in sorted(home.parent.iterdir()):
        if other == home or not other.is_dir() or not any((other / n).is_file() for n in ("delivered.json", ".DELIVERED")):  # fmt: skip
            continue
        if (_text(other / "requester"), _text(other / "matter")) != (who, matter):
            continue
        result = _json(other / "result.json", {})
        names = [str(f.get("name") or Path(str(f.get("path"))).name) for f in result.get("files") or []]
        paper = [("reply", str(result.get("message") or "")), ("files", "\n".join(names)),
                 ("request", _text(other / "inputs" / "request" / "request.txt"))]  # fmt: skip
        folder.paper(f"delivered/{other.name}.txt", TOLD, other.name, [x for x in paper if x[1]], "an earlier delivery")


def _goes(said: Any) -> str:
    """Where a new file goes, as the result says it: a folder by its path or id, or beside a file."""
    said = said if isinstance(said, dict) else {}
    if beside := said.get("same_as"):
        return f"new, beside file {beside}"
    return f"new, in folder: {said.get('path') or said.get('id') or '(not named)'}"


def lay(ctx: cr.Ctx, root: Path, eyes: Eyes, told: Told) -> Folder:
    """Everything but the earlier reads' findings (supervisor.py). ``Fault`` when the work is not as it was read."""
    home, folder = ctx.row_home, Folder(root, eyes)
    entries = ctx.result.get("files") or []
    targets: Paper = []
    from_base: dict[str, list[Change]] = {}
    for f, entry in zip(ctx.files, entries, strict=True):
        if not f.sha256 or hashlib.sha256(f.path.read_bytes()).hexdigest() != f.sha256:
            raise cr.Fault("work_changed")
        rel = folder.document("finished", FINISHED, f.name, f.path, True, f"TO BE FILED: {f.name}")
        entry = entry if isinstance(entry, dict) else {}
        fid = str(entry.get("revises") or "")
        targets.append((f.name, f"a new version of file {fid}" if fid else _goes(entry.get("folder"))))
        if fid and (base := _source(home, "", fid)) is not None:
            was = folder.document(
                "base", BASE, base.name.partition(" ")[2], base, False, f"the live copy {f.name} replaces"
            )
            from_base[f.name] = changes(folder.read(f"{was}.txt"), folder.read(f"{rel}.txt"))
        elif fid:
            folder.index.append(f"{f.name} | the live copy it replaces is not here")
    reply = [p for p in ctx.reply.split("\n\n") if p.strip()]
    folder.paper(f"{folder.name('finished', REPLY)}.txt", FINISHED, REPLY, [(f"P{n}", p) for n, p in enumerate(reply, 1)], "THE REPLY to be sent")  # fmt: skip
    folder.paper("base/changes.txt", TOLD, "changes", change_paper(from_base), "all a new version changes in the live copy")  # fmt: skip
    listing = [
        f"{x.get('folder') or ''}/{x.get('name') or ''}" for x in _json(home / "case-files" / "listing.json", []) if isinstance(x, dict)
    ]  # fmt: skip
    targets += [("the matter's files now", "\n".join(sorted(listing)))] if listing else []
    folder.paper("folders.txt", TOLD, "folders", targets, "where each file goes, and all the matter holds")
    _thread(home, folder)
    record = _json(home / "prepared" / "record.json", {})
    said = [(k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in record.items() if v]
    folder.paper("fields.txt", FIELDS, "fields", said, "the matter's own typed fields")
    _matter(ctx, folder)
    _examples(home, folder, told.starting)
    _delivered(ctx, folder)
    folder.paper("profile.txt", TOLD, "profile", list(told.lines.items()), "the signer's and the business's lines nobody has confirmed")  # fmt: skip
    if told.memory:
        (root / "memory.txt").write_text(told.memory, encoding="utf-8")
        folder.index.append("memory.txt | what earlier reads missed, and work under way that goes with this")
    (root / "brief.md").write_text(told.brief, encoding="utf-8")
    return folder


# -- the live eyes --


def live_eyes(pack: str) -> Eyes:
    """The workspace's own readers: its converter for a Word file, its PDF library for the rest. ``pack``: the name of
    the one the workspace's requests are of."""
    from control.pack import load
    from control.reasoners.asks import renderer

    by = load(pack)

    def draw(path: Path, pages: Sequence[int] | None) -> Mapping[int, bytes]:
        import base64
        import tempfile

        data = path.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            if word(data) is not None:
                pdf = by.pdf(data)
                if pdf is None:
                    return {}
                path = Path(tmp) / "document.pdf"
                path.write_bytes(pdf)
            docs = renderer()
            try:
                every = pages if pages is not None else range(1, len(texts(path) or [""]) + 1)
                got = {n: docs.render(path, n) for n in every}
            finally:
                docs.close()
        return {n: base64.b64decode(b) for n, b in got.items() if b}

    def texts(path: Path) -> list[str] | None:
        from jobs.matter.pdf import page_texts  # pyright: ignore[reportMissingImports] - the jobs runner

        try:
            return page_texts(path, fields=True)
        except Exception:  # noqa: BLE001 - the PDF library raises many types: a file it cannot open has no text
            return None

    def hidden(path: Path) -> Mapping[str, str] | None:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

        try:
            with pymupdf.open(str(path)) as doc:
                return {k: str(v) for k, v in (doc.metadata or {}).items() if v}
        except Exception:  # noqa: BLE001 - the PDF library raises many types: a file it cannot open shows nothing
            return None

    return Eyes(draw, texts, hidden)


__all__ = [
    "BASE", "EMAIL", "EVIDENCE", "EXAMPLE", "FIELDS", "FINISHED", "MATTER", "REPLY", "THREAD", "TOLD",
    "Change", "Eyes", "Folder", "Paper", "Told", "change_paper", "changes", "lay", "live_eyes", "read_paper", "word", "write_paper",
]  # fmt: skip
