"""A matter's earlier emails nobody ever looked at, asked about in the same run that reads the matter, and what moved
money put in front of its readers (packs/law_ca/negotiation/task.py ``documents_step``/``read_step``/``stage_step``,
sift.py ``asked``, batches.py ``joined``). Made-up documents only; the money is built from the estimates, never typed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.api import Done, Retry
from document_deliverables.runs.core import declaration
from document_deliverables.runs.ports.model import ModelReply
from packs.law_ca.negotiation import batches, sift, task
from packs.law_ca.tests.test_negotiation_batches import KIND, MARK, NO_LISTS, Ctx, _body, _cost, _doc, _emails, _long

ROOT = Path(__file__).resolve().parents[3]
#: In an email's text, the look answers that it moves money.
MOVES = "MOVES"


def _card() -> dict[str, float]:
    """The price table's row of the model the readers run on, in micros a token."""
    table = json.loads((ROOT / "adapter" / "cost_telemetry" / "anthropic_pricing.json").read_text())
    (model,) = [s.model for s in declaration.load(KIND / "kind.toml").steps if s.id == "read"]
    row = table["models"][model]
    return {"in": row["input_per_million_cents"] / 100, "out": row["output_per_million_cents"] / 100,
            "write": table["_meta"]["multipliers"]["cache_write_5m"]}  # fmt: skip


CARD = _card()
#: The day's money when it is no part of a test.
PLENTY = 7_000_000


def _saved(fid: str, day: int, mid: str = "m-1", bodies: Any = ("x",)) -> dict[str, Any]:
    """An earlier paper, saved on the day."""
    return {**_doc(fid, list(bodies), mid, earlier=True), "saved": f"2026-11-{day:02d}"}


def _back(fid: str, day: int = 1, mid: str = "m-1", moves: bool = True, bodies: Any = (MARK,)) -> dict[str, Any]:
    """An earlier email nobody looked at, as the seat's plan gives it."""
    look = f"{fid} {MOVES if moves else 'nothing'}"
    return {**_saved(fid, day, mid, bodies), "when": [fid], "look": look}


def _beside(fid: str, when: list[str], day: int = 1, mid: str = "m-1") -> dict[str, Any]:
    """A short paper saved beside earlier emails: never asked about."""
    return {**_saved(fid, day, mid, (MARK,)), "when": when}


class Run(Ctx):
    """A run with earlier emails to ask about. A call made once is settled: made again, it is the same answer and is
    not paid for (``paid``), and asked anything else under its key, it is the failure it would be."""

    def __init__(self, tmp: Path, docs: list[dict[str, Any]], back: Any = None, look_left: Any = PLENTY, **kw: Any):
        super().__init__(tmp, docs, **kw)
        laid = json.loads((tmp / "documents.json").read_text())
        laid |= {"back": back, "look_left_micros": look_left} if back is not None else {}
        (tmp / "documents.json").write_text(json.dumps(laid))
        self.paid: list[str] = []
        self.settled: dict[str, tuple[str, ModelReply]] = {}
        self.seen: dict[str, list[dict[str, Any]]] = {}
        self.silent: set[str] = set()
        #: Pause once this many calls are paid.
        self.pause_at: int | None = None
        self.look_cost = 500
        #: Every look costs the most its calls may: a token a byte, each answer cut off at its limit.
        self.greedy = False

    def should_pause(self) -> bool:
        return self.pause_at is not None and len(self.paid) >= self.pause_at

    def model(self, key: str, request: dict[str, Any]) -> ModelReply:
        said = json.dumps(request, sort_keys=True)
        if key not in self.settled:
            self.paid.append(key)
            self.settled[key] = (said, self._answer(key, request))
        assert self.settled[key][0] == said, f"{key} was paid for with another request"
        return self.settled[key][1]

    def _answer(self, key: str, request: dict[str, Any]) -> ModelReply:
        blocks = [b["text"].partition("\n")[::2] for b in request["messages"][0]["content"]]
        files = {n.removeprefix("=== inputs/").removesuffix(" ==="): t for n, t in blocks}
        if self.greedy and key.startswith(sift.KEY):
            return self._most(key, request, json.loads(files[sift.EMAILS]))
        if not key.startswith(sift.KEY):
            self.seen[key] = json.loads(files["index.json"])
            return super().model(key, request)
        asked = json.loads(files[sift.EMAILS])
        self.asked += asked
        said = {"emails": [{"n": e["n"], "moves": MOVES in e["email"]} for e in asked]}
        reply = {"error": "OverloadedError"} if key in self.silent else {"json": said, "stop_reason": "end_turn"}
        return ModelReply(content=reply, cost_micros=self.look_cost)

    def _most(self, key: str, request: dict[str, Any], asked: list[dict[str, Any]]) -> ModelReply:
        said = request["system"] + "".join(b["text"] for b in request["messages"][0]["content"])
        cost = len(said.encode()) * CARD["in"] * CARD["write"] + request["max_tokens"] * CARD["out"]
        if not key.endswith(":long"):
            return ModelReply(content={"json": None, "stop_reason": "max_tokens"}, cost_micros=int(cost))
        answers = {"emails": [{"n": e["n"], "moves": MOVES in e["email"]} for e in asked]}
        return ModelReply(content={"json": answers, "stop_reason": "max_tokens"}, cost_micros=int(cost))


def _run(ctx: Run) -> dict[str, Any]:
    for step in ("documents", "read", "stage"):
        got = task.run_step(step, ctx)  # type: ignore[arg-type]
        assert isinstance(got, Done), got
        ctx.results[step] = json.loads(json.dumps(got.result))  # as the runner saves it
    return ctx.results["effect"]


def _read(ctx: Run, mid: str = "m-1") -> list[str]:
    """The file ids one reader was given for a matter, in order."""
    every = [*ctx.results["documents"]["batches"], *({"index": i} for i in ctx.results["read"]["built"])]
    return [e["file_id"] for b in every for e in b["index"] if e["matter"] == mid]


def _sources(record: dict[str, Any], mid: str) -> list[str]:
    (m,) = [m for m in record["matters"] if m["matter"] == mid]
    assert len(m["reads"]) == 2 and m["reads"][0] == m["reads"][1]
    return [s["file"] for e in m["reads"][0]["events"] for s in e["sources"]]


# -- the same run ------------------------------------------------------------------------------------------------------


def test_an_earlier_email_that_moves_money_is_read_with_its_matter_in_the_same_run_and_can_be_cited(
    tmp_path: Path,
) -> None:
    """FALSIFIER: batch the matter before the look answers, and the email that sent our figure is not in front of the
    readers; or lose its file id, and what they quote of it names nothing."""
    back = [_back("sent", 9), _back("chat", 8, moves=False), _beside("release", ["chat", "sent"], 9),
            _beside("menu", ["chat"], 8)]  # fmt: skip
    ctx = Run(tmp_path, [_doc("new", ["see below"]), _saved("old", 3)], back)
    record = _run(ctx)
    assert ctx.paid == ["look:1", "read:1:1", "read:2:1"]
    assert _read(ctx) == ["new", "sent", "release", "old"]  # a no, and a paper beside it alone, are not read
    assert [(e["doc"], e.get("earlier")) for e in ctx.seen["read:1:1"]] == [(1, None), (2, True), (3, True), (4, True)]
    assert _sources(record, "m-1") == ["sent", "release"]
    assert record["looked"] == {"sent": True, "chat": False} and record["look_micros"] == 500
    assert record["documents"] == [{"file_id": "new", "sha256": "new"}]  # an earlier paper is never new


def test_earlier_emails_that_move_nothing_leave_the_matter_read_as_it_was(tmp_path: Path) -> None:
    docs = [_doc("new", [MARK]), _saved("old", 3)]
    plain, asked = Run(tmp_path / "a", docs), Run(tmp_path / "b", docs, [_back("e1", moves=False), _back("e2", moves=False)])  # fmt: skip
    was, got = _run(plain), _run(asked)
    assert {k: got[k] for k in was} == was and got["looked"] == {"e1": False, "e2": False}
    assert asked.settled["read:1:1"][0] == plain.settled["read:1:1"][0]  # the very same request


def test_an_earlier_email_the_look_gave_no_answer_for_is_not_read_and_the_matter_is(tmp_path: Path) -> None:
    ctx = Run(tmp_path, [_doc("new", [MARK])], [_back("e1")])
    ctx.silent = {"look:1"}
    record = _run(ctx)
    assert record["looked"] == {"e1": None} and _read(ctx) == ["new"] and _sources(record, "m-1") == ["new"]


def test_matters_with_and_without_earlier_emails_each_keep_their_own_papers(tmp_path: Path) -> None:
    """The one the design was not built from: three matters, the middle one alone with nothing to ask, the last read
    over several calls, a paper beside an email of its own matter only."""
    long = [f"{n} {_body(batches.LONG - 200)}" for n in range(60)]
    docs = [_doc("a", ["x"], "m-a"), _doc("b", [MARK], "m-b"), _doc("c", long, "m-c"), _saved("c-old", 2, "m-c")]
    back = [_back("a1", 5, "m-a"), _back("c1", 6, "m-c", moves=False), _back("c2", 4, "m-c"), _beside("c3", ["c2"], 4, "m-c")]  # fmt: skip
    ctx = Run(tmp_path, docs, back)
    record = _run(ctx)
    assert _read(ctx, "m-a") == ["a", "a1"] and _read(ctx, "m-b") == ["b"]
    # c alone fills a call: with nothing moved about it, it has no room for an earlier paper, and is read all the same.
    assert set(_read(ctx, "m-c")) == {"c"}
    assert {m["matter"] for m in record["matters"]} == {"m-a", "m-b", "m-c"}
    assert [d["file_id"] for d in record["documents"]] == ["a", "b", "c"]
    # The matters with nothing to ask are numbered first, then the others in their order.
    assert [(k, e[0]["matter"]) for k, e in ctx.seen.items() if k.startswith("read:1:")][:2] == [
        ("read:1:1", "m-b"), ("read:1:2", "m-a")
    ]  # fmt: skip


def test_a_failed_read_of_a_matter_asked_about_sends_its_new_papers_back_failed(tmp_path: Path) -> None:
    docs = [_doc("one", [MARK], "m-1"), _doc("two", ["x"], "m-2")]
    ctx = Run(tmp_path, docs, [_back("e1", mid="m-1")], bad={"m-1": NO_LISTS})
    assert _run(ctx)["documents"] == [{"file_id": "one", "failed": "read_unusable"}, {"file_id": "two", "sha256": "two"}]  # fmt: skip


# -- a run taken up again -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", range(1, 7))
def test_a_run_taken_up_again_rebuilds_the_same_calls_and_pays_nothing_twice(tmp_path: Path, at: int) -> None:
    """FALSIFIER: number a matter's calls by anything but the answers, and a settled read is paid for again."""
    docs = [_doc("a", ["x"], "m-a"), _doc("b", [MARK], "m-b"), _doc("c", ["x"], "m-c")]
    back = [_back("a1", 5, "m-a"), _back("c1", 6, "m-c")]
    whole = Run(tmp_path / "whole", docs, back)
    record = _run(whole)
    ctx = Run(tmp_path / "again", docs, back)
    ctx.results["documents"] = json.loads(json.dumps(task.run_step("documents", ctx).result))  # type: ignore[arg-type, union-attr]
    ctx.pause_at = at
    assert isinstance(task.run_step("read", ctx), Retry)  # type: ignore[arg-type]
    ctx.pause_at = None
    for step in ("read", "stage"):
        ctx.results[step] = task.run_step(step, ctx).result  # type: ignore[arg-type, union-attr]
    assert ctx.paid == whole.paid and len(set(ctx.paid)) == 7 and ctx.results["effect"] == record


# -- the money ---------------------------------------------------------------------------------------------------------


def test_with_no_look_money_left_today_nothing_is_asked_and_the_matter_is_read_at_once(tmp_path: Path) -> None:
    ctx = Run(tmp_path, [_doc("new", [MARK])], [_back("e1")], look_left=0, emails=_emails(3))
    record = _run(ctx)
    assert ctx.paid == ["read:1:1", "read:2:1"] and _sources(record, "m-1") == ["new"]
    assert "looked" not in record and "look_micros" not in record


def _wide(count: int, chars: int = 8_000) -> list[dict[str, Any]]:
    """New emails as long as the seat gives them."""
    return [{"file_id": f"w{n:03d}", "text": f"{n} " + "word " * (chars // 5)} for n in range(count)]


def test_the_prices_a_look_is_bounded_by_are_the_price_tables() -> None:
    assert (batches.INPUT_MICROS_PER_TOKEN, batches.OUTPUT_MICROS_PER_TOKEN) == (CARD["in"], CARD["out"])
    assert batches.CACHE_WRITE == CARD["write"]


@pytest.mark.parametrize("look_cost", [None, 1_100_000, 250_000], ids=["at-the-limits", "dear", "usual"])
def test_the_looks_of_one_day_never_pass_the_days_money_whatever_their_answers_cost(
    tmp_path: Path, look_cost: int | None
) -> None:
    """Three checks of 300 emails in one day, the seat giving each what the day has left. FALSIFIER: hold the day to
    what the calls were expected to cost, and their answers and second tries pass it."""
    spent, asked = 0, 0
    for n in range(3):
        ctx = Run(tmp_path / str(n), [_doc("new", [MARK])], [_back("b1")], look_left=PLENTY - spent, emails=_wide(300))
        ctx.greedy, ctx.look_cost = look_cost is None, look_cost or 0
        record = _run(ctx)
        really = sum(r.cost_micros for k, (_q, r) in ctx.settled.items() if k.startswith(sift.KEY))
        assert record.get("look_micros", 0) == really  # what the seat takes off the day is the real total
        assert {m["matter"] for m in record["matters"]} == {"m-1"}
        spent, asked = spent + really, asked + len(record.get("looked") or {})
    assert 0 < spent <= PLENTY and asked > 0


def test_an_email_the_days_money_did_not_reach_is_not_in_the_record_and_its_matter_is_read(tmp_path: Path) -> None:
    """FALSIFIER: name it with no answer, and the seat counts a failed try of an email nobody asked about."""
    new = _emails(sift.EACH)
    ctx = Run(tmp_path, [_doc("new", [MARK])], [_back("b1"), _back("b2", 2)], look_left=2_500_000, emails=new)
    ctx.look_cost = 2_000_000
    record = _run(ctx)
    assert ctx.paid == ["look:1", "read:1:1", "read:2:1"]
    assert list(record["looked"]) == [e["file_id"] for e in new] and record["look_micros"] == 2_000_000
    assert _read(ctx) == ["new"] and record["documents"] == [{"file_id": "new", "sha256": "new"}]


@pytest.mark.parametrize("at", range(1, 6))
def test_a_run_taken_up_again_stops_at_the_same_look(tmp_path: Path, at: int) -> None:
    """FALSIFIER: count only what this sitting paid, and a run taken up again asks one call more."""
    docs, back, new = [_doc("new", [MARK])], [_back("b1")], _emails(6 * sift.EACH)

    def run(name: str) -> Run:
        ctx = Run(tmp_path / name, docs, back, look_left=4_500_000, emails=new)
        ctx.look_cost = 1_000_000
        return ctx

    whole, ctx = run("whole"), run("again")
    record = _run(whole)
    assert whole.paid == ["look:1", "look:2", "look:3", "look:4", "read:1:1", "read:2:1"]
    ctx.results["documents"] = json.loads(json.dumps(task.run_step("documents", ctx).result))  # type: ignore[arg-type, union-attr]
    ctx.pause_at = at
    assert isinstance(task.run_step("read", ctx), Retry)  # type: ignore[arg-type]
    ctx.pause_at = None
    for step in ("read", "stage"):
        ctx.results[step] = task.run_step(step, ctx).result  # type: ignore[arg-type, union-attr]
    assert ctx.paid == whole.paid and ctx.results["effect"] == record and len(record["looked"]) == 4 * sift.EACH


def test_new_emails_are_asked_first_and_earlier_ones_from_what_the_readers_leave(tmp_path: Path) -> None:
    """FALSIFIER: ask of the earlier ones first, or each from the whole of what is left, and the task's cap is passed."""
    new, back, docs = _emails(2), [_back("e-back-1"), _back("e-back-2")], [_doc("f1", [MARK])]
    one = sift.cost([{"text": back[0]["look"]}])
    room = task.BATCH_CHARS - len(json.dumps({"firm": {"names": ["Example Law"]}, "matters": [{"matter": "m-1"}]}))
    reads = batches.cost_of(batches.matters_of(docs)[0], room, 2)

    def asked(name: str, left: int) -> list[str]:
        ctx = Run(tmp_path / name, docs, back, emails=new, cap_left=reads + left)
        return list(_run(ctx).get("looked") or {})

    assert asked("one-new", sift.cost(new[:1])) == ["e1"]
    assert asked("new", sift.cost(new)) == ["e1", "e2"]
    assert asked("one-back", sift.cost(new) + one + 1) == ["e1", "e2", "e-back-1"]
    assert asked("all", PLENTY) == ["e1", "e2", "e-back-1", "e-back-2"]


def test_new_and_earlier_emails_are_asked_in_calls_of_their_own_numbered_on(tmp_path: Path) -> None:
    ctx = Run(tmp_path, [_doc("f1", [MARK])], [_back("b1"), _back("b2", moves=False)], emails=_emails(sift.EACH + 1))
    record = _run(ctx)
    assert ctx.paid == ["look:1", "look:2", "look:3", "read:1:1", "read:2:1"]
    assert list(record["looked"])[-2:] == ["b1", "b2"] and record["look_micros"] == 3 * 500
    assert _read(ctx) == ["f1", "b1"]


def test_the_earlier_emails_never_take_the_money_a_matter_needs(tmp_path: Path) -> None:
    """FALSIFIER: pay for their look before the matters are fitted, and the second matter waits for it."""
    docs = [_doc(f"f{n}", _long(90_000), f"m-{n}") for n in range(2)]
    back = [{**_back(f"e{n}", mid="m-0", moves=False), "look": "x" * 2_000} for n in range(30)]
    ctx = Run(tmp_path, docs, back, cap_left=batches.estimate_micros([len(d["text"]) + 2_000 for d in docs], 2))
    record = _run(ctx)
    assert {m["matter"] for m in record["matters"]} == {"m-0", "m-1"} and 0 < len(ctx.asked) < 30
    assert not any("later" in d for d in record["documents"])


def test_a_yes_the_money_cannot_carry_leaves_its_matter_for_the_next_slot_and_the_others_are_read(
    tmp_path: Path,
) -> None:
    """FALSIFIER: read the matter without the paper that decides it, and a settlement is entered as an offer; or pay
    for it all the same, and the task passes its cap."""
    docs = [_doc("a", ["x"], "m-a"), _doc("b", [MARK], "m-b"), _doc("c", ["x"], "m-c")]
    back = [_back("a1", mid="m-a", bodies=_long(90_000)), _back("c1", mid="m-c")]
    ctx = Run(tmp_path, docs, back, cap_left=_cost(60_000))
    record = _run(ctx)
    assert record["documents"] == [{"file_id": "a", "later": "over_cap"}, {"file_id": "b", "sha256": "b"},
                                   {"file_id": "c", "sha256": "c"}]  # fmt: skip
    assert [m["matter"] for m in record["matters"]] == ["m-b", "m-c"] and _read(ctx, "m-c") == ["c", "c1"]
    assert record["looked"] == {"a1": True, "c1": True}  # the seat keeps the yes: the next slot has it from the start
    roomy = Run(tmp_path / "roomy", docs, back)
    assert [m["matter"] for m in _run(roomy)["matters"]] == ["m-b", "m-a", "m-c"]


def test_a_slot_whose_only_matter_waits_still_ends_with_its_record(tmp_path: Path) -> None:
    ctx = Run(tmp_path, [_doc("a", ["x"])], [_back("a1", bodies=_long(90_000))], cap_left=_cost(60_000))
    record = _run(ctx)
    assert record["documents"] == [{"file_id": "a", "later": "over_cap"}] and record["matters"] == []
    assert ctx.paid == ["look:1"]


def test_what_the_look_really_cost_is_what_is_left_to_read_with(tmp_path: Path) -> None:
    """A look that cost more than was expected leaves less for the papers it found, never more than the cap."""
    docs, back = [_doc("a", ["x"])], [_back("a1", bodies=_long(30_000))]
    cap = _cost(60_000)
    assert [m["matter"] for m in _run(Run(tmp_path / "a", docs, back, cap_left=cap))["matters"]] == ["m-1"]
    dear = Run(tmp_path / "b", docs, back, cap_left=cap)
    dear.look_cost = cap // 2
    record = _run(dear)
    assert record["matters"] == [] and record["look_micros"] == cap // 2


def test_a_look_that_cost_more_than_the_rest_never_holds_back_a_matter_it_found_nothing_on(tmp_path: Path) -> None:
    ctx = Run(tmp_path, [_doc("a", [MARK])], [_back("a1", moves=False)], cap_left=_cost(5_000))
    ctx.look_cost = _cost(5_000)
    assert [m["matter"] for m in _run(ctx)["matters"]] == ["m-1"]


def test_an_earlier_email_of_a_matter_not_read_this_slot_is_not_asked_about(tmp_path: Path) -> None:
    docs = [_doc("big", _long(600_000), "m-1"), _doc("small", ["x"], "m-2")]
    ctx = Run(tmp_path, docs, [_back("e1", mid="m-1"), _back("e2", mid="m-2")], cap_left=1_000_000)
    record = _run(ctx)
    assert record["looked"] == {"e2": True} and _read(ctx, "m-2") == ["small", "e2"]
    assert record["documents"][0] == {"file_id": "big", "later": "over_cap"}


# -- a matter at its limit -----------------------------------------------------------------------------------------------


def test_at_a_matters_limit_an_earlier_email_stands_where_its_day_puts_it_and_the_oldest_go(tmp_path: Path) -> None:
    """FALSIFIER: put what the look found first, and a newer offer is dropped for an old one; put it last, and it is
    dropped for a paper older than itself."""
    third = _long(batches.MATTER_CHARS // 3)
    docs = [_doc("new", third), _saved("o9", 9, bodies=third), _saved("o2", 2, bodies=third)]
    got = Run(tmp_path / "between", docs, [_back("b5", 5, bodies=third)])
    _run(got)
    assert _read(got) == ["new", "o9", "b5"]
    older = Run(tmp_path / "older", docs, [_back("b1", 1, bodies=third)])
    record = _run(older)
    assert _read(older) == ["new", "o9", "o2"] and len(record["matters"]) == 1
    small = Run(tmp_path / "small", docs, [_back("b1", 1), _back("b10", 10)])
    _run(small)
    assert _read(small)[:3] == ["new", "b10", "o9"]


# -- a seat or a workspace without it ------------------------------------------------------------------------------------


def test_an_older_seats_plan_is_read_exactly_as_it_was(tmp_path: Path) -> None:
    """No ``back`` and no ``look_left_micros``: the looks are paid from what the readers leave, and the record has no
    new key."""
    docs, emails = [_doc("f1", [MARK]), _saved("old", 3)], _emails(5)
    ctx = Run(tmp_path, docs, emails=emails)
    record = _run(ctx)
    assert set(record) == {"job", "asks", "documents", "matters", "looked"} and len(record["looked"]) == 5
    assert ctx.paid == ["look:1", "read:1:1", "read:2:1"] and len(ctx.results["documents"]["batches"]) == 1


def test_a_workspace_that_makes_no_direct_calls_asks_nothing_and_reads_every_matter_at_once(tmp_path: Path) -> None:
    ctx = Run(tmp_path, [_doc("new", ["x"])], [_back("e1")], direct=False)
    got = task.run_step("documents", ctx)  # type: ignore[arg-type]
    assert isinstance(got, Done) and len(got.result["batches"]) == 1
    assert got.result["emails"] == [] and got.result["open"] is None


def test_a_task_planned_before_this_release_is_read_and_staged_as_planned(tmp_path: Path) -> None:
    """The workspace updated between two steps of one slot."""
    ctx = Run(tmp_path, [_doc("f1", [MARK])], emails=_emails(1))
    planned = task.run_step("documents", ctx).result  # type: ignore[arg-type, union-attr]
    ctx.results["documents"] = {k: planned[k] for k in ("briefs", "readers", "batches", "documents", "calls", "emails")}
    for step in ("read", "stage"):
        ctx.results[step] = task.run_step(step, ctx).result  # type: ignore[arg-type, union-attr]
    assert set(ctx.results["effect"]) == {"job", "asks", "documents", "matters", "looked"}
    ctx.results["read"] = {k: ctx.results["read"][k] for k in ("lists", "failed", "looked")}
    assert isinstance(task.run_step("stage", ctx), Done)  # type: ignore[arg-type]
