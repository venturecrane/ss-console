"""What a kept file is, shared by the step's side (``Ctx.keep``, ``Ctx.kept``) and the runner's side.

A reference is plain JSON, so it can ride in a step's result, a tool result
or a model request, and the bytes never do (D26).
"""

from __future__ import annotations

from typing import TypedDict

# Large enough for a page image or a whole short document; small enough that one keep, held as
# bytes and as base64 at once and sent down a pipe, cannot hurt a small machine.
MAX_KEPT_BYTES = 16 * 1024 * 1024
# A file a whole work run left in its out folder never crosses the pipe: the runner copies it from
# disk in pieces. An exhibit of a matter's own pages ran 20 to 21.5 MB on three real matters
# (2026-12-06), so the pipe's ceiling is not this one.
MAX_WORK_FILE_BYTES = 256 * 1024 * 1024


class KeptRef(TypedDict):
    name: str
    sha256: str  # hex, of the bytes
    size: int
