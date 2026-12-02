"""The $0 replay of the email-instruction check (``instructions.check``): a
saved email, a saved model answer, the documents in scope and the firm's
phrase book, through the job's own check, with no model call and no write.

A refused read (``revise_unchecked: the instructions in the request could not
be read``) leaves ``instructions.refused.json`` in the run's data directory:
the email, the documents in scope, every problem, and the model's raw answer to
each ask. Replay it, or any email and answer by hand::

    python -m jobs.drafting.revise.instructions_replay \\
        --refused <run data>/instructions.refused.json --book phrase-book.json [--ask 2]

    python -m jobs.drafting.revise.instructions_replay \\
        --email email.txt --answer answer.json --book phrase-book.json \\
        --docs docs.json   # [{"key": "00", "set_type": "form_interrogatories", "numbers": ["8.1", ...]}]

It prints every instruction kept (document, numbers, act, quote) and every
problem, and exits 0 only when the answer would have been kept.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..rulebook import book as book_mod
from ..verify.items import parse_json
from . import instructions as ins

#: The file a refused read leaves in the run's data directory.
REFUSED = "instructions.refused.json"


def keep(path: Path, request_text: str, docs: list[ins.Doc], exc: ins.InstructionsRefused) -> None:
    """Save a refused read so it replays at $0."""
    body = {
        "email": request_text,
        "docs": [{"key": d.key, "set_type": d.set_type, "numbers": list(d.numbers)} for d in docs],
        "problems": exc.problems,
        "answers": exc.answers,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=1), encoding="utf-8")


def replay(email: str, answer: str, docs: list[ins.Doc], book: Any) -> tuple[ins.Read, list[str]]:
    """What ``instructions.read`` would have made of ``answer``: (kept, problems)."""
    return ins.check(parse_json(answer), email, docs, book)


def _docs(rows: list[dict[str, Any]]) -> list[ins.Doc]:
    return [ins.Doc(str(r["key"]), str(r["set_type"]), tuple(str(n) for n in r["numbers"])) for r in rows]


def _inputs(a: argparse.Namespace) -> tuple[str, str, list[ins.Doc]]:
    if a.refused:
        saved = json.loads(Path(a.refused).read_text(encoding="utf-8"))
        return saved["email"], saved["answers"][a.ask - 1], _docs(saved["docs"])
    if not (a.email and a.answer and a.docs):
        raise SystemExit("give --refused, or all of --email, --answer and --docs")
    email = Path(a.email).read_text(encoding="utf-8")
    docs = _docs(json.loads(Path(a.docs).read_text(encoding="utf-8")))
    return email, Path(a.answer).read_text(encoding="utf-8"), docs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--refused", help="a run's instructions.refused.json")
    p.add_argument("--ask", type=int, default=0, help="which saved answer (1, 2); the last by default")
    p.add_argument("--email", help="the attorney's email, as text")
    p.add_argument("--answer", help="the model's raw answer")
    p.add_argument("--docs", help="the documents in scope, as JSON")
    p.add_argument("--book", required=True, help="the firm's phrase book (JSON)")
    a = p.parse_args(argv)
    email, answer, docs = _inputs(a)
    book = book_mod.parse(Path(a.book).read_text(encoding="utf-8"))
    got, problems = replay(email, answer, docs, book)
    for key, items in got.instructions.items():
        for i in items:
            print(f"KEPT {key} {i.doc_type} {','.join(i.numbers)} {i.act} {i.quote[:80]!r}")
    for f in got.facts:
        print(f"FACT {f.unit} {f.number} {f.quote[:80]!r}")
    for x in problems:
        print(f"PROBLEM {x}")
    print("REPLAY KEPT" if not problems else "REPLAY REFUSED")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
