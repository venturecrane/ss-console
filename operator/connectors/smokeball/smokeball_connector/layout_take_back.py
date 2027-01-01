"""Clear one Negotiation Details row the Operator itself entered wrongly.

WHY (2026-12-29). ``layout_tools`` only ever fills empty fields, so an offer the
Operator entered on the wrong matter could not be taken off again. This is the
one way a row is cleared, and it is runner-only: it is registered as no tool, so
the Operator's agent cannot reach it. ``tasks.negotiation.take_back`` (the task
runner) is its caller and says how SMD runs it.

A PATCH with a field's value ``null`` clears that field and changes nothing else
on the tab (proven on the test tenant)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import layout_tools as lt
from .layout_sections import negotiation_rows, negotiation_view, row_key
from .layout_shape import layout_values
from .write_record import SeatPaused


def clear_negotiation_row(
    matter_id: str,
    row: int,
    expected: dict[str, Any],
    own: Callable[[dict[str, Any]], bool],
    plaintiff_index: int | None = None,
) -> dict[str, Any]:
    """Clear the filled fields of ONE row (0 to 9) of one plaintiff's tab.

    ``expected`` is every filled field the caller read on that row, as it read them; the row must still hold
    exactly these, on the first read and again just before the write. ``own`` says whether a row's values are
    the Operator's own entry (the caller knows the form its notes take); it is asked about the values read
    here, never about ``expected``. The other rows stay where they are: none moves up.

    Returns ``cleared`` (with ``negotiation``, the tab as it now reads), ``readback_mismatch`` (``reads`` is
    what the row still showed, None when it could not be read; nothing is retried), or ``refused``
    (``reason``; nothing was written). A pause is raised, as in the other writes."""
    matter = (matter_id or "").strip()
    if not matter or not expected:
        return lt._refused("matter_id and the values the row holds are required; nothing was written")
    client = lt._client()
    found = lt._negotiation_item(client, matter, plaintiff_index)
    if found.get("status") == "refused":
        return found
    path = f"/matters/{matter}/layouts/{found['item']['id']}"
    on_row = negotiation_rows(found["values"]).get(row) or {}
    if on_row != expected:
        return lt._refused("the row does not hold the values given; nothing was written", reads=on_row)
    if not own(on_row):
        return lt._refused("the row is not an entry the Operator made; nothing was written")
    try:
        fresh = negotiation_rows(layout_values(client.get(path))).get(row) or {}
    except Exception as exc:  # noqa: BLE001 - no re-read, no write
        return lt._refused(
            f"the tab could not be re-read before writing ({exc.__class__.__name__}); nothing was written"
        )
    if fresh != expected:
        return lt._refused("the row changed while it was being taken back; nothing was written", reads=fresh)
    try:
        client.request("PATCH", path, json={"values": [{"key": row_key(row, f), "value": None} for f in expected]})
    except SeatPaused:
        raise
    except Exception as exc:  # noqa: BLE001 - what an error leaves on the row is read below, never assumed
        failed = f"{exc.__class__.__name__}: {str(exc)[:200]}"
    else:
        failed = ""
    reads: dict[str, Any] | None = None
    for wait in lt.VALUE_WAITS:
        lt.SLEEP(wait)
        try:
            after = layout_values(client.get(path))
        except Exception:  # noqa: BLE001 - a failed read-back is a mismatch, never a crash after a write
            continue
        reads = negotiation_rows(after).get(row) or {}
        if not reads:
            return {"status": "cleared", "written": True, "negotiation": negotiation_view(after)}
    if failed and reads == expected:
        return lt._refused(f"Smokeball refused the write ({failed}); the row still holds its values")
    return {"status": "readback_mismatch", "written": True, "reads": reads, **({"error": failed} if failed else {})}


__all__ = ["clear_negotiation_row"]
