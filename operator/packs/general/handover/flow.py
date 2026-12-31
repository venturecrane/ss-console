"""What a hand-over's request holds and the one shared check a hand-over's documents pass before filing.

The general kind (``kinds/as_asked``) is carried by ``document_deliverables/support/handover_job.py`` on the firm's ops
workspace; this module keeps the parts it and the lead's check (``document_deliverables/support/result_check.py``) share.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from packs.general.handover import checks as checks_mod
from records_contract import filing_check

#: What the request read holds (document_deliverables/support/handover_job.py writes them): the email, its thread, the hold.
REQUEST_FILES = ("request.txt", "thread.txt", "hold.txt")


def examples_in(folder: Path | None) -> list[bytes]:
    """The firm's examples as every reader takes them (format_check.references: each marked the attorney's own or
    not), so a tie in them is settled here as the drafting job settles it (format_tie.py)."""
    from packs.law_ca.documents import format_check

    if folder is None or not folder.is_dir():
        return []
    return format_check.references(folder)


def checks_for(pack: str, examples: Path | None | Sequence[Path], library_class: str) -> filing_check.Checks:
    """The shared check's parts for a hand-over: its pack, the firm's examples folder (or folders, for a kind the
    library holds in more than one slot), and the document's kind as the caller names it, passed as it is. The one
    definition the hand-over and the lead's check (document_deliverables/support/result_check.py) run."""
    folders = list(examples) if isinstance(examples, Sequence) else [examples]
    return checks_mod.pack_checks(pack, [e for f in folders for e in examples_in(f)], kind=library_class)
