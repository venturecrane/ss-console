"""A page whose text layer does not account for its ink (``also_image``, chron_records) is read from its image
too, and its layer is never taken away. Every name, date and text is invented.

WHY (2026-12-21): a delivered chronology left pages unread whose layer was one header line over a scanned body.
The first fix read such a page from its image alone, which threw away a good typed page's exact text when only a
dark band or a logo kept it under the ink line. FALSIFIER: drop the image read of an ``also_image`` page and the
header-over-scan body never reaches the readers; drop the layer and the typed page loses its exact text.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import visit_steps as VS
from packs.law_ca.tests import chron_support as cs, direct_support as ds, visit_support as vs
from document_deliverables.runs.api import Done

HEADER = "DESERT BLOOM PHYSICAL THERAPY   Patient: Robin Example"
PICTURE_KEY = f"{vs.PICTURE[0]}#{vs.PICTURE[1]}"
TYPED_KEY = f"{vs.ED}#1"


def _mark(ctx: vs.Ctx, edit: dict[tuple[str, int], dict[str, Any]]) -> None:
    manifest_path = ctx.records / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for f in manifest["files"]:
        for p in f["pages"]:
            p.update(edit.get((f["file"], p["page"]), {}))
    manifest_path.write_text(json.dumps(manifest))


def _labels_text(ctx: ds.DirectCtx) -> str:
    return "\n".join(v["pages.txt"].decode() for k, v in ctx.given.items() if k.startswith("labels:"))


def test_a_header_over_a_scan_gets_its_body_from_the_image(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path)
    (ctx.records / "header.txt").write_text(HEADER)
    _mark(ctx, {vs.PICTURE: {"has_text_layer": True, "text": "header.txt", "also_image": True}})
    step, outcome = cs.run(ctx, until="labels")
    assert isinstance(outcome, Done), (step, outcome)
    labels = ctx.results["labels"]
    assert labels["transcribed"] == 1 and PICTURE_KEY not in labels["text_pages"]
    given = _labels_text(ctx)
    assert HEADER in given and "Cervical range of motion improved by 10 degrees." in given


def test_a_typed_page_under_a_dark_band_keeps_its_exact_text_and_is_read_from_its_image_too(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path)
    _mark(ctx, {(vs.ED, 1): {"also_image": True}})
    step, outcome = cs.run(ctx, until="labels")
    assert isinstance(outcome, Done), (step, outcome)
    labels = ctx.results["labels"]
    assert labels["transcribed"] == 2  # the picture page, and the typed page's image
    assert [k for k, _q, _b in ctx.model_calls if k.startswith("transcribe:")] == ["transcribe:0"]
    given = _labels_text(ctx)
    layer = vs.TEXTS[(vs.ED, 1)]
    assert layer.split("\n")[0] in given and VS.FROM_IMAGE in given
    assert given.index("BP 142/90. Pulse 88.") < given.index(VS.FROM_IMAGE)  # the layer first, exactly


def test_the_whole_chronology_files_with_a_page_read_both_ways(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    fresh, both = ds.DirectCtx(tmp_path / "a"), ds.DirectCtx(tmp_path / "b")
    _mark(both, {(vs.ED, 2): {"also_image": True}})
    for ctx in (fresh, both):
        step, outcome = cs.run(ctx)
        assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert [r[0] for r in vs.rows_filed(both)] == [r[0] for r in vs.rows_filed(fresh)]


def test_a_failed_image_read_never_takes_the_layer_away() -> None:
    assert VS.with_image("Typed words 03/04/2025", VS.FAILED_PAGE) == "Typed words 03/04/2025"
    assert VS.with_image(None, "read from the picture") == "read from the picture"
    both = VS.with_image("Typed words", "Seen words")
    assert both == f"Typed words\n{VS.FROM_IMAGE}\nSeen words"
    assert VS.with_image("Typed words", both) == both  # a reading the store kept with its layer is used as it is


def test_a_page_whose_image_could_not_be_read_is_named_as_read_by_its_layer_alone(tmp_path: Path) -> None:
    """FALSIFIER: a header over a scan files as read, and nobody is told its body never was."""
    ctx = vs.Ctx(tmp_path)
    (ctx.records / "header.txt").write_text(HEADER)
    _mark(ctx, {vs.PICTURE: {"has_text_layer": True, "text": "header.txt", "also_image": True}})
    ctx.over["transcribe:0"] = {}
    vs.measure_passes(ctx)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["labels"]["failed_pages"] == [] and ctx.results["labels"]["image_unread"] == [PICTURE_KEY]
    named = {"file": vs.PICTURE[0], "page": vs.PICTURE[1], "code": "image_unread"}
    assert named in VS.left_out(_Results(ctx.results))


class _Results:
    def __init__(self, results: dict[str, Any]) -> None:
        self.result_of = results.__getitem__
