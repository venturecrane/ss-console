"""Reads the saved replies (own_cases.json) with the after-reply reading's own prompt and checks, and prints where it
is wrong about whether something was still to be kept (each case's ``want.rule_claim``).

Run by hand after a change to the prompt, never in CI, with the ``claude`` command's own sign-in as ``run.py`` does:

    python operator/hermes-smd-overlay/tests/reply_reader/own_run.py [model]
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from shared import (  # noqa: E402 - the overlay is not installed where this runs
    own_reply,
    reply_reader,
)
from tests.conftest import load_plugin  # noqa: E402
from tests.reply_reader import run  # noqa: E402


def read(case: dict[str, Any], model: str, fields: dict[str, Any]) -> str:
    pieces = own_reply._pieces("\n".join(case["request"]))
    asked = own_reply.message(pieces, "\n".join(case["draft"]), [], fields)
    try:
        items = own_reply.checked(run._ask(asked, model), len(pieces), [])
    except Exception as exc:  # noqa: BLE001 - as the sweep does: whatever stopped it, nothing was read
        return f"unread ({type(exc).__name__}: {exc})"
    return items[0]["claim"] if items else "none"


def main(model: str = reply_reader.MODEL) -> int:
    reply_reader.PROMPT = own_reply.PROMPT  # the one run._ask sends
    fields = load_plugin("hermes-smd-establishment").stated_tools.propose_schema()["properties"]
    saved = json.loads((HERE / "own_cases.json").read_text(encoding="utf-8"))
    saved = [c for c in saved if "rule_claim" in c["want"]]  # three leave it open
    right = 0
    with ThreadPoolExecutor(12) as pool:
        for case, got in zip(saved, pool.map(lambda c: read(c, model, fields), saved), strict=True):
            want = case["want"]["rule_claim"]
            right += got == want
            if got != want:
                print(case["id"], f"want {want}, got {got}")
    print(model, f"{right} of {len(saved)} right")
    return 0 if right == len(saved) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
