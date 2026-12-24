"""Ask a release's own reader whether it can read a seat's rules document.

The firm's confirmed rules live in the seat's vault, ``vaults/<slug>/output-classes.json``. The seat's spec applier
reads that whole document on every install and refuses all of it on a fault it does not accept, leaving the seat
on the rules it had. A release whose reader refuses the document a seat holds today (a rollback to a release older
than a rule a newer one stored, 2026-12-23) would stop every rule the firm states from then on reaching its
documents, and nothing on the seat would page about it before a firm noticed.

This asks before the release reaches the seat. It reads the document from the vault, takes the overlay out of git at
a commit (``git archive``, never the checkout's working tree), and runs that tree's
``spec_applier.applier.parse_and_verify`` on it in a child interpreter that has PyYAML (:data:`CHILD_PYTHON`, the
``uv`` the release tick already sets up; plain ``python3`` there may lack it). Only a count crosses back: the
document holds the firm's own sentences.

THE RULE (:func:`check_rules`). The release is refused (``failed``, which halts until a person acts) only when its
reader refuses a document the seat's CURRENT release reads. When either reader could not be asked (the vault
unreadable, git or tar failing, ``uv`` unable to fetch PyYAML, a commit this clone has never seen) the question is
ours and usually passing, so the preflight raises it as a tooling error (``tooling_error``: stalled, tried again on
the next tick, paged when it repeats), never a refusal. A document the current release refuses too is already
refused on the seat today, so a new release changes nothing for it: that is reported, never blocking, or one
damaged document would hold every unrelated fix to the seat with no override.

A release older than the overlay's fold into this repo (3b0cc4b80, where ``parse_and_verify`` first sits at
:data:`OVERLAY_ROOT`) has no reader here to ask: on a seat that has a rules document it is held as a tooling error
(never deployed, paged when it repeats); on a seat with none nothing is asked and it goes on.

:meth:`RulesValidator.readable` answers True (no document, or the reader reads it), False (it refuses it), or None
(the question could not be asked), never a guess.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ids
from .runner import ToolingError

#: The overlay's root in the repo: the spec applier and the shared modules it imports.
OVERLAY_ROOT = "operator/hermes-smd-overlay"

#: The interpreter the reader runs in: one with PyYAML, which the applier imports, pinned as the tick installs it.
CHILD_PYTHON: tuple[str, ...] = (
    "uv", "run", "--quiet", "--no-project", "--with", "pyyaml==6.0.3", "python3",
)  # fmt: skip


def rules_key(seat: str) -> str:
    """The vault key the seat's spec applier pulls (``spec_applier.applier.spec_object_key``)."""
    return f"vaults/{ids.slug(seat)}/output-classes.json"


# Prints one line, the number of problems. Nothing the reader SAYS is printed.
_CHILD = (
    "import sys\n"
    "sys.path[:0] = [sys.argv[1]]\n"
    "from spec_applier.applier import parse_and_verify\n"
    "with open(sys.argv[2], 'rb') as fh:\n"
    "    _specs, errors = parse_and_verify(fh.read())\n"
    "print('problems=' + str(len(errors)))\n"
)
_VERDICT_RE = re.compile(r"^problems=(\d+)$")


@dataclass(frozen=True)
class RulesVerdict:
    """What the preflight says: ``problems`` refuse the release, ``unasked`` stalls it for the next tick (raised as
    a ``ToolingError`` by the preflight), ``notes`` are reported only."""

    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    unasked: list[str] = field(default_factory=list)


class RulesValidator:
    """``readable(seat, sha)``: True, False, or None when it could not be asked; ``verdict`` applies the rule."""

    def __init__(self, runner: Any, repo: Path, r2: Any, python: tuple[str, ...] = CHILD_PYTHON) -> None:
        self.runner, self.repo, self.r2, self.python = runner, repo, r2, tuple(python)

    def readable(self, seat: str, sha: str | None) -> bool | None:
        try:
            doc = self.r2.get_bytes(rules_key(seat), strict=True)
        except ToolingError:
            return None
        return True if doc is None else self._readable_doc(doc, sha)

    def verdict(self, seat: str, target_sha: str | None, current_sha: str | None) -> RulesVerdict:
        try:
            doc = self.r2.get_bytes(rules_key(seat), strict=True)
        except ToolingError:
            return check_rules(seat, None, None)
        if doc is None:
            return check_rules(seat, True, None)  # no document: nothing for any release to refuse
        new = self._readable_doc(doc, target_sha)
        current = self._readable_doc(doc, current_sha) if new is False else None
        return check_rules(seat, new, current)

    def _readable_doc(self, doc: bytes, sha: str | None) -> bool | None:
        if not sha or not ids.SHA_RE.match(sha):
            return None
        try:
            return self._ask(doc, sha)
        except ToolingError:
            return None

    def _ask(self, doc: bytes, sha: str) -> bool | None:
        with tempfile.TemporaryDirectory(prefix="rules-validate-") as tmp:
            root = Path(tmp)
            archive = root / "overlay.tar"
            got = self.runner.run(
                ["git", "-C", str(self.repo), "archive", "--format=tar", "-o", str(archive), sha, OVERLAY_ROOT],
                timeout=120,
            )
            if got.rc != 0 or not archive.is_file():
                return None
            src = root / "src"
            src.mkdir()
            # git's own archive of one path at a commit this clone holds, made just now in a temp
            # dir that is removed after; every member is checked to stay under that path before tar
            # unpacks it (no Python ``tarfile``).
            listed = self.runner.run(["tar", "-t", "-f", str(archive)], timeout=120)
            if listed.rc != 0 or not _contained(listed.stdout):
                return None
            if self.runner.run(["tar", "-x", "-f", str(archive), "-C", str(src)], timeout=120).rc != 0:
                return None
            staged = root / "output-classes.json"
            staged.write_bytes(doc)
            ran = self.runner.run(
                [*self.python, "-I", "-c", _CHILD, str(src / OVERLAY_ROOT), str(staged)],
                timeout=300,
            )
            if ran.rc != 0:
                return None
            lines = ran.stdout.strip().splitlines()
            verdict = _VERDICT_RE.match(lines[-1]) if lines else None
            return None if verdict is None else verdict.group(1) == "0"


def _contained(listing: str) -> bool:
    """Every member of the archive is under :data:`OVERLAY_ROOT` or one of its parent folders, relative,
    and climbs nowhere."""
    names = [n for n in listing.splitlines() if n.strip()]
    return bool(names) and all(
        (n.startswith(OVERLAY_ROOT) or (OVERLAY_ROOT + "/").startswith(n))
        and ".." not in Path(n).parts
        and not n.startswith("/")
        for n in names
    )


def check_rules(seat: str, new: bool | None, current: bool | None) -> RulesVerdict:
    """The preflight's words: ``new`` is the release's reader on the seat's rules document, ``current`` the seat's
    running release's (asked only when ``new`` refuses it)."""
    if new is True:
        return RulesVerdict()
    if new is None or current is None:
        which = "this release's reader" if new is None else "the reader of the release the seat runs now"
        return RulesVerdict(
            unasked=[
                f"rules: {which} could not be asked about the firm's rules document in the vault of {seat}; "
                "nothing was deployed, and the next tick asks again"
            ]
        )
    if current is False:
        return RulesVerdict(
            notes=[
                f"rules: the firm's rules document in the vault of {seat} is refused by this release and by the one "
                "the seat runs now; the seat keeps its last good install either way, and the document needs repair"
            ]
        )
    return RulesVerdict(
        [
            f"rules: this release's reader refuses the firm's rules document in the vault of {seat}, which the "
            "release the seat runs now reads; on that seat no rule the firm states would reach its documents. "
            "Release a build that reads it"
        ]
    )


__all__ = ["CHILD_PYTHON", "OVERLAY_ROOT", "RulesValidator", "RulesVerdict", "check_rules", "rules_key"]
