"""What keeps the library reader from reading the same papers, or launching the same failing call, without end
(stock_reader.py, 2026-12-22).

Per paper: a pass that leaves a candidate with nothing settled about it (no verdict cached, not passed over while
the seat is behind) counts an attempt against that file's version, whatever the cause: an answer that was not the
one JSON object, an item dropped or never given, or a refusal that is not cached (an attorney not on the roster or
not named in the paper, a new kind with no description, a seat that would not keep it, a set type the kind does not
take). After :data:`ANSWER_TRIES` attempts the file is left out for good, ``unread_bad_answer``, and counted. A run
whose result says it is an error and that cost $0 (the model never answered and nothing was spent) counts against
no paper; one that cost more counts an attempt like any other.

Per pass: a run whose result says it is an error (``run_error``, of any cost), or one that ended in another error
at $0, twice in a row, stalls the reader: ``STOCKREADER stalled <code>`` and nothing launched, until the digest of
the reader's code and rules (:func:`digest`) changes; then it is given two runs again.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

from document_deliverables.library.keeper import stock_keeper_state as S

#: Passes that may leave one file's version unsettled before it is left out for good.
ANSWER_TRIES = 2
#: Runs in a row that may end in an error (module doc) before the reader stalls.
ZERO_ERRORS = 2
_HERE = Path(__file__).resolve().parent


def digest() -> str:
    """The reader's code and rules as one digest: its modules, the find and the sample, the brief and the models
    file. A change to any of them ends a stall."""
    files = sorted(_HERE.glob("stock_reader*.py")) + [_HERE / "library_find.py", _HERE / "library_signed.py",
             _HERE / "stock_sample.py", _HERE / "stock-brief.md",
             S.OPERATOR / "packs" / "law_ca" / "documents" / "models.toml"]  # fmt: skip
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode())
        h.update(f.read_bytes() if f.is_file() else b"")
    return h.hexdigest()[:16]


def settle(keeper: Path, at: float, got: dict[str, dict[str, Any]]) -> int:
    """Each candidate the pass left unsettled counts an attempt; one at :data:`ANSWER_TRIES` is left out for good.
    How many were left out."""
    from document_deliverables.library.keeper import stock_reader as R

    out = 0

    def count(s: dict[str, Any]) -> None:
        nonlocal out
        for c in got.values():
            tag = R._tag(c)
            if tag in s["judged"] or tag in s["behind"]:
                s["answer_tries"].pop(tag, None)
                continue
            n = s["answer_tries"][tag] = int(s["answer_tries"].get(tag) or 0) + 1
            if n >= ANSWER_TRIES:
                s["judged"][tag] = {"said": "unread_bad_answer", "kind": "", "at": int(at)}
                s["answer_tries"].pop(tag, None)
                out += 1

    R._update(keeper, at, count)
    return out


def stalled(st: dict[str, Any]) -> str:
    """'' or the code the reader stalled on, while its code and rules are what they were."""
    got = st.get("stalled")
    if isinstance(got, dict) and got.get("digest") == digest():
        return str(got.get("code") or "error")
    return ""


def ended(keeper: Path, at: float, error: str) -> None:
    """A launched run's ending: ``error`` ('' for none), a ``run_error`` of any cost or another error at $0. Two in a row with the same code and rules
    stall the reader; any other ending clears the count."""
    from document_deliverables.library.keeper import stock_reader as R

    now = digest()

    def note(s: dict[str, Any]) -> None:
        if not error:
            s.pop("zero_errors", None)
            s.pop("stalled", None)
            return
        got = s.get("zero_errors")
        last: dict[str, Any] = got if isinstance(got, dict) else {}
        n = int(last.get("n") or 0) + 1 if last.get("digest") == now else 1
        s["zero_errors"] = {"n": n, "code": error, "digest": now}
        if n >= ZERO_ERRORS:
            s["stalled"] = {"code": error, "digest": now, "at": int(at or time.time())}

    R._update(keeper, at, note)


def error_of(run_out: str, bad: str) -> str:
    """The code of a run that answered nothing usable: ``run_error`` when its result says it is an error, else
    ``bad`` ('' when the answer was used)."""
    from document_deliverables.library.keeper.stock_reader_launch import result_of

    run = result_of(run_out)
    if run is not None and run.get("is_error") is True:
        return "run_error"
    return bad


__all__ = ["ANSWER_TRIES", "ZERO_ERRORS", "digest", "ended", "error_of", "settle", "stalled"]
