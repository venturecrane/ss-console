"""The rehearsal's guarantees: no file stage, no write to the seat, no touch of
the kind's state, the read limit, the report, and the one-line verdict."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from litigation_testkit import M1, M2, LitSeat, ScriptedLit, make_inputs, matter_docs
from tasks import __main__ as cli
from tasks.litigation import manifest, rehearse

TODAY = dt.date(2026, 10, 7)


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, pricing_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())
    work_kind_state = tmp_path / "volume" / "litigation" / "state"
    monkeypatch.setenv(manifest.DATA_ENV, str(tmp_path / "volume"))
    monkeypatch.delenv(manifest.STATE_ENV, raising=False)
    assert manifest.state_dir() == work_kind_state


def _seat() -> LitSeat:
    # The same paper names as matter 1 (the scripted model cites by name), new
    # ids, saved on the two weekdays before "today" for the projection.
    when = {"f-c1": "2026-10-06T09:00:00", "f-p1": "2026-10-05T09:00:00"}
    m2 = [("m2" + fid[1:], name, blob, when.get(fid, "2026-01-02T09:00:00")) for fid, name, blob, _w in matter_docs()]
    return LitSeat({M1: matter_docs(), M2: m2})


def _inputs(tmp_path: Path, seed: bool = True) -> Path:
    root = make_inputs(tmp_path / "inputs")
    if seed:
        b = root / "baseline"
        (b / "matters").mkdir(parents=True, exist_ok=True)
        (b / "manifest").mkdir(exist_ok=True)
        (b / "baseline.json").write_text(json.dumps({"source": "test"}))
        (b / "matters" / f"{M2}.json").write_text(json.dumps({"fields_read": ["case", "defendants", "discovery"]}))
        (b / "manifest" / f"{M2}.json").write_text(
            json.dumps({"m2-p1": "", "m2-a1": "", "m2-b1": ""})
        )  # the complaint is new since the seed
    return root


def _rehearsal(tmp_path: Path, client: ScriptedLit, seat: LitSeat, **kw) -> rehearse.RehearsalRun:
    jd = tmp_path / "job"
    rehearse.ensure_task(jd, "example", [])
    return rehearse.RehearsalRun(
        jd,
        report_path=tmp_path / "report.json",
        inputs_dir=str(_inputs(tmp_path)),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=kw.pop("state_dir", tmp_path / "rstate"),
        seat_factory=lambda: seat,
        client=client,
        log=lambda m: None,
        today=lambda: TODAY,
        **kw,
    )


def test_a_rehearsal_files_nothing_writes_nothing_and_reports(tmp_path):
    seat = _seat()
    r = _rehearsal(tmp_path, ScriptedLit(), seat)
    v = r.run()
    assert v.verdict == "held" and v.reason.startswith("rehearsal: ") and v.files == [] and v.folder_id == ""
    assert seat.created == [] and seat.sent == []
    st = r._state()
    assert "file" not in st and "report" not in st and st["book"]["status"] == "done"
    assert r._out().is_file()  # the workbook is built (and leak-scanned), never filed
    rep = json.loads((tmp_path / "report.json").read_text())
    assert rep["counts"]["matters_inventoried"] == 2 and rep["counts"]["matters_read"] == 2
    assert rep["counts"]["state_seeded_from_inputs"] is True
    assert rep["cents"]["total"] > 0 and rep["cents"]["by_stage"]["read1"] > 0
    assert set(rep["cents"]["by_model"]) == {"claude-sonnet-5"}
    assert rep["peak_rss"]["self"] > 0 and set(rep["stages"]) == set(rehearse.REHEARSAL_STAGES)
    p = rep["projection"]
    assert "dateModified" in p["method"] and len(p["weekdays"]) == 5 and p["projected_monthly_cents"] is not None
    # a new complaint re-reads case + defendants; a new proof of service, the same two
    assert p["weekdays"]["2026-10-06"] == {"matters": 1, "groups": 2}
    assert p["weekdays"]["2026-10-05"] == {"matters": 1, "groups": 2}
    assert "Incremental refresh" in p["method"] and p["measured_cents_per_group"] > 0


def test_the_work_kinds_state_is_never_touched(tmp_path):
    r = _rehearsal(tmp_path, ScriptedLit(), _seat())
    assert r.run().verdict == "held"
    assert not (tmp_path / "volume").exists()
    assert (tmp_path / "rstate" / "baseline.json").is_file()
    assert not (tmp_path / "rstate" / "matters" / f"{M1}.json").exists()  # nothing committed
    with pytest.raises(rehearse.RehearsalError, match="kind's own"):
        _rehearsal(tmp_path, ScriptedLit(), _seat(), state_dir=manifest.state_dir())


def test_the_read_only_seat_refuses_a_write_before_it_is_made(tmp_path):
    seat = _seat()
    ro = rehearse.ReadOnlySeat(seat)
    with pytest.raises(Exception, match="read-only"):
        ro.create_folder("m", "Litigation Status")
    with pytest.raises(Exception, match="read-only"):
        ro.add_file("m", "f", "x.xlsx", b"x")
    assert seat.created == [] and seat.sent == [] and ro.writes_refused == 2
    assert ro.list_files(M1)  # reads pass through


def test_the_read_limit_reads_named_matters_first_but_lists_them_all(tmp_path):
    client = ScriptedLit()
    r = _rehearsal(tmp_path, client, _seat(), read_limit=1, read_matters=[M2])
    assert r.run().verdict == "held"
    rep = json.loads((tmp_path / "report.json").read_text())
    c = rep["counts"]
    assert c["matters_inventoried"] == 2 and c["matters_read_ids"] == [M2] and c["would_read_without_limit"] == 2
    assert r._plan()[M1]["limited_out"]["read_groups"]
    assert rehearse.pick(
        {
            "a": {"read_groups": ["case"], "audit": "all", "candidates": [1]},
            "b": {"read_groups": ["case"], "audit": "all", "candidates": [1, 2, 3]},
            "c": {"read_groups": [], "audit": "none", "candidates": [1, 2, 3, 4]},
        },
        2,
        [],
    ) == ["b", "a"]


def test_the_cli_rehearsal_prints_one_held_line(tmp_path, monkeypatch, capsys):
    seat = _seat()
    monkeypatch.setattr("document_deliverables.seat.wire.seat.open_seat", lambda slug: seat)
    from tasks.litigation import run as run_mod

    real = run_mod.LitigationRun.__init__

    def scripted(self, *a, **k):
        real(self, *a, **{**k, "client": ScriptedLit(), "today": lambda: TODAY})

    monkeypatch.setattr(run_mod.LitigationRun, "__init__", scripted)
    inputs = _inputs(tmp_path)
    code = cli.main(
        [
            "litigate",
            str(tmp_path / "job"),
            "--inputs",
            str(inputs),
            "--pricing",
            str(tmp_path / "pricing.json"),
            "--rehearse",
            str(tmp_path / "rep.json"),
            "--state-dir",
            str(tmp_path / "s"),
            "--read-limit",
            "1",
        ]
    )
    out = capsys.readouterr().out.strip().splitlines()
    assert code == 1 and len(out) == 1 and json.loads(out[0])["reason"].startswith("rehearsal: ")
    assert (tmp_path / "rep.json").is_file() and seat.sent == [] and not (tmp_path / "volume").exists()


def test_a_read_limit_without_rehearse_is_refused(tmp_path, capsys):
    code = cli.main(["litigate", str(tmp_path / "job"), "--inputs", str(_inputs(tmp_path)), "--read-limit", "2"])
    v = json.loads(capsys.readouterr().out)
    assert code == 2 and v["reason"].startswith("rehearsal: ")


def test_rtf_and_doc_degrade_without_striprtf_or_antiword(tmp_path, monkeypatch):
    import builtins
    import shutil

    from tasks.litigation import extract

    real_import = builtins.__import__

    def no_striprtf(name, *a, **k):
        if name.startswith("striprtf") or name.startswith("RTFDE"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_striprtf)
    monkeypatch.setattr(shutil, "which", lambda n: None)
    (tmp_path / "a.rtf").write_bytes(rb"{\rtf1\ansi Answer filed 04/30/2026\par}")
    rec = extract.extract_file(tmp_path / "a.rtf", ".rtf", tmp_path / "a.txt", None)
    assert rec["ok"] and "Answer filed" in (tmp_path / "a.txt").read_text()
    (tmp_path / "b.doc").write_bytes(b"\xd0\xcf\x11\xe0 word")
    assert extract.extract_file(tmp_path / "b.doc", ".doc", tmp_path / "b.txt", None)["problem"].startswith(
        "doc_unreadable"
    )
    (tmp_path / "c.rtf").write_bytes(rb"{\rtf1\ansi{\fonttbl{\f0 Times;}}}")
    assert extract.extract_file(tmp_path / "c.rtf", ".rtf", tmp_path / "c.txt", None)["problem"].startswith(
        "empty_text"
    )


def _tree(root: Path) -> dict[str, str]:
    import hashlib

    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()
    }


def test_read_limit_zero_counts_ocr_pages_pays_nothing_and_writes_no_cache_or_state(tmp_path, monkeypatch):
    """2026-10-24: a rehearsal measures the OCR a real run would buy (cache
    misses only), at $0, and leaves the text cache and the kind state as it
    found them."""
    from document_deliverables.matter_file.papers import textcache
    from jobs_testkit import make_pdf

    cache = tmp_path / "volume" / "litigation" / "textcache"
    monkeypatch.setenv(textcache.DATA_ENV, str(tmp_path / "volume"))
    textcache.TextCache(cache, method_version="other", log=lambda m: None).put_text(
        "e" * 64, "an older entry", scanned_pages=0, matter_id=M2
    )
    before = _tree(cache), _tree(manifest.state_dir())
    seat = _seat()
    blob = make_pdf(["", "", "A printed page with enough text to carry a text layer."])
    seat.per[M1].append({**seat.per[M1][0], "id": "f-s1", "name": "Summons scan", "size": len(blob)})
    seat.blobs["f-s1"] = blob
    client = ScriptedLit()
    r = _rehearsal(tmp_path, client, seat, read_limit=0)
    assert r.run().verdict == "held"
    rep = json.loads((tmp_path / "report.json").read_text())
    c = rep["counts"]
    assert c["matters_read"] == 0 and c["ocr_pages_needed"] == 2
    assert c["ocr_pages_by_model"] == {"claude-sonnet-5": 2}
    assert client.calls == [] and rep["cents"]["total"] == 0
    assert textcache.REHEARSAL_MARK in (r.data / "m" / M1 / "txt" / "f-s1.txt").read_text()
    assert (_tree(cache), _tree(manifest.state_dir())) == before
    rows = [json.loads(x) for x in (r.data / "ocr-needed.jsonl").read_text().splitlines()]
    assert sorted((x["file_id"], x["page"]) for x in rows) == [("f-s1", 1), ("f-s1", 2)]
    p = rep["projection"]
    assert p["ocr_cents_needed"] == round(2 * p["ocr_cents_per_page"], 2) > 0 and "ocr_cents_needed" in p["method"]
    assert "_ocr" not in rep["matters"]  # one OCR figure, from the counting stub


def test_a_fetch_that_would_not_fit_is_recorded_not_raised(tmp_path, monkeypatch):
    from tasks.litigation import fetch as fetch_mod

    monkeypatch.setattr(fetch_mod, "free_bytes", lambda _p: 0)
    r = _rehearsal(tmp_path, ScriptedLit(), _seat(), read_limit=0)
    assert r.run().verdict == "held"
    assert r._state()["fetch_refusal"].startswith("disk_short")
    assert json.loads((tmp_path / "report.json").read_text())["counts"]["fetch_refusal"].startswith("disk_short")


def test_a_court_only_rehearsal_never_fetches_for_discovery(tmp_path, monkeypatch):
    r = _rehearsal(tmp_path, ScriptedLit(), _seat(), read_limit=0)
    out = {
        "read_groups": [],
        "audit": "none",
        "candidates": ["x"],
        "limited_out": {"read_groups": ["discovery"], "audit": "none"},
    }
    (r.data / "plan.json").write_text(json.dumps({M1: out}))
    monkeypatch.setattr(r, "_court_only", lambda: True)
    assert r._active() == []
    monkeypatch.setattr(r, "_court_only", lambda: False)
    assert r._active() == [M1]


def test_a_rehearsal_is_never_blocked_or_metered_by_the_list_allowance(tmp_path, monkeypatch):
    """The cycle's list allowance (2026-10-24) is the kind's check at task start,
    on a broker row. A rehearsal has neither: it runs to its own held verdict
    with the allowance check and its broker read both wired to explode, and it
    leaves no ledger row a cycle could count."""
    from tasks.litigation_work_kind import LitigationBroker, LitigationWorkKind

    def boom(*_a, **_k):
        raise AssertionError("a rehearsal consulted the list allowance")

    monkeypatch.setattr(LitigationWorkKind, "_allowance_reason", boom)
    monkeypatch.setattr(LitigationBroker, "list_allowance", boom)
    v = _rehearsal(tmp_path, ScriptedLit(), _seat()).run()
    assert v.verdict == "held" and v.reason.startswith("rehearsal: ")


def test_a_zero_read_rehearsal_prints_a_stored_list_as_it_was_and_names_what_its_events_do_not_give(tmp_path):
    """The $0 replay of the status derivation: a report stored before it, its
    statuses asserted and no ``status_from``, read against a key written first."""
    from tasks.litigation import answerkey, vocab

    state = tmp_path / "rstate"
    (state / "matters").mkdir(parents=True)
    (state / "manifest").mkdir()
    (state / "baseline.json").write_text(json.dumps({"source": "test"}))
    src = {"file_id": "m2-p1", "name": "POS Delta.pdf", "doc_date": None}
    served = {"date": "2026-04-10", "method": "personal", "source": src}
    blank = {"date": None, "source": None}
    stored = {
        "fields_read": ["case", "defendants", "discovery"],
        "number": "100002",
        "firm_role": "plaintiff",
        "case_status": {"value": vocab.ACTIVE, "detail": None, "source": src},
        "complaint_filed": {"date": "2026-03-02", "source": src},
        "next_court_date": {"date": None, "event": None, "source": None},
        "discovery_propounded": [],
        "discovery_served_on_client": [],
        "matter_flags": [],
        "defendants": [
            {"name": "Delta Example", "status": vocab.D_DISMISSED, "served": served, "answered": blank, "flags": []},
            {
                "name": "Echo Example",
                "status": vocab.SERVED_NO_ANSWER,
                "served": served,
                "answered": blank,
                "flags": [],
            },
            {"name": "Foxtrot Example", "status": vocab.NOT_SERVED, "served": served, "answered": blank, "flags": []},
        ],
    }
    (state / "matters" / f"{M2}.json").write_text(json.dumps(stored))
    (state / "manifest" / f"{M2}.json").write_text(json.dumps({}))
    key = answerkey.from_state(state)
    assert key == {f"{M2}#0": vocab.D_DISMISSED, f"{M2}#1": vocab.SERVED_NO_ANSWER, f"{M2}#2": vocab.NOT_SERVED}

    client = ScriptedLit()
    assert _rehearsal(tmp_path, client, _seat(), read_limit=0).run().verdict == "held"
    rep = json.loads((tmp_path / "report.json").read_text())
    assert client.calls == [] and rep["cents"]["total"] == 0 and rep["counts"]["matters_read"] == 0
    got = answerkey.compare(rep, key)
    assert got["printed_differs"] == [] and got["missing_from_report"] == [] and got["not_in_key"] == []
    assert {(r["index"], r["class"], r["from_events"]) for r in got["from_events_differs"]} == {
        (0, answerkey.NOT_ON_FILE, vocab.SERVED_NO_ANSWER),
        (2, answerkey.DISAGREES, vocab.SERVED_NO_ANSWER),
    }
    sd = rep["status_derivation"]
    assert sd["checked"] == 3 and sd["by_status_from"] == {"stored": 3}
    assert sd["by_class"] == {answerkey.NOT_ON_FILE: 1, answerkey.SAME: 1, answerkey.DISAGREES: 1}
    assert "Delta Example" not in json.dumps(sd)  # by index, never by name
    assert json.loads((state / "matters" / f"{M2}.json").read_text()) == stored
