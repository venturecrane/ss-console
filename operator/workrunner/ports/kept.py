"""What a kept file is, shared by the step's side (``Ctx.keep``, ``Ctx.kept``) and the runner's side.

A reference is plain JSON, so it can ride in a step's result, a tool result
or a model request, and the bytes never do (D26).
"""

from __future__ import annotations

from typing import TypedDict

# A file a whole work run left in its out folder never crosses the pipe: the runner copies it from
# disk in pieces. An exhibit of a matter's own pages ran 20 to 21.5 MB on three real matters
# (2026-12-06).
MAX_WORK_FILE_BYTES = 256 * 1024 * 1024
# What a step's own code may keep or read back: the same ceiling as a work run's file, since a code
# step that assembles exhibits makes files as large as an agent run does (six of one saved matter's
# were over the old 16 MiB, 2026-12-07).
MAX_KEPT_BYTES = MAX_WORK_FILE_BYTES
# The most bytes one pipe message carries. A larger keep or read crosses the pipe in pieces of this
# size, so the runner never holds more than one piece of a step's file in memory.
PIECE_BYTES = 4 * 1024 * 1024


class KeptRef(TypedDict):
    name: str
    sha256: str  # hex, of the bytes
    size: int
