"""One call of the checking agent (check_agent.py): a declared question's unit read by a model that did not write the
document, as one fresh request with no tools (the workspace's key wrapper refuses a request that carries tools).

THE REQUEST. System: the question's brief, then the shared prefix (the request thread, the matter's typed fields,
the file index). User: the unit's material, each page as its text or as its picture (rendered by the caller; a thin
page's own text layer beside its picture; a page whose only text is the lead's reading is named, never sent), each
under its label, then the unit's text. The answer's words are returned to the caller, which parses them.

THE CACHE. The doorway (tasks.llm ``build_params_marked``, caching on by default) marks the last system block when the
system is a list, so brief and prefix are one cached prefix; :func:`ask` also names the last material block
(``cache_blocks`` ``user:<i>``), so a unit's second round reads its first round's pages from the cache. The first
call of a check writes the prefix at the cache-write rate (1.25x input); every later call within the cache's five
minutes pays the cache-read rate on it (the price table's cache-read multiple of input: 0.05x for the Opus and Sonnet
5.5 rows, ``cache_read_multiplier``). check_agent sends one call
first and the rest after it returns, so concurrent calls do not each write it.

SPEND. Through the task runner's doorway on the walled client (prepare_reads ``_client``), its usage rows in the
same ledger as the independent reader's (verify_reader ``ledger_path``), so check_agent's reservation of kind
``verify`` settles from it and ``row_spent`` counts it. :func:`project` is one call's most; :func:`typical` its
expected cost, for the dry run only.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.support import direct_model, verify_pictures, verify_reader
from document_deliverables.support.check_questions import Material, Question, Unit
from document_deliverables.support.prepare_reads import _client, _has_key

#: The paid route (the checking agent, on the row's own cap, reserved and settled by check_agent): it runs a model
#: on the key it is given and does not call paid_guard.refuse_on_client_key (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

STAGE = "check"
#: The answer's room: the model's thinking and its findings and asks.
MAX_TOKENS = 6000
#: The output a call typically writes (the dry run's typical cost), and the share of calls that ask for more.
TYPICAL_OUT, ASK_SHARE = 2500, 1.25
EFFORT = "high"
#: What the checker is told of a page it cannot be shown: what rests on it can only be ``cannot_read``.
UNSHOWN = "(this page's picture could not be shown)"
#: How a page code found by the sentence's words is named to the checker (facts_words.py).
SEEDED = "found by search, not cited by the writer"
#: What one picture costs in input tokens at most (verify_pictures, read through its module so a change follows).
PICTURE_TOKENS = int(getattr(verify_pictures, "PICTURE_TOKENS", 4800))


def _log(line: str) -> None:
    print(line, file=sys.stderr)


def _door(home: Path, client: Any) -> Any:
    from tasks.ledger import Ledger  # pyright: ignore[reportMissingImports] - the task runner
    from tasks.llm import Doorway  # pyright: ignore[reportMissingImports] - the task runner

    return Doorway(ledger=Ledger(verify_reader.ledger_path(home)), client=client, log=_log,
                   deadline=verify_reader._deadline, retry_budget_s=verify_reader.RETRY_S)  # fmt: skip


def system(question: Question, prefix: str) -> list[dict[str, Any]]:
    """The cached system blocks: the brief, then the shared prefix."""
    return [{"type": "text", "text": question.brief}, {"type": "text", "text": prefix or "(no shared material)"}]


def content(unit: Unit, render: Callable[[str], str | None]) -> tuple[list[dict[str, Any]], int]:
    """(the user message's blocks, how many pictures did not render). A picture that does not render is named as
    not shown, so the model answers ``cannot_read`` for what rests on it."""
    blocks: list[dict[str, Any]] = []
    missed = 0
    for m in unit.material:
        found = f"{m.label} ({SEEDED})" if m.seeded else m.label
        m = Material(m.kind, found, m.text, m.sha, m.layer)
        if m.kind == "unshown":
            blocks.append({"type": "text", "text": f"PAGE {m.label}: {UNSHOWN}"})
        elif m.kind == "picture":
            got = render(m.text)
            if got is None:
                missed += 1
                blocks.append({"type": "text", "text": f"PAGE {m.label}: {UNSHOWN}"})
                continue
            blocks.append({"type": "text", "text": f"PAGE {m.label} (a picture):"})
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": got}})
            if m.layer:
                blocks.append({"type": "text", "text": f"THE FILE'S OWN TEXT LAYER OF {m.label}:\n<<<\n{m.layer}\n>>>"})
        else:
            blocks.append({"type": "text", "text": f"PAGE {m.label}:\n<<<\n{m.text}\n>>>"})
    blocks.append({"type": "text", "text": f"THE DOCUMENT'S SECTION TO CHECK:\n<<<\n{unit.text}\n>>>"})
    return blocks, missed


def cache_blocks(blocks: list[dict[str, Any]]) -> tuple[str, ...]:
    """The system (brief and prefix), and the last material block when there is one (the unit's text is last)."""
    return ("system", f"user:{len(blocks) - 2}") if len(blocks) > 1 else ("system",)


def ask(unit: Unit, question: Question, *, model: str, home: Path, prefix: str = "",
        render: Callable[[str], str | None] = lambda _t: None, client: Any = None) -> str:  # fmt: skip
    """One fresh call: the model's answer text. Raises verify_reader.Unavailable when the model cannot be reached
    or refuses the request (``permanent`` as the reader's)."""
    use = _client(client)
    if not _has_key(use):
        raise verify_reader.Unavailable("no_client_key", permanent=True)
    blocks, _missed = content(unit, render)
    try:
        result = _door(Path(home), use).call(
            STAGE, model=model, system=system(question, prefix), messages=[{"role": "user", "content": blocks}],
            max_tokens=MAX_TOKENS, effort=EFFORT, attempts=1, cache_blocks=cache_blocks(blocks),
        )  # fmt: skip
    except Exception as exc:  # no answer after the doorway's own retries: the model is unreachable
        raise verify_reader.Unavailable(type(exc).__name__, permanent=verify_reader._refused(exc)) from exc
    return str(result.text or "")


def _size(unit: Unit, question: Question, prefix: str) -> tuple[int, int]:
    chars = len(question.brief) + len(prefix) + len(unit.text) + 200
    chars += sum(len(m.text) + len(m.label) + 40 for m in unit.material if m.kind == "text")
    chars += sum(len(m.layer) + len(m.label) + 80 for m in unit.material if m.kind != "text")
    return chars, sum(1 for m in unit.material if m.kind == "picture")


def project(unit: Unit, question: Question, model: str, prefix: str = "") -> float:
    """The most one call can cost, in USD: every input token at the cache-write rate, every output token it may
    write, at the price table's rates for ``model``."""
    from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner

    pricing = Pricing.load(direct_model.PRICING)
    rate = pricing.rate_for(model)
    chars, pictures = _size(unit, question, prefix)
    tokens = chars // direct_model.CHARS_PER_TOKEN + 1 + pictures * PICTURE_TOKENS
    cents = tokens * rate.input_per_million_cents * pricing.cache_write_multiplier
    return (cents + MAX_TOKENS * rate.output_per_million_cents) / 1e8


def typical(unit: Unit, question: Question, model: str, prefix: str = "") -> float:
    """What one call is expected to cost (the dry run): input at the plain rate, :data:`TYPICAL_OUT` tokens out, and
    the share of calls that ask for more."""
    from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner

    pricing = Pricing.load(direct_model.PRICING)
    rate = pricing.rate_for(model)
    chars, pictures = _size(unit, question, prefix)
    tokens = chars // direct_model.CHARS_PER_TOKEN + 1 + pictures * PICTURE_TOKENS
    cents = tokens * rate.input_per_million_cents + TYPICAL_OUT * rate.output_per_million_cents
    return cents / 1e8 * ASK_SHARE


__all__ = [
    "MAX_TOKENS",
    "PAID_ROUTE",
    "STAGE",
    "UNSHOWN",
    "ask",
    "cache_blocks",
    "content",
    "project",
    "system",
    "typical",
]
