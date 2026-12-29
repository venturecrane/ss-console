"""What the code on the path says of a saved litigation list's calendar, for
``calread_free.py compare``, which runs this file once under each checkout.

It imports only what both have, so it never names ``calread``. Run as a script
it prints every case's answers as JSON, WITH their words: only ``compare``,
which keeps them off the screen, may run it.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from tasks.litigation import courtdates, depos, discdetails, inventory, printpage, upcoming, upcomingpage


def _files(data: Path, mid: str) -> list[dict[str, Any]]:
    try:
        return inventory.files_of(data, mid)
    except FileNotFoundError:  # as ``upcoming.for_run`` does
        return []


def answers(data: Path, today: str, calendar: dict[str, Any]) -> list[dict[str, Any]]:
    """Per case of ``final.json``, in its order, as the list prints them with
    every kind shown: the court-date rows, the deposition rows, the flag that
    papers and calendar disagree, and how much of the calendar was read."""
    finals = json.loads((data / "final.json").read_text(encoding="utf-8"))
    saved = data / discdetails.DETAILS_NAME
    details = json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else {}
    day, out = dt.date.fromisoformat(today), []
    for m in courtdates.shown(finals, calendar, day):
        mid, cd = str(m["matter_id"]), m["court_dates"]
        m["depositions"] = depos.depositions(m, calendar.get(mid), details.get(mid), _files(data, mid), day)
        for row in m["depositions"]["rows"]:  # as ``upcoming`` puts them on the list
            row.update({f: upcoming.gate(row[f], day, ahead=f == "date_set") for f in depos.FIELDS})
        out.append(
            {
                "dates": printpage.court_rows({**m, "court_dates": {**cd, "flag": ""}}),
                "depositions": upcomingpage.depo_rows(m),
                "flag": bool(cd["flag"]),
                "calendar": "read" if cd["read"] else "partly read" if cd.get("partly_read") else "not read",
            }
        )
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    saved_calendar = json.loads((folder / courtdates.CALENDAR_NAME).read_text(encoding="utf-8"))
    print(json.dumps({"code": courtdates.__file__, "cases": answers(folder, sys.argv[2], saved_calendar)}))
