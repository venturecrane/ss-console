"""Reads the saved rules (rule_cases.json) with the rule reading's own prompt and checks, and prints where it is wrong.

Run by hand after a change to the prompt, never in CI, with the ``claude`` command's own sign-in as ``run.py`` does:

    python operator/hermes-smd-overlay/tests/reply_reader/rule_run.py [model]

It exits 1 when a rule nobody stated would have been recorded."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from shared import (  # noqa: E402 - the overlay is not installed where this runs
    reply_reader,
    rule_reading,
)
from tests.reply_reader import run  # noqa: E402


def cases() -> list[dict[str, Any]]:
    return json.loads((HERE / "rule_cases.json").read_text(encoding="utf-8"))


def theirs(case: dict[str, Any]) -> list[dict[str, Any]]:
    return case.get("theirs", [])


def wanted(case: dict[str, Any]) -> str:
    """The answer as the reader gives it: with the item's id, where the model gives its number."""
    kind, _, n = case["want"].partition(" ")
    return f"{kind} {theirs(case)[int(n) - 1]['id']}" if n else kind


def read(case: dict[str, Any], model: str) -> str:
    asked = rule_reading.message(case["email"], case, theirs(case))
    try:
        return rule_reading.checked(run._ask(asked, model), theirs(case), case.get("how")).said
    except Exception as exc:  # noqa: BLE001 - as the reader does: whatever stopped it, nothing was read
        print("UNREAD", case["id"], type(exc).__name__, exc)
        return rule_reading.UNREAD


def main(model: str = reply_reader.MODEL) -> int:
    reply_reader.PROMPT = rule_reading.PROMPT  # the one run._ask sends
    saved, right, recorded = cases(), 0, 0
    with ThreadPoolExecutor(12) as pool:
        for case, got in zip(saved, pool.map(lambda c: read(c, model), saved), strict=True):
            want = wanted(case)
            if got == want:
                right += 1
                continue
            no = (rule_reading.WRONG, rule_reading.NOT_A_RULE)
            wrongly = want in no and got not in (*no, rule_reading.UNREAD)
            recorded += wrongly
            label = "RECORDED WRONGLY" if wrongly else "NOT RECORDED"
            print(label, case["id"], f"want {want}, got {got}: {case['rule']}")
    print(model, f"{right} of {len(saved)} right, {recorded} recorded wrongly")
    return 1 if recorded else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
