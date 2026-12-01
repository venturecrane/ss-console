"""The finisher's reader, as the finish path calls it: the model call
(``reader_ask``), the hold-only check (``read_check``, failing closed where
the reader is not installed) and its verdict kept per work key
(``read_once``), so one reading is paid once."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable

from . import edits as ed_mod

logger = logging.getLogger("jobs.daemon")


def reader_ask(d: Any, job_id: str) -> Callable[[str, str, str, int], str]:
    """The reader's model call (``revise.edit.Ask``): the firm's review model,
    through the paid doorway, recorded on the job's own usage ledger, so the
    delivered row's cents include it (``spend.recorded_cents``)."""
    from ...ledger import Ledger
    from ...llm import Doorway
    from ...paid import LEDGER_NAME
    from .. import firm as firm_mod, review

    model = review.model_for(firm_mod.load(d.inputs_dir))
    data = d.job_dir(job_id) / "data"
    data.mkdir(parents=True, exist_ok=True)
    door = Doorway(ledger=Ledger(data / LEDGER_NAME), log=logger.info)

    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        msgs = [{"role": "user", "content": user}]
        return door.call(stage, model=model, system=system, messages=msgs, max_tokens=max_tokens).text

    return ask


#: The reader's code for a reading that did not happen: a hold, not a round.
READER_UNREAD = "reader_unread"


def read_check(base: bytes, got: Any, request: str, sources: dict[str, str], *, ask: Any) -> list[Any]:
    """The hold-only reader (``reader.check``): its refusal reasons, or []. A
    tree without the reader fails closed (``reader_unread``): nothing files unread."""
    try:
        from .reader import check
    except ImportError:
        return [ed_mod.Reason("reader_unread", None, "the reader is not installed on this seat; nothing was filed")]
    return list(check(base, got, request, sources, ask=ask))


READ = "reader.json"


def read_once(job_id: str, work: Path, read: Callable[[], list[Any]]) -> list[dict[str, Any]]:
    """The reader's refusal reasons ([] when it passed), read once per work key
    (``work``: the job, the rows and the base): its verdict is kept in
    ``finisher/<work key>/reader.json`` and given again to the same rows asked
    again, or to a hand-back cut short, so the reader is never paid twice for
    one reading. A reading that did not happen is never kept: it holds."""
    try:
        kept = json.loads((work / READ).read_text(encoding="utf-8"))
        if isinstance(kept, list):
            return [r for r in kept if isinstance(r, dict)]
    except (OSError, ValueError):
        pass
    try:
        why = read()
    except Exception as exc:
        logger.exception("the finisher's reader for job %s failed", job_id)
        raise _stop("reader_failed", f"the reader did not finish ({type(exc).__name__}); nothing was written") from None
    unread = [r for r in why if r.code == READER_UNREAD]
    if unread:  # the reading itself failed: held, never a round for the agent to talk past
        raise _stop(
            "reader_failed", f"the reader did not read the revision ({unread[0].detail[:200]}); nothing was written"
        )
    out = [r.as_dict() for r in why]
    work.mkdir(parents=True, exist_ok=True)
    tmp = work / f".tmp-{READ}"
    tmp.write_text(json.dumps(out), encoding="utf-8")
    tmp.replace(work / READ)
    return out


def _stop(code: str, message: str) -> Exception:
    from .finish import Stop

    return Stop(code, message)


__all__ = ["READER_UNREAD", "read_check", "read_once", "reader_ask"]
