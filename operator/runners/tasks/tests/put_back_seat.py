"""One slot of test_negotiation_put_back.py, run as a program in the interpreter of the tree that holds a release: that
release's own plan and writer, over its own made-up seat (its tests' ``negotiation_ws_kit``) and a state folder the
slots before it left, whichever release worked them. Every name, amount and sentence is invented.

stdin ``{"state": <folder>, "files": [{"id", "name", "words", "sent", "saved", "stamp"?}], "looked": {id: answer},
"offer": {"cites": [ids], "date"} | null}``. The offer is given as every reader's, its papers those of ``cites`` the
plan puts in front of them."""

from __future__ import annotations

import contextlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import negotiation_ws_kit as kit
import pytest
from old_seat_seat import MAY_WRITE, Out  # pyright: ignore[reportMissingImports] - on the PYTHONPATH its test gives
from operator_connector_sdk import seat_limit
from tasks.negotiation import view

OFFER = "We are authorized to offer $15,000 to resolve all claims."


def _slot(seat: Any, ask: dict[str, Any], out: Out) -> dict[str, Any]:
    seat.sb.matter(kit.M1, "915260")
    seat.sb.tabs[kit.M1][0] |= {  # a tab the firm keeps itself: nothing is entered on it
        "rows": {0: {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}},
        "details": "Ours.",
    }
    for f in ask["files"]:
        saved = f"2026-10-{f['saved']:02d}T18:00:00Z"
        seat.sb.add_file(f["id"], f["name"], kit.carrier_email(f["words"], f["sent"]), saved, mid=kit.M1)
        if f.get("stamp"):
            seat.sb.files[kit.M1][-1]["modified"] = f"2026-10-{f['stamp']:02d}T18:00:00Z"
    task = seat.submit()
    seat.take(task)
    plan = seat.plan(task, out)
    new = [d["file_id"] for d in plan["documents"]]
    shown = {*new, *(d["file_id"] for d in plan["earlier"])}
    shown |= {d["file_id"] for d in plan.get("back", []) if any(ask["looked"].get(w) for w in d["when"])}
    lists, offer = kit.both(), ask["offer"]
    if offer and (cites := [fid for fid in offer["cites"] if fid in shown]):
        lists = kit.both(kit.event([(fid, 0) for fid in cites], OFFER, "offer", 15_000, offer["date"]))
    asked = {d["file_id"] for d in [*plan["emails"], *(b for b in plan.get("back", []) if "look" in b)]}
    record = {**seat.record(task, plan, lists), "looked": {k: v for k, v in ask["looked"].items() if k in asked}}
    code, done = seat.enter(task, record, out)
    assert code == 0, done
    return {"new": new, "shown": sorted(shown), "firm": len(seat.notices(task)), "smd": len(seat.client.alerts)}


def main() -> None:
    ask, out = json.load(sys.stdin), Out()
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
        here = Path(tmp)
        (here / "limit.yaml").write_text(MAY_WRITE)
        patch.setattr(seat_limit, "SETTINGS", str(here / "limit.yaml"))
        patch.setattr(view, "today", lambda: "2026-10-20")
        (here / "state").symlink_to(ask["state"])
        with contextlib.redirect_stdout(out.text):
            said = _slot(kit.Seat(here, patch), ask, out)
    print(json.dumps({"at": view.__file__, "said": said}))


if __name__ == "__main__":
    main()
