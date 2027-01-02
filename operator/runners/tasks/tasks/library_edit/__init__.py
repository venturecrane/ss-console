"""A firm's own edit of its accepted library file: what a task's data folder holds about one.

``check.py`` reads a saved file against the accepted copy; ``handoff.py`` hands a
used save to the root writer, or pages SMD with a refused one's code.
"""

from __future__ import annotations

#: What the root daemon reads in a task's data folder: the acceptance (or the refusal's code), and its bytes.
EDIT_JSON = "library-edit.json"
EDIT_DOCX = "library-edit.docx"

__all__ = ["EDIT_DOCX", "EDIT_JSON"]
