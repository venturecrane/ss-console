"""The records lane's firm inputs: ``records-firm.yaml``.

Delivered from the firm's vault (``vaults/<slug>/records/``) into
``$JOBS_RECORDS_INPUTS_DIR`` by ``entrypoint-records.sh``, root-owned and
read-only to the job's uid. A schema miss DEFERS a job once, then fails it
``config_missing`` (the lane), the case file lane's shape.

Closed key set, every key required; a misspelled key is an error, never a
default::

    per_job_cap_usd:     number > 0   one job's spend stops here (every paid call)
    monthly_budget_usd:  number > 0   the month's records spend stops here (the broker reads it too)
    usd_per_page:        number > 0   the pre-flight's price of one unread page

Two OPTIONAL keys name the firm's own internal and privileged papers, which a
records reply never sends (``rank.internal``). Each ADDS to the shared default
list every firm keeps (attorney notes, privileged, work product, drafts...);
no key can remove a default word::

    internal_name_words:    list of words or phrases a file's NAME marks internal by
                            ("case memo", "Attorney's Eyes Only"; matched as whole
                            words, case- and accent-insensitive, any character that
                            is not a letter or digit separating words: rank.phrase)
    internal_folder_names:  list of whole folder names a file is internal IN, at any
                            depth of its folder path, matched the same way ("Attorney Work")

When the firm names folders, a file whose folder the matter's folder list does
not hold is never sent on a guess: its record holds (``candidates.py``).

An email's attachments are checked by the same words (default and firm): an
internal one is left out of the email's copy and named as left out
(``emails.to_pdf``).

A request that itself asks with the word, or names the folder, still gets the
file, exactly as the default's words.

The model is never authored here: each paid request names its own, and the
spend is priced from that name (``budget.py``), so a model change cannot slip
under the cap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import seat_layout
from ..firm_config import FirmConfigError, FirmFile
from records_contract.internal import Marks, phrase

ENV_DIR = "JOBS_RECORDS_INPUTS_DIR"
DEFAULT_DIR = seat_layout.RECORDS_INPUTS
CONFIG_NAME = "records-firm.yaml"
KEYS = ("per_job_cap_usd", "monthly_budget_usd", "usd_per_page")
#: Optional keys: the firm's own internal papers, added to the shared default.
OPTIONAL_KEYS = ("internal_name_words", "internal_folder_names")
#: Entries per optional list, and characters per entry, at most.
MAX_ENTRIES = 100
MAX_ENTRY_CHARS = 80


class RecordsConfigError(FirmConfigError):
    """The records inputs are missing or malformed."""


def _positive(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def _entries(key: str, v: Any) -> list[str]:
    """Problems with one optional list: a list of 1..MAX_ENTRIES distinct
    strings, each carrying a letter or digit, no longer than MAX_ENTRY_CHARS;
    a folder name is one folder, never a path."""
    if not isinstance(v, list) or not v or len(v) > MAX_ENTRIES:
        return [f"{key}: expected a list of 1 to {MAX_ENTRIES} strings"]
    out: list[str] = []
    for i, entry in enumerate(v):
        # The matching form (rank.phrase) decides validity, so an entry that
        # passes here is one rank.internal can match.
        if not isinstance(entry, str) or not phrase(entry) or len(entry) > MAX_ENTRY_CHARS:
            out.append(f"{key}[{i}]: expected a string with a letter or digit, at most {MAX_ENTRY_CHARS} characters")
        elif key == "internal_folder_names" and "/" in entry:
            out.append(f"{key}[{i}]: a folder name, not a path (no /)")
    seen = [phrase(e) for e in v if isinstance(e, str)]
    if len(set(seen)) != len(seen):
        out.append(f"{key}: an entry is listed twice")
    return out


def validate(data: Any) -> list[str]:
    """Every problem as ``key: message``; empty means valid."""
    if not isinstance(data, dict):
        return ["top level must be a map"]
    out = [f"{k}: unknown key (closed key set)" for k in data if k not in KEYS + OPTIONAL_KEYS]
    for key in KEYS:
        if key not in data:
            out.append(f"{key}: required")
        elif not _positive(data[key]):
            out.append(f"{key}: expected a number > 0")
    if not out and float(data["monthly_budget_usd"]) < float(data["per_job_cap_usd"]):
        out.append("monthly_budget_usd: must be >= per_job_cap_usd")
    for key in OPTIONAL_KEYS:
        if key in data:
            out.extend(_entries(key, data[key]))
    return out


@dataclass(frozen=True)
class RecordsFirm:
    root: Path
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def per_job_cap_usd(self) -> float:
        return float(self.data["per_job_cap_usd"])

    @property
    def monthly_budget_usd(self) -> float:
        return float(self.data["monthly_budget_usd"])

    @property
    def usd_per_page(self) -> float:
        return float(self.data["usd_per_page"])

    def internal_marks(self) -> Marks:
        """The firm's own internal words and folders (``rank.internal``), which
        ADD to the shared default. A method, not a property: the loaded
        object's properties are its settings golden."""
        return Marks(
            words=tuple(self.data.get("internal_name_words") or ()),
            folders=tuple(self.data.get("internal_folder_names") or ()),
        )


FIRM_FILE: FirmFile[RecordsFirm] = FirmFile(
    env=ENV_DIR,
    default=DEFAULT_DIR,
    name=CONFIG_NAME,
    error=RecordsConfigError,
    validate=lambda data, _path: validate(data),
    build=lambda root, data: RecordsFirm(root=root, data=data),
    missing="{path} not found (set {env} or deliver vaults/<slug>/records/)",
)
resolve_dir = FIRM_FILE.resolve
load = FIRM_FILE.load


def main(argv: list[str] | None = None) -> int:
    """``python -m jobs.records.firm <dir>``: the boot and provisioning validator."""
    return FIRM_FILE.main(
        argv,
        usage="usage: python -m jobs.records.firm <records inputs dir>",
        ok=lambda firm: f"{firm.root / CONFIG_NAME}: OK",
    )


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CONFIG_NAME",
    "DEFAULT_DIR",
    "ENV_DIR",
    "KEYS",
    "OPTIONAL_KEYS",
    "RecordsConfigError",
    "RecordsFirm",
    "load",
    "validate",
]
