"""The checking agent's review fixes (check_agent.py and its question): independence, split leads, the bound, the gate,
round two, the plants' record, the cache key, the cache marks, money per call and per check, one check per row, and
every way out. Every name, amount, date, file and token here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import (check_agent, check_bound, check_call, check_questions, facts_asks, facts_question,
                                 prepare_reads, verify_gate)  # fmt: skip
from document_deliverables.support.check_questions import Material, Unit
from document_deliverables.support.tests.check_support import (Confirm, Model, bill, doc, file_of, home_of, numbered, run,
                                                     world, wrong_on)  # fmt: skip

__all__ = ["world"]

BILLS = "harbor.pdf"
PAGE = "Statement. Billed 2,975.00. Paid 1,840.00."
FIRST = "Harbor Imaging billed $1,840.00 for the study."
GOOD = {"bills": [bill("$1,840.00", BILLS, 1)]}
LEAD = "=== scan.pdf | page 1 | read by the lead ===\nLEADWORDS billed $1,840.00 on March 4, 2025.\n"


def _lead_home(tmp_path: Path, more: dict[str, list[str]] | None = None) -> Path:
    home = home_of(tmp_path, {"scan.pdf": [""], **(more or {})})
    (home / "pages" / "id-0").mkdir(parents=True)
    (home / "pages" / "id-0" / "1.txt").write_text(LEAD, encoding="utf-8")
    return home


def test_the_lead_s_own_reading_never_reaches_the_checker(tmp_path: Path, world: Confirm) -> None:
    home = _lead_home(tmp_path)
    alone = Model()
    assert run(home, [file_of(doc(FIRST))], alone, {"bills": [bill("$1,840.00", "scan.pdf", 1)]})[1] == [
        {"code": "checker_partial", "at": [0, 1]}
    ]
    assert alone.calls == []  # nothing the checker may be shown: nothing is paid
    home = _lead_home(tmp_path / "b", {"t.pdf": ["Billed 1,840.00 on the statement."]})
    seen: list[str] = []

    def rule(unit: Unit, r: int) -> dict[str, Any]:
        seen.extend(f"{m.kind}:{m.text}" for m in unit.material)
        asks = [{"n": 1, "search": {"value": "$1,840.00", "kind": "amount", "near": "billed"}},
                {"n": 1, "open": {"file": "scan.pdf", "page": 1}}]  # fmt: skip
        found = [{"n": 1, "verdict": "wrong", "what": "amount", "file": "scan.pdf", "page": 1, "prints": "LEADWORDS"}]
        return {"findings": found if r == 2 else [], "asks": asks if r == 1 else []}

    model = Model(rule)
    found, notes, _s = run(home, [file_of(doc("Harbor billed $1,840.00 on March 4, 2025."))], model,
                           {"bills": [bill("$1,840.00", "scan.pdf", 1)]})  # fmt: skip
    assert seen and not any("LEADWORDS" in x for x in seen) and "unshown:" in seen
    assert not any("LEADWORDS" in c[2] or "LEADWORDS" in c[4] for c in model.calls)
    assert found == [] and world.calls == []  # a wrong on a page it was not shown is never confirmed or refused
    blocks, _m = check_call.content(Unit("k", "t", [Material("unshown", "scan.pdf | page 1", "")]), lambda _t: None)
    assert blocks[0]["text"] == f"PAGE scan.pdf | page 1: {check_call.UNSHOWN}"


def test_search_passes_over_the_lead_s_reading_and_a_typed_page_is_still_found(tmp_path: Path) -> None:
    from document_deliverables.support.check_questions import Ctx
    from document_deliverables.support.result_check import prepared
    from document_deliverables.support.result_cites import Saved

    home = _lead_home(tmp_path)
    (home / "prepared" / "index.json").write_text(json.dumps({"matter": "m", "files": [], "pages_read": {}}))
    ctx = Ctx(home, {"id": "r"}, {}, [], Saved(home, prepared(home)), {}, {})
    assert facts_asks.search(ctx, "$1,840.00", "amount", "billed")[1] == 0
    typed = home_of(tmp_path / "b", {"t.pdf": ["Billed 1,840.00 today."]})
    ctx2 = Ctx(typed, {"id": "r"}, {}, [], Saved(typed, prepared(typed)), {}, {})
    assert [h[:2] for h in facts_asks.search(ctx2, "$1,840.00", "amount", "billed")[0]] == [("t.pdf", 1)]


def test_a_thin_page_goes_as_its_picture_with_the_file_s_own_layer(world: Confirm) -> None:
    m = Material("picture", "s.pdf | page 2", "<<picture>> tok", layer="LAYER TEXT 12")
    blocks, _m = check_call.content(Unit("k", "t", [m]), lambda _t: "AAAA")
    assert [b["type"] for b in blocks] == ["text", "image", "text", "text"] and "LAYER TEXT 12" in blocks[2]["text"]
    assert m.sha != Material("picture", "s.pdf | page 2", "<<picture>> tok").sha


def _honest(unit: Unit, _r: int) -> dict[str, Any]:
    """Wrong only when no handed page bills the amount and some handed page shows it paid."""
    pages = {m.label: m.text for m in unit.material}
    billed = any("Billed 500.00" in t for t in pages.values())
    paid = [lab for lab, t in pages.items() if "Paid 500.00" in t]
    out = []
    for n, t in numbered(unit.text).items():
        if "$500.00" in t and not billed and paid:
            f, _sep, p = paid[0].rpartition(" | page ")
            out.append({"n": n, "verdict": "wrong", "what": "amount", "file": f, "page": int(p),
                        "prints": "Paid 500.00", "has": "paid"})  # fmt: skip
    return {"findings": out}


@pytest.mark.parametrize("cap", [100, 400])
def test_one_sentence_s_leads_split_or_together_never_refuse_a_true_sentence(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch, cap: int
) -> None:
    monkeypatch.setattr(facts_question, "LEAD_CHARS", cap)
    home = home_of(tmp_path, {"a.pdf": ["Statement. Billed 500.00 for the study. " + "x" * 80],
                              "b.pdf": ["Receipt. Paid 500.00 by insurer. " + "y" * 80]})  # fmt: skip
    model = Model(_honest, catches=True)
    world.verdict = lambda _st, page: "states" if "Billed 500.00" in page else "differs"  # an honest reader
    found, notes, _s = run(home, [file_of(doc("Harbor billed $500.00 for the study."))], model,
                           {"bills": [bill("$500.00", "a.pdf", 1), bill("$500.00", "b.pdf", 1)]})  # fmt: skip
    assert found == [] and len([c for c in model.calls if not c[1].endswith(":plant")]) == (2 if cap == 100 else 1)
    assert ("fact_not_confirmed" in [n["code"] for n in notes]) == (cap == 100)


def test_a_split_sentence_every_holder_finds_wrong_still_refuses(tmp_path: Path, world: Confirm,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(facts_question, "LEAD_CHARS", 100)
    home = home_of(tmp_path, {"a.pdf": ["Paid 500.00 first. " + "x" * 90], "b.pdf": ["Paid 500.00 again. " + "y" * 90]})
    model = Model(wrong_on("$500.00", "a.pdf", 1, "Paid 500.00"))
    found, _n, _s = run(home, [file_of(doc("Harbor billed $500.00 for the study."))], model,
                        {"bills": [bill("$500.00", "a.pdf", 1), bill("$500.00", "b.pdf", 1)]})  # fmt: skip
    assert [f["code"] for f in found] == ["fact_differs_from_page"] and len(world.calls) == 2  # both its pages


def test_an_idle_recheck_never_advances_the_bound_and_a_renumbering_never_resets_it(tmp_path: Path,
                                                                                   world: Confirm) -> None:  # fmt: skip
    home = home_of(tmp_path, {BILLS: [PAGE]})
    model = Model(wrong_on("$1,840.00", BILLS, 1, "Paid 1,840.00"))
    same = [file_of(doc(FIRST))]
    says = [run(home, same, model, GOOD)[0][0]["say"] for _ in range(3)]
    assert all(s.endswith("Sent back 1 of 2.") for s in says)
    got = [run(home, [file_of(doc(*[f"Intro {j}." for j in range(i)], FIRST))], model, GOOD) for i in (1, 2)]
    assert got[0][0][0]["say"].endswith("Sent back 2 of 2.") and got[1][0] == []
    assert [n["code"] for n in got[1][1]].count("fact_stands_after_review") == 1
    seen = json.loads((home / check_bound.SEEN).read_text())  # the dispute and its page, counted alike
    assert len(seen) == 2 and all(k.startswith("facts:") and v[0] == 3 and len(v[1]) == 64 for k, v in seen.items())


def test_the_bound_numbers_a_second_question_s_lines_after_the_first(tmp_path: Path) -> None:
    q = facts_question.QUESTION
    r = {"key": "k1", "_digest": "d", "code": "fact_differs_from_page", "say": "S.", "file": "L.docx",
         "paragraph": 1, "reference": BILLS, "page": 1, "_quote": {"sentence": "x", "prints": "y"}}  # fmt: skip
    sent, _st, lines, _once = check_bound.bound(tmp_path, q, [r], True, offset=2)
    assert "Line 3 of facts-check.txt" in sent[0]["say"] and len(lines) == 1


def test_a_fault_in_the_switch_ends_as_verify_crashed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def broken(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("x")

    monkeypatch.setattr(check_questions, "mode", broken)
    got = verify_gate.verified(tmp_path, {}, {}, [], None, {}, {}, False)
    assert got == ([], [{"code": "verify_crashed"}], ["verify"])


def test_round_two_replaces_round_one_and_one_fact_gives_one_refusal(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [PAGE, "Other page."]})

    def rule(_u: Unit, r: int) -> dict[str, Any]:
        f = {"n": 1, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1, "prints": "Paid 1,840.00"}
        return {"findings": [f, dict(f)], "asks": [{"n": 2, "open": {"file": BILLS, "page": 2}}] if r == 1 else []}

    found, _n, _s = run(home, [file_of(doc(FIRST, "Seen at Harbor $2,975.00 billed."))], Model(rule, catches=True),
                        {"bills": [bill("$1,840.00", BILLS, 1), bill("$2,975.00", BILLS, 1)]})  # fmt: skip
    assert len(found) == 1 and len(world.calls) == 1
    assert (home / check_bound.QUOTES).read_text().count("\n") == 1


def test_a_picture_lead_is_never_planted_and_false_flags_are_counted(tmp_path: Path, world: Confirm) -> None:
    from document_deliverables.support import facts_plants

    lines = facts_question.text_of([])
    pic = Unit("L#0#0", lines, [Material("picture", "s | page 1", "<<picture>> t")], {"lines": [], "owns": {}})
    assert facts_plants.plant_units(None, pic, "seed") is None  # type: ignore[arg-type]
    home = home_of(tmp_path, {BILLS: [PAGE]})

    def rule(unit: Unit, _r: int) -> dict[str, Any]:  # flags every sentence of a planted copy
        return {"findings": [{"n": n, "verdict": "unsupported", "what": "amount"} for n in numbered(unit.text)]
                if unit.key.endswith(":plant") else []}  # fmt: skip

    _f, notes, _s = run(home, [file_of(doc(FIRST, "Seen on March 4, 2025 again.", "A plain closing line."))],
                        Model(rule), GOOD)  # fmt: skip
    (rate,) = [n for n in notes if n["code"] == "checker_catch_rate"]
    caught, planted, false, sentences = rate["at"]
    assert caught == planted >= 1 and false == sentences - planted and sentences >= 2


def test_a_changed_brief_reads_again(tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses

    home = home_of(tmp_path, {BILLS: [PAGE]})
    model = Model()
    run(home, [file_of(doc(FIRST))], model, GOOD)
    calls = len(model.calls)
    run(home, [file_of(doc(FIRST))], model, GOOD)
    assert len(model.calls) == calls
    monkeypatch.setattr(facts_question, "QUESTION", dataclasses.replace(facts_question.QUESTION, brief="Other."))
    run(home, [file_of(doc(FIRST))], model, GOOD)
    assert len(model.calls) > calls


def test_the_prefix_and_the_last_page_are_marked_for_the_cache() -> None:
    from tasks.llm import build_params_marked  # pyright: ignore[reportMissingImports] - the task runner

    unit = Unit("k", "section", [Material("text", "a | page 1", "A."), Material("text", "a | page 2", "B.")])
    blocks, _m = check_call.content(unit, lambda _t: None)
    params, markers = build_params_marked(check_call.STAGE, model="m", max_tokens=10,
                                          system=check_call.system(facts_question.QUESTION, "prefix"),
                                          messages=[{"role": "user", "content": blocks}],
                                          cache_blocks=check_call.cache_blocks(blocks))  # fmt: skip
    assert markers == 2 and "cache_control" in params["system"][-1] and "cache_control" not in params["system"][0]
    marked = [i for i, b in enumerate(params["messages"][0]["content"]) if "cache_control" in b]
    assert marked == [len(blocks) - 2]  # the last page, never the section that is unique to the call


@pytest.mark.parametrize("shape", ["retries", "confirms"])
def test_spend_never_passes_the_ceiling(tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch,
                                        shape: str) -> None:  # fmt: skip
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.025)
    home = home_of(tmp_path, {BILLS: [PAGE, "Other page."]})
    tries: dict[int, int] = {}

    def retries(unit: Unit, r: int) -> Any:
        tries[r] = tries.get(r, 0) + 1
        if tries[r] == 1:
            return "garbage"
        return {"findings": [], "asks": [{"n": 1, "open": {"file": BILLS, "page": 2}}] if r == 1 else []}

    def confirms(unit: Unit, _r: int) -> Any:
        return {"findings": [{"n": n, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1,
                              "prints": "Paid 1,840.00"} for n in numbered(unit.text)]}  # fmt: skip

    text = FIRST if shape == "retries" else " ".join(f"Item {i} billed $1,840.00 on the statement." for i in range(30))
    model = Model(retries if shape == "retries" else confirms)
    found, notes, _s = run(home, [file_of(doc(text))], model, GOOD)
    assert 0.01 * len(model.calls) + 0.001 * len(world.calls) <= 0.025 + 1e-9
    (spent,) = [json.loads(p.read_text())["total_cost_usd"] for p in (home / prepare_reads.RUNS).glob("verify-*.json")]
    assert spent <= 0.025 + 1e-9
    if shape == "confirms":
        assert len(found) == len(world.calls) < 30 and "fact_not_confirmed" in [n["code"] for n in notes]


def test_the_authored_check_maximum_limits_the_check(tmp_path: Path, world: Confirm,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    slug, spaces = tmp_path / "slug", tmp_path / "workspaces.json"
    slug.write_text("firm-a")
    spaces.write_text(json.dumps({"workspaces": {"firm-a": {"monitor": {"verify": "agent", "check_max_usd": 9}}}}))
    assert check_questions.check_max(slug, spaces) == 9.0
    spaces.write_text(json.dumps({"workspaces": {"firm-a": {"monitor": {"check_max_usd": True}}}}))
    assert check_questions.check_max(slug, spaces) is None
    real = json.loads((Path(check_questions.__file__).resolve().parents[2] / "ops-machine" / "workspaces.json")
                      .read_text())["workspaces"]  # fmt: skip
    assert [w["monitor"].get("check_max_usd") for w in real.values() if "verify" in w.get("monitor", {})] == [9]
    monkeypatch.setattr(check_questions, "check_max", lambda *a, **k: 0.015)
    monkeypatch.setattr(facts_question, "SECTION_CHARS", 60)
    home = home_of(tmp_path / "h", {BILLS: [PAGE]})
    _f, notes, skipped = run(home, [file_of(doc(FIRST, "A second paragraph of the letter, long enough."))], Model(),
                             GOOD)  # fmt: skip
    assert {"code": "checker_partial", "at": [1, 2]} in notes and skipped == ["verify"]


def test_a_second_check_of_a_row_at_once_pays_nothing(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [PAGE]})
    model = Model()
    with check_bound.row_lock(home) as alone:
        assert alone
        found, notes, _s = run(home, [file_of(doc(FIRST))], model, GOOD)
    assert [f["code"] for f in found] == ["facts_not_verified"] and model.calls == [] and notes == []


@pytest.mark.parametrize("way", ["seat", "model", "crash", "no_pages"])
def test_every_way_out_leaves_a_note_or_finding_and_no_stale_quote_file(tmp_path: Path, world: Confirm,
                                                                        monkeypatch: pytest.MonkeyPatch,
                                                                        way: str) -> None:  # fmt: skip
    home = home_of(tmp_path, {BILLS: [PAGE if way != "no_pages" else ""]})
    (home / check_bound.QUOTES).write_text("1. stale\n")
    model = Model(down=way == "model")
    if way == "seat":

        def unreachable(*_a: Any, **_k: Any) -> Any:
            raise prepare_reads.Unreachable("seat")

        monkeypatch.setattr(check_agent, "_unsourced", unreachable)
    if way == "crash":
        monkeypatch.setattr(check_agent, "questions", lambda: [None])
    found, notes, skipped = run(home, [file_of(doc(FIRST))], model, GOOD)
    assert not (home / check_bound.QUOTES).exists()
    want = {
        "seat": ([], ["verify_unreached"], ["verify"]),
        "model": (["facts_not_verified"], [], []),
        "crash": ([], ["verify_crashed"], ["verify"]),
        "no_pages": ([], ["checker_partial"], ["verify"]),
    }[way]
    assert ([f["code"] for f in found], [n["code"] for n in notes], skipped) == want
    assert way != "no_pages" or model.calls == []


def test_the_dry_run_prints_only_the_kind_of_a_fault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    from document_deliverables.support import check_dry

    def broken(*_a: Any, **_k: Any) -> Any:
        raise OSError("/secret/matter/Client Name.pdf")

    monkeypatch.setattr(check_dry, "dry", broken)
    (tmp_path / "r.json").write_text("{}")
    assert check_dry.main(["dry", str(tmp_path), "--result", str(tmp_path / "r.json")]) == 2
    out = capsys.readouterr().out
    assert out.strip() == "dry run failed: OSError" and "Client" not in out


def test_confirms_come_before_the_plants_and_starved_plants_record_no_measure(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.025)
    home = home_of(tmp_path, {BILLS: [PAGE]})
    text = " ".join(f"Item {i} billed $1,840.00 on the statement." for i in range(30))

    def rule(unit: Unit, _r: int) -> Any:
        return {"findings": [{"n": n, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1,
                              "prints": "Paid 1,840.00"} for n in numbered(unit.text)]}  # fmt: skip

    model = Model(rule)
    found, notes, _s = run(home, [file_of(doc(text))], model, GOOD)
    assert len(found) == len(world.calls) == 15  # 0.01 for the section, then 0.001 each while room is left
    assert not any(k.endswith(":plant") for _m, k, _t, _l, _p in model.calls)
    assert {"code": "checker_catch_rate", "at": [0, 0, 0, 0], "unread": 1} in notes  # said, never silent
    (line,) = (home / prepare_reads.RUNS / "check-rate.jsonl").read_text().splitlines()
    assert json.loads(line)["reason"] == "no_room" and json.loads(line)["planted"] == 0
    assert json.loads(line)["unread"] == 1


def test_a_second_round_with_no_room_keeps_the_first_round_s_refusal(tmp_path: Path, world: Confirm,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.015)
    home = home_of(tmp_path, {BILLS: [PAGE, "Other page."]})

    def rule(_u: Unit, r: int) -> Any:
        f = {"n": 1, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1, "prints": "Paid 1,840.00"}
        return {"findings": [f], "asks": [{"n": 1, "open": {"file": BILLS, "page": 2}}] if r == 1 else []}

    model = Model(rule)
    found, notes, skipped = run(home, [file_of(doc(FIRST))], model, GOOD)
    assert [f["code"] for f in found] == ["fact_differs_from_page"] and len(model.calls) == 1
    assert "checker_partial" not in [n["code"] for n in notes] and skipped == []
    assert check_agent.Cache(home).answers == {}  # not cached: a check with room asks the second round


def test_a_check_refused_the_row_lock_waits_as_the_readers_do_and_leaves_the_quote_file(
    tmp_path: Path, world: Confirm
) -> None:
    import fcntl
    import os

    from document_deliverables.support import verify_wait

    home = home_of(tmp_path, {BILLS: [PAGE]})
    (home / check_bound.QUOTES).write_text("1. another check's line\n")
    model = Model()
    with open(home / check_bound.LOCK, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        first = run(home, [file_of(doc(FIRST))], model, GOOD)
        assert [f["code"] for f in first[0]] == ["facts_not_verified"] and (home / verify_wait.MARK).exists()
        old = os.stat(home / verify_wait.MARK).st_mtime - verify_wait.WAIT_S - 60
        os.utime(home / verify_wait.MARK, (old, old))
        assert run(home, [file_of(doc(FIRST))], model, GOOD) == ([], [{"code": "verify_unreached"}], ["verify"])
    assert model.calls == [] and (home / check_bound.QUOTES).read_text() == "1. another check's line\n"


def test_a_refusal_holds_only_when_no_other_page_of_the_sentence_states_it(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {"a.pdf": ["Statement. Billed 500.00 for the study."],
                              "b.pdf": ["Receipt. Paid 500.00 by insurer."]})  # fmt: skip
    good = {"bills": [bill("$500.00", "a.pdf", 1), bill("$500.00", "b.pdf", 1)]}
    world.verdict = lambda _st, page: "differs" if "Paid" in page else "states"
    model = Model(wrong_on("$500.00", "b.pdf", 1, "Paid 500.00"))
    found, notes, _s = run(home, [file_of(doc("Harbor billed $500.00 for the study."))], model, good)
    assert found == [] and "fact_not_confirmed" in [n["code"] for n in notes] and len(world.calls) == 2
    world.verdict = "differs"  # neither page states it: the refusal stands
    home2 = home_of(tmp_path / "b", {"a.pdf": ["Paid 500.00 first."], "b.pdf": ["Receipt. Paid 500.00 by insurer."]})
    found2, _n, _s2 = run(home2, [file_of(doc("Harbor billed $500.00 for the study."))], model, good)
    assert [f["code"] for f in found2] == ["fact_differs_from_page"]


def test_a_new_ending_on_an_unchanged_file_counts_and_an_idle_check_does_not(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {BILLS: [PAGE]})
    model = Model(wrong_on("$1,840.00", BILLS, 1, "Paid 1,840.00"))
    files = [file_of(doc(FIRST))]
    ends = [{"status": "ready", "say": f"ending {i}"} for i in (1, 1, 2, 3)]
    got = [run(home, files, model, GOOD, result=e) for e in ends]
    assert [g[0][0]["say"][-17:] if g[0] else "stands" for g in got] == [
        "Sent back 1 of 2.", "Sent back 1 of 2.", "Sent back 2 of 2.", "stands"]  # fmt: skip
    assert "fact_stands_after_review" in [n["code"] for n in got[3][1]]


def test_an_object_quoted_before_the_answer_is_passed_over_and_a_malformed_round_two_is_partial(
    tmp_path: Path, world: Confirm
) -> None:
    from document_deliverables.support import facts_answer

    unit = Unit("k", "t", [], {"lines": [1, 2]})
    w = {"n": 1, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1, "prints": "Paid 1,840.00"}
    quoted = 'The page prints {"amount": 1840} as a field. ' + json.dumps({"findings": [w]})
    assert facts_answer.parse(quoted, unit).findings == [w]
    with pytest.raises(ValueError):
        facts_answer.parse('{"result": "ok"}', unit)
    home = home_of(tmp_path, {BILLS: [PAGE, "Other page."]})

    def rule(_u: Unit, r: int) -> Any:
        if r == 1:
            return {"findings": [w], "asks": [{"n": 1, "open": {"file": BILLS, "page": 2}}]}
        return {"findings": [{**w, "verdict": "differs"}]}  # not a verdict of the brief: the answer is malformed

    found, notes, _s = run(home, [file_of(doc(FIRST))], Model(rule), GOOD)
    assert found == [] and {"code": "checker_partial", "at": [0, 1]} in notes  # asked once more, then partial


def test_a_matter_of_pictures_alone_is_read_and_one_with_nothing_to_show_is_not(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = home_of(tmp_path, {"scan.pdf": ["", ""]})
    good = {"bills": [bill("$310.00", "scan.pdf", 2)]}
    model = Model()
    assert run(home, [file_of(doc("The visit cost $310.00 in all."))], model, good)[1] == [
        {"code": "checker_partial", "at": [0, 1]}]  # fmt: skip
    assert model.calls == []
    monkeypatch.setattr(facts_question, "pictures_of", lambda *a, **_k: {at: f"<<picture>> t {at[1]}" for at in a[4]})
    monkeypatch.setattr(facts_question, "render", lambda _ctx, _t: "aW52")
    _f, notes, _s = run(home_of(tmp_path / "b", {"scan.pdf": ["", ""]}), [file_of(doc("The visit cost $310.00 in all."))],
                        model, good)  # fmt: skip
    assert len(model.calls) == 1 and {"code": "checker_catch_rate", "at": [0, 0, 0, 0]} in notes
    rows = (tmp_path / "b" / "workrunner" / "owed-7" / prepare_reads.RUNS / "check-rate.jsonl").read_text()
    assert json.loads(rows.splitlines()[-1]) | {"at": ""} == {
        "at": "", "question": "facts", "caught": 0, "planted": 0, "false_flags": 0, "sentences": 0,
        "reason": "none_plantable", "unplanted": 1}  # fmt: skip


def test_deleting_a_repeat_in_another_section_does_not_restart_the_count(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(facts_question, "SECTION_CHARS", 80)
    home = home_of(tmp_path, {BILLS: [PAGE]})
    model = Model(wrong_on("$1,840.00", BILLS, 1, "Paid 1,840.00"))
    pad = "A plain middle paragraph that fills its own section."
    first = run(home, [file_of(doc(FIRST, pad, FIRST))], model, GOOD)[0]
    assert [f["say"][-17:] for f in first] == ["Sent back 1 of 2."] * 2
    later = run(home, [file_of(doc(pad, FIRST))], model, GOOD)[0]
    assert [f["say"][-17:] for f in later] == ["Sent back 2 of 2."]


def test_the_picture_decides_only_what_the_layer_does_not_hold() -> None:
    from document_deliverables.support import verify_reader

    assert "the picture decides only what the layer does not hold" in facts_question.BRIEF
    assert "The picture decides only what the layer does not hold" in verify_reader.PICTURE_BRIEF
    assert facts_question.VERSION == "facts-v7"
