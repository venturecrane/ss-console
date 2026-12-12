"""Code types what is already written: a drafter writes a mark, code writes the words, verbatim.

A drafting run was paying to retype text that already exists word for word (the 2026-12-11 teardown: the
writer retyped served requests that code then overwrote, jobs/drafting/served.py ``instruction`` and
response_owned.py on the seat). On this route the drafter writes only new sentences. Where a paragraph's
words already exist it writes a mark instead, alone in that paragraph or after its label, and code puts the
words there before any check reads the document:

- ``[[SERVED <n>]]``: request ``n`` of the served paper the document answers (its ``served`` in result.json:
  ``{"file", "pages"}``), copied from the matter's own pages as code read them (prepared.py
  ``requests_in``), byte for byte the same text served.txt shows;
- ``[[COPY <file> | <n>]]``: paragraph ``n`` of the firm's own base or finished example ``file`` (as
  library.txt numbers them): the firm's form text and its own phrases (an objection, a definition, a
  closing), word for word.

The paragraph keeps its own properties and the run's formatting (documents/revise/apply.py ``rewrite``, the
revision path's one paragraph writer). A mark code cannot fill (a number the paper does not have, a file the
library does not hold) stays in the text, and code_checks reads it as markup shown as text: the draft gets
its one code-written revision, then is held, never filed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.law_ca import wordxml
from packs.law_ca.documents import code_checks, prepared
from packs.law_ca.documents.revise import apply as apply_mod
from workrunner.api import Ctx

MARK = re.compile(r"\[\[\s*(SERVED|COPY)\s+([^\]]*?)\s*\]\]")
#: The library's paragraphs as the drafter reads them, in the prepared set: "<file> | <n>: <words>".
LIBRARY = "library.txt"


def _number(label: str) -> str:
    return label.rsplit("NO.", 1)[-1].strip()


def served_requests(ctx: Ctx, prep: dict[str, Any], served: Any) -> dict[str, str]:
    """Request number (as printed) -> its text verbatim, from the served paper's pages a document names."""
    if not isinstance(served, dict) or not isinstance(served.get("file"), str):
        return {}
    pages = {p for p in served.get("pages") or [] if isinstance(p, int) and not isinstance(p, bool)}
    texts = prepared.text_of(ctx, prep, served["file"])
    joined = "\n".join(t for (_f, p), t in sorted(texts.items(), key=lambda kv: kv[0][1]) if not pages or p in pages)
    out: dict[str, str] = {}
    for label, words in prepared.requests_in(joined):
        out.setdefault(_number(label), words)
    return out


def library_paragraphs(folders: list[Path]) -> dict[str, list[str]]:
    """Each base and example Word file by name -> its paragraphs with words, in order (numbered from 1)."""
    out: dict[str, list[str]] = {}
    for folder in folders:
        for path in sorted(folder.iterdir()) if folder.is_dir() else []:
            if path.suffix.lower() != ".docx" or path.name in out:
                continue
            paras = code_checks.paragraphs(path.read_bytes()) or []
            out[path.name] = [p for p in paras if p.strip()]
    return out


def library_text(paragraphs: dict[str, list[str]]) -> bytes:
    """library.txt: every paragraph the drafter may copy by pointer, one per line."""
    lines = [f"{name} | {n}: {text}" for name, paras in paragraphs.items() for n, text in enumerate(paras, 1)]
    return ("\n".join(lines) + "\n").encode()


def _filled(kind: str, what: str, requests: dict[str, str], library: dict[str, list[str]]) -> str | None:
    if kind == "SERVED":
        return requests.get(what.strip())
    name, _, n = what.rpartition("|")
    paras = library.get(name.strip())
    index = int(n) if n.strip().isdigit() else 0
    return paras[index - 1] if paras and 1 <= index <= len(paras) else None


def _paragraph(p_xml: str, fill: Callable[[str, str], str | None]) -> str:
    """One paragraph with every mark it shows filled; as it was when a mark cannot be filled."""
    text = wordxml.runs_text(p_xml)
    marks = list(MARK.finditer(text))
    if not marks:
        return p_xml
    words, at = [], marks[0].start()
    for m in marks:
        got = fill(m.group(1).upper(), m.group(2))
        if got is None:
            return p_xml  # left as written: code_checks holds a mark shown as text
        words.append(text[at : m.start()] + got)
        at = m.end()
    words.append(text[at:])
    try:
        return apply_mod.rewrite(p_xml, text[: marks[0].start()], "".join(words).lstrip())
    except apply_mod.ApplyError:
        return p_xml


def fill_docx(data: bytes, fill: Callable[[str, str], str | None]) -> bytes:
    """A Word file with every mark code can fill written in; the same bytes when it has none."""
    try:
        xml = wordxml.read_xml(data)
    except wordxml.WordError:
        return data
    if "[[" not in xml:
        return data
    out, at = [], 0
    for sp in wordxml.spans(xml, "w:p"):
        out.append(xml[at : sp.start])
        out.append(_paragraph(xml[sp.start : sp.end], fill))
        at = sp.end
    out.append(xml[at:])
    filled = "".join(out)
    return data if filled == xml else wordxml.with_xml(data, filled)


def documents(
    ctx: Ctx,
    docs: list[dict[str, Any]],
    listed: list[dict[str, Any]],
    prep: dict[str, Any],
    library: dict[str, list[str]],
    read: Callable[[dict[str, Any]], bytes],
) -> list[dict[str, Any]]:
    """Each made Word file with its marks filled, kept anew; one with nothing to fill is the same reference."""
    served = {d["file"]: d.get("served") for d in listed}
    out = []
    for d in docs:
        data = read(d) if str(d.get("name", "")).lower().endswith(".docx") else b""
        if not data:
            out.append(d)
            continue
        requests = served_requests(ctx, prep, served.get(d["name"]))
        made = fill_docx(data, lambda kind, what: _filled(kind, what, requests, library))
        out.append({**d, **dict(ctx.keep(d["name"], made))} if made != data else d)
    return out
