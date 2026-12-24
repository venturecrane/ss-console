"""The matter's own files on a reply: handed to the broker's spool, under every rule a files reply of the Operator's
is under (ADR 0102, ``shared.matter_file_reply``). The broker then holds them to its own (msgraph_reply_files.py: who
may have them, the bytes, the draft read back). Whatever a rule stops is ``FILES_REFUSED``, and nothing went.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from control.ports import FILES_REFUSED, PortFailed, SentFile

PDF = "application/pdf"
#: What the broker lets a file be called: the rest of a name is made plain, never the file refused for it.
_PLAIN = re.compile(r"[^\w .()-]+")
NAME_MAX = 120


def plain(name: str) -> str:
    stem = " ".join(_PLAIN.sub(" ", re.sub(r"\.pdf$", "", name, flags=re.I)).split())
    return f"{stem[:NAME_MAX] or 'document'}.pdf"


def spooled(files: Sequence[SentFile], put: Callable[[dict[str, Any]], dict[str, Any]]) -> list[dict[str, str]]:
    """What the broker's reply is to name for ``files``; ``put`` gives the broker one chunk."""
    from shared import matter_file_reply as staff

    if len(files) > staff.MAX_FILES_PER_REPLY or sum(f.path.stat().st_size for f in files) > staff.MAX_BYTES_PER_REPLY:
        raise PortFailed(FILES_REFUSED)
    if _waits_for_smd():
        raise PortFailed(FILES_REFUSED)
    try:
        ready = [(plain(f.name), f.path.read_bytes(), f.sha256) for f in files]
        for _name, data, _sha in ready:
            staff.check_record_pdf(data)

        def send(said: dict[str, Any], timeout: float) -> dict[str, Any]:  # as push_to_broker calls it
            return put(said["payload"])

        return [
            {"name": name, "content_type": PDF, "handle": staff.push_to_broker(data, sha, send), "sha256": sha}
            for name, data, sha in ready
        ]
    except staff.FileRefused:
        raise PortFailed(FILES_REFUSED) from None


def _waits_for_smd() -> bool:
    """Whether this seat holds a files reply until SMD has looked at it: then none goes without that look."""
    from shared import matter_file_reply, matter_file_review
    from shared.customer_config import CustomerConfig
    from shared.logic_in_code import live_path

    authored = CustomerConfig.from_volume(live_path()).raw
    return matter_file_reply.review_by_smd(authored, matter_file_review.released_count())


__all__ = ["plain", "spooled"]
