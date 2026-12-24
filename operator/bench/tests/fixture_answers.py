"""The saved answers of the invented cases, each under the id of the ask it answers.

An ask's id is a hash of everything the ask holds, so it changes with a brief, a form or an email's words, and a saved
answer is then no longer found. A control case therefore says of each answer in ``stub.verdicts`` which step asked for
it (``step``), in the order that step asks; the ids are found by running the case on the real control and are written by

    python -m bench.tests.fixture_answers        (from operator/)

Run it after a change to an ask, and read the diff: only ids may change, and only of the asks that were changed.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from bench.case import Case, load_case, read_json
from bench.run import How, run_case
from bench.slots import Slot, load

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
_UNSAVED = "no_saved_answer:"


class Unfit(RuntimeError):
    """The case's answers are not the ones its control asks for."""


def cases() -> list[Path]:
    return sorted(p.parent for p in FIXTURES.glob("*/case.json"))


def loaded(folder: Path) -> Case:
    """The case held to its own expectations; whether they are its slot's is for the bench to say."""
    name, some = str(read_json(folder / "case.json")["slot"]), next(s for s in load() if s.klass == "control")
    slot: Slot = replace(some, slot=name, expect={}, case=None)
    return load_case(folder, {name: slot})


def answered(folder: Path) -> dict[str, Any]:
    """The case as its file should be: every saved answer under the id its ask has now."""
    raw = read_json(folder / "case.json")
    waiting = [{**v, "ask_id": ""} for v in raw["stub"]["verdicts"] or []]
    with tempfile.TemporaryDirectory(prefix="fixture-") as made:
        copy = Path(made) / folder.name
        shutil.copytree(folder, copy)
        for step, ask_id in _asked(copy, raw, waiting):
            unused = next((v for v in waiting if v["step"] == step and not v["ask_id"]), None)
            if unused is None:
                raise Unfit(f"{folder.name}: the control asks step {step} once more than the case has answers for")
            unused["ask_id"] = ask_id
    if left := [v["step"] for v in waiting if not v["ask_id"]]:
        raise Unfit(f"{folder.name}: the control never asked for {', '.join(left)}")
    raw["stub"]["verdicts"] = waiting
    return raw


def _asked(copy: Path, raw: dict[str, Any], waiting: list[dict[str, Any]]) -> Iterator[tuple[str, str]]:
    """Each ask the case has no answer under yet, one run of it at a time."""
    while True:
        known = [v for v in waiting if v["ask_id"]]
        (copy / "case.json").write_text(json.dumps(raw | {"stub": raw["stub"] | {"verdicts": known}}))
        verdict, why = run_case(loaded(copy), How())
        if verdict != "void" or not why.startswith(_UNSAVED):
            return
        step, _, ask_id = why.split(",")[0].removeprefix(_UNSAVED).partition(":")
        yield step, ask_id


def main() -> None:
    for folder in cases():
        path = folder / "case.json"
        path.write_text(json.dumps(answered(folder), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
