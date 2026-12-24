"""What the Lead is told for one run, and what it says back.

It is told in one text: ``lead_brief.md`` and the request's facts the first time, afterwards only what is new. It
answers in ``answer.json``, one of three forms, and code makes every file the control reads of it: ``result.json``,
``build.json`` and the manifest the seat is given. A form it gets wrong comes back to it in words, unread by anyone.

    {"say": "lay", "matter_id", "kinds": [...], "signer"}
    {"say": "ready", "emails": {id: "answered" | "nothing_asked"}, "reply", "files", "acts", "kept", "corrections",
     "withdraws", "claims", "bills"}
    {"say": "already_answered", "message_id"}

``kept`` is how it stands by its work against a finding: ``{"finding", "because": {"file", "place", "quote"}}``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from control.coordinator.doors import ANSWERED, NOTHING_ASKED
from control.coordinator.limits import CORRECTION as OF_SMD
from control.coordinator.matter_acts import SEND
from control.coordinator.result import ASKED_TOO_SOON
from control.items.reasoning_inputs import paras
from control.ports import FILES_REFUSED
from control.workspace import home as hm
from control.workspace.runs import OPERATOR
from workrunner_adapters.seat_home import write_whole

if TYPE_CHECKING:
    from control.workspace.wiring import Setup

BRIEF = Path(__file__).with_name("lead_brief.md")
ANSWER, EXHIBITS = "answer.json", "exhibits.json"
CORRECTION = "smd_correction"
LAY, READY, ALREADY = "lay", "ready", "already_answered"
#: What its answer may say of the work beside what code writes itself, passed on as it is.
PASSED_ON = ("asks_firm", "acts", "kept", "claims", "bills", "corrections", "withdraws")

#: To an answer that asks the business something while there is still money to go on with.
TOO_SOON = "`asks_firm`: the work can still go on. Do all that can be done without that answer, and say `false`."
#: Another reply went to the same person while the work was under way.
ELSEWHERE = "answered_elsewhere"
#: What the seat may refuse that the Lead can settle, and how it is told. Any other refusal is not about the work.
REFUSED = {
    "email_not_addressed": "An email of this request has no verdict, or work was given for emails that ask nothing.",
    "empty_reply": "The reply is empty.",
    "reply_has_ssn": "The reply has a social security number in it.",
    "malformed_result": "The result is not in the form the business's system takes.",
    ELSEWHERE: "A reply to this same person has gone out since, perhaps to this same ask. Read it in "
    f"`{hm.SENT}`: if it answers this whole ask, say so with its id; if not, answer again.",
    "folder_ambiguous": "More than one folder goes by that path. Name the folder by its id.",
    "folder_not_found": "There is no such folder.",
    "revised_file_gone": "The file this is a new version of is no longer there.",
    "correction_not_addressed": "The correction is neither made in a file nor shown to be mistaken.",
    "not_a_delivered_file": "A correction makes new versions of the delivered files only.",
    "not_the_delivered_version": "The new version was not made from the file as it was delivered.",
    "base_changed": "The file this is a new version of has changed. Start from the copy that is there now.",
    ASKED_TOO_SOON: TOO_SOON,
    "act_no_matter": "Files of the matter are to go with the reply, and no matter was named.",
    "act_file_gone": "A file that was to go with the reply is not on the matter.",
    "act_file_changed": "A file that was to go with the reply has changed since you looked at it.",
    FILES_REFUSED: "The files cannot go with the reply: it carries PDFs only, three at most and 25 MB together, to the "
    "people here who may have them. Send none: say in the reply where on the matter they are.",
}

_FORMS = f"""\
## How you answer

Write `{ANSWER}` in the request's folder, then end. It is one JSON object, in one of these forms.

1. When you know what is wanted, and before any document is drafted, ask for what you need laid out:

   {{"say": "{LAY}", "matter_id": "", "kinds": [], "signer": ""}}

   The matter's id, the kinds of document from the list above, and who signs, by name. The shelf and the lines are laid
   out for them and you go on. Ask again when any of the three turns out otherwise.

2. The work is done:

   {{"say": "{READY}", "reply": "", "asks_firm": false, "emails": {{"<email id>": "{ANSWERED}"}}, "files": [], "acts": [], "kept": [],
    "corrections": [], "withdraws": []}}

   - `emails`: every email of the request, "{ANSWERED}" or "{NOTHING_ASKED}". When none asks for anything, the rest
     stays empty.
   - `asks_firm`: true only when all the request may cost is spent and the work still cannot go on without an answer
     that no file and no message holds. Before then it is sent back: do what can be done without it. The reply is that
     one question, and nothing is filed.
   - `files`: each `{{"path", "name", "folder", "started_from"}}`, or for a new version of a file on the matter
     `{{"path", "name", "revises": "<file id>", "base_sha256"}}`, the sha256 being of the copy you started from.
     `folder` is one of `{{"id"}}`, `{{"path"}}` or `{{"same_as": "<file id>"}}`, with `"asked"` when the thread names
     it: its own words. `started_from` is the example or form you began with. `"copy_asked"`, the thread's own words,
     when a copy was asked for.
   - `acts`, for work on the matter's files themselves: `{{"do": "move_file" | "rename_file", "file_id", "sha256",
     "to"}}`, `{{"do": "make_folder", "parent_id", "to"}}` or `{{"do": "send_file", "file_id", "sha256"}}`, which goes
     with the reply. `to` is a folder's id, or the new name; the sha256 is of the copy you looked at.
   - `kept`: a finding you were given that is mistaken: `{{"finding": "<its id>", "because": {{"file", "place",
     "quote"}}}}`, the quote word for word from where you say.
   - `corrections`: what a person here said about how they want documents: `{{"quote", "applies": "this_document" |
     "every_of_kind" | "every_document", "about", "whose": "own" | "firm" | "another"}}`. The quote is their whole
     sentence. `whose` is "own" for the writer's own way, "firm" when they say it is for everyone, "another" when they
     pass on someone else's wish.
   - `withdraws`: a numbered line in `inputs/profile.json` they take back: `{{"line": 1, "quote"}}`.

3. Someone here has already sent the answer: {{"say": "{ALREADY}", "message_id": "<the sent message's id>"}}
"""


_TOOLS = """\
## Your tools

`{command} <verb> {request} ...`, from any folder. Each prints the paths it wrote and ends with a line that says how it
went.

- `cases <words>`: the matters a name or number fits, with their ids.
- `fetch <file id>...`: those files as they are now, into `case-files/files/`, each with its sha256.
- `read <file id> <pages>`: those pages as text, into `pages/<file id>/`. `save <file id> <page> <text file>` keeps your
  own reading of a page you opened yourself.
- `prepare`: every page of the matter read, in the background, when much of it bears on the work. Ask again to see how
  it stands; wait for `ready` before you end.
- `library <kind>`: that kind's papers again, with those of others here where whoever signs has none. With no kind, what
  is laid out. `rules <kind>`: what is recorded of how that kind is written here; `rules exhibits` for exhibits.
- `examples-find <kind>`, then `examples-keep <kind> <id> --attorney "<who signed it>" --signed-as "<the line it signs
  with>" --why "<one line>"`: a finished paper found among the matters when the Library has none of the kind. Ask for
  the kind with `{lay}` afterwards.
- `exhibit records|bills|other <mark> <file id>[:without=<pages>]...`: one exhibit, built with its cover. Every
  exhibit is made with it, and never changed afterwards. Its file is the path it prints last.
"""


def tools(p: hm.Pass) -> str:
    """The commands it has (control/workspace/tools.py), as they are run for this request."""
    at = f"env PYTHONPATH={OPERATOR}:{OPERATOR / 'runners' / 'jobs'} {sys.executable} -m control.workspace.tools"
    return _TOOLS.format(command=at, request=p.request_id, lay=LAY).strip()


# -- told ------------------------------------------------------------------------------------------------------


def first(setup: Setup, p: hm.Pass) -> str:
    """The first run of a session: the work, the forms, and this request."""
    lines = [
        f"The request's folder: {p.home}",
        "Its emails, by id:",
        *(f"- {e['graph_id']}: from {e['sender']}, {e['received_at']}" for e in p["emails"]),
        f"The matter: {p.get('matter_id') or 'not known yet'}",
        f"The kinds of document the Library may hold: {', '.join(setup.kinds) or 'none'}",
        f"Who you act for signs as: {p.get('signer_name') or 'not settled yet'}",
    ]
    if p.get("follows"):
        lines.append(f"It follows an earlier request, whose work is in: {p.home.parent / str(p['follows'])}")
    for one in p.get("already_sent") or []:
        lines.append(f"A reply to the same person that may answer it already: message {one['sent_id']}")
    for code in p.get("refused_before") or []:
        lines.append(f"Work on it was not taken before: {REFUSED.get(code, code)}")
    if p.get("correction"):
        lines.append(corrected(p))
    brief = BRIEF.read_text(encoding="utf-8").strip()
    return "\n\n".join([brief, _FORMS.strip(), tools(p), "## This request", "\n".join(lines)])


def corrected(p: hm.Pass) -> str:
    files = [
        f"- {f['name']} in {f['folder_path']}: revises {f['file_id']}, base_sha256 {f['sha256']}"
        for f in p.get("delivered") or []
    ]
    head = (
        "SMD correction. SMD found this in the work. Put it right in a new version of the same file and change "
        "nothing else, or show that it is mistaken with a quote from the matter's papers under `kept`, its finding "
        f"`{CORRECTION}`. Nobody is written to about it."
    )
    return "\n".join([head, *files, str(p["correction"])])


def laid(p: hm.Pass) -> str:
    kinds = ", ".join(p.get("kinds") or []) or "no kind of document"
    who = p.get("signer_name") or "the business"
    return f"Laid out for {who}: {kinds}, under `library/`. The numbered lines are in `inputs/profile.json`. Go on."


def new_mail(p: hm.Pass) -> str:
    came = [
        f"- {e['graph_id']}: from {e['sender']}, {e['received_at']}" for e in p["emails"] if e["seq"] > p["told_seq"]
    ]
    head = "New messages came in on this request: `thread/after-claim.json`. Do what the thread asks now."
    new = [corrected(p)] if p.get("correction") and p["correction"] != p.get("told_correction") else []
    return "\n".join([*([head, *came] if came or not new else []), *new])


def sent_back(findings: Iterable[Mapping[str, Any]]) -> str:
    """Each finding of the check in one fixed form."""
    out = ["The check found this. Put each right and change nothing else, or answer it under `kept`."]
    for f in findings:
        at = " | ".join(str(f[k]) for k in ("file", "place") if f.get(k))
        out.append(f"\n- finding: {f['id']}\n  is not so: {f.get('says') or f.get('property')}")
        out += [f"  at: {at}"] if at else []
        out += [f"  words: {' '.join(str(f['quote']).split())}"] if f.get("quote") else []
        out += [f"  why: {f['why']}"] if f.get("why") else []
        if against := f.get("against"):
            out.append(f"  against: {against['where']} | {against['place']}: {' '.join(str(against['quote']).split())}")
    return "\n".join(out)


def refused(answer: Mapping[str, Any]) -> str:
    more = {k: answer[k] for k in ("emails", "replies", "paths", "names", "item") if answer.get(k)}
    said = f"The work was not taken: {REFUSED[str(answer['error'])]}"
    return f"{said}\n{json.dumps(more, ensure_ascii=False)}" if more else said


def not_in_form(faults: Sequence[str]) -> str:
    return "\n".join([f"`{ANSWER}` cannot be used yet:", *(f"- {f}" for f in faults)])


def no_such(what: str, code: str) -> str:
    return f"Nothing was laid out: {what} could not be found as you named it ({code})."


NO_ANSWER = f"You ended without a readable `{ANSWER}`. Carry on, and write it when you are done."
GO_ON = "The request is yours again. Carry on from where the work stands, and answer as before."
CUT_OFF = "You were cut off. Carry on from where the work stands."


# -- said ------------------------------------------------------------------------------------------------------


@dataclass
class Answer:
    say: str = ""
    raw: dict[str, Any] = field(default_factory=dict)
    faults: list[str] = field(default_factory=list)

    @property
    def work(self) -> bool:
        """Whether anything is to be filed, sent or done."""
        return any(self.raw.get(k) for k in ("reply", "files", "acts"))


def read(setup: Setup, p: hm.Pass) -> Answer | None:
    """Its answer, with whatever keeps it from being used; None when there is none."""
    raw = hm.read_json(p.home / ANSWER)
    if not isinstance(raw, dict) or not raw:
        return None
    got = Answer(str(raw.get("say") or ""), raw)
    judge = {LAY: _lay_faults, READY: _ready_faults, ALREADY: _already_faults}.get(got.say)
    got.faults = list(judge(setup, p, raw)) if judge else [f"`say` is one of: {LAY}, {READY}, {ALREADY}."]
    return got


def _lay_faults(setup: Setup, p: hm.Pass, raw: dict[str, Any]) -> Iterable[str]:
    kinds = raw.get("kinds")
    if not isinstance(kinds, list) or not set(map(str, kinds)) <= set(setup.kinds):
        yield f"`kinds` is a list of: {', '.join(setup.kinds) or 'nothing, this business has none'}."
    if not all(isinstance(raw.get(k, ""), str) for k in ("matter_id", "signer")):
        yield "`matter_id` and `signer` are texts."


def _already_faults(setup: Setup, p: hm.Pass, raw: dict[str, Any]) -> Iterable[str]:
    if silent(p):
        yield "A correction is made in a file or answered under `kept`: no message answers it."
    if not isinstance(raw.get("message_id"), str) or not raw["message_id"]:
        yield "`message_id` names the message that was sent."


def _listed(raw: Mapping[str, Any], key: str) -> bool:
    return isinstance(raw.get(key) or [], list) and all(isinstance(x, dict) for x in raw.get(key) or [])


def _ready_faults(setup: Setup, p: hm.Pass, raw: dict[str, Any]) -> Iterable[str]:
    if bad := [k for k in ("files", "acts", "kept", "corrections", "withdraws") if not _listed(raw, k)]:
        yield f"Each of these is a list of objects: {', '.join(bad)}."
        return
    yield from _verdict_faults(p, raw)
    if not isinstance(raw.get("reply") or "", str):
        yield "`reply` is a text."
    if silent(p) and raw.get("acts"):
        yield "A correction makes new versions of the delivered files, and does nothing else."
    if raw.get("asks_firm") is True and (silent(p) or raw.get("files") or raw.get("acts")):
        yield "With `asks_firm` there is the question in `reply` and nothing else, and a correction asks nobody."
    if silent(p) and not raw.get("files") and not shown(p, raw):
        yield "The correction is neither made in a file nor answered under `kept` with words found where you say."
    for f in raw.get("files") or []:
        if f.get("path") and f.get("name"):
            yield from _file_faults(p, f)
        else:
            yield "Each of `files` has a `path` and a `name`."


def _verdict_faults(p: hm.Pass, raw: Mapping[str, Any]) -> Iterable[str]:
    emails, want = raw.get("emails"), {e["graph_id"] for e in p["emails"]}
    if not isinstance(emails, dict) or set(emails) != want:
        yield f"`emails` has one verdict for each of: {', '.join(sorted(want))}."
    elif not set(map(str, emails.values())) <= {ANSWERED, NOTHING_ASKED}:
        yield f"A verdict is {ANSWERED} or {NOTHING_ASKED}."
    elif any(v == ANSWERED for v in emails.values()) and not raw.get("reply"):
        yield "An email is answered and there is no `reply`."
    elif ANSWERED not in emails.values() and any(raw.get(k) for k in ("reply", "files", "acts")) and want:
        yield "There is work or a reply, and no email it answers."


def silent(p: hm.Pass) -> bool:
    """Whether the request is a correction of its own: nobody wrote, and nobody is written to."""
    return p.get("origin") == OF_SMD


def shown(p: hm.Pass, raw: Mapping[str, Any]) -> str:
    """The words a correction is answered with, when they are where it says they are; else ""."""
    for one in raw.get("kept") or []:
        because = one.get("because") if isinstance(one.get("because"), dict) else {}
        said, path = " ".join(str(because.get("quote") or "").split()), _under(p.home, because.get("file"))
        if one.get("finding") == CORRECTION and said and path:
            data = path.read_bytes()
            texts = [x.text for x in paras(path.name, data)] or [data.decode("utf-8", errors="replace")]
            if any(said in " ".join(t.split()) for t in texts):
                return f"{because['file']} | {because.get('place') or ''} | {said}"
    return ""


def _file_faults(p: hm.Pass, f: Mapping[str, Any]) -> Iterable[str]:
    """Only what the build record cannot be made without; the rest is the check's to say."""
    if _exhibit(p.home, f):
        return
    if p.get("kinds") is None:
        yield f"{f['name']}: say what kind of document it is with `{LAY}` first."
        return
    began, shelf = f.get("started_from"), _shelf(p)
    if not began and f.get("revises"):
        return
    if shelf and _under(p.home, began) not in shelf:
        yield f"{f['name']}: `started_from` names the paper under `library/` it began with."


# -- made of it ------------------------------------------------------------------------------------------------


def _under(home: Path, said: Any) -> Path | None:
    path = (home / str(said)).resolve() if said else None
    return path if path and path.is_file() and path.is_relative_to(home.resolve()) else None


def _shelf(p: hm.Pass) -> set[Path]:
    root = p.home.resolve() / "library"
    return {f for kind in p.get("kinds") or [] for f in (root / kind).rglob("*.docx") if f.is_file()}


def _exhibit(home: Path, f: Mapping[str, Any]) -> dict[str, Any] | None:
    """The exhibit as the tool that built it recorded it, while its bytes are the ones recorded."""
    path = _under(home, f.get("path"))
    listed = (hm.read_json(home / EXHIBITS) or {}).get("files") or []
    sha = hashlib.sha256(path.read_bytes()).hexdigest() if path else ""
    return next((dict(e) for e in listed if sha and e.get("sha256") == sha), None)


def _built(p: hm.Pass, f: Mapping[str, Any]) -> dict[str, Any]:
    """One entry of the build record. A paper is held against its own kind's shelf."""
    home, name = p.home.resolve(), str(f["name"])
    if made := _exhibit(home, f):
        return {"name": name, "exhibit": True, **{k: made.get(k) for k in ("sha256", "mark", "pages")}}
    began, kinds = _under(home, f.get("started_from")), p.get("kinds") or []
    library = home / "library"
    own = began.relative_to(library).parts[0] if began and began.is_relative_to(library) else (kinds or [""])[0]

    def there(sub: str) -> list[str]:
        folder = library / own / sub
        found = sorted(folder.glob("*.docx")) if own and folder.is_dir() else []
        return [str(x.relative_to(home)) for x in found]

    out: dict[str, Any] = {"name": name, "exhibit": False, "examples": there("examples")}
    base = there("base")
    said = str(began.relative_to(home)) if began else ""
    if base:
        out["base"] = said if said in base else base[0]
    return out | ({"starting": said} if said and said not in base else {})


def _entry(p: hm.Pass, f: Mapping[str, Any]) -> dict[str, Any]:
    """One file of the result."""
    keep = {k: f[k] for k in ("revises", "base_sha256", "folder", "copy_asked") if f.get(k)}
    return {"path": str((p.home / str(f["path"])).resolve()), "name": str(f["name"]), **keep}


def _form(files: Sequence[Mapping[str, Any]], raw: Mapping[str, Any]) -> str:
    if files:
        return "revision" if all(f.get("revises") for f in files) else "new_document"
    return "acts" if raw.get("acts") else "answer"


def write_result(p: hm.Pass, raw: Mapping[str, Any]) -> None:
    """``result.json`` and ``build.json``, as the check reads them."""
    files = list(raw.get("files") or [])
    record: dict[str, Any] = {"files": [_built(p, f) for f in files]}
    if cover := (hm.read_json(p.home / EXHIBITS) or {}).get("cover"):
        record["cover"] = cover
    result = {
        "form": _form(files, raw), "message": "" if silent(p) else str(raw.get("reply") or ""), "matter_id": str(p.get("matter_id") or ""),
        "files": [_entry(p, f) for f in files], **{k: raw[k] for k in PASSED_ON if raw.get(k)},
    }  # fmt: skip
    write_whole(p.home / "build.json", json.dumps(record, indent=1, ensure_ascii=False))
    write_whole(p.home / "result.json", json.dumps(result, indent=1, ensure_ascii=False))


def manifest(p: hm.Pass, answer: Mapping[str, Any]) -> dict[str, Any]:
    """The result as the seat takes it (coordinator/result.py), of the files as they are on the disk now."""
    emails = {e["graph_id"]: ANSWERED for e in p["emails"]}
    head: dict[str, Any] = {"mail_seq_seen": p["told_seq"], "matter_id": str(p.get("matter_id") or "")}
    if answer.get("say") == ALREADY:
        return head | {"verdicts": emails, "reply_text": "", "already_answered": answer["message_id"], "items": []}
    if silent(p) and not answer.get("files"):
        return head | {"verdicts": {}, "reply_text": "", "items": [], "refutes": shown(p, answer)}
    items = []
    listed = hm.read_json(p.home / "result.json") or {}
    for f in listed.get("files") or [] if answer.get("files") else ():
        data = Path(f["path"]).read_bytes()
        folder = {k: v for k, v in (f.get("folder") or {}).items() if k != "asked"}
        where = {k: f[k] for k in ("revises", "base_sha256")} if f.get("revises") else {"folder": folder}
        items.append({"name": f["name"], "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), **where})
    reply = "" if silent(p) else str(answer.get("reply") or "")
    more: dict[str, Any] = {}
    if answer.get("asks_firm") is True and reply and not items:
        more = {"asks_firm": True, "spent_usd": p["lead"]["usd"]}
    elif sends := [a for a in answer.get("acts") or [] if a.get("do") == SEND]:
        more = {"sends": [{k: str(a.get(k) or "") for k in ("file_id", "sha256")} for a in sends]}
    return head | {"verdicts": dict(answer["emails"]), "reply_text": reply, "items": items, **more}


__all__ = [
    "ANSWER",
    "CUT_OFF",
    "EXHIBITS",
    "GO_ON",
    "NO_ANSWER",
    "REFUSED",
    "Answer",
    "corrected",
    "first",
    "laid",
    "manifest",
    "new_mail",
    "no_such",
    "not_in_form",
    "read",
    "refused",
    "sent_back",
    "write_result",
]
