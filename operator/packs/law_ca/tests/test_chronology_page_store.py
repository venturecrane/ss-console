"""A scanned page the workspace's page store already holds is read from it, never transcribed again; the job's own
result says which pages came from it, so they are not written back. Every name, date and text is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.tests import chron_support as cs, direct_support as ds, visit_support as vs
from document_deliverables.runs.api import Done


class StoreCtx(ds.DirectCtx):
    """The made-up matter on a workspace whose page store holds the picture page's text."""

    def __init__(self, tmp: Path, held: dict[str, str], **over: Any) -> None:
        super().__init__(tmp, **over)
        self.held = held

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "stored_pages":
            self.reads.append((target, query))
            keys = {f"{f}#{p}" for f, p in query["pages"]}
            return {"pages": {k: v for k, v in self.held.items() if k in keys}}
        return super().read(target, query)


PICTURE_KEY = f"{vs.PICTURE[0]}#{vs.PICTURE[1]}"


def test_a_stored_page_is_not_transcribed_again_and_the_chronology_is_the_same(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    fresh, stored = ds.DirectCtx(tmp_path / "a"), StoreCtx(tmp_path / "b", {PICTURE_KEY: vs.PICTURE_TEXT})
    for ctx in (fresh, stored):
        step, outcome = cs.run(ctx)
        assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert [k for k, _q, _b in fresh.model_calls if k.startswith("transcribe:")] == ["transcribe:0"]
    assert not [k for k, _q, _b in stored.model_calls if k.startswith("transcribe:")], "read from the store"
    assert stored.results["labels"]["from_store"] == [PICTURE_KEY] and stored.results["labels"]["transcribed"] == 0
    assert vs.rows_filed(stored) == vs.rows_filed(fresh)


def test_a_runner_with_no_page_store_transcribes_every_picture_as_before(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path)  # its runner answers no ``stored_pages`` read
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done)
    assert ctx.results["labels"]["from_store"] == [] and ctx.results["labels"]["transcribed"] == 1
