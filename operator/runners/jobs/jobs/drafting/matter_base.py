"""A first draft of discovery responses is laid on the firm's own filed
responses to an earlier set on the same matter, when the matter holds them
(2026-12-04).

WHY. A first draft of responses to a second set was laid in the firm's pinned
Word file, made long ago from another matter's paper. It came back with that
paper's footer, its Responding Party, its party labels (Claimant and Respondent
on a court matter of Plaintiff and Defendant), a short preliminary statement,
and its label style and spacing. What fixed it by hand was building on the
matter's own filed responses to set one: the firm's paper, already right for
this case.

THE ORDER the paper is chosen in (``library_pick.pick_base``):

1. the firm's own filed responses on this matter (this module);
2. the file accepted in the firm's Document Library for the class;
3. the firm's pinned file.

The gate before spend still asks for 2 or 3 (``exemplar_gate``): this paper is
read from the matter's pull, which comes after the gate, and a matter with no
filed responses must still have the firm's own file to fall back on.

WHAT COUNTS, all by code and no model call. A document of the matter's pull
that the finder's own reading (``served_page.classify``) calls a response paper
of a kind it can read, whose RESPONDING PARTY line names our client, that shows
it was served (``served_papers.was_served``: a proof of service or a dated
signature; never a file named as a draft), that is a Word file on disk, and that
the Operator did not write (``firmbase.adopt.operator_authored``: our words and
our styles are never the firm's paper). Of those, a response to the same kind
of set and asking party as one this job drafts comes first, then the same kind,
then any; the latest listed first within each.

WHAT IS MADE of it is the library's discovery file (``library_setup.frame_make``):
the firm's page, styles, headers and footers, its running footer title marked
for each draft's own title, and its FRAME (preliminary statement, general
objections, closing) with this case's facts as marked places the draft fills.
A paper that will not make one, or whose frame keeps none of the firm's opening
words, is passed over for the next; none left, the library's file or the pin is
used as before. When the matter holds any such paper, the choice is written
beside the job (:data:`RECORD`, ids and codes only, never a name or a word of
the paper); a matter with none leaves the job exactly as it was.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from . import provenance, served_papers as papers
from .party_lines import names_client
from .served import PLAN, clients_of
from .served_docs import Doc, docs as matter_docs
from .served_page import _ASKING, _value, classify, set_numbers
from .served_slice import RESPONDING

#: The one class this applies to: a first draft of discovery responses.
KIND = "discovery_response"
#: Beside the job's data: which matter paper the draft was laid on, or why none.
RECORD = "matter-base.json"
#: How many filed papers are tried before the library's file is used.
TRIES = 4


@dataclass(frozen=True)
class Filed:
    """One of the firm's filed response papers on the matter."""

    doc: Doc
    set_type: str
    set_number: int | None
    asking: str


@dataclass(frozen=True)
class MatterPaper:
    """The discovery file made from a filed paper: its bytes and the record's facts."""

    data: bytes
    doc_id: str
    source_sha256: str
    set_type: str
    counts: dict[str, int]


def filed_responses(docs: Iterable[Doc], clients: list[str]) -> list[Filed]:
    """Every response paper of our client's on the matter that was served, as a Word file on disk."""
    ev = provenance.Evidence(tuple(clients))
    out: list[Filed] = []
    for d in docs:
        what, kind = classify(d, ev)
        if what != "response" or not kind or d.ext != ".docx" or not d.path or not Path(d.path).is_file():
            continue
        responding = _value(RESPONDING, d.first)
        if not responding or not names_client(responding, clients):
            continue
        if not papers.was_served(d.name, d.text):
            continue
        nums = set_numbers(d.first)
        out.append(Filed(d, kind, nums[0] if nums else None, _value(_ASKING, d.first)))
    return out


def ranked(filed: list[Filed], owed: list[dict[str, Any]]) -> list[Filed]:
    """Same kind and asking party as a set this job drafts first, then the same
    kind, then any; the latest listed first within each."""
    from . import parties

    kinds = {str(s.get("set_type") or "") for s in owed}

    def rank(f: Filed) -> int:
        same_kind = f.set_type in kinds
        same_party = any(
            str(s.get("set_type") or "") == f.set_type
            and f.asking
            and parties.same(f.asking, str(s.get("propounding_party") or ""))
            for s in owed
        )
        return 0 if same_party else 1 if same_kind else 2

    by_date = sorted(filed, key=lambda f: f.doc.listed or "", reverse=True)
    return sorted(by_date, key=rank)


def _owed(data: Path) -> list[dict[str, Any]]:
    """The sets this job drafts, from its frozen plan (none when there is none yet)."""
    try:
        doc = json.loads((Path(data) / PLAN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    sets = doc.get("sets") if isinstance(doc, dict) else None
    return [s for s in sets or [] if isinstance(s, dict)]


def _firm_lists() -> tuple[list[str], list[list[str]]]:
    """The firm's identity lines and attorney blocks, as the library's maker reads them."""
    from ..library_setup import accept

    return accept.identity(None), accept.attorney_blocks(None)


def make(blob: bytes, identity: list[str], blocks: list[list[str]]) -> tuple[Any, str]:
    """(the made discovery file, "") or (None, the code it was passed over for)."""
    from ..firmbase.adopt import operator_authored
    from ..library_setup.frame_make import make_frame
    from ..library_setup.make import Unusable

    try:
        if operator_authored(blob):
            return None, "operator_authored"
        made = make_frame(KIND, blob, identity, blocks)
    except Unusable as exc:
        return None, exc.code
    except Exception as exc:  # noqa: BLE001 - a firm paper that will not open is passed over, never a crash
        return None, f"unreadable:{type(exc).__name__}"
    if not made.counts.get("kept_front", 0):
        return None, "standard_wording_not_kept"
    return made, ""


def _write(data: Path, body: dict[str, Any]) -> None:
    p = Path(data) / RECORD
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(p)


def choose(
    data: Path,
    clients: list[str],
    firm_lists: Callable[[], tuple[list[str], list[list[str]]]] | None = None,
) -> MatterPaper | None:
    """The discovery file made from the firm's filed responses on this matter,
    or None (the library's file or the pin is used). Writes :data:`RECORD`."""
    filed = ranked(filed_responses(matter_docs(data), clients), _owed(data))
    passed: list[dict[str, str]] = []
    if not filed:  # nothing to record: the job is as it was
        return None
    try:
        identity, blocks = (firm_lists or _firm_lists)()
    except Exception as exc:  # noqa: BLE001 - the firm's lists unreadable: the library's file, as before
        _write(data, {"used": None, "filed_papers": len(filed), "passed_over": [], "why": type(exc).__name__})
        return None
    for f in filed[:TRIES]:
        blob = Path(f.doc.path).read_bytes()
        made, code = make(blob, identity, blocks)
        if made is None:
            passed.append({"doc_id": f.doc.id, "code": code})
            continue
        out = MatterPaper(made.data, f.doc.id, hashlib.sha256(blob).hexdigest(), f.set_type, dict(made.counts))
        _write(
            data,
            {
                "used": {"doc_id": f.doc.id, "set_type": f.set_type, "set_number": f.set_number},
                "filed_papers": len(filed),
                "passed_over": passed,
            },
        )
        return out
    _write(data, {"used": None, "filed_papers": len(filed), "passed_over": passed})
    return None


def for_run(run: Any) -> MatterPaper | None:
    """:func:`choose` for a drafting job of :data:`KIND`; None for any other class."""
    if run.cls != KIND:
        return None
    return choose(run.data, clients_of(run.data))


__all__ = ["KIND", "RECORD", "TRIES", "Filed", "MatterPaper", "choose", "filed_responses", "for_run", "make", "ranked"]
