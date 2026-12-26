"""Your way to the conversation, the client's file and the Document Library. One command:

    python -m eight.tool <what> <request> ...        (your instructions give the full line to run)

THE CONVERSATION
  thread <request>                          every email so far and its attachments, laid out as files. Start here.
  new <request>                             whether anyone has written since the last `thread`.
  related <request>                         this sender's other requests, and how each ended.
THE MATTER
  cases <request> <name or number>          matters that match, with each one's number and id.
  matter <request> <number> <id>            sets the matter, when the request has none or has the wrong one.
  list <request>                            every file on the matter, with its id.
  fetch <request> <file id> ...             those files, as the client has them now.
  read <request> <file id> <pages: 3-5,9>   those pages as text. It says plainly which are unread.
  save <request> <file id> <page> <file>    keeps your own reading of a page you opened, written in <file>.
  With several tasks, `matter`, `list`, `fetch`, `read`, `save` and `library` take `--task <id>`: that task's matter.
HOW THIS CLIENT WANTS IT
  library <request>                         the kinds of paper the Library holds.
  library <request> <kind> [--for "<name>"] that kind's papers, rules and wording, for the person who signs.
  ready <request>                           ready-made runs that can do part of the work, if there are any.
  ready <request> <name> start [words]      starts one; it goes on by itself.
  ready <request> <name> status             where that one stands.

It answers in plain words: what happened, where the files are, and what to do next. `list` and `fetch` can take ten
minutes, so run them with that much time. When it says to wait, wait and run it again yourself: nobody starts you again. What it
lays out is for reading: write only in your work folder. It saves nothing on the client's file and sends nothing.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path
from typing import Any

from eight.plumbing import REQUEST_DIR, SEAT_APP, Row, Seat, cost, files, later, library, ready_made, thread
from eight.plumbing.thread import Say

#: Each verb, and how many words it takes after the request: the fewest and the most (None: any number).
VERBS: dict[str, tuple[int, int | None]] = {
    **{"thread": (0, 0), "new": (0, 0), "related": (0, 0), "list": (0, 0), "library": (0, None)},
    **{"cases": (1, None), "matter": (2, 2), "fetch": (1, None), "read": (2, 2), "save": (3, 3), "ready": (0, None)},
}
BY_TASK = ("list", "fetch", "read", "save", "library")  # those that go by a matter
_READY = (" A run works for the whole request, and what it says of itself tells which matter it reads. For a task on "
          "another matter, read that matter's pages yourself.")  # fmt: skip
STOP = {
    "not_here": "This workspace has no open request by that name. Use the one in your instructions, copied exactly.",
    "held_by_person": "A person at SMD has taken this request over. Do nothing more on it: finish by saying so.",
    "already_delivered": "This request is closed: it has been answered. Do nothing more on it: finish by saying so.",
    "not_the_workspaces": "This request has gone back to SMD. Do nothing more on it: finish by saying so.",
}


def stopped(code: str) -> str:
    """Why nothing may be done on the request now, and what to do about it."""
    if code in STOP:
        return STOP[code]
    if later(code):
        return f"The Operator could not be reached ({code}). Nothing was changed. Wait a few minutes and run it again."
    return f"The Operator would not give this request ({code}). Nothing was changed. Run it once more, then say so."


def new(seat: Seat, home: Path, row: Row, say: Say) -> bool:
    if not (read_to := thread.read_to(home)):
        say("The conversation has not been laid out whole yet: run `thread` and read it.")
        return False
    count = thread.new_mail(seat, row, read_to)
    if isinstance(count, str):
        return thread.again(say, "The mailbox could not be read", count)
    note = thread.note_unread(home, row)
    if count or note:
        what = [f"{count} new email(s)"] * bool(count) + ["a note from the Operator"] * note
        say(f"There is something you have not read: {' and '.join(what)}. Run `thread` and read it.")
    else:
        say("Nothing new since the conversation was last laid out.")
    return True


def run(verb: str, seat: Seat, home: Path, rest: list[str], say: Say, signer: str = "",
        settings: dict[str, Any] | None = None, task: str = "") -> bool:  # fmt: skip
    """One verb, once the request is seen to be still ours. True when all that was asked was done."""
    least, most = VERBS[verb]
    if len(rest) < least or (most is not None and len(rest) > most):
        say(f"`{verb}` was given the wrong number of words. The top of {Path(__file__).resolve()} shows each one.")
        return False
    row = thread.still_ours(seat, home)
    if isinstance(row, str):
        say(stopped(row))
        return False
    if stray := "--task" * bool(task and verb not in (*BY_TASK, "matter")) or "--for" * bool(
        signer and verb != "library"
    ):
        say(f"`{verb}` takes no `{stray}`: nothing was done." + _READY * (verb == "ready"))
        return False
    if verb in BY_TASK and (row := files.of_task(row, task, say)) is None:
        return False
    if verb == "library":
        if not (home / REQUEST_DIR / thread.REQUEST).is_file():
            say("Run `thread` first: whose papers to take is read from the request.")
            return False
        ok, lines = library.lay(seat, home, row, " ".join(rest), signer, settings=settings or {})
        say("\n".join(lines))
        return ok
    return {
        "thread": lambda: thread.lay(seat, home, row, say),
        "new": lambda: new(seat, home, row, say),
        "related": lambda: thread.related(home, say),
        "cases": lambda: files.cases(seat, home, " ".join(rest), say),
        "matter": lambda: files.set_matter(seat, row, rest[0], rest[1], say, task),
        "list": lambda: files.listing(seat, home, row, say),
        "fetch": lambda: files.fetch(seat, home, row, rest, say),
        "read": lambda: files.read(seat, home, row, rest[0], files.pages_named(rest[1]), say),
        "save": lambda: files.save(home, row, rest[0], rest[1], Path(rest[2]), say),
        "ready": lambda: ready_made.ready(home, rest, settings or {}, say),
    }[verb]()


def _say(line: str) -> None:
    print(line, flush=True)  # at once: a command cut short by its shell has still said what it had done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eight.tool", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("what", choices=VERBS)
    ap.add_argument("request")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--for", dest="signer", default="", help="library: the person who signs")
    ap.add_argument("--task", default="", help="the task it is for, where the request has several")
    ap.add_argument("--seat-app", default=os.environ.get(SEAT_APP, ""), help=argparse.SUPPRESS)
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]), help=argparse.SUPPRESS)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not thread.ROW_ID.fullmatch(a.request):
        _say(STOP["not_here"])
        return 1
    home = Path(a.home) / a.request
    try:
        from eight.plumbing.seat import open_seat

        firm = (cost.workspace(Path(a.repo), a.seat_app).get("workrunner") or {}) if a.what == "library" else {}
        settings = cost.settings(Path(a.repo), a.seat_app) if a.what == "ready" else firm
        seat = open_seat(a.seat_app, Path(a.repo), home)
        return 0 if run(a.what, seat, home, a.rest, _say, a.signer, settings, a.task) else 1
    except Exception as exc:  # noqa: BLE001 - whatever broke, the agent is told in words what to do next
        at = traceback.extract_tb(exc.__traceback__)[-1]
        where = f"{Path(at.filename).name}:{at.lineno}"
        # Its own words may be the client's.
        print(f"eight.tool {a.what} {a.request} {type(exc).__name__} {where}", file=sys.stderr)
        _say(f"This command broke ({type(exc).__name__}). Run it once more. If it breaks again, go on without it where "
             "you can, and say what you could not reach.")  # fmt: skip
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
