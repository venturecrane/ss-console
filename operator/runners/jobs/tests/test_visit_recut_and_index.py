"""The visit-first cut's two model-facing pieces at $0 (plan chron-visit-first, section 1).

The labeller (``medchron/visits/index``, sent by ``stages/visit_cut``): every
record page of each file, in requests of about 20 consecutive pages, on the
mechanical tier; a page's date keys it only by code's acceptance
(``medchron/visits/labels``); each answer is saved under
``runs/<unit>/visit_answers/`` and reused; the accepted labels are recorded in
``visits.json`` and replayed by the re-cut at $0; a request refused after its
attempts ends ``visit_cut`` with 75.

The one re-cut pass (``medchron/visits/recut``, run by ``stages/visit_recut``
inside ``map``): a NOT-THIS-VISIT row moves a whole section only on a printed
heading date of another visit; a residual entry joins the visit of its date
and facility; unchanged packets keep their maps, changed ones are retired and
composed again; a count still other than one holds after it, and the pass
runs once.

Every file and name here is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron.visits import cut as CUT, index as IX, labels as L, record as R
from jobs.medchron.visits.recut import Moves, recut
from jobs.stages import compose_visits as CV, visit_cut, visit_recut as RV

FAC = "SUNRISE PHYSICAL THERAPY"
BODY_A = "Cervical traction applied for twelve minutes with good tolerance and no increase in symptoms."
BODY_B = "Neck pain three of ten, improved rotation to the left by ten degrees since the last session."


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def moved_files() -> dict[str, str]:
    """a.pdf's 03/04 note prints a 03/11 therapy summary line on its second page; b.pdf is the 03/11 note."""
    return {
        "a.pdf": doc(f"{FAC}\nDaily Note\nDate of Service: 03/04/2025\n{BODY_A}",
                     f"{FAC}\nPatient education provided regarding posture and lifting mechanics.\n"
                     "Therapy summary - 03/11/2025\nManual therapy to the upper trapezius, soft tissue mobilization."),
        "b.pdf": doc(f"{FAC}\nDaily Note\nDate of Service: 03/11/2025\n{BODY_B}"),
    }  # fmt: skip


UNDATED = doc(
    f"{FAC}\nTherapy summary - 02/11/2025\nPatient performed chin tucks and scapular retraction with good form."
)


class Cfg:
    def __init__(self, tree: dict[str, Any]) -> None:
        self.tree = tree

    def get(self, section: str, key: str | None = None, default: Any = None) -> Any:
        node = self.tree.get(section, {})
        got = node if key is None else (node.get(key) if isinstance(node, dict) else None)
        return default if got is None else got


CFG = Cfg({"models": {"tiers": {"mechanical": "mech-model", "composition": "comp-model", "judgment": "j-model"}}})


class Doorway:
    """Answers each call in turn from `replies` ((text, stop_reason)); records every call."""

    def __init__(self, *replies: tuple[str, str]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def call(self, stage: str, **kw: Any) -> NS:
        self.calls.append({"stage": stage, **kw})
        text, stop = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return NS(text=text, stop_reason=stop)


def label_reply(date: str, pages: int = 1) -> tuple[str, str]:
    """Every page labelled with `date` as its service date (none when empty)."""
    rows = [{"page": n, "facility": FAC, "starts": n == 1,
             "dates": [{"d": date, "r": "service"}] if date else []}
            for n in range(1, pages + 1)]  # fmt: skip
    return json.dumps({"pages": rows}), "end_turn"


def sr_for(tmp: Path, files: dict[str, str], doorway: Doorway | None = None) -> NS:
    slug = tmp / "slug"
    (slug / "units").mkdir(parents=True)
    (slug / "text").mkdir()
    rows = []
    for name, text in files.items():
        p = slug / "text" / f"{name}.txt"
        p.write_text(text, encoding="utf-8")
        stem, ext = name.rsplit(".", 1)
        rows.append({"id": f"id-{stem}", "name": stem, "ext": f".{ext}", "text_path": str(p), "compose": True})
    (slug / "units" / "u.json").write_text(json.dumps(rows), encoding="utf-8")
    d = slug / "runs" / "u"
    d.mkdir(parents=True)
    (d / "form.json").write_text(json.dumps({"visits": R.VISIT_FIRST}), encoding="utf-8")
    log: list[str] = []
    return NS(slug_dir=slug, unit=NS(unit="u"), cfg=CFG, doorway=doorway or Doorway(("{}", "end_turn")),
              log=log.append, lines=log, d=d)  # fmt: skip


# ---------------------------------------------------------------------------
# The index request
# ---------------------------------------------------------------------------


def test_a_label_date_printed_on_the_page_is_accepted_saved_recorded_and_reused(tmp_path: Path):
    sr = sr_for(tmp_path, {"pt.pdf": UNDATED}, Doorway(label_reply("02/11/2025")))
    assert visit_cut.run(sr) == 0
    assert len(sr.doorway.calls) == 1
    call = sr.doorway.calls[0]
    assert call["stage"] == "visit_cut" and call["model"] == "mech-model"
    assert "[p.1]" in call["messages"][0]["content"] and '"dates"' in call["system"] and '"line"' not in call["system"]
    rec = R.read(sr.d)
    assert rec is not None and [(v["date"], v["facility"].upper()) for v in rec["visits"]] == [("2025-02-11", FAC)]
    assert rec["page_labels"]["id-pt:1"]["date"] == "2025-02-11" and rec["residual"] == []
    assert len(list((sr.d / IX.DIR).glob(f"{IX.KIND}-*.json"))) == 1
    rel = json.loads((sr.d / "relation.json").read_text())
    assert [(v["date"], v["relation"]) for v in rel["visits"]] == [("2025-02-11", "treatment")]
    assert rel["no_care_pages"] == {"count": 0, "pages": []}, "the spot-check list is always written"
    assert visit_cut.run(sr) == 0  # a resume
    assert len(sr.doorway.calls) == 1, "the saved answer is reused, nothing asked twice"


def test_the_recut_replays_the_recorded_labels_without_asking(tmp_path: Path):
    sr = sr_for(tmp_path, {"pt.pdf": UNDATED}, Doorway(label_reply("02/11/2025")))
    assert visit_cut.run(sr) == 0
    rec = R.read(sr.d)
    assert rec is not None
    c = CUT.cut(visit_cut.unit_files(sr), sr.cfg, labels=L.Replay(rec["page_labels"]))
    assert [(d, f.upper()) for d, f in c.visits] == [("2025-02-11", FAC)]
    assert CUT.cut(visit_cut.unit_files(sr), sr.cfg).visits == {}, "without the labels the page is residual"
    assert len(sr.doorway.calls) == 1


def test_a_label_date_the_page_does_not_print_leaves_it_residual(tmp_path: Path):
    sr = sr_for(tmp_path, {"pt.pdf": UNDATED}, Doorway(label_reply("02/12/2025")))
    assert visit_cut.run(sr) == 0
    rec = R.read(sr.d)
    assert rec is not None and rec["visits"] == []
    assert [(r["file_id"], r["pages"]) for r in rec["residual"]] == [("id-pt", [1])]


def test_a_reply_that_is_not_the_label_shape_labels_nothing(tmp_path: Path):
    sr = sr_for(tmp_path, {"pt.pdf": UNDATED}, Doorway(("I cannot label this.", "end_turn")))
    assert visit_cut.run(sr) == 0
    assert len(sr.doorway.calls) == 2  # asked again once, then no label
    rec = R.read(sr.d)
    assert rec is not None and rec["visits"] == [] and rec["page_labels"] == {}


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_a_label_request_refused_or_cut_off_after_its_attempts_fails_resumable(tmp_path: Path, stop: str):
    sr = sr_for(tmp_path, {"pt.pdf": UNDATED}, Doorway(("", stop)))
    assert visit_cut.run(sr) == visit_cut.EXIT_INFRA == 75
    assert len(sr.doorway.calls) == 2
    assert R.read(sr.d) is None, "no packets written"
    assert list((sr.d / IX.DIR).glob(f"{IX.KIND}-*.json")), "the failed answer is kept for the next run"
    if stop == "max_tokens":
        assert sr.doorway.calls[1]["max_tokens"] == IX.RETRY_MAX_TOKENS


class LongPages:
    """Labels every page with no date, but cuts off any request over `most` pages; records each call's pages."""

    def __init__(self, most: int = 5) -> None:
        self.most = most
        self.calls: list[list[int]] = []

    def call(self, stage: str, **kw: Any) -> NS:
        pages = [int(p) for p in re.findall(r"\[p\.(\d+)\]", kw["messages"][0]["content"])]
        self.calls.append(pages)
        if len(pages) > self.most:
            return NS(text='{"pages": [', stop_reason="max_tokens", usage=NS(output_tokens=kw["max_tokens"]))
        rows = [{"page": p, "dates": [], "starts": False} for p in pages]
        return NS(text=json.dumps({"pages": rows}), stop_reason="end_turn", usage=NS(output_tokens=40 * len(pages)))


MANY = doc(*[f"{FAC}\nExercise log\n{BODY_A}"] * 10)


def test_a_batch_cut_off_after_its_retry_is_asked_in_halves_and_every_page_is_labelled(tmp_path: Path):
    sr = sr_for(tmp_path, {"many.pdf": MANY}, LongPages())  # type: ignore[arg-type]
    assert visit_cut.run(sr) == 0
    calls = sr.doorway.calls
    assert [len(c) for c in calls] == [10, 10, 5, 5], "the whole batch twice, then each half once"
    rec = R.read(sr.d)
    assert rec is not None and sorted(rec["page_labels"]) == sorted(f"id-many:{p}" for p in range(1, 11))
    assert any(f"{IX.RETRY_MAX_TOKENS} output tokens, {IX.RETRY_MAX_TOKENS // 10} a page (max_tokens)" in ln
               for ln in sr.lines)  # fmt: skip
    assert any("40 a page (end_turn)" in ln for ln in sr.lines)
    assert len(list((sr.d / IX.DIR).glob(f"{IX.KIND}-*.json"))) == 3, "each half is its own saved answer"
    assert visit_cut.run(sr) == 0  # a resume
    assert len(calls) == 4, "a resume pays neither for the cut-off batch nor for the halves"


def test_halves_are_split_again_down_to_one_page_and_only_one_page_still_cut_off_fails(tmp_path: Path):
    sr = sr_for(tmp_path, {"many.pdf": MANY}, LongPages(most=2))  # type: ignore[arg-type]
    assert visit_cut.run(sr) == 0
    rec = R.read(sr.d)
    assert rec is not None and len(rec["page_labels"]) == 10
    answered = [c for c in sr.doorway.calls if len(c) <= 2]
    assert sorted(p for c in answered for p in c) == list(range(1, 11)), "10 to 5 to 2 and 3 to 1 and 2"
    sr = sr_for(tmp_path / "one", {"many.pdf": MANY}, LongPages(most=0))  # type: ignore[arg-type]
    assert visit_cut.run(sr) == visit_cut.EXIT_INFRA == 75
    assert R.read(sr.d) is None


def test_the_saved_reader_finds_the_halves_of_a_batch_cut_off_and_split(tmp_path: Path):
    sr = sr_for(tmp_path, {"many.pdf": MANY}, LongPages(most=2))  # type: ignore[arg-type]
    assert visit_cut.run(sr) == 0
    calls = len(sr.doorway.calls)
    f = json.loads((sr.slug_dir / "units" / "u.json").read_text(encoding="utf-8"))[0]
    saved = IX.Saved(sr.d, "mech-model")
    got = saved(f, L.WN.pages_of(MANY))
    assert sorted(got) == list(range(1, 11)), "every page answered in a half is read back at $0"
    assert saved.found == len([c for c in sr.doorway.calls if len(c) <= 2]), "one saved answer per answered half"
    assert len(sr.doorway.calls) == calls


def test_record_pages_go_out_ten_consecutive_pages_of_one_file_at_a_time(tmp_path: Path):
    many = doc(*[f"{FAC}\nExercise log\n{BODY_A}"] * 25)
    bill = "STATEMENT OF ACCOUNT\nAmount due $120.00\nCPT 97110 therapeutic exercise $120.00\nBalance due $120.00"
    files = {"many.pdf": many, **moved_files(), "bill.pdf": doc(bill)}
    sr = sr_for(tmp_path, files, Doorway(label_reply("")))
    assert visit_cut.run(sr) == 0
    sent = [c["messages"][0]["content"] for c in sr.doorway.calls]
    assert [t.count("[p.") for t in sent] == [10, 10, 5, 2, 1], "a.pdf and b.pdf are labelled too; the bill is not"
    assert all(t.count("=== FILE:") == 1 for t in sent)


# ---------------------------------------------------------------------------
# The re-cut
# ---------------------------------------------------------------------------


def test_not_this_visit_moves_a_whole_section_only_on_a_printed_heading_date_of_another_visit():
    c = CUT.cut(moved_files())
    assert sorted(c.visits) == [("2025-03-04", FAC), ("2025-03-11", FAC)]
    m = Moves()
    c2 = recut(c, [{"vid": "v001", "date": "2025-03-11", "file_id": "a.pdf", "page": 2}], moves=m)
    assert list(c2.visits) == [("2025-03-11", FAC)]
    assert {s.file_id for s in c2.visits[("2025-03-11", FAC)].sections} == {"a.pdf", "b.pdf"}
    assert [mv["sid"] for mv in m.moved] == ["f001s001"]
    assert sorted(c.visits) == [("2025-03-04", FAC), ("2025-03-11", FAC)], "the cut given is unchanged"
    m2 = Moves()
    same = recut(c, [{"vid": "v001", "date": "2025-03-18", "file_id": "a.pdf"}], moves=m2)
    assert sorted(same.visits) == sorted(c.visits) and m2.moved == [] and m2.refused


def test_a_residual_entry_on_a_visit_date_and_facility_brings_its_undated_pages_into_that_visit():
    files = {"b.pdf": moved_files()["b.pdf"],
             "c.pdf": doc("Home program sheet\nChin tucks ten repetitions three times daily, scapular squeezes.")}  # fmt: skip
    c = CUT.cut(files)
    assert c.residual == [("c.pdf", 1)]
    row = {"date": "2025-03-11", "provider": "Sunrise Physical Therapy", "file_id": "c.pdf", "pages": [1]}
    c2 = recut(c, residual_entries=[row])
    assert c2.residual == []
    assert {s.file_id for s in c2.visits[("2025-03-11", FAC)].sections} == {"b.pdf", "c.pdf"}
    other = recut(c, residual_entries=[{**row, "provider": "Desert Imaging"}])
    assert other.residual == [("c.pdf", 1)]


def entry(date: str, file: str, page: int = 1) -> str:
    return f"{date}\n{FAC} | Daily Note\nDaily Note\nThe note states a finding. (FILE: {file}, p. {page})"


def answer(*entries: str, conflicts: str = "none observed") -> str:
    body = "\n\n".join(entries) or "none in this chunk"
    return (f"## ENTRIES\n{body}\n\n## INDEX\nnone in this chunk\n\n## BILLING-DATES\nnone in this chunk\n\n"
            f"## CONFLICTS / REFERENCED-BUT-ABSENT\n{conflicts}\n\n## FILES-SEEN\nnone\n" + "x" * 120)  # fmt: skip


def cut_and_answer(tmp: Path, answers: dict[str, str]) -> tuple[NS, list[dict[str, Any]]]:
    """visit_cut on the moved files, then a map file per packet (by vid) as the writer answered."""
    sr = sr_for(tmp, moved_files())
    assert visit_cut.run(sr) == 0
    rows = CV._rows(sr.d)
    for row in rows:
        (sr.d / f"map-{int(row['i']):02d}.md").write_text(answers[row["vid"]], encoding="utf-8")
        (sr.d / f"chunk-{int(row['i']):02d}.txt").write_text(R.packet_text(sr.d, row), encoding="utf-8")
    return sr, rows


def test_the_recut_retires_only_changed_packets_and_their_maps(tmp_path: Path):
    ntv = "NOT-THIS-VISIT | 03/11/2025 | (FILE: a.pdf, p. 2) | the therapy summary is the next session"
    sr, rows = cut_and_answer(tmp_path, {"v001": answer(entry("03/04/2025", "a.pdf"), conflicts=ntv),
                                         "v002": answer(entry("03/11/2025", "b.pdf"))})  # fmt: skip
    assert [(r["i"], r["vid"]) for r in rows] == [(1, "v001"), (2, "v002")]
    assert RV.run(sr, sr.d, rows, CV.counts(sr.d, rows)) is True
    new = CV._rows(sr.d)
    assert [(r["i"], r["vid"]) for r in new] == [(3, "v001")], "the joined visit is one new packet"
    assert (sr.d / "map-01.md.retired").is_file() and (sr.d / "map-02.md.retired").is_file()
    assert not (sr.d / "map-01.md").exists() and not (sr.d / "chunk-02.txt").exists()
    rec = json.loads((sr.d / RV.RECORD).read_text(encoding="utf-8"))
    assert rec["changed"] and rec["retired"] == [1, 2] and rec["moves"]["moved"]
    assert R.read(sr.d)["page_labels"] == {}  # type: ignore[index]


def test_a_count_other_than_one_holds_only_after_the_recut_and_the_recut_runs_once(tmp_path, monkeypatch):
    two = answer(entry("03/04/2025", "a.pdf"), entry("03/04/2025", "a.pdf", 2))
    sr, rows = cut_and_answer(tmp_path, {"v001": two, "v002": answer(entry("03/11/2025", "b.pdf"))})
    composed: list[list[int]] = []
    monkeypatch.setattr(CV, "_compose", lambda _sr, _d, rs, *_a: composed.append([int(r["i"]) for r in rs]) or 0)
    ran: list[int] = []
    real = RV.run
    monkeypatch.setattr(RV, "run", lambda *a: ran.append(1) or real(*a))
    assert CV.run(sr, sr.d, "system", 1000) == CV.EXIT_HELD
    assert ran == [1] and composed == [[1, 2]], "nothing changed, so nothing is composed again"
    holds = json.loads((sr.d / CV.HOLDS).read_text(encoding="utf-8"))
    assert [(h["i"], h["entries"]) for h in holds] == [(1, 2)]
    assert CV.run(sr, sr.d, "system", 1000) == CV.EXIT_HELD
    assert ran == [1], "the re-cut is capped at one"


def test_a_two_entry_answer_whose_second_date_is_printed_as_a_heading_is_cut_again_and_composed(tmp_path, monkeypatch):
    two = answer(entry("03/04/2025", "a.pdf"), entry("03/11/2025", "a.pdf", 2))
    sr, rows = cut_and_answer(tmp_path, {"v001": two, "v002": answer(entry("03/11/2025", "b.pdf"))})
    composed: list[list[int]] = []

    def compose(_sr: Any, d: Path, rs: list[dict[str, Any]], *_a: Any) -> int:
        composed.append([int(r["i"]) for r in rs])
        for r in rs:
            p = d / f"map-{int(r['i']):02d}.md"
            if not p.exists():
                p.write_text(answer(entry("03/11/2025", "a.pdf")), encoding="utf-8")
        return 0

    monkeypatch.setattr(CV, "_compose", compose)
    assert CV.run(sr, sr.d, "system", 1000) == 0
    assert composed == [[1, 2], [3]]
    assert not (sr.d / CV.HOLDS).exists()


def test_a_new_cut_clears_the_last_cuts_recut_cap_and_holds_so_its_map_recuts_again(tmp_path, monkeypatch):
    two = answer(entry("03/04/2025", "a.pdf"), entry("03/04/2025", "a.pdf", 2))
    sr, _ = cut_and_answer(tmp_path, {"v001": two, "v002": answer(entry("03/11/2025", "b.pdf"))})
    monkeypatch.setattr(CV, "_compose", lambda *_a: 0)
    ran: list[int] = []
    real = RV.run
    monkeypatch.setattr(RV, "run", lambda *a: ran.append(1) or real(*a))
    assert CV.run(sr, sr.d, "system", 1000) == CV.EXIT_HELD and ran == [1]
    assert (sr.d / RV.RECORD).exists() and (sr.d / CV.HOLDS).exists()
    assert visit_cut.run(sr) == 0
    assert not (sr.d / RV.RECORD).exists() and not (sr.d / CV.HOLDS).exists()
    for row in CV._rows(sr.d):
        text = two if row["vid"] == "v001" else answer(entry("03/11/2025", "b.pdf"))
        (sr.d / f"map-{int(row['i']):02d}.md").write_text(text, encoding="utf-8")
    assert CV.run(sr, sr.d, "system", 1000) == CV.EXIT_HELD
    assert ran == [1, 1], "the second map re-cuts"


def test_a_writer_date_no_visit_of_the_cut_has_moves_nothing_even_when_printed_as_a_heading():
    """The redo's twins: a re-print of the 03/04 note carries a problem-list
    line dated 09/20/2018; the writer named that date. No visit is on it, so
    the section stays in its visit."""
    files = moved_files()
    files["a.pdf"] = files["a.pdf"].replace("Patient education", "Problem list - 09/20/2018\nPatient education")
    c = CUT.cut(files)
    m = Moves()
    same = recut(c, [{"vid": "v001", "date": "2018-09-20", "file_id": "a.pdf", "page": 2}], moves=m)
    assert sorted(same.visits) == sorted(c.visits) and m.moved == [] and m.refused


def test_a_recut_from_older_rules_is_redone_once_from_its_recorded_inputs(tmp_path, monkeypatch):
    """The held redo of 2026-12-06: its pass moved two re-prints to dates no visit has. A resume naming
    ``map`` redoes the pass under today's rules from the record's own inputs; the answers of today's
    packets no longer carry the writer's rows, so reading them would undo every good move too."""
    ntv = "NOT-THIS-VISIT | 03/11/2025 | (FILE: a.pdf, p. 2) | the therapy summary is the next session"
    sr, rows = cut_and_answer(tmp_path, {"v001": answer(entry("03/04/2025", "a.pdf"), conflicts=ntv),
                                         "v002": answer(entry("03/11/2025", "b.pdf"))})  # fmt: skip
    assert RV.run(sr, sr.d, rows, CV.counts(sr.d, rows)) is True
    (sr.d / "map-03.md").write_text(answer(entry("03/11/2025", "a.pdf", 2)), encoding="utf-8")
    p = sr.d / RV.RECORD
    old = json.loads(p.read_text(encoding="utf-8"))
    del old["rules"]
    p.write_text(json.dumps(old), encoding="utf-8")
    assert not RV.current(sr.d)
    composed: list[list[int]] = []
    monkeypatch.setattr(CV, "_compose", lambda _sr, _d, rs, *_a: composed.append([int(r["i"]) for r in rs]) or 0)
    assert CV.run(sr, sr.d, "system", 1000) == 0
    rec = json.loads(p.read_text(encoding="utf-8"))
    assert rec["rules"] == RV.RULES and rec["inputs"]["not_this_visit"], "the recorded inputs, not the answers"
    assert rec["moves"]["moved"] and [r["i"] for r in CV._rows(sr.d)] == [3], "the same cut, packet 3 kept"
    assert (sr.d / RV.PREV).is_file()
    assert CV.run(sr, sr.d, "system", 1000) == 0 and RV.current(sr.d)
    assert json.loads(p.read_text(encoding="utf-8")) == rec, "redone once"
