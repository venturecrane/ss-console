"""Every place the tasks bundle reads a PDF's text layer or downloads a firm's file.

Wave 5 moves every kind of work onto one reader and one downloader, in
``document_deliverables/matter_file/papers/``. This census fails when a module OUTSIDE that package reads a
PDF text layer, or calls the seat's ``fetch``, at a site that is not listed
here: each listed site is either recorded by a ``reader`` golden cell
(``cell: <cell prefix>``) or exempt for a stated reason. A new reader written
beside the one reader, or a seventh download site, fails here, so the count
can only fall.

What counts as a site, by the source's own syntax (``ast``):

* a PDF text read: a ``.get_text(...)`` or ``.extract_text(...)`` call in a
  module that imports ``pymupdf``, ``fitz`` or ``pypdf`` (opening a PDF and
  reading its text is how every reader here does it);
* a download: a ``.fetch(...)`` call on an expression that names a seat
  (``seat.fetch``, ``sr.seat.fetch``, ``self.seat.fetch``).

A site is ``<module path>::<enclosing function>``. A listed site
that no longer exists (moved into that folder) fails nothing: the census
holds new sites out; the concept ratchet (``scripts/sprawl/concepts.ts``)
holds the counts down.
"""

from __future__ import annotations

import ast
from pathlib import Path

from runner_sources import sources

#: The one reader and downloader wave 5 builds; nothing inside it is a site.
HOME = "document_deliverables/matter_file/papers"
PDF_LIBS = frozenset({"pymupdf", "fitz", "pypdf"})

_MOVES = "a whole-PDF reader of a firm's file; wave 5 PR R moves it onto the one reader"
#: site -> ``cell: <reader golden cell prefix>`` or the reason it is exempt.
SITES: dict[str, str] = {
    # ---- recorded by a reader cell -----------------------------------------------
    "text tasks/litigation/extract.py::pdf_text": "cell: lanes/litigation",
    "text tasks/negotiation/text.py::pdf_text": "cell: lanes/negotiation_workspace",
    # ---- exempt, each for its reason ---------------------------------------------
    "fetch tasks/proof/readback.py::remote_sha": "reads back, by id, a file SMD just filed; not a firm's file",
    "text tasks/litigation/extract.py::extract_cached": (
        "TextCache.get_text, the litigation store's own method by that name; it reads no PDF"
    ),
    "text tasks/medchron/gates/foreign_identity.py::pdf_text": _MOVES,
    "text tasks/drafting/page_limits.py::_page_lines": "measures the draft SMD rendered against a page limit; not a firm's file",
    "text tasks/litigation/printout.py::_lay": "lays out the printout SMD builds; not a firm's file",
    "text tasks/litigation/printout.py::text_of": "reads back the printout SMD built; not a firm's file",
}


def _imports_pdf(tree: ast.AST) -> bool:
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] in PDF_LIBS for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in PDF_LIBS:
            return True
    return False


def census(files: dict[str, Path]) -> set[str]:
    """Every site in the bundle outside the one reader's folder."""
    found: set[str] = set()
    for rel, path in files.items():
        if rel.startswith(f"{HOME}/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        pdf = _imports_pdf(tree)
        stack: list[str] = []

        class Visit(ast.NodeVisitor):
            def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
                stack.append(node.name)
                self.generic_visit(node)
                stack.pop()

            visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

            def visit_Call(self, node: ast.Call) -> None:
                f = node.func
                where = f"{rel}::{stack[-1] if stack else '<module>'}"
                if isinstance(f, ast.Attribute):
                    if pdf and f.attr in ("get_text", "extract_text"):
                        found.add(f"text {where}")
                    if f.attr == "fetch" and "seat" in ast.unparse(f.value).lower():
                        found.add(f"fetch {where}")
                self.generic_visit(node)

        Visit().visit(tree)
    return found


def test_every_pdf_text_read_and_download_outside_the_one_reader_is_a_cell_or_named():
    new = sorted(census(sources()) - set(SITES))
    assert not new, (
        f"a PDF text read or a seat.fetch outside {HOME}/ that no reader cell records and no exemption names: "
        f"{new}. Read through {HOME}/ (wave 5), or record it in a reader cell and list it here."
    )


def test_each_listed_cell_is_one_the_reader_family_records():
    import test_reader_goldens

    cells = set(test_reader_goldens.CELLS)
    for site, why in SITES.items():
        if why.startswith("cell: "):
            prefix = why.removeprefix("cell: ")
            assert any(c == prefix or c.startswith(prefix + "/") for c in cells), f"{site}: no cell {prefix}"
        else:
            assert len(why) > 30, f"{site}: an exemption says why"


def test_the_census_finds_a_site_it_was_never_told_about(tmp_path: Path):
    """FALSIFIER: a module that opens a PDF and reads its text, and one that
    downloads through the seat, are both found, in the runner and in a folder shipped beside it; the one reader's
    folder is not looked in."""
    beside = "document_deliverables/matter_file/stages"
    for folder in ("tasks/lane", beside, HOME):
        (tmp_path / folder).mkdir(parents=True)
    reader = "import pymupdf\n\ndef read(p):\n    return [pg.get_text() for pg in pymupdf.open(p)]\n"
    (tmp_path / "tasks/lane/reader.py").write_text(reader, encoding="utf-8")
    (tmp_path / beside / "pull.py").write_text(
        "def pull(sr, u, d):\n    return sr.seat.fetch(u, d, None)\n", encoding="utf-8"
    )
    (tmp_path / HOME / "pdf.py").write_text(reader, encoding="utf-8")
    files = {p.relative_to(tmp_path).as_posix(): p for p in tmp_path.rglob("*.py")}
    assert census(files) == {"text tasks/lane/reader.py::read", f"fetch {beside}/pull.py::pull"}
