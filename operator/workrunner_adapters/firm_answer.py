"""The firm's reply to a job's one fixed question, bound to the waiting job by code (map piece 2b).

A job may ask the firm one question written by code from its kind's fixed list (seat_job.py ``ask_firm``).
The firm answers in the requester's thread. Each later sitting of the waiting job reads that thread from the
seat (seat_answers.py ``answer_thread``: every message received after the question was asked) and, here:

1. TAKES THE ANSWER. The first message from the requester (the request email's own sender, the thread rule
   the seat's additions follow, workspace_broker/drafting_additions.py) after the question is its answer,
   whatever it names (2026-12-13): the job's own answer reads decide what it means, and anything it adds
   beyond the question is read there, never by the broker's new-request cut (workspace_broker/
   drafting_new_ask.py ``asks_new``, which read "Form rogs for Alpha only, please." as a new request and left
   the job waiting). Not an answer: an email the seat already took as a request of its own (``queued``: the
   broker queued a job for it, of another kind). Its own words are the reply above any quoted or forwarded
   part (``own_words``); a forwarded email's files are its own.
2. JUDGES IT by what the kind declares the question's answer is (kind.toml ``[questions.<code>] answer``,
   workrunner/core/declaration.py ``AnswerSpec``):
   - ``text``: the reply's own words, when they say anything beyond thanks. Which discovery a planned job
     prepares (``set_unclear``) is answered this way: a reply naming only a party ("Jane Doe", "the driver",
     "both") is taken, and the order's planner reads it with the request (packs/law_ca/documents/planned.py);
   - ``choice``: the reply names one (``pick = "one"``) or at least one (``"some"``) of ``choices``, read by
     the one grammar of set names (records_contract/set_names.py ``filed``);
   - ``attachment_or_text``: the files attached (a PDF or a Word file, inline or not, never a picture) laid into the
     job's matter files, or else words saying where, with the matter's files pulled again. A reply whose
     attachments the seat could not list (``attachments_unread``) is not judged yet: the job keeps waiting and
     the thread is read again on each offer, until the question's own deadline;
   - ``library``: the firm's Document Library holding it (seat_job.py ``example_arrived`` runs first). A
     reply while it still holds none is not usable: a file attached to a reply is never stocked from here. The
     library takes a firm's own finished paper only by stocking: SMD's (jobs library-stock and the root
     writer), or the workspace's library keeper (stock_keeper.py, switched on per workspace), which stocks
     the attorneys' own finals from the firm's matters through the same root writer.
3. Usable: the answer is recorded through the runner's own signal (workrunner/core/signals.py ``answer``) and
   the job goes on from the step that asked, the answer in its inputs (``ctx.answer``). Not usable, or a
   question that declares no answer: the job ends ``needs_smd:<code>``. The firm is never asked again: a job
   is asked once (seat_job.py ``ask_firm``).

Switched on per workspace (ops-machine/workspaces.json ``workrunner.firm_answers``), on for ashton-price only;
off, a job waits on its question for SMD exactly as before.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from records_contract import set_names
from workrunner.core import signals, store
from workrunner.core.declaration import AnswerSpec, KindDecl
from workrunner.standins.clock import SystemClock
from workrunner_adapters.names import fit_name
from workrunner_adapters.seat_calls import SeatCall

#: Set by seat_job.main from the workspace's own entry in workspaces.json; anything but "1" is off.
ENV = "OPS_WORKRUNNER_FIRM_ANSWERS"
#: A file the firm attaches as the papers asked for: a PDF or a Word file.
FILE_TYPES = (".pdf", ".docx", ".doc")
MAX_FILES = 6
MAX_ANSWER_CHARS = 2000
#: Where a reply's own words end: a quoted line, or the header of the message it quotes or forwards.
_QUOTED = re.compile(
    r"^\s*(?:>|on\s.{0,200}\bwrote:\s*$|-{2,}\s*(?:original|forwarded)\s+message|begin\s+forwarded\s+message"
    r"|from:\s|sent\s+from\s+my\s|_{8,})",
    re.I,
)
#: Words that say nothing a question can use.
_EMPTY = frozenset(
    "hi hello dear thanks thank you ok okay sure yes no will do got it noted sounds good great best regards "
    "sincerely cheers please see below above attached here is are the a an and of to for".split()
)
_WORD = re.compile(r"[A-Za-z][A-Za-z'.-]*")


def workrunner_settings(repo: Path, seat_app: str) -> dict[str, Any]:
    """This workspace's ``workrunner`` entry in workspaces.json; {} when absent or unreadable."""
    try:
        doc = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for entry in (doc.get("workspaces") or {}).values() if isinstance(doc, dict) else ():
        if isinstance(entry, dict) and entry.get("seat_app") == seat_app:
            got = entry.get("workrunner")
            return got if isinstance(got, dict) else {}
    return {}


def workrunner_switch(repo: Path, seat_app: str, name: str) -> bool:
    """One of this workspace's switches: its entry in workspaces.json carries ``workrunner.<name>: true``;
    absent, false or unreadable is off."""
    return workrunner_settings(repo, seat_app).get(name) is True


def switched_on(repo: Path, seat_app: str) -> bool:
    """This workspace's switch: its entry in workspaces.json carries ``workrunner.firm_answers: true``."""
    return workrunner_switch(repo, seat_app, "firm_answers")


def on() -> bool:
    return os.environ.get(ENV) == "1"


def own_words(text: str) -> str:
    """The reply's own words: every line above the first quoted or forwarded one."""
    kept: list[str] = []
    for line in str(text or "").splitlines():
        if _QUOTED.match(line):
            break
        kept.append(line)
    return "\n".join(kept).strip()


def says_something(words: str) -> bool:
    return any(w.lower().strip(".'-") not in _EMPTY for w in _WORD.findall(words))


def named_choices(words: str, choices: tuple[str, ...]) -> list[str]:
    """Which of ``choices`` the words name, read by the one grammar of set names (records_contract.set_names).
    The sets asked about are papers already served, so a bare interrogatories noun names either interrogatories
    set (``set_names.filed``): "the interrogatories" is never a guess at one of two served sets."""
    named = set(set_names.filed(words))
    return [c for c in choices if c in named]


@dataclass(frozen=True)
class Reply:
    """The firm's reply taken as the answer: its id, its own words and its file attachments."""

    graph_message_id: str
    words: str
    files: list[dict[str, Any]]
    #: The seat could not list what is attached (``attachments_unread``): never the same as nothing attached.
    files_unread: bool = False


def take(thread: dict[str, Any]) -> Reply | None:
    """The first message in the thread from the requester that the seat did not queue as a job of its own: the
    answer, whatever it names."""
    requester = str(thread.get("requester") or "").strip().lower()
    for m in thread.get("messages") or []:
        if not isinstance(m, dict) or not requester or str(m.get("sender") or "").lower() != requester:
            continue
        words = own_words(str(m.get("text") or ""))
        if m.get("queued") is True:
            continue
        files = [
            a
            for a in m.get("attachments") or []
            if isinstance(a, dict) and str(a.get("name") or "").lower().endswith(FILE_TYPES)
        ]
        return Reply(str(m.get("graph_message_id") or ""), words, files, m.get("attachments_unread") is True)
    return None


@dataclass(frozen=True)
class Judged:
    """``value`` to answer the question with, or None when the reply does not answer it."""

    value: str | None


def judge(seat: SeatCall, spec: AnswerSpec | None, reply: Reply, job: dict[str, Any], inputs: Path) -> Judged:
    words = reply.words[:MAX_ANSWER_CHARS]
    if spec is None or spec.shape == "library":
        return Judged(None)  # a library question is answered by the library alone (seat_job.example_arrived)
    if spec.shape == "text":
        return Judged(words if says_something(words) else None)
    if spec.shape == "choice":
        named = named_choices(words, spec.choices)
        enough = len(named) == 1 if spec.pick == "one" else bool(named)
        return Judged(words if enough else None)
    if reply.files:
        return Judged(_lay_in(seat, reply, inputs / "matter", words))
    if not says_something(words):
        return Judged(None)
    pulled = seat("pull_matter", {"matter_id": job["matter_id"], "dest": str(inputs / "matter")})
    return Judged(words if pulled.get("ok") else None)


def _lay_in(seat: SeatCall, reply: Reply, folder: Path, words: str) -> str | None:
    """Each attached file into the job's matter files: the answer names them, or None when one is not read."""
    if len(reply.files) > MAX_FILES:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for a in reply.files:
        dest = fit_name(folder, str(a["name"]))
        got = seat(
            "answer_file",
            {"graph_message_id": reply.graph_message_id, "attachment_id": str(a["attachment_id"]), "dest": str(dest)},
        )
        if not got.get("ok"):
            return None
        names.append(dest.name)
    said = f"{words}\n" if says_something(words) else ""
    return f"{said}Attached to the firm's reply, and now in the matter's files: {', '.join(names)}."


def since(asked_at: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(asked_at))


#: Where a job's asked question is marked (seat_job.py ``ask_firm``), with its answer once one is taken.
MARKS = "asked.json"
LIBRARY = "library"


def waiting(code: str, shape: str | None) -> str:
    """The ending of a sitting still waiting on the firm. With answers switched on, every question waits for
    the firm's reply (``awaiting_firm``: offered again on the slow beat, never mailed); off, only a library
    question does, and the rest wait for SMD (``asked_firm``, held), as before."""
    return f"awaiting_firm:{code}" if on() and shape != LIBRARY else f"asked_firm:{code}"


def signal(
    home: Path,
    job_id: str,
    open_wait: tuple[int, int, str, float],
    value: str,
    *,
    source: str,
    state_dir: Path | None = None,
) -> None:
    """The open question answered through the runner's own signal; applied at its next tick."""
    runner_job, wait_id, code, _ = open_wait
    st = store.Store((state_dir or home / "state") / "state.db")
    try:
        signals.receive(
            st,
            job_id=runner_job,
            idem_key=f"seat:{job_id}:{source}:{wait_id}",  # a repeat is recorded a duplicate by the runner
            payload={"type": "answer", "code": code, "value": value, "wait": wait_id},
            now=SystemClock().now(),
        )
    finally:
        st.conn.close()


def _marks(home: Path) -> dict[str, Any]:
    path = home / MARKS
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _mark(home: Path, key: str, **fields: Any) -> None:
    marks = _marks(home)
    marks[key] = {**marks.get(key, {}), **fields}
    (home / MARKS).write_text(json.dumps(marks, indent=1), encoding="utf-8")


def from_thread(
    seat: SeatCall,
    home: Path,
    job: dict[str, Any],
    decl: KindDecl | None,
    open_wait: tuple[int, int, str, float],
    *,
    state_dir: Path | None = None,
) -> str | None:
    """A switched-on sitting of a job waiting on its asked question: None when the firm's reply answered it
    (signalled; the job runs on), else the ending (still waiting, or ``needs_smd:<code>``)."""
    code, key = open_wait[2], f"{open_wait[2]}:{open_wait[1]}"
    entry = _marks(home).get(key) or {}
    spec = decl.answers.get(code) if decl is not None else None
    shape = spec.shape if spec is not None else None
    if entry.get("ended"):
        return str(entry["ended"])  # the reply did not answer it: SMD's, and the firm is not asked again
    ref = str(job.get("message_ref") or "")
    thread = seat("answer_thread", {"request_ref": ref, "since": since(float(entry.get("at") or 0))})
    if not thread.get("ok"):
        return waiting(code, shape)  # could not read: read again on the next offer
    reply = take(thread)
    if reply is None:
        return waiting(code, shape)
    if reply.files_unread and shape == "attachment_or_text":
        # The papers may be attached: read again on the next offer, until the question's own deadline (seat_job.py
        # ``picked_up``). Any other question is answered by the reply's words alone, so it does not wait on them.
        return waiting(code, shape)
    judged = judge(seat, spec, reply, job, home / "inputs")
    said = {"message": reply.graph_message_id, "used": judged.value is not None, "at": time.time()}
    if judged.value is None:
        _mark(home, key, answer=said, ended=f"needs_smd:{code}")
        return f"needs_smd:{code}"
    signal(home, str(job["job_id"]), open_wait, judged.value, source="reply", state_dir=state_dir)
    _mark(home, key, answer=said)
    return None


__all__ = [
    "ENV",
    "MARKS",
    "Judged",
    "Reply",
    "from_thread",
    "judge",
    "named_choices",
    "on",
    "own_words",
    "signal",
    "since",
    "switched_on",
    "take",
    "waiting",
    "workrunner_settings",
    "workrunner_switch",
]
