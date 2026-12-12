"""A revision patches the filed document and never redrafts it, on the prepared set like every other run
(2026-12-11 drafting cost build). Each value is invented; no model is called."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.documents import models
from packs.law_ca.documents.revise import units
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_flow import DOC, SHORT, Ctx, _all_met, _change, _filed, _same_except, _through
from workrunner.api import Done


class MatterCtx(Ctx):
    """The revision's stand-in Ctx with a matter of two files whose text the Doorway serves."""

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.texts = {"Clinic Note.pdf": ["Seen by Dr. Ines Rowe for a sprain."], "Old Letter.pdf": ["Unrelated."]}
        for name in self.texts:
            (self.tmp / "matter" / name).write_bytes(b"%PDF invented")
        self.models: dict[str, Any] = {}
        self.levers: dict[str, str] | None = None  # the firm's switches as laid out; None: no file (defaults)

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "levers" and self.levers is not None:
            (self.tmp / "levers.json").write_text(json.dumps(self.levers))
            return {"path": str(self.tmp / "levers.json")}
        if target == "file_text":
            self.reads.append(target)
            return {"text": "\f".join(self.texts[str(query["file"])])}
        return super().read(target, query)

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **kw: Any) -> dict[str, Any]:
        self.models[call_key] = kw.get("model")
        return super().work(call_key, brief, reads=reads, timeout_s=timeout_s)


def _names(reads: list[Any]) -> set[str]:
    return {str(r.get("name") or r.get("as")) for r in reads}


def test_a_revision_patches_only_the_changed_part_and_reads_the_prepared_set(tmp_path: Path) -> None:
    ask = "Please shorten the objections to 2."
    quote = "shorten the objections to 2"
    change = _change(quote, "item:2", "objections", "shorten", SHORT, cites=["Clinic Note.pdf"])
    runs = {"propose": {"changes": [change]}, "check": _all_met}
    before = rs.responses()
    ctx = MatterCtx(tmp_path, ask, runs, {DOC: before})
    ctx.levers = {"check_scope": "cited"}  # a firm that opted into the narrowed check
    got = _through(ctx)
    assert isinstance(got, Done), got
    _same_except(before, _filed(ctx, DOC), {"item:2"})  # the filed document patched, nothing else moved
    assert units.read(_filed(ctx, DOC)).unit("item:2").parts["objections"] == SHORT
    assert ctx.calls == ["propose", "check"]  # no redraft exists on this path
    propose, check = ctx.work_reads["propose"], ctx.work_reads["check"]
    assert "matter" not in _names(propose) | _names(check)  # the raw folder is laid out for no run
    assert {"text/Clinic Note.pdf.txt", "text/Old Letter.pdf.txt", "index.json"} <= _names(propose)
    assert _names(check) & {n for n in _names(propose) if n.startswith("text/")} == {"text/Clinic Note.pdf.txt"}
    assert ctx.models == {k: models.of(k) for k in ("propose", "check")}


def _checked_texts(tmp: Path, levers: dict[str, str] | None) -> set[str]:
    ask = "Please shorten the objections to 2."
    change = _change("shorten the objections to 2", "item:2", "objections", "shorten", SHORT, cites=["Clinic Note.pdf"])
    ctx = MatterCtx(tmp, ask, {"propose": {"changes": [change]}, "check": _all_met}, {DOC: rs.responses()})
    ctx.levers = levers
    assert isinstance(_through(ctx), Done)
    return {n for n in _names(ctx.work_reads["check"]) if n.startswith("text/")}


def test_each_check_scope_value_on_a_revisions_check(tmp_path: Path) -> None:
    """The firm's switch (documents/levers.py): cited, the check reads the files the changes cite; full, every
    file of the prepared set; absent or unknown, full (the default)."""
    cited = {"text/Clinic Note.pdf.txt"}
    every = {"text/Clinic Note.pdf.txt", "text/Old Letter.pdf.txt"}
    for n, (levers, want) in enumerate(
        [
            ({"check_scope": "cited"}, cited),
            ({"check_scope": "full"}, every),
            (None, every),
            ({"check_scope": "x"}, every),
        ]
    ):
        here = tmp_path / str(n)
        here.mkdir()
        assert _checked_texts(here, levers) == want, levers
