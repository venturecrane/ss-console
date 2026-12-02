"""The miss classifier: where one code covers several causes and the ledger
carries no sub, a model picks the sub from the registry's fixed list, or says
``new`` (``operator/bin/miss-collect.py``).

WHY (2026-12-02). In the $0 history run 12 of the 75 requests ended with a
person's stop (``stopped_by_smd``) and a free sentence, and three codes each
covered several hand-named causes. Code derives what the ledger's structure and
fixed words tell (``miss_subs.py``); the rest is said only in the stop's
sentence.

WHAT THE MODEL MAY DO. It is shown the code, the stage, the kind, the sentence
and the registered subs with their plain meanings (``means`` in
``operator/contracts/miss-signatures.yaml``), and asked for ONE id from that
list or ``new``. Code checks the answer is one of them; anything else is
``invalid`` and the miss keeps no sub (it stays SPLIT). ``new`` makes the miss
a NEW CAUSE (``miss_signature.NEW_SUB``). The model never names a cause, and
nothing it writes but the checked id is kept.

WHERE IT RUNS. Only in the client's ops workspace, because the sentence is
client text: ``on`` refuses unless ``FLY_APP_NAME`` is a workspace app listed in
``operator/ops-machine/workspaces.json``. It is OFF unless asked: off, a split
miss stays SPLIT and a sentence is never read.

PRICED BEFORE ANY CALL. Every prompt is priced from
``operator/hermes-smd-overlay/shared/anthropic_pricing.json`` (input tokens
counted at one per three characters, which over-counts English, plus the
longest answer). When the total is over the cap, no call is made at all; during
the run a call that could cross the cap with what was spent is not made.

$0 MODES. ``recorded`` answers each prompt from a recording (prompt sha256 ->
answer; ids and one token each, no text), and is how tests run. ``on`` given an
answers file adds each checked answer to it, so the same history re-runs at $0.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from bin.lib.miss_signature import NEW_SUB, Miss, Registry

MODES = ("off", "on", "recorded")
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_CAP_USD = 1.00
MAX_ANSWER_TOKENS = 12
CHARS_PER_TOKEN = 3
PRICING = Path(__file__).resolve().parents[2] / "hermes-smd-overlay" / "shared" / "anthropic_pricing.json"
WORKSPACES = Path(__file__).resolve().parents[2] / "ops-machine" / "workspaces.json"
API = "https://api.anthropic.com/v1/messages"

#: (prompt, model) -> (answer text, input tokens, output tokens)
Caller = Callable[[str, str], tuple[str, int, int]]


@dataclass
class Settings:
    mode: str = "off"
    model: str = DEFAULT_MODEL
    cap_usd: float = DEFAULT_CAP_USD
    answers: Optional[Path] = None


@dataclass
class Outcome:
    """Counts only: what the run asked, got and spent."""

    mode: str
    eligible: int = 0
    asked: int = 0
    picked: int = 0
    new: int = 0
    invalid: int = 0
    unanswered: int = 0
    estimate_usd: float = 0.0
    spent_usd: float = 0.0
    refused: str = ""
    subs: dict[int, str] = field(default_factory=dict)  # index into the items -> checked answer

    def line(self) -> str:
        head = f"CLASSIFIER mode={self.mode} eligible={self.eligible}"
        if self.refused:
            return f"{head} refused={self.refused} estimate=${self.estimate_usd:.4f}"
        return (f"{head} asked={self.asked} picked={self.picked} new={self.new} invalid={self.invalid} "
                f"unanswered={self.unanswered} estimate=${self.estimate_usd:.4f} spent=${self.spent_usd:.4f}")  # fmt: skip


def eligible(reg: Registry, m: Miss, sentence: str) -> bool:
    """A miss the classifier may be asked about: its code is split, it has no
    sub, its code has meanings to show, and a person gave a sentence."""
    return reg.split(m.code, m.sub) and bool(reg.means.get(m.code)) and bool(sentence.strip())


def choices(reg: Registry, code: str) -> list[str]:
    return sorted(reg.means.get(code, {})) + [NEW_SUB]


def prompt(reg: Registry, m: Miss, sentence: str) -> str:
    means = reg.means.get(m.code, {})
    rows = "\n".join(f"{k}: {means[k]}" for k in sorted(means))
    return (
        "A job that drafts legal documents ended without delivering. Pick the ONE id below that best names why, "
        f"from what the person who ended it wrote. If none fits, answer {NEW_SUB}.\n"
        f"Ending code: {m.code}\nStage: {m.stage or 'unknown'}\nKind of job: {m.kind}\n"
        f"What the person wrote: {sentence}\n\nIds:\n{rows}\n{NEW_SUB}: none of the above\n\n"
        "Answer with the id only."
    )


def prompt_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check(answer: str, allowed: list[str]) -> str:
    """The answer when it is one of ``allowed`` (case and spacing aside), else ""."""
    got = answer.strip().strip(".`'\"").strip().lower()
    return got if got in allowed else ""


def price_usd(model: str, tokens_in: int, tokens_out: int, pricing: Path = PRICING) -> float:
    rows = json.loads(pricing.read_text(encoding="utf-8"))["models"]
    row = rows.get(model)
    if row is None:
        raise ValueError(f"no price for model {model}")
    cents = tokens_in * row["input_per_million_cents"] + tokens_out * row["output_per_million_cents"]
    return cents / 1_000_000 / 100


def estimate_usd(model: str, text: str) -> float:
    return price_usd(model, len(text) // CHARS_PER_TOKEN + 1, MAX_ANSWER_TOKENS)


def in_workspace(env: Optional[dict[str, str]] = None, registry: Path = WORKSPACES) -> bool:
    """This process runs on a client ops workspace Machine."""
    app = (env if env is not None else os.environ).get("FLY_APP_NAME", "")
    doc = json.loads(registry.read_text(encoding="utf-8"))
    apps = {str((w or {}).get("app") or "") for w in (doc.get("workspaces") or {}).values()}
    return bool(app) and app in apps


def api_caller(text: str, model: str) -> tuple[str, int, int]:  # pragma: no cover - the one paid seam
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("no ANTHROPIC_API_KEY in this environment")
    body = json.dumps({"model": model, "max_tokens": MAX_ANSWER_TOKENS,
                       "messages": [{"role": "user", "content": text}]}).encode("utf-8")  # fmt: skip
    req = urllib.request.Request(API, data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https API url
        doc = json.loads(resp.read().decode("utf-8"))
    answer = "".join(b.get("text", "") for b in doc.get("content") or [] if b.get("type") == "text")
    usage = doc.get("usage") or {}
    return answer, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


def _recorded(path: Optional[Path]) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in doc.items()} if isinstance(doc, dict) else {}


def _refusal(s: Settings, total: float, env: Optional[dict[str, str]]) -> str:
    if s.mode not in MODES:
        return "bad_mode"
    if s.mode == "on" and not in_workspace(env):
        return "not_a_client_workspace"
    if s.mode == "on" and total > s.cap_usd:
        return "estimate_over_cap"
    return ""


def classify(reg: Registry, items: list[tuple[Miss, str]], s: Settings, call: Optional[Caller] = None,
             env: Optional[dict[str, str]] = None) -> Outcome:  # fmt: skip
    """Ask about each eligible (miss, sentence); write each checked answer onto
    the miss's sub. A miss not asked, refused or answered outside the list keeps
    its sub as it was."""
    out = Outcome(s.mode)
    asks = [(i, prompt(reg, m, w)) for i, (m, w) in enumerate(items) if eligible(reg, m, w)]
    out.eligible = len(asks)
    if s.mode == "off" or not asks:
        return out
    out.estimate_usd = sum(estimate_usd(s.model, t) for _, t in asks) if s.mode == "on" else 0.0
    out.refused = _refusal(s, out.estimate_usd, env)
    if out.refused:
        return out
    book = _recorded(s.answers)
    for i, text in asks:
        m = items[i][0]
        if s.mode == "recorded":
            raw = book.get(prompt_key(text))
        elif out.spent_usd + estimate_usd(s.model, text) > s.cap_usd:
            raw = None
        else:
            raw, t_in, t_out = (call or api_caller)(text, s.model)
            out.spent_usd += price_usd(s.model, t_in, t_out)
        if raw is None:
            out.unanswered += 1
            continue
        out.asked += 1
        got = check(raw, choices(reg, m.code))
        if not got:
            out.invalid += 1
            continue
        out.subs[i] = got
        out.new += got == NEW_SUB
        out.picked += got != NEW_SUB
        m.sub = got
        book[prompt_key(text)] = got
    if s.mode == "on" and s.answers is not None:
        s.answers.write_text(json.dumps(book, sort_keys=True, indent=0), encoding="utf-8")
    return out


__all__ = ["MODES", "Outcome", "Settings", "check", "choices", "classify", "eligible", "in_workspace", "prompt",
           "prompt_key", "price_usd"]  # fmt: skip
