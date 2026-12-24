"""The cost limit: what is reserved, what is counted, and what an amount nobody can read does to it."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import cost

SID = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    at = tmp_path / "home" / "row"
    at.mkdir(parents=True)
    (at / cost.LIMIT).write_text("100.00\n")
    return at


def told(at: Path, mid: str, model: str, stamp: str = "2026-01-05T10:00:00Z", **usage: Any) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    line = {"timestamp": stamp, "message": {"id": mid, "model": model, "usage": usage}}
    with at.open("a") as f:
        f.write(json.dumps(line) + "\n")


def test_a_run_not_settled_counts_whole_and_a_settled_one_at_what_it_cost(home: Path) -> None:
    one = cost.reserve(home, "lead", 0.5)
    assert one and one.usd == 50 and cost.left(home) == 50
    two = cost.reserve(home, "lead", 0.5)
    assert two and two.usd == 25 and cost.left(home) == 25
    assert {p.name for p in (home / cost.RUNS).glob("*.given")} == {"lead-1.given", "lead-2.given"}
    cost.settle(one.result, 10)
    assert cost.spent(home) == 35 and cost.left(home) == 65


def test_a_number_with_a_result_is_never_given_out_again(home: Path) -> None:
    (home / cost.RUNS).mkdir()
    cost.settle(home / cost.RUNS / "lead-7.json", 1)
    got = cost.reserve(home, "lead", 0.5)
    assert got and got.result.name == "lead-8.json"


def test_two_starters_at_once_never_share_the_same_money(home: Path) -> None:
    got: list[cost.Reserved | None] = []
    ts = [threading.Thread(target=lambda: got.append(cost.reserve(home, "x", 0.5))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    given = [g for g in got if g]
    assert len({g.result for g in given}) == 8 and sum(g.usd for g in given) < 100


def test_nothing_is_started_with_less_than_it_needs(home: Path) -> None:
    assert cost.reserve(home, "lead", 1.0, least=100.01) is None
    assert cost.reserve(home, "lead", 1.0) and cost.reserve(home, "lead", 1.0) is None
    for kind, share in (("../up", 0.5), ("lead", 0.0), ("lead", 1.5)):
        with pytest.raises(ValueError, match="plain name"):
            cost.reserve(home, kind, share)


@pytest.mark.parametrize("bad", ["", "nan", "inf", "-5", "words"])
def test_a_limit_that_cannot_be_read_leaves_nothing(home: Path, bad: str) -> None:
    (home / cost.LIMIT).write_text(bad)
    assert cost.left(home) == 0 and cost.reserve(home, "lead", 0.5) is None


@pytest.mark.parametrize("bad", ["", "not json", "{", '{"total_cost_usd": NaN}', '{"total_cost_usd": -90}', "{}"])
def test_a_result_that_says_no_amount_counts_whole(home: Path, bad: str) -> None:
    got = cost.reserve(home, "lead", 0.5)
    assert got
    got.result.write_text(bad)
    assert cost.left(home) == 50


def test_a_reservation_that_cannot_be_read_leaves_nothing_and_an_empty_one_is_no_run(home: Path) -> None:
    (home / cost.RUNS).mkdir()
    (home / cost.RUNS / "lead-1.given").write_text("")
    assert cost.left(home) == 100
    (home / cost.RUNS / "lead-2.given").write_text("words")
    assert cost.left(home) == 0


def test_every_agent_that_ran_before_counts_whatever_wrote_it(home: Path) -> None:
    """The old code's own files: a program's JSON after other lines, several totals in one, a kind not known here."""
    (home / cost.RUNS).mkdir()
    (home / cost.RUNS / "eight-1.given").write_text("40.000000\n")
    (home / cost.RUNS / "eight-1.json").write_text('warning\n{"total_cost_usd": 3, "result": "x"}\n')
    (home / cost.RUNS / "verify-2.json").write_text('{"total_cost_usd": 2}\n{"total_cost_usd": 1}\n')
    assert cost.spent(home) == 6


# -- the transcript ----------------------------------------------------------------------------------------------------


def test_a_session_is_priced_from_its_transcript_and_its_helpers(tmp_path: Path) -> None:
    main = tmp_path / "p" / f"{SID}.jsonl"
    hour = {"ephemeral_1h_input_tokens": 1_000_000}
    told(main, "a", "claude-opus-5-6", input_tokens=5, output_tokens=5)  # the message's first line, not yet whole
    told(main, "a", "claude-opus-5-6", input_tokens=1_000_000, output_tokens=1_000_000)
    told(main, "b", "claude-opus-5-6", cache_creation_input_tokens=1_000_000, cache_creation=hour)
    told(main, "c", "claude-opus-5-6", cache_read_input_tokens=1_000_000)
    told(main, "d", "<synthetic>", output_tokens=9)
    told(tmp_path / "p" / SID / "subagents" / "x.jsonl", "e", "claude-opus-5-6-20990101", output_tokens=100_000)
    with main.open("a") as f:
        f.write('{"type": "user", "message": {"content": "hello"}}\n{"cut sho')
    assert cost.transcript_usd(SID, tmp_path) == pytest.approx(4 + 20 + 8 + 0.2 + 2)


def test_no_transcript_or_no_price_is_never_nothing(home: Path, tmp_path: Path) -> None:
    assert cost.transcript_usd(SID, tmp_path) is None
    told(tmp_path / "p" / f"{SID}.jsonl", "a", "a-model-nobody-priced", output_tokens=1)
    assert cost.transcript_usd(SID, tmp_path) is None
    got = cost.reserve(home, "lead", 0.5)
    assert got
    cost.settle_agent(got.result, SID, projects=tmp_path)
    assert not got.result.exists() and cost.left(home) == 50


def test_the_higher_of_transcript_and_program_counts(home: Path, tmp_path: Path) -> None:
    told(tmp_path / "p" / f"{SID}.jsonl", "a", "claude-opus-5-6", output_tokens=1_000_000)
    got = cost.reserve(home, "lead", 0.5)
    assert got
    for reported, counted in ((None, 20), (1.0, 20), (30.0, 30), (float("nan"), 20)):
        cost.settle_agent(got.result, SID, reported, tmp_path)
        assert cost.spent(home) == counted


def test_the_prices_are_the_jobs_runners_own() -> None:
    """The arithmetic is a copy, so it is held to the original on every model of the card."""
    from jobs.budget import Pricing

    theirs = Pricing.load(cost.PRICES)
    card = json.loads(cost.PRICES.read_text())
    usage = {"input_tokens": 1234, "output_tokens": 777, "cache_read_input_tokens": 98_765,
             "cache_creation_input_tokens": 5000, "cache_creation": {"ephemeral_1h_input_tokens": 3000}}  # fmt: skip
    row = {"in": 1234, "out": 777, "cache_read": 98_765, "cache_write": 5000, "cache_write_1h": 3000}
    for model in card["models"]:
        assert cost._price(card, model, usage) == pytest.approx(theirs.price_row({**row, "model": model}))


# -- the limit itself --------------------------------------------------------------------------------------------------


def test_the_limit_is_the_firms_and_a_runs_own_only_for_the_requests_it_names() -> None:
    run = {"name": "r", "limit_usd": 300, "limit_for": {"envelope.lane": ["a"], "document_class": ["k"]}}
    plain, named = {"envelope": {"lane": "b"}}, {"envelope": {"lane": "a"}}
    assert cost.limit({}, plain) == 200
    assert cost.limit({"limit_usd": 50}, plain) == 50
    assert cost.limit({"ready_made": [run]}, named) == 300
    assert cost.limit({"ready_made": [run]}, plain) == cost.limit({"ready_made": [run]}, {}) == 200
    assert cost.limit({"limit_usd": 400, "ready_made": [run]}, named) == 400
    run["limit_not_for"] = {"envelope.lane": ["c"]}
    for lane, kind, usd in (("c", "k", 200), ("b", "k", 300), ("a", "", 300), ("b", "", 200)):
        assert cost.limit({"ready_made": [run]}, {"envelope": {"lane": lane}, "document_class": kind}) == usd
    for elsewhere in ({"lane": "a"}, {"envelope": {"document_class": "k"}}):  # the same words in another place
        assert cost.limit({"ready_made": [run]}, elsewhere) == 200
    for bad in (0, -1, "9", True, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="not an amount"):
            cost.limit({"limit_usd": bad}, plain)


def test_the_settings_are_the_firms_own(tmp_path: Path) -> None:
    at = tmp_path / "operator" / "ops-machine"
    at.mkdir(parents=True)
    spaces = {"one": {"seat_app": "hermes-one", "eight": {"limit_usd": 7}}, "two": {"seat_app": "hermes-two"}}
    (at / "workspaces.json").write_text(json.dumps({"workspaces": spaces}))
    assert cost.settings(tmp_path, "hermes-one")["limit_usd"] == 7
    assert cost.settings(tmp_path, "hermes-two") == {"repo": str(tmp_path), "seat_app": "hermes-two"}
