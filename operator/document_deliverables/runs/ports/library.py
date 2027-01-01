"""The client's own Document Library.

"Could not look" raises LibraryUnavailable; it is never returned as an empty
list, because an empty library makes the task ask the client for an example and
a library that could not be read must not.
"""

from __future__ import annotations

from typing import Any, Protocol


class LibraryPort(Protocol):
    def examples(self, document_kind: str) -> list[dict[str, Any]]:
        """``[{"id", "fingerprint"}]`` for every example of this kind of document."""
        ...

    def read(self, doc_id: str) -> dict[str, Any]:
        """``{"id", "text", "fingerprint"}``."""
        ...
