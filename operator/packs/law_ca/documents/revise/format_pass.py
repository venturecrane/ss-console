"""The formatting pass of the revision path (flow.py): which documents a request about formatting names, the
firm's examples each is written to, and each one written again and proven (formatting.py).

Split from flow.py (its 500-line ceiling): the revision path calls ``split`` on what ``named.pin`` read,
``formatted_only`` when the request asks for formatting and nothing else (a request that also names a part to
change is held before it reaches here, named.py). ``copied`` is the firm's examples for a kind held to strict.py's rule,
the one answer the first draft's writer and checks take.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.documents import format_check, format_strict, reference
from packs.law_ca.documents.revise import exhibits, firm_copy, format_answer, format_reads, formatting, named, units
from packs.law_ca.documents.revise.format_decided import Asked
from workrunner.api import Ctx, Done, NeedHelp, Outcome


def copied(ctx: Ctx, kind_dir: Path) -> reference.References | None:
    """The firm's examples for a kind held to strict.py's rule, answered per document (reference.py, the one
    answer the first draft's writer and checks take), None otherwise."""
    if not format_strict.held(kind_dir):
        return None
    try:
        folder = Path(str(ctx.read("examples", {"matter": str(ctx.inputs()["matter"])})["path"]))
    except Exception:  # noqa: BLE001 - a refused read: no example, so no copy and no gate, as a first draft
        return None
    examples = format_check.references(folder)
    return reference.References(examples, held=True) if format_strict.readable(examples) else None


def split(pinned: list[named.Target]) -> tuple[list[named.Target], set[str]]:
    """(the targets that change words, the documents whose formatting is written again)."""
    return [t for t in pinned if t.unit != formatting.FORMAT], {t.file for t in pinned if t.unit == formatting.FORMAT}


def references(ctx: Ctx, kind_dir: Path) -> reference.References | None:
    """The firm's examples the first draft was written to, answered per document (reference.py): a held kind's
    as strict.py's rule copies them (``copied``), any other's by the format check's values."""
    if format_strict.held(kind_dir):
        return copied(ctx, kind_dir)
    try:
        folder = Path(str(ctx.read("examples", {"matter": str(ctx.inputs()["matter"])})["path"]))
    except Exception:  # noqa: BLE001 - a refused read: no example to take the formatting from (formatting.py holds)
        return None
    examples = format_check.references(folder)
    return reference.References(examples, held=False) if examples else None


#: The delivery roles a formatting revision writes: a draft, or a file whose delivery says no role.
DRAFTS = ("", "draft")


def formatted(
    ctx: Ctx, kind_dir: Path, documents: dict[str, bytes], formats: set[str], asks: list[Asked]
) -> tuple[list[dict[str, Any]], dict[str, list[str]]] | NeedHelp:
    """Each delivered document in ``formats`` written again in the firm's formatting, with what the request asked
    on the part it named, and proven (formatting.py), kept as a new version of it; one already so is left out.
    Also each document's note codes of what was applied as asked. Only a draft is formatted: a file its delivery
    recorded under another role (attorney notes, an exhibit, an index of exhibits) keeps its own formatting. On
    the seat every delivered file carries its role, a draft's "draft" (seat_revise.py ``roles_of``): skipping
    every file with any role skipped every document there (review of #4626)."""
    refs = references(ctx, kind_dir)
    roles = exhibits.deliveries(ctx, str(ctx.inputs()["matter"]))
    out: list[dict[str, Any]] = []
    applied: dict[str, list[str]] = {}
    landed: set[Asked] = set()
    restores: list[str] = []
    for name in sorted(n for n in formats if n in documents and roles.get(n, {}).get("role", "") in DRAFTS):
        data = documents[name]
        kind = named.set_type_of(name, units.read(data)) if any(a.set for a in asks) else None
        mine = [a for a in asks if not a.set or a.set == kind]  # a set's ask on that set's files only
        try:
            done = formatting.reformat(name, data, refs.of(data) if refs is not None else None, mine)
        except formatting.Held as exc:
            return NeedHelp(exc.code, tried=exc.why[:300])
        landed |= {a for a in mine if a not in done.absent}
        restores += [done.restore] if done.restore else []
        if done.data is not None:
            out.append({**dict(ctx.keep(name, done.data)), "revises": name})
            applied[name] = done.notes
    if restores:  # why a paragraph kept XML rewritten with no change of look, as codes (format_effect.restored)
        ctx.save({"format_restore": restores})
    missing = [a for a in asks if a not in landed]
    if missing:  # asked of a part no document has: the instruction cannot be followed, never silently dropped
        said = ", ".join(f"{a.set or a.part}_{a.prop}=absent" for a in missing)
        return NeedHelp(format_check.CODE, tried=f"asked_part_in_no_document:{said}"[:300])
    return out, applied


def note(ctx: Ctx, kind_dir: Path, applied: dict[str, list[str]]) -> dict[str, Any] | None:
    """The note beside the documents saying what was applied as asked, each line a fixed sentence of the kind's
    notes.toml under its document's name: added at the end of the firm's own note (a new version of it), else a
    note of its own. None when nothing was applied as asked."""
    from packs.law_ca.discovery import companion
    from packs.law_ca.wordxml import read_xml, with_xml

    from packs.law_ca.documents.job import notes_of

    sentences = notes_of(kind_dir)
    lines: list[tuple[str, bool]] = []
    for name in sorted(applied):
        said = [sentences[c] for c in dict.fromkeys(applied[name]) if c in sentences]
        lines += [(name, True), *((s, False) for s in said)] if said else []
    if not lines:
        return None
    matter = {"matter": str(ctx.inputs()["matter"])}
    path = Path(str(ctx.read("delivered", matter)["path"])) / companion.NAME
    try:
        came = ctx.read(exhibits.DELIVERIES, matter)
    except Exception:  # noqa: BLE001 - a Doorway with no such read names no deleted note
        came = None
    if not path.is_file() or firm_copy.is_gone(came, companion.NAME):  # a note the firm deleted: one of its own
        return dict(ctx.keep(companion.NAME, companion.plain([(companion.TITLE, True), *lines])))
    xml = read_xml(path.read_bytes())
    added = "".join(companion._paragraph(text, bold=bold) for text, bold in lines)
    at = xml.rfind("<w:sectPr") if "<w:sectPr" in xml else xml.rfind("</w:body>")
    data = with_xml(path.read_bytes(), xml[:at] + added + xml[at:])
    return {**dict(ctx.keep(companion.NAME, data)), "revises": companion.NAME}


def formatted_only(
    ctx: Ctx,
    kind_dir: Path,
    documents: dict[str, bytes],
    formats: set[str],
    every: list[named.Target],
    asks: list[Asked],
) -> Outcome:
    """A revision that asks for formatting and nothing else: each document written again by code, no paid run,
    nothing for the check to judge (no change of words). One already as asked is never filed again: with none
    to file, the job answers the firm in fixed words and files nothing (format_answer.py)."""
    got = formatted(ctx, kind_dir, documents, formats, asks)
    if isinstance(got, NeedHelp):
        return got
    out, applied = got
    if not out:  # every document already as asked, proven: the firm is told so, nothing filed (format_answer.py)
        return Done(format_answer.done(every, asks))
    told = note(ctx, kind_dir, applied)
    out = [*out, told] if told is not None else out
    return Done(
        {
            "revision": True,
            "result": {"documents": [{"file": d["name"]} for d in out]},
            "documents": out,
            "changes": [],
            "proof": [{"file": d["name"], "proven": True} for d in out],
            "touched": [],
            "pinned": [{"file": t.file, "unit": t.unit, "part": t.part, "may_keep": t.may_keep} for t in every],
            "usage_micros": 0,
            "prepared": {},
        }
    )


def by_reads(ctx: Ctx, kind_dir: Path, documents: dict[str, bytes], docs: dict[str, Any], ask: str) -> Outcome:
    """A request with a formatting word: two reads decide whether it asks for formatting and nothing else
    (format_reads.py). If they agree it does, each ask asked of a set is written on that set's files only, and an
    ask of no set on every delivered file, each on the part it names (formatted_only); else the request is held
    exactly as the revise path always held it (named.py), the reads' reason kept as a code."""
    types = tuple(sorted({t for f, u in docs.items() if (t := named.set_type_of(f, u))}))
    decided = format_reads.decide(ctx, ask, types)
    if not decided.formatting_only:
        ctx.save({"format_read": decided.why})
        return NeedHelp(named.NOT_PINNED, tried=named.FORMATTING_REFUSED)
    asks = [Asked(a.prop, a.value, "whole", a.part) if a.part in types else a for a in decided.asks]
    sets = {a.set for a in asks}
    # a set's ask re-renders that set's files; an ask of no set reaches every delivered file
    files = set(documents) if "" in sets else {f for f, u in docs.items() if named.set_type_of(f, u) in sets}
    every = formatting.targets(docs, files)
    return formatted_only(ctx, kind_dir, documents, {t.file for t in every}, every, asks)


__all__ = ["by_reads", "copied", "formatted", "formatted_only", "references", "split"]
