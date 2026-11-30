"""A propounded revision written by the paper writer (``paper/ops.py``,
``paper/write.py``), behind ``logic_in_code.paper_revise``.

The model is asked exactly as the markdown path asks it (``propounded_set.ask_unit``,
the same prompts, so a recording made for one answers the other); its values
become paper ops, made in the filed set's own blocks and held to the set's own
layout (the firm's profile fills only what the set shows nothing of). Code
decides every number, as on the markdown path.

What it cannot make holds the job, never files a guess: a set the paper
reader cannot read, or whose items it reads differently from the markdown
reader, an op ``paper/ops`` refuses (``revise_set_unsupported``), and a set
whose renumbering would move another file's citations (``revise_scope_unclear``;
the markdown path rewrites those, this one does not yet). A write whose proof
fails is ``revise_layout_lost``.

``shadow`` is what the observe path records beside each set it revises
(``paper-shadow.json``): what the paper writer would have done with the same
changes. It never raises into the job.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Union

from .. import set_items
from ..paper import blocks as blocks_mod, ops as paper_ops, write as paper_write
from ..paper.model import Paper, Unread
from ..paper.profile import StyleProfile
from . import propounded_set as ps
from .propounded import Held, Op, Oracle, Refused, Unit

#: The seat switch, and the job's frozen mode in ``data/state.json``.
SWITCH = "paper_revise"
ENFORCE, OBSERVE = "enforce", "observe"
#: Where each set folder keeps the paper ops (enforce) and the shadow record (observe).
OPS_FILE = "paper-ops.json"
SHADOW_FILE = "paper-shadow.json"
#: The ``paper/ops`` refusals a revision holds on: the paper writer cannot vouch
#: for the change, so SMD makes it. Any other refusal holds the same way.
HELD_CODES = frozenset(
    {"layout_unread", "revise_unread", "revise_style", "revise_define", "revise_declaration", "revise_scope_unclear"}
)
#: The firm's profile: one for every set, or one per set type (``paper_profiles``).
Profiles = Union[StyleProfile, Mapping[str, StyleProfile], None]


def current_mode(log: Callable[[str], None]) -> str:
    """The switch as the seat's config says now. Only an exact ``enforce`` is
    on; absent, ``observe`` or a config that cannot be read is the markdown
    writer, as before the switch existed."""
    from smokeball_connector import logic_in_code

    switch = logic_in_code.load_switch(SWITCH)
    if switch.error:
        log(f"[{SWITCH}] observing: {switch.error}")
        return OBSERVE
    return ENFORCE if switch.mode == ENFORCE else OBSERVE


def profile_for(profile: Profiles, set_type: str) -> StyleProfile | None:
    if profile is None or isinstance(profile, StyleProfile):
        return profile
    return profile.get(set_type)


def refusal(name: str, code: str, why: str) -> Held | Refused:
    """A paper refusal as the job's: a write proof that fails is a failure
    (``revise_layout_lost``); every other refusal holds for SMD."""
    if code == "revise_layout_lost":
        return Refused("revise_layout_lost", f"{name}: the paper writer's file does not prove ({why})")
    return Held("revise_set_unsupported", f"{name}: the paper writer cannot make this change ({code}: {why}); "
                "nothing was filed")  # fmt: skip


def read(path: Path, name: str, profile: StyleProfile | None) -> Paper:
    got = paper_ops.read_filed(blocks_mod.read_docx(path), profile)
    if isinstance(got, Unread):
        raise refusal(name, "layout_unread", f"{got.region} {got.block_id}: {got.why}")
    return got


def _said(said: list[str], before: int, after: int) -> list[str]:
    """The declaration's and the notes' sentences ``paper/ops`` wrote: each op
    says its own step, so the declaration's is told once, from the filed count
    to the count now, and the notes' once (the one that moved, if one did)."""
    out = []
    if before != after and any(s.startswith("the declaration's") for s in said):
        out.append(f"The declaration's count of this set is now {after} (was {before}).")
    notes = [s for s in said if s.startswith("the notes for the attorney")]
    if notes:
        line = next((s for s in notes if "new numbering" in s), notes[-1])
        out.append(line[0].upper() + line[1:] + ".")
    return out


def _unit(path: Path, md: str, unit: Unit, mine: list[Op], oracle: Oracle, foreign: dict[int, list[str]],
          profile: StyleProfile | None) -> ps.Result:  # fmt: skip
    paper = read(path, unit.name, profile)
    if [it.number for it in paper.items] != [it.number for it in set_items.read(md, unit.set_type)]:
        raise refusal(unit.name, "layout_unread", "the paper reader and the set reader read different requests")
    res = ps.ask_unit(md, unit, mine, oracle, foreign)
    try:
        rev = paper_ops.run(paper, res.ops, profile)
    except paper_ops.Refused as exc:
        raise refusal(unit.name, exc.code, exc.why) from None
    ps.close(res, unit)
    res.lines += _said(rev.said, res.before, res.after)
    return res


def revise_all(
    units: list[Unit], mds: list[str], filed_paths: list[Path], ops: list[Op], scoped: list[list[int]],
    oracle: Oracle, profile: Profiles = None,
) -> dict[int, ps.Result]:  # fmt: skip
    """Every set in scope asked and its changes proven on the paper: each
    ``Result`` carries its paper ops (``Result.ops``) and the reply's lines.
    Raises ``Held`` or ``Refused``; nothing is written here (``render``)."""
    ops = ps.near_terms(ops, scoped, mds)
    out: dict[int, ps.Result] = {}
    for k in sorted({k for ks in scoped for k in ks}):
        mine = [o for o, ks in zip(ops, scoped) if k in ks]
        prof = profile_for(profile, units[k].set_type)
        out[k] = _unit(filed_paths[k], mds[k], units[k], mine, oracle, ps.foreign_refs(units, mds, k), prof)
    for op, ks in zip(ops, scoped):
        if op.op == "define" and ks and all(op.quote in out[k].unused for k in ks):
            raise Held(
                "revise_scope_unclear",
                f'"{op.quote}": no filed set uses "{op.term.upper()}", so code cannot confirm the term; '
                "nothing was filed",
            )
    for k, res in out.items():
        if res.moved:
            _no_citations_move(units, mds, out, k)
    return out


def _no_citations_move(units: list[Unit], mds: list[str], out: dict[int, ps.Result], k: int) -> None:
    """Holds when set ``k``'s new numbering would change another file's citations."""
    trial = {j: copy.copy(r) for j, r in out.items()}
    for r in trial.values():
        r.lines = list(r.lines)
    ps._rewrite_citations(units, mds, trial, k)
    moved = [units[j].name for j, r in trial.items() if j != k and (j not in out or r.md != out[j].md)]
    if moved:
        raise Held(
            "revise_scope_unclear",
            f"{units[k].name} is renumbered and {', '.join(moved)} cites its requests; the paper writer does not "
            "yet rewrite another file's citations, so nothing was filed",
        )


def load_profile(path: Path, set_type: str) -> StyleProfile:
    """The firm's style profile for ``set_type``; one that is missing or does
    not read holds the set as unsupported (never an unnamed crash)."""
    try:
        return StyleProfile.load(path)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Held(
            "revise_set_unsupported",
            f"the {set_type} style profile does not read ({exc.__class__.__name__}); nothing was filed",
        ) from None


def render(filed: Path, ops_json: list[dict[str, Any]], profile: StyleProfile | None, out: Path) -> dict[str, Any]:
    """The ops made in the filed file and saved to ``out``, proven: the
    ``render.json`` record (out, sha256, bytes, touched: the block edits)."""
    name = out.name
    paper = read(filed, name, profile)
    try:
        rev = paper_ops.run(paper, ops_json, profile)
    except paper_ops.Refused as exc:
        raise refusal(name, exc.code, exc.why) from None
    try:
        written = paper_write.write(paper, rev.edits, filed)
    except Exception as exc:  # noqa: BLE001 - any writer error is a named layout loss, never a crash
        raise refusal(name, "revise_layout_lost", f"{exc.__class__.__name__}: {exc}"[:300]) from None
    if written.problems:
        raise refusal(name, "revise_layout_lost", "; ".join(written.problems)[:300])
    written.save(out)
    return {
        "out": str(out),
        "sha256": hashlib.sha256(written.blob).hexdigest(),
        "bytes": len(written.blob),
        "touched": len(rev.edits),
    }


def proven(filed: Path, name: str, profile: StyleProfile | None) -> None:
    """The base proof on the paper: the filed set reads, and writing it back
    with no edit is the filed file (``write.write(paper, [], filed)``)."""
    paper = read(filed, name, profile)
    try:
        problems = paper_write.write(paper, [], filed).problems
    except Exception as exc:  # noqa: BLE001 - any writer error fails the base proof by name, never a crash
        problems = [f"{exc.__class__.__name__}: {exc}"]
    if problems:
        raise Refused(
            "revise_base_unproven",
            f"{name} does not write back as filed on the paper ({'; '.join(problems)[:300]}); nothing was edited "
            "or filed",
        )


def shadow(filed: Path, ops_json: list[dict[str, Any]], profile: StyleProfile | None) -> dict[str, Any]:
    """What the paper writer would have done with the markdown path's changes:
    read or not, the refusal's code, the block edits, the write proof's
    problems. Never raises."""
    rec: dict[str, Any] = {"read": "ok", "refused": None, "edits": 0, "problems": [], "ops": len(ops_json)}
    try:
        got = paper_ops.read_filed(blocks_mod.read_docx(filed), profile)
        if isinstance(got, Unread):
            rec["read"] = f"unread: {got.region} {got.block_id}: {got.why}"[:300]
            return rec
        rev = paper_ops.run(got, ops_json, profile)
        rec["edits"] = len(rev.edits)
        rec["problems"] = paper_write.write(got, rev.edits, filed).problems[:20]
    except paper_ops.Refused as exc:
        rec["refused"] = exc.code
    except Exception as exc:  # noqa: BLE001 - a shadow record never fails the job it watches
        rec["refused"] = f"error: {exc.__class__.__name__}"
    return rec


__all__ = [
    "ENFORCE",
    "HELD_CODES",
    "OBSERVE",
    "OPS_FILE",
    "SHADOW_FILE",
    "SWITCH",
    "current_mode",
    "profile_for",
    "proven",
    "refusal",
    "render",
    "revise_all",
    "shadow",
]
