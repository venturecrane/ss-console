"""The Document Library and the client's Standards as the agents read them: one person's own over a client-wide layer.
Papers and words are given as they are, never summed up. A failed read is said, never called empty or left half laid."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from collections import namedtuple
from pathlib import Path
from typing import Any

from tasks.wording_rules_store import LEARNED_HEADING, name_key as _fold
from operator_connector_sdk.library import pick, voice  # pyright: ignore[reportMissingImports] - the jobs venv's
from workspace_broker.knowledge_for import people_of

from document_deliverables.plumbing import LIBRARY, REQUEST_DIR, RULES, Row, Seat, later, ops
from document_deliverables.plumbing.reads import ROSTER
from document_deliverables.plumbing.thread import PERSON, person, read_json, text_of

SETTING, SPECS = "firm_standard_attorney", "specs/"
OTHERS, CHOICE, SENDER = "others", "choice.json", "the person who sent it"
SMD_NOTES = ("SMD's working notes, not the firm's words: the request, the rules file and the firm's examples win over "
             "them, and they are never quoted or mentioned to the firm.")  # fmt: skip
OTHER_KINDS = "For other kinds of document: the paper this one starts from first, then these; say when you use one."
RANK = (pick.ATTORNEY, pick.FIRM, pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET, "anybody", "another_person")
File = dict[str, Any]
#: ``asker``: the address of who sent the request, for work that is nobody else's.
Whose = namedtuple("Whose", "key name source hold emails asker", defaults=("", "", "everybody's papers", "", (), ""))


class _NotRead(OSError): ...  # a read this cannot do without; its message is the line the agent is shown


def _need(got: dict[str, Any], what: str, always: bool = True) -> dict[str, Any]:
    """The answer, or :class:`_NotRead`; with ``always`` off, a plain refusal by the Operator is given back."""
    again = later(code := "" if got["ok"] else str(got["error"]))
    if code and (again or always):
        raise _NotRead(f"{what} COULD NOT BE READ ({code}): {'ask again' if again else 'it is not known to be empty'}")
    return got


def _words(value: Any, default: str = "") -> str:
    return " ".join(re.sub(r"[^\w -]|_", " ", str(value or "")).split()) or default


def _fits(asked: str, name: str) -> bool:
    """Whether ``asked`` is this person: the whole name or the surname, with or without a title or an ending."""
    cut = r"^(mr|mrs|ms|mx|miss|dr)\b\.? *|,? +(esq(uire)?|jr|sr|ii|iii|iv)\.?$"
    want, full = (re.sub(cut, "", _fold(n)) for n in (asked, name))
    return bool(want) and want in (full, full.split(" ")[-1])


def _whose(seat: Seat, home: Path, row: Row, who: str, people: dict[str, list[str]] | None) -> Whose:
    """The one named with ``--for``; else the sender, when one of the firm's own; else the one person the request
    names in full, a "Signing ...:" line first; else the matter's; else nobody (no ``key``), ``hold`` saying why."""
    if people is None:
        return Whose(hold="roster_unreadable")

    def one(name: str, source: str) -> Whose:
        return Whose(_fold(name), name, source, "", people.get(name, []))

    if who and people:
        fits = [n for n in people if _fits(who, n)]
        return one(fits[0], "named with --for") if len(fits) == 1 else Whose(hold="not_one_person")
    head, _, body = text_of(home / REQUEST_DIR / "request.txt").partition("\n")
    wrote = set(re.findall(r"[^\s<>:,;]+@[^\s<>,;]+", head.casefold()))
    if sender := next((n for n, emails in people.items() if wrote & {*emails}), ""):
        return one(sender, SENDER)
    for text in (*re.findall(r"(?im)^\s*(?:requesting|signing|responsible)\s+\w+\s*:(.+)$", body), body):
        named = [n for n in people if " " in n and f" {_fold(_words(n))} " in f" {_fold(_words(text))} "]
        if len(named) == 1:
            return one(named[0], "the one person the request names")
    got = ops.responsible_attorney(seat, matter_id=row.matter_id) if row.matter_id else {"ok": True}
    name = " ".join(str(_need(got, "THE MATTER'S RESPONSIBLE PERSON", False).get("name") or "").split())
    if who:  # no roster to look in: the matter's person when the name is theirs, else the name as given
        return one(name if _fits(who, name) else " ".join(who.split()), "named with --for")
    if not got["ok"] or (name and people and _fold(name) not in map(_fold, people)):
        return Whose(hold="responsible_person_not_on_the_roster" if name else "responsible_person_not_read")
    return one(name, "the matter's responsible person") if name else Whose(asker=min(wrote, default=""))


def _standard(got: dict[str, Any], whose: Whose, named: Any, kind: str) -> tuple[list[File], str]:
    """The named person's papers that stand for the firm's, where signer and firm have none, and what is said of it."""
    if not isinstance(named, str) or not (key := _fold(named)):
        why = f"FIRM STANDARD NOT SET: {SETTING} is not one person's name, so no one's papers stand for the firm's"
        return [], "" if named is None else why
    named = " ".join(named.split())
    if key not in got["attorneys"]:
        return [], f"FIRM STANDARD: {named} is named for it and the library holds no paper of theirs"
    held = [e for e in got["files"] if e["attorney"] in (None, whose.key or None)]
    sets = {e["set_type"] for e in held if e["role"] == "examples"}
    own = any(e["attorney"] and e["role"] == "examples" for e in held)  # beside it, one of no kind of set never stands
    theirs = [e for e in got["files"] if e["attorney"] == key]
    finished = [e for e in theirs if e["role"] == "examples" and not sets & {e["set_type"], None}]
    done = [e for e in finished if e["set_type"] or not own]
    done += [e for e in theirs if e["role"] == "base" and not held]
    found = [{**e, "standard_of": named} for e in done]
    line = f"FIRM STANDARD of {', '.join(dict.fromkeys(_words(e['set_type'] or kind) for e in found))}: from {named}'s"
    signer = f"; the caption, signature block and any personal details are {whose.name}'s, not {named}'s"
    return found, f"{line} paper{signer if whose.key else ''}" if found else ""


def _taken(files: list[File], key: str) -> tuple[list[tuple[File, str]], list[str | None]]:
    """(each paper, with its tier; the sets neither person nor firm has). Never another set's, ``pick``'s last tier."""
    if not key:
        return [(e, "anybody") for e in files], [] if files else [None]
    out, missing = [], []
    near, own = {e["set_type"] for e in files if e["attorney"] in (key, None)}, any(e["attorney"] == key for e in files)
    for st in dict.fromkeys(e["set_type"] for e in files) or [None]:
        tier, found = pick.chosen(files, st, key, lambda e: (e["set_type"], e["attorney"]))
        out += [(e, str(tier)) for e in found if tier in RANK]
        missing += [] if st in near or (st is None and own) else [st]
    return out, missing


def _write(taken: list[tuple[File, str]], dest: Path) -> list[dict[str, Any]]:
    """Each paper once by its bytes, under its nearest tier, its name saying whose it is; the record's rows."""
    rows: dict[str, dict[str, Any]] = {}
    for e, tier in sorted(taken, key=lambda t: RANK.index(t[1])):
        if e["sha256"] not in rows:
            what = "base" if e["role"] == "base" else f"example - {_words(e['set_type'], 'any set')}"
            whose = "firm standard" if e.get("standard_of") else _words(e["attorney"], "firm")
            name = f"{what} - {whose} - {len(rows) + 1}.docx"
            shutil.copyfile(e["path"], dest / name)
            rows[e["sha256"]] = {k: e[k] for k in ("file_id", "sha256", "set_type")}
            rows[e["sha256"]] |= {"name": name, "tier": tier, "attorneys": []}
        rows[e["sha256"]]["attorneys"] += [e["attorney"]] if e["attorney"] else []
    return list(rows.values())


def _papers(got: dict[str, Any], whose: Whose, named: Any, kind: str, folder: Path) -> tuple[dict[str, Any], list[str]]:
    standing, said = _standard(got, whose, named, kind)
    files = got["files"] + ([{**e, "attorney": None} for e in standing] if whose.key else [])
    record: dict[str, Any] = {OTHERS: []}
    lines, absent = [], []
    for role, mark in (("examples", ""), ("base", "BLANK FORM, only where there is no finished paper: ")):
        mine = [e for e in files if e["role"] == role]
        taken, missing = _taken(mine, whose.key)
        record[role] = _write(taken, folder / role)
        lines += [f"{mark}{folder / role / r['name']}" for r in record[role]]
        for st in missing if role == "examples" or not (record["examples"] or record["base"]) else []:
            what = f"{'FORM' if role == 'base' else 'FINISHED PAPER'} of {_words(st or kind)}"
            absent.append(f"NO {what} by {f'{whose.name} or the firm' if whose.key else 'anybody'}")
            theirs = [(e, RANK[-1]) for e in mine if e["set_type"] == st and e["attorney"]]
            others = _write(theirs, folder / OTHERS)
            absent += [f"ANOTHER PERSON'S, last resort, for content: {folder / OTHERS / r['name']}" for r in others]
            record[OTHERS] += others
    return record, [*lines, *([said] if said else []), *absent]


def _rules(got: dict[str, Any], kind: str, dest: Path) -> tuple[list[str], list[File], dict[str, str]]:
    """``dest``: what the Knowledge Base says applies: everybody's rules for the kind, the person's own, both's for other
    kinds, then what was learned. Then those of the wording that bind, for the voice; last, each id marked, and how."""
    given, unread = got["standards"], " and ".join(got["unread"])
    lines = [f"NOT ALL OF THE FIRM'S RULES COULD BE READ ({unread}): ask again"] if unread else []
    lines += [] if unread or any(s["binds"] for s in given) else [f"NO RULES recorded for {_words(kind)}"]
    text = [*lines, "Follow each rule. If two disagree, a person's own wins, else the later listed."]
    text += [f"This goes to {n} people: only the whole client's rules are here."] if (n := got.get("several")) else []
    heads = {"other_work": OTHER_KINDS, "learned": f"## {LEARNED_HEADING}"}
    for s in given:
        text += [head] if (head := heads.pop(s["group"], "")) else []
        own, how, said = f"{got['name']}'s own, " if s["own"] else "", s["how"], s["words"]
        whence = f"{s['part']}, {own}{how} {s['stated_on'] or 'on no date'}"
        only = (("reader", s["reader"]), ("matter", s["subject"]))
        whence += "".join(f"; only for {k}: {_words(v)}" for k, v in only if v)
        whence += f"; recorded for {', '.join(s['kinds'])}" if s["group"] == "other_work" else ""
        line = f"- [{how.replace('stated', 'rule')} {s['id'] or 'with no id'}] ({whence}):"
        text += [f"{line} {said[0]}"] if len(said) == 1 else [line, *(f"  {i}. {w}" for i, w in enumerate(said, 1))]
    dest.write_text("\n".join(text) + "\n", encoding="utf-8")
    spoken = [{"rule_id": s["id"], "attorney": got["name"] if s["own"] else None}
              for s in given if s["binds"] and s["part"] == "wording"]  # fmt: skip
    return [str(dest), *lines], spoken, {s["id"]: s["how"] for s in given if s["group"] != "other_work" and s["id"]}


def scheduled(seat: Seat, home: Path, name: str, settings: Any) -> None:
    """What was kept for a scheduled run's work, laid before it starts. What cannot be read is said, and it goes on."""
    if not (work := next((e.get("work_kind") for e in settings.get("ready_made") or [] if e["name"] == name), None)):
        return
    (folder := home / LIBRARY / slot(work)).mkdir(parents=True, exist_ok=True)
    if not (got := ops.knowledge_for(seat, work=work, scheduled=True))["ok"]:
        got = {"name": "", "standards": [], "unread": ["wording", "layout"]}
    _rules(got, work, folder / RULES)
    if got["name"]:
        person(seat, folder / PERSON, got["name"], got["name"], lambda _line: None)


def _voice(seat: Seat, examples: list[File], whose: Whose, rules: Any, folder: Path) -> tuple[Any, list[str]]:
    """Finished papers of both layers in ``examples/voice/``; whose, and the person's own words, in ``voice.txt``."""

    def read(rel: str) -> bytes | None:
        text = _need(ops.firm_files(seat, names=[SPECS + rel]), "THEM")["files"].get(SPECS + rel)
        return None if text is None else text.encode()

    prefs = voice.preferences_from(read, whose.emails) if whose.emails else voice.Prefs(voice.PREFS_NONE)
    sets = dict.fromkeys(e["set_type"] for e in examples) or [None]
    voices = {st or "": voice.select(examples, st, whose.key or None, rules, prefs.items) for st in sets}
    finals = {f for v in voices.values() for f in (*v.own.finals, *v.firm.finals)}
    labels: dict[str, str] = {}
    for n, e in enumerate((e for e in examples if e["file_id"] in finals), 1):
        name = f"examples/voice/{_words(e['set_type'], 'any set')} - {_words(e['attorney'], 'firm')} - {n}.docx"
        labels[e["file_id"]] = shutil.copyfile(e["path"], folder / name) and name
    said = voice.brief([(_words(s, "this document"), v) for s, v in voices.items()], whose.name, labels, prefs.items)
    told, lines = folder / "examples" / "voice.txt", ["VOICE: nothing to take it from; write as the papers here do"]
    if said:
        told.write_text(said + "\n", encoding="utf-8")
        lines = [f"VOICE {told}: write in it, and check the work against it", said]
    if prefs.status == voice.PREFS_UNUSABLE:
        lines.append(f"{whose.name}'s OWN PREFERENCES COULD NOT BE READ, ask again: {prefs.reason}")
    return {"preferences": prefs.status, "sets": {s: v.to_json() for s, v in voices.items()}}, lines


def _notes(seat: Seat, kind: str, dest: Path) -> list[str]:
    names = list(dict.fromkeys(["all", kind.partition(".")[0], kind]))  # every kind's, then this one's
    got = ops.working_notes(seat, names=names)
    held = {n: got["notes"].get(n) or ["none", ""] for n in names} if got["ok"] else {"all": [got["error"], ""]}
    if texts := [text.strip() for _state, text in held.values() if text]:
        dest.write_text("\n\n".join([SMD_NOTES, *texts]) + "\n", encoding="utf-8")
    left = "; ".join(f"{n}.txt is {state}" for n, (state, text) in held.items() if not text and state != "none")
    return ([str(dest), SMD_NOTES] if texts else []) + ([f"SMD NOTES LEFT OUT: {left}"] if left else [])


def slot(kind: Any) -> str:
    """The kind as its folder is named: never a path out of the row's own."""
    return "_".join(re.findall(r"[a-z0-9.]+", str(kind or "").casefold())).strip(".")


def lay(seat: Seat, home: Path, row: Row, kind: str = "", who: str = "", *, settings: Any) -> tuple[bool, list[str]]:
    """(whether it was laid, the lines the tool prints). With no ``kind``, the kinds there are. A kind's folder is
    emptied first, so nothing chosen for somebody else is read as this answer's. ``settings``: this firm's own entry."""
    folder = home / LIBRARY / ((kind := slot(kind)) or "none")
    shutil.rmtree(folder, ignore_errors=True)
    try:
        with tempfile.TemporaryDirectory(dir=home) as data:
            got = _need(ops.library(seat, kind=kind, dest=data), "THE LIBRARY")
            for f in got["files"]:
                f["path"] = path = Path(data) / f"{f['sha256']}.docx"
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != f["sha256"]:
                    raise _NotRead("THE LIBRARY COULD NOT BE READ WHOLE: ask again")
            lines = _lay(seat, home, row, kind, who, settings.get(SETTING), got, folder) if kind else []
    except _NotRead as why:
        shutil.rmtree(folder, ignore_errors=True)
        return False, [str(why)]
    if got["files"]:
        return True, lines
    about = read_json(home.parent / "library-keeper/kinds.json", {})  # the upkeep's: a help, never a reason to hide one
    about = {k: v.get("describe") for k, v in about.items() if type(v) is dict} if type(about) is dict else {}
    held = f"THE LIBRARY HOLDS {'these kinds' if got['kinds'] else 'no papers yet'}"
    return True, [*lines, held, *(f"{k}: {about.get(k) or ''}" for k in got["kinds"])]


def _lay(seat: Seat, home: Path, row: Row, kind: str, who: str, named: Any, got: Any, folder: Path) -> list[str]:
    files = _need(ops.firm_files(seat, names=[ROSTER]), "THE FIRM'S PEOPLE")["files"]
    people = people_of(files.get(ROSTER))
    whose = _whose(seat, home, row, who, people)
    if who and whose.hold:
        raise _NotRead(f"--for MATCHED NO ONE PERSON ({whose.hold}); the firm's people: {', '.join(people or {})}")
    for sub in ("base", "examples/voice", OTHERS):
        (folder / sub).mkdir(parents=True)
    lines = [f"CHOSEN FOR {whose.name or 'nobody'}: {whose.source} {whose.hold}".strip()]
    if others := [n for n in people or {} if _fold(n) != whose.key]:
        lines.append(f"IF SOMEBODY ELSE SIGNS IT, ask again with --for and the name: {', '.join(others)}")
    if row.raw.get("delivered"):
        lines.append("A REVISION keeps the signer of the document as it stands: if that is not them, ask with --for")
    if whose.source != SENDER and whose.emails:  # else theirs are beside the request
        person(seat, folder / PERSON, whose.name, whose.name, lines.append)
    of = {"person": whose.name or whose.asker, "subject": str(row.raw.get("matter_number") or "")}
    ruled, reach, marked = _rules(_need(ops.knowledge_for(seat, work=kind, **of), "THE RULES"), kind, folder / RULES)
    record, laid = _papers(got, whose, named, kind, folder)
    spoken, told = _voice(seat, [f for f in got["files"] if f["role"] == "examples"], whose, reach, folder)
    kept = {"kind": kind, "attorney": whose.key, "source": whose.source, "hold": whose.hold, **record, "voice": spoken,
            "name": whose.name, "person": [*whose.emails, of["person"]][0], "rules": marked}  # fmt: skip
    (folder / CHOICE).write_text(json.dumps(kept, indent=1), encoding="utf-8")
    return [*lines, *ruled, *_notes(seat, kind, folder / "smd-notes.txt"), *laid, *told]
