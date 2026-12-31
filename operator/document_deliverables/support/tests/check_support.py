"""Shared fakes for the checking agent's tests (check_agent.py): a fake checker model, a fake confirming reader, and
a row home laid out as result_verify's tests lay it out. No network, no model. Every name, amount, date, file and
token here is invented."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import models as model_table
from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import check_agent, check_call, check_questions, rehearse_seat, verify_reader
from document_deliverables.support.check_questions import Unit
from document_deliverables.support.result_check import File, prepared
from document_deliverables.support.result_cites import Saved
from document_deliverables.support.verify_reader import Verdict

MODELS = {
    "check:facts": "checker-x",
    "check:structure": "reader-s",
    "check:reply": "reader-r",
    "verify:a": "confirmer-y",
    "verify:b": "other-z",
}
_LINE = re.compile(r"^\[(\d+)\] \([^)]*\) (.*)$", re.M)


def numbered(unit_text: str) -> dict[int, str]:
    return {int(m.group(1)): m.group(2) for m in _LINE.finditer(unit_text)}


class Model:
    """A fake checker: ``rule(unit, round) -> dict`` (the answer) or a str (sent as it is); every call recorded;
    ``down`` raises Unavailable. The rule alone answers every unit, planted copies too; with ``catches`` a facts
    planted copy's planted sentences are flagged besides (a test of something else that is not to be held by
    check_tally ``proven``)."""

    def __init__(self, rule: Any = None, *, down: Any = False, catches: bool = False) -> None:
        self.rule = rule or (lambda unit, r: {"findings": [], "asks": []})
        self.down, self.calls, self.catches = down, [], catches

    def __call__(self, unit: Unit, question: Any, *, model: str, home: Path, prefix: str = "", render: Any = None,
                 client: Any = None) -> str:  # fmt: skip
        self.calls.append((model, unit.key, unit.text, [m.label for m in unit.material], prefix))
        if self.down:
            raise verify_reader.Unavailable("unreachable", permanent=self.down == "for good")
        got = self.rule(unit, 2 if ":r2" in unit.key else 1)
        if self.catches and isinstance(got, dict) and question.proof and "planted" in unit.context:
            have = {f.get("n") for f in got.get("findings") or []}
            more = [
                {"n": n, "verdict": "unsupported", "what": "other"} for n in unit.context["planted"] if n not in have
            ]
            got = {**got, "findings": [*(got.get("findings") or []), *more]}
        return got if isinstance(got, str) else json.dumps(got)


class Confirm:
    """A fake single-page reader for the confirming read: ``verdict(statement, page)``."""

    def __init__(self, verdict: Any = "differs") -> None:
        self.verdict, self.calls = verdict, []

    def __call__(self, page: str, statements: list[str], before: list[str], *, model: str, home: Path,
                 client: Any = None, picture: str | None = None, layer: str = "") -> list[Verdict]:  # fmt: skip
        self.calls.append((model, page, list(statements), picture))
        self.layers = [*getattr(self, "layers", []), layer]
        v = self.verdict(statements[0], page) if callable(self.verdict) else self.verdict
        return [Verdict(str(v), "amount")]


def wrong_on(word: str, file: str, page: int, prints: str, what: str = "amount") -> Any:
    """A checker that finds the sentence holding ``word`` wrong on (file, page), printing ``prints``."""

    def rule(unit: Unit, _r: int) -> dict[str, Any]:
        found = [{"n": n, "verdict": "wrong", "what": what, "file": file, "page": page, "prints": prints,
                  "has": "another role"} for n, t in numbered(unit.text).items() if word in t]  # fmt: skip
        return {"findings": found, "asks": []}

    return rule


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Confirm:
    """The switch on for the agent, the models named here, every call priced at a cent, a confirming reader that
    answers ``differs``."""
    monkeypatch.delenv(rehearse_seat.ENV, raising=False)
    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: check_questions.AGENT)
    monkeypatch.setattr(model_table, "of", lambda k: MODELS[k])
    monkeypatch.setattr(check_call, "project", lambda *a, **k: 0.01)
    monkeypatch.setattr(verify_reader, "project", lambda *a, **k: 0.001)
    confirm = Confirm()
    monkeypatch.setattr(verify_reader, "read", confirm)
    return confirm


def home_of(tmp_path: Path, pages: dict[str, list[str]], request: str = "") -> Path:
    home = tmp_path / "workrunner" / "owed-7"
    (home / "prepared" / "text").mkdir(parents=True)
    files = []
    for i, (name, texts) in enumerate(pages.items()):
        body = "".join(f"=== {name} | page {n} ===\n{t}\n" for n, t in enumerate(texts, 1))
        (home / "prepared" / "text" / f"f{i}.txt").write_text(body, encoding="utf-8")
        files.append({"name": name, "file_id": f"id-{i}", "sha256": "0" * 64, "pages": len(texts), "kind": "pdf",
                      "read": list(range(1, len(texts) + 1)), "no_text": [], "text": f"text/f{i}.txt",
                      "walled": False})  # fmt: skip
    (home / "prepared" / "index.json").write_text(json.dumps({"matter": "m-1", "files": files, "pages_read": {}}))
    (home / "prepared" / "READY").touch()
    (home / "cap_usd").write_text("50")
    if request:
        (home / "inputs" / "request").mkdir(parents=True)
        (home / "inputs" / "request" / "thread.txt").write_text(request, encoding="utf-8")
    return home


def doc(*lines: str) -> bytes:
    return docs.docx("".join(docs.para(docs.run(x)) for x in lines))


def file_of(data: bytes, name: str = "Letter.docx", base: bytes | None = None) -> File:
    return File("/staged/" + name, data, name, file_id="fid-9" if base else "", base=base)


def run(home: Path, files: list[File], model: Model, good: dict[str, list[Any]] | None = None, **kw: Any
        ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    saved = Saved(home, prepared(home))
    row = {
        "id": "owed-7",
        "envelope": {"work_kind": kw.pop("work_kind", "medchron")},
    }  # no amount-source rule, as a chronology
    row |= kw.pop("row", {})
    return check_agent.check(home, row, kw.pop("result", {}), files, saved, good or {}, kw.pop("bases", {}), replay=kw.pop("replay", False),
                             call=model, **kw)  # fmt: skip


def bill(amount: str, file: str, page: int) -> dict[str, Any]:
    return {"amount": amount, "file": file, "page": page, "quote": amount}


def claim(text: str, file: str, page: int) -> dict[str, Any]:
    return {"text": text, "file": file, "page": page, "quote": text}
