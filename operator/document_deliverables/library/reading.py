"""``lay(kind, person, matter)``: what one document is made from, laid out beside the request. The Library says which
papers there are, the Knowledge Base which rules apply. A failed read is said, never called empty or left half laid."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from collections import namedtuple
from pathlib import Path
from typing import Any

from tasks.wording_rules_store import LEARNED_HEADING, name_key
from operator_connector_sdk.library import pick, voice  # pyright: ignore[reportMissingImports] - the tasks venv's
from workspace_broker.knowledge_for import people_of

from document_deliverables.plumbing import LIBRARY, REQUEST_DIR, RULES, Row, Seat, later
from document_deliverables.coordinator.thread import PERSON, person as likes, read_json, text_of
from document_deliverables.seat import ops, reads

CHOICE, OTHERS, SPECS = "choice.json", "others", "specs/"
SETTING, SENDER = "firm_standard_attorney", "the person who sent it"
SMD_NOTES = ("SMD's working notes, not the firm's words: the request, the rules file and the firm's examples win over "
             "them, and they are never quoted or mentioned to the firm.")  # fmt: skip
OTHER_KINDS = "For other kinds of document: the paper this one starts from first, then these; say when you use one."
#: Nearest first; the last two with no signer, and of a last resort. ``pick``'s own last, another kind of set, never.
NEAREST = (pick.ATTORNEY, pick.FIRM, pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET, "anybody", "another_person")
#: Whose the document is, or nobody's (no ``key``), ``hold`` saying why; ``asker``: then, the address that asked for it.
Signer = namedtuple("Signer", "key name source hold emails asker", defaults=("", "", "everybody's papers", "", (), ""))
File = dict[str, Any]


class _NotRead(OSError): ...  # a read this cannot do without; its message is the line the agent is shown


def _need(got: File, what: str, always: bool = True) -> File:
    """The answer, or :class:`_NotRead`; with ``always`` off, a plain refusal by the Operator is given back."""
    again = later(code := "" if got["ok"] else str(got["error"]))
    if code and (again or always):
        raise _NotRead(f"{what} COULD NOT BE READ ({code}): {'ask again' if again else 'it is not known to be empty'}")
    return got


def words(value: Any, default: str = "") -> str:
    return " ".join(re.sub(r"[^\w -]|_", " ", str(value or "")).split()) or default


def slot(kind: Any) -> str:
    """The kind as its folder is named: never a path out of the request's own."""
    return "_".join(re.findall(r"[a-z0-9.]+", str(kind or "").casefold())).strip(".")


def lay(kind: str, person: str, matter: Row, *, seat: Seat, home: Path, settings: Any) -> tuple[bool, list[str]]:
    """(whether it was laid, the lines the agent is told). ``person``: who signs, "" to go by the request in ``home``.
    ``settings``: the firm's own, naming whose papers stand for its standard. With no ``kind``, the kinds there are. The
    kind's folder is emptied first, so nothing chosen for somebody else is read as this answer's."""
    folder = home / LIBRARY / ((kind := slot(kind)) or "none")
    shutil.rmtree(folder, ignore_errors=True)
    try:
        with tempfile.TemporaryDirectory(dir=home) as data:
            got = _need(ops.library(seat, kind=kind, dest=data), "THE LIBRARY")
            for f in got["files"]:
                f["path"] = path = Path(data) / f"{f['sha256']}.docx"
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != f["sha256"]:
                    raise _NotRead("THE LIBRARY COULD NOT BE READ WHOLE: ask again")
            lines = _lay(seat, home, matter, kind, person, settings.get(SETTING), got, folder) if kind else []
    except _NotRead as why:
        shutil.rmtree(folder, ignore_errors=True)
        return False, [str(why)]
    if got["files"]:
        return True, lines
    about = read_json(home.parent / "library-keeper/kinds.json", {})  # the keeper's: a help, never a reason to hide one
    about = {k: v.get("describe") for k, v in about.items() if type(v) is dict} if type(about) is dict else {}
    lines.append(f"THE LIBRARY HOLDS {'these kinds' if got['kinds'] else 'no papers yet'}")
    return True, [*lines, *(f"{k}: {about.get(k) or ''}" for k in got["kinds"])]


def _lay(seat: Seat, home: Path, matter: Row, kind: str, asked: str, standard: Any, got: File, to: Path) -> list[str]:
    roster = _need(ops.firm_files(seat, names=[reads.ROSTER]), "THE FIRM'S PEOPLE")["files"].get(reads.ROSTER)
    who = _signer(seat, home, matter, asked, people := people_of(roster))
    if asked and who.hold:
        raise _NotRead(f"--for MATCHED NO ONE PERSON ({who.hold}); the firm's people: {', '.join(people or {})}")
    for sub in ("base", "examples/voice", OTHERS):
        (to / sub).mkdir(parents=True)
    lines = [f"CHOSEN FOR {who.name or 'nobody'}: {who.source} {who.hold}".strip()]
    if others := [n for n in people or {} if name_key(n) != who.key]:
        lines.append(f"IF SOMEBODY ELSE SIGNS IT, ask again with --for and the name: {', '.join(others)}")
    if matter.raw.get("delivered"):
        lines.append("A REVISION keeps the signer of the document as it stands: if that is not them, ask with --for")
    if who.source != SENDER and who.emails:  # else theirs are beside the request
        likes(seat, to / PERSON, who.name, who.name, lines.append)
    of = {"person": who.name or who.asker, "subject": str(matter.raw.get("matter_number") or "")}
    known = _need(ops.knowledge_for(seat, work=kind, **of), "THE RULES")
    # Before choice.json: the Checker is held to no rule the agent was not shown.
    told_rules = rules(known, kind, to / RULES)
    chose, laid = _papers(got, who, standard, kind, to)
    spoken, told = _voice(seat, [f for f in got["files"] if f["role"] == "examples"], who, known, to)
    marked = {s["id"]: s["how"] for s in known["standards"] if s["group"] != "other_work" and s["id"]}
    kept = {"kind": kind, "attorney": who.key, "source": who.source, "hold": who.hold, **chose, "voice": spoken,
            "name": who.name, "person": [*who.emails, of["person"]][0], "rules": marked}  # fmt: skip
    (to / CHOICE).write_text(json.dumps(kept, indent=1), encoding="utf-8")
    return [*lines, *told_rules, *_notes(seat, kind, to / "smd-notes.txt"), *laid, *told]


def _is(asked: str, name: str) -> bool:
    """Whether ``asked`` is this person: the whole name or the surname, with or without a title or an ending."""
    cut = r"^(mr|mrs|ms|mx|miss|dr)\b\.? *|,? +(esq(uire)?|jr|sr|ii|iii|iv)\.?$"
    want, full = (re.sub(cut, "", name_key(n)) for n in (asked, name))
    return bool(want) and want in (full, full.split(" ")[-1])


def _signer(seat: Seat, home: Path, matter: Row, asked: str, people: dict[str, list[str]] | None) -> Signer:
    """The one ``asked`` for; else the sender, when one of the firm's own; else the one person the request names in
    full, a "Signing ...:" line first; else the matter's; else nobody. Never a guess."""
    if people is None:
        return Signer(hold="roster_unreadable")

    def one(name: str, source: str) -> Signer:
        return Signer(name_key(name), name, source, "", people.get(name, []))

    if asked and people:
        found = [n for n in people if _is(asked, n)]
        return one(found[0], "named with --for") if len(found) == 1 else Signer(hold="not_one_person")
    head, _, body = text_of(home / REQUEST_DIR / "request.txt").partition("\n")
    wrote = set(re.findall(r"[^\s<>:,;]+@[^\s<>,;]+", head.casefold()))
    if sender := next((n for n, emails in people.items() if wrote & {*emails}), ""):
        return one(sender, SENDER)
    for text in (*re.findall(r"(?im)^\s*(?:requesting|signing|responsible)\s+\w+\s*:(.+)$", body), body):
        named = [n for n in people if " " in n and f" {name_key(words(n))} " in f" {name_key(words(text))} "]
        if len(named) == 1:
            return one(named[0], "the one person the request names")
    got = ops.responsible_attorney(seat, matter_id=matter.matter_id) if matter.matter_id else {"ok": True}
    name = " ".join(str(_need(got, "THE MATTER'S RESPONSIBLE PERSON", False).get("name") or "").split())
    if asked:  # nobody to look among: the matter's person when the name is theirs, else the name as given
        return one(name if _is(asked, name) else " ".join(asked.split()), "named with --for")
    if not got["ok"] or (name and people and name_key(name) not in map(name_key, people)):
        return Signer(hold="responsible_person_not_on_the_roster" if name else "responsible_person_not_read")
    return one(name, "the matter's responsible person") if name else Signer(asker=min(wrote, default=""))


def _standard(got: File, signer: Signer, standard: Any, kind: str) -> tuple[list[File], str]:
    """The papers of ``standard``, the person named for it, where signer and firm have none, and what is said of it."""
    if not isinstance(standard, str) or not (key := name_key(standard)):
        why = f"FIRM STANDARD NOT SET: {SETTING} is not one person's name, so no one's papers stand for the firm's"
        return [], "" if standard is None else why
    name = " ".join(standard.split())
    if key not in got["attorneys"]:
        return [], f"FIRM STANDARD: {name} is named for it and the library holds no paper of theirs"
    near = [f for f in got["files"] if f["attorney"] in (None, signer.key or None)]
    sets = {f["set_type"] for f in near if f["role"] == "examples"}  # one of no kind of set answers for every kind
    own = any(f["attorney"] for f in near if f["role"] == "examples")  # beside it, one of no kind never stands
    theirs = [f for f in got["files"] if f["attorney"] == key]
    found = [f for f in theirs if f["role"] == "examples" and not sets & {f["set_type"], None}]
    found = [f for f in found if f["set_type"] or not own] + [f for f in theirs if f["role"] == "base" and not near]
    of = ", ".join(dict.fromkeys(words(f["set_type"] or kind) for f in found))
    whose = f"; the caption, signature block and any personal details are {signer.name}'s, not {name}'s"
    said = f"FIRM STANDARD of {of}: from {name}'s paper{whose if signer.key else ''}"
    return [{**f, "attorney": None, "standard_of": name} for f in found], said if found else ""


def _choose(files: list[File], key: str) -> tuple[list[tuple[File, str]], list[str | None]]:
    """(each paper taken, with its tier; the kinds of set neither signer nor firm has one of)."""
    if not key:
        return [(f, NEAREST[-2]) for f in files], [] if files else [None]
    taken, missing = [], []
    near, own = {f["set_type"] for f in files if f["attorney"] in (key, None)}, any(f["attorney"] == key for f in files)
    for of in dict.fromkeys(f["set_type"] for f in files) or [None]:
        tier, found = pick.chosen(files, of, key, lambda f: (f["set_type"], f["attorney"]))
        taken += [(f, str(tier)) for f in found if tier in NEAREST]
        missing += [] if of in near or (of is None and own) else [of]
    return taken, missing


def _copy(taken: list[tuple[File, str]], dest: Path) -> list[File]:
    """Each paper once by its bytes, the nearest first, its name saying what it is and whose; a row for each."""
    rows: dict[str, File] = {}
    for f, tier in sorted(taken, key=lambda t: NEAREST.index(t[1])):
        if f["sha256"] not in rows:
            what = "base" if f["role"] == "base" else f"example - {words(f['set_type'], 'any set')}"
            whose = "firm standard" if f.get("standard_of") else words(f["attorney"], "firm")
            name = f"{what} - {whose} - {len(rows) + 1}.docx"
            shutil.copyfile(f["path"], dest / name)
            row = {"file_id": f["file_id"], "sha256": f["sha256"], "set_type": f["set_type"], "name": name}
            rows[f["sha256"]] = {**row, "tier": tier, "attorneys": []}
        rows[f["sha256"]]["attorneys"] += [f["attorney"]] if f["attorney"] else []
    return list(rows.values())


def _papers(got: File, signer: Signer, standard: Any, kind: str, to: Path) -> tuple[File, list[str]]:
    """``examples``, ``base`` and ``others`` in ``to``: for each kind of set the signer's own, else the firm's, else those
    that stand for its standard; else somebody's, apart. (What was chosen, the lines.)"""
    stand_ins, said = _standard(got, signer, standard, kind)
    files, near = (got["files"] + stand_ins, f"{signer.name} or the firm") if signer.key else (got["files"], "anybody")
    chose: File = {OTHERS: []}
    lines, absent, blank = [], [], "BLANK FORM, only where there is no finished paper: "
    for role, mark, what in (("examples", "", "FINISHED PAPER"), ("base", blank, "FORM")):
        mine = [f for f in files if f["role"] == role]
        taken, missing = _choose(mine, signer.key)
        chose[role] = _copy(taken, to / role)
        lines += [f"{mark}{to / role / row['name']}" for row in chose[role]]
        for of in missing if role == "examples" or not (chose["examples"] or chose["base"]) else []:
            others = _copy([(f, NEAREST[-1]) for f in mine if f["set_type"] == of and f["attorney"]], to / OTHERS)
            absent.append(f"NO {what} of {words(of or kind)} by {near}")
            absent += [f"ANOTHER PERSON'S, last resort, for content: {to / OTHERS / row['name']}" for row in others]
            chose[OTHERS] += others
    return chose, [*lines, *([said] if said else []), *absent]


def rules(got: File, kind: str, to: Path) -> list[str]:
    """``to``: the rules the Knowledge Base gives for the work, each with its id, whose, and how it is known. What to say."""
    given, unread = got["standards"], " and ".join(got["unread"])
    lines = [f"NOT ALL OF THE FIRM'S RULES COULD BE READ ({unread}): ask again"] if unread else []
    lines += [] if unread or any(s["binds"] for s in given) else [f"NO RULES recorded for {words(kind)}"]
    text = [*lines, "Follow each rule. If two disagree, a person's own wins, else the later listed."]
    text += [f"This goes to {n} people: only the whole client's rules are here."] if (n := got.get("several")) else []
    heads = {"other_work": OTHER_KINDS, "learned": f"## {LEARNED_HEADING}"}
    for s in given:
        text += [head] if (head := heads.pop(s["group"], "")) else []
        own = f"{got['name']}'s own, " if s["own"] else ""
        whence = f"{s['part']}, {own}{s['how']} {s['stated_on'] or 'on no date'}"
        whence += f"; only for reader: {words(s['reader'])}" if s["reader"] else ""
        whence += f"; only for matter: {words(s['subject'])}" if s["subject"] else ""
        whence += f"; recorded for {', '.join(s['kinds'])}" if s["group"] == "other_work" else ""
        line, said = f"- [{s['how'].replace('stated', 'rule')} {s['id'] or 'with no id'}] ({whence}):", s["words"]
        text += [f"{line} {said[0]}"] if len(said) == 1 else [line, *(f"  {i}. {w}" for i, w in enumerate(said, 1))]
    to.write_text("\n".join(text) + "\n", encoding="utf-8")
    return [str(to), *lines]


def scheduled(seat: Seat, home: Path, name: str, settings: Any) -> None:
    """What was kept for a scheduled run's work, laid before it starts. What cannot be read is said, and it goes on."""
    if not (work := next((e.get("work_kind") for e in settings.get("ready_made") or [] if e["name"] == name), None)):
        return
    (to := home / LIBRARY / slot(work)).mkdir(parents=True, exist_ok=True)
    if not (got := ops.knowledge_for(seat, work=work, scheduled=True))["ok"]:
        got = {"name": "", "standards": [], "unread": ["wording", "layout"]}
    rules(got, work, to / RULES)
    if got["name"]:
        likes(seat, to / PERSON, got["name"], got["name"], lambda _line: None)


def _voice(seat: Seat, examples: list[File], who: Signer, known: File, to: Path) -> tuple[File, list[str]]:
    """Both's finished papers in ``examples/voice``; whose each is, and how the signer says they write, in ``voice.txt``."""

    def read(rel: str) -> bytes | None:
        text = _need(ops.firm_files(seat, names=[SPECS + rel]), "THEM")["files"].get(SPECS + rel)
        return None if text is None else text.encode()

    own = voice.preferences_from(read, who.emails) if who.emails else voice.Prefs(voice.PREFS_NONE)
    spoken = [{"rule_id": s["id"], "attorney": known["name"] if s["own"] else None}
              for s in known["standards"] if s["binds"] and s["part"] == "wording"]  # fmt: skip
    sets = dict.fromkeys(f["set_type"] for f in examples) or [None]
    voices = {of or "": voice.select(examples, of, who.key or None, spoken, own.items) for of in sets}
    finals = {i for v in voices.values() for i in (*v.own.finals, *v.firm.finals)}
    labels: dict[str, str] = {}
    for n, f in enumerate((f for f in examples if f["file_id"] in finals), 1):
        name = f"examples/voice/{words(f['set_type'], 'any set')} - {words(f['attorney'], 'firm')} - {n}.docx"
        labels[f["file_id"]] = shutil.copyfile(f["path"], to / name) and name
    said = voice.brief([(words(of, "this document"), v) for of, v in voices.items()], who.name, labels, own.items)
    lines = [f"VOICE {(file := to / 'examples/voice.txt')}: write in it, and check the work against it", said]
    if said:
        file.write_text(said + "\n", encoding="utf-8")
    else:
        lines = ["VOICE: nothing to take it from; write as the papers here do"]
    if own.status == voice.PREFS_UNUSABLE:
        lines.append(f"{who.name}'s OWN PREFERENCES COULD NOT BE READ, ask again: {own.reason}")
    return {"preferences": own.status, "sets": {of: v.to_json() for of, v in voices.items()}}, lines


def _notes(seat: Seat, kind: str, to: Path) -> list[str]:
    names = list(dict.fromkeys(["all", kind.partition(".")[0], kind]))  # every kind's, then this one's
    got = ops.working_notes(seat, names=names)  # not read, they stop nothing
    held = {n: got["notes"].get(n) or ["none", ""] for n in names} if got["ok"] else {"all": [got["error"], ""]}
    if texts := [text.strip() for _state, text in held.values() if text]:
        to.write_text("\n\n".join([SMD_NOTES, *texts]) + "\n", encoding="utf-8")
    left = "; ".join(f"{n}.txt is {state}" for n, (state, text) in held.items() if not text and state != "none")
    return ([str(to), SMD_NOTES] if texts else []) + ([f"SMD NOTES LEFT OUT: {left}"] if left else [])
