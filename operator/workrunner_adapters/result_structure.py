"""A drafted document's sections and tables against the firm's own base and examples of its kind, for result_check.py.

WHY (2026-12-21, 1 delivered request measured). The format check (result_format.py) measures how a document is set,
never what it is made of: a draft that added a section no example of its kind has and built a table on the wrong thing
was filed. The firm's base and its finished examples of the kind say which sections a document has, in what order,
and what each table's rows are keyed by (packs/law_ca/documents/structure.py, the comparison; this module only finds
what to compare and says what it found as the check's findings).

What is compared: every library slot laid out in the row's home that holds a base or examples (result_format's
example folders among them), a slot with a base and no example standing as its one paper (2026-12-22: the delivered
paper the check was built for was of a base-only slot, which result_format's example folders never include, and was
compared with nothing); the slot whose rule the paper carries most of, then the paper it is nearest to by
result_format's own measure (``nearest``); and a new version's live file as its base, so a revision answers only for
what it changed. Never a note beside a document or an exhibit copy, as the voice check (result_format.voice_findings).
A paper is held to a slot only when it is of that slot's kind (:func:`kin`): the nearest of everything the library
holds is always something, and on 2026-12-22 three papers with no slot of their own were refused against another
kind's (section_missing 13, 2 and 6 times); such a paper is a note. One held to its slot only as the row's own kind
(it carries under half of the slot's sections) is told each difference as a ``format_differs`` line, never refused by
its code (2026-12-22: one such paper, sharing 13% of its slot's headings, was refused 13 times).

A difference the firm's papers agree on (two or more of them) refuses, every time, by its own code. One that a single
paper shows is said as a ``format_differs`` line: refused once, then the lead's to judge (result_check ``_written``).
A refusal by its own code that the next checks find unchanged refuses twice, then passes as ``structure_passed_over``
(:func:`passed_over`): no number of rows proves a refusal is never false, and one that never ends stops the request.
The lead may depart from the firm's papers only where the firm asked for it: a ``departs`` entry in result.json quoting
the firm's own words, found in a message the firm sent (the request, a later ask attached to it, the thread), never in
one of ours. A new document that never names its signer, where the paper it follows names its own, is a note for the
lead (``signer_not_named``), never a refusal: whose block signs it would be a guess (attorney_marks.py), and on
2026-12-22 it was said 6 times on 2 rows the firm accepted.

Codes, names, section words and numbers only: no matter text is said. ``replay`` and ``held`` print ids, kinds, codes
and counts only.

    python -m workrunner_adapters.result_structure replay <workrunner dir> [--row ID]   (result_structure_replay.py)
    python -m workrunner_adapters.result_structure held <workrunner dir>
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from email.utils import parseaddr
from pathlib import Path
from typing import Any, NamedTuple

from workrunner_adapters import attorney_marks, result_format

Finding = dict[str, Any]
#: Each Word file checked: its name, its bytes, and the live version's bytes a new version is built on (None: new).
Made = tuple[str, bytes, "bytes | None"]

NO_LIBRARY, NO_EXAMPLE = "structure_no_library", "structure_no_example"
UNREADABLE, UNCHECKED = "structure_unreadable", "structure_unchecked"
DECLARED, NOT_ASKED, UNMATCHED = (
    "structure_departure_declared",
    "departure_not_in_request",
    "structure_departure_unmatched",
)
SIGNER, NOT_KIND, PASSED = "signer_not_named", "structure_not_this_kind", "structure_passed_over"
#: How many checks running a hard structure finding unchanged refuses before it passes as a :data:`PASSED` note.
REFUSALS = 2
#: The share of a slot's fixed headings a paper carries for it to be of that slot's kind (:func:`kin`).
KIN = 0.5
#: A departure's quote of the firm must be at least this many words: a phrase shorter is found anywhere.
MIN_WORDS = 4
#: Where the request and its thread are laid (handover_job.lay_out, flow.REQUEST_FILES; handover_job.ALSO_FILE).
REQUEST, THREAD, ALSO = "request.txt", "thread.txt", "also.txt"
SPLIT = "\n\n---\n\n"
#: The start of an earlier message a reply quotes below its own words: what follows is not the sender's.
_QUOTED = re.compile(r"(?im)^\s*(?:on\b[^\n]{0,300}\bwrote:|-{2,}\s*original message|from:\s|sent:\s)")
_QUOTES = str.maketrans({c: " " for c in "\"'\u2018\u2019\u201c\u201d\u00ab\u00bb`"})
SAY = {
    NO_LIBRARY: "No base or finished example of this kind was laid out, so its sections and tables were compared with "
    "nothing. Run row_tools library with the kind's name, or compare it yourself with the closest document the firm has.",
    NO_EXAMPLE: "Its sections and tables were compared with no finished example: none could be read.",
    UNREADABLE: "Its sections and tables could not be read, so they were not compared with the firm's papers.",
    UNCHECKED: "Its sections and tables were not compared with the firm's papers: compare them yourself.",
    DECLARED: "Departs from the firm's papers where the firm asked for it, as declared.",
    UNMATCHED: "A declared departure matches no difference from the firm's papers: nothing to declare.",
    NOT_KIND: "Its sections and tables were compared with no paper of its kind: the closest the library holds is of "
    "another kind. Compare it yourself with the closest document the firm has of its kind.",
    SIGNER: "The signer's full name is nowhere in this document, and the example it follows names its signer. Sign it "
    "as the example is signed, with the signer's name.",
}
NOT_ASKED_SAY = (
    "A departure from the firm's papers is declared only by quoting the firm's own words (four words or more) from a "
    "message the firm sent in this request's thread: {why} Match the firm's papers, or quote the firm exactly."
)
THIN_SAY = (
    "It carries few of the sections of the firm's papers it was compared with, so they may be of another kind: fix "
    "it to match, or say why it stands."
)
PASSED_SAY = (
    "Refused twice unchanged, so it passes this time: it stands as you left it. Look at it once more before filing."
)
SOFT_SAY = (
    "Only one of the firm's papers of this kind shows this: fix it to match, or say why it stands. "
    "Each is measured against the firm's base and finished examples of the kind."
)


def _structure() -> Any:
    from packs.law_ca.documents import structure  # the pure comparison, one home

    return structure


def codes() -> frozenset[str]:
    """Every code this module refuses by: the comparison's own and a departure not asked for."""
    return frozenset(_structure().CODES) | {NOT_ASKED}


# -- what is compared ------------------------------------------------------------------------------------------


def _docx(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []


def _base_dir(folder: Path) -> Path:
    """The base beside an example folder: ``library/<slot>/base`` for ``library/<slot>/examples``, ``inputs/base[/x]``
    for ``inputs/examples[/x]``."""
    if folder.name == "examples":
        return folder.parent / "base"
    return folder.parent.parent / "base" / folder.name if folder.parent.name == "examples" else folder / "base"


def _drafted(name: str) -> bool:
    """A document the lead drafted: never a note beside it or an exhibit copy (result_format.voice_findings)."""
    from packs.law_ca.discovery import companion
    from records_contract import exhibits

    return not companion.is_note(name) and exhibits.number_of(name) is None


class Compared(NamedTuple):
    """The folder of the paper a document is nearest to (an example's, or a slot's base where it has no example), that
    paper's name and bytes, its slot's examples and base, and the slot's name (a kind word)."""

    folder: Path
    name: str
    example: bytes
    examples: list[bytes]
    base: bytes | None
    slot: str


def _slot_name(folder: Path) -> str:
    """``library/<slot>/examples`` and ``library/<slot>/base`` are ``<slot>``; ``inputs/examples[/x]`` is ``x`` or
    ``examples``."""
    if folder.name in ("examples", "base") and folder.parent.name not in ("inputs",):
        return folder.parent.name
    return folder.name


def _beside(base: Path, home: Path) -> Path:
    """The examples folder of a base folder's slot."""
    inputs = home / "inputs"
    if base == inputs / "base":
        return inputs / "examples"
    return inputs / "examples" / base.name if base.parent == inputs / "base" else base.parent / "examples"


def references(home: Path, row: Mapping[str, Any]) -> list[Path]:
    """Every folder a drafted paper may be compared with: result_format's example folders, every library slot's
    examples that hold a Word file (asked or laid), and the base of each slot that holds a base and no example, which
    then stands as the slot's one paper. Never ``others/``. Each folder once."""
    lib, inputs = home / "library", home / "inputs" / "base"
    out = [f for f in result_format.examples_dirs(home, dict(row)) if _docx(f)]
    out += [f for f in sorted(lib.glob("*/examples")) if _docx(f)]
    bases = [*sorted(lib.glob("*/base")), inputs, *sorted(p for p in inputs.glob("*") if p.is_dir())]
    out += [b for b in bases if _docx(b) and not _docx(_beside(b, home))]
    return list(dict.fromkeys(out))


def compared(folder: Path, data: bytes, live: bytes | None) -> tuple[Compared, int] | None:
    """The paper of one slot's folder ``data`` is nearest to, by result_format's own measure (``nearest``), with its
    slot's base and examples (a base-only slot's examples are none) and how many format differences it has; None when
    none could be read."""
    near = result_format.nearest([folder], data, live)
    if near is None:
        return None
    if folder.name == "base" or folder.parent.name == "base":  # a base standing as its slot's one paper
        return Compared(folder, near.name, near.example, [], near.example, _slot_name(folder)), len(near.lines)
    base = next(iter(_docx(_base_dir(folder))), None)
    papers = [p.read_bytes() for p in _docx(folder)]
    made = base.read_bytes() if base else None
    return Compared(folder, near.name, near.example, papers, made, _slot_name(folder)), len(near.lines)


class Chosen(NamedTuple):
    near: Compared
    rule: Any
    differences: list[Any]
    share: float
    lines: int


def share(data: bytes, rule: Any) -> float:
    """How much of a slot's kind a paper is, by the slot's own rule: the share of its fixed headings the paper carries;
    with none, 1.0 when a table the rule holds by its header words is a table of the paper, else 0.0."""
    s = _structure()
    try:
        got = s.outline(data)
    except s.Unreadable:
        return 0.0
    if rule.fixed:
        heads = {sec.heading.name for sec in got.sections if sec.heading is not None}
        return len(heads & set(rule.fixed)) / len(rule.fixed)
    held = {t.header for t in rule.tables if t.header}
    return 1.0 if held & {x.header for x in got.raw if getattr(x, "header", None)} else 0.0


def chosen(folders: list[Path], data: bytes, live: bytes | None) -> Chosen | None:
    """The slot a document is compared with: the one whose rule it carries most of (:func:`share`); among those equal
    the one whose paper it differs least from in format, as result_format measures it, then the one whose sections
    and tables it differs least from. The first folder wins a tie. None when no paper could be read."""
    s, best, key = _structure(), None, None
    for folder in folders:
        got = compared(folder, data, live)
        if got is None:
            continue
        near, lines = got
        rule = s.rule(near.base, near.examples)
        diffs, part = list(s.differences(data, rule, live)), share(data, rule)
        if key is None or (-part, lines, len(diffs)) < key:
            best, key = Chosen(near, rule, diffs, part, lines), (-part, lines, len(diffs))
    return best


def own_slots(home: Path, row: Mapping[str, Any]) -> set[str]:
    """The slot names the row lays out for its own kind and the lead last pulled (each ``sub`` or ``kind``)."""
    from workrunner_adapters.handover_job import library_slots

    asked = result_format._asked(home)  # the lead's last pull, read as the voice check reads it
    return {sub or kind for kind, sub in [*asked, *library_slots(dict(row))]}


# -- what the firm asked for -----------------------------------------------------------------------------------


def norm(text: str) -> str:
    """Words as compared: case folded, quotes taken off, whitespace run together."""
    return " ".join(str(text or "").translate(_QUOTES).casefold().split())


def _body(message: str) -> str:
    """A laid-out message's own words: its header lines off (``From:``, ``Received:``, ``Subject:``), the earlier
    message it quotes below them off, and every ``>`` line."""
    _head, _, body = message.partition("\n\n")
    cut = _QUOTED.search(body)
    body = body[: cut.start()] if cut else body
    return "\n".join(line for line in body.splitlines() if not line.lstrip().startswith(">"))


def _sender(message: str) -> str:
    first = message.lstrip().splitlines()[0] if message.strip() else ""
    return parseaddr(first.partition(":")[2])[1].lower() if first.lower().startswith("from:") else ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def firm_words(home: Path) -> list[str]:
    """Every message the firm sent in the request's thread, each its own words only: the request, the later asks
    attached to it, the received mail ``row_tools thread`` laid out (the seat's received list holds no message of
    ours), and a message of the thread up to the claim whose sender is one of those. A message of ours is never one:
    the mailbox's own address is never a sender of the received mail."""
    request, after = home / "inputs" / "request", home / "thread" / "after-claim.json"
    try:
        got = json.loads(after.read_text(encoding="utf-8"))
        received = [m for m in got.get("messages") or [] if isinstance(m, dict)]
    except (OSError, ValueError, AttributeError):
        received = []
    asked = _read(request / REQUEST)
    senders = {_sender(asked), _read(home / "requester").strip().lower()}
    senders |= {parseaddr(str(m.get("sender") or ""))[1].lower() for m in received}
    senders -= {""}
    out = [_body(asked)] if asked.strip() else []
    out += [x.partition("\n\n")[2] for x in _read(request / ALSO).split(SPLIT) if x.strip()]
    out += [str(m.get("text") or "") for m in received]
    out += [_body(m) for m in _read(request / THREAD).split(SPLIT) if _sender(m) in senders]
    return [norm(x) for x in out if x.strip()]


def _asked_by_firm(quote: str, said: list[str]) -> str:
    """ "" when ``quote`` is the firm's own words; else why it is not."""
    words = norm(quote)
    if len(words.split()) < MIN_WORDS:
        return "the quote is shorter than four words."
    return "" if any(words in x for x in said) else "these words are in no message the firm sent."


def _departs(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [d for d in result.get("departs") or [] if isinstance(d, dict)]


def _matches(entry: Mapping[str, Any], name: str, diff: Any) -> bool:
    if Path(str(entry.get("file") or "")).name != name or entry.get("code") != diff.code:
        return False
    return not diff.section or norm(str(entry.get("section") or "")) == norm(str(diff.section))


# -- the findings ----------------------------------------------------------------------------------------------


def _finding(code: str, name: str, diff: Any, near: Compared, say: str | None = None) -> Finding:
    out: Finding = {"code": code, "file": name, "part": "structure", "reference": near.name}
    for key in ("section", "table", "paragraph"):
        if getattr(diff, key, None) not in (None, "", 0):
            out[key] = getattr(diff, key)
    return {**out, "say": say or str(diff.say)}


class Checked(NamedTuple):
    findings: list[Finding]
    notes: list[Finding]
    references: int = 0
    soft: bool = False
    slot: str = "none"
    share: float = 0.0
    name: str = ""
    each: tuple[Checked, ...] = ()  # each file's own, in findings' answer


def _judged(name: str, diffs: list[Any], near: Compared, result: Mapping[str, Any], home: Path,
            thin: bool = False) -> Checked:  # fmt: skip
    """Each difference refused by its code, said as a ``format_differs`` line where one paper shows it, or noted as a
    departure the firm asked for; and each declared departure that is not the firm's or matches nothing. ``thin``: the
    paper carries under :data:`KIN` of the rule (held to it as the row's own kind only), so every difference is a
    line, never a refusal by its code."""
    entries, said = [e for e in _departs(result) if Path(str(e.get("file") or "")).name == name], None
    out, notes, soft, used = [], [], [], set()
    for diff in diffs:
        if diff.code == "unreadable":
            notes.append({"code": UNREADABLE, "file": name, "say": SAY[UNREADABLE]})
            continue
        hit = next(((i, e) for i, e in enumerate(entries) if _matches(e, name, diff)), None)
        if hit is not None:
            used.add(hit[0])
            said = firm_words(home) if said is None else said
            if not (why := _asked_by_firm(str(hit[1].get("asked") or ""), said)):
                notes.append(_finding(DECLARED, name, diff, near, SAY[DECLARED]) | {"code": DECLARED})
                continue
            first = " ".join(norm(str(hit[1].get("asked") or "")).split()[:6])
            if not thin:
                out.append(_finding(NOT_ASKED, name, diff, near, NOT_ASKED_SAY.format(why=why)) | {"what": first})
        if diff.soft or thin:
            soft.append(str(diff.say))
        else:
            out.append(_finding(str(diff.code), name, diff, near))
    if soft:
        line = {"code": result_format.FORMAT_DIFFERS, "file": name, "part": "structure", "reference": near.name}
        out.append(line | {"differences": soft, "say": THIN_SAY if thin else SOFT_SAY})
    notes += [{"code": UNMATCHED, "file": name, "say": SAY[UNMATCHED]} for i, _e in enumerate(entries) if i not in used]
    return Checked(out, notes)


def _names(data: bytes) -> str:
    return "\n".join(words for _where, words in attorney_marks.places(data))


def _signer(home: Path, near: Compared) -> tuple[str, bool]:
    """(the signer the lead's library call settled on, whether the example compared is the signer's own)."""
    from packs.law_ca.documents.chosen import CHOICE

    try:
        doc = json.loads((near.folder / CHOICE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    who = doc.get("attorney") or {} if isinstance(doc, dict) else {}
    name = "" if who.get("hold") else str(who.get("name") or "") or attorney_marks.signer(home)
    file = near.name.rpartition("/")[2]
    own = any(str(f.get("name")) == file and str(f.get("tier") or "").startswith("attorney")
              for f in doc.get("examples") or [] if isinstance(f, dict))  # fmt: skip
    return name, own


def signer_notes(home: Path, name: str, data: bytes, near: Compared) -> list[Finding]:
    """A note, never a refusal, for a new document that never names its signer in full where the paper it follows
    names its own signer: the signer's own paper naming them, or another of the firm's attorneys. A document may be
    signed by a block, a form or a colleague (2026-12-22: 6 such notes on 2 accepted delivered rows), so the lead
    judges it."""
    who, own = _signer(home, near)
    if not who:
        return []
    found = attorney_marks._name  # the one home of a name however it is typed
    text, theirs = _names(data), _names(near.example)
    if found(who).search(text):
        return []
    roster = attorney_marks._json(home / "library" / attorney_marks.PEOPLE) or []
    named = (own and found(who).search(theirs)) or any(
        found(n).search(theirs) for p in roster if isinstance(p, dict) for n in p.get("names") or []
    )
    return [{"code": SIGNER, "file": name, "reference": near.name, "signer": who, "say": SAY[SIGNER]}] if named else []


def one(home: Path, name: str, data: bytes, live: bytes | None, result: Mapping[str, Any], pick: Chosen | None,
        kin: bool) -> Checked:  # fmt: skip
    """One Word file's findings and notes against the slot chosen for it, when the file is of that slot's kind."""
    if pick is None:
        return Checked([], [{"code": NO_EXAMPLE, "file": name, "say": SAY[NO_EXAMPLE]}], name=name)
    if not kin:  # nearest of all the library holds, and of another kind: nothing of its own to compare with
        return Checked([], [{"code": NOT_KIND, "file": name, "say": SAY[NOT_KIND]}], share=pick.share, name=name)
    near, rule = pick.near, pick.rule
    got = _judged(name, pick.differences, near, result, home, thin=pick.share < KIN)
    if live is None:
        got = got._replace(notes=got.notes + signer_notes(home, name, data, near))
    return got._replace(references=int(rule.references), soft=bool(rule.soft), slot=near.slot, share=pick.share,
                        name=name)  # fmt: skip


def _picked(drafted: list[Made], folders: list[Path]) -> list[Chosen | None | Exception]:
    out: list[Chosen | None | Exception] = []
    for _name, data, live in drafted:
        try:
            out.append(chosen(folders, data, live))
        except Exception as exc:  # noqa: BLE001 - its kind only is said: its words may be a client's
            out.append(exc)
    return out


def kin(picks: list[Chosen | None | Exception], own: set[str]) -> list[bool]:
    """Whether each file is of the kind of the slot chosen for it: it carries at least :data:`KIN` of the slot's rule,
    or the slot is one of the row's own (or the lead's last pull) and the file is the one of the files made nearest
    to it (a paper of the row's own kind that dropped most of its sections is still held to them)."""
    rank = {i: (p.share, -p.lines) for i, p in enumerate(picks) if isinstance(p, Chosen) and p.near.slot in own}
    best: dict[str, int] = {}
    for i, key in rank.items():
        slot = picks[i].near.slot  # type: ignore[union-attr]
        if slot not in best or key > rank[best[slot]]:
            best[slot] = i
    return [isinstance(p, Chosen) and (p.share >= KIN or best.get(p.near.slot) == i) for i, p in enumerate(picks)]


def findings(home: Path, row: Mapping[str, Any], made: Sequence[Made], result: Mapping[str, Any]) -> Checked:
    """Each Word file a row made compared with the firm's papers of its kind, whatever the row's kind (a chronology
    and a list have a form too): (findings, notes, the most papers a rule was made from, whether any was made from
    one, and ``each`` file's own answer). A note and an exhibit copy are not compared; a row with no papers laid out
    is one note; a file of no kind the library holds is a note; an error is a note."""
    drafted = [(n, d, b) for n, d, b in made if n.lower().endswith(".docx") and _drafted(n)]
    if not drafted:
        return Checked([], [])
    folders = references(home, row)
    if not folders:
        return Checked([], [{"code": NO_LIBRARY, "say": SAY[NO_LIBRARY]}])
    picks = _picked(drafted, folders)
    each: list[Checked] = []
    for (name, data, live), pick, held in zip(drafted, picks, kin(picks, own_slots(home, row)), strict=True):
        try:
            if isinstance(pick, Exception):
                raise pick
            each.append(one(home, name, data, live, result, pick, held))
        except Exception as exc:  # noqa: BLE001 - its kind only is said: its words may be a client's
            print(f"result_structure: {type(exc).__name__}", file=sys.stderr)
            each.append(Checked([], [{"code": UNCHECKED, "file": name, "say": SAY[UNCHECKED]}], name=name))
    return Checked([f for c in each for f in c.findings], [n for c in each for n in c.notes],
                   max(c.references for c in each), any(c.soft for c in each), each[-1].slot,
                   max(c.share for c in each), each=tuple(each))  # fmt: skip


def _seen_key(f: Mapping[str, Any]) -> str:
    said = "|".join(str(f.get(k) or "") for k in ("file", "code", "section", "table"))
    return hashlib.sha256(said.encode("utf-8")).hexdigest()[:16]


def last(path: Path) -> dict[str, Any]:
    """The last check's check.json (result_check ``CHECK_JSON``), or nothing when there is none to read."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def counted(f: Mapping[str, Any]) -> bool:
    """A structure refusal by its own code: refused :data:`REFUSALS` times, then passed over (:func:`passed_over`)."""
    return f.get("part") == "structure" and f.get("code") != result_format.FORMAT_DIFFERS


def passed_over(previous: Path, found: list[Finding]) -> tuple[list[Finding], list[Finding], dict[str, int]]:
    """(the structure findings that still refuse, those passed over as notes, the count to keep in check.json), against
    the last check's check.json at ``previous``.

    A hard structure finding (one refusing by its own code, never a ``format_differs`` line, which result_check
    passes once said) counts each check that finds it again unchanged: the same file, code, section and table, from
    the last check's ``structure_seen``. It refuses :data:`REFUSALS` times, then passes as a :data:`PASSED` note with
    its own keys (``was``: its code): twelve rows cannot prove a refusal is never false, and one that never ends stops
    a client's request. A finding not found this check leaves the count."""
    kept = last(previous).get("structure_seen")
    before = kept if isinstance(kept, dict) else {}
    refused, over, seen = [], [], {}
    for f in found:
        if not counted(f):
            refused.append(f)
            continue
        key = _seen_key(f)
        prior = before.get(key)
        n = seen.setdefault(key, (prior if isinstance(prior, int) and not isinstance(prior, bool) else 0) + 1)
        if n > REFUSALS:
            over.append({**f, "code": PASSED, "was": f.get("code"), "say": PASSED_SAY})
        else:
            refused.append(f)
    return refused, over, seen


def main(argv: Sequence[str] | None = None) -> int:
    """``replay`` and ``held``: result_structure_replay.py, kept apart from the check."""
    from workrunner_adapters import result_structure_replay

    return result_structure_replay.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["Checked", "Chosen", "chosen", "codes", "compared", "findings", "firm_words", "kin", "main", "norm", "one",
           "own_slots", "counted", "last", "passed_over", "references", "share", "signer_notes"]  # fmt: skip
