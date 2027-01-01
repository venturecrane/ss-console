"""What one paper of a reply may be (ADR 0102): one home for the kinds and the limits the seat holds it to and
the workspace's agents are told. The numbers for a whole reply are :mod:`records_contract.batches`'.
"""

from __future__ import annotations

from records_contract.batches import MAX_BYTES_PER_REPLY

#: What a reply can attach: a PDF, and a saved email rendered to one.
SENDABLE = ("pdf", "msg")
#: The bytes of one attached file.
MAX_FILE_BYTES = MAX_BYTES_PER_REPLY
#: Pages one cut may carry. A request names a few pages of a set.
MAX_EXTRACT_PAGES = 200

__all__ = ["MAX_EXTRACT_PAGES", "MAX_FILE_BYTES", "SENDABLE"]
