"""What no reply may be, whoever wrote it. The control's one home for it."""

from __future__ import annotations

import re

from control.coordinator.machine import Refused

#: A whole social security number.
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")


def check_text(text: str) -> None:
    if not text.strip():
        raise Refused("empty_reply")
    if SSN.search(text):
        raise Refused("reply_has_ssn")
