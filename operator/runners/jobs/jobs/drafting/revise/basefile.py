"""The filed Word file as a revision's base: reading it as markdown and
writing it back in place (``inplace.py``), and the proof that the round trip
touches nothing. One home for both callers: the revise lane's ``revise-base``
stage (``run.py``) and the finisher's inputs (``finisher/finish.py``), which
proves the file it hands out before its hand-back pins it as the lane's base."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import inplace, prior as prior_mod


def edit_filed(filed: Path, md: str, rules: Any, layout: dict[str, Any], out: Path) -> tuple[inplace.Edit, list[str]]:
    """``md`` and ``layout`` made in the filed file, saved to ``out``: (the
    edit, where the result differs from the filed XML beyond it)."""
    ed = inplace.open_filed(filed)
    before = inplace.snapshot(ed)
    inplace.edit_content(ed, md, rules)
    inplace.edit_layout(ed, layout)
    blob = inplace.save(ed, out)
    return ed, inplace.prove(ed, before, filed.read_bytes(), blob, md)


def base_unproven(filed: Path, rules: Any, out: Path) -> tuple[str, list[str]]:
    """(the filed file read as markdown, why it does not read back element for
    element; [] when it does). The base is the filed file read as markdown,
    and only that: the revision is made IN this file, block for element, so
    the proof is that reading it and writing it back unchanged touches
    nothing. The lane runs it at ``revise-base``; the finisher at its inputs,
    before it hands the file out (its hand-back pins this file as the base)."""
    md = prior_mod.docx_to_md(filed)
    ed, diffs = edit_filed(filed, md, rules, {}, out)
    return md, diffs or ([f"{len(ed.touched)} element(s) moved on a round trip"] if ed.touched or ed.removed else [])


__all__ = ["base_unproven", "edit_filed"]
