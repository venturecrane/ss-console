"""The cost limits: every amount and who holds to it, and what one request has been given, has spent and has left."""

from __future__ import annotations

import ast
import json
import re
import sys
import threading
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.coordinator import agents, limit
from tasks import ledger

SID = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    at = tmp_path / "home" / "row"
    at.mkdir(parents=True)
    (at / limit.LIMIT).write_text("100.00\n")
    return at


def told(at: Path, mid: str, model: str, stamp: str = "2026-01-05T10:00:00Z", **usage: Any) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    line = {"timestamp": stamp, "message": {"id": mid, "model": model, "usage": usage}}
    with at.open("a") as f:
        f.write(json.dumps(line) + "\n")


def test_a_run_not_settled_counts_whole_and_a_settled_one_at_what_it_cost(home: Path) -> None:
    one = limit.give(home, "lead", 0.5)
    assert one and one.usd == 50 and limit.left(home) == 50
    two = limit.give(home, "lead", 0.5)
    assert two and two.usd == 25 and limit.left(home) == 25
    assert {p.name for p in (home / limit.RUNS).glob("*.given")} == {"lead-1.given", "lead-2.given"}
    one.result.write_text('{"total_cost_usd": 10}')
    assert limit.spent(home) == 35 and limit.left(home) == 65


def test_a_number_with_a_result_is_never_given_out_again(home: Path) -> None:
    (home / limit.RUNS).mkdir()
    (home / limit.RUNS / "lead-7.json").write_text('{"total_cost_usd": 1}')
    got = limit.give(home, "lead", 0.5)
    assert got and got.result.name == "lead-8.json"


def test_two_starters_at_once_never_share_the_same_money(home: Path) -> None:
    got: list[limit.Given | None] = []
    ts = [threading.Thread(target=lambda: got.append(limit.give(home, "x", 0.5))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    given = [g for g in got if g]
    assert len({g.result for g in given}) == 8 and sum(g.usd for g in given) < 100


def test_nothing_is_started_with_less_than_it_needs(home: Path) -> None:
    assert limit.give(home, "lead", 1.0, least=100.01) is None
    assert limit.give(home, "lead", 1.0) and limit.give(home, "lead", 1.0) is None
    for kind, share in (("../up", 0.5), ("lead", 0.0), ("lead", 1.5)):
        with pytest.raises(ValueError, match="plain name"):
            limit.give(home, kind, share)


@pytest.mark.parametrize("bad", ["", "nan", "inf", "-5", "words"])
def test_a_limit_that_cannot_be_read_leaves_nothing(home: Path, bad: str) -> None:
    (home / limit.LIMIT).write_text(bad)
    assert limit.left(home) == 0 and limit.give(home, "lead", 0.5) is None


@pytest.mark.parametrize("bad", ["", "not json", "{", '{"total_cost_usd": NaN}', '{"total_cost_usd": -90}', "{}"])
def test_a_result_that_says_no_amount_counts_whole(home: Path, bad: str) -> None:
    got = limit.give(home, "lead", 0.5)
    assert got
    got.result.write_text(bad)
    assert limit.left(home) == 50


def test_a_reservation_that_cannot_be_read_leaves_nothing_and_an_empty_one_is_no_run(home: Path) -> None:
    (home / limit.RUNS).mkdir()
    (home / limit.RUNS / "lead-1.given").write_text("")
    assert limit.left(home) == 100
    (home / limit.RUNS / "lead-2.given").write_text("words")
    assert limit.left(home) == 0


def test_every_agent_that_ran_before_counts_whatever_wrote_it(home: Path) -> None:
    """The old code's own files: a program's JSON after other lines, several totals in one, a kind not known here."""
    (home / limit.RUNS).mkdir()
    (home / limit.RUNS / "eight-1.given").write_text("40.000000\n")
    (home / limit.RUNS / "eight-1.json").write_text('warning\n{"total_cost_usd": 3, "result": "x"}\n')
    (home / limit.RUNS / "verify-2.json").write_text('{"total_cost_usd": 2}\n{"total_cost_usd": 1}\n')
    assert limit.spent(home) == 6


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
    own, dated = "claude-opus-5-6", "claude-opus-5-6-20990101"
    assert ledger.session_usd(agents.PRICES, SID, projects=tmp_path) == pytest.approx({own: 4 + 20 + 8 + 0.2, dated: 2})


def test_no_transcript_or_no_price_is_never_nothing(home: Path, tmp_path: Path) -> None:
    assert ledger.session_usd(agents.PRICES, SID, projects=tmp_path) is None
    told(tmp_path / "p" / f"{SID}.jsonl", "a", "a-model-nobody-priced", output_tokens=1)
    assert ledger.session_usd(agents.PRICES, SID, projects=tmp_path) is None
    got = limit.give(home, "lead", 0.5)
    assert got
    limit.settle(got.result, ledger.session_usd(agents.PRICES, SID, projects=tmp_path))
    assert not got.result.exists() and limit.left(home) == 50


def test_a_killed_run_counts_what_its_transcript_says(home: Path, tmp_path: Path) -> None:
    told(tmp_path / "p" / f"{SID}.jsonl", "a", "claude-opus-5-6", output_tokens=1_000_000)
    got = limit.give(home, "lead", 0.5)
    assert got
    limit.settle(got.result, ledger.session_usd(agents.PRICES, SID, projects=tmp_path))
    assert limit.spent(home) == 20
    assert json.loads(got.result.read_text())["modelUsage"] == {"claude-opus-5-6": {"costUSD": 20}}


# -- the table ---------------------------------------------------------------------------------------------------------

OPERATOR = Path(__file__).resolve().parents[2]
#: Every amount, in dollars, as it was before the table was made. One changes here only with the Captain's yes.
AMOUNTS = {
    "REQUEST_LIMIT_USD": 200,
    "AGENT_START_LIMIT_USD": 0.50,
    "SUPERVISOR_LOOK_LIMIT_USD": 1,
    "CLAIMED_TASK_LIMIT_USD": 30,
    "WALLED_AGENT_LIMIT_USD": 50,
    "WALLED_TRIAL_LIMIT_USD": 0.50,
    "SECOND_AGENT_LIMIT_USD": 1.50,
    "LIBRARY_PASS_LIMIT_USD": 3,
    "LIBRARY_PASS_START_LIMIT_USD": 1,
    "CHRONOLOGY_READ_LIMIT_USD": 8,
    "CHRONOLOGY_SORT_LIMIT_USD": 4,
    "CHRONOLOGY_IMAGE_LIMIT_USD": 3,
    "CHRONOLOGY_LABEL_LIMIT_USD": 3,
    "CHRONOLOGY_TRANSCRIBE_LIMIT_USD": 4,
    "CHRONOLOGY_FACTS_LIMIT_USD": 4,
    "CHRONOLOGY_WRITE_LIMIT_USD": 4,
    "CHRONOLOGY_REPAIR_LIMIT_USD": 4,
    "CHRONOLOGY_FORM_LIMIT_USD": 6,
    "CHRONOLOGY_MEASURE_LIMIT_USD": 3,
    "CHRONOLOGY_COMPOSE_LIMIT_USD": 12,
    "CHRONOLOGY_GROUP_LIMIT_USD": 3,
    "NEGOTIATION_READ_LIMIT_USD": 3,
    "NEGOTIATION_TASK_LIMIT_USD": 10,
    "NEGOTIATION_DAY_LIMIT_USD": 7,
    "REPLAY_LIMIT_USD": 450,
    "REHEARSAL_LIMIT_USD": 20,
    "MISS_SORTER_LIMIT_USD": 1,
    "TRIAGE_LIMIT_USD": 5,
}


def test_every_amount_is_the_one_it_was() -> None:
    assert {n: v for n, v in vars(limit).items() if n.endswith("_LIMIT_USD")} == AMOUNTS


def test_each_caller_that_counts_in_micros_holds_the_amount_in_micros() -> None:
    """Typed here as each caller had it. FALSIFIER: give any of them dollars, or cents, or convert one twice."""
    from packs.law_ca.chronology import common, provider_groups
    from packs.law_ca.negotiation import task
    from tasks.negotiation import look

    from document_deliverables.runs.core import declaration

    held = {n: v for n, v in vars(common).items() if n.endswith("_CEILING_MICROS")}
    assert held == {
        "READ_CEILING_MICROS": 8_000_000,
        "SORT_CEILING_MICROS": 4_000_000,
        "IMAGE_CEILING_MICROS": 3_000_000,
        "LABEL_CEILING_MICROS": 3_000_000,
        "TRANSCRIBE_CEILING_MICROS": 4_000_000,
        "FACTS_CEILING_MICROS": 4_000_000,
        "VISIT_WRITE_CEILING_MICROS": 4_000_000,
        "REPAIR_CEILING_MICROS": 4_000_000,
        "FORM_CEILING_MICROS": 6_000_000,
        "MEASURE_CEILING_MICROS": 3_000_000,
        "COMPOSE_CEILING_MICROS": 12_000_000,
    }
    one = [provider_groups.GROUP_CEILING_MICROS, task.READ_CEILING_MICROS, task.TASK_CAP_MICROS, look.DAY_MICROS]
    one += [declaration.DEFAULT_SECOND["second_cost_micros"]]
    assert one == [3_000_000, 3_000_000, 10_000_000, 7_000_000, 1_500_000]
    assert all(type(x) is int for x in [*held.values(), *one])  # a journal's row and a request's words keep whole ones


@pytest.mark.parametrize(("usd", "micros"), [(200, 200_000_000), (1.5, 1_500_000), (0.29, 290_000), (0.000001, 1)])
def test_a_dollar_is_a_million_micros(usd: float, micros: int) -> None:
    """0.29 is 289,999.99 before it is made whole. Cents would be out by 10,000, and dollars by 1,000,000."""
    assert limit.micros(usd) == micros


def test_the_programs_that_take_an_amount_in_dollars_are_given_dollars() -> None:
    from document_deliverables.support import dry_sitting, handed_task, rehearse_task
    from document_deliverables.coordinator import seat_task
    from document_deliverables.worker import worker_cli

    taken = {p: p.build_parser() for p in (dry_sitting, rehearse_task, seat_task)}
    assert {p.__name__.rpartition(".")[2]: a.get_default("cap_usd") for p, a in taken.items()} == {
        "dry_sitting": 450,
        "rehearse_task": 20,
        "seat_task": 30,
    }
    assert handed_task.kind_cap_usd({}, OPERATOR / "packs" / "law_ca") == 200
    limits: Any = {"timeout_s": 60, "max_cost_micros": 900_000_000, "budget_micros": 900_000_000}
    asked: Any = {"brief": "", "inputs_dir": "in", "out_dir": "out", "limits": limits}
    assert worker_cli.metered_walled_command(asked)[-2] == "50.00"
    limits["budget_micros"] = 1_500_000
    assert worker_cli.metered_walled_command(asked)[-2] == "1.50"


def test_the_table_needs_nothing_but_python() -> None:
    """An Operator, this workspace and our own tools all import it. FALSIFIER: import anything of ours in it."""
    tree = ast.parse(Path(str(limit.__file__)).read_text(encoding="utf-8"))
    took = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    took |= {str(n.module) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert took and {m.partition(".")[0] for m in took} <= set(sys.stdlib_module_names)


# -- where an amount is said twice, and where it may not be --------------------------------------------------------------

_LIMIT = re.compile(r"cap|limit|ceil|fence|budget|max|min|allowance|least|most|_usd$|micros$|cents$", re.I)
_MONEY = re.compile(r"usd|cents|cost|spend|dollar|price|micros", re.I)


def _number(node: ast.expr) -> float | None:
    try:
        held = ast.literal_eval(node)
    except (ValueError, TypeError):
        return None
    return held if type(held) in (int, float) else None


def _named(node: ast.AST) -> Iterator[tuple[str, ast.expr]]:
    """Every name a statement or a call gives a value: assigned, a key, an argument, a default, a flag's default."""
    if isinstance(node, ast.Assign):
        for at in node.targets:
            pairs = isinstance(at, ast.Tuple) and isinstance(node.value, ast.Tuple)
            yield from (
                ((ast.unparse(a), v) for a, v in zip(at.elts, node.value.elts))
                if pairs
                else [(ast.unparse(at), node.value)]
            )  # type: ignore[union-attr,attr-defined]
    elif isinstance(node, ast.AnnAssign) and node.value:
        yield ast.unparse(node.target), node.value
    elif isinstance(node, ast.Dict):
        yield from ((ast.unparse(k), v) for k, v in zip(node.keys, node.values) if k)
    elif isinstance(node, ast.Call):
        first = ast.unparse(node.args[0]) if node.args else ""
        yield from ((first if k.arg == "default" else k.arg, k.value) for k in node.keywords if k.arg)
    elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        a = node.args
        had = [*zip((a.posonlyargs + a.args)[::-1], a.defaults[::-1]), *zip(a.kwonlyargs, a.kw_defaults)]
        yield from ((x.arg, d) for x, d in had if d)


def money_limits(source: str) -> dict[str, float]:
    """Every limit on money a program sets to a number of its own, in whatever unit."""
    got = ((name, _number(v)) for node in ast.walk(ast.parse(source)) for name, v in _named(node))
    return {n.strip("'\""): v for n, v in got if v and _LIMIT.search(n) and _MONEY.search(n)}


_SHELL = re.compile(r"(--[a-z][\w-]*|\b[A-Za-z_]\w*)(?:=|\s+)[\"']?(?:\$\{\w+:-)?(\d[\d_.]*)\b")


def shell_money_limits(source: str) -> dict[str, float]:
    """The same of a shell program: a variable set, or a flag given, a number."""
    lines = (line for line in source.splitlines() if not line.lstrip().startswith("#"))
    got = (m.groups() for line in lines for m in _SHELL.finditer(line))
    return {n: float(v) for n, v in got if float(v) and _LIMIT.search(n) and _MONEY.search(n)}


#: A number of its own that stays, each with why.
STAYS = {
    "workspace_broker/negotiation_verbs.py": {"DEFAULT_PER_TASK_USD": 10},  # the Broker has no such package
    "ops-machine/bin/walled-agent": {"MAX_BUDGET_USD": 50, "CANARY_BUDGET_USD": 0.5},  # root's, alone in the image
    "ops-machine/bin/ops-triage": {"--max-budget-usd": 5},  # a shell program
    "core/enforcer/pause.py": {"cost_daily_cents": 5000},  # a setting of each Operator, where it says none
    "document_deliverables/support/chron_replay.py": {"cost_cap_micros": 1},  # a replay pays nothing
    "hermes-smd-overlay/shared/cost_breaker.py": {"cost_daily_cents": 1, "amount_cents": 1000},  # its own self-test
}
#: The table, the runner's made-up kinds of work, and the made-up settings a seat's readers are tried with.
NOT_OURS = ("coordinator/limit/", "runs/reference/", "runs/standins/", "bin/lib/seat_callers/")
PROGRAMS = ("adapter", "bin", "core", "document_deliverables", "hermes-smd-overlay", "ops-machine", "packs")
PROGRAMS += ("runners", "workspace_broker")


def _limits_by_program() -> Iterator[tuple[str, dict[str, float]]]:
    for top in PROGRAMS:
        for p in sorted((OPERATOR / top).rglob("*")):
            at = p.relative_to(OPERATOR)
            if {"tests", "tests_e2e", "goldens", "build", ".venv"} & set(at.parts) or not p.is_file():
                continue
            first = "" if p.suffix else p.open("rb").readline(80).decode("latin-1")
            if p.suffix == ".py" or "python" in first:
                yield at.as_posix(), money_limits(p.read_text(encoding="utf-8"))
            elif p.suffix == ".sh" or (first.startswith("#!") and "sh" in first):
                yield at.as_posix(), shell_money_limits(p.read_text(encoding="utf-8"))


def test_no_other_program_sets_a_limit_on_money_to_a_number_of_its_own() -> None:
    found = {at: held for at, held in _limits_by_program() if held and not any(x in at for x in NOT_OURS)}
    assert found == STAYS
    # FALSIFIER: each way a program could say one again.
    for said in (
        "RUN_CAP_USD = 5",
        "A, LOOK_USD = 1, 2.0",
        'd = {"cap_micros": 9}',
        "run(max_usd=3)",
        "def f(cap_usd=4): ...",
    ):
        assert len(money_limits(said)) == 1, said
    assert money_limits('ap.add_argument("--cap-usd", default=450.0)') == {"--cap-usd": 450}
    assert shell_money_limits('CAP_USD="${CAP_USD:-5}"\nrun --max-budget-usd 6') == {
        "CAP_USD": 5,
        "--max-budget-usd": 6,
    }


def test_an_amount_said_again_where_the_table_cannot_go_is_the_tables() -> None:
    """FALSIFIER: change either side of one."""
    broker, walled = STAYS["workspace_broker/negotiation_verbs.py"], STAYS["ops-machine/bin/walled-agent"]
    assert broker["DEFAULT_PER_TASK_USD"] == limit.NEGOTIATION_TASK_LIMIT_USD
    assert walled == {"MAX_BUDGET_USD": limit.WALLED_AGENT_LIMIT_USD, "CANARY_BUDGET_USD": limit.WALLED_TRIAL_LIMIT_USD}
    assert STAYS["ops-machine/bin/ops-triage"] == {"--max-budget-usd": limit.TRIAGE_LIMIT_USD}
    kind = tomllib.loads((OPERATOR / "packs/law_ca/kinds/negotiation_offers/kind.toml").read_text(encoding="utf-8"))
    assert kind["cost"]["cap_micros"] == limit.micros(limit.NEGOTIATION_TASK_LIMIT_USD)
