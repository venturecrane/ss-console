"""The independent reads behind the planner's decisions (packs/law_ca/work_order/set_reads.py), at the seam.

A recording runner stands in for ctx.work, and the decision (documents/sets_decided.py ``settle``) is stubbed to
the contract's own outcomes, so these tests pin which runs are paid for, on which model, with what inputs, and in
which order: read B on its own model, text only and blind to A; the tiebreak only on disagreement; a bad shape
run once more; the answer's two reads told round one's frozen cells; a dismissal's second read given the cited
page and the next and the party's name, never A's quote. Every name is invented; no paid run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from packs.law_ca.documents import sets_decided
from packs.law_ca.work_order import set_reads

PARTIES = [
    {"id": "p1", "name_as_printed": "ACME EXAMPLE CO", "roles": [{"value": "owner"}], "kind": {"value": "company"},
     "source": {"file_id": "f", "page": 1, "quote": "secret words of the papers read"}},
    {"id": "p2", "name_as_printed": "DANA SAMPLE", "roles": [], "kind": None},
]  # fmt: skip
REQUEST = "Please send RFAs to Acme and FROGs to both."
A_TABLE = {"refs": [], "cells": [{"party": "ACME EXAMPLE CO", "set": "requests_for_admission"}], "passing": []}


class Ctx:
    """The runner as set_reads sees it: work records each run (its key, model, ceiling and the files it was
    given) and answers from ``answers`` by key; keep keeps bytes by name."""

    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.answers = answers or {}
        self.runs: list[dict[str, Any]] = []
        self.kept: dict[str, bytes] = {}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        self.kept[f"{name}#{len(self.kept)}"] = data
        return {"name": name, "sha256": str(len(self.kept)).rjust(64, "0"), "size": len(data)}

    def work(self, key: str, brief: str, *, reads: list[Any], timeout_s: int, max_cost_micros: int | None = None,
             model: str | None = None) -> dict[str, Any]:  # fmt: skip
        got = [self.kept[k] for k in self.kept if any(r["sha256"] == str(list(self.kept).index(k) + 1).rjust(64, "0")
                                                       for r in reads)]  # fmt: skip
        self.runs.append({"key": key, "model": model, "ceiling": max_cost_micros, "brief": brief,
                          "names": sorted(r["name"] for r in reads), "files": got})  # fmt: skip
        return {"ok": True, "files": [{"name": "x", "sha256": "0" * 64, "size": 0}], "answer": self.answers.get(key)}

    def kept_of(self, ref: Any) -> bytes:
        return b""


@pytest.fixture(autouse=True)
def _json_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run's file is the answer its key was given (None: no usable file)."""
    monkeypatch.setattr(set_reads.common, "json_out", lambda ctx, reply, name: reply.get("answer"))


@dataclass
class Settled:
    """The contract's Decision fields a test sets: whether the reads disagreed, which to run again, the cells."""

    disagreed: bool = False
    again: tuple[int, ...] = ()
    agreed: dict[tuple[str, str], str] = field(default_factory=dict)
    open: frozenset[tuple[str, str]] = frozenset()
    gaps: list[Any] = field(default_factory=list)


def _settle(monkeypatch: pytest.MonkeyPatch, *outcomes: Settled) -> list[dict[str, Any]]:
    """settle stubbed to give ``outcomes`` in turn (the last one after them); each call recorded."""
    calls: list[dict[str, Any]] = []

    def settle(reads: list[Any], words: Any, parties: Any, defaults: Any, frozen: Any = None, open: Any = None,
               stated: Any = None) -> Any:  # fmt: skip
        calls.append({"reads": list(reads), "words": words, "frozen": frozen, "open": open, "stated": stated})
        return outcomes[min(len(calls), len(outcomes)) - 1]

    monkeypatch.setattr(sets_decided, "settle", settle)
    monkeypatch.setattr(sets_decided, "stored", lambda d: {"frozen": sorted(map(list, d.agreed)), "open": []})

    def restored(saved: Any) -> Any:
        if not saved:
            return {}, None
        return {tuple(k): "made:named" for k in saved["frozen"]}, frozenset()

    monkeypatch.setattr(sets_decided, "restored", restored)
    return calls


def _decide(ctx: Ctx, briefs: str = "v5", **more: Any) -> Any:
    return set_reads.decide(ctx, briefs=briefs, read_a=A_TABLE, request=REQUEST, parties=PARTIES,
                            set_types=("requests_for_admission", "form_interrogatories"),
                            defaults=("requests_for_admission",), **more)  # fmt: skip


def test_read_b_runs_on_its_own_model_text_only_blind_to_a_and_no_tiebreak_when_they_agree(monkeypatch) -> None:
    """FALSIFIER: give B the papers read's table, or the pages, and it is not independent; run C every time and
    each request pays for a third read."""
    calls = _settle(monkeypatch, Settled())
    ctx = Ctx({set_reads.B: {"cells": []}})
    _decide(ctx)
    assert [r["key"] for r in ctx.runs] == [set_reads.B]
    run = ctx.runs[0]
    assert run["model"] == set_reads.B_MODEL and run["ceiling"] == 250_000
    assert run["names"] == ["parties.json", "request.txt"]  # text only: no pages, no file of the papers read
    given = b"".join(run["files"]).decode()
    assert REQUEST in given and "secret words of the papers read" not in given and "cells" not in given
    assert json.loads(next(f for f in run["files"] if f.startswith(b"["))) == [
        {"name": "ACME EXAMPLE CO", "kind": "company", "roles": ["owner"]},
        {"name": "DANA SAMPLE", "kind": None, "roles": []},
    ]
    assert "{set_types}" not in run["brief"] and '"requests_for_admission" | "form_interrogatories"' in run["brief"]
    assert calls[0]["reads"] == [A_TABLE, {"cells": []}] and calls[0]["frozen"] is None


def test_a_disagreement_runs_the_tiebreak_once_on_opus_and_settles_on_three_reads(monkeypatch) -> None:
    calls = _settle(monkeypatch, Settled(disagreed=True), Settled())
    ctx = Ctx({set_reads.B: {"b": 1}, set_reads.C: {"c": 1}})
    _decide(ctx)
    assert [r["key"] for r in ctx.runs] == [set_reads.B, set_reads.C]
    assert ctx.runs[1]["model"] == set_reads.OPUS and ctx.runs[1]["ceiling"] == 500_000
    assert ctx.runs[1]["names"] == ["parties.json", "request.txt"]  # blind to both
    assert calls[-1]["reads"] == [A_TABLE, {"b": 1}, {"c": 1}]


def test_a_bad_shape_runs_that_read_once_more_never_the_firm(monkeypatch) -> None:
    calls = _settle(monkeypatch, Settled(again=(1,)), Settled())
    ctx = Ctx({set_reads.B: None, f"{set_reads.B}:again": {"b": 2}})
    _decide(ctx)
    assert [r["key"] for r in ctx.runs] == [set_reads.B, f"{set_reads.B}:again"]
    assert ctx.runs[1]["model"] == set_reads.B_MODEL and calls[-1]["reads"] == [A_TABLE, {"b": 2}]


def test_a_job_indexed_on_brief_v4_has_the_text_stand_in_read_for_a(monkeypatch) -> None:
    """A variation the fix was not built from: a v6 job's papers read has no table; its sets part is ignored."""
    calls = _settle(monkeypatch, Settled())
    ctx = Ctx({set_reads.STAND_IN: {"a": 1}, set_reads.B: {"b": 1}})
    _decide(ctx, briefs="v4")
    assert [(r["key"], r["model"]) for r in ctx.runs] == [(set_reads.STAND_IN, set_reads.OPUS),
                                                          (set_reads.B, set_reads.B_MODEL)]  # fmt: skip
    assert calls[0]["reads"] == [{"a": 1}, {"b": 1}]


def test_the_answer_round_freezes_round_ones_agreed_cells_and_reads_only_request_and_answer(monkeypatch) -> None:
    """The papers read is never paid again; round one replays (same keys); the answer's two reads are told the
    frozen cells and decide only the open ones."""
    one = Settled(agreed={("p1", "requests_for_admission"): "made:named"})
    calls = _settle(monkeypatch, one, Settled())
    ctx = Ctx({set_reads.B: {"b": 1}, set_reads.ANSWER_A: {"aa": 1}, set_reads.ANSWER_B: {"ab": 1}})
    _decide(ctx, answer="FROGs for Dana only.")
    assert [r["key"] for r in ctx.runs] == [set_reads.B, set_reads.ANSWER_A, set_reads.ANSWER_B]
    assert [r["model"] for r in ctx.runs[1:]] == [set_reads.OPUS, set_reads.B_MODEL]
    assert [r["ceiling"] for r in ctx.runs[1:]] == [500_000, 250_000]
    answer_run = ctx.runs[1]
    assert answer_run["names"] == ["parties.json", "request.txt", "settled.json"]
    text = b"".join(answer_run["files"]).decode()
    assert REQUEST in text and set_reads.ANSWER_HEAD in text and "FROGs for Dana only." in text
    assert '"party": "ACME EXAMPLE CO"' in text  # the frozen cell, by its printed name
    assert calls[-1]["words"] == (REQUEST, "FROGs for Dana only.")
    assert calls[-1]["frozen"] == {("p1", "requests_for_admission"): "made:named"}


@pytest.mark.parametrize("why", [{"briefs": "v4"}, {"fresh": True}])
def test_with_no_round_one_behind_the_question_every_cell_is_open(monkeypatch, why: dict[str, Any]) -> None:
    """A v6 job waiting on set_unclear, or a reply's own question: no round one is run or replayed."""
    calls = _settle(monkeypatch, Settled())
    briefs = why.get("briefs", "v5")
    ctx = Ctx({set_reads.ANSWER_A: {"aa": 1}, set_reads.ANSWER_B: {"ab": 1}})
    _decide(ctx, briefs=briefs, answer="Both.", fresh=why.get("fresh", False))
    assert [r["key"] for r in ctx.runs] == [set_reads.ANSWER_A, set_reads.ANSWER_B]
    assert calls[-1]["frozen"] == {} and calls[-1]["open"] is None


def test_a_dismissals_second_read_gets_the_cited_page_and_the_next_and_the_name_never_as_quote() -> None:
    pages = {"d1": ["ORDER ON MOTION", "The motion to dismiss DANA SAMPLE is DENIED.", "Signed, Judge", "later"]}
    claim = {"name": "DANA SAMPLE", "reason": "dismissed", "file_id": "d1", "page": 2,
             "quote": "A'S OWN QUOTE dismiss DANA SAMPLE"}  # fmt: skip
    doe = {"name": "DOE 3", "reason": "dismissed", "file_id": "d1", "page": 1, "quote": "x"}
    far = {"name": "LEE EXAMPLE", "reason": "dismissal_unfiled", "file_id": "nowhere", "page": 1, "quote": "x"}
    answer = {"excluded": [claim, doe, far, {"name": "ACME EXAMPLE CO", "reason": "our_client"}]}
    second = {"quote": None, "act": "none"}
    ctx = Ctx({f"{set_reads.DISMISSAL}:1": second})
    got = set_reads.dismissal_reads(ctx, answer, pages)  # type: ignore[arg-type]
    assert got == {"DANA SAMPLE": second, "LEE EXAMPLE": None}  # no Doe read; a page code never opened: none
    (run,) = ctx.runs
    assert run["model"] == set_reads.B_MODEL and run["ceiling"] == 250_000
    given = b"\n".join(run["files"]).decode()
    assert "The motion to dismiss DANA SAMPLE is DENIED.\fSigned, Judge" in given and "later" not in given
    assert "ORDER ON MOTION" not in given and "A'S OWN QUOTE" not in given and "DANA SAMPLE" in given
    assert json.loads(next(f for f in run["files"] if f.startswith(b"{"))) == {"file_id": "d1", "pages": [2, 3]}


def test_no_claim_no_second_read_and_past_the_cap_none() -> None:
    assert set_reads.dismissal_reads(Ctx(), {"excluded": []}, {}) == {}  # type: ignore[arg-type]
    many = [{"name": f"PARTY {i}", "reason": "dismissed", "file_id": "d", "page": 1, "quote": "x"} for i in range(8)]
    ctx = Ctx()
    got = set_reads.dismissal_reads(ctx, {"excluded": many}, {"d": ["page"]})  # type: ignore[arg-type]
    assert len(ctx.runs) == set_reads.MAX_DISMISSALS and set(got) == {f"PARTY {i}" for i in range(6)}


def test_the_stated_count_goes_to_round_one_only_rebuilt_or_not(monkeypatch) -> None:
    """The request's stated number of parties is round one's check (sets_decided ``settle``: a count the reads do
    not match leaves every cell open); the answer round, which decides the open cells, is not held to it."""
    calls = _settle(monkeypatch, Settled())
    _decide(Ctx({set_reads.B: {"b": 1}}), stated=2)
    assert [c["stated"] for c in calls] == [2]
    calls.clear()
    _decide(Ctx({set_reads.B: {"b": 1}, set_reads.ANSWER_A: {"a": 1}, set_reads.ANSWER_B: {"b": 1}}), stated=2,
            answer="Alpha and Gamma.")  # fmt: skip
    assert [c["stated"] for c in calls] == [2, None]  # round one rebuilt with it; the answer round without
