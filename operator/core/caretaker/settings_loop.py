"""Root-owned config-applier poll loop (ADR 0044 WS3 — entry point).

Launched by the Machine entrypoint as ``python -m config_applier``, running as
ROOT (the only principal that can write the hermes-owned ``customer.yaml`` and,
later, signal the gateway — see the apply-privilege analysis). It polls the
authoritative R2 config object and applies a change to the running Operator via
:func:`config_applier.applier.apply`, with no reboot.

All I/O is constructed from the environment in :func:`main` — nothing is
hardcoded — and the loop logic lives in :class:`PollLoop`, which takes the S3
and audit clients injected so it is unit-tested with fakes (no R2, no broker, no
real volume).

Change detection is a cheap ``HEAD`` (ETag compare) BEFORE any apply, because
``apply()`` is not a no-op on unchanged input — it would rewrite and re-audit
every tick. Only a changed ETag drives a full pull → validate → safety →
atomic-write → ``CONFIG_WRITE`` cycle.

v1 has NO SIGUSR1 / gateway signaling: every live-writable field (ceilings via
``enforce.py``, demo/webhook via the WS2 plugins) is read fresh per action, so a
write takes effect on the next action with no reload. (``escalation`` is in the
allow-list but currently profile-baked — a known v1 latency nit, not a safety
issue; the safety-critical ceiling fields ARE live. The reload tier is Phase 2.)
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.caretaker import loop as root
from core.caretaker.fetch import Fault, head_etag
from core.caretaker.kind_proofs import build_adopter
from core.caretaker.settings import (
    ApplyOutcome,
    ConfigApplyError,
    apply,
    atomic_write,
    config_key,
)
from shared import seat_layout

WHO = "config_applier"
logger = root.logger_for(WHO, __name__)

_ENV_VOLUME = "SMD_APPLIER_VOLUME_PATH"
_ENV_EPOCH_FILE = "SMD_APPLIER_EPOCH_FILE"

_DEFAULT_VOLUME = seat_layout.VOLUME_CUSTOMER_YAML
_DEFAULT_EPOCH_FILE = "/opt/data/.config-epoch"
_DEFAULT_POLL_SECONDS = 15.0


# ---------------------------------------------------------------------------
# Epoch file (small monotonic counter persisted beside the config)
# ---------------------------------------------------------------------------


def read_epoch(epoch_file: Path) -> int | None:
    """Read the last-applied epoch from ``epoch_file``, or ``None`` if absent /
    unparseable. A garbled epoch file must not crash the loop — it reads as
    ``None`` (``next_epoch`` then resets the floor), and the next APPLIED write
    rewrites a clean value.
    """
    try:
        text = epoch_file.read_text().strip()
    except FileNotFoundError:
        return None
    except OSError as exc:
        logger.warning("applier: could not read epoch file %s (%s); treating as absent", epoch_file, exc)
        return None
    try:
        return int(text)
    except ValueError:
        logger.warning("applier: epoch file %s holds non-int %r; treating as absent", epoch_file, text)
        return None


def write_epoch(epoch_file: Path, epoch: int) -> None:
    """Atomically persist ``epoch`` to ``epoch_file``.

    Reuses :func:`atomic_write` so a crash can never leave a torn epoch value.
    A write failure here is logged but NOT fatal — the config write already
    succeeded; a stale epoch only costs one redundant stamp next cycle.
    """
    try:
        atomic_write(epoch_file, str(epoch).encode("utf-8"))
    except ConfigApplyError as exc:
        logger.warning("applier: could not persist epoch %d to %s: %s", epoch, epoch_file, exc)


# ---------------------------------------------------------------------------
# Poll loop
# ---------------------------------------------------------------------------


@dataclass
class PollLoop:
    """The applier's per-tick logic, with I/O injected for unit testing.

    ``s3_client`` and ``audit_client`` are constructed in :func:`main` from env;
    tests pass fakes. The loop caches the ETag of the last R2 object it acted on
    (applied OR rejected/deferred) so it does not re-evaluate the same object
    every tick. On first iteration the cache is seeded from the CURRENT R2 ETag
    (when a config is already on the volume) so a Machine that booted with the
    current config does not immediately re-apply it.
    """

    s3_client: Any
    bucket: str
    slug: str
    volume_path: Path
    epoch_file: Path
    audit_client: Any
    poll_seconds: float = _DEFAULT_POLL_SECONDS
    # Wave 2 W4, shadow mode: the signed seat spec is verified and reported on
    # every tick it is due (config_applier.spec_verifier), and NOTHING it finds
    # changes what this loop applies. None disables it (tests, a seat whose
    # image carries no verifier dependency).
    spec_verifier: Any = None
    # The seat's authored lane proofs (config_applier.work_kind_proofs): adopted from
    # vaults/<slug>/kind-proofs.yaml on the same tick, isolated from the apply
    # below. None disables it (tests of the customer.yaml path alone).
    work_kind_proofs: Any = None
    _last_etag: str | None = None
    _seeded: bool = False

    def _head_etag(self) -> str | None:
        """HEAD the R2 config object and return its ETag, or ``None`` on any
        fault (object missing / R2 unreachable). A ``None`` ETag is treated as
        'no actionable change this tick' — the loop retries next tick rather than
        applying against an object it could not even HEAD."""
        key = config_key(self.slug)
        try:
            return head_etag(self.s3_client, self.bucket, key)
        except Fault as exc:
            logger.warning("applier: %s; will retry", exc)
            return None

    def _seed_cache(self) -> None:
        """Seed ``_last_etag`` on the first tick so a boot-time-current config is
        not re-applied. The on-volume file's content digest is not the R2 ETag,
        so we cannot compare them directly; instead we record the CURRENT R2 ETag
        as already-seen IFF the on-volume config already equals what R2 serves.
        Cheap heuristic: if the volume file exists, seed with the current R2 ETag
        (assume the Machine booted from it); the first genuine change then differs
        and applies. If the volume file is absent (fresh Machine), leave the cache
        ``None`` so the first tick pulls + seeds the initial config."""
        self._seeded = True
        if not self.volume_path.exists():
            # Fresh Machine: no config yet — let the first tick apply the initial
            # seed. Leave _last_etag None so any HEAD differs.
            return
        # Volume already has a config (the image baked one, or a prior apply).
        # Record the current R2 ETag as seen so we don't re-apply an unchanged
        # object on boot. A real edit to R2 changes the ETag and applies.
        self._last_etag = self._head_etag()
        logger.info(
            "applier: seeded change-cache from current R2 ETag=%s (volume config present)",
            self._last_etag,
        )

    def run_once(self) -> ApplyOutcome | None:
        """One poll tick. Returns the apply outcome when an apply ran, or
        ``None`` when nothing changed (or the object could not be HEADed).

        Never raises on a config-level rejection/deferral or an R2/write fault —
        all are caught, logged, and the loop continues. The only effect on the
        running Machine is a successful APPLIED write; everything else leaves the
        current config in place.
        """
        self._verify_spec()
        self._adopt_work_kind_proofs()
        if not self._seeded:
            self._seed_cache()

        etag = self._head_etag()
        if etag is None:
            return None  # could not HEAD — skip this tick, retry next
        if etag == self._last_etag:
            return None  # unchanged — the guard that keeps apply() from churning

        logger.info("applier: R2 config ETag changed (%s -> %s); applying", self._last_etag, etag)
        prev_epoch = read_epoch(self.epoch_file)
        try:
            result = apply(
                s3_client=self.s3_client,
                bucket=self.bucket,
                slug=self.slug,
                volume_path=self.volume_path,
                audit_client=self.audit_client,
                prev_epoch=prev_epoch,
                # Don't crash the loop on a rebuild-class edit pushed to R2 —
                # return DEFERRED (logged, left for reprovision) instead of a
                # hard reject. The live path still rejects nothing it would write.
                allow_deferred_paths=True,
            )
        except ConfigApplyError as exc:
            # Unrecoverable R2 read / volume write fault. Do NOT cache the ETag —
            # we want to retry this same object next tick (the fault may be
            # transient). Keep the running config.
            logger.error("applier: apply failed for ETag=%s (%s); retrying next tick", etag, exc)
            return None

        if result.outcome is ApplyOutcome.APPLIED:
            logger.info(
                "applier: APPLIED epoch=%s changed=%s audited=%s",
                result.epoch,
                list(result.changed),
                result.audited,
            )
            if result.epoch is not None:
                write_epoch(self.epoch_file, result.epoch)
        else:
            # REJECTED / DEFERRED — log loudly. Cache the ETag so we don't
            # re-evaluate the same bad/rebuild-class object every tick; it will
            # be re-evaluated only when someone pushes a NEW object (new ETag).
            logger.warning(
                "applier: %s — %s; keeping running config (ETag cached)",
                result.outcome.value.upper(),
                "; ".join(result.reasons) or "(no reason given)",
            )

        # Mark this object handled (applied or refused) so it is not re-processed.
        self._last_etag = etag
        return result.outcome

    def _verify_spec(self) -> None:
        """One spec-verifier step. Isolated: a verifier fault is logged and the
        config apply below runs exactly as it would without the verifier."""
        if self.spec_verifier is None:
            return
        try:
            self.spec_verifier.step()
        except Exception:
            logger.exception("applier: spec verifier step failed; config apply unaffected")

    def _adopt_work_kind_proofs(self) -> None:
        """One kind proofs step. Isolated like the verifier: a fault here is
        logged, the installed copy stays, and the config apply runs unchanged."""
        if self.work_kind_proofs is None:
            return
        try:
            self.work_kind_proofs.step()
        except Exception:
            logger.exception("applier: kind proofs step failed; config apply unaffected")

    def run_forever(self, stop) -> None:
        """Poll until ``stop()`` returns True (set by the signal handler).

        Each tick is wrapped so a wholly-unexpected error (outside the
        config-level handling in ``run_once``) logs and the loop survives — the
        applier must not die on the box and silently stop tracking config.
        """
        logger.info(
            "applier: poll loop started (slug=%s bucket=%s volume=%s interval=%ss)",
            self.slug,
            self.bucket,
            self.volume_path,
            self.poll_seconds,
        )
        root.run_forever(self.run_once, seconds=self.poll_seconds, stop=stop, log=logger, who=WHO)


# ---------------------------------------------------------------------------
# Env wiring + entry point
# ---------------------------------------------------------------------------


def build_loop() -> PollLoop:
    """Construct a :class:`PollLoop` wired to real R2 + broker audit from env."""
    slug, bucket = root.slug_and_bucket(WHO)
    volume = Path(os.environ.get(_ENV_VOLUME) or _DEFAULT_VOLUME)
    epoch_file = Path(os.environ.get(_ENV_EPOCH_FILE) or _DEFAULT_EPOCH_FILE)
    s3_client = root.vault_client(WHO)
    return PollLoop(
        s3_client=s3_client,
        bucket=bucket,
        slug=slug,
        volume_path=volume,
        epoch_file=epoch_file,
        audit_client=root.recorder_client(slug),
        poll_seconds=root.poll_seconds("SMD_APPLIER_POLL_SECONDS", _DEFAULT_POLL_SECONDS),
        spec_verifier=_build_spec_verifier(s3_client, bucket, slug, volume),
        work_kind_proofs=build_adopter(s3_client, bucket, slug),
    )


def _build_spec_verifier(s3_client: Any, bucket: str, slug: str, volume: Path) -> Any:
    """The shadow-mode spec verifier, or None (logged) when it cannot load."""
    try:
        from core.caretaker.seat_spec import SpecVerifier
    except ImportError as exc:
        logger.error("applier: spec verifier unavailable (%s); seat specs go unverified", exc)
        return None
    return SpecVerifier(s3_client=s3_client, bucket=bucket, slug=slug, running_yaml_path=volume)


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m config_applier``: poll until signalled."""
    root.wants_once(argv, who=WHO, boot=False)
    return root.serve(lambda: build_loop(), who=WHO, level_var="SMD_APPLIER_LOG_LEVEL", log=logger)


if __name__ == "__main__":
    sys.exit(main())
