"""What a kept file is, shared by the step's side (``Ctx.keep``, ``Ctx.kept``) and the runner's side.

A reference is plain JSON, so it can ride in a step's result, a tool result
or a model request, and the bytes never do (D26).
"""

from __future__ import annotations

from typing import TypedDict

# Large enough for a page image or a whole short document; small enough that one keep, held as
# bytes and as base64 at once and sent down a pipe, cannot hurt a small machine.
MAX_KEPT_BYTES = 16 * 1024 * 1024


class KeptRef(TypedDict):
    name: str
    sha256: str  # hex, of the bytes
    size: int
