"""The firm's clock in each profile's config.yaml.

bootstrap.sh exports ``business_hours.timezone`` into the gateway's environment,
but Hermes reads that variable only for the process's own profile outside
multiplex (``hermes_time._env_timezone``). A routed profile's cron fire reads
its own config.yaml ``timezone`` and, finding none, runs in the server's zone
(UTC on Fly). After the 2026-12-17 release the firm seat's operator profile
fired every routine on UTC: the offer check at 1, 5 and 9 AM Arizona in place of
9 AM, 1 PM and 5 PM (jobs.json next_run_at 08:07+00:00). translate.py writes the
same zone here so both reads agree.
"""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def seat_timezone(customer: dict[str, Any]) -> str:
    """``business_hours.timezone`` when it names an IANA zone, read as bootstrap.sh
    reads it; "" otherwise (the profile then runs in the server's zone, as with no
    export)."""
    hours = customer.get("business_hours")
    zone = hours.get("timezone") if isinstance(hours, dict) else None
    if not isinstance(zone, str) or not zone.strip():
        return ""
    try:
        return ZoneInfo(zone.strip()).key
    except (ZoneInfoNotFoundError, ValueError):
        return ""


def timezone_block(customer: dict[str, Any]) -> dict[str, str]:
    """``{"timezone": <zone>}`` for a profile's config.yaml, or ``{}`` when none is authored."""
    zone = seat_timezone(customer)
    return {"timezone": zone} if zone else {}
