"""SMD's switch that takes every routine off the clock, and keeps them off through a restart (ss-console#2276).

It is a file on the seat's volume, and its first line may say why::

    fly ssh console -a <app> -C 'sh -c "echo <reason> > /opt/data/CRON_CONTAINMENT"'
    fly ssh console -a <app> -C 'rm /opt/data/CRON_CONTAINMENT'

It acts at the next boot, in both directions, and the health report says on every beat whether it is there.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def path(home: str | None = None) -> Path:
    return Path(home or os.environ.get("HERMES_HOME") or "/opt/data") / "CRON_CONTAINMENT"


def state(home: str | None = None) -> bool | None:
    """Whether the switch is thrown, or ``None`` when that cannot be read: the volume is missing, or it refuses.

    The health report passes ``None`` on as unknown (ss-console#2291). The boot takes it as not thrown: a volume it
    cannot read has already stopped it. A volume that is there but empty reads as not thrown."""
    switch = path(home)
    try:
        if switch.is_file():
            return True
        return False if switch.parent.is_dir() else None
    except OSError as exc:
        logger.warning("scheduler: the off switch %s cannot be read (%s)", switch, exc)
        return None


def reason(home: str | None = None) -> str:
    try:
        text = path(home).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text.splitlines()[0].strip() if text else ""
