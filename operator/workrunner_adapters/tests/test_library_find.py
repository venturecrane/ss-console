"""A kind the library holds no example of, filled from the firm's own papers by a reader (2026-12-22): the lead
at request time (row_tools examples-find / examples-keep) and the keeper's reader pass ahead of time (stock_reader).
What a paper is and whose is the reader's; code checks exactly, stores, caps and never dead-ends. The firm, its
seat and its papers are the keeper's invented world (stock_world.py); the reader is a fake. Every name, id and word
here is invented."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the jobs venv's")
pytest.importorskip("jobs.firmbase.own_papers", reason="the jobs runner is the jobs venv's")

from workrunner_adapters import library_find as F
from workrunner_adapters import row_examples, seat_stock, stock_keeper as K
from workrunner_adapters import stock_keeper_state as S
from workrunner_adapters import stock_reader as R
from workrunner_adapters.tests import stock_world as W
from workrunner_adapters.tests import voice_fake

AVERY, BLAIR = W.ATTORNEYS[0], W.ATTORNEYS[1]
ROW = "01HFINDFINDFINDFINDFINDFIN"
#: A kind no registry names, as a reader would name it from the firm's papers.
LIEN = "Notice of Lien Example"
LIEN_KEY = "notice_of_lien_example"


def _signed(title: str, signer: str, token: str) -> bytes:
    top = [f"{signer} (SBN 300)", "Example Law Group", title]
    return W.docx([*top, *[f"para{token} {i}" for i in range(80)], "Respectfully submitted,", signer])


def _root_writer(side: dict[str, Any]) -> dict[str, Any]:
    """The root writer's own refusals (library_accept.refusals) on what the broker spooled: the seat's acceptance
    as it would run it, but for the examples switch the seat's customer.yaml holds."""
    import base64
    import importlib.util
    import sys

    if importlib.util.find_spec("establish_intake") is None:  # CI's jobs venv: the overlay's own tree
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hermes-smd-overlay"))
    from establish_intake import library_accept as LA

    acc = LA.Acceptance(kind=side["kind"], attorney=side.get("attorney"), file_id=str(side["source_file_id"]),
                        version="v", contract="example", accepted_by="smd:test", accepted_at="now",
                        data=base64.b64decode(side["data_b64"]), set_type=side.get("set_type"))  # fmt: skip
    refused = [r for r in LA.refusals(acc)[0] if r != LA.EXAMPLES_HELD]
    return {"status": "rejected", "reasons": refused} if refused else {"status": "installed", "reasons": []}


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> W.World:
    w = W.firm(tmp_path)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    w.answer = _root_writer
    w.add("M02", "N1", "Notice of Lien - Example.docx", _signed("NOTICE OF LIEN", AVERY, "n1"), "2026-07-01T00:00:00Z")
    w.add("M03", "N2", "Notice of Lien to Insurer.docx", _signed("NOTICE OF LIEN", BLAIR, "n2"), "2026-08-01T00:00:00Z")
    w.add(
        "M04",
        "N3",
        "Lien Notice OURS.docx",
        _signed("NOTICE OF LIEN", AVERY, "n3"),
        "2026-09-01T00:00:00Z",
        owner="U-op",
    )
    w.record([("r1", "2026-08-30T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M04/documents/files",
                                                  "returned_id": "N3", "status": 200})])  # fmt: skip
    seat = W.seat(w, monkeypatch)
    assert K.Keeper(seat, S.home(tmp_path / "wr"), log=lambda _m: None).run() == "ok"  # listings and the record
    return w


class Seat:
    """The workspace's seat calls as the lead's tools make them: files pulled from the world, the library read
    from what the writer installed (as the seat's library script reads its ledger, by kind)."""

    def __init__(self, world: W.World) -> None:
        self.w, self.pulled = world, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_files":
            self.pulled.append(args["matter_id"])
            out, failed = {}, {}
            for fid, name in args["files"].items():
                if fid not in self.w.blobs:
                    failed[fid] = "not_read"
                    continue
                (Path(args["dest"]) / name).write_bytes(self.w.blobs[fid])
                out[fid] = hashlib.sha256(self.w.blobs[fid]).hexdigest()
            return {"ok": True, "sha256": out, "failed": failed}
        if op == "library":
            held = [e for e in self.w.examples if e["kind"] == args["kind"]]
            for i, e in enumerate(held):
                (Path(args["examples_dir"]) / f"example {i}.docx").write_bytes(self.w.blobs[e["file_id"]])
            return {"ok": True, "kinds": sorted({e["kind"] for e in self.w.examples})}
        if op == "voice":
            return voice_fake.answer(args)
        return {"ok": True, "whose": {}} if op == "lead_attorney" else {"ok": True}


def _stock(world: W.World, monkeypatch: pytest.MonkeyPatch) -> Any:
    return W.seat(world, monkeypatch)


def _row_home(world: W.World) -> Path:
    home = world.root / "wr" / ROW
    home.mkdir(parents=True, exist_ok=True)
    return home


def test_a_kind_no_list_names_goes_round_trip_from_the_lead_to_its_next_lay(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The open kind end to end: the lead finds the firm's own papers of a kind no registry names, keeps one by
    the reader's name for the kind, the broker's real verb and the root writer's own checks take it, and the
    library read lays it out for the next draft of that kind.

    FALSIFIER: the library's slots were a typed list, so the firm's complaints, and any kind nobody listed, had
    no place to go: three were drafted from no example of the firm's own."""
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    assert row_examples.find(seat, home, LIEN, stock) == "2"
    out = capsys.readouterr().out
    assert "=== CANDIDATE N2" in out and "=== CANDIDATE N1" in out and "N3" not in out  # ours never shown
    assert out.index("CANDIDATE N2") < out.index("CANDIDATE N1")  # newest first
    folder = row_examples.folder(home, LIEN)
    assert sorted(p.name for p in folder.glob("*.docx")) == ["N1.docx", "N2.docx"]
    where = {"attorney": AVERY.upper(), "why": "a signed notice to a lienholder", "describe": "A notice of lien"}
    said = row_examples.keep(seat, home, {"id": ROW, "matter_id": "M09"}, LIEN, "N1", where, stock)
    assert said == "1", capsys.readouterr().out
    assert [(e["file_id"], e["kind"]) for e in world.examples if e["kind"] == LIEN_KEY] == [("N1", LIEN_KEY)]
    assert not folder.exists()  # the firm's papers pulled for the find are gone once one is kept
    laid = home / "library" / LIEN_KEY / "examples"
    assert [p.read_bytes() for p in laid.glob("*.docx")] == [world.blobs["N1"]]
    kept = S.read_json(S.home(world.root / "wr") / F.KEPT, {})
    assert kept["N1"]["by"] == "lead" and kept["N1"]["attorney"] == AVERY
    assert F.kinds(S.home(world.root / "wr"))[LIEN_KEY]["describe"] == "A notice of lien"


@pytest.mark.parametrize(
    ("fid", "where", "said"),
    [
        ("N9", {"attorney": AVERY, "why": "w"}, "not_from_this_find"),
        ("N2", {"attorney": "Nobody Atall", "why": "w", "describe": "d"}, "refused"),
        ("N2", {"attorney": BLAIR, "why": ""}, "refused"),
        ("N2", {"attorney": BLAIR, "why": "w"}, "refused"),  # a new kind with no description
    ],
)
def test_a_keep_is_checked_exactly_and_nothing_is_submitted_when_it_fails(
    world: W.World, monkeypatch: pytest.MonkeyPatch, fid: str, where: dict[str, Any], said: str
) -> None:
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    before = list(world.submitted)
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, fid, where, stock) == said
    assert world.submitted == before


def test_an_operator_upload_is_refused_even_when_the_record_grows_after_the_find(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat, stock, home, keeper = Seat(world), _stock(world, monkeypatch), _row_home(world), S.home(world.root / "wr")
    row_examples.find(seat, home, LIEN, stock)
    doc = S.read_json(keeper / "record.json", {})
    doc["rows"].append({"phase": "result", "method": "PUT", "path": "/matters/M02/documents/files/N1/content",
                        "status": 200, "ts": "2026-09-02T00:00:00Z"})  # fmt: skip
    S.write_json(keeper / "record.json", doc)
    where = {"attorney": AVERY, "why": "w", "describe": "d"}
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "refused"


def test_a_seat_before_open_kinds_is_said_in_one_line_and_never_waited_on(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from jobs.library_setup import stock as stock_mod

    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    monkeypatch.setattr(stock_mod, "open_example_kind", lambda _k: False)  # the seat's older stock
    where = {"attorney": AVERY, "why": "w", "describe": "d"}
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "seat_behind"
    assert "THE SEAT HAS NOT TAKEN THE RELEASE" in capsys.readouterr().out


def test_a_settled_row_keeps_none_of_the_papers_a_find_pulled(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    from workrunner_adapters import seat_home

    seat, home = Seat(world), _row_home(world)
    row_examples.find(seat, home, LIEN, _stock(world, monkeypatch))
    assert row_examples.folder(home, LIEN).is_dir()
    seat_home.drop_matter_side(home)
    assert not row_examples.folder(home, LIEN).exists()


def test_the_kinds_named_are_capped_and_the_cap_is_said(tmp_path: Path) -> None:
    keeper = tmp_path / "k"
    for i in range(F.MAX_KINDS):
        assert F.name_kind(keeper, f"kind_{i:03d}", "d", "reader") == ""
    assert F.name_kind(keeper, "one_more", "d", "reader") == "kinds_cap"
    assert F.name_kind(keeper, "kind_001", "", "reader") == ""  # a kind already named needs no description
    assert F.name_kind(keeper, "demand_letter", "d", "reader") == "registry_kind_needs_its_slot"


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Notice of Lien", "notice_of_lien"),
        ("  MEMO  ", "memo"),
        ("demand_letter.pre_suit", "demand_letter.pre_suit"),
        ("../../etc", "etc"),
        ("!!!", None),
        ("9 lives", None),
    ],  # fmt: skip
)
def test_a_readers_name_for_a_kind_becomes_one_slot_key(name: str, key: str | None) -> None:
    assert F.kind_key(name) == key


def test_the_extract_shows_both_ends_tables_and_footers(tmp_path: Path) -> None:
    import io

    import docx

    d = docx.Document()
    for i in range(100):
        d.add_paragraph(f"line {i}")
    d.add_table(rows=1, cols=2).rows[0].cells[0].text = "cell text"
    d.sections[0].footer.paragraphs[0].text = "footer words"
    buf = io.BytesIO()
    d.save(buf)
    (tmp_path / "x.docx").write_bytes(buf.getvalue())
    got = F.extract(tmp_path / "x.docx").splitlines()
    assert got[0] == "line 0" and got[F.HEAD - 1] == f"line {F.HEAD - 1}" and "line 50" not in got
    assert "line 99" in got and "cell text |" in got and "[margin] footer words" in got


# ---- the reader pass ---------------------------------------------------------------------------------------------


def _caps(world: W.World, monkeypatch: pytest.MonkeyPatch, caps: dict[str, Any] | None) -> Path:
    repo = world.root / "repo"
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    wr: dict[str, Any] = {"stock_keeper": True, **({"stock_reader": caps} if caps is not None else {})}
    ws = {"x": {"app": "ops-x", "seat_app": "hermes-x", "workrunner": wr}}
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps({"workspaces": ws}))
    monkeypatch.setenv("OPS_REPO", str(repo))
    return repo


def _reader(world: W.World, stock: Any, judge: dict[str, tuple[str, str]], cost: float | None = 0.4):
    """A fake reader: keeps or turns down each candidate it was shown, by the verbs, and spends ``cost``."""
    wr, seen = world.root / "wr", []

    def launcher(argv: list[str], _repo: Path) -> tuple[float | None, str]:
        msg = argv[argv.index("-p") + 1]
        seen.append(argv)
        for fid in [line.split()[2] for line in msg.splitlines() if line.startswith("=== CANDIDATE ")]:
            if fid in judge:
                attorney, kind = judge[fid]
                R.keep(wr, "hermes-x", fid, attorney, kind, "a signed paper", "A notice of lien", stock)
            else:
                R.verdict(wr, fid, "not")
        return cost, ""

    return launcher, seen


def test_the_reader_never_launches_unless_its_caps_are_named(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    for caps in (None, {"first_fill_max_usd": 0, "daily_max_usd": 5}, {"first_fill_max_usd": "x"}):
        repo = _caps(world, monkeypatch, caps)
        launcher, seen = _reader(world, None, {})
        assert R.run(world.root / "wr", "hermes-x", repo, launcher=launcher) == "STOCKREADER off"
        assert seen == []


def test_the_reader_judges_once_keeps_by_code_and_stops_at_its_caps(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a reader the code did not cap or check spends the client's key without end and writes what it
    likes; here every keep passes the checks of a lead's, a verdict is never read twice, and the caps hold."""
    repo = _caps(world, monkeypatch, {"first_fill_max_usd": 1.0, "daily_max_usd": 0.5})
    stock, seat, wr = _stock(world, monkeypatch), Seat(world), world.root / "wr"
    launcher, seen = _reader(world, stock, {"N1": (AVERY, LIEN), "N2": ("Nobody Atall", LIEN)}, cost=0.3)
    got = R.run(wr, "hermes-x", repo, seat, stock, launcher, running=lambda: False)
    assert got.startswith("STOCKREADER ran ") and got.split()[3] == "1", got
    argv = seen[0]
    assert argv[argv.index("--max-budget-usd") + 1] == "0.50" and argv[argv.index("--model") + 1]
    assert "--permission-mode" in argv and "--output-format" in argv and "-p" in argv
    assert [e["file_id"] for e in world.examples if e["kind"] == LIEN_KEY] == ["N1"]
    assert S.read_json(S.home(wr) / F.KEPT, {})["N1"]["by"] == "reader"
    assert not (S.home(wr) / F.CANDIDATES).exists()
    shown = sum(1 for line in argv[argv.index("-p") + 1].splitlines() if line.startswith("=== CANDIDATE "))
    assert shown == min(R.MAX_CANDIDATES, shown) and "N3" not in argv[argv.index("-p") + 1]
    # The day's cap: 0.30 spent of 0.50, so the next pass is given 0.20 and judges only what it has not.
    blob = _signed("NOTICE OF LIEN", BLAIR, "n4")  # a paper the firm saved since
    world.add("M05", "N4", "Notice of Lien Two.docx", blob, "2026-10-01T00:00:00Z")
    cached = S.read_json(S.home(wr) / "listing" / "M05.json", {})
    S.write_json(S.home(wr) / "listing" / "M05.json", {"rows": [*cached["rows"], world.files["M05"][-1]]})
    launcher2, seen2 = _reader(world, stock, {}, cost=None)  # a run whose spend cannot be read counts all given
    second = R.run(wr, "hermes-x", repo, seat, stock, launcher2, running=lambda: False)
    assert seen2, second
    msg2 = seen2[0][seen2[0].index("-p") + 1]
    assert seen2[0][seen2[0].index("--max-budget-usd") + 1] == "0.20" and "CANDIDATE N1 " not in msg2
    capped = R.run(wr, "hermes-x", repo, seat, stock, _reader(world, stock, {})[0], running=lambda: False)
    assert capped.startswith("STOCKREADER capped 0.50 "), capped


def test_the_reader_waits_while_anything_else_runs(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _caps(world, monkeypatch, {"first_fill_max_usd": 5, "daily_max_usd": 5})
    launcher, seen = _reader(world, None, {})
    got = R.run(world.root / "wr", "hermes-x", repo, Seat(world), None, launcher, running=lambda: True)
    assert got == "STOCKREADER skipped others_running" and seen == []
    assert R.others_running(world.root, ps=lambda: "x ops-workrunner-run y") and R.others_running(
        world.root, ps=lambda: ""
    )
    assert not R.others_running(world.root, ps=lambda: "bash\nsleep 1")


def test_reader_dry_prints_counts_only(world: W.World) -> None:
    line = R.dry(world.root / "wr")
    words = line.split()
    assert words[:3] == ["STOCKREADER", "dry", "candidates"] and int(words[3]) > 0
    assert int(words[5]) == int(words[3]) * F.EXTRACT_MAX_BYTES and words[7] == str(F.HEAD + F.TAIL)


def test_the_reader_is_launched_as_a_lead_is_on_the_clients_key() -> None:
    argv = R.command("msg", 1.234, Path("/repo"))
    assert argv[1].endswith("/claude") and argv[2:4] == ["-p", "msg"] and "1.23" in argv
    assert argv[argv.index("--settings") + 1].endswith("finisher/lead-settings.json")
    assert R.BRIEF.is_file()
    shutil.rmtree(Path("/nonexistent-never"), ignore_errors=True)
