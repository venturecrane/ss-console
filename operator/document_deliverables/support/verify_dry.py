"""The dry count of the independent reader (result_verify.py), at $0: what ``check`` would read on a row, as counts.

    python -m document_deliverables.support.result_verify dry <row home> --result <result.json> [--key <key file>]

No model call and no file written. Prints the documents, paragraphs read, statements (valued and riders) and the
kinds of value they carry, how they were placed (by a claim, or nowhere), the distinct pages with saved text
and without, the calls reader A would make (reader B makes at most as many) and their projected most, and the
picture pages (verify_pictures.py): how many of the placed pages, of which kind (the lead's own reading only, no
text, a thin text layer over a scan), how many could not be shown, and their calls. A row whose
sources were removed (a delivered row past its keeping) prints ``sources gone``, never a pass.

``--key``: a workspace-only JSONL file of hand corrections, one object per line (``file``, ``counted_as`` a
python-docx locator, 0-based: ``doc.paragraphs[i]`` or ``doc.tables[t].rows[r].cells[c]``, ``kind``,
``source_file`` holding the matter file's id and name, ``page``). Only ``wrong_fact`` lines are read; for each it
prints its line number and yes/no for: located in the document, extracted as a statement, placed, and its source
page among that statement's places. No words are printed.
"""

from __future__ import annotations

import argparse
import io
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from document_deliverables.support import result_verify as rv
from document_deliverables.support import verify_reader
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.result_cites import Saved

_KINDS = {"c": "amount", "d": "date", "n": "number", "w": "name", "t": "code"}
_PARA = re.compile(r"doc\.paragraphs\[(\d+)\]")
_CELL = re.compile(r"doc\.tables\[(\d+)\]\.rows\[(\d+)\]\.cells\[(\d+)\]")
YES = {True: "yes", False: "no"}


def gone(home: Path) -> bool:
    return not any((home / d).is_dir() for d in ("prepared", "pages", "inputs"))


def _row(home: Path) -> dict[str, Any]:
    try:
        got = json.loads((home / "row.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def located(data: bytes, counted_as: str) -> str | None:
    """The text python-docx gives at ``counted_as`` (merged cells once a row), or None where nothing is there."""
    import docx  # pyright: ignore[reportMissingImports] - python-docx, in the task runner's venv

    try:
        doc = docx.Document(io.BytesIO(data))
        if m := _PARA.fullmatch(counted_as.strip()):
            return doc.paragraphs[int(m.group(1))].text
        if m := _CELL.fullmatch(counted_as.strip()):
            cells, seen = [], set()
            for c in doc.tables[int(m.group(1))].rows[int(m.group(2))].cells:
                if id(c._tc) not in seen:
                    seen.add(id(c._tc))
                    cells.append(c)
            return cells[int(m.group(3))].text
    except (IndexError, ValueError, KeyError):
        return None
    return None


def key_lines(text: str) -> tuple[list[tuple[int, dict[str, Any]]], int, int]:
    """(each wrong_fact line with its number, lines of another kind, lines that do not parse)."""
    out, other, bad = [], 0, 0
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(item, dict) or not isinstance(item.get("counted_as"), str):
            bad += 1
        elif item.get("kind") != "wrong_fact":
            other += 1
        else:
            out.append((n, item))
    return out, other, bad


def _same_source(place: vs.Place, source_file: str, alias: dict[str, str]) -> bool:
    names = {k for k, v in alias.items() if v == place.source} | {place.source}
    return any(n and n in source_file for n in names)


def keyed(pl: rv.Plan, files: Sequence[Any], lines: list[tuple[int, dict[str, Any]]],
          alias: dict[str, str]) -> list[str]:  # fmt: skip
    """One line per key line: located, extracted, placed, and its page among the places (module doc)."""
    data = {f.name: f.data for f in files}
    out = []
    for n, k in lines:
        name = str(k.get("file") or "")
        text = located(data[name], str(k["counted_as"])) if name in data else None
        where = vs.flat(text or "")
        mine = [i for d in pl.docs if d.name == name for i in [*d.items, *d.loose]
                if where and (vs.flat(i.st.text) in where or where in vs.flat(i.st.text))]  # fmt: skip
        source = str(k.get("source_file") or "")
        page = any(_same_source(p, source, alias) and p.page == k.get("page") for i in mine for p in i.places)
        out.append(f"key {n} located {YES[bool(where)]} extracted {YES[bool(mine)]} "
                   f"placed {YES[any(i.places for i in mine)]} page {YES[page]}")  # fmt: skip
    return out


def _kinds(every: list[rv.Item]) -> str:
    kinds = dict.fromkeys([*_KINDS.values(), "quote"], 0)
    for i in every:
        for k in {_KINDS[t] for t, _v in vs.keys(i.st.text)} | ({"quote"} if vs.quotes(i.st.text) else set()):
            kinds[k] += 1
    return "kinds " + " ".join(f"{k} {n}" for k, n in kinds.items())


def _pictures(home: Path, saved: Saved, pl: rv.Plan, seen: set[tuple[str, int]]) -> list[str]:
    """The picture pages (verify_pictures.py) as counts: which kind, which could not be shown, the calls they take."""
    from document_deliverables.support import verify_pictures as vp

    c = pl.counts
    calls = sum(1 for d in pl.docs for p, _i in rv.chunks(d, pl.shown) if vp.is_token(rv.text_at(pl.shown, p)))
    return [f"picture_pages {sum(len(p.at) for p in pl.pictures.values())} of {len(seen)} placed "
            f"(lead_only {c.get('lead_only', 0)} blank {c.get('blank', 0)} thin_layer {c.get('thin_layer', 0)})",
            f"no_source_file {c.get('no_source_file', 0)} unrendered {c.get('unrendered', 0)} non_pdf {c.get('non_pdf', 0)}",
            f"picture_calls a {calls}"]  # fmt: skip


def dry(home: Path, result: dict[str, Any], key: str = "") -> list[str]:
    """What result_verify ``check`` would read, as counts (module doc)."""
    from document_deliverables.support import result_bar
    from document_deliverables.support import result_check as rc

    if gone(home):
        return ["sources gone"]
    row, prep = _row(home), rc.prepared(home)
    try:
        files, _found = rc.resolve(home, row, result, prep, str(row.get("id") or home.name), replay=True)
    except (OSError, KeyError, TypeError, ValueError):
        return ["sources gone"]
    saved = Saved(home, prep)
    good = rc._cited(result, saved)[1]
    bases = result_bar.check(home, row, result, files, replay=False)[2]
    pl = rv.plan(home, row, files, saved, good, bases)
    pl.docs_open.close()  # nothing is drawn by the dry count: the files the plan opened are closed at once
    every = [i for d in pl.docs for i in [*d.items, *d.loose]]
    placed = [i for d in pl.docs for i in d.items if i.st.valued]
    seen = {(p.source, p.page) for d in pl.docs for i in d.items for p in i.places}
    with_text = sum(1 for s, n in seen if rv.text_at(pl.pages, vs.Place(s, n, "")).strip())
    calls = sum(len(rv.chunks(d, pl.shown)) for d in pl.docs)
    try:
        cost = f"{rv.projected(rv.Cache(home), verify_reader.models(), pl):.4f}"
    except Exception:  # noqa: BLE001 - the price table or model names unread: the count says so, never a guess
        cost = "unknown"
    out = [f"documents {len(pl.docs)}", f"paragraphs {pl.paragraphs}",
           f"statements {sum(i.st.valued for i in every)} riders {sum(not i.st.valued for i in every)}", _kinds(every),
           f"placed claimed {len(placed)} "
           f"unplaced {sum(i.st.valued for d in pl.docs for i in d.loose)}",
           f"pages with_text {with_text} without {len(seen) - with_text}",
           f"page_calls a {calls} b_at_most {calls}", f"projected_usd {cost}", *_pictures(home, saved, pl, seen)]  # fmt: skip
    from document_deliverables.support import verify_found

    loose = rv.unsourced(home, row, result, files, saved, good, bases, pl)
    out += [f"facts_cited_by_name_only paragraphs {sum(f['code'] == 'fact_cited_by_name_only' for f in loose)}"]
    loose = [f for f in loose if f["code"] == "amount_has_no_source"]
    out += [f"amounts_without_source paragraphs {len(loose)} whole_record {YES[verify_found.complete(saved, pl.pages)]} "
            f"found {sum(any(p.how == 'found' for p in i.places) for i in every)}"]  # fmt: skip
    if key:
        lines, other, bad = key_lines(key)
        out += [f"key lines {len(lines)} other_kinds {other} unreadable {bad}"]
        out += keyed(pl, files, lines, rv.sources(home, saved)[1])
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.result_verify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry")
    d.add_argument("home")
    d.add_argument("--result", required=True)
    d.add_argument("--key", default="")
    a = ap.parse_args(argv)
    try:
        result = json.loads(Path(a.result).read_text(encoding="utf-8"))
        key = Path(a.key).read_text(encoding="utf-8") if a.key else ""
    except (OSError, ValueError):
        print("result or key unreadable")
        return 2
    lines = dry(Path(a.home), result if isinstance(result, dict) else {}, key)
    print("\n".join(lines))
    return 1 if lines == ["sources gone"] else 0


__all__ = ["dry", "key_lines", "keyed", "located", "main"]
