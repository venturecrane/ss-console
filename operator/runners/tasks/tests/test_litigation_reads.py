"""The read tools and how answers become state, and the two holds a run can
reach after the reads: an unresolved settlement hit, an unexplained change."""

from __future__ import annotations

import datetime as dt
import json
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace

import pytest

from litigation_testkit import M1, LitSeat, ScriptedLit, good_result, make_inputs, make_task, matter_docs
from tasks.litigation import read, vocab
from tasks.litigation.run import LitigationRun
from tasks.litigation.tools import MatterContext, ReadIncomplete, run_loop
from jobs_testkit import make_pdf

TODAY = dt.date(2026, 10, 7)


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def _ctx(tmp_path: Path, seat: LitSeat) -> MatterContext:
    return MatterContext(M1, seat.list_files(M1), tmp_path, 40, seat=seat, log=lambda m: None)


def test_fetch_doc_opens_a_paper_on_request_and_pages_long_text(tmp_path):
    seat = LitSeat({M1: matter_docs()})
    ctx = _ctx(tmp_path, seat)
    n = ctx.by_id["f-a1"]
    out = ctx.fetch_doc({"doc": n})
    assert "Answer Delta.pdf" in out and "ANSWER OF DEFENDANT" in out and "(more: call fetch_doc with offset 40)" in out
    assert seat.mints  # it was fetched from the seat just now
    assert "Filed April 30, 2026" in ctx.fetch_doc({"doc": n, "offset": 40})
    assert "ANSWER OF DEFENDANT" in ctx.search_text({"pattern": "answer of defendant"})
    assert ctx.fetch_doc({"doc": 999}) == "unknown doc number"


def test_a_missing_file_reads_as_missing_never_as_absent(tmp_path):
    seat = LitSeat({M1: matter_docs()})
    seat.gone.add("f-p1")
    ctx = _ctx(tmp_path, seat)
    ctx.chunk_chars = 500
    assert "content is missing" in ctx.fetch_doc({"doc": ctx.by_id["f-p1"]})
    assert ctx.integrity == {"f-p1": "missing_in_smokeball"}


def test_view_page_returns_the_page_image(tmp_path):
    ctx = _ctx(tmp_path, LitSeat({M1: matter_docs()}))
    got = ctx.view_page({"doc": ctx.by_id["f-p1"], "page": 1})
    assert got[1]["type"] == "image" and got[1]["source"]["media_type"] == "image/png"


def test_the_loop_stops_at_its_cap(tmp_path):
    from tasks.ledger import Ledger
    from tasks.llm import Doorway

    ctx = _ctx(tmp_path, LitSeat({M1: matter_docs()}))
    client = ScriptedLit(never_finish=True)
    d = Doorway(ledger=Ledger(tmp_path / "l.jsonl"), client=client, log=lambda m: None)
    with pytest.raises(ReadIncomplete):
        run_loop(
            d,
            "litigation_read",
            model="m",
            system="s",
            user="u",
            ctx=ctx,
            final_tool=read.RECORD_RESULT,
            max_iterations=3,
        )
    assert len(client.calls) == 2 + 2  # two exploring calls under a cap of 3, then two answer-now turns
    assert all(not c.get("tools") or c["tools"][-1]["name"] == "record_result" for c in client.calls)


def test_a_read_keeps_the_sent_date_only_when_it_answered_for_it(tmp_path):
    """The read marker (2026-10-24): a read that recorded sent_for_service,
    dated or not, read for it; one that left the key out did not, and the list
    must say "Not read yet", never "Not in file"."""
    ctx = _ctx(tmp_path, LitSeat({M1: matter_docs()}))
    n = {k: ctx.by_id[k] for k in ("f-c1", "f-p1", "f-a1")}
    res = read.to_state(ctx, good_result(n), list(vocab.GROUPS), TODAY)
    sent = res["defendants"][0]["sent_for_service"]
    assert sent["date"] == "2026-03-20" and sent["source"]["name"] == "POS Delta.pdf"
    raw = good_result(n)
    raw["defendants"][0]["sent_for_service"] = {"date": None, "doc": None}
    assert read.to_state(ctx, raw, list(vocab.GROUPS), TODAY)["defendants"][0]["sent_for_service"] == {
        "date": None,
        "source": None,
    }
    del raw["defendants"][0]["sent_for_service"]
    assert "sent_for_service" not in read.to_state(ctx, raw, list(vocab.GROUPS), TODAY)["defendants"][0]


def test_a_check_pass_may_correct_the_sent_date_and_the_prompt_asks_for_it(tmp_path):
    ctx = _ctx(tmp_path, LitSeat({M1: matter_docs()}))
    n = {k: ctx.by_id[k] for k in ("f-c1", "f-p1", "f-a1")}
    res = read.to_state(ctx, good_result(n), list(vocab.GROUPS), TODAY)
    log = read.apply_verdicts(
        ctx,
        res,
        [
            {
                "path": "defendants[Delta Example].sent_for_service",
                "verdict": "overturned",
                "corrected": {"date": "2026-03-19"},
                "doc": n["f-p1"],
            }
        ],
        "verify",
        TODAY,
    )
    assert res["defendants"][0]["sent_for_service"]["date"] == "2026-03-19"
    assert [x["path"] for x in log] == ["defendants[Delta Example].sent_for_service"]
    assert "defendants[<exact name>].sent_for_service" in read.PATHS_OBSERVE
    firm = SimpleNamespace(data={"form_hints": {}})
    for role in ("read", "verify", "audit"):
        text = read.system_for(role, firm, TODAY)
        assert "sent_for_service" in text and "NEVER the date the\ndefendant was served" in text
    assert "no date sent out for service" in read.system_for("audit", firm, TODAY)
    props = read.RESULT_SCHEMA["properties"]["defendants"]["items"]["properties"]
    assert "sent_for_service" in props


def test_verdicts_overturn_add_and_mark_unclear(tmp_path):
    ctx = _ctx(tmp_path, LitSeat({M1: matter_docs()}))
    n = {k: ctx.by_id[k] for k in ("f-c1", "f-p1", "f-a1")}
    res = read.to_state(ctx, good_result(n), list(vocab.GROUPS), TODAY)
    log = read.apply_verdicts(
        ctx,
        res,
        [
            {
                "path": "defendants[Delta Example].served",
                "verdict": "overturned",
                "corrected": {"date": "2026-04-09", "method": "substituted"},
                "doc": n["f-p1"],
            },
            {
                "path": "defendants[+]",
                "verdict": "overturned",
                "corrected": {"name": "Zeta Example", "status": vocab.NOT_SERVED},
                "doc": n["f-c1"],
            },
            {"path": "case_status", "verdict": "unclear", "why": "a dismissal is referenced but not in the file"},
            {"path": "complaint_filed", "verdict": "confirmed"},
        ],
        "verify",
        TODAY,
    )
    d = res["defendants"]
    assert d[0]["served"]["date"] == "2026-04-09" and d[0]["served"]["source"]["name"] == "POS Delta.pdf"
    assert d[1]["name"] == "Zeta Example" and res["case_status"]["value"] == vocab.UNCLEAR
    assert [x["path"] for x in log] == ["defendants[Delta Example].served", "defendants[Zeta Example]", "case_status"]


def _run(tmp_path, client, seat, task="job", task_id="01KTJ0BX0000000000000000AA"):
    return LitigationRun(
        make_task(tmp_path / task, task_id=task_id),
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=client,
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )


def _settle_mail() -> bytes:
    m = EmailMessage()
    m["From"], m["Subject"] = "adjuster@carrier.example", "Notice of settlement"
    m.set_content("Confirming the case has settled; release to follow.")
    return m.as_bytes()


def test_an_unresolved_settlement_hit_holds_and_a_resolved_one_delivers(tmp_path):
    docs = matter_docs() + [("f-s1", "Notice of settlement.eml", _settle_mail(), "2026-09-20T09:00:00")]
    v = _run(tmp_path, ScriptedLit(), LitSeat({M1: docs})).run()
    assert v.verdict == "held" and "settlement-scan hit not resolved" in v.reason
    v2 = _run(tmp_path, ScriptedLit(resolve_hits=True), LitSeat({M1: docs}), task="j2").run()
    assert v2.verdict == "delivered", v2.reason


def test_an_update_puts_back_a_value_no_arrived_document_carries(tmp_path):
    seat = LitSeat({M1: matter_docs()})
    assert _run(tmp_path, ScriptedLit(), seat).run().verdict == "delivered"
    seat.per[M1].append(
        {
            "id": "f-p2",
            "name": "POS Zeta",
            "ext": ".pdf",
            "size": 10,
            "created": "2026-09-30T00:00:00",
            "modified": "2026-09-30T00:00:00",
            "folderId": None,
            "deleted": False,
        }
    )
    seat.blobs["f-p2"] = make_pdf(["PROOF OF SERVICE on a different party, 09/29/2026"])
    seat.per[M1][-1]["size"] = len(seat.blobs["f-p2"])

    def drift(values):
        values["complaint_filed"]["date"] = "2026-03-01"  # same complaint, a different reading
        return values

    v = _run(tmp_path, ScriptedLit(update_fn=drift), seat, task="j2", task_id="01KTJ0BX0000000000000000BB").run()
    # The update read is handed only the arrived proof of service; a changed
    # complaint date cites the old complaint, so code puts it back before any
    # check runs and the list delivers with the value the firm already has.
    assert v.verdict == "delivered", v.reason
    assert v.matters_reread == 1
    r1 = json.loads((tmp_path / "j2" / "data" / "m" / M1 / "read1.json").read_text())
    assert "complaint_filed" in r1["update"]["reverted"]
    prior = json.loads((tmp_path / "state" / "matters" / f"{M1}.json").read_text())
    assert prior["complaint_filed"]["date"] == "2026-03-02"  # the uncited drift never reached the list
