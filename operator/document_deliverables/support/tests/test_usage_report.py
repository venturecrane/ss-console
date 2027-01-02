"""What the usage reporter reads of a request's files, and its way to the seat's ledger. Every value is invented."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from document_deliverables.checker import changes
from document_deliverables.delivery import reply
from document_deliverables.coordinator import coordinator, finish
from document_deliverables.coordinator.record import Place
from document_deliverables.support import lead_spend, row_recipe, usage_report
from workspace_broker import drafting_usage as du
from workspace_broker import drafting_usage_store as store

ROW, OTHER = "01JZZZZZZZZZZZZZZZZZZZZZZ1", "01JZZZZZZZZZZZZZZZZZZZZZZ2"
BEGAN = 1_800_000_000.0  # 2027-01-15T08:00:00Z
STEPS = {"eight-1": "lead", "eight-2": "worker", "eight-3": "checker", "recipe-1": "worker"}


class Files:
    """A request's files, as its runs leave them."""

    def __init__(self, root: Path, row: str = ROW) -> None:
        self.root, self.row = root, row
        self.home, self.side = root / "workrunner" / row, root / "workrunner" / ".matter" / row
        self.runs = self.home / "worker-runs"
        self.runs.mkdir(parents=True)
        self.place = Place(Path(__file__).resolve().parents[4], "hermes-one", "", root)

    def record(self, **state: Any) -> None:
        self.put(self.root / "state/monitor/eight" / self.row / "state.json", {"step": "", "said": {}, "opened": BEGAN, **state})  # fmt: skip

    def put(self, path: Path, body: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body if isinstance(body, str) else json.dumps(body))

    def ran(self, run: str, given: float, result: Any = None, minute: int = 0) -> None:
        self.put(self.runs / f"{run}.given", f"{given:.6f}\n")
        os.utime(self.runs / f"{run}.given", (BEGAN + 60 * minute,) * 2)
        if result is not None:
            self.put(self.runs / f"{run}.json", result)

    def calls(self, path: Path, *models: str) -> None:
        rows = [{"model": m, "in": 1_000_000, "out": 0, "cache_read": 0, "cache_write": 0} for m in models]
        self.put(path, "".join(json.dumps(r) + "\n" for r in rows))

    def paid(self, run: str, micros: int) -> Path:
        """A recipe's own runner state, showing it paid this."""
        path = self.side / "recipe" / run / "state" / "task" / "state.db"
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE runs (spent INTEGER, presumed INTEGER, reserved INTEGER)")
            conn.execute("INSERT INTO runs VALUES (?, 0, 9000000)", (micros,))
        return path

    def payload(self) -> dict[str, Any]:
        got = usage_report.payload_of(self.place, self.row)
        assert got is not None
        return got

    def one(self, run: str) -> dict[str, Any]:
        return next(r for r in self.payload()["runs"] if r["run"] == run)


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Files:
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "x")
    return Files(tmp_path)


def agent(usd: float, **models: float) -> dict[str, Any]:
    used = {m.replace("_", "-"): {"costUSD": u} for m, u in models.items()}
    return {"type": "result", "total_cost_usd": usd, "modelUsage": used, "result": "Words of the document."}


def priced(files: Files) -> tuple[str, str]:
    """Two models of the price card, the second at another rate."""
    card = json.loads(lead_spend.PRICING.read_text())["models"]
    first = next(iter(card))
    other = next(m for m in card if card[m]["input_per_million_cents"] != card[first]["input_per_million_cents"])
    return first, other


# ---- one run -----------------------------------------------------------------------------------------------


def test_an_agents_run_is_told_with_its_own_split_and_its_step(files: Files) -> None:
    files.record(steps=STEPS)
    files.ran("eight-1", 5.0, agent(3.0, model_a=2.0, model_b=1.0))
    assert files.payload()["runs"] == [
        {"run": "eight-1", "step": "lead", "usd": 3.0, "basis": "reported", "models": {"model-a": 2.0, "model-b": 1.0},
         "at": "2027-01-15T08:00:00Z", "resumes": "", "of": "", "work_kind": ""}]  # fmt: skip


def test_a_run_no_record_names_says_so(files: Files) -> None:
    files.ran("eight-1", 5.0, agent(3.0))
    assert (files.one("eight-1")["step"], files.one("eight-1")["models"]) == ("not recorded", {"not recorded": 3.0})
    assert files.payload()["ended"] == "no record"
    files.record()
    assert files.one("eight-1")["step"] == "not recorded" and files.payload()["ended"] == ""


@pytest.mark.parametrize("said", ["", "Killed\n", '{"total_cost_usd": NaN}\n', "{cut"])
def test_a_result_that_says_no_cost_is_known_only_at_its_limit(files: Files, said: str) -> None:
    files.record()
    files.ran("eight-1", 5.0, said)
    assert (files.one("eight-1")["usd"], files.one("eight-1")["basis"]) == (5.0, "limit")


def test_a_run_with_no_result_waits_while_the_request_is_open(files: Files) -> None:
    files.record()
    files.ran("eight-1", 5.0)
    files.ran("eight-2", 5.0, agent(1.0))
    assert [r["run"] for r in files.payload()["runs"]] == ["eight-2"]
    files.record(ended="person:cost_limit")
    assert files.one("eight-1")["basis"] == "limit"


def test_a_recipe_gone_on_with_names_the_run_whose_work_it_is(files: Files) -> None:
    """A run that failed is run again and goes on where it stopped: both parts made the chronology."""
    files.record()
    for n, (usd, origin) in enumerate(((12.0, "recipe-1"), (18.0, "recipe-1"), (5.0, "recipe-3")), 1):
        files.ran(f"recipe-{n}", 90.0, {"total_cost_usd": usd})
        files.put(files.home / f"recipe/recipe-{n}" / row_recipe.RESUME, {"origin": origin})
    assert [r["resumes"] for r in files.payload()["runs"]] == ["recipe-1", "recipe-1", "recipe-3"]


CLIENT_A, CLIENT_B = "invented-alder", "invented-birch"


@pytest.mark.parametrize(
    ("clients", "of"),
    [
        ([CLIENT_A, CLIENT_B], ["recipe-1", "recipe-2"]),
        ([CLIENT_A, CLIENT_A], ["recipe-1", "recipe-1"]),  # begun afresh
        ([CLIENT_A, CLIENT_B, CLIENT_A, CLIENT_B], ["recipe-1", "recipe-2", "recipe-1", "recipe-2"]),
        ([CLIENT_B] + [CLIENT_A] * 10, ["recipe-1"] + ["recipe-2"] * 10),  # the tenth is not before the second
        ([None, CLIENT_A, None], ["", "recipe-2", ""]),  # stopped before its client was on file: no two are one
    ],
)
def test_each_clients_chronology_is_a_piece_of_work_of_its_own(
    files: Files, clients: list[str | None], of: list[str]
) -> None:
    """FALSIFIER: tell only what a run resumes, and the first client's chronology is one begun afresh, so free."""
    files.record()
    files.ran("prepare-1", 9.0, {"total_cost_usd": 1.0})
    for n, client in enumerate(clients, 1):
        files.ran(f"recipe-{n}", 90.0, {"total_cost_usd": 12.0}, minute=n)
        if client:
            files.put(files.home / f"recipe/recipe-{n}" / row_recipe.UNIT, client)
    got = files.payload()
    assert {r["run"]: r["of"] for r in got["runs"]} == {"prepare-1": ""} | {
        f"recipe-{n}": x for n, x in enumerate(of, 1)
    }
    assert CLIENT_A not in json.dumps(got) and CLIENT_B not in json.dumps(got)


def test_a_program_settled_at_its_whole_limit_is_not_a_cost(files: Files) -> None:
    files.record()
    files.ran("recipe-1", 90.0, {"total_cost_usd": 90.0})
    files.ran("prepare-1", 20.0, {"total_cost_usd": 20.0})
    files.ran("prepare-2", 20.0, {"total_cost_usd": 4.0})
    assert [r["basis"] for r in files.payload()["runs"]] == ["limit", "reported", "limit"]


def test_a_run_not_yet_on_the_record_is_the_open_step_s_and_never_that_of_a_request_begun_before(files: Files) -> None:
    """FALSIFIER: go by the open step alone, and every run of a request already underway is told as the last step's."""
    files.ran("eight-1", 5.0, agent(1.0))
    files.ran("eight-2", 5.0, agent(1.0))
    files.record(step="worker", steps={"eight-1": "lead"})
    assert [r["step"] for r in files.payload()["runs"]] == ["lead", "worker"]
    files.record(step="worker", steps={"eight-1": "lead"}, ended="filed")
    assert [r["step"] for r in files.payload()["runs"]] == ["lead", "not recorded"]
    files.record(step="worker")
    assert [r["step"] for r in files.payload()["runs"]] == ["not recorded"] * 2


def test_a_ready_made_run_says_its_kind_of_work(files: Files, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = {"name": "recipe", "work_kind": "medchron"}
    monkeypatch.setattr(usage_report.firm, "settings", lambda *_a: {"ready_made": [entry, {"name": "prepare"}]})
    files.record()
    for run in ("eight-1", "prepare-1", "recipe-1"):
        files.ran(run, 5.0, {"total_cost_usd": 1.0})
    assert {r["run"]: r["work_kind"] for r in files.payload()["runs"]} == {
        "eight-1": "", "prepare-1": "", "recipe-1": "medchron"}  # fmt: skip


def test_a_chronology_run_keeps_its_split_by_model_after_its_ledger_goes(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(row_recipe, "spent_usd", lambda _home, reserved: 30.0)
    first, second = priced(files)
    files.record()
    files.ran("recipe-1", 90.0)
    ledger = files.paid("recipe-1", 30_000_000).parent / "usage-ledger.jsonl"
    files.calls(ledger, first, second)
    row_recipe._close(files.home, files.runs / "recipe-1.json", "done here", died=False)
    assert not ledger.exists()
    run = files.one("recipe-1")
    assert (run["usd"], run["basis"]) == (30.0, "reported") and set(run["models"]) == {first, second}
    assert sum(run["models"].values()) == pytest.approx(30.0, abs=1e-5)


@pytest.mark.parametrize("ledger", ["{cut", '{"model": "no-such-model", "in": 1, "out": 1}\n', b"\xff\xfe"])
def test_a_split_that_cannot_be_read_never_keeps_a_run_from_being_settled(
    files: Files, monkeypatch: pytest.MonkeyPatch, ledger: Any
) -> None:
    monkeypatch.setattr(row_recipe, "spent_usd", lambda _home, reserved: 30.0)
    files.ran("recipe-1", 90.0)
    path = files.paid("recipe-1", 30_000_000).parent / "usage-ledger.jsonl"
    path.write_bytes(ledger if isinstance(ledger, bytes) else ledger.encode())
    row_recipe._close(files.home, files.runs / "recipe-1.json", "done here", died=False)
    assert json.loads((files.runs / "recipe-1.json").read_text()) == {"total_cost_usd": 30.0}


# ---- one request -------------------------------------------------------------------------------------------


def test_the_counts_come_from_the_manifest_and_the_prepared_index(files: Files) -> None:
    files.record()
    files.ran("eight-1", 5.0)
    assert set(files.payload()["counts"].values()) == {None}
    page = {"has_text_layer": True}
    manifest = {"files": [{"pages": [page, {"has_text_layer": False}]}, {"pages": [page]}], "duplicates": [{}]}
    files.put(files.side / "records" / "manifest.json", manifest)
    assert files.payload()["counts"] == {"files": 2, "duplicates": 1, "pages": 3, "scanned_pages": 1}
    read = [{"read": [1, 2]}, {"read": [1]}, {"read": [1, 2], "duplicate_of": "x"}, {"read": []}]
    files.put(files.home / "prepared" / "index.json", {"files": read})
    assert files.payload()["counts"] == {"files": 2, "duplicates": 1, "pages": 3, "scanned_pages": 1}


def test_scanned_pages_are_told_while_the_request_runs_and_kept_by_the_seat_after(files: Files, tmp_path: Path) -> None:
    """The manifest goes with the matter's files at delivery. FALSIFIER: report only when the request has ended."""
    files.record()
    files.ran("eight-1", 5.0)
    files.put(
        files.side / "records" / "manifest.json", {"files": [{"pages": [{"has_text_layer": False}]}], "duplicates": []}
    )
    db = tmp_path / "audit.db"
    conn = store.connect(db)
    with conn:
        conn.execute(
            "INSERT INTO smd_owed (id, created_at, kind, request_ref, envelope_json, claimed_at) "
            "VALUES (?, '2027-01-15T07:59:00Z', 'job_request', '<a@firm.example>', ?, '2027-01-15T08:00:00Z')",
            (ROW, json.dumps({"lane": "drafting"})),
        )

    def call(requests: list[dict[str, Any]]) -> dict[str, Any]:
        return {"ok": True, **store.keep(db, requests, library_kinds=[], at="2027-01-15T09:01:00Z")}

    assert usage_report.send(files.place, call) == "sent 1"
    (files.side / "records" / "manifest.json").unlink()
    files.record(ended="filed")
    assert files.payload()["counts"]["scanned_pages"] is None and usage_report.send(files.place, call) == "sent 1"
    assert conn.execute("SELECT scanned_pages FROM drafting_usage_requests").fetchone()[0] == 1
    conn.close()


def test_a_request_nothing_was_begun_for_is_not_told_until_it_ends(files: Files) -> None:
    """The seat takes a request it is told of as begun, and a begun one never waits. FALSIFIER: tell it of one its seat
    holds for the firm's yes, and the next read lets it through."""
    files.record(stopped="awaiting_approval")
    assert usage_report.payloads(files.place) == [] and usage_report.send(files.place, Seat()).startswith("nothing")
    files.record(ended="closed:nothing_asked")
    assert [p["runs"] for p in usage_report.payloads(files.place)] == [[]]


def test_nothing_of_the_client_is_in_a_payload(files: Files) -> None:
    files.record(steps=STEPS, change="new change", said={"lead": "About Ada Example."})
    files.ran("eight-1", 5.0, agent(3.0, model_a=3.0))
    files.put(files.home / "delivered.json", {"owed_id": ROW, "at": BEGAN})
    made = {"form": "revision", "message": "Ada", "files": [{"name": "Ada Example.docx", "path": "/x", "kind": "memo"}]}
    files.put(files.root / "work/x" / f"handover-{ROW}" / "result.json", made)
    got = files.payload()
    assert (got["delivered"], got["form"], got["kinds"], got["change"]) == (True, "revision", ["memo"], "new change")
    assert "Ada" not in json.dumps(got) and "Words" not in json.dumps(got)


def test_one_request_that_does_not_read_keeps_no_other_back(files: Files, capsys: pytest.CaptureFixture[str]) -> None:
    files.record()
    files.ran("eight-1", 5.0)
    other = Files(files.root, OTHER)
    other.record(steps=["not a map"])
    other.ran("eight-1", 1.0, agent(1.0))
    (files.root / "workrunner" / "library").mkdir()
    assert [p["request"] for p in usage_report.payloads(files.place)] == [ROW]
    assert capsys.readouterr().err == f"USAGE {OTHER} unread AttributeError\n"


def test_the_dry_command_prints_and_sends_nothing(files: Files, capsys: pytest.CaptureFixture[str]) -> None:
    files.ran("eight-1", 5.0)
    files.record(ended="filed")
    assert usage_report.main(["--dry", "--seat-app", "hermes-one", "--home", str(files.root)]) == 0
    assert [p["request"] for p in json.loads(capsys.readouterr().out)["requests"]] == [ROW]
    assert not (files.root / "state/monitor" / usage_report.SENT).exists()


# ---- sending -----------------------------------------------------------------------------------------------


class Seat:
    def __init__(self, **answer: Any) -> None:
        self.answer, self.got = answer or {"ok": True}, list[list[str]]()

    def __call__(self, requests: list[dict[str, Any]]) -> dict[str, Any]:
        self.got.append([p["request"] for p in requests])
        return self.answer


def test_only_what_changed_goes_and_in_one_call(files: Files) -> None:
    other, seat = Files(files.root, OTHER), Seat()
    files.record()
    other.record()
    files.ran("eight-1", 5.0)
    other.ran("eight-1", 5.0)
    assert usage_report.send(files.place, seat) == "sent 2"
    assert usage_report.send(files.place, seat) == "nothing: none has changed"
    files.ran("eight-1", 5.0, agent(3.0))
    assert usage_report.send(files.place, seat) == "sent 1"
    assert seat.got == [[ROW, OTHER], [ROW]]


def test_what_the_seat_did_not_take_is_sent_again(files: Files) -> None:
    files.record()
    files.ran("eight-1", 5.0)
    assert usage_report.send(files.place, Seat(ok=False, error="database_busy")) == "unsent"
    assert usage_report.send(files.place, Seat()) == "sent 1"


def test_two_never_send_at_once(files: Files) -> None:
    files.record()
    files.ran("eight-1", 5.0)
    inner: list[str] = []

    def call(_requests: list[dict[str, Any]]) -> dict[str, Any]:
        inner.append(usage_report.send(files.place, Seat()))
        return {"ok": True}

    assert usage_report.send(files.place, call) == "sent 1" and inner == ["nothing: another is sending"]


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ({"ok": True, "kept": [ROW], "unknown": []}, "USAGE sent 1\n"),
        ({"ok": False, "error": "usage"}, "USAGE unsent\n"),  # an older seat, which does not have the call
        ({"ok": True}, "USAGE unsent\n"),
    ],
)
def test_the_firms_command_sends(files: Files, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                 answer: dict[str, Any], said: str) -> None:  # fmt: skip
    files.record()
    files.ran("eight-1", 5.0, agent(3.0))
    asked = list[tuple[str, list[str]]]()

    def call(op: str, requests: list[dict[str, Any]]) -> dict[str, Any]:
        asked.append((op, [p["request"] for p in requests]))
        return answer

    monkeypatch.setattr(usage_report.seat, "open_seat", lambda *_a: SimpleNamespace(call=call))
    assert usage_report.main(["--seat-app", "hermes-one", "--home", str(files.root)]) == 0
    assert capsys.readouterr().out == said and asked == [("usage_report", [ROW])]


# ---- the whole path, and the steps -------------------------------------------------------------------------


def invoiced(files: Files, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    """The seat's own invoice figures, once the request's files were read, sent and kept there."""
    db, settings = files.root / "audit.db", files.root / "customer.yaml"
    anchor = {"name": "medical-chronology-maintainer", "settings": {"chronology_package_cycle_anchor_day": 15}}
    limit = {"per_cycle_usd": 100, "tell_at_usd": 80, "ask_step_usd": 50, "work_kinds": ["medchron"]}
    settings.write_text(
        json.dumps({"personas": [{"slug": "operator", "skills": [anchor]}], "drafting_cost_limit": limit})
    )
    conn = store.connect(db)
    with conn:
        conn.execute(
            "INSERT INTO smd_owed (id, created_at, kind, request_ref, envelope_json, closed_at, claimed_at) "
            "VALUES (?, ?, 'job_request', '<a@firm.example>', ?, ?, ?)",
            (ROW, "2027-01-15T07:59:00Z", json.dumps({"lane": "medchron"}), *["2027-01-15T09:00:00Z"] * 2),
        )
    conn.close()

    def call(requests: list[dict[str, Any]]) -> dict[str, Any]:
        sent = json.loads(json.dumps(requests))
        return {"ok": True, **store.keep(db, sent, library_kinds=[], at="2027-01-15T09:01:00Z")}

    assert usage_report.send(files.place, call) == "sent 1"
    assert du.main(["--cycle", "2027-01-15", "--db", str(db), "--customer-yaml", str(settings)]) == 0
    said: dict[str, Any] = json.loads(capsys.readouterr().out)
    return said


def test_from_a_requests_files_to_the_invoice(files: Files, capsys: pytest.CaptureFixture[str]) -> None:
    files.record(steps=STEPS, ended="filed")
    for n, usd in enumerate((1.0, 6.0, 2.0), 1):
        files.ran(f"eight-{n}", 9.0, agent(usd, model_a=usd), minute=n)
    files.ran("recipe-1", 50.0, {"total_cost_usd": 20.0}, minute=2)
    files.put(files.home / "delivered.json", {"owed_id": ROW})
    said = invoiced(files, capsys)
    assert said["invoice_usd"] == 29.0 and said["step_not_recorded_usd"] == 0
    assert said["by_document_type"] == {"medical chronology": {"billed": 29.0, "underway": 0.0, "requests": 1}}
    assert {m: r["billed"] for m, r in said["by_model"].items()} == {"model-a": 9.0, "not recorded": 20.0}


@pytest.mark.parametrize(("second", "usd"), [(CLIENT_B, 80.0), (CLIENT_A, 30.0)])
def test_two_clients_chronologies_are_both_billed_and_one_begun_afresh_once(
    files: Files, capsys: pytest.CaptureFixture[str], second: str, usd: float
) -> None:
    files.record(steps={"recipe-1": "worker", "recipe-2": "worker"}, ended="filed")
    for n, (client, cost_usd) in enumerate(((CLIENT_A, 50.0), (second, 30.0)), 1):
        files.ran(f"recipe-{n}", 200.0, {"total_cost_usd": cost_usd}, minute=n)
        files.put(files.home / f"recipe/recipe-{n}" / row_recipe.UNIT, client)
    files.put(files.home / "delivered.json", {"owed_id": ROW})
    assert invoiced(files, capsys)["invoice_usd"] == usd


class Walk:
    """The Coordinator's own code, taken down every way its agents and its seat can answer."""

    def __init__(self, script: list[int]) -> None:
        self.script, self.took, self.width = script, list[int](), list[int]()
        self.names: set[str] = set()

    def pick(self, *answers: str) -> str:
        n = self.script[len(self.took)] if len(self.took) < len(self.script) else 0
        self.took.append(n)
        self.width.append(len(answers))
        return answers[n]


class Rec:
    def __init__(self, root: Path) -> None:
        self.state: dict[str, Any] = {"said": {}, "step": "", "told": "", "stopped": ""}
        self.row, self.home, self.work, self.place = ROW, root / "none", root, SimpleNamespace(repo=root)

    def save(self, **now: Any) -> None:
        self.state.update(now)

    def result(self) -> dict[str, Any]:
        return {"form": "answer"}

    def chosen(self, _files: Any) -> list[dict[str, Any]]:
        return [{"rules": {"ab12": "stated"}}]  # one laid out, which no answer below has a line of

    def tell_smd(self, *_a: str) -> None: ...

    def close(self, _how: str) -> None: ...


def walks(root: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Walk]:
    script: list[int] | None = []
    while script is not None:
        walk = Walk(script)

        def says(_rec: Any, step: str, _told: str, once: bool = False, walk: Walk = walk) -> str:
            walk.names.add(step)
            if step.startswith("lead"):
                return "CHANGE: new change\nLEAD: PLAN"
            if step.startswith("verdict"):
                return walk.pick("VERDICT: RIGHT", "VERDICT: WRONG")
            return walk.pick("VERDICT: RIGHT", "VERDICT: WRONG", "Not sure.") if step.startswith(("ch", "co")) else "Done"  # fmt: skip

        route = SimpleNamespace(
            TOOLS="", settings={}, ours=lambda: "ok", lay=lambda _n: "ok",
            finish=lambda walk=walk: walk.pick("delivered", finish.NEW_EMAIL, reply.PAPERS_SINCE),
            unfit=lambda: "refused: a line of it is empty",  # a fit one only names fewer steps
            sent_back=lambda *_a, walk=walk: "" if _a else walk.pick("", "refused: it names no matter"),
        )  # fmt: skip
        with monkeypatch.context() as m:
            m.setattr(coordinator.agents, "run", says)
            m.setattr(coordinator, "Route", lambda _rec, _seat, route=route: route)
            m.setattr(coordinator.save, "load", lambda _at: {"message": "The reply."})
            m.setattr(changes, "listed", lambda *_a: [])
            m.setattr(changes, "keep_read", lambda *_a: None)
            m.setattr(coordinator.take, "routine", lambda _home: "")
            how = coordinator.Coordinator(Rec(root), None, sleep=lambda _s: None).run()  # type: ignore[arg-type]
        assert how.startswith(("filed", "person:")), how
        yield walk
        script = next(
            ([*walk.took[:n], walk.took[n] + 1] for n in reversed(range(len(walk.took))) if walk.took[n] + 1 < walk.width[n]),
            None,
        )  # fmt: skip


def test_every_step_the_coordinator_can_name_is_billed_or_free(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names: set[str] = set()
    for walk in walks(tmp_path, monkeypatch):
        names |= walk.names
    assert names <= du.BILLED_STEPS | du.FREE_STEPS and not du.BILLED_STEPS & du.FREE_STEPS
    assert names == (du.BILLED_STEPS | du.FREE_STEPS) - {"finish", "routine"}  # and none is kept that no run has
