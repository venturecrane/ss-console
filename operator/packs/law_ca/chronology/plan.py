"""The batch plan: the pages to read cut into batches one agent run each can finish under its own ceiling.

About 150 text pages or 40 image pages a batch: a text page counts 4 units and an image page 15, and a batch
holds 600. Pages go in file order, so a document's neighbouring pages are usually read together (whose.py
does not need it: it reads every batch's answers at once).

Each batch's input is kept by the ``pages`` step, once: ``batch.json`` with every text page's words and the
name of every image page's picture, and the pictures themselves. The read run's request is those
references and the brief of the version the plan recorded, so a settled batch is the same request on every
tick after, whatever a release changes in the briefs (named risk 2).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology.pages import Page, picture, text

TEXT_UNITS = 4
IMAGE_UNITS = 15
BATCH_UNITS = 600


def batches(pages: list[Page]) -> list[list[Page]]:
    """The pages in batches of at most BATCH_UNITS, in order; one page larger than that is a batch alone."""
    out: list[list[Page]] = []
    current: list[Page] = []
    used = 0
    for page in pages:
        cost = TEXT_UNITS if page.has_text else IMAGE_UNITS
        if current and used + cost > BATCH_UNITS:
            out.append(current)
            current, used = [], 0
        current.append(page)
        used += cost
    if current:
        out.append(current)
    return out


def image_name(n: int, suffix: str) -> str:
    """The name a batch's image is laid out under in the run's inputs: images/<n><its own extension>."""
    return f"images/{n:05d}{suffix}"


def keep_batch(ctx: Any, folder: Path, n: int, batch: list[Page]) -> dict[str, Any]:
    """Keep batch ``n``'s input; its references, for the read run."""
    listed: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    for i, page in enumerate(batch):
        entry: dict[str, Any] = {"file": page.file, "page": page.page}
        if page.has_text:
            entry["text"] = text(folder, page)
        else:
            data, suffix = picture(ctx, folder, page)
            name = image_name(i, suffix)
            images.append(dict(ctx.keep(name, data)))
            entry["image"] = name
        listed.append(entry)
    data = json.dumps({"batch": n, "pages": listed}, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ref = dict(ctx.keep("batch.json", data))
    return {"input": ref, "images": images, "pages": [{"file": p.file, "page": p.page} for p in batch]}
