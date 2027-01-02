"""Root-owned spec-applier entry point (ss ADR 0083, ss-console #2084).

Launched by the Machine entrypoint as ROOT — the only principal that may write
``SMD_SPEC_DIR``. Two modes, both wired from env in :func:`main`:

* ``python -m spec_applier --once`` — the BOOT fetch. Runs synchronously before
  the privilege drop, so the spec tree and its manifest exist before
  ``bootstrap/translate.py`` renders the per-profile skill stamps that point at
  them. Without this, a fresh Machine would race: the poller would install the
  specs a few seconds after the profiles were already stamped with nothing.
* ``python -m spec_applier`` — the poll loop. Picks up a portal edit on the
  running Machine with no reboot. The runtime read of a spec is a plain
  ``read_file`` against the installed tree, so a replaced body takes effect on
  the next read; nothing is baked into a running process.

Change detection is a cheap ``HEAD`` (ETag compare) BEFORE any pull, plus a
source-digest compare inside :func:`spec_applier.applier.apply`. Two layers
because they answer different questions: the ETag avoids the GET, and the digest
avoids a rewrite when a re-uploaded object has identical bytes.

A missing vault object is the ORDINARY state of a seat whose customer has
authored nothing. It logs once at info and the loop keeps running — an absent
spec is an authored outcome (``output_classes`` says ``none``) or a declared-but-
missing one (``expected``), and it is the runtime GATE, never this poller, that
decides which of those is a refusal.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.caretaker import loop as root
from core.caretaker.fetch import Fault, head_etag, listing
from core.caretaker.firm_forms import (
    SpecApplyError,
    SpecApplyOutcome,
    SpecObjectMissing,
    apply,
    spec_object_key,
)
from core.caretaker.firm_library import apply_library, library_signature
from core.caretaker.firm_preferences import apply_preferences, preferences_prefix
from shared import seat_layout

WHO = "spec_applier"
logger = root.logger_for(WHO, __name__)

_DEFAULT_SPEC_DIR = seat_layout.SPECS
_DEFAULT_POLL_SECONDS = 30


@dataclass
class SpecPollLoop:
    """Per-tick logic with I/O injected, mirroring ``config_applier.PollLoop``."""

    s3_client: Any
    bucket: str
    slug: str
    spec_dir: Path
    poll_seconds: float = _DEFAULT_POLL_SECONDS
    _last_etag: str | None = None
    _logged_missing: bool = False
    _last_prefs_signature: str | None = None
    _last_library_signature: str | None = None

    def _head_etag(self) -> str | None:
        """HEAD the spec object; ``None`` on any fault (including 'absent').

        A ``None`` ETag means 'no actionable change this tick'. The distinction
        between "R2 is down" and "the customer authored nothing" is not worth
        making here: neither is a reason to touch the installed tree.
        """
        key = spec_object_key(self.slug)
        try:
            etag = head_etag(self.s3_client, self.bucket, key)
        except Fault as exc:  # absent or unreachable: skip this tick
            if not self._logged_missing:
                self._logged_missing = True
                logger.info(
                    "spec_applier: no readable spec object (%s); the seat serves whatever is already installed",
                    exc,
                )
            return None
        self._logged_missing = False
        return etag

    def _prefs_signature(self) -> str | None:
        """A cheap signature of the preferences prefix, or ``None`` on a fault.

        One ``list_objects_v2`` call: the listing carries ETags, so no
        per-object HEAD is needed. ``None`` means 'no actionable change this
        tick' — an R2 outage must never read as an emptied prefix, which is why
        a list fault skips rather than signing empty.
        """
        try:
            found = listing(self.s3_client, self.bucket, preferences_prefix(self.slug))
        except Fault as exc:  # a list that failed skips the tick
            logger.debug("spec_applier: preferences: %s; skipping tick", exc)
            return None
        return "|".join(sorted(f"{key}:{etag}" for key, etag in found))

    def _run_preferences_once(self) -> SpecApplyOutcome | None:
        """Apply per-person preferences when the prefix moved. Same posture as
        the class-spec tick: rejections and faults are logged, the installed
        tree stands, and only a HANDLED signature is cached (a fault retries).
        """
        signature = self._prefs_signature()
        if signature is None or signature == self._last_prefs_signature:
            return None
        logger.info("spec_applier: preference prefix changed; applying")
        try:
            result = apply_preferences(
                s3_client=self.s3_client,
                bucket=self.bucket,
                slug=self.slug,
                spec_dir=self.spec_dir,
            )
        except SpecApplyError as exc:
            logger.error("spec_applier: preference apply failed (%s); retrying next tick", exc)
            return None
        if result.outcome is SpecApplyOutcome.APPLIED:
            logger.info(
                "spec_applier: APPLIED %d preference file(s) %s (pruned %s, source=%s)",
                len(result.installed),
                list(result.installed),
                list(result.pruned),
                result.source_digest,
            )
        elif result.outcome is SpecApplyOutcome.REJECTED:
            logger.warning(
                "spec_applier: preferences REJECTED — %s; keeping the installed preference tree (fail-static)",
                "; ".join(result.reasons) or "(no reason given)",
            )
        self._last_prefs_signature = signature
        return result.outcome

    def _run_library_once(self) -> SpecApplyOutcome | None:
        """Apply the firm's accepted library files when the library prefix moved.
        Same posture as the preference tick: only a handled signature is cached."""
        signature = library_signature(self.s3_client, self.bucket, self.slug)
        if signature is None or signature == self._last_library_signature:
            return None
        result = _apply_library_logged(self)
        if result is not None:
            self._last_library_signature = signature
        return result

    def run_once(self) -> SpecApplyOutcome | None:
        """One tick. Returns the class-spec outcome when an apply ran, else
        ``None``. The per-person preference apply runs on the same tick with
        its own change detection; its outcome is logged, not returned.

        Never raises on a rejection or an R2/write fault — all are caught,
        logged, and the installed tree is left as it stands.
        """
        self._run_preferences_once()
        self._run_library_once()
        etag = self._head_etag()
        if etag is None:
            return None
        if etag == self._last_etag:
            return None

        logger.info(
            "spec_applier: spec object ETag changed (%s -> %s); applying",
            self._last_etag,
            etag,
        )
        try:
            result = apply(
                s3_client=self.s3_client,
                bucket=self.bucket,
                slug=self.slug,
                spec_dir=self.spec_dir,
            )
        except SpecObjectMissing:
            return None
        except SpecApplyError as exc:
            # Do NOT cache the ETag — retry this same object next tick; the
            # fault may be transient. The installed tree is untouched.
            logger.error("spec_applier: apply failed for ETag=%s (%s); retrying next tick", etag, exc)
            return None

        if result.outcome is SpecApplyOutcome.APPLIED:
            # The spec install rewrote the manifest; the library tick re-checks
            # its own record there on the next tick.
            self._last_library_signature = None
            logger.info(
                "spec_applier: APPLIED %d spec(s) %s (pruned %s, source=%s)",
                len(result.installed),
                list(result.installed),
                list(result.pruned),
                result.source_digest,
            )
        elif result.outcome is SpecApplyOutcome.REJECTED:
            logger.warning(
                "spec_applier: REJECTED — %s; keeping the installed spec tree (fail-static)",
                "; ".join(result.reasons) or "(no reason given)",
            )
        # Mark handled (applied, unchanged, or refused) so the same object is
        # not re-evaluated every tick. A new publish changes the ETag.
        self._last_etag = etag
        return result.outcome

    def run_forever(self, stop) -> None:
        """Poll until ``stop()`` returns True."""
        logger.info(
            "spec_applier: poll loop started (slug=%s bucket=%s spec_dir=%s interval=%ss)",
            self.slug,
            self.bucket,
            self.spec_dir,
            self.poll_seconds,
        )
        root.run_forever(self.run_once, seconds=self.poll_seconds, stop=stop, log=logger, who=WHO)


def _apply_library_logged(loop: SpecPollLoop) -> SpecApplyOutcome | None:
    """One library apply, logged the way the spec apply is; ``None`` on a fault."""
    try:
        result = apply_library(s3_client=loop.s3_client, bucket=loop.bucket, slug=loop.slug, spec_dir=loop.spec_dir)
    except SpecApplyError as exc:
        logger.error("spec_applier: library apply failed (%s); keeping the installed library", exc)
        return None
    if result.outcome is SpecApplyOutcome.APPLIED:
        logger.info(
            "spec_applier: APPLIED library %s (pruned %s, source=%s)",
            list(result.installed),
            list(result.pruned),
            result.source_digest,
        )
    elif result.outcome is SpecApplyOutcome.REJECTED:
        logger.warning(
            "spec_applier: library REJECTED: %s; keeping the installed library (fail-static)",
            "; ".join(result.reasons) or "(no reason given)",
        )
    return result.outcome


def build_loop() -> SpecPollLoop:
    """Construct a :class:`SpecPollLoop` wired to real R2 from env."""
    slug, bucket = root.slug_and_bucket(WHO)
    spec_dir = Path(os.environ.get("SMD_SPEC_DIR") or _DEFAULT_SPEC_DIR)
    return SpecPollLoop(
        s3_client=root.vault_client(WHO),
        bucket=bucket,
        slug=slug,
        spec_dir=spec_dir,
        poll_seconds=root.poll_seconds("SMD_SPEC_POLL_SECONDS", _DEFAULT_POLL_SECONDS),
    )


def run_boot_once(loop: SpecPollLoop) -> int:
    """The boot fetch: one apply of each, then exit.

    Its exit code is
    deliberately 0 on a rejection or a missing object: an un-adoptable spec must
    not brick a boot. Fail-static means the Machine comes up on the spec tree it
    already had, and the runtime gate (not the boot) is what refuses to produce
    an output whose declared spec never arrived.
    """
    try:
        pref_result = apply_preferences(
            s3_client=loop.s3_client,
            bucket=loop.bucket,
            slug=loop.slug,
            spec_dir=loop.spec_dir,
        )
    except SpecApplyError as exc:
        logger.error(
            "spec_applier: preference boot fetch failed (%s); keeping the installed preference tree",
            exc,
        )
    else:
        logger.info(
            "spec_applier: preference boot fetch %s (%d file(s) installed)",
            pref_result.outcome.value,
            len(pref_result.installed),
        )
    _apply_library_logged(loop)
    try:
        result = apply(
            s3_client=loop.s3_client,
            bucket=loop.bucket,
            slug=loop.slug,
            spec_dir=loop.spec_dir,
        )
    except SpecObjectMissing:
        logger.info(
            "spec_applier: no authored spec object for %s; nothing installed this boot",
            loop.slug,
        )
        return 0
    except SpecApplyError as exc:
        logger.error("spec_applier: boot fetch failed (%s); keeping the installed spec tree", exc)
        return 0
    if result.outcome is SpecApplyOutcome.REJECTED:
        logger.warning(
            "spec_applier: boot fetch REJECTED — %s; keeping the installed spec tree",
            "; ".join(result.reasons),
        )
    else:
        logger.info(
            "spec_applier: boot fetch %s (%d spec(s) installed)",
            result.outcome.value,
            len(result.installed),
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m spec_applier [--once]``."""
    return root.serve(
        lambda: build_loop(),
        who=WHO,
        level_var="SMD_SPEC_LOG_LEVEL",
        log=logger,
        once=run_boot_once if root.wants_once(argv, who=WHO) else None,
    )


if __name__ == "__main__":
    sys.exit(main())
