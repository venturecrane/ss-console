"""Every paid answer of the visit-first chronology, saved before it is used.

Salvaged from ``visit_once_calls._ask`` (plan chron-visit-first, step 5). The
index and repair requests go through ``ask``: the answer is saved under
``<cache_dir>/<kind>-<hash>.json``, where the hash is sha256 of the system
prompt, the model and the request text. A resume, or the same request asked
again, reads the saved answer and pays nothing when it validates.

A reply that does not validate, is cut off at its token cap, or is refused
is one failed attempt; the request is asked again (a cut-off one with the
larger cap) up to ``attempts`` times in one ``ask``. After that ``ask``
raises a typed error (``Refused``, ``CutOff``, ``Invalid``) the stage turns
into its failed-resumable exit. A saved reply that failed is kept: the next
resume starts its own attempts (a cut-off one at the larger cap), never
re-pays for an answer that validated.

``client`` is the paid doorway (``StageRun.doorway``) or anything with its
``call(stage, **request)`` returning ``.text`` and ``.stop_reason``.
A cost limit (``LimitHold``) and any exception named in ``reraise`` are never
a failed attempt: they stop the stage.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

from ..limits import LimitHold

MAX_TOKENS = 16_000
RETRY_MAX_TOKENS = 32_000
ATTEMPTS = 2
EFFORT = "high"


class AskFailed(RuntimeError):
    """No validated answer after the attempts; `reason` names the last failure."""

    reason = "failed"

    def __init__(self, kind: str, key: str, attempts: int, detail: str = "") -> None:
        super().__init__(f"{kind} {key}: {self.reason} after {attempts} attempt(s){': ' + detail if detail else ''}")
        self.kind, self.key, self.attempts = kind, key, attempts


class Refused(AskFailed):
    reason = "refused"


class CutOff(AskFailed):
    reason = "cut off at the token cap"


class Invalid(AskFailed):
    reason = "did not validate"


def request_hash(system: str, model: str, user: str) -> str:
    blob = json.dumps({"system": system, "model": model, "user": user}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def parse_json(text: str) -> Any:
    """The JSON value a reply carries (a ```json fence allowed), or None."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except ValueError:
        pass
    for open_, close in (("[", "]"), ("{", "}")):
        a, b = t.find(open_), t.rfind(close)
        if 0 <= a < b:
            try:
                return json.loads(t[a : b + 1])
            except ValueError:
                continue
    return None


def _save(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(path)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        got = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def saved_path(cache_dir: Path, kind: str, system: str, model: str, user: str) -> Path:
    return Path(cache_dir) / f"{kind}-{request_hash(system, model, user)[:32]}.json"


def saved(
    system: str, model: str, user: str, cache_dir: Path, kind: str, validate: Callable[[Any, int], Any] | None = None
) -> Any:
    """The saved answer `ask` would return without paying, or None: $0, nothing written (a resume's count)."""
    h = request_hash(system, model, user)
    got = _read(Path(cache_dir) / f"{kind}-{h[:32]}.json")
    if got is None or got.get("hash") != h or got.get("stop_reason") in ("max_tokens", "refusal"):
        return None
    check = validate or (lambda data, _attempt: data)
    return check(parse_json(str(got.get("text") or "")), int(got.get("attempt") or 1))


def ask(
    client: Any,
    system: str,
    model: str,
    user: str,
    cache_dir: Path,
    *,
    stage: str,
    kind: str,
    key: str = "",
    validate: Callable[[Any, int], Any] | None = None,
    max_tokens: int = MAX_TOKENS,
    retry_max_tokens: int = RETRY_MAX_TOKENS,
    attempts: int = ATTEMPTS,
    effort: str = EFFORT,
    reraise: tuple[type[BaseException], ...] = (),
    log: Callable[[str], None] | None = None,
    on_reply: Callable[[Any], None] | None = None,
) -> Any:
    """The validated answer to one request. `validate(parsed, attempt)`
    returns the answer or None (the default accepts any parsed JSON value).
    Raises ``Refused``/``CutOff``/``Invalid`` after `attempts` failed attempts.
    `on_reply(result)` sees every reply as it arrives (its usage, its stop reason)."""
    check = validate or (lambda data, _attempt: data)
    h = request_hash(system, model, user)
    path = Path(cache_dir) / f"{kind}-{h[:32]}.json"
    say = log or (lambda _m: None)
    saved = _read(path)
    done, last = 0, Invalid
    if saved is not None and saved.get("hash") == h:
        done = int(saved.get("attempt") or 1)
        stop = saved.get("stop_reason")
        if stop == "max_tokens":
            max_tokens = max(max_tokens, retry_max_tokens)
        elif stop != "refusal":
            got = check(parse_json(str(saved.get("text") or "")), done)
            if got is not None:
                return got  # a resume pays nothing for an answer it already has
    for n in range(1, attempts + 1):
        attempt = done + n
        try:
            r = client.call(
                stage,
                model=model,
                system=system,
                messages=[{"role": "user", "content": user}],
                max_tokens=max_tokens,
                effort=effort,
                stream=True,
                custom_id=f"{kind}-{key}-{attempt}",
            )
        except LimitHold:
            raise
        except reraise:
            raise
        except Exception as exc:  # noqa: BLE001 - one failed call is one failed attempt
            say(f"  {stage} {kind} {key} attempt {attempt} failed: {str(exc)[:110]}")
            last = Invalid
            continue
        stop = getattr(r, "stop_reason", None)
        if on_reply is not None:
            on_reply(r)
        _save(path, {"hash": h, "model": model, "text": r.text, "stop_reason": stop, "attempt": attempt})
        if stop == "refusal":
            say(f"  {stage} {kind} {key} attempt {attempt} refused")
            last = Refused
            continue
        if stop == "max_tokens":
            say(f"  {stage} {kind} {key} attempt {attempt} cut off at {max_tokens} tokens")
            max_tokens, last = max(max_tokens, retry_max_tokens), CutOff
            continue
        got = check(parse_json(r.text), attempt)
        if got is not None:
            return got
        say(f"  {stage} {kind} {key} attempt {attempt}: reply did not validate")
        last = Invalid
    raise last(kind, key, attempts)
