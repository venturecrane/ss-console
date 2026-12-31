"""The texts a release words anew, for ``test_host_cross_version.py``: each listed whole, old and new.

A restart onto the other version writes the same log line, wake or page in that version's words. Both runs are read with
each listed old text as its new one, so only a text that is exactly a listed one is excused: a word more or less, another
number or another task in it is still a difference. An entry the merge-base tree already carried excuses nothing."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

WORDING = "host_cross_version_wording.json"
#: The words a listed pair may differ in: an entry that changes anything else is refused.
WORDS = ("job: task", "lane: kind of work")


def load(path: Path) -> dict[str, str]:
    """``{old text: new text}``, or none where that tree lists none."""
    if not path.is_file():
        return {}
    pairs = json.loads(path.read_text(encoding="utf-8"))["texts"]
    texts = {pair["was"]: pair["now"] for pair in pairs}
    assert len(texts) == len(pairs), f"{path}: a text is listed twice"
    return texts


def only_words(was: str, now: str) -> bool:
    """The two texts are one text, once each old word is said the new way. A page is cut at a set length, so of two
    texts that long the one with the longer words ends sooner."""
    cut = len(was) == len(now)
    for old, new in (pair.split(": ") for pair in WORDS):
        was, now = (re.sub(rf"\b{old}\b", new, text) for text in (was, now))
    return was == now or (cut and was.startswith(now))


def real_ids(steps: Any) -> Any:
    """What a run recorded, its numbered ids put back in their real form."""
    return json.loads(re.sub(r"<ULID(\d+)>", lambda m: m[1].zfill(26), json.dumps(steps)))


def reworded(x: Any, texts: dict[str, str]) -> Any:
    """What a run recorded, each listed old text said the new way."""
    if isinstance(x, dict):
        return {k: reworded(v, texts) for k, v in x.items()}
    if isinstance(x, list):
        return [reworded(v, texts) for v in x]
    return texts.get(x, x) if isinstance(x, str) else x
