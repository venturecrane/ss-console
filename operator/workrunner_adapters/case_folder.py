"""A read-only Doorway over one saved case folder, in the neutral shape of packs/law_ca/tests/cases/README.md.

It answers the read targets the law pack asks for (``matter``, ``parties``,
``files``, ``page_text``, ``page_image``, ``search``) the way a practice
system's adapter will on a seat. Nothing is filed in step 1b, so ``perform``
refuses: a rehearsal that tries to act is a fault, not a quiet success.

A page is ``pages/<n>.txt`` (a text layer), or a page with NO text layer:
``pages/<n>.png``, the rendered page of a real case (real_case.py), or
``pages/<n>.scan.txt`` in a fictional case, a careful reader's transcription
standing in for the picture. ``page_text`` returns None for either, and
``page_image`` returns the file's bytes.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from workrunner.ports.errors import NotSupported

SNIPPET_CHARS = 160
MAX_HITS = 50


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
            out.append({"id": d.name, **meta, "pages": self._page_count(d), "by_runner": False})
        return out

    def _page_path(self, file_id: str, page: int) -> tuple[Path, str]:
        """The page's file and its kind: ``text`` (a text layer), ``scan.txt`` or ``png`` (no text layer)."""
        folder = self.case_dir / "files" / file_id / "pages"
        if "/" in file_id or ".." in file_id or not folder.is_dir():
            raise KeyError(f"no file {file_id!r}")
        for kind, name in (("text", f"{page}.txt"), ("scan.txt", f"{page}.scan.txt"), ("png", f"{page}.png")):
            if (folder / name).is_file():
                return folder / name, kind
        raise KeyError(f"{file_id} has no page {page}")

    def _page_text(self, file_id: str, page: int) -> dict[str, Any]:
        path, kind = self._page_path(file_id, page)
        return {"text": path.read_text(encoding="utf-8") if kind == "text" else None}

    def _page_image(self, file_id: str, page: int) -> dict[str, Any]:
        """A scan's image: the rendered page of a real case, or a fictional case's transcription file."""
        path, kind = self._page_path(file_id, page)
        return {
            "data_b64": base64.b64encode(path.read_bytes()).decode("ascii"),
            "extension": "txt" if kind == "text" else kind,
        }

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
