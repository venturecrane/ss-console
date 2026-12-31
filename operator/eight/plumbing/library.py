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

from tasks.wording_rules_store import (KINDS, LEARNED, LEARNED_HEADING, NAMED_IN_RULE, OPERATOR_EMAILS, covers_kind,
                                       learned, name_key as _fold)  # fmt: skip
from operator_connector_sdk.library import pick, roster, voice  # pyright: ignore[reportMissingImports] - the jobs venv's

from eight.plumbing import LIBRARY, REQUEST_DIR, RULES, Row, Seat, later, ops
from eight.plumbing.thread import PERSON, person, read_json, text_of

SETTING, SPECS, ROSTER = "firm_standard_attorney", "specs/", f"{Path(roster.DEFAULT_DIR).name}/{roster.FILE_NAME}"
WORDING, LAYOUT = (f"{SPECS}classes/work_product/{n}.json" for n in ("wording", "layout"))
OTHERS, CHOICE, SENDER = "others", "choice.json", "the person who sent it"
SMD_NOTES = ("SMD's working notes, not the firm's words: the request, the rules file and the firm's examples win over "
             "them, and they are never quoted or mentioned to the firm.")  # fmt: skip
OTHER_KINDS = "For other kinds of document: the paper this one starts from first, then these; say when you use one."
RANK = (pick.ATTORNEY, pick.FIRM, pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET, "anybody", "another_person")
File = dict[str, Any]
Whose = namedtuple("Whose", "key name source hold emails", defaults=("", "", "everybody's papers", "", ()))


class _NotRead(OSError): ...  # a read this cannot do without; its message is the line the agent is shown


def _need(got: dict[str, Any], what: str, always: bool = True) -> dict[str, Any]:
    """The answer, or :class:`_NotRead`; with ``always`` off, a plain refusal by the Operator is given back."""
    again = later(code := "" if got["ok"] else str(got["error"]))
    if code and (again or always):
        raise _NotRead(f"{what} COULD NOT BE READ ({code}): {'ask again' if again else 'it is not known to be empty'}")
    return got


def _words(value: Any, default: str = "") -> str:
    return " ".join(re.sub(r"[^\w -]|_", " ", str(value or "")).split()) or default


def _people(text: str | None) -> dict[str, set[str]] | None:
    """The roster's names and their addresses. {}: none installed. None: one is and cannot be read: never a guess."""
    try:
        listed = json.loads(text)["attorneys"] if text and text.strip() else []
        out = {" ".join(p["name"].split()): {e.strip().casefold() for e in p.get("emails") or []} for p in listed}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return out if all(out) and (out or not (text or "").strip()) else None


def _fits(asked: str, name: str) -> bool:
    """Whether ``asked`` is this person: the whole name or the surname, with or without a title or an ending."""
    cut = r"^(mr|mrs|ms|mx|miss|dr)\b\.? *|,? +(esq(uire)?|jr|sr|ii|iii|iv)\.?$"
    want, full = (re.sub(cut, "", _fold(n)) for n in (asked, name))
    return bool(want) and want in (full, full.split(" ")[-1])


def _whose(seat: Seat, home: Path, row: Row, who: str, people: dict[str, set[str]] | None) -> Whose:
    """The one named with ``--for``; else the sender, when one of the firm's own; else the one person the request
    names in full, a "Signing ...:" line first; else the matter's; else nobody (no ``key``), ``hold`` saying why."""
    if people is None:
        return Whose(hold="roster_unreadable")

    def one(name: str, source: str) -> Whose:
        return Whose(_fold(name), name, source, "", people.get(name, set()))

    if who and people:
        fits = [n for n in people if _fits(who, n)]
        return one(fits[0], "named with --for") if len(fits) == 1 else Whose(hold="not_one_person")
    head, _, body = text_of(home / REQUEST_DIR / "request.txt").partition("\n")
    wrote = set(re.findall(r"[^\s<>:,;]+@[^\s<>,;]+", head.casefold()))
    if sender := next((n for n, emails in people.items() if emails & wrote), ""):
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
    return one(name, "the matter's responsible person") if name else Whose()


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


def _clauses(rule: Any, reach: str) -> list[str]:
    """A rule's own words, one clause an item; [] for a record that cannot be followed."""
    if not isinstance(rule, dict) or not isinstance(rule.get(reach), list):
        return []
    parts = [c for k in ("compiled", "prose") if type(rule.get(k)) is list for c in rule[k] if type(c) is dict]
    said = [" ".join(str(c.get("text") or "").split()) for c in (parts if reach == "doc_classes" else [])]
    return [s for s in said if s] or [s for s in [" ".join(str(rule.get("text") or "").split())] if s]


def _rules(files: Any, kind: str, whose: Whose, on: Any, dest: Path) -> tuple[list[str], list[File], dict[str, str]]:
    """``dest``: the firm's rules for the kind, the person's own, both's for other kinds, then what was learned; never
    another person's or matter's: a layout rule's owner and kinds are its wording rule's. Last, each id marked, and how."""
    kept, unread, owner = [], {}, {}
    for reach, name, rel in (("doc_kinds", "wording", WORDING), ("doc_classes", "layout", LAYOUT)):
        try:
            rules = json.loads(files[rel])["rules"] if files.get(rel) is not None else []
        except (ValueError, KeyError, TypeError):
            rules = None
        for rule in rules if isinstance(rules, list) else [{}]:
            if not (said := _clauses(rule, reach)):
                unread[name] = True
                continue
            owner |= {rid: rule} if (rid := str(rule.get("rule_id") or "")) and name == "wording" else {}
            of = rule if name == "wording" else owner.get(rid, {})
            if rule is not of and (said == _clauses(of, "doc_kinds") or not of and "wording" in unread):
                continue  # the same words in both files, once; or perhaps another person's: not shown, the reading said
            kinds = of.get("doc_kinds") or rule[reach] or KINDS  # all of KINDS, or none said: every document
            ours = not of.get("matter") or _fold(of["matter"]) == _fold(on)
            if ours and kinds != [OPERATOR_EMAILS] and (not (who := of.get("attorney")) or _fold(who) == whose.key):
                here = covers_kind(kinds, kind.partition(".")[0]) or NAMED_IN_RULE in kinds
                if here or not learned(of):  # learned on one kind of paper, it says nothing of another
                    rank = 3 if learned(of) else int(bool(who)) if here else 2
                    kept.append((rank, str(of.get("at") or ""), name, said, rid, of, kinds))
    lines = [f"NOT ALL OF THE FIRM'S RULES COULD BE READ ({' and '.join(unread)}): ask again"] if unread else []
    lines += [] if unread or any(k[0] < 2 for k in kept) else [f"NO RULES recorded for {_words(kind)}"]
    text = [*lines, "Follow each rule. If two disagree, a person's own wins, else the later listed."]
    for rank, _at, name, said, rid, of, kinds in sorted(kept, key=lambda k: k[:2]):  # as stated
        head = ["", "", OTHER_KINDS, f"## {LEARNED_HEADING}"][rank]
        text += [head] if head and head not in text else []
        sort, own = LEARNED if rank == 3 else "stated", f"{whose.name}'s own, " if of.get("attorney") else ""
        whence = f"{name}, {own}{sort} {of.get('stated_on') or 'on no date'}"
        whence += "".join(f"; only for {k}: {_words(of[k])}" for k in ("reader", "matter") if of.get(k))
        whence += f"; recorded for {', '.join(map(str, kinds))}" if rank == 2 else ""
        line = f"- [{sort.replace('stated', 'rule')} {rid or 'with no id'}] ({whence}):"
        text += [f"{line} {said[0]}"] if len(said) == 1 else [line, *(f"  {i}. {s}" for i, s in enumerate(said, 1))]
    dest.write_text("\n".join(text) + "\n", encoding="utf-8")
    marked = {k[4]: LEARNED if k[0] == 3 else "stated" for k in kept if k[0] != 2 and k[4]}
    return [str(dest), *lines], [k[5] for k in kept if k[0] < 2 and k[2] == "wording"], marked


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
    about = read_json(
        home.parent / "library-keeper/kinds.json", {}
    )  # the upkeep's: a help, never a reason to hide the kind
    about = {k: v.get("describe") for k, v in about.items() if type(v) is dict} if type(about) is dict else {}
    held = f"THE LIBRARY HOLDS {'these kinds' if got['kinds'] else 'no papers yet'}"
    return True, [*lines, held, *(f"{k}: {about.get(k) or ''}" for k in got["kinds"])]


def _lay(seat: Seat, home: Path, row: Row, kind: str, who: str, named: Any, got: Any, folder: Path) -> list[str]:
    files = _need(ops.firm_files(seat, names=[ROSTER, WORDING, LAYOUT]), "THE FIRM'S PEOPLE AND RULES")["files"]
    people = _people(files.get(ROSTER))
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
    if whose.source != SENDER:  # whose own are beside the request
        person(seat, folder / PERSON, whose.name, sorted(whose.emails), lines.append)
    ruled, reach, marked = _rules(files, kind, whose, row.raw.get("matter_number"), folder / RULES)
    record, laid = _papers(got, whose, named, kind, folder)
    spoken, told = _voice(seat, [f for f in got["files"] if f["role"] == "examples"], whose, reach, folder)
    kept = {"kind": kind, "attorney": whose.key, "source": whose.source, "hold": whose.hold, **record, "voice": spoken,
            "name": whose.name, "rules": marked}  # fmt: skip
    (folder / CHOICE).write_text(json.dumps(kept, indent=1), encoding="utf-8")
    return [*lines, *ruled, *_notes(seat, kind, folder / "smd-notes.txt"), *laid, *told]
