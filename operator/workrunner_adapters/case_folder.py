"""A read-only Doorway over one saved case folder, in the neutral shape of packs/law_ca/tests/cases/README.md.

It answers the read targets the law pack asks for (``matter``, ``parties``,
``files``, ``page_text``, ``page_image``, ``search``) the way a practice
system's adapter will on a seat. Nothing is filed in step 1b, so ``perform``
refuses: a rehearsal that tries to act is a fault, not a quiet success.

A page is ``pages/<n>.txt`` (a text layer), or a page with NO text layer:
``pages/<n>.scan``, an empty marker in a case built from real papers
(real_case.py), ``pages/<n>.png`` in a case built before the marker, or
``pages/<n>.scan.txt`` in a fictional case, a careful reader's transcription
standing in for the picture. ``page_text`` returns None for each of them.

``page_image`` works for ANY page, because a form's checked boxes are drawn
marks that only the image shows: a real case keeps its source PDF as
``files/<id>/source.pdf`` and the page is rendered from it when asked
(pymupdf imported inside the call, so this module imports with the standard
library alone); otherwise the page's own file is the image.

The listing carries each file's ``sha256`` (of its source PDF, else of its
pages), so the same bytes filed twice can be known as one paper.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from workrunner.ports.errors import NotSupported

SNIPPET_CHARS = 160
MAX_HITS = 50
RENDER_DPI = 150
SOURCE_PDF = "source.pdf"


class CaseFolderDoorway:
    def __init__(self, case_dir: Path | str) -> None:
        self.case_dir = Path(case_dir)
        self.case = json.loads((self.case_dir / "case.json").read_text(encoding="utf-8"))

    # -- the read side ---------------------------------------------------------------------------

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if query.get("matter") != self.case["matter"]:
            raise KeyError(f"this case folder holds matter {self.case['matter']}, not {query.get('matter')}")
        handlers = {
            "matter": lambda: {"matter": self.case["matter"], "our_client": self.case["our_client"]},
            "parties": lambda: [dict(p) for p in self.case["parties"]],
            "files": self._files,
            "page_text": lambda: self._page_text(str(query["file"]), int(query["page"])),
            "page_image": lambda: self._page_image(str(query["file"]), int(query["page"])),
            "search": lambda: self._search(str(query["text"])),
        }
        if target not in handlers:
            raise KeyError(f"no read target {target!r}")
        return handlers[target]()

    def _file_dirs(self) -> list[Path]:
        return sorted(d for d in (self.case_dir / "files").iterdir() if d.is_dir())

    def _page_count(self, file_dir: Path) -> int:
        return len({p.name.split(".")[0] for p in (file_dir / "pages").iterdir() if p.is_file()})

    def _files(self) -> list[dict[str, Any]]:
        out = []
        for d in self._file_dirs():
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            out.append({"id": d.name, **meta, "pages": self._page_count(d), "sha256": _digest(d), "by_runner": False})
        return out

    def _page_path(self, file_id: str, page: int) -> tuple[Path, str]:
        """The page's file and its kind: ``text`` (a text layer), ``scan.txt`` or ``png`` (no text layer)."""
        folder = self.case_dir / "files" / file_id / "pages"
        if "/" in file_id or ".." in file_id or not folder.is_dir():
            raise KeyError(f"no file {file_id!r}")
        kinds = (
            ("text", f"{page}.txt"),
            ("scan", f"{page}.scan"),
            ("scan.txt", f"{page}.scan.txt"),
            ("png", f"{page}.png"),
        )
        for kind, name in kinds:
            if (folder / name).is_file():
                return folder / name, kind
        raise KeyError(f"{file_id} has no page {page}")

    def _page_text(self, file_id: str, page: int) -> dict[str, Any]:
        path, kind = self._page_path(file_id, page)
        return {"text": path.read_text(encoding="utf-8") if kind == "text" else None}

    def _page_image(self, file_id: str, page: int) -> dict[str, Any]:
        """Any page as an image: rendered from the source PDF when the case keeps one, else the page's own file."""
        path, kind = self._page_path(file_id, page)
        source = self.case_dir / "files" / file_id / SOURCE_PDF
        if source.is_file():
            data, kind = _render(source, page), "png"
        elif kind == "scan":
            raise KeyError(f"{file_id} page {page} has no text layer and the case keeps no source to render")
        else:
            data = path.read_bytes()
        return {"data_b64": base64.b64encode(data).decode("ascii"), "extension": "txt" if kind == "text" else kind}

    def _search(self, text: str) -> list[dict[str, Any]]:
        """Case-insensitive search over the text layers only (a scan has none), whitespace collapsed."""
        wanted = " ".join(text.casefold().split())
        hits: list[dict[str, Any]] = []
        for d in self._file_dirs():
            for path in sorted((d / "pages").glob("*.txt"), key=lambda p: int(p.name.split(".")[0])):
                if path.name.endswith(".scan.txt"):
                    continue
                flat = " ".join(path.read_text(encoding="utf-8").split())
                at = flat.casefold().find(wanted)
                if at >= 0:
                    snippet = flat[max(0, at - 40) : at + SNIPPET_CHARS]
                    hits.append({"file": d.name, "page": int(path.name.split(".")[0]), "snippet": snippet})
                if len(hits) >= MAX_HITS:
                    return hits
        return hits

    # -- the act side: nothing is filed in step 1b -----------------------------------------------

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotSupported(f"the case-folder Doorway files nothing in step 1b (asked to {verb})")

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        raise NotSupported("the case-folder Doorway files nothing in step 1b")

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        raise NotSupported("the case-folder Doorway files nothing in step 1b")


def _render(source: Path, page: int) -> bytes:
    import pymupdf  # pyright: ignore[reportMissingImports] - here, not at the top: CI imports this module without it

    with pymupdf.open(source) as doc:
        return doc[page - 1].get_pixmap(dpi=RENDER_DPI, colorspace=pymupdf.csGRAY).tobytes("png")


def _digest(file_dir: Path) -> str:
    source = file_dir / SOURCE_PDF
    if source.is_file():
        return hashlib.sha256(source.read_bytes()).hexdigest()
    h = hashlib.sha256()
    for path in sorted((file_dir / "pages").iterdir()):
        h.update(path.name.encode() + b"\0" + path.read_bytes())
    return h.hexdigest()
