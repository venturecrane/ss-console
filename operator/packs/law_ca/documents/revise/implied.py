"""What a revision changes that no one asked for in words, made by code only, never the agent: a new exhibit's
label, file and index line, and the document's own statement of how many items it has after an append.

Each is narrow on purpose (review 2026-12-07): where the firm's document says it in a way code does not change
exactly, the job is held for SMD (``revise_unproven``) rather than written approximately.

EXHIBITS. A new exhibit takes the label after the delivered ones in their own scheme (letters after a first
draft's lettered exhibits, numbers after numbers: discovery/exhibits.py ``next_label``), its name and its
index lines in the first draft's form (``exhibit_name``, ``exhibit_lines``), and the propose run is told that
label before it writes any text naming it. The index lines go after the index's last line on the document
whose change asked for the exhibit; the index's own lines are never rewritten. An index kept in a table, or
whose lines are not its paragraphs, is held: code adds no rows. A changed text that newly names an exhibit
label neither delivered nor made by this revision is refused (``unmade``).

COUNTS. After an append, each statement outside the items of how many there are ("this set contains 35 special
interrogatories", "35 (thirty-five)") is made the new count when every such statement in that paragraph is the
old count in figures. One in words, or a different count beside it ("10 ..., for a total of 45"), is held.
A set of special interrogatories or requests for admission past the statutory limit with no declaration for
additional discovery is held.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import exhibits as labelling
from packs.law_ca.documents import code_checks, propounded
from packs.law_ca.documents.revise import apply as apply_mod
from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import exhibits, named, pairing
from workrunner.api import Ctx, NeedHelp

_NOUN = r"(?:special\s+|form\s+)?(?:interrogator(?:y|ies)|requests?|questions?|items?)\b"
_WORDS = "|".join(sorted((w for w in named._COUNT if w not in ("a", "an", "another")), key=len, reverse=True))
#: A statement of a count before an item noun: a figure, in parentheses or not ("35", "(35)"), or a number
#: in words with or without its figure ("thirty-five (35)"); "hundred" is matched so that it holds.
_STATED = re.compile(
    rf"(?i)(?<![\w.$])(?:(?P<words>(?:{_WORDS})(?:\s+hundred)?)(?:\s+\((?P<paren>\d{{1,4}})\))?"
    rf"|\(?(?P<fig>\d{{1,4}})\)?)(?=\s*{_NOUN})"
)
#: A count from one to fifty in words, hyphenated as a firm writes it ("thirty-seven").
_SPELLED = {n: w for w, n in named._COUNT.items() if w not in ("a", "an", "another") and " " not in w}


def plan(folder: Path) -> tuple[list[str], str]:
    """The delivered exhibits' names and the label a new one takes."""
    names = sorted(exhibits.delivered_exhibits(folder))
    return names, labelling.next_label(names)


def plan_text(names: list[str], label: str) -> str:
    """What the propose run is told for an exhibit target."""
    have = "; ".join(names) if names else "none"
    then = labelling.next_label([*names, labelling.exhibit_name(label, "next")])
    return (
        f"Exhibits the firm has: {have}. New exhibits code cuts for you are lettered in the order the request names "
        f"them: the first is Exhibit {label}, the next Exhibit {then}, and so on. Name each so in any text you "
        'change, and give each a "title" if the firm\'s index titles its exhibits.'
    )


def responses(p: ch.Proposed) -> list[str]:
    """The item numbers of the responses that produce from a new exhibit, as the propose run paired them
    (changes.py admits each only where the request names that item): the index says what it answers."""
    return [str(n) for n in p.raw.get("responses") or []]


def cut(
    ctx: Ctx, changes: list[ch.Proposed], folder: Path, docs: dict[str, Any], request: str
) -> tuple[list[dict[str, Any]], list[str], dict[str, list[str]], set[str]] | NeedHelp:
    """Every exhibit the changes ask for, cut by code (exhibits.py), in the changes' order: (the exhibits made,
    the delivered exhibits touched, each document's new index lines, every label an exhibit now has)."""
    names = sorted(exhibits.delivered_exhibits(folder))
    known = set(labelling.referenced(names))
    made: list[dict[str, Any]] = []
    touched: list[str] = []
    lines: dict[str, list[str]] = {}
    matter = str(ctx.inputs()["matter"])
    for p in changes:
        label = "" if p.raw.get("exhibit") else labelling.next_label(names)
        got = exhibits.make(ctx, matter, p.raw, folder, label)
        touched += got["touched"]
        if got["stop"]:
            return NeedHelp(got["stop"], tried=f"change {p.n}: the exhibit it asks for")
        made += [{**e, "change": p.n} for e in got["exhibits"]]
        new = [e for e in got["exhibits"] if not e.get("revises")]
        if new:
            pages = sorted({n for e in new for n in e["pages"]})
            documents = [(str(new[0]["file"]), pages)]
            lines.setdefault(p.file, []).extend(
                labelling.exhibit_lines(label, str(new[0]["title"]), responses(p), documents)
            )
            names += [e["name"] for e in new]
            known.add(labelling.label(label))
    return made, touched, lines, known


def index_change(units: Any, name: str, extra: list[str]) -> apply_mod.Change | NeedHelp:
    """The document's index with the new exhibits' lines after its own; held where code cannot add exactly."""
    index = units.unit("exhibit_index")
    if index is None:
        return NeedHelp(ch.UNPROVEN, tried=f"{name} has no index of exhibits for the new exhibit's line")
    region = units.region("exhibit_index")
    old = str(index.parts.get("whole", "")).rstrip()
    if "<w:tbl" in units.xml[region.start : region.end] or len(old.splitlines()) != len(
        units.pieces("exhibit_index", "whole")
    ):
        return NeedHelp(ch.UNPROVEN, tried=f"{name}'s index of exhibits is a table; code adds no rows to it")
    return apply_mod.Change("exhibit_index", "whole", "replace", "\n".join([old, *extra]) if old else "\n".join(extra))


def misnamed(admitted: list[ch.Proposed], folder: Path, request: str) -> str | None:
    """A response whose changed text does not name every new exhibit paired to it, or names a new exhibit
    not paired to it; or a paired response with no changed text; or None. New exhibits take the next labels
    in the changes' order (``cut``); the propose run pairs each with its responses and code checks the pairing
    (review 2026-12-07, third read: two exhibits, both responses said "See Exhibit A", and the response for
    the second was filed pointing at the first)."""
    new = pairing.ordered([p for p in admitted if p.kind == "exhibit_add" and pairing.is_new(p.raw)], request)
    labels = labelling.next_labels(sorted(exhibits.delivered_exhibits(folder)), len(new))
    paired: dict[tuple[str, str], set[str]] = {}
    for p, label in zip(new, labels):
        for n in responses(p):
            paired.setdefault((p.file, f"item:{n}"), set()).add(label)
    texts = {(q.file, q.target): q for q in admitted if q.kind != "exhibit_add"}
    for (file, target), want in sorted(paired.items()):
        if (file, target) not in texts:
            return f"the new Exhibit {min(want)} is paired with {target} of {file}, which no change revises"
    for (file, target), q in texts.items():
        want = paired.get((file, target), set())
        said = {x for x in labels if labelling.names(q.text, x)}
        if said != want:
            return (
                f"change {q.n}: it names new exhibits {', '.join(sorted(said)) or 'none'}, and the exhibits "
                f"paired with it are {', '.join(sorted(want)) or 'none'}"
            )
    return None


def exhibit_rows(changes: list[ch.Proposed], made: list[dict[str, Any]], docs: dict[str, Any]) -> list[dict[str, Any]]:
    """The checker's row for each exhibit change, in plain words: its letter, pages and file, the responses it
    is attached to and the request's words for it, and the cut exhibit itself (``exhibit_file``, laid out
    under exhibits/ for the checker to open and judge from its pages; review 2026-12-07)."""
    rows = []
    for p in changes:
        source = p.raw.get("source") or {}
        pages = ", ".join(str(x) for x in source.get("pages") or [])
        shown = labelling.shown(str(source.get("file") or ""))
        row: dict[str, Any] = {**ch.as_json(p), "id": p.n, "before": ""}
        cut = next((e for e in made if e.get("change") == p.n and not e.get("revises")), None)
        if pairing.is_new(p.raw) and cut is not None:
            units = docs.get(p.file)
            said = units.caption("title") if units is not None else None
            doc = str(said.parts.get("whole", "")) if said is not None else p.file
            opened = f"exhibits/{cut['name']}"
            row["after"] = (
                f"Exhibit {cut['label']}: pages {pages} of {shown}, attached to the response No. "
                f"{', '.join(responses(p))} of {doc}, for the request's words {str(p.raw.get('thing') or '')!r}. "
                f"Its cut pages: {opened}"
            )
            row["exhibit_file"] = {"name": opened, "sha256": cut["sha256"], "size": cut["size"]}
        else:
            row["after"] = f"{p.raw.get('mode') or 'append'} pages {pages} of {shown} to {p.raw.get('exhibit')}"
        rows.append(row)
    return rows


def unknown_label(rows: list[dict[str, Any]], known: set[str]) -> str | None:
    """A label a changed text newly names that no exhibit has (the agent's guess at code's label), or None."""
    for r in rows:
        before = set(labelling.referenced([str(r.get("before") or "")]))
        added = [x for x in labelling.referenced([str(r.get("after") or "")]) if x not in before]
        for name in labelling.unmade([f"Exhibit {x}" for x in added], sorted(known)):
            return f"change {r.get('id')}: it names Exhibit {name}, which no exhibit of this revision is"
    return None


def stated_counts(units: Any, added: int) -> list[apply_mod.Change] | NeedHelp:
    """Each statement of the item count outside the items, made the new count; held where it is not exact."""
    items = units.items()
    if not added or not items:
        return []
    old, new = len(items), len(items) + added
    out: list[apply_mod.Change] = []
    for u in units.units:
        if u.kind in ("item", "caption"):
            continue
        whole = str(u.parts.get("whole", ""))
        found = list(_STATED.finditer(whole))
        if not found:
            continue
        if not all(_exact(m, old) for m in found) or (new not in _SPELLED and any(m.group("words") for m in found)):
            return NeedHelp(ch.UNPROVEN, tried=f"{u.id} states a count besides {old}; code does not change it")
        out.append(apply_mod.Change(u.id, "whole", "replace", _STATED.sub(lambda m: _restated(m, new), whole)))
    return out


def _exact(m: re.Match[str], old: int) -> bool:
    """Whether a statement says exactly ``old``: its figure, or its words and any figure beside them."""
    if m.group("fig"):
        return int(m.group("fig")) == old
    said = named._COUNT.get(re.sub(r"\s+", " ", m.group("words").lower()).replace(" ", "-"))
    return said == old and (m.group("paren") is None or int(m.group("paren")) == old)


def _restated(m: re.Match[str], new: int) -> str:
    """The statement saying ``new`` the way it said the old count: figure for figure, words for words in the
    same capitals, and the figure beside them."""
    text = m.group(0)
    if m.group("fig"):
        return text.replace(m.group("fig"), str(new))
    words = m.group("words")
    spelled = _SPELLED[new]
    if words.isupper():
        spelled = spelled.upper()
    elif words[:1].isupper():
        spelled = spelled[:1].upper() + spelled[1:]
    text = spelled + text[len(words) :]
    return text.replace(f"({m.group('paren')})", f"({new})") if m.group("paren") else text


def set_checks(file: str, units: Any, after: bytes, added: int) -> NeedHelp | None:
    """A propounded set an append changed, read again as the first draft's checks read it (propounded.py
    ``made`` and ``set_findings``: the count past the statutory limit with no declaration, numbering with a
    gap or a repeat, a declaration whose count is not the set's): any finding holds. A set of responses, or a
    revision that appended nothing, is not one."""
    title = units.caption("title")
    said = str(title.parts.get("whole", "")) if title is not None else file
    if not added or re.search(r"(?i)\bRESPONSES?\b", said):
        return None
    paragraphs = code_checks.paragraphs(after)
    set_ = propounded.made(paragraphs) if paragraphs is not None else None
    found = propounded.set_findings(file, set_, None) if set_ is not None else []
    if found:
        return NeedHelp(ch.UNPROVEN, tried=f"{file}: {', '.join(sorted({f['code'] for f in found}))}")
    return None
