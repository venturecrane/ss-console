"""The $0 rehearsal of one path, step 2, over past change requests in the
client's workspace: for each, what the job's own proof (``carry.prove``) does
with the filed file and SMD's hand-finished answer key, by part and by the
job's real reason code, never a word of either.

    python -m jobs.drafting.revise.onepath_rehearse <cases dir>

Each case is a folder holding ``base.docx`` (the file as filed before the
change) and ``key.docx`` (the version SMD filed by hand). The key's words are
made in the filed file exactly as a job makes a change: every response the key
changed allowed, each held to ``replace`` (the rehearsal does not know the
asks). Per case it prints the case's position (never its folder name), the
ending, and the responses the key changed:

* ``carry``: the key's change is made in the filed file and every other part
  proven as filed: the step can make it;
* a hold reason (``held_for_smd``'s ``region_change``, ``unread``, ...);
* a refusal code (``revise_layout_lost``, ``format_check``, ...): the job
  would refuse it and SMD would finish it;
* ``unread`` when a file does not read back (``set_units.read_base``).

Then the counts of each. It reads files only: no model, no seat, nothing sent.
"""

from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path

from ..paper import carry, target as tg
from . import set_units as su


def case(d: Path) -> tuple[str, list[str]]:
    """(the ending, the responses the key changed) for one case folder."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        try:
            base_md, base = su.read_base(d / "base.docx", work)
            key_md, _key = su.read_base(d / "key.docx", work)
        except (su.BaseUnproven, tg.ResponsesUnread):
            return "unread", []
        filed = carry.read_filed(d / "base.docx")
        numbers, _outside = carry.changed(base_md, key_md, base.set_type, False)
        try:  # the index and the notes are parts a change writes again (``index_fix``, ``carry.notes_edits``)
            rec = carry.prove(
                base_md, d / "base.docx", key_md, work / "out.docx", set(base.by_number()),
                index_ok=True, cls="", fmt=None, set_type=base.set_type, revised=filed.revised, notes_ok=True,
            )  # fmt: skip
        except su.Refused as exc:
            return exc.code, numbers
        except tg.Held as exc:
            return exc.reason, numbers
        except ValueError:  # the key no longer reads as the same numbered responses
            return "revise_layout_lost", numbers
        return ("carry" if rec["out"] else "unchanged"), list(rec["changed"])


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_dir():
        print("usage: python -m jobs.drafting.revise.onepath_rehearse <cases dir>")
        return 2
    cases = sorted(d for d in Path(argv[0]).iterdir() if (d / "base.docx").is_file() and (d / "key.docx").is_file())
    tally: Counter[str] = Counter()
    passed = 0
    for i, d in enumerate(cases, 1):
        ending, parts = case(d)
        moved = regions(d)
        held = [r for r in moved if r not in WRITTEN_AGAIN]
        passed += not held
        tally[ending] += 1
        print(
            f"case {i}: {ending}; responses changed: {', '.join(parts) or 'none'}; "
            f"other parts changed: {', '.join(moved) or 'none'}; region check: {'held' if held else 'passes'}"
        )
    print(f"{len(cases)} case(s): " + ", ".join(f"{k} {n}" for k, n in sorted(tally.items())))
    print(f"region check: {passed} of {len(cases)} pass (the index and the notes written again, every other part held)")
    return 0


#: The parts outside the responses a change writes again.
WRITTEN_AGAIN = ("index", "notes")


def regions(d: Path) -> list[str]:
    """The parts outside the responses the key changed, by the paper reader's
    fingerprints; ``unread`` when either file does not read as a paper."""
    from ..paper import fingerprint

    a, b = fingerprint.of_file(d / "base.docx"), fingerprint.of_file(d / "key.docx")
    if a is None or b is None:
        return ["unread"]
    return sorted(k for k in set(a) | set(b) if not k[:1].isdigit() and a.get(k) != b.get(k))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
