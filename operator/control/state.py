"""What the control keeps about one request, under ``<row home>/control/``. Only this module writes there, except
``supervisor/``, which the Supervisor (control/supervisor.py) lays and writes.

    outcome.json     every property's outcome and the ending: all that a caller and the Proof Bench read. A thing the
                     Supervisor found wrong has its ``cause``: "property_defect" (its property passed and should not
                     have) or "missing_property" (none covers it). ``judgment``: what it found that stopped nothing.
                     ``unable_both``: the pairs of served profile lines that cannot both be met, by entry id
    ready.json       only while the work named in it may be filed: every file's sha256 and the reply's
    ending.json      the last ending, for which attempt and which work, so asking again gives the same answer
    quotes.txt       the words an outcome rests on, one line each; outcome.json points at the line, never quotes it
    rounds.json      per finding, the attempts it was found on; and the send-backs of this request
    asks.json        per ask, its running handle, its voided answers and what it cost
    answers/         answers accepted in form, kept so an unchanged question is never paid for twice
    waits.json       per step, one mark while it cannot be done: since when, how many tries, why
    unread.json      per piece of work, the properties there was no money left to read
    sent/, sent.json the files as they were when last sent back and the findings, to see what changed since
    noes.json        what the Supervisor found wrong, read by read
    supervisor/in/   what the Supervisor is given
    supervisor/out/  what it writes
    supervisor/laid.json     for which work ``in/`` was laid, and what the answer is checked with
    supervisor/reads/<n>/    the finished papers as its read ``n`` (from 0) had them, to see what changed since
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FOLDER = "control"


@dataclass(frozen=True)
class Outcome:
    """One property's outcome, as code derived it."""

    property: str
    item: str
    outcome: str  # "pass" | "send_back" | "hold" | "not_verified" | "judgment" (the Supervisor's, told to nobody)
    by: str  # "code" | "checker" | "supervisor"
    round: int = 1
    quote: str = ""  # for the quote file only
    cause: str = ""  # of what the Supervisor found wrong: how the list let it past


def _line(lines: list[str], said: Any) -> str:
    """Puts the words in the quote file's lines; where they stand there. "" for none."""
    if not (words := " ".join(str(said or "").split())):
        return ""
    lines.append(words)
    return f"{FOLDER}/quotes.txt#{len(lines)}"


class State:
    def __init__(self, row_home: Path) -> None:
        self.home = Path(row_home) / FOLDER
        self.home.mkdir(parents=True, exist_ok=True)

    # -- one file, whole or not at all --

    def _read(self, name: str, empty: Any) -> Any:
        path = self.home / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else empty

    def _write(self, name: str, value: Any) -> None:
        self._write_text(name, json.dumps(value, indent=1, sort_keys=True) + "\n")

    def _write_text(self, name: str, text: str) -> None:
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_text(text, encoding="utf-8")
        part.replace(path)

    # -- the ending --

    def ending(self) -> dict[str, Any]:
        return self._read("ending.json", {})

    def keep_ending(self, ending: dict[str, Any]) -> None:
        self._write("ending.json", ending)

    def clear_ready(self) -> None:
        (self.home / "ready.json").unlink(missing_ok=True)

    def write_ready(self, *, ok: bool, shas: Sequence[str], reply: str, checklist: str, verdict: str) -> None:
        self._write(
            "ready.json",
            {"ok": ok, "sha256": sorted(shas), "reply_sha256": reply, "checklist": checklist, "verdict": verdict},
        )

    def write_outcome(self, head: dict[str, Any], outcomes: Sequence[Outcome]) -> None:
        """``head`` may hold the Supervisor's ``judgment``, whole: its words too go to the quote file."""
        lines: list[str] = []
        rows = [self._outcome_row(o, lines) for o in outcomes]
        judged = [
            {k: str(f.get(k) or "") for k in ("mark", "property", "cause", "kind", "file", "place")}
            | {"late": bool(f.get("late")), "evidence": _line(lines, f.get("quote")), "why": _line(lines, f.get("why"))}
            for f in head.get("judgment") or []
        ]
        self._write_text("quotes.txt", "".join(f"{line}\n" for line in lines))
        self._write("outcome.json", {**head, "judgment": judged, "properties": rows})

    @staticmethod
    def _outcome_row(o: Outcome, lines: list[str]) -> dict[str, Any]:
        return {
            "property": o.property, "item": o.item, "outcome": o.outcome, "by": o.by, "round": o.round,
            "evidence": _line(lines, o.quote), "cause": o.cause,
        }  # fmt: skip

    def add_outcomes(self, outcomes: Sequence[Outcome]) -> None:
        """What is known only after the act, beside what is there; a property told again is told once."""
        got = self._read("outcome.json", {"properties": []})
        path = self.home / "quotes.txt"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        new = {o.property for o in outcomes}
        rows = [r for r in got["properties"] if r["property"] not in new]
        rows += [self._outcome_row(o, lines) for o in outcomes]
        self._write_text("quotes.txt", "".join(f"{line}\n" for line in lines))
        self._write("outcome.json", {**got, "properties": rows})

    # -- rounds --

    def failed(self, finding: str, attempt: str) -> int:
        """On how many of the lead's attempts this finding has now been made."""
        rounds = self._read("rounds.json", {"findings": {}, "send_backs": []})
        seen = rounds["findings"].setdefault(finding, [])
        if attempt not in seen:
            seen.append(attempt)
            self._write("rounds.json", rounds)
        return len(seen)

    def send_backs(self, attempt: str = "") -> int:
        """How many times this request has been sent back, ``attempt`` now among them."""
        rounds = self._read("rounds.json", {"findings": {}, "send_backs": []})
        if attempt and attempt not in rounds["send_backs"]:
            rounds["send_backs"].append(attempt)
            self._write("rounds.json", rounds)
        return len(rounds["send_backs"])

    def reopen(self) -> None:
        """A correction came: the rounds, the waits and the last ending start afresh. Answers and spend stay."""
        self.clear_ready()
        for name in ("rounds.json", "waits.json", "ending.json"):
            (self.home / name).unlink(missing_ok=True)
        self.forget_sent()

    # -- the files as last sent back --

    @property
    def sent(self) -> Path:
        return self.home / "sent"

    def keep_sent(self, files: Iterable[tuple[str, Path]], findings: list[dict[str, Any]]) -> None:
        self.forget_sent()
        self._write("sent.json", findings)
        self.sent.mkdir()
        for name, path in files:
            shutil.copyfile(path, self.sent / Path(name).name)

    def sent_back(self) -> list[dict[str, Any]]:
        """The findings those files went back with."""
        return self._read("sent.json", [])

    def forget_sent(self) -> None:
        (self.home / "sent.json").unlink(missing_ok=True)
        shutil.rmtree(self.sent, ignore_errors=True)

    # -- asks --

    @staticmethod
    def _answer_file(ask_id: str) -> str:
        return f"answers/{hashlib.sha256(ask_id.encode()).hexdigest()}.json"

    def answer(self, ask_id: str) -> list[dict[str, Any]] | None:
        return self._read(self._answer_file(ask_id), None)

    def keep_answer(self, ask_id: str, answers: list[dict[str, Any]]) -> None:
        self._write(self._answer_file(ask_id), answers)

    def running(self, ask_id: str) -> tuple[str, float] | None:
        """The ask's handle and when it was started, while one runs."""
        got = self._read("asks.json", {}).get(ask_id) or {}
        return (got["handle"], got["at"]) if got.get("handle") else None

    def _change(self, ask_id: str, **values: Any) -> dict[str, Any]:
        asks = self._read("asks.json", {})
        entry = asks.setdefault(ask_id, {"handle": "", "at": 0.0, "voids": 0, "step": "", "usd": 0.0})
        entry.update(values)
        self._write("asks.json", asks)
        return entry

    def started(self, ask_id: str, step: str, handle: str, now: float) -> None:
        self._change(ask_id, step=step, handle=handle, at=now)

    def ended(self, ask_id: str, usd: float = 0.0) -> None:
        """The ask no longer runs, and cost this much more."""
        self._change(ask_id, handle="", usd=self._change(ask_id)["usd"] + usd)

    def voided(self, ask_id: str) -> int:
        """How many of this ask's answers have now been void."""
        return self._change(ask_id, voids=self._change(ask_id)["voids"] + 1)["voids"]

    def spent(self, step: str) -> float:
        """What this request has paid for one step, over all its rounds."""
        return sum(a["usd"] for a in self._read("asks.json", {}).values() if a["step"] == step)

    def unread(self, work: str, add: Iterable[str] = ()) -> set[str]:
        """The properties of this work there was no money to read, ``add`` now among them: once left, left."""
        kept = self._read("unread.json", {})
        now = {*kept.get(work, []), *add}
        if now != set(kept.get(work, [])):
            self._write("unread.json", {**kept, work: sorted(now)})
        return now

    # -- a step that could not be done --

    def waiting(self, step: str, work: str, now: float, why: str) -> float:
        """One more try of this step failed. Since when it has been so on this work."""
        waits = self._read("waits.json", {})
        mark = waits.get(step) or {}
        if mark.get("work") != work:
            mark = {"work": work, "since": now, "tries": 0}
        waits[step] = {**mark, "tries": mark["tries"] + 1, "why": why}
        self._write("waits.json", waits)
        return waits[step]["since"]

    def done(self, step: str) -> None:
        """The step was done; no other step's mark is touched."""
        waits = self._read("waits.json", {})
        if waits.pop(step, None) is not None:
            self._write("waits.json", waits)

    # -- the Supervisor --

    def supervisor_folder(self, side: str) -> Path:
        """``in`` or ``out``."""
        path = self.home / "supervisor" / side
        path.mkdir(parents=True, exist_ok=True)
        return path

    def noes(self) -> list[list[dict[str, Any]]]:
        """What the Supervisor found wrong on each earlier read, oldest first."""
        return [n["findings"] for n in self._read("noes.json", [])]

    def keep_no(self, work: str, findings: list[dict[str, Any]]) -> None:
        self._write("noes.json", [*self._read("noes.json", []), {"work": work, "findings": findings}])


def may_file(row_home: Path, shas: Iterable[str], reply: str) -> bool:
    """The gate: whether exactly these files and this reply, by sha256, were found ready. Nothing else is read."""
    try:
        got = json.loads((Path(row_home) / FOLDER / "ready.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(got, dict)
        and got.get("ok") is True
        and got.get("sha256") == sorted(shas)
        and got.get("reply_sha256") == reply
    )


__all__ = ["FOLDER", "Outcome", "State", "may_file"]
