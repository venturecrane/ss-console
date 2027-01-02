"""When the court's own paper settles a matter-record field beyond doubt.

The rules a caption correction must pass before anything is written to the
firm's record. They are deliberately narrow: a firm-wide survey of 290 litigated
files (2026-10-08) found most differences between a caption and the record are
NOT errors in the record (a middle initial the pleading adds, a nickname, a
company suffix, a second case number for a consolidated action, a claim number
typed where the case number goes), so everything outside these rules is only
reported to the attorney, never written.

* A party name is a MISSPELLING when both spellings have the same number of
  words, at most two words differ, and each differing pair is at least three
  letters long, within two edits, and neither is a prefix of the other ("Corin"
  and "Corine" are two names). Capitals and punctuation never count.
* A case number may be FILLED when the record has none and the court's value
  has a California superior court format, and CORRECTED when the record's is
  the court's with zeros dropped. Any other difference is a different number.
"""

from __future__ import annotations

import re


def tokens(name: str) -> list[str]:
    """Lower-case alphanumeric words; "&" reads as "and"."""
    return re.findall(r"[a-z0-9]+", str(name).lower().replace("&", " and "))
