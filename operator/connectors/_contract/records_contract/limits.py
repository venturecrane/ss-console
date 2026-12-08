"""What one records request may carry and cut (ADR 0102): one home for the limits.

Lifted from the Smokeball connector's ``matter_files`` (which imports them from here), so the connector's
stager, the records lane and the work runner's ``matter_records`` kind hold one set of numbers. The
per-reply numbers are :mod:`records_contract.batches`'; the per-request ones follow from them.
"""

from __future__ import annotations

from records_contract.batches import MAX_BYTES_PER_REPLY, MAX_FILES_PER_REPLY, MAX_REPLIES

#: Files one request may stage, and the bytes per file and in all. The fleet's
#: per-MESSAGE cap is 3 files and 25 MiB (Exchange Online's default message
#: limit is 35 MB, and base64 inflates a file by a third); the reply plugin
#: splits a larger set into up to three replies in the same thread.
MAX_FILES = MAX_FILES_PER_REPLY * MAX_REPLIES
MAX_FILE_BYTES = MAX_BYTES_PER_REPLY
MAX_TOTAL_BYTES = MAX_BYTES_PER_REPLY * MAX_REPLIES
#: The largest source the connector will fetch to cut pages from (a 2,310-page
#: discovery set ran 413 MB on the miss). Streamed to disk, never held in memory.
MAX_SOURCE_BYTES = 600 * 1024 * 1024
#: Pages one extract may carry. A record request names a few pages of a set.
MAX_EXTRACT_PAGES = 200

__all__ = ["MAX_EXTRACT_PAGES", "MAX_FILES", "MAX_FILE_BYTES", "MAX_SOURCE_BYTES", "MAX_TOTAL_BYTES"]
