"""THE CHECKING AGENT'S DECLARED QUESTIONS (check_agent.py): what an independent checker is asked about a document
the lead wrote, declared once each, so a second question is added beside the first without touching the runner.

THE SWITCH. ``workspaces.<slug>.monitor.verify`` in ops-machine/workspaces.json (:func:`mode`): ``true`` is
today's two readers (result_verify.py), byte for byte; ``"agent"`` is the checking agent (check_agent.py); absent or
anything else is off. verify_gate.py dispatches on it.

THE INTERFACE A QUESTION IMPLEMENTS. A :class:`Question` is plain data and functions; the runner (check_agent.py)
owns everything else: the cache, the purse and its reservation (kind ``verify``), the pool of calls, the wall
bound, the asking again of a malformed answer, the bound of two send-backs, and every note about the run itself.

    Question(name, version, brief, model_key, rounds, units, parse, fulfil, posture, plants, confirm, stands)

- ``units(ctx, file) -> list[Unit]``: what one call reads of one filed file (a Word file only; ``file`` is
  result_check's ``File``). Each unit is self-contained: its text and the material handed with it.
- ``parse(text, unit) -> Answer``: the model's answer, or ``ValueError`` when it is malformed (asked once more,
  then the unit counts in ``checker_partial``).
- ``fulfil(ctx, unit, asks) -> list[Material] | None``: what the answer asked to see (free: code, no model). None or
  empty ends the unit after its first round; else the unit is read again, once per further round, with it.
- ``posture(ctx, unit, findings) -> (refusals, notes)``: the findings as result_check findings (each a dict with
  ``code`` and the keys result_check keeps) and notes. A refusal must carry ``key``: what makes it the same finding
  next check (it is taken off before the finding is written).
- ``plants(ctx, unit, seed) -> list[Unit] | None``: copies of the unit with known errors put in, each unit's
  ``context["planted"]`` the list of (paragraph, sentence) planted. None when the question plants nothing. A
  planted unit's answer is never a finding and never written.
  With ``proof``, a planted copy missed is read once more with another seed, and missed again it holds the filing
  (check_tally ``proven``).
- ``confirm(ctx, unit, refusal, guarded) -> (refusal | None, note | None)``: an optional second, independent read of
  one refusal; ``guarded(fn, *args, _cost=usd, **kw)`` runs ``fn`` as one of the run's paid calls (wall, gate, pool,
  and ``_cost`` held against the purse, :class:`NoRoom` when it does not fit). A refusal it does not back becomes its
  note.
- ``stands``: the note a refusal becomes once it was sent back :data:`REFUSALS` times and is found again, and
  ``stands_say`` what that note tells the lead.
- ``notes(ctx, file) -> list[note]``: optional; notes about one file that need no call (structure: a paper with
  no reference paper of the firm's to compare with). The runner calls it once per file of every check.
- ``whole(ctx) -> list[Unit]``: optional; the units of a question about the result as a whole (the reply,
  reply_question.py), asked whether or not a file is filed. ``bounded`` false: its refusals go back every time.
- ``quote(refusal) -> str``: the one line of the quote file (``<row home>/facts-check.txt``) the refusal points to;
  the matter's words stay there, never in check.json.

    Ctx(home, row, result, files, saved, good, bases, memo)
    Unit(key, text, material, context)
    Material(kind, label, text, sha, layer, seeded) # kind "text" | "picture" | "unshown"; a picture's text is its
                                            # verify_pictures token, ``layer`` a thin page's own text layer;
                                            # "unshown" a page whose only text is the lead's reading (no text)
    Answer(findings, asks)

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: How many times one finding goes back to the lead before it stands as a note.
REFUSALS = 2
#: The values of ``monitor.verify``: today's readers, and the checking agent.
READERS, AGENT, OFF = "readers", "agent", "off"


@dataclass(frozen=True)
class Material:
    """One thing handed with a unit: a page's text, or its picture (``text`` is the picture's token)."""

    kind: str  # "text", "picture" or "unshown"
    label: str  # what the model is told it is, e.g. "file.pdf | page 3"
    text: str
    sha: str = ""
    #: A thin page's own text layer, shown beside its picture.
    layer: str = ""
    #: Found by code's words search, not cited by the writer (facts_words.py).
    seeded: bool = False

    def __post_init__(self) -> None:
        if not self.sha:
            said = f"{self.kind}\0{self.label}\0{self.text}\0{self.layer}" + ("\0seeded" if self.seeded else "")
            object.__setattr__(self, "sha", hashlib.sha256(said.encode()).hexdigest())


@dataclass
class Unit:
    """What one call reads: its key (stable across checks), its text and the material handed with it."""

    key: str
    text: str
    material: list[Material] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)

    def digest(self) -> str:
        """Its text and material: unchanged, the cached answer stands."""
        return hashlib.sha256(json.dumps([self.text, [m.sha for m in self.material]]).encode()).hexdigest()


@dataclass
class Answer:
    findings: list[dict[str, Any]] = field(default_factory=list)
    asks: list[dict[str, Any]] = field(default_factory=list)
    #: The sentences an item was about that was dropped as not in the fixed words: an earlier round's answer on
    #: them stands.
    dropped: list[int] = field(default_factory=list)


@dataclass
class Ctx:
    """What a question reads (result_check's own values); ``memo`` is the question's own working state."""

    home: Path
    row: dict[str, Any]
    result: dict[str, Any]
    files: Sequence[Any]
    saved: Any
    good: dict[str, list[Any]]
    bases: dict[str, bytes]
    memo: dict[str, Any] = field(default_factory=dict)


Guarded = Callable[..., Any]


class NoRoom(Exception):
    """A paid call whose own projection does not fit what the check may still spend: it is not made."""


@dataclass(frozen=True)
class Question:
    name: str
    version: str
    brief: str
    model_key: str
    rounds: int
    units: Callable[[Ctx, Any], list[Unit]]
    parse: Callable[[str, Unit], Answer]
    fulfil: Callable[[Ctx, Unit, list[dict[str, Any]]], "list[Material] | None"]
    posture: Callable[[Ctx, Unit, list[dict[str, Any]]], tuple[list[dict[str, Any]], list[dict[str, Any]]]]
    plants: Callable[[Ctx, Unit, str], "list[Unit] | None"] | None = None
    confirm: Callable[[Ctx, Unit, dict[str, Any], Guarded], tuple[dict[str, Any] | None, dict[str, Any] | None]] | None = None  # fmt: skip
    stands: str = ""
    #: What the ``stands`` note tells the lead to do (its ``say``).
    stands_say: str = ""
    quote: Callable[[dict[str, Any]], str] | None = None
    #: The shared prefix every call of this question carries after its brief (cached): ``prefix(ctx) -> str``.
    prefix: Callable[[Ctx], str] | None = None
    #: Notes of one file that need no call (``notes(ctx, file) -> list[note]``), once per file of every check.
    notes: Callable[[Ctx, Any], list[dict[str, Any]]] | None = None
    #: The note of one unit the check's purse left unread (``unread(unit) -> note``), beside ``checker_partial``.
    unread: Callable[[Unit], dict[str, Any]] | None = None
    #: Whether a planted copy missed twice holds the filing (check_tally ``again``, ``proven``): a section is
    #: proven only when its reader caught what was planted in it.
    proof: bool = False
    #: A question about the result as a whole, not one file (``whole(ctx) -> list[Unit]``): its units are asked
    #: whether or not a file is filed, and it reads no page of the matter (the reply, reply_question.py).
    whole: Callable[[Ctx], list[Unit]] | None = None
    #: False: a refusal is sent back every time it is found, never standing as a note after :data:`REFUSALS`.
    bounded: bool = True


def _monitor(slug_file: Path | None, workspaces: Path | None) -> dict[str, Any]:
    """This workspace's ``monitor`` block of ops-machine/workspaces.json; empty when unreadable or absent."""
    from document_deliverables.support import still_ours

    here = Path(__file__).resolve().parents[2] / "ops-machine" / "workspaces.json"
    try:
        slug = (slug_file or still_ours.SLUG_FILE).read_text(encoding="utf-8").strip()
        doc = json.loads((workspaces or here).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    spaces = doc.get("workspaces") if isinstance(doc, dict) else None
    space = spaces.get(slug) if isinstance(spaces, dict) and slug else None
    monitor = space.get("monitor") if isinstance(space, dict) else None
    return monitor if isinstance(monitor, dict) else {}


def mode(slug_file: Path | None = None, workspaces: Path | None = None) -> str:
    """:data:`READERS` when this workspace's ``monitor.verify`` is exactly true, :data:`AGENT` when it is the string
    ``"agent"``, else :data:`OFF` (a missing or unreadable file, an unknown slug, anything malformed)."""
    value = _monitor(slug_file, workspaces).get("verify")
    if value is True:
        return READERS
    return AGENT if value == AGENT else OFF


def check_max(slug_file: Path | None = None, workspaces: Path | None = None) -> float | None:
    """``monitor.check_max_usd``: the most one check may spend, authored per workspace; None when absent or not a
    positive number (the side ceiling alone)."""
    value = _monitor(slug_file, workspaces).get("check_max_usd")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


def questions() -> list[Question]:
    """Every question the checking agent asks, in order (imported here, so a question's module loads only in agent
    mode). A further question is added to this list."""
    from document_deliverables.support import facts_question, reply_question, structure_question

    return [reply_question.QUESTION, facts_question.QUESTION, structure_question.QUESTION]


__all__ = ["AGENT", "OFF", "READERS", "REFUSALS", "Answer", "Ctx", "Guarded", "Material", "NoRoom", "Question",
           "Unit", "check_max", "mode", "questions"]  # fmt: skip
