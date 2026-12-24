"""``jobs library-stock``: SMD makes a firm's discovery library file from one of
the firm's own filed papers, for the root writer to stock (the jobs half of
``establish_intake/library_stock.py``).

Run in the client's ops workspace by SMD, with a finished paper the firm filed
(downloaded from the matter's file; its file id is the provenance)::

    jobs library-stock --kind discovery_response --docx PAPER.docx \\
        --source-file-id <file id> --out DIR [--source-version V] [--attorney KEY]

It refuses a paper the Operator wrote (``firmbase.adopt.operator_authored``: our
words must never become the firm's standard), makes the file with
``frame_make.make_frame`` (the firm's styles and its standard wording, the case
facts taken out), and runs the root writer's own no-client-text check on the
result (``establish_intake/blank_form.py``) before it writes anything. It writes
``DIR/library-file.docx`` and ``DIR/library-file.json`` and prints counts and
codes, never a word of the paper. A paragraph of the paper that kept a possible
case fact is dropped; the file is refused only when nothing of its front was
kept (``--allow-partial`` overrides). A frame whose closing came out empty is
stocked with its front alone (``closing: none``): drafts keep their own closing.

A DEMAND LETTER (``--kind demand_letter.pre_suit`` or ``.litigation``) is
stocked from the firm's tagged house reference, its own demand with each
paragraph kind tagged ``PROTO:<kind>`` (``demand_make``): every prototype keeps
its formatting and only its tag, the letterhead and footer keep the firm's
fixed wording, and the file must carry every kind the ``--layout`` writer
needs. Its contract is ``prototypes``; the root writer judges its body to hold
the tags and nothing else.

AN EXAMPLE (``--example``, 2026-12-03) is the firm's filed paper kept whole:
a finished document whose wording and voice a first draft of its kind follows
(``jobs/drafting/examples``). Nothing of its content is taken out (only the font
files Word saved inside it, ``fonts.py``: the font names stay), so no no-client-text check
runs on it (the root writer exempts this contract alone); a paper the Operator
wrote is still refused. ``--set-type`` names the kind of discovery set it is,
so a response to requests for admission follows the firm's own response to
requests for admission; a discovery example must name it. Only a kind the
drafting lane reads examples for (:data:`EXAMPLE_KINDS`) takes one. Its contract
is ``example``; it joins the slot's list and replaces nothing.

A MEDICAL CHRONOLOGY (``--kind medical_chronology``, 2026-12-07) is stocked from
one of the firm's finished chronologies (``chronology_make``): its styles, page
setup, headers and footers, its headings and its table's header row are kept,
and every other paragraph and table row of the case is removed. The chronology
job writes its rows into that table. Its contract is ``styles`` (the body is
written fresh); an example of it is the firm's finished chronology, kept whole.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import accept as accept_mod
from .frame_make import make_frame
from ..drafting.firm import ENV_DIR as INPUTS_ENV
from .make import Unusable

MADE, SIDECAR = "library-file.docx", "library-file.json"


DEMAND_KINDS = ("demand_letter.pre_suit", "demand_letter.litigation")
#: The kinds stocked as a styles frame made from a filed paper (``frame_make``).
FRAME_KINDS = ("discovery_response", "discovery_set")
#: The chronology's kind (``chronology_make.KIND``): a base made from a finished chronology.
CHRONOLOGY = "medical_chronology"
#: The kinds an example may be stocked for: every slot of the document-kind
#: registry (``contracts/document-kinds.yaml``), a kind with variants one slot per
#: variant. Every kind takes one since 2026-12-22: the firm's ops workspace's lead
#: lays out any kind's slot, its finished papers included (``row_tools library``),
#: and the library keeper stocks each slot by its rule (``firmbase.hunt_rules``,
#: ``firmbase.own_papers.kinds``). Pinned equal to the registry by
#: ``tests/document-kinds-registry.test.ts``, so a kind added there is stockable.
#: A demand's example is its variant's (2026-12-09): the demand job takes the
#: letter's format from the firm's finished demand of that variant
#: (``jobs/demand/library_pick.pick_example``), never from another variant's.
EXAMPLE_KINDS = (
    "discovery_set",
    "discovery_response",
    *DEMAND_KINDS,
    "mediation_brief",
    "memo",
    "depo_outline",
    "letter",
    "settlement_statement",
    "separate_statement",
    "motion_package",
    "minors_compromise",
    "trial_binder",
    "production_list",
    "medical_chronology",
    "pleadings_chart",
    "osc_response",
    "complaint",
    "cross_complaint",
    "answer",
)
EXAMPLE = "example"
#: A kind the registry does not name, that the firm's own papers showed and a
#: reader named (2026-12-22): an example of it is kept like any other (the root
#: writer's ``library_accept.OPEN_EXAMPLE_KIND``, pinned equal by
#: ``tests/test_drafting_library_examples.py``). Never a registry kind's base name.
OPEN_EXAMPLE_KIND = r"[a-z][a-z0-9_]{1,47}"


def open_example_kind(kind: str) -> bool:
    """A kind no list names that an example may still be kept for (:data:`OPEN_EXAMPLE_KIND`)."""
    import re

    bases = {k.split(".", 1)[0] for k in EXAMPLE_KINDS}
    return bool(re.fullmatch(OPEN_EXAMPLE_KIND, kind or "")) and kind not in bases


def example_kind(kind: str) -> bool:
    """An example may be kept for ``kind``: a registry slot, or an open kind."""
    return kind in EXAMPLE_KINDS or open_example_kind(kind)


@dataclass(frozen=True)
class Example:
    """A finished paper kept whole, in the shape :func:`write` reads."""

    data: bytes
    set_type: str | None
    fixed_strings: tuple[str, ...] = ()
    counts: dict[str, int] = field(default_factory=dict)


def set_type_refusal(kind: str, set_type: str | None) -> str:
    """'' or why ``set_type`` does not go with ``kind``: a discovery set or
    response names its set from the registry's own words; any other kind none."""
    from ..drafting.set_types import SET_TYPES
    from ..drafting import set_items

    allowed = {"discovery_set": tuple(set_items.WORDS), "discovery_response": tuple(SET_TYPES)}.get(kind, ())
    if allowed and set_type is None:
        return "set_type_required"
    if set_type is not None and set_type not in allowed:
        return "set_type_not_for_kind"
    return ""


def example_made(
    kind: str, blob: bytes, set_type: str | None, ours: bool | None = None
) -> tuple[Example | None, dict[str, Any]]:
    """(the example or None, the answer). The paper is kept whole; one the
    Operator wrote is refused (our words must never become the firm's voice).
    ``ours``: the caller's own decision that the Operator wrote it, from the
    seat's write record and the file's owner (``firmbase.uploader.verdict``),
    in place of the file's marks; None reads the marks (``operator_authored``)."""
    from ..firmbase.adopt import operator_authored

    if not example_kind(kind):
        return None, {"status": "refused", "code": "kind_has_no_examples"}
    if code := set_type_refusal(kind, set_type):
        return None, {"status": "refused", "code": code}
    if operator_authored(blob) if ours is None else ours:
        return None, {"status": "refused", "code": "operator_authored"}
    from .fonts import drop_embedded_fonts

    from ..firmbase.adopt import library_clean

    kept, fonts = drop_embedded_fonts(blob)  # a saved font is not the firm's format (fonts.py)
    kept = library_clean(kept)  # kept whole, but no hidden data of the matter it came from
    answer: dict[str, Any] = {"status": "made", "contract": EXAMPLE, "set_type": set_type}
    if fonts:
        answer["embedded_fonts_dropped"] = fonts
    return Example(kept, set_type, counts={"embedded_fonts": fonts} if fonts else {}), answer


def demand_made(blob: bytes, layout: str, identity: list[str]) -> tuple[Any, dict[str, Any]]:
    """A demand library file (``demand_make``) and its answer, the root
    writer's own check run on it where the overlay can be imported."""
    from .demand_make import make_prototypes

    try:
        made = make_prototypes(blob, layout, identity)
    except Unusable as exc:
        return None, {"status": "refused", "code": exc.code, "detail": str(exc)}
    answer = {"status": "made", "contract": "prototypes", "kinds": len(made.kinds), "counts": made.counts}
    try:
        from establish_intake import blank_form
    except ImportError:
        return made, {**answer, "check": "root_writer"}
    tags = [s for s in made.fixed_strings if s.startswith("PROTO:")]
    checked = blank_form.check(made.data, made.fixed_strings, document_fixed=tags)
    if not checked.ok:
        return None, {"status": "refused", "code": "no_client_text_check", "problems": len(checked.problems)}
    return made, {**answer, "check": "passed"}


def chronology_made(blob: bytes, identity: list[str]) -> tuple[Any, dict[str, Any]]:
    """A chronology base (``chronology_make``) and its answer, the root writer's
    own check run on it where the overlay can be imported."""
    from ..firmbase.adopt import operator_authored
    from .chronology_make import make_chronology_base

    if operator_authored(blob):
        return None, {"status": "refused", "code": "operator_authored"}
    try:
        made = make_chronology_base(blob, identity)
    except Unusable as exc:
        return None, {"status": "refused", "code": exc.code}
    answer = {"status": "made", "contract": "styles", "counts": made.counts}
    try:
        from establish_intake import blank_form
    except ImportError:
        return made, {**answer, "check": "root_writer"}
    checked = blank_form.check(made.data, made.fixed_strings)
    if not checked.ok:
        return None, {"status": "refused", "code": "no_client_text_check", "problems": len(checked.problems)}
    return made, {**answer, "check": "passed"}


def made_for(
    kind: str, blob: bytes, identity: list[str], blocks: list[list[str]], allow_partial: bool = False
) -> tuple[Any, dict[str, Any]]:
    """(the made file or None, the answer). Every check before anything is
    written; the root writer runs the no-client-text check again on the bytes
    it is handed, so where the jobs runner cannot import it (a seat's jobs
    environment holds no overlay) the answer says it is left to the writer."""
    from ..firmbase.adopt import operator_authored

    if operator_authored(blob):
        return None, {"status": "refused", "code": "operator_authored"}
    try:
        made = make_frame(kind, blob, identity, blocks)
    except Unusable as exc:
        return None, {"status": "refused", "code": exc.code}
    if not made.counts.get("kept_front", 0) and not allow_partial:
        return None, {"status": "refused", "code": "standard_wording_not_kept", "counts": made.counts}
    answer = {
        "status": "made",
        "set_type": made.set_type,
        "counts": made.counts,
        # A frame with no closing: drafts keep their own (the roster's signature block).
        "closing": "kept" if made.counts.get("kept_closing", 0) else "none",
    }
    try:
        from establish_intake import blank_form
    except ImportError:
        return made, {**answer, "check": "root_writer"}
    checked = blank_form.check(made.data, made.fixed_strings)
    if not checked.ok:
        return None, {"status": "refused", "code": "no_client_text_check", "problems": len(checked.problems)}
    return made, {**answer, "check": "passed"}


def write(
    out: Path,
    made: Any,
    kind: str,
    source_file_id: str,
    version: str,
    attorney: str | None,
    contract: str = "styles",
    source_matter_id: str | None = None,
) -> None:
    """The made file and its sidecar. ``source_matter_id``, the matter the source file sits on, is written only
    when given: a sidecar without it reads, and dumps, as before."""
    out.mkdir(parents=True, exist_ok=True)
    (out / MADE).write_bytes(made.data)
    side = {
        "kind": kind,
        "attorney": attorney,
        "source_file_id": source_file_id,
        "source_version": version,
        "contract": contract,
        "fixed_strings": list(made.fixed_strings),
        "set_type": made.set_type,
        "counts": made.counts,
    }
    if source_matter_id:
        side["source_matter_id"] = source_matter_id
    (out / SIDECAR).write_text(json.dumps(side, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _made(args: argparse.Namespace, blob: bytes, identity: list[str], blocks: Any) -> tuple[Any, dict[str, Any], str]:
    """(the made file or None, the answer, its contract) for the kind asked."""
    if args.example:
        made, answer = example_made(args.kind, blob, args.set_type)
        return made, answer, EXAMPLE
    if args.set_type or args.kind not in (*FRAME_KINDS, *DEMAND_KINDS, CHRONOLOGY):
        return None, {"status": "refused", "code": "example_only"}, ""
    if args.kind in DEMAND_KINDS:
        return (*demand_made(blob, args.layout, identity), "prototypes")
    if args.kind == CHRONOLOGY:
        return (*chronology_made(blob, identity), "styles")
    return (*made_for(args.kind, blob, identity, blocks, args.allow_partial), "styles")


def cmd(args: argparse.Namespace) -> int:
    inputs = args.inputs or os.environ.get(INPUTS_ENV) or None
    with contextlib.redirect_stdout(sys.stderr):
        blocks = accept_mod.attorney_blocks(inputs)
        identity = accept_mod.identity(inputs)
        blob = Path(args.docx).read_bytes()
        made, answer, contract = _made(args, blob, identity, blocks)
        if made is not None:
            write(
                Path(args.out),
                made,
                args.kind,
                args.source_file_id,
                args.source_version,
                args.attorney,
                contract,
                getattr(args, "source_matter_id", None),  # a Namespace built by hand has none
            )
            answer["wrote"] = str(Path(args.out))
    print(json.dumps(answer, indent=2, sort_keys=True))
    return 0 if made is not None else 1


def kind_arg(kind: str) -> str:
    """``--kind``: a registry kind or a demand's variant, or a well-formed kind no list names (an example's only:
    :func:`example_made` refuses nothing else for it, and every other contract refuses it, ``example_only``)."""
    if kind in (*EXAMPLE_KINDS, *DEMAND_KINDS) or open_example_kind(kind):
        return kind
    raise argparse.ArgumentTypeError(f"{kind!r} is not a kind")


def add_parser(sub: Any) -> None:
    p = sub.add_parser(
        "library-stock", help="make a firm's discovery, demand or chronology library file from its own papers"
    )
    p.add_argument("--kind", required=True, type=kind_arg, help="a registry kind, or a kind the firm's papers name")
    p.add_argument("--example", action="store_true", help="stock the paper whole, as a wording and voice example")
    p.add_argument("--set-type", default=None, help="an example's kind of discovery set (requests_for_admission)")
    p.add_argument(
        "--layout", default="house", choices=("house", "numbered", "crabtree"), help="a demand's writer layout"
    )
    p.add_argument("--docx", required=True, help="the firm's filed paper, a .docx from the matter's file")
    p.add_argument("--source-file-id", required=True, help="the paper's file id in the case system")
    p.add_argument("--source-matter-id", default=None, help="the matter the paper sits on in the case system")
    p.add_argument("--source-version", default="filed")
    p.add_argument("--attorney", default=None, help="an attorney key for that attorney's own slot; none for the firm")
    p.add_argument("--out", required=True, help="the directory to write the made file into")
    p.add_argument(
        "--inputs", default=None, help="the drafting firm-inputs dir (default: the drafting lane's inputs env var)"
    )
    p.add_argument("--allow-partial", action="store_true", help="stock even when one block kept a case fact")
    p.set_defaults(fn=cmd)


__all__ = [
    "CHRONOLOGY",
    "DEMAND_KINDS",
    "EXAMPLE",
    "EXAMPLE_KINDS",
    "OPEN_EXAMPLE_KIND",
    "example_kind",
    "open_example_kind",
    "FRAME_KINDS",
    "MADE",
    "SIDECAR",
    "Example",
    "add_parser",
    "chronology_made",
    "cmd",
    "demand_made",
    "example_made",
    "made_for",
    "write",
]
