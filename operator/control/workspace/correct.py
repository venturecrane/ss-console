"""SMD's word on something already delivered, put on the seat's record of that request; run as ``ops-correct``.

    ops-correct <request id> --text-file F --seat-app <app>

The text goes to the seat as it is and to nobody else. What is done about it is the seat's to begin: it offers the
workspace a request of its own, and the same text sent twice for one request is one correction there.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from control.workspace.seat import Call, Seat, real

OPERATOR = Path(__file__).resolve().parents[2]


def main(argv: Sequence[str] | None = None, reach: Callable[[str], Call] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ops-correct", description="Tell the seat what was wrong with delivered work.")
    ap.add_argument("request_id")
    ap.add_argument("--text-file", required=True, type=Path)
    ap.add_argument("--seat-app", required=True)
    args = ap.parse_args(argv)
    text = args.text_file.read_text(encoding="utf-8")
    if not text.strip():
        print("not sent: the file is empty")
        return 2
    call = reach(args.seat_app) if reach else real(args.seat_app, OPERATOR.parent, lambda _line: None)
    got = Seat(call).correct(args.request_id, text)
    if not got.get("ok"):
        print(f"not taken: {got.get('error')}")
        return 1
    print(f"on record: {got.get('request_id') or 'it waits for the request to close'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

__all__ = ["main"]
