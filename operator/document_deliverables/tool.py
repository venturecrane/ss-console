"""Your way to the conversation, the client's file and the Document Library. One command:

    python -m document_deliverables.tool <what> <request> ...        (your instructions give the full line to run)

THE CONVERSATION
  thread <request>                          every email so far and its attachments, laid out as files. Start here.
  related <request>                         this sender's other requests, any still open, and how each ended.
THE MATTER
  cases <request> <name or number>          matters that match, with each one's number and id.
  matter <request> <number> <id>            sets the matter, when the request has none or has the wrong one.
  list <request>                            every file on the matter, with its id.
  fetch <request> <file id> ...             those files, as they are now, and what was changed in one we made.
  read <request> <file id> <pages: 3-5,9>   those pages as text. It says plainly which are unread.
  save <request> <file id> <page> <file>    keeps your own reading of a page you opened, written in <file>.
HIDING A DETAIL IN A PDF
  redact <request> <pdf> <places file>      a new PDF with each place gone from it. The places file, pages as they show:
                                            {"pages": {"3": [{"box": [left, top, right, bottom], "why": "the rule"},
                                            {"find": "exact words", "why": "the rule"}], "7": []}}, a box in shares of
                                            the page from 0 to 1; [] makes a page one picture as it prints.
                                            Places of earlier runs stay; {"uncover": 1, "why": ...} takes a page's first back.
  look <request> <pdf> <places file>        those places of any PDF, "why" not needed, in two pictures: as it prints, and what
                                            the file holds there under anything drawn over it. It changes nothing.
HOW THIS CLIENT WANTS IT
  library <request>                         the kinds of paper the Library holds.
  library <request> <kind> [--for "<name>"] that kind's papers, rules and wording, for the person who signs.
  left <request> <document>                 what your document leaves out of its Library paper with no line in your note.
  ready <request>                           ready-made runs that can do part of the work, if there are any.
  ready <request> <name> start [words]      starts one; it goes on by itself.
  ready <request> <name> status             where that one stands.

It answers in plain words: what happened, where the files are, and what to do next. `list`, `fetch` and `redact` can take ten
minutes, so run them with that much time. When it says to wait, wait and run it again yourself: nobody starts you again. What it
lays out is for reading: write only in your work folder. It saves nothing on the client's file and sends nothing.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from functools import partial
from pathlib import Path
from typing import Any

from records_contract import changed_since, first_copy, left_out
from document_deliverables.matter_file.papers import hidden

from document_deliverables.library import reading
from document_deliverables.matter_file import files
from document_deliverables.plumbing import REQUEST_DIR, SEAT_APP, Seat, firm, later  # fmt: skip
from document_deliverables.coordinator import ready_made, take, thread
from document_deliverables.coordinator.thread import Say

#: Each verb, and how many words it takes after the request: the fewest and the most (None: any number).
VERBS: dict[str, tuple[int, int | None]] = {
    **{"thread": (0, 0), "related": (0, 0), "list": (0, 0), "library": (0, None), "left": (1, 1)},
    **{"redact": (2, 2), "look": (2, 2)},
    **{"cases": (1, None), "matter": (2, 2), "fetch": (1, None), "read": (2, 2), "save": (3, 3), "ready": (0, None)},
}
_say = partial(print, flush=True)  # at once: a command cut short by its shell has still said what it had done
library_settings = partial(firm.block, name="workrunner")  # what the Library's work is given
STOP = {
    "not_here": "This workspace has no open request by that name. Use the one in your instructions, copied exactly.",
    "held_by_person": "A person at SMD has taken this request over. Do nothing more on it: finish by saying so.",
    "already_delivered": "This request is closed: it has been answered. Do nothing more on it: finish by saying so.",
    "not_the_workspaces": "This request has gone back to SMD. Do nothing more on it: finish by saying so.",
}


def stopped(code: str) -> str:
    """Why nothing may be done on the request now, and what to do about it."""
    if later(code):
        return f"The Operator could not be reached ({code}). Nothing was changed. Wait a few minutes and run it again."
    said = f"The Operator would not give this request ({code}). Nothing was changed. Run it once more, then say so."
    return STOP.get(code, said)


def run(verb: str, seat: Seat, home: Path, rest: list[str], say: Say, signer: str = "",
        settings: dict[str, Any] | None = None) -> bool:  # fmt: skip
    """One verb, once the request is seen to be still ours. True when all that was asked was done."""
    if verb == "fetch":  # before anything can stop it: the last look goes by what was asked for, not by what came
        first_copy.ask(home, rest)
    least, most = VERBS[verb]
    if len(rest) < least or (most is not None and len(rest) > most):
        say(f"`{verb}` was given the wrong number of words. The top of {Path(__file__).resolve()} shows each one.")
        return False
    row = thread.still_ours(seat, home)
    if isinstance(row, str):
        say(stopped(row))
        return False
    if verb == "library":
        if not (home / REQUEST_DIR / thread.REQUEST).is_file():
            say("Run `thread` first: whose papers to take is read from the request.")
            return False
        ok, lines = reading.lay(" ".join(rest), signer, row, seat=seat, home=home, settings=settings or {})
        say("\n".join(lines))
        return ok
    return {
        "thread": lambda: thread.lay(seat, home, row, say),
        "related": lambda: take.related(home, say),
        "cases": lambda: files.cases(seat, home, " ".join(rest), say),
        "matter": lambda: files.set_matter(seat, home, row, rest[0], rest[1], say),
        "list": lambda: files.list_files(seat, home, row, say),
        "fetch": lambda: changed_since.note(files.fetch(seat, home, row, rest, say), home, rest, row.raw, say),
        "read": lambda: files.pages(seat, home, row, rest[0], files.pages_named(rest[1]), say),
        "save": lambda: files.save(home, row, rest[0], rest[1], Path(rest[2]), say),
        "redact": lambda: hidden.redact(home, Path(rest[0]), Path(rest[1]), say),
        "look": lambda: hidden.look(home, Path(rest[0]), Path(rest[1]), say),
        "left": lambda: left_out.tell(home, rest[0], say),
        "ready": lambda: ready_made.ready(home, rest, settings or {}, say),
    }[verb]()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.tool", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("what", choices=VERBS)
    ap.add_argument("request")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--for", dest="signer", default="", help="library: the person who signs")
    ap.add_argument("--seat-app", default=os.environ.get(SEAT_APP, ""), help=argparse.SUPPRESS)
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]), help=argparse.SUPPRESS)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not thread.ROW_ID.fullmatch(a.request):
        _say(STOP["not_here"])
        return 1
    home = Path(a.home) / a.request
    try:
        from document_deliverables.seat.door import open_seat

        own = {"library": library_settings, "ready": firm.settings}.get(a.what)
        settings = own(Path(a.repo), a.seat_app) if own else {}
        seat = open_seat(a.seat_app, Path(a.repo), home)
        return 0 if run(a.what, seat, home, a.rest, _say, a.signer, settings) else 1
    except Exception as exc:  # noqa: BLE001 - whatever broke, the agent is told in words what to do next
        at = traceback.extract_tb(exc.__traceback__)[-1]  # where, and not its own words: they may be the client's
        print(f"document_deliverables.tool {a.what} {a.request} {type(exc).__name__} {Path(at.filename).name}:{at.lineno}",
              file=sys.stderr)  # fmt: skip
        _say(f"This command broke ({type(exc).__name__}). Run it once more. If it breaks again, go on without it where "
             "you can, and say what you could not reach.")  # fmt: skip
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
