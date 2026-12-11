"""`visit_check` as a stage, at $0 (plan chron-visit-first, steps 4, 5 and 7).

The pure checks are held by ``test_visit_first_answer_key.py``; this file
runs the stage on a small invented run directory with a fake client: the
repair accepted and rejected, the coverage lever, the endings 0 / 2 / 3 / 75,
a resume that reuses the saved answer (a client that raises on any call),
and the measure command printing no word of the record. Every value is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import config as config_mod
from jobs.stages import saved_answers as SA, visit_check as V, visit_check_orig as VO
from jobs_testkit import FIRM_CONFIG

UNIT = "u1"
PACKET = (
    "[visit v001 | date of service 03/04/2025 | Northgate Medical Center | every print of this one visit follows]\n\n"
    "=== FILE: ed-a.pdf (fileId f1) ===\n[p.1]\nVital signs: BP 124/88, HR 92.\nNo loss of consciousness.\n"
    "[p.2]\nCyclobenzaprine 10 mg given by mouth.\n"
)
ENTRY = (
    "03/04/2025\nNorthgate Medical Center | History\n\n"
    "Blood pressure was BP 142/88 and HR 92. (Exhibit 1 - p. 1)\n\n"
    "Cyclobenzaprine 10 mg was given by mouth. (Exhibit 1 - p. 2)\n"
)
RESIDUAL_PACKET = (
    "=== FILE: pt.pdf (fileId f2) ===\n[p.1]\nPhysical therapy note. Pain 6 of 10. No numbness.\n"
    "[p.2]\nPain 8 of 10 at the end of the session.\n"
)
#: An entry from a residual window: no visit holds it.
RESIDUAL_ENTRY = "04/01/2025\nRehab Clinic | History\n\nPain was 7 of 10. (Exhibit 2 - p. 1)\n"
RES_GOOD = {"replace": [{"id": "P1", "t": "Pain was 6 of 10.", "pages": ["E2-p1"]}], "add": []}
RES_BAD = {"replace": [{"id": "P1", "t": "Pain was 9 of 10.", "pages": ["E2-p1"]}], "add": []}
GOOD = {"replace": [{"id": "P1", "t": "Blood pressure was BP 124/88 and HR 92. There was no loss of consciousness.",
                     "pages": ["E1-p1"]}], "add": []}  # fmt: skip
BAD = {"replace": [{"id": "P1", "t": "Blood pressure was BP 152/88 and HR 92. No loss of consciousness.",
                    "pages": ["E1-p1"]}], "add": []}  # fmt: skip


class Client:
    """The doorway's shape: ``call(stage, **request)`` -> ``.text``, ``.stop_reason``."""

    def __init__(self, replies: list[Any] | None = None, stop: str = "end_turn") -> None:
        self.replies, self.stop, self.calls = list(replies or []), stop, []

    def call(self, stage: str, **kw: Any) -> NS:
        if self.replies is None:
            raise AssertionError("no model call expected")
        self.calls.append((stage, kw))
        reply = self.replies.pop(0) if self.replies else {}
        return NS(text=json.dumps(reply), stop_reason=self.stop)


class Raises(Client):
    def call(self, stage: str, **kw: Any) -> NS:
        raise AssertionError("a resume must not call the model")


def build(tmp_path: Path, merged: str = ENTRY, singles: str = "", form: str = "visit_first") -> Path:
    d = tmp_path / "slug" / "runs" / UNIT
    (d / "visit-packets").mkdir(parents=True)
    (d / "visit-packets" / "001.txt").write_text(PACKET, encoding="utf-8")
    (d / "visit-packets" / "002.txt").write_text(RESIDUAL_PACKET, encoding="utf-8")
    rec = {"form": "visit_first",
           "packets": [{"i": 1, "kind": "visit", "vid": "v001", "file": "visit-packets/001.txt"},
                       {"i": 2, "kind": "residual", "vid": "", "file": "visit-packets/002.txt"}],
           "visits": [{"vid": "v001", "date": "2025-03-04", "facility": "Northgate Medical Center"}]}  # fmt: skip
    (d / "visits.json").write_text(json.dumps(rec), encoding="utf-8")
    (d / "exhibit_map.json").write_text(json.dumps({"ed-a.pdf": 1, "pt.pdf": 2}), encoding="utf-8")
    (d / "form.json").write_text(json.dumps({"visits": form}), encoding="utf-8")
    (d / "merged.md").write_text(merged, encoding="utf-8")
    (d / "entries.md").write_text(singles, encoding="utf-8")
    return d


def sr(d: Path, client: Client, levers: dict[str, Any] | None = None) -> NS:
    data = dict(FIRM_CONFIG)
    data["levers"] = {**(data.get("levers") or {}), **(levers or {})}
    cfg = config_mod.FirmConfig(path=Path("<test>"), data=data)
    return NS(slug_dir=d.parent.parent, unit=NS(unit=UNIT), cfg=cfg, log=lambda _m: None, doorway=client)


def test_an_accepted_repair_is_delivered_with_a_counts_row(tmp_path: Path) -> None:
    d = build(tmp_path)
    c = Client([GOOD])
    assert V.run(sr(d, c)) == 0
    assert len(c.calls) == 1 and c.calls[0][0] == V.STAGE
    out = (d / "merged.md").read_text(encoding="utf-8")
    assert "124/88" in out and "142/88" not in out and "(Exhibit 1 - p. 1)" in out
    check = json.loads((d / "visits.json").read_text(encoding="utf-8"))["check"]
    assert check["accepted"] == 1 and check["fabrication_left"] == 0 and check["misses_left"] == 0
    assert list((d / V.ANSWERS).glob("repair-*.json"))


def test_a_rejected_repair_changes_nothing_and_holds(tmp_path: Path) -> None:
    d = build(tmp_path)
    assert V.run(sr(d, Client([BAD, BAD]))) == V.EXIT_HELD
    assert (d / "merged.md").read_text(encoding="utf-8") == ENTRY
    rec = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert (
        rec["rejected"] == 1
        and rec["fabrication_left"] >= 1
        and "check" not in json.loads((d / "visits.json").read_text(encoding="utf-8"))
    )


def test_a_reply_naming_an_unknown_page_is_asked_again(tmp_path: Path) -> None:
    d = build(tmp_path)
    wrong = {"replace": [{"id": "P1", "t": "BP 124/88.", "pages": ["E9-p9"]}], "add": []}
    c = Client([wrong, GOOD])
    assert V.run(sr(d, c)) == 0 and len(c.calls) == 2


def test_a_resume_reuses_the_saved_answer_and_calls_nothing(tmp_path: Path) -> None:
    d = build(tmp_path)
    assert V.run(sr(d, Client([GOOD]))) == 0
    first = (d / "merged.md").read_text(encoding="utf-8")
    assert V.run(sr(d, Raises())) == 0
    assert (d / "merged.md").read_text(encoding="utf-8") == first


def test_an_added_paragraph_closes_a_coverage_miss(tmp_path: Path) -> None:
    fixed = ENTRY.replace("BP 142/88", "BP 124/88")
    d = build(tmp_path, merged=fixed)
    add = {"replace": [], "add": [{"after": "P1", "t": "There was no loss of consciousness.", "pages": ["E1-p1"]}]}
    assert V.run(sr(d, Client([add]), {V.REPAIR_LEVER: [*V.DEFAULT_REPAIR_ON, "coverage"]})) == 0
    out = (d / "merged.md").read_text(encoding="utf-8")
    assert out.index("no loss of consciousness") < out.index("Cyclobenzaprine")


def test_misses_within_the_lever_deliver_when_the_firm_holds_coverage(tmp_path: Path) -> None:
    held = {V.HOLD_LEVER: [*V.DEFAULT_HOLD, "coverage"]}
    d = build(tmp_path, merged=ENTRY.replace("BP 142/88", "BP 124/88"))
    assert V.run(sr(d, Client([{"replace": [], "add": []}]), held)) == V.EXIT_HELD
    d2 = build(tmp_path / "b", merged=ENTRY.replace("BP 142/88", "BP 124/88"))
    assert V.run(sr(d2, Client([{"replace": [], "add": []}]), {**held, V.LEVER: 1})) == 0


def test_a_faithful_entry_asks_nothing(tmp_path: Path) -> None:
    whole = ENTRY.replace("BP 142/88 and HR 92.", "BP 124/88 and HR 92. No loss of consciousness.")
    d = build(tmp_path, merged=whole)
    assert V.run(sr(d, Raises())) == 0


def test_a_new_assembly_is_checked_not_the_copy_saved_from_the_earlier_one(tmp_path: Path) -> None:
    """2026-12-06: a held job resumed from map down. assemble and merge wrote a
    new merged.md (the changed visit), but visit_check read the copy it had
    saved on the first run, so the earlier entries, with the earlier exhibit
    citations, went on into the document and the new ones were thrown away."""
    d = build(tmp_path)
    assert V.run(sr(d, Client([GOOD]))) == 0
    assert "124/88" in (d / "merged.md").read_text(encoding="utf-8")
    # merge runs again on the changed visit.
    new = ENTRY.replace("BP 142/88 and HR 92.", "BP 124/88 and HR 92. No loss of consciousness.")
    new = new.replace("was given by mouth.", "was given by mouth at triage.")
    (d / "merged.md").write_text(new, encoding="utf-8")
    assert V.run(sr(d, Raises())) == 0
    out = (d / "merged.md").read_text(encoding="utf-8")
    assert "at triage" in out and out.count("Cyclobenzaprine") == 1
    assert (d / VO.ORIG / "merged.md.orig").read_text(encoding="utf-8") == new
    # A resume of visit_check over its own delivered file keeps that copy.
    assert V.run(sr(d, Raises())) == 0
    assert (d / VO.ORIG / "merged.md.orig").read_text(encoding="utf-8") == new
    assert "at triage" in (d / "merged.md").read_text(encoding="utf-8")


def test_a_second_run_killed_between_its_stamp_and_its_file_keeps_the_saved_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every write visit_check stamped counts as its own: a later run killed
    after its stamp leaves the earlier delivered file on disk, which must not
    read as a new assembly (the saved copy thrown away, repaired text re-checked)."""
    d = build(tmp_path)
    original = (d / "merged.md").read_text(encoding="utf-8")
    assert V.run(sr(d, Client([GOOD]))) == 0
    delivered = (d / "merged.md").read_text(encoding="utf-8")
    real = VO._atomic

    def killed(path: Path, text: str) -> None:
        if path.name == "merged.md":
            raise KeyboardInterrupt
        real(path, text)

    monkeypatch.setattr(VO, "_atomic", killed)
    with pytest.raises(KeyboardInterrupt):
        VO.write(d, "merged.md", delivered + "a later repair\n\n")
    monkeypatch.setattr(VO, "_atomic", real)
    assert (d / "merged.md").read_text(encoding="utf-8") == delivered
    assert VO.originals(d, keep=True)["merged.md"] == original
    assert (d / VO.ORIG / "merged.md.orig").read_text(encoding="utf-8") == original


def test_two_entries_for_one_visit_hold_before_any_call(tmp_path: Path) -> None:
    d = build(tmp_path, singles=ENTRY)
    assert V.run(sr(d, Raises())) == V.EXIT_REPEAT
    assert json.loads((d / V.RECORD).read_text(encoding="utf-8"))["repeated_visits"] == 1


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_a_refused_or_cut_off_repair_fails_resumable_and_keeps_its_answers(tmp_path: Path, stop: str) -> None:
    d = build(tmp_path)
    c = Client([GOOD, GOOD], stop=stop)
    assert V.run(sr(d, c)) == V.EXIT_INFRA
    assert len(c.calls) == SA.ATTEMPTS and list((d / V.ANSWERS).glob("repair-*.json"))
    if stop == "max_tokens":
        assert c.calls[-1][1]["max_tokens"] == SA.RETRY_MAX_TOKENS
    assert (d / "merged.md").read_text(encoding="utf-8") == ENTRY
    assert V.run(sr(d, Client([GOOD]))) == 0  # the resume asks again and delivers


def test_another_form_is_not_checked(tmp_path: Path) -> None:
    d = build(tmp_path, form="each_writeup")
    assert V.run(sr(d, Raises())) == 0
    assert (d / "merged.md").read_text(encoding="utf-8") == ENTRY


def test_measure_prints_counts_and_no_word_of_the_record(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    d = build(tmp_path)
    assert V.main(["measure", str(d)]) == 0
    out = capsys.readouterr().out
    assert "v001" in out and "number" in out and "negated" in out
    for word in ("142", "124", "Northgate", "consciousness", "Cyclobenzaprine", "ed-a"):
        assert word.lower() not in out.lower(), word
    assert not (d / VO.ORIG).exists()  # measure writes nothing


def test_saved_answers_reuse_a_valid_answer_and_raise_typed_errors(tmp_path: Path) -> None:
    ok = Client([{"a": 1}])
    got = SA.ask(ok, "sys", "m", "u", tmp_path, stage="s", kind="k")
    assert got == {"a": 1} and SA.ask(Raises(), "sys", "m", "u", tmp_path, stage="s", kind="k") == {"a": 1}
    with pytest.raises(SA.Refused):
        SA.ask(Client([{}, {}], stop="refusal"), "sys", "m", "other", tmp_path, stage="s", kind="k")
    with pytest.raises(SA.Invalid):
        SA.ask(Client([{}, {}]), "sys", "m", "third", tmp_path, stage="s", kind="k", validate=lambda _d, _a: None)


FAITHFUL = ENTRY.replace("BP 142/88 and HR 92.", "BP 124/88 and HR 92. No loss of consciousness.")


def test_a_residual_entry_gets_the_fabrication_check_and_the_repair(tmp_path: Path) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    c = Client([RES_GOOD])
    assert V.run(sr(d, c)) == 0 and len(c.calls) == 1
    assert "Pain was 6 of 10. (Exhibit 2 - p. 1)" in (d / "entries.md").read_text(encoding="utf-8")
    row = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert row["residual_checked"] == 1 and row["residual_held"] == 0 and row["checked"] == 1


def test_a_residual_entry_still_wrong_after_the_repair_holds(tmp_path: Path) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    assert V.run(sr(d, Client([RES_BAD, RES_BAD]))) == V.EXIT_HELD
    assert (d / "entries.md").read_text(encoding="utf-8") == RESIDUAL_ENTRY
    assert json.loads((d / V.RECORD).read_text(encoding="utf-8"))["residual_held"] == 1


def test_a_residual_entry_widens_on_a_labelled_value_and_skips_coverage(tmp_path: Path) -> None:
    """Pain 8 is printed on p. 2 only: the citation widens at $0. The page's
    "No numbness" is not an item: a residual entry has no visit to cover."""
    entry = RESIDUAL_ENTRY.replace("Pain was 7 of 10.", "Pain was 8 of 10.")
    d = build(tmp_path, merged=FAITHFUL, singles=entry)
    assert V.run(sr(d, Raises())) == 0
    assert "(Exhibit 2 - p. 1-2)" in (d / "entries.md").read_text(encoding="utf-8")


def test_a_residual_entry_with_a_bare_number_off_its_page_goes_to_the_repair(tmp_path: Path) -> None:
    """A bare number found only on another page never widens the citation: it
    goes to the repair, and left after it is reported (``bare_number``), never held."""
    entry = RESIDUAL_ENTRY.replace("Pain was 7 of 10.", "The session lasted 8 minutes.")
    d = build(tmp_path, merged=FAITHFUL, singles=entry)
    client = Client([{"replace": [], "add": []}])
    assert V.run(sr(d, client)) == 0
    assert len(client.calls) == 1
    rec = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert rec["reported_by_class"].get("bare_number") == 1 and rec["held"] == 0


def test_a_residual_entry_with_a_pain_score_off_its_page_holds(tmp_path: Path) -> None:
    entry = RESIDUAL_ENTRY.replace("Pain was 7 of 10.", "Pain was 9 of 10.")
    d = build(tmp_path, merged=FAITHFUL, singles=entry)
    assert V.run(sr(d, Client([{"replace": [], "add": []}]))) == V.EXIT_HELD


def test_measure_reports_residual_entries_on_their_own_line(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    assert V.main(["measure", str(d)]) == 0
    lines = capsys.readouterr().out.splitlines()
    res = [ln for ln in lines if ln.startswith("residual:")]
    assert res == ["residual: 1 entries, 1 with a fabrication problem, widened 0, fabrication {'number': 1}"]
    assert not any(w in " ".join(lines).lower() for w in ("pain", "rehab", "pt.pdf", " 7 "))


# ---------------------------------------------------------------------------
# What holds (citation, number, repeats) and what is only reported
# ---------------------------------------------------------------------------

#: A second visit, on its own file (Exhibit 3).
PACKET_B = (
    "[visit v002 | date of service 03/09/2025 | Northgate Medical Center | every print of this one visit follows]\n\n"
    "=== FILE: ed-b.pdf (fileId f3) ===\n[p.1]\nFollow up. Neck pain improving.\n"
)
EMPTY: dict[str, list] = {"replace": [], "add": []}


def build2(tmp_path: Path, merged: str) -> Path:
    """`build`, plus a second visit (v002, Exhibit 3) and a set-aside print of v001 (Exhibit 1 p. 3)."""
    second = (
        "\n\n03/09/2025\nNorthgate Medical Center | History\n\nFollow up; neck pain improving. (Exhibit 3 - p. 1)\n"
    )
    d = build(tmp_path, merged=merged.rstrip("\n") + second)
    (d / "visit-packets" / "003.txt").write_text(PACKET_B, encoding="utf-8")
    rec = json.loads((d / "visits.json").read_text(encoding="utf-8"))
    rec["packets"].append({"i": 3, "kind": "visit", "vid": "v002", "file": "visit-packets/003.txt"})
    rec["visits"][0]["aside"] = [{"file": "ed-a.pdf", "pages": [3], "cover": {"file": "ed-a.pdf", "pages": [1]}}]
    rec["visits"].append({"vid": "v002", "date": "2025-03-09", "facility": "Northgate Medical Center"})
    (d / "visits.json").write_text(json.dumps(rec), encoding="utf-8")
    (d / "exhibit_map.json").write_text(json.dumps({"ed-a.pdf": 1, "pt.pdf": 2, "ed-b.pdf": 3}), encoding="utf-8")
    return d


def outcome(d: Path, c: Client, levers: dict[str, Any] | None = None) -> tuple[int, dict[str, Any], str]:
    """(exit, visit_check.json, the repair request sent or "")."""
    code = V.run(sr(d, c, levers))
    asked = c.calls[0][1]["messages"][0]["content"] if c.calls else ""
    return code, json.loads((d / V.RECORD).read_text(encoding="utf-8")), asked


def test_the_control_passes_with_report_only_counts_recorded(tmp_path: Path) -> None:
    code, rec, _ = outcome(build2(tmp_path, FAITHFUL), Raises())
    assert code == 0 and rec["hold"] == list(V.DEFAULT_HOLD)
    assert rec["held_by_class"] == {} and rec["reported_by_class"] == {} and rec["held"] == 0


@pytest.mark.parametrize(
    "change",
    [
        ("BP 124/88", "BP 134/88"),
        ("Cyclobenzaprine 10 mg", "Cyclobenzaprine 15 mg"),
        ("(Exhibit 1 - p. 2)", "(Exhibit 3 - p. 1)"),
    ],
    ids=["changed vital", "changed dose", "citation moved to another visit"],
)
def test_each_mutation_of_a_held_class_holds(tmp_path: Path, change: tuple[str, str]) -> None:
    assert change[0] in FAITHFUL
    code, rec, asked = outcome(build2(tmp_path, FAITHFUL.replace(*change)), Client([EMPTY]))
    assert code == V.EXIT_HELD and rec["held"], rec
    assert rec["held_by_class"] and set(rec["held_by_class"]) <= {"citation", "number"}
    assert '"problems"' in asked


@pytest.mark.parametrize(
    "change, kind, widen",
    [
        (("No loss of consciousness.", "Loss of consciousness."), "finding", None),
        (("No loss of consciousness.", ""), "coverage", None),
        (("No loss of consciousness.", "No loss of consciousness. No chest pain."), "negation", None),
        (("No loss of consciousness.", "No loss of consciousness. No chest pain."), "negation", "negation"),
    ],
    ids=[
        "dropped negation",
        "deleted no loss of consciousness",
        "negation not on the page",
        "negation not on the page, the firm widens the lever",
    ],
)
def test_negation_finding_and_coverage_are_reported_never_held_and_repaired_only_when_a_firm_asks(
    tmp_path: Path, change: tuple[str, str], kind: str, widen: str | None
) -> None:
    """A negation, finding or coverage flag is recorded and reported and asks for no paid repair by default
    (``visit_repair_on``): on one real job 100 of 102 repair requests were for negation, and 9 of 10 sampled
    were false; coverage asked back what the fact list leaves out. A firm may widen the lever."""
    d = build2(tmp_path, FAITHFUL.replace(*change))
    lever = {V.REPAIR_LEVER: [*V.DEFAULT_REPAIR_ON, widen]} if widen else None
    code, rec, asked = outcome(d, Client([EMPTY]) if widen else Raises(), lever)
    assert code == 0 and rec["held"] == 0 and rec["held_by_class"] == {}, rec
    assert rec["reported_by_class"].get(kind), rec["reported_by_class"]
    assert ("chest" in asked) if widen else asked == "", "a repair only for a class the firm asked for"
    assert "check" in json.loads((d / "visits.json").read_text(encoding="utf-8"))


def test_the_default_repair_classes_are_citation_number_and_length() -> None:
    assert V.DEFAULT_REPAIR_ON == ("citation", "number", "length")


def test_a_repair_asked_for_a_number_does_not_list_a_coverage_miss_unless_the_firm_widens_it(
    tmp_path: Path,
) -> None:
    """ENTRY has a wrong pressure (number) and leaves out "no loss of consciousness" (coverage)."""
    _code, _rec, asked = outcome(build(tmp_path), Client([EMPTY, EMPTY]))
    body = json.loads(asked)
    assert [p["kind"] for p in body["problems"]] == ["number"] and body["missing"] == [], body
    wide = {V.REPAIR_LEVER: [*V.DEFAULT_REPAIR_ON, "coverage"]}
    _code, _rec, asked = outcome(build(tmp_path / "b"), Client([EMPTY, EMPTY]), wide)
    assert any("consciousness" in m["item"] for m in json.loads(asked)["missing"]), asked


def test_an_unknown_repair_class_is_refused_by_the_config_check() -> None:
    data = {**FIRM_CONFIG, "levers": {**(FIRM_CONFIG.get("levers") or {}), V.REPAIR_LEVER: ["citation", "spelling"]}}
    errs = config_mod.validate(data)
    assert any("visit_repair_on" in e and "spelling" in e for e in errs), errs


def test_a_firm_can_switch_a_reported_class_back_to_holding(tmp_path: Path) -> None:
    lever = {V.HOLD_LEVER: [*V.DEFAULT_HOLD, "finding"]}
    code, rec, _ = outcome(build2(tmp_path, FAITHFUL.replace("No loss", "Loss")), Client([EMPTY]), lever)
    assert code == V.EXIT_HELD and set(rec["held_by_class"]) == {"finding"}, rec


def test_a_number_on_a_neighbouring_kept_page_widens_and_passes(tmp_path: Path) -> None:
    entry = FAITHFUL.replace(
        "Cyclobenzaprine 10 mg was given by mouth. (Exhibit 1 - p. 2)",
        "Cyclobenzaprine dose 10 by mouth. (Exhibit 1 - p. 1)",
    )
    d = build2(tmp_path, entry)
    code, rec, _ = outcome(d, Raises())
    assert code == 0 and rec["widened"] >= 1, rec
    assert "Cyclobenzaprine dose 10 by mouth. (Exhibit 1 - p. 1-2)" in (d / "merged.md").read_text(encoding="utf-8")


def test_a_citation_of_a_set_aside_print_of_the_visit_passes(tmp_path: Path) -> None:
    entry = FAITHFUL.replace("(Exhibit 1 - p. 2)", "(Exhibit 1 - p. 2, 3)")
    code, rec, _ = outcome(build2(tmp_path, entry), Raises())
    assert code == 0 and rec["held_by_class"] == {}, rec


def test_a_visit_with_no_entry_holds_unless_repeats_is_reported(tmp_path: Path) -> None:
    assert V.run(sr(build(tmp_path, merged=""), Raises())) == V.EXIT_HELD
    lever = {V.HOLD_LEVER: ["citation", "number"]}
    assert V.run(sr(build(tmp_path / "b", merged=""), Raises(), lever)) == 0


def test_a_residual_repair_carries_only_the_pages_its_entry_cites(tmp_path: Path) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    c = Client([RES_GOOD])
    assert V.run(sr(d, c)) == 0
    pages = json.loads(c.calls[0][1]["messages"][0]["content"])["pages"]
    assert [p["id"] for p in pages] == ["E2-p1"], "never every page of the file (2026-12-05: 2.9M characters)"


class TooLarge(Client):
    def call(self, stage: str, **kw: Any) -> NS:
        from jobs.request_size import RequestTooLarge

        self.calls.append((stage, kw))
        raise RequestTooLarge(stage=stage, model="m", custom_id=None, measured=None, limit=1, max_tokens=1)


def test_a_repair_too_large_to_send_ends_the_stage_on_codes_check_and_is_counted(tmp_path: Path) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    c = TooLarge()
    assert V.run(sr(d, c)) == V.EXIT_HELD, "a number off its page still holds by code; never a resumable stop"
    assert len(c.calls) == 1, "asked once, never retried"
    row = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert row["repair_too_large"] == 1 and "failed" not in row
