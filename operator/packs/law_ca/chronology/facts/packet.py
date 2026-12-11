"""A visit's pages as code holds them between steps: a structured packet, never a text code parses back. $0.

WHY (2026-12-10). A packet was a text with in-band delimiters (``=== FILE: <name> (fileId <id>) ===``, ``[p.N]``),
built by the cut and parsed back by every later step. A firm's file name holding a bracket dropped every fact of
that file (#4504), and any name or record line holding a delimiter could do the same. Now the cut builds a
``Packet`` (its visit line, then blocks: one print's file, its id, its marker lines and its pages, each page's
lines), kept as JSON; every step reads its chunks, pages and files from that structure, and a text is made only
for an agent to read (``Packet.text``, ``Chunk.text``). On ordinary data that text is byte for byte the text the
cut used to keep, so a job's requests and their hashes are unchanged. A record line that would read as a header
or a page mark is shown with a leading backslash, and a line separator in a file name as a space, so an agent
never sees two pages where code holds one.

A REPLY'S FILE (``Chunk.resolve``). A reply names a file as its header printed it; code maps that name onto the
chunk's own blocks, a closed list: the name itself, else a block's id, else the one block whose name reads the
same once spacing and line separators are evened out. A name no block answers to is no file of the chunk.

A packet a job kept before this change is a text: ``load`` gives it as a ``Legacy`` packet, read by the old
reader (``facts.reading``) exactly as before, so a job mid-run asks the same requests and settles as it did.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from packs.law_ca.chronology.facts.rows import Row

# The cut builds packets and the fact list reads them, and the fact list imports the cut's word lists: the
# reader's modules are imported where they are used, so this module loads before either.


def _rd() -> Any:
    from packs.law_ca.chronology.facts import reading

    return reading


_MARK = re.compile(r"^\[p\.\d+\]")


def shown(line: str) -> str:
    """A record line as an agent is shown it: one that would read as a FILE header or a page mark is escaped."""
    s = line.strip()
    return "\\" + line if s.startswith("=== FILE:") or _MARK.match(s) else line


def shown_name(name: str) -> str:
    """A file name as a header prints it: a line separator (a newline, U+2028 and the like) printed as a space."""
    return "".join(" " if unicodedata.category(c) in ("Zl", "Zp", "Cc") else c for c in name)


def header(file: str, file_id: str) -> str:
    return f"=== FILE: {shown_name(file)} (fileId {shown_name(file_id)}) ==="


def even(name: str) -> str:
    """A name with its spacing and line separators evened out, for matching a reply's spelling of it."""
    return " ".join(shown_name(unicodedata.normalize("NFKC", name)).split())


@dataclass(frozen=True)
class Page:
    page: int
    lines: tuple[str, ...]

    def mark(self) -> str:
        return f"[p.{self.page}]"

    def text(self) -> str:
        """The page as the old reader's chunk printed it: its mark and its lines, trailing space taken off."""
        return "\n".join([self.mark(), *map(shown, self.lines)]).rstrip()

    def body(self) -> str:
        """The page's own lines, as ``page_texts`` gives them."""
        return "\n".join(self.lines).strip()


@dataclass(frozen=True)
class Block:
    """One print (or the part of one that fits) under its header: its file, id, marker lines and pages."""

    file: str
    file_id: str
    head: tuple[str, ...]
    pages: tuple[Page, ...]

    def head_text(self) -> str:
        return "\n".join([header(self.file, self.file_id), *self.head])

    def text(self) -> str:
        """The block as the cut printed it: header, markers, each page's mark and lines, then a blank line."""
        out = [header(self.file, self.file_id), *self.head]
        for p in self.pages:
            out += [p.mark(), *map(shown, p.lines)]
        return "\n".join(out) + "\n\n"


def _files(units: Iterable[tuple[Block, Page]]) -> dict[str, tuple[str, set[int]]]:
    """{file name: (its id, its pages)} in order: the first id a name is printed with, as the old reader."""
    out: dict[str, tuple[str, set[int]]] = {}
    for b, p in units:
        out.setdefault(b.file, (b.file_id, set()))[1].add(p.page)
    return out


class Chunk:
    """Some of a packet's pages, as one run reads them; ``whole`` is the packet itself."""

    def __init__(self, opening: str, units: list[tuple[Block, Page]], whole: "Packet | None" = None) -> None:
        self.opening, self.units, self.whole = opening, units, whole

    @property
    def text(self) -> str:
        """The run's input: the packet's own text when it is whole, else the old reader's chunk form."""
        if self.whole is not None:
            return self.whole.text()
        body: list[str] = []
        cur = None
        for b, p in self.units:
            if b.head_text() != cur:
                body += ["", b.head_text()] if body else [b.head_text()]
                cur = b.head_text()
            body.append(p.text())
        return self.opening + "\n".join(body).strip("\n") + "\n"

    def page_texts(self) -> dict[tuple[str, int], str]:
        """{(file, page): the lines this chunk gives that page}; a page two blocks give holds both, in order."""
        out: dict[tuple[str, int], str] = {}
        for b, p in self.units:
            at = (b.file, p.page)
            out[at] = f"{out[at]}\n{p.body()}" if at in out else p.body()
        return out

    def pages(self) -> dict[str, set[int]]:
        return {f: ps for f, (_fid, ps) in _files(self.units).items()}

    def page_count(self) -> int:
        return sum(len(ps) for ps in self.pages().values())

    def resolve(self, name: Any) -> tuple[str, str] | None:
        """(file id, file name) of the block a reply's file names (the module's A REPLY'S FILE), else None."""
        files = _files(self.units)
        said = str(name or "").strip()
        if said in files:
            return files[said][0], said
        by_id = [f for f, (fid, _) in files.items() if fid == said]
        if len(by_id) == 1:
            return files[by_id[0]][0], by_id[0]
        alike = [f for f in files if even(f) == even(said)] if said else []
        return (files[alike[0]][0], alike[0]) if len(alike) == 1 else None

    def row_of(self, raw: Any, n: int, label: str) -> Row | None:
        """One reply row against this chunk's pages (``reading.row_of``), its file named by ``resolve``."""
        from packs.law_ca.chronology.facts.rows import Row

        RD = _rd()
        if not isinstance(raw, dict):
            return None
        cat, fact = RD._cat(raw.get("cat") or raw.get("c")), str(raw.get("fact") or raw.get("t") or "").strip()
        got = self.resolve(raw.get("file"))
        have = self.pages().get(got[1], set()) if got else set()
        ps = [p for p in dict.fromkeys(RD._pages(raw.get("p"))) if p in have]
        if cat is None or not fact or not ps or got is None:
            return None
        return Row(f"{label}.{n}", cat, fact, raw.get("neg") is True, tuple((got[0], got[1], p) for p in ps),
                   **RD.key_of(raw))  # fmt: skip

    def on_pages(self, raw_rows: list[Any]) -> tuple[list[Any], int]:
        keep = [r for n, r in enumerate(raw_rows, 1) if self.row_of(r, n, "c") is not None]
        return keep, len(raw_rows) - len(keep)

    def rows_of(self, reply: dict[str, Any], label: str) -> tuple[list[Row], int]:
        got = [self.row_of(r, n, label) for n, r in enumerate(reply.get("rows") or [], 1)]
        return [r for r in got if r is not None], sum(r is None for r in got)


@dataclass(frozen=True)
class Packet:
    """A visit's packet (or one part of a large visit's): its visit line and its blocks."""

    opening: str
    blocks: tuple[Block, ...]

    def text(self) -> str:
        return self.opening + "".join(b.text() for b in self.blocks)

    def units(self) -> list[tuple[Block, Page]]:
        return [(b, p) for b in self.blocks for p in b.pages]

    def chunks(self, most: int | None = None) -> list[Chunk]:
        """The packet's chunks (``reading.chunks``): at most `most` pages each, cut at page boundaries."""
        room: int = _rd().PAGES if most is None else most
        units = self.units()
        key = [(b.head_text(), p.page) for b, p in units]
        if room <= 0 or len(set(key)) <= room:
            return [Chunk(self.opening, units, whole=self)]
        out: list[list[int]] = [[]]
        for i, k in enumerate(key):
            if len({key[j] for j in out[-1]} | {k}) > room:
                out.append([])
            out[-1].append(i)
        return [Chunk(self.opening, [units[i] for i in group]) for group in out]

    def whole(self) -> Chunk:
        return Chunk(self.opening, self.units(), whole=self)

    def care_text(self) -> str:
        """The packet's lines but its visit line and FILE headers, as ``visit_facts.care_on`` reads them."""
        out = [""]
        for b in self.blocks:
            out += [*b.head, *(x for p in b.pages for x in (p.mark(), *p.lines)), ""]
        return "\n".join(out)

    def to_json(self) -> dict[str, Any]:
        return {"opening": self.opening, "blocks": [
            {"file": b.file, "id": b.file_id, "head": list(b.head),
             "pages": [{"page": p.page, "lines": list(p.lines)} for p in b.pages]} for b in self.blocks]}  # fmt: skip

    @staticmethod
    def from_json(raw: dict[str, Any]) -> "Packet":
        blocks = tuple(
            Block(str(b["file"]), str(b["id"]), tuple(b["head"]),
                  tuple(Page(int(p["page"]), tuple(p["lines"])) for p in b["pages"]))
            for b in raw["blocks"]
        )  # fmt: skip
        return Packet(str(raw["opening"]), blocks)


class LegacyChunk:
    """A chunk of a packet kept as a text before 2026-12-10, read by the old reader exactly as then."""

    def __init__(self, text: str) -> None:
        self.text = text

    def page_texts(self) -> dict[tuple[str, int], str]:
        return _rd().page_texts(self.text)

    def pages(self) -> dict[str, set[int]]:
        return _rd().pages(self.text)

    def page_count(self) -> int:
        return sum(len(ps) for ps in self.pages().values())

    def resolve(self, name: Any) -> tuple[str, str] | None:
        said = str(name or "").strip()
        ids = {n: fid for _, n, fid in _rd().headers(self.text)}
        return (ids[said], said) if said in ids else None

    def on_pages(self, raw_rows: list[Any]) -> tuple[list[Any], int]:
        return _rd().on_pages(raw_rows, self.text)

    def rows_of(self, reply: dict[str, Any], label: str) -> tuple[list[Row], int]:
        return _rd().rows_of(reply, self.text, label)


class Legacy:
    """A packet kept as a text before 2026-12-10 (the module's last paragraph)."""

    def __init__(self, text: str) -> None:
        self._text = text

    def text(self) -> str:
        return self._text

    def chunks(self, most: int | None = None) -> list[LegacyChunk]:
        RD = _rd()
        return [LegacyChunk(t) for t in RD.chunks(self._text, RD.PAGES if most is None else most)]

    def whole(self) -> LegacyChunk:
        return LegacyChunk(self._text)

    def care_text(self) -> str:
        return "\n".join(x for x in self._text.splitlines() if not x.startswith("[visit ") and not _rd().headers(x))


AnyPacket = Packet | Legacy
AnyChunk = Chunk | LegacyChunk


def load(raw: Any) -> AnyPacket:
    """A kept packet: a structured one, or a text a job kept before 2026-12-10."""
    return Legacy(raw) if isinstance(raw, str) else Packet.from_json(raw)


def view(x: "str | AnyChunk") -> AnyChunk:
    """A chunk as the fact list reads it: a text (the old reader's, as the parity tests give one) or a chunk."""
    return LegacyChunk(x) if isinstance(x, str) else x


def view_packet(x: "str | AnyPacket") -> AnyPacket:
    return Legacy(x) if isinstance(x, str) else x


__all__ = ["AnyChunk", "AnyPacket", "Block", "Chunk", "Legacy", "LegacyChunk", "Packet", "Page", "even", "header",
           "load", "shown", "shown_name", "view", "view_packet"]  # fmt: skip
