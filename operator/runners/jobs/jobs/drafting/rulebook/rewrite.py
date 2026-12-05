"""A response the after-draft check still finds a firm rule unmet on, rewritten
once to follow it (rule keeper, 2026-12-04, ``check.py`` step 4).

Code fixes what it can first (``check._act``). For each response still left
unmet, ONE model call rewrites only that response's words to follow the rules
named on it. Code keeps a rewrite only when every guard holds:

* it reads back as the same document with only that response's words changed
  (``tg.changed``: the response numbers stand, nothing outside it moves);
* it adds no number the response or its request did not carry, and keeps
  every ``{{...}}`` marker;
* every sentence of the firm's book code put in that response for a rule
  (the stage's and the check's applied rows) is still there: a rewrite never
  undoes a rule code met;
* the same check, asked again over the rewritten responses (``check.answer``,
  every rule it asked), finds no rule unmet on it.

A rewrite that fails any guard is dropped and the response goes out as code
left it, its rule named (``check.UNMET``). At most :data:`MOST` responses per
document are rewritten; the rest stay named. The calls are counted in the
job's estimate before spend (:func:`plan_chars`), so they sit inside its cap.
Answers are kept by the sha of what was asked: a re-render asks nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from ..paper import target as tg
from ..verify.items import parse_json
from . import book as book_mod, reading
from .types import StageJob

STAGE = "rulebook-rewrite"
MAX_TOKENS = 4_000
#: Responses rewritten per document at most: the estimate before spend counts this many.
MOST = 12

SYSTEM = (
    "You rewrite ONE discovery response of a law firm so that it follows the firm's rules named, and nothing else. "
    "Rules, all binding: change only what a named rule asks; keep every other sentence word for word; never add a "
    "fact, figure, number, date, name, quotation, citation or document the response does not already carry (you "
    "may remove words); keep every {{...}} marker exactly; never write the response's heading. Return ONLY a JSON "
    'object {"text": <the whole response, without its heading>}.'
)

_DIGITS = re.compile(r"\d+")
_MARKER = re.compile(r"\{\{[^}]*\}\}")


def user(rules: list[dict[str, Any]], request: str, text: str) -> str:
    named = "\n".join(f"- {reading.rule_text(r)}" for r in rules)
    return f"THE FIRM'S RULES THIS RESPONSE DOES NOT FOLLOW:\n{named}\n\nTHE REQUEST:\n{request}\n\nTHE RESPONSE:\n{text}\n"


def _ask(job: StageJob, key: str, prompt: str) -> str | None:
    sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    kept = Path(job.data) / "rulebook" / f"rewrite-answer-{key}-{sha}.json"
    if kept.is_file():
        try:
            got = json.loads(kept.read_text(encoding="utf-8")).get("text")
            return got if isinstance(got, str) else None
        except (OSError, ValueError, AttributeError):
            pass
    if job.ask is None:
        return None
    raw = parse_json(job.ask(STAGE, SYSTEM, prompt, MAX_TOKENS))
    got = raw.get("text") if isinstance(raw, dict) else None
    if not isinstance(got, str) or not got.strip():
        return None
    reading.save(kept, json.dumps({"text": got}))
    return got


def splice(md: str, hint: str | None, item: str, text: str) -> str | None:
    """``md`` with response ``item``'s own paragraphs replaced by ``text``;
    None when the response has no paragraph of its own (or answers inline)."""
    doc = tg.read(md, hint)
    r = doc.by_number().get(item)
    if r is None or r.inline or not r.body:
        return None
    blocks = [*doc.blocks[: r.body[0]], *tg.inplace.blocks(text), *doc.blocks[r.body[-1] + 1 :]]
    return "\n\n".join(blocks) + "\n"


def problems(md: str, new: str, hint: str | None, item: str, keep: list[str]) -> list[str]:
    """Why the rewrite of ``item`` (``md`` -> ``new``) is not kept; [] kept."""
    try:
        diff, outside = tg.changed(md, new, hint)
        a, b = tg.read(md, hint), tg.read(new, hint)
    except tg.ResponsesUnread as e:
        return [f"does not read back: {e}"]
    if outside or diff != [item]:
        return ["changes more than the one response"]
    ra, rb = a.by_number()[item], b.by_number()[item]
    old, got = a.text_of(ra), b.text_of(rb)
    carried = set(_DIGITS.findall(old + " " + a.request_of(ra)))
    out = [f"adds the number {n}" for n in sorted(set(_DIGITS.findall(got)) - carried)]
    if set(_MARKER.findall(old)) != set(_MARKER.findall(got)):
        out.append("changes a {{...}} marker")
    had, folded = book_mod.norm(old), book_mod.norm(got)
    out += [
        f"drops the firm's sentence a rule put in ({s[:40]})"
        for s in keep
        if book_mod.norm(s) in had and book_mod.norm(s) not in folded
    ]
    return out


def run(
    job: StageJob,
    key: str,
    md: str,
    hint: str | None,
    unmet: dict[str, list[dict[str, Any]]],
    want: list[dict[str, Any]],
    keep: dict[str, list[str]],
) -> tuple[str, list[str]]:
    """(the document with every kept rewrite, the responses rewritten).
    ``unmet``: response number -> the rules still unmet on it; ``keep``:
    response number -> the firm's sentences code put in it for a rule."""
    from . import check

    doc = tg.read(md, hint)
    tried: dict[str, str] = {}
    for item in [n for n in doc.numbers if n in unmet][:MOST]:
        r = doc.by_number()[item]
        text = _ask(job, f"{check._stem(key)}-{item}", user(unmet[item], doc.request_of(r), doc.text_of(r)))
        new = splice(md, hint, item, text) if text else None
        if new is not None and not problems(md, new, hint, item, keep.get(item, [])):
            tried[item] = text or ""
    if not tried:
        return md, []
    out = md
    for item, text in tried.items():
        out = splice(out, hint, item, text) or out
    whole = tg.read(out, hint)
    sub = tg.Document(whole.blocks, [r for r in whole.responses if r.number in tried], whole.index, whole.notes)
    got = check.answer(job, f"{key}-rewrite", want, sub)
    if got is None:
        return md, []
    still = {i for items in got.values() for i in items}
    kept = [i for i in tried if i not in still]
    out = md
    for item in kept:
        out = splice(out, hint, item, tried[item]) or out
    return out, kept


def plan_chars(rules: list[dict[str, Any]], doc: tg.Document) -> int:
    """The characters the rewrites could send for this document: the
    :data:`MOST` largest responses, each once, and their check once more."""
    named = len(user(rules, "", ""))
    each = sorted(
        (len(SYSTEM) + named + len(doc.request_of(r)) + len(doc.text_of(r)) for r in doc.responses), reverse=True
    )
    return sum(each[:MOST]) * 2


__all__ = ["MAX_TOKENS", "MOST", "STAGE", "SYSTEM", "plan_chars", "problems", "run", "splice"]
