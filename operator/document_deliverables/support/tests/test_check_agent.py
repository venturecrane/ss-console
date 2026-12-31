"""The checking agent (check_agent.py) with a fake checker and a fake confirming reader: no network, no model.

Every name, amount, date, file and token here is invented. The switch is set by each test (never the repo's own
workspaces.json), and the models and prices are fixed in check_support, not read from the pack's table.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import (
    check_agent,
    check_questions,
    facts_question,
    prepare_reads,
    verify_gate,
    verify_wait,
)
from document_deliverables.support import result_verify
from document_deliverables.support.check_questions import Unit
from document_deliverables.support.tests.check_support import (
    Confirm, Model, bill, claim, doc, file_of, home_of, numbered, run, world, wrong_on,
)  # fmt: skip

__all__ = ["world"]  # the fixture, used by name

BILLS = "harbor.pdf"
BILL_PAGE = "Harbor Imaging statement. Billed 2,975.00. Paid 1,840.00. Balance 1,135.00."
FIRST = "Harbor Imaging billed $1,840.00 for the study."


def _table(*rows: tuple[str, ...]) -> bytes:
    return docs.docx(docs.para(docs.run("The charges are set out below."))
                     + docs.table(*[[docs.cell(docs.para(docs.run(c))) for c in row] for row in rows]))  # fmt: skip


def codes(
    notes: list[dict[str, Any]],
    drop: tuple[str, ...] = ("checker_catch_rate", "structure_no_library", "no_firm_example_of_this_kind"),
) -> list[str]:
    return [n["code"] for n in notes if n["code"] not in drop]


def test_example_1_a_paid_amount_in_a_billed_column_is_refused_with_its_quote_line(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {BILLS: ["Cover.", BILL_PAGE]})
    data = _table(("Provider", "Billed"), ("Harbor Imaging", "$1,840.00"))
    model = Model(wrong_on("Billed: $1,840.00", BILLS, 2, "Paid 1,840.00"))
    found, notes, skipped = run(home, [file_of(data)], model, {"bills": [bill("$1,840.00", BILLS, 2)]})
    assert [(f["code"], f["reference"], f["page"], f["what"]) for f in found] == [
        ("fact_differs_from_page", BILLS, 2, "amount")
    ]
    assert set(found[0]) == {"code", "file", "part", "paragraph", "reference", "page", "what", "say"}
    assert "Line 1 of facts-check.txt" in found[0]["say"] and "Sent back 1 of 2" in found[0]["say"]
    assert "Paid 1,840.00" not in json.dumps(found) and "Paid 1,840.00" in (home / "facts-check.txt").read_text()
    assert any("Provider: Harbor Imaging; Billed: $1,840.00" in text for _m, _k, text, _l, _p in model.calls)
    assert found[0]["part"] == "table 1 row 2" and "A fact in table 1 row 2 is not" in found[0]["say"]
    assert (home / "facts-check.txt").read_text().startswith("1. Letter.docx, table 1 row 2: the document says")
    assert any(f"{BILLS} | page 2" in labels for _m, _k, _t, labels, _p in model.calls)
    assert world.calls and world.calls[0][0] == "confirmer-y"  # the other model confirmed it
    assert codes(notes) == [] and skipped == []


def test_example_2_a_date_on_a_scan_is_refused_read_from_the_picture(tmp_path: Path, world: Confirm,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    home = home_of(tmp_path, {"scan.pdf": ["(lead reading) Seen 3/19/25."]})
    token = "<<picture>> invented-token scan 1"
    monkeypatch.setattr(facts_question, "pictures_of",
                        lambda *a, **k: {("scan.pdf", 1): token} if ("scan.pdf", 1) in a[4] else {})  # fmt: skip
    monkeypatch.setattr(facts_question, "render", lambda ctx, t: "aW52ZW50ZWQ=" if t == token else None)
    model = Model(wrong_on("14 March 2025", "scan.pdf", 1, "3/19/25", "date"))
    data = doc("She was seen on 14 March 2025 at the clinic.")
    found, _n, _s = run(home, [file_of(data)], model, {"claims": [claim("14 March 2025", "scan.pdf", 1)]})
    assert [(f["code"], f["what"], f.get("read_from")) for f in found] == [
        ("fact_differs_from_page", "date", "picture")
    ]
    assert world.calls[0][3] == "aW52ZW50ZWQ="  # the confirming read saw the picture, never the lead's reading


def test_example_3_an_uncited_amount_no_page_prints_goes_back_once_then_is_a_note(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})

    def rule(unit: Unit, _r: int) -> dict[str, Any]:
        return {"findings": [{"n": n, "verdict": "unsupported", "what": "amount"}
                             for n, t in numbered(unit.text).items() if "$312.50" in t]}  # fmt: skip

    found, notes, _s = run(home, [file_of(doc("Intro.", "The copay was $312.50.", "Another $312.50 was paid."))],
                           Model(rule))  # fmt: skip
    assert [(f["code"], f["paragraph"]) for f in found] == [("facts_unsupported", 2), ("facts_unsupported", 3)]
    assert codes(notes) == []
    found, notes, _s = run(home, [file_of(doc("Intro.", "The copay was $312.50 then.", "Another $312.50 was paid."))],
                           Model(rule))  # fmt: skip
    assert found == []
    assert [n for n in notes if n["code"] == "facts_unsupported"] == [
        {
            "code": "facts_unsupported",
            "file": "Letter.docx",
            "paragraph": [2, 3],
            "say": facts_question.UNSUPPORTED_NOTE_SAY,
        }
    ]


def test_example_4_a_handwritten_date_it_cannot_read_is_a_note(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {"note.pdf": ["Handwritten note."]})

    def rule(unit: Unit, _r: int) -> dict[str, Any]:
        return {"findings": [{"n": 1, "verdict": "cannot_read", "what": "date", "file": "note.pdf", "page": 1}]}

    found, notes, _s = run(home, [file_of(doc("Seen on June 2, 2025."))], Model(rule),
                           {"claims": [claim("June 2, 2025", "note.pdf", 1)]})  # fmt: skip
    assert found == [] and codes(notes) == ["fact_not_readable"]


def test_example_5_an_unreachable_model_holds_only_for_the_wait_then_files(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    files, good = [file_of(doc(FIRST))], {"bills": [bill("$1,840.00", BILLS, 1)]}
    found, notes, _s = run(home, files, Model(down=True), good)
    assert [(f["code"], f["fixable"]) for f in found] == [("facts_not_verified", False)] and notes == []
    mark = home / verify_wait.MARK
    old = mark.stat().st_mtime - verify_wait.WAIT_S - 5
    os.utime(mark, (old, old))
    assert run(home, files, Model(down=True), good) == ([], [{"code": "verify_unreached"}], ["verify"])
    assert run(home, files, Model(down="for good"), good) == ([], [{"code": "verify_unreached"}], ["verify"])


def _careful(unit: Unit, _r: int) -> dict[str, Any]:
    """Flags any sentence whose amount or date no handed page prints (as a careful checker would)."""
    from document_deliverables.support import result_sweep as rs

    pages = " ".join(m.text for m in unit.material)
    out = []
    for n, t in numbered(unit.text).items():
        if (rs.cents(t) - rs.cents(pages)) or (rs.dates(t) - rs.dates(pages)):
            out.append({"n": n, "verdict": "unsupported", "what": "other"})
    return {"findings": out}


def test_example_6_planted_errors_are_counted_and_never_findings(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {"r.pdf": ["Seen May 2, 2025. Paid $310.00 on June 9, 2025."]})
    data = doc("Seen on May 2, 2025.", "Paid $310.00.", "Seen again June 9, 2025.")
    good = {"claims": [claim("May 2, 2025", "r.pdf", 1), claim("June 9, 2025", "r.pdf", 1)],
            "bills": [bill("$310.00", "r.pdf", 1)]}  # fmt: skip
    model = Model(_careful)
    found, notes, _s = run(home, [file_of(data)], model, good)
    assert found == [] and [n for n in notes if n["code"] == "checker_catch_rate"] == [
        {"code": "checker_catch_rate", "at": [2, 2, 0, 3]}
    ]
    planted = [t for _m, k, t, _l, _p in model.calls if k.endswith(":plant")]
    assert len(planted) == 1
    swapped = set(numbered(planted[0]).values()) - {"Seen on May 2, 2025.", "Paid $310.00.", "Seen again June 9, 2025."}
    assert len(swapped) == 2
    on_disk = "".join(p.read_text(errors="replace") for p in home.rglob("*") if p.is_file())
    assert not any(s in on_disk for s in swapped)  # never written
    (line,) = (home / prepare_reads.RUNS / "check-rate.jsonl").read_text().splitlines()
    assert json.loads(line)["caught"] == 2 and json.loads(line)["planted"] == 2


def test_a_finding_the_confirming_read_does_not_back_is_a_note(tmp_path: Path, world: Confirm) -> None:
    world.verdict = "states"
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    found, notes, _s = run(home, [file_of(doc(FIRST))], Model(wrong_on("billed", BILLS, 1, "Paid 1,840.00")),
                           {"bills": [bill("$1,840.00", BILLS, 1)]})  # fmt: skip
    assert found == [] and codes(notes) == ["fact_not_confirmed"]


def test_words_the_page_does_not_print_or_a_page_not_handed_never_refuse(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE, "Other page."]})
    good = {"bills": [bill("$1,840.00", BILLS, 1)]}
    invented = run(home, [file_of(doc(FIRST))], Model(wrong_on("billed", BILLS, 1, "Paid 9,999.00")), good)
    assert invented[0] == [] and codes(invented[1]) == ["fact_not_confirmed"]
    home2 = home_of(tmp_path / "b", {BILLS: [BILL_PAGE, "Other page."]})
    elsewhere = run(home2, [file_of(doc(FIRST))], Model(wrong_on("billed", BILLS, 2, "Other page")), good)
    assert elsewhere[0] == [] and codes(elsewhere[1]) == ["fact_not_confirmed"] and world.calls == []


def test_the_same_finding_goes_back_twice_then_stands_as_a_note_that_tells_the_lead(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    good = {"bills": [bill("$1,840.00", BILLS, 1)]}
    model = Model(wrong_on("billed", BILLS, 1, "Paid 1,840.00"))
    staged = [[file_of(doc(*[f"Intro {j}." for j in range(i)], FIRST))] for i in range(3)]  # renumbered each time
    says = [run(home, staged[i], model, good)[0][0]["say"] for i in range(2)]
    assert ["Sent back 1 of 2" in says[0], "Sent back 2 of 2" in says[1]] == [True, True]
    files = staged[2]
    found, notes, _s = run(home, files, model, good)
    assert found == []
    (stands,) = [n for n in notes if n["code"] == "fact_stands_after_review"]
    assert stands["was"] == "fact_differs_from_page" and stands["reference"] == BILLS
    assert stands["say"].startswith(facts_question.STANDS_SAY)
    assert "in one plain line, which statement could not be confirmed" in stands["say"]
    again = run(home, files, model, good)[1]  # a fourth check of the same file ends the same
    assert codes(again) == codes(notes) and [n for n in again if n["code"] == "fact_stands_after_review"] == [stands]


def test_an_unchanged_section_with_unchanged_material_is_not_read_again(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    files, good = [file_of(doc(FIRST))], {"bills": [bill("$1,840.00", BILLS, 1)]}
    model = Model(wrong_on("billed", BILLS, 1, "Paid 1,840.00"))
    first = run(home, files, model, good)
    calls, confirms = len(model.calls), len(world.calls)
    second = run(home, files, model, good)
    assert len(model.calls) == calls and len(world.calls) == confirms
    assert [f["code"] for f in first[0]] == [f["code"] for f in second[0]] == ["fact_differs_from_page"]
    good2 = {"bills": [bill("$1,840.00", BILLS, 1)], "claims": [claim("Harbor Imaging", BILLS, 1)]}
    run(home, [file_of(doc(FIRST, "A new paragraph names Harbor Imaging."))], model, good2)
    assert len(model.calls) > calls  # changed material is read again


def test_a_malformed_answer_is_asked_once_more_then_counts_as_partial(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    model = Model(lambda unit, r: "not json at all", catches=True)
    found, notes, skipped = run(home, [file_of(doc(FIRST))], model, {"bills": [bill("$1,840.00", BILLS, 1)]})
    assert found == [] and {"code": "checker_partial", "at": [0, 1]} in notes and skipped == ["verify"]
    assert sum(1 for _m, k, *_r in model.calls if not k.endswith(":plant")) == 2
    answers: list[str] = ["nonsense", json.dumps({"findings": []})]
    once = Model(
        lambda unit, r: answers.pop(0) if answers and not unit.key.endswith(":plant") else {"findings": []},
        catches=True,
    )
    got = run(home_of(tmp_path / "b", {BILLS: [BILL_PAGE]}), [file_of(doc(FIRST))], once,
              {"bills": [bill("$1,840.00", BILLS, 1)]})  # fmt: skip
    assert got[0] == [] and codes(got[1]) == []


def test_under_the_cap_sections_are_read_in_order_and_noted_partial(tmp_path: Path, world: Confirm,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(facts_question, "SECTION_CHARS", 60)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.015)  # one section's first call is 0.01
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    model = Model()
    found, notes, skipped = run(home, [file_of(doc(FIRST, "A second paragraph of the letter, long enough."))], model,
                                {"bills": [bill("$1,840.00", BILLS, 1)]})  # fmt: skip
    assert found == [] and {"code": "checker_partial", "at": [1, 2]} in notes and skipped == ["verify"]
    assert [k for _m, k, _t, _l, _p in model.calls] == ["Letter.docx#0#0"]  # the document's first section
    given = sorted((home / prepare_reads.RUNS).glob("verify-*.given"))
    assert given and float(given[0].read_text()) <= 0.015  # never over the row's side ceiling
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.0)
    nothing = run(home_of(tmp_path / "b", {BILLS: [BILL_PAGE]}), [file_of(doc(FIRST))], Model(down=True))
    assert (nothing[0], nothing[1][0], nothing[2]) == ([], {"code": "checker_partial", "at": [0, 1]}, ["verify"])
    assert [n["code"] for n in nothing[1][1:]] == ["no_firm_example_of_this_kind"]  # a file's own notes still said


def test_an_ask_is_fulfilled_free_and_a_page_it_opened_can_refuse_on_every_check(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})

    def rule(unit: Unit, r: int) -> dict[str, Any]:
        if unit.key.endswith(":plant"):
            return {"findings": []}
        if r == 1:
            return {"findings": [], "asks": [{"n": 1, "search": {"value": "$1,840.00", "kind": "amount",
                                                                 "near": "Harbor Imaging"}}]}  # fmt: skip
        return wrong_on("billed", BILLS, 3, "Paid 1,840.00")(unit, r)

    model = Model(rule)
    found, _n, _s = run(home, [file_of(doc(FIRST))], model)  # no claim cites any page
    assert [(f["code"], f["page"]) for f in found] == [("fact_differs_from_page", 3)]
    (second,) = [c for c in model.calls if c[1].endswith(":r2")]
    assert f"{BILLS} | page 3" in second[3] and "THIS IS YOUR LAST ROUND" in second[2]
    again = run(home, [file_of(doc(FIRST))], model)
    assert [f["code"] for f in again[0]] == ["fact_differs_from_page"]  # the cached answer keeps the page it opened


def test_a_section_citing_more_than_one_call_holds_is_split_and_unioned(tmp_path: Path, world: Confirm,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(facts_question, "LEAD_CHARS", 90)
    pages = [f"Visit {n}. Billed {n},000.00 for care. Notes and more notes on this page." for n in range(1, 4)]
    home = home_of(tmp_path, {"v.pdf": pages})
    text = "Visits were billed $1,000.00, then $2,000.00, then $3,000.00 in all."
    good = {"bills": [bill(f"${n},000.00", "v.pdf", n) for n in range(1, 4)]}
    model = Model(wrong_on("Visits", "v.pdf", 3, "Billed 3,000.00"))
    found, _n, _s = run(home, [file_of(doc(text))], model, good)
    real = [c for c in model.calls if not c[1].endswith(":plant")]
    assert len(real) == 3 and all(len(c[3]) == 1 for c in real)
    assert [(f["code"], f["page"]) for f in found] == [("fact_differs_from_page", 3)]


def test_variation_a_fact_only_the_request_thread_gives_is_never_refused(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]}, request="Please note the policy limit is $15,000.00.")
    model = Model(wrong_on("limit", "the request thread", 1, "policy limit is $15,000.00"))
    found, notes, _s = run(home, [file_of(doc("The policy limit is $15,000.00."))], model)
    assert found == [] and codes(notes) == ["fact_not_confirmed"]
    assert all("policy limit is $15,000.00" in p for _m, _k, _t, _l, p in model.calls)  # the thread is in the prefix


def test_variation_a_revision_with_three_changed_paragraphs_is_one_call(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {"r.pdf": ["Seen May 2, 2025. Paid $310.00. Seen June 9, 2025. Paid $95.00. Ref 7781."]})
    base = doc("Seen on May 2, 2025.", "Paid $310.00.", "Seen on June 9, 2025.", "Reference 7781.", "Closing.")
    now = doc("Seen on May 3, 2025.", "Paid $95.00.", "Seen on June 9, 2025, again.", "Reference 7781.", "Closing.")
    model = Model(catches=True)
    run(home, [file_of(now, base=base)], model)
    (real,) = [c for c in model.calls if not c[1].endswith(":plant")]
    assert set(numbered(real[2]).values()) == {"Seen on May 3, 2025.", "Paid $95.00.", "Seen on June 9, 2025, again."}


def test_no_call_and_nothing_written_on_replay(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    model = Model(down=True)
    assert run(home, [file_of(doc(FIRST))], model, replay=True) == ([], [], [])
    assert model.calls == [] and not (home / check_agent.CACHE).exists()


def test_a_fault_of_the_checker_is_verify_crashed_and_never_holds(tmp_path: Path, world: Confirm,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})
    monkeypatch.setattr(check_agent, "questions", lambda: [_broken()])
    assert run(home, [file_of(doc(FIRST))], Model()) == ([], [{"code": "verify_crashed"}], ["verify"])


def _broken() -> check_questions.Question:
    import dataclasses

    def boom(*a: Any, **k: Any) -> list[Any]:
        raise RuntimeError("invented fault")

    return dataclasses.replace(facts_question.QUESTION, units=boom)


def test_the_switch_true_is_the_readers_unchanged_and_agent_is_the_checker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slug = tmp_path / "slug"
    slug.write_text("firm-x")
    spaces = tmp_path / "w.json"
    for value, want in ((True, "readers"), ("agent", "agent"), (False, "off"), ("yes", "off"), (None, "off")):
        spaces.write_text(json.dumps({"workspaces": {"firm-x": {"monitor": {"verify": value}}}}))
        assert check_questions.mode(slug, spaces) == want
    called: list[str] = []
    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: "readers")
    monkeypatch.setattr(result_verify, "enabled", lambda *a, **k: True)
    monkeypatch.setattr(result_verify, "check", lambda *a, **k: (called.append("readers"), ([], [], []))[1])
    monkeypatch.setattr(check_agent, "check", lambda *a, **k: (called.append("agent"), ([], [], []))[1])
    verify_gate.verified(tmp_path, {}, {}, [], None, {}, {}, False)
    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: "agent")
    verify_gate.verified(tmp_path, {}, {}, [], None, {}, {}, False)
    assert called == ["readers", "agent"]
    repo = json.loads(result_verify.WORKSPACES.read_text())
    assert all(s.get("monitor", {}).get("verify") in (True, "agent", None) for s in repo["workspaces"].values())


def test_a_crash_of_the_agent_through_the_gate_is_verify_crashed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: "agent")

    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("invented")

    monkeypatch.setattr(check_agent, "check", boom)
    assert verify_gate.verified(tmp_path, {}, {}, [], None, {}, {}, False) == (
        [],
        [{"code": "verify_crashed"}],
        ["verify"],
    )


def test_dry_prints_counts_only_and_makes_no_call(tmp_path: Path, world: Confirm, capsys: Any,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support import check_call

    monkeypatch.setattr(check_call, "ask", Model(down=True))  # any call would raise
    monkeypatch.setattr(check_call, "typical", lambda *a, **k: 0.005)
    home = home_of(tmp_path, {BILLS: ["Cover.", BILL_PAGE]})
    letter = tmp_path / "staged" / "Letter.docx"
    letter.parent.mkdir()
    letter.write_bytes(doc(FIRST, "Seen on May 2, 2025 by Dr. Quill."))
    result = {"form": "new_document", "files": [{"path": str(letter), "name": "Letter.docx"}],
              "bills": [{"amount": "$1,840.00", "file": BILLS, "page": 2, "quote": "Paid 1,840.00"}]}  # fmt: skip
    (tmp_path / "result.json").write_text(json.dumps(result))
    key = tmp_path / "key.json"
    key.write_text(json.dumps([{"line": 4, "sentence": FIRST, "file": BILLS, "page": 2},
                               {"line": 9, "sentence": "Not in the letter at all.", "file": BILLS, "page": 1}]))  # fmt: skip
    args = ["dry", str(home), "--result", str(tmp_path / "result.json"), "--key", str(key)]
    assert check_agent.main(args) == 0
    out = capsys.readouterr().out
    assert "sections 1" in out and "lead_pages text 1 picture 0" in out and "sections_over_call_cap 0" in out
    assert "plantable_sentences 2" in out and "calls 2 plants 1" in out
    assert "key 4 in_section y source_among_leads y source_in_seeded n source_rank_words 1" in out
    assert "key 9 in_section n source_among_leads n source_in_seeded n source_rank_words none" in out
    assert "sections 1 table_rows 0" in out and "seeded_pages 0" in out
    assert "Harbor" not in out and "Quill" not in out and not (home / check_agent.CACHE).exists()
    gone = tmp_path / "gone"
    gone.mkdir()
    assert check_agent.main(["dry", str(gone), "--result", str(tmp_path / "result.json")]) == 1


def test_first_calls_take_the_whole_limit_drain_first_and_plants_come_last(tmp_path: Path, world: Confirm,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support import check_agent

    monkeypatch.setattr(facts_question, "SECTION_CHARS", 60)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.021)  # two first calls fit, little more
    letter = [file_of(doc(FIRST, "A second paragraph of the letter, Harbor Imaging, $1,840.00 paid."))]
    good = {"bills": [bill("$1,840.00", BILLS, 1)]}

    def rule(unit: Unit, r: int) -> dict[str, Any]:
        if r == 1 and not unit.key.endswith(":plant"):
            return {"findings": [], "asks": [{"n": 1, "open": {"file": BILLS, "page": 2}}]}
        return {"findings": []}

    model = Model(rule)
    _f, notes, _s = run(home_of(tmp_path, {BILLS: [BILL_PAGE, "Other page."]}), letter, model, good)
    keys = [k for _m, k, _t, _l, _p in model.calls]
    assert not [n for n in notes if n["code"] == "checker_partial"]  # every section's first call is made
    firsts = [n for n, k in enumerate(keys) if not k.endswith((":r2", ":r3", ":plant", ":again"))]
    later = [n for n, k in enumerate(keys) if k.endswith((":r2", ":r3"))]
    assert len(firsts) == 2 and (not later or min(later) > max(firsts))  # first calls drain before a second round
    assert not [k for k in keys if k.endswith(":plant")]  # what is left is under the hold: no planted copy
    assert check_agent.round2_reserve(0.021, 0.02) == pytest.approx(0.001)  # what the first calls leave
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.1)  # second rounds fit past the plant held back
    model = Model(rule)
    run(home_of(tmp_path / "b", {BILLS: [BILL_PAGE, "Other page."]}), letter, model, good)
    keys = [k for _m, k, _t, _l, _p in model.calls]
    firsts = [n for n, k in enumerate(keys) if not k.endswith((":r2", ":r3", ":plant", ":again"))]
    later = [n for n, k in enumerate(keys) if k.endswith((":r2", ":r3")) and ":plant" not in k and ":again" not in k]
    plants = [n for n, k in enumerate(keys) if k.endswith(":plant")]
    assert len(firsts) == 2 and later and min(later) > max(firsts)  # no second round while a first call waits
    assert not plants or min(plants) > max(later)  # plants only after the second rounds
    assert check_agent.round2_reserve(9.0, 1.0) == pytest.approx(check_agent.ROUND2_SHARE * 9.0)
