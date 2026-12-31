"""The keys a facts refusal is counted under (facts_question ``posture``, counted by check_bound ``bound``): what makes
two refusals the same dispute, so the two send-backs end however the writer rewords or revises.

THE DISPUTE (:func:`dispute_key`): the reference and page, what the finding turns on, the values of that kind the
page's printed words state (else those words), and the writer's side: the values of that kind the sentence states;
for a kind with no value (an action, a quote, other words), the sentence's own content words the page's printed words
hold, else (they hold none) its content words they do not, beside the names it states, order-free and flat. A
rewording that keeps the claim keeps its key; another claim against the same printed words (another treatment, another
person) has its own, so it is sent back itself; when the page holds none of the sentence's words a rewording counts
afresh, the safe side (sent back again, never let stand unsent); a sentence that now states what the
page prints is not refused, and its count is dropped.

THE PAGE (:func:`page_key`): for a valued kind only, the same without the writer's side, so a new wrong value at each
revision against the same printed values still reaches the bound; another line of the page prints other values and
counts on its own.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs

_KIND_OF = {"amount": "c", "date": "d", "other": "n", "name": "w", "code": "t"}
_WORD = re.compile(r"[a-z][a-z'-]{2,}")


def _words(text: str) -> set[str]:
    """Content words, flat, a plural's ``s`` taken off, the language's ordinary words left out."""
    common = rs.ordinary()
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in _WORD.findall(vs.flat(text)) if w not in common}


def _printed(what: str, prints: str) -> list[str]:
    kind = _KIND_OF.get(what, "")
    return sorted(v for t, v in vs.keys(prints) if t == kind)


def disputed(what: str, sentence: str, has: str, prints: str = "") -> list[str]:
    """The writer's side of the dispute (module doc): the values of the kind a ``wrong`` turns on that the sentence
    states (those its ``has`` names, when it names any of them), else its quoted runs, else its content words the
    printed words hold (else those they do not) and the names it states."""
    kind = _KIND_OF.get(what, "")
    mine = {v for t, v in vs.keys(sentence) if t == kind}
    named = mine & {v for t, v in vs.keys(has) if t == kind}
    if got := sorted(named or mine) or sorted(vs.quotes(sentence)):
        return got
    names = {f"name:{v}" for t, v in vs.keys(sentence) if t == "w"}
    words, page = _words(sentence), _words(prints)
    return sorted((words & page or words - page) | names)


def dispute_key(version: str, file: str, label: str, f: dict[str, Any], sentence: str) -> str:
    """The key of one dispute (module doc)."""
    what, prints = str(f["what"]), str(f.get("prints", ""))
    side = [version, file, label, what, _printed(what, prints) or [vs.flat(prints)],
            disputed(what, sentence, str(f.get("has", "")), prints)]  # fmt: skip
    return hashlib.sha256(json.dumps(side).encode()).hexdigest()


def page_key(version: str, file: str, label: str, f: dict[str, Any]) -> str:
    """The key of the page's side alone (module doc); "" for a kind with no value or printed words stating none."""
    what = str(f["what"])
    if not (printed := _printed(what, str(f.get("prints", "")))):
        return ""
    return hashlib.sha256(json.dumps([version, "page", file, label, what, printed]).encode()).hexdigest()


__all__ = ["dispute_key", "disputed", "page_key"]
