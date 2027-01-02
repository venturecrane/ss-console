"""The JSON value a model's reply carries."""

from __future__ import annotations

import json
import re
from typing import Any


def parse_json(text: str) -> Any:
    """The JSON value a reply carries (a ```json fence allowed), or None."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except ValueError:
        pass
    for open_, close in (("[", "]"), ("{", "}")):
        a, b = t.find(open_), t.rfind(close)
        if 0 <= a < b:
            try:
                return json.loads(t[a : b + 1])
            except ValueError:
                continue
    return None
