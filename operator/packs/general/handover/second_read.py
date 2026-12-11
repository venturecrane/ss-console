"""The second agent's read, as code acts on it (the hand-over design, section 4).

A separate run reads the request, the delivered documents and what the work made, and returns
``check.json``: ``{"findings": [{"code", "file", "say"}]}``. Each finding is one code of the closed list
:data:`BLOCKING`, or ``advisory``. Code acts on the codes alone:

* any blocking code, and any word that is not on the list, blocks (one re-ask of the work with the
  findings, then could-not ``check_blocked``);
* an advisory finding goes into the note filed beside a document, and blocks nothing;
* a check that gave no readable verdict blocks (``check_unreadable``): never a pass by default;
* ``cannot_read``: the checker could not read an input (the request, a delivered or a made document). It is
  an error in what the checker was given, never a judgment of the work: it blocks, and the job ends
  ``inputs_unreadable`` without asking the work again. A missing input is never ``left_undone``
  (the workspace's $0 proof, 2026-12-10, read ``left_undone`` on 4 of 5 of the firm's own finished
  documents).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

BLOCKING = ("not_what_was_asked", "left_undone", "fact_not_in_file", "wrong_party_or_matter", "firm_rule_broken")
ADVISORY = "advisory"
#: A finding named by any other word: read as blocking, never dropped.
UNLISTED = "unlisted"
UNREADABLE = "check_unreadable"
#: The checker could not read one of its inputs: an error, never a judgment of the work.
CANNOT_READ = "cannot_read"
SAY_MAX = 600


@dataclass(frozen=True)
class Verdict:
    blocking: tuple[dict[str, str], ...]
    advisory: tuple[dict[str, str], ...]

    @property
    def blocks(self) -> bool:
        return bool(self.blocking)

    @property
    def cannot_read(self) -> bool:
        """The checker could not read an input it was given: an error, never a judgment of the work."""
        return any(f["code"] == CANNOT_READ for f in self.blocking)

    @property
    def judged(self) -> bool:
        """The check gave a verdict on the work: a readable check.json that read every input."""
        return not any(f["code"] in (CANNOT_READ, UNREADABLE) for f in self.blocking)


def _finding(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {"code": UNLISTED, "file": "", "say": ""}
    code = raw.get("code")
    code = code if code in BLOCKING or code in (ADVISORY, CANNOT_READ) else UNLISTED
    say = " ".join(str(raw.get("say") or "").split())[:SAY_MAX]
    return {"code": str(code), "file": str(raw.get("file") or ""), "say": say}


def read(check: Any) -> Verdict:
    """The verdict code acts on, from the checker's ``check.json`` (None when it left none)."""
    raw = check.get("findings") if isinstance(check, dict) else None
    if not isinstance(raw, list):
        return Verdict(({"code": UNREADABLE, "file": "", "say": ""},), ())
    found = [_finding(f) for f in raw]
    return Verdict(tuple(f for f in found if f["code"] != ADVISORY), tuple(f for f in found if f["code"] == ADVISORY))


__all__ = ["ADVISORY", "BLOCKING", "CANNOT_READ", "UNLISTED", "UNREADABLE", "Verdict", "read"]
