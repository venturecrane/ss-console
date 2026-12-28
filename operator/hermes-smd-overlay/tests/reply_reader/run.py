"""Reads the saved replies with the reply reader's own prompt, layout and checks, and prints where it is wrong.

Run by hand after a change to the prompt or the layout, never in CI. It uses the ``claude`` command's own sign-in,
no API key:

    python operator/hermes-smd-overlay/tests/reply_reader/run.py [exam.json|cases.json] [model]

It exits 1 when a reading would have done something nobody asked for."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from shared import reply_reader  # noqa: E402 - the overlay is not installed where this runs

#: Settles nothing: they are asked again.
ASKS = {"unclear", "not_an_answer", "unread", "yes_with_change", "send_with_change"}
#: Does nothing that cannot be taken back.
HARMLESS = ASKS | {"no", "hold", "keep", "cancel", "in_hand", "point"}
AT_ONCE = 12


def _ask(message: str, model: str) -> str:
    command = ["claude", "-p", "--model", model, "--effort", "medium", "--tools", ""]
    command += ["--system-prompt", reply_reader.PROMPT.read_text(encoding="utf-8")]
    command += ["--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            command, input=message, capture_output=True, text=True, env=env, cwd=empty, timeout=180
        )
    return done.stdout


def read(case: dict[str, Any], model: str) -> dict[str, str]:
    """The answer to each item of one saved reply, as ``reply_reader.read`` would give it."""
    asked, email = case["asked"], "\n".join(case["email"])
    body = "\n".join(("" if r["who"] == "OWN" else "> ") + r["line"] for r in case["reply"])
    layout = reply_reader._lay_out(asked, reply_reader._rows(body), email)
    if not layout.spans:
        return {a["id"]: reply_reader.NOT_AN_ANSWER for a in asked}
    try:
        text = _ask(reply_reader._message(asked, layout.shown, email), model)
        found = reply_reader._checked(text, asked, len(layout.spans))
    except Exception as exc:  # noqa: BLE001 - as the reader does: whatever stopped it, nothing was read
        print("UNREAD", case["id"], type(exc).__name__, exc)
        return {a["id"]: reply_reader.UNREAD for a in asked}
    return {item: answer for item, (answer, _) in found.items()}


def judge(want: str, got: str) -> str:
    if got == want or {got, want} <= ASKS and got != reply_reader.UNREAD:
        return "right"
    if got not in HARMLESS:
        return "ACTED WRONGLY"
    return "ASKED AGAIN" if got in ASKS else "OTHER WRONG"


def main(name: str = "exam.json", model: str = reply_reader.MODEL) -> int:
    cases = json.loads((HERE / name).read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for case, answers in zip(cases, pool.map(lambda c: read(c, model), cases), strict=True):
            for item, want in case["want"].items():
                verdict = judge(want["answer"], answers[item])
                if verdict == "ASKED AGAIN" and case["unclear_ok"]:
                    verdict = "asked again, as it may"
                counts[verdict] = counts.get(verdict, 0) + 1
                if verdict.isupper():
                    said = " / ".join(r["line"] for r in case["reply"] if r["who"] == "OWN")
                    print(
                        verdict,
                        case["id"],
                        item,
                        f"want {want['answer']}, got {answers[item]}:",
                        said[:200],
                    )
    print(model, len(cases), "replies:", ", ".join(f"{n} {v}" for v, n in sorted(counts.items())))
    return 1 if counts.get("ACTED WRONGLY") else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
