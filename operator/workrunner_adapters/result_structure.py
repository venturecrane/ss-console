"""A drafted document's sections and tables against the firm's own base and examples of its kind, for result_check.py.

WHY (2026-12-21, 1 delivered request measured). The format check (result_format.py) measures how a document is set,
never what it is made of: a draft that added a section no example of its kind has and built a table on the wrong thing
was filed. The firm's base and its finished examples of the kind say which sections a document has, in what order,
and what each table's rows are keyed by (packs/law_ca/documents/structure.py, the comparison; this module only finds
what to compare and says what it found as the check's findings).

What is compared: every library slot laid out in the row's home that holds a base or examples (result_format's
example folders among them), a slot with a base and no example standing as its one paper (2026-12-22: the delivered
paper the check was built for was of a base-only slot, which result_format's example folders never include, and was
compared with nothing); the paper a document is nearest to, by result_format's own measure (``nearest``); and a new
version's live file as its base, so a revision answers only for what it changed. Only a drafting kind's new and revised documents (handed.drafting),
never a note beside them or an exhibit copy, as the voice check (result_format.voice_findings).

A difference the firm's papers agree on (two or more of them) refuses, every time, by its own code. One that a single
paper shows is said as a ``format_differs`` line: refused once, then the lead's to judge (result_check ``_written``).
The lead may depart from the firm's papers only where the firm asked for it: a ``departs`` entry in result.json quoting
the firm's own words, found in a message the firm sent (the request, a later ask attached to it, the thread), never in
one of ours. A new document that never names its signer, where the paper it follows names its own, is a note for the
lead (``signer_not_named``), never a refusal: whose block signs it would be a guess (attorney_marks.py), and on
2026-12-22 it was said 6 times on 2 rows the firm accepted.

Codes, names, section words and numbers only: no matter text is said. ``replay`` and ``held`` print ids, kinds, codes
and counts only.

    python -m workrunner_adapters.result_structure replay <workrunner dir> [--row ID]
    python -m workrunner_adapters.result_structure held <workrunner dir>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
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
SIGNER = "signer_not_named"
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
    SIGNER: "The signer's full name is nowhere in this document, and the example it follows names its signer. Sign it "
    "as the example is signed, with the signer's name.",
}
NOT_ASKED_SAY = (
    "A departure from the firm's papers is declared only by quoting the firm's own words (four words or more) from a "
    "message the firm sent in this request's thread: {why} Match the firm's papers, or quote the firm exactly."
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


def _drafting(home: Path, row: Mapping[str, Any]) -> bool:
    from workrunner_adapters import handed
    from workrunner_adapters.handover_job import library_slots

    asked = result_format._asked(home)  # the lead's last pull, read as the voice check reads it
    return any(handed.drafting(kind) for kind, _sub in asked or library_slots(dict(row)))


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


def chosen(folders: list[Path], data: bytes, live: bytes | None) -> Chosen | None:
    """The slot a document is compared with: the one whose paper it differs least from in format, as result_format
    chooses, and among those equal the one whose papers its sections and tables differ least from (a form and a
    letter can be set alike). The first folder wins a tie. None when no paper could be read."""
    s, best, key = _structure(), None, None
    for folder in folders:
        got = compared(folder, data, live)
        if got is None:
            continue
        near, lines = got
        rule = s.rule(near.base, near.examples)
        diffs = list(s.differences(data, rule, live))
        if key is None or (lines, len(diffs)) < key:
            best, key = Chosen(near, rule, diffs), (lines, len(diffs))
    return best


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


def _judged(name: str, diffs: list[Any], near: Compared, result: Mapping[str, Any], home: Path) -> Checked:
    """Each difference refused by its code, said as a ``format_differs`` line where one paper shows it, or noted as a
    departure the firm asked for; and each declared departure that is not the firm's or matches nothing."""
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
            out.append(_finding(NOT_ASKED, name, diff, near, NOT_ASKED_SAY.format(why=why)) | {"what": first})
        if diff.soft:
            soft.append(str(diff.say))
        else:
            out.append(_finding(str(diff.code), name, diff, near))
    if soft:
        line = {"code": result_format.FORMAT_DIFFERS, "file": name, "part": "structure", "reference": near.name}
        out.append(line | {"differences": soft, "say": SOFT_SAY})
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


def one(home: Path, name: str, data: bytes, live: bytes | None, result: Mapping[str, Any],
        folders: list[Path]) -> Checked:  # fmt: skip
    """One drafted Word file's findings and notes, with the count of the firm's papers its rule was made from."""
    pick = chosen(folders, data, live)
    if pick is None:
        return Checked([], [{"code": NO_EXAMPLE, "file": name, "say": SAY[NO_EXAMPLE]}])
    near, rule = pick.near, pick.rule
    got = _judged(name, pick.differences, near, result, home)
    if live is None:
        got = got._replace(notes=got.notes + signer_notes(home, name, data, near))
    return got._replace(references=int(rule.references), soft=bool(rule.soft), slot=near.slot)


def findings(home: Path, row: Mapping[str, Any], made: Sequence[Made], result: Mapping[str, Any]) -> Checked:
    """Each drafted Word file of a drafting kind's row compared with the firm's papers of its kind: (findings,
    notes, the most papers a rule was made from, whether any was made from one). A row of no drafting kind, a note
    and an exhibit copy are not compared; a row with no papers of its kind laid out is one note; an error is a note."""
    drafted = [(n, d, b) for n, d, b in made if n.lower().endswith(".docx") and _drafted(n)]
    if not drafted or not _drafting(home, row):
        return Checked([], [])
    folders = references(home, row)
    if not folders:
        return Checked([], [{"code": NO_LIBRARY, "say": SAY[NO_LIBRARY]}])
    out, notes, refs, soft, slot = [], [], 0, False, "none"
    for name, data, live in drafted:
        try:
            got = one(home, name, data, live, result, folders)
        except Exception as exc:  # noqa: BLE001 - its kind only is said: its words may be a client's
            print(f"result_structure: {type(exc).__name__}", file=sys.stderr)
            got = Checked([], [{"code": UNCHECKED, "file": name, "say": SAY[UNCHECKED]}])
        out, notes = out + got.findings, notes + got.notes
        refs, soft, slot = max(refs, got.references), soft or got.soft, got.slot
    return Checked(out, notes, refs, soft, slot)


# -- replay and the hourly list ---------------------------------------------------------------------------------


def _delivered(home: Path) -> tuple[dict[str, Any], list[Made]]:
    """A delivered row's record (its id, matter and library kind) and each file it filed, from the bytes its check
    passed (``checked/<sha256>/<name>``), a new version with its live file as ``row_tools fetch`` laid it out."""
    staged = json.loads((home / "staged" / "staged.json").read_text(encoding="utf-8"))
    kinds = [str(e.get("kind") or "") for e in staged.get("library") or [] if isinstance(e, dict)]
    row = {"id": home.name, "matter_id": staged.get("matter_id"), "document_class": next(iter(kinds), "")}
    made: list[Made] = []
    for f in staged.get("files") or []:
        path = home / "checked" / str(f.get("sha256") or "") / str(f.get("name") or "")
        if not path.is_file():
            continue
        live = next(iter(sorted((home / "case-files" / "files").glob(f"{f.get('target')} *"))), None)
        base = live.read_bytes() if f.get("kind") == "version" and live is not None and live.is_file() else None
        made.append((path.name, path.read_bytes(), base))
    return row, made


def replay(root: Path, row_id: str = "") -> dict[str, Any]:
    """``findings`` at $0 over every Word file each delivered row under ``root`` (the workspace's workrunner/) filed,
    on its filed bytes against the library the row was handed: ``{"rows": [(row id, slot, refs, soft, {code: n})],
    "codes": {code: n}}``, one entry per file, its slot the library folder compared (``none``: no paper compared).
    A finding's code and a note's code are both counted."""
    rows, total = [], Counter[str]()
    for done in sorted(root.glob("*/.DELIVERED")):
        home = done.parent
        if row_id and home.name != row_id:
            continue
        try:
            row, made = _delivered(home)
        except (OSError, ValueError, AttributeError):
            continue
        for one_file in (m for m in made if m[0].lower().endswith(".docx")):
            got = findings(home, row, [one_file], {})
            count = Counter(str(f["code"]) for f in [*got.findings, *got.notes])
            total += count
            rows.append((home.name, got.slot, got.references, got.soft, dict(count)))
    return {"rows": rows, "codes": dict(sorted(total.items()))}


def held(root: Path) -> list[str]:
    """``STRUCTURE <row> <code>`` for each open row under ``root`` whose last check refused it by a structure code,
    then ``STRUCTURELISTED``: what the hourly triage lists. Ids and codes only."""
    mine, out = codes() | {result_format.FORMAT_DIFFERS}, []
    for check in sorted(root.glob("*/check.json")):
        if (check.parent / ".DELIVERED").exists():
            continue
        try:
            doc = json.loads(check.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found = doc.get("findings") or [] if isinstance(doc, dict) and doc.get("ok") is False else []
        hits = {str(f.get("code")) for f in found if isinstance(f, dict) and f.get("code") in mine
                and (f.get("code") != result_format.FORMAT_DIFFERS or f.get("part") == "structure")}  # fmt: skip
        out += [f"STRUCTURE {check.parent.name} {c}" for c in sorted(hits)]
    return [*out, "STRUCTURELISTED"]


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.result_structure")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("dir")
    r.add_argument("--row", default="")
    sub.add_parser("held").add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "held":
        print("\n".join(held(Path(a.dir))))
        return 0
    got = replay(Path(a.dir), a.row)
    for rid, kind, refs, soft, count in got["rows"]:
        said = "".join(f" {c}={n}" for c, n in sorted(count.items()))
        print(f"ROW {rid} {kind} refs={refs} soft={int(soft)}{said}")
    for code, n in got["codes"].items():
        print(f"TOTAL {code}={n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["Checked", "Chosen", "chosen", "codes", "compared", "findings", "firm_words", "held", "main", "norm", "one", "references", "replay",
           "signer_notes"]  # fmt: skip
