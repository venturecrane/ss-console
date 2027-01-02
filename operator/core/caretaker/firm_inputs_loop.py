"""Root firm-inputs applier entry point.

* ``python -m firm_inputs_applier`` — the poll loop, run inside the one root
  poller process (root_pollers). Every ``SMD_FIRM_INPUTS_POLL_SECONDS``
  (default 15) it HEADs each authored kind's marker and adopts a changed one.
* ``python -m firm_inputs_applier --once`` — one tick at boot, after the
  kind fragments ran (entrypoint-supervisor.sh ``smd_firm_inputs_applier``). The
  fragments already fetched; this writes the state file the heartbeat reads and
  catches a publish that landed during the boot. Always exits 0: a boot must
  never fail on it.

Credentials: the R2 config pull credential the skills applier uses,
held only by this root process. The validator child
gets none of them.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.caretaker import loop as root
from core.caretaker.firm_inputs import (
    DEFAULT_CONFIG_DIR,
    DEFAULT_KIND_STATE_DIR,
    DEFAULT_STATE_DIR,
    DEFAULT_VALIDATOR_PYTHON,
    FirmInputsApplier,
    authored_work_kinds,
)

WHO = "firm_inputs_applier"
logger = root.logger_for(WHO, __name__)

_DEFAULT_POLL_SECONDS = 15.0


@dataclass
class FirmInputsPollLoop:
    applier: FirmInputsApplier
    poll_seconds: float = _DEFAULT_POLL_SECONDS

    def run_once(self):
        return self.applier.tick()

    def run_forever(self, stop: Callable[[], bool]) -> None:
        logger.info(
            "firm_inputs_applier: poll loop started (slug=%s kinds=%s interval=%ss)",
            self.applier.slug,
            ",".join(kind.name for kind in self.applier.kinds) or "none",
            self.poll_seconds,
        )
        root.run_forever(self.run_once, seconds=self.poll_seconds, stop=stop, log=logger, who=WHO)


def build_loop(*, with_audit: bool = True) -> FirmInputsPollLoop:
    slug, bucket = root.slug_and_bucket(WHO)
    applier = FirmInputsApplier(
        s3_client=root.vault_client(WHO),
        bucket=bucket,
        slug=slug,
        kinds=authored_work_kinds(os.environ.get("SMD_AUTHORED_KINDS")),
        config_dir=Path(os.environ.get("SMD_FIRM_INPUTS_CONFIG_DIR") or DEFAULT_CONFIG_DIR),
        state_dir=Path(os.environ.get("SMD_FIRM_INPUTS_STATE_DIR") or DEFAULT_STATE_DIR),
        kind_state_dir=Path(os.environ.get("SMD_KIND_INPUTS_STATE_DIR") or DEFAULT_KIND_STATE_DIR),
        validator_python=os.environ.get("SMD_FIRM_INPUTS_VALIDATOR_PYTHON") or DEFAULT_VALIDATOR_PYTHON,
        audit_client=root.recorder_client(slug) if with_audit else None,
    )
    return FirmInputsPollLoop(
        applier=applier,
        poll_seconds=root.poll_seconds("SMD_FIRM_INPUTS_POLL_SECONDS", _DEFAULT_POLL_SECONDS),
    )


def run_boot_once(loop: FirmInputsPollLoop) -> int:
    """One pass before the services start. Always 0: a boot never fails on this."""
    try:
        outcomes = loop.run_once()
    except Exception:
        logger.exception("firm_inputs_applier: boot tick failed")
        return 0
    logger.info(
        "firm_inputs_applier: boot tick %s",
        ", ".join(f"{k}={v.value}" for k, v in outcomes.items()) or "no authored kind of work",
    )
    return 0


def main(argv: list[str] | None = None, *, loop_factory=build_loop) -> int:
    once = root.wants_once(argv, who=WHO)
    return root.serve(
        lambda: loop_factory(with_audit=not once),
        who=WHO,
        level_var="SMD_FIRM_INPUTS_LOG_LEVEL",
        log=logger,
        once=run_boot_once if once else None,
        once_not_started=0,
    )


if __name__ == "__main__":
    sys.exit(main())
