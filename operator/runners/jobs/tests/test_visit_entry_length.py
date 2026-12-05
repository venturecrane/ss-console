"""The visit entry's length and repeats (lead, 2026-12-04), at $0 with a scripted writer.

The real writer's entries ran two to three times the firm's own: a fact in
several paragraphs, page-break copies restated, administrative text written
out. Code sets each visit a word ceiling the packet states
(``visits.words``), drops a paragraph the visit's earlier paragraphs already
hold (``assemble_visits.drop_repeats``), and sends an entry over 1.5 times
its ceiling to the one repair request, told to remove repeats and
administrative text only (``visit_check``). The ceiling is a guard, never a
target (2026-12-04): a shortening that loses a number, negation, drug or
finding word is refused.

Every file, name, date and value here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import test_visit_relation as VR

from jobs.medchron.visits import packets as PK, record as REC, words as W
from jobs.stages import assemble, assemble_visits as AV, compose_visits as CV, visit_check as VC
from jobs.stages.visit_check_rules import Key as VR_Key

DATE = "03/04/2025"
HEAD = "Northgate Medical Center"
P1 = "Patient reports neck pain after the collision and denies loss of consciousness. (FILE: ed.pdf, p. 1)"
P2 = "Blood pressure 142/88 and pulse 76 on arrival. (FILE: ed.pdf, p. 2)"
P3 = "Cervical spine films showed no fracture. (FILE: ed.pdf, p. 7)"


def entry(*paras: str, heading: str = "History") -> str:
    return f"{DATE}\n{HEAD} | {heading}\n" + "\n\n".join(paras)


def _rec(d: Path, parts: int = 1) -> None:
    rec = {"form": REC.VISIT_FIRST, "visits": [{"vid": "v001", "date": "2025-03-04", "facility": HEAD}],
           "packets": [{"i": n, "kind": REC.VISIT, "vid": "v001", "part": n, "parts": parts,
                        "file": f"visit-packets/{n:03d}.txt"} for n in range(1, parts + 1)]}  # fmt: skip
    (d / REC.NAME).write_text(json.dumps(rec), encoding="utf-8")


def _frag(n: int, text: str) -> dict[str, Any]:
    return {"src": f"map-{n:02d}.md", "date": "2025-03-04", "provider": HEAD, "key": "x", "text": text}


# ---- the ceiling, in the packet ---------------------------------------------------------
def test_the_ceiling_is_set_by_kept_pages_and_kind_and_stated_in_the_packet():
    c = VR.visits((VR.CLINIC, "03/04/2025", "Neck pain after the collision."))
    v = next(iter(c.visits.values()))
    assert W.ceiling(v) == W.FLOOR, "one page x 60 words is under the floor"
    words = W.ceilings(c)
    packets = PK.build(c, 128000, words=words)
    assert f"| the whole entry at most {W.FLOOR} words]" in packets[0].text.splitlines()[0]
    assert "at most" not in PK.build(c, 128000)[0].text.splitlines()[0], "no ceiling, no clause"


def test_the_ceiling_numbers_are_levers():
    c = VR.visits((VR.CLINIC, "03/04/2025", "Neck pain after the collision."))
    v = next(iter(c.visits.values()))
    levers = {"visit_words_per_page": 300, "visit_words_cap": {"own": 250}, "visit_words_floor": 10}
    cfg = NS(get=lambda section, key, default=None: levers.get(key, default))
    assert W.ceiling(v, cfg) == 250
    cfg2 = NS(get=lambda section, key, default=None: {"visit_words_floor": 400}.get(key, default))
    assert W.ceiling(v, cfg2) == 400


# ---- repeats dropped by code ---------------------------------------------------------------
def test_a_repeated_paragraph_is_dropped_and_counted(tmp_path):
    _rec(tmp_path)
    frags = [_frag(1, entry(P1, P2, P1.replace("p. 1", "p. 4")))]
    AV.regroup(tmp_path, frags, None)
    assert frags[0]["text"].count("denies loss of consciousness") == 1
    assert json.loads((tmp_path / AV.REPEATS).read_text())["dropped"] == 1


def test_a_paragraph_adding_anything_new_is_kept():
    frags = [
        _frag(
            1,
            entry(P1, P2, "Blood pressure 142/88 and pulse 76 on arrival, pulse 80 at discharge. (FILE: ed.pdf, p. 3)"),
        )
    ]
    assert AV.drop_repeats(frags) == 0
    assert "pulse 80" in frags[0]["text"]


def test_a_contained_paragraph_goes_and_its_emptied_heading_with_it():
    held = f"Physical Exam\n{P2.replace('p. 2', 'p. 9')}"
    frags = [
        _frag(1, entry(P1, P2)),
        _frag(2, entry(held.split(chr(10))[1], f"Imaging\n{P3}", heading="Physical Exam")),
    ]
    assert AV.drop_repeats(frags) == 1
    assert frags[1]["text"].splitlines()[1] == f"{HEAD} | Imaging", "line 2 names the first heading left"
    assert "Physical Exam" not in frags[1]["text"] and P3 in frags[1]["text"]


# ---- later parts: additions appended, never rewrites ------------------------------------
class Writer:
    """compose.prepare / compose_todo / finish, answering each packet from a script."""

    def __init__(self, d: Path, answers: dict[int, str]) -> None:
        self.d, self.answers, self.requests = d, answers, {}

    def prepare(self, sr: Any, d: Path, chunks: list[tuple[int, str]]) -> list[tuple[int, str]]:
        return [c for c in chunks if not (d / f"map-{c[0]:02d}.md").exists()]

    def compose_todo(self, sr: Any, d: Path, todo: list[tuple[int, str]], system: str, max_tokens: int) -> NS:
        for i, text in todo:
            self.requests[i] = text
            (d / f"map-{i:02d}.md").write_text(f"## ENTRIES\n{self.answers[i]}\n\n## INDEX\nnone\n", encoding="utf-8")
        return NS(truncated=[], refused=[], emptied=[], infra=False)

    def finish(self, sr: Any, d: Path, agg: Any, numbers: list[int]) -> int:
        return 0


def test_part_two_gets_the_entry_so_far_and_only_its_additions_reach_the_entry(tmp_path, monkeypatch):
    from jobs.stages import compose as C

    (tmp_path / "visit-packets").mkdir()
    for n in (1, 2):
        (tmp_path / "visit-packets" / f"{n:03d}.txt").write_text(f"[visit v001 | part {n}]\n", encoding="utf-8")
    _rec(tmp_path, parts=2)
    rewrite = entry(P1, P2, P3)  # part 2 restates part 1 in full, then adds P3
    w = Writer(tmp_path, {1: entry(P1, P2), 2: rewrite})
    for name in ("prepare", "compose_todo", "finish"):
        monkeypatch.setattr(C, name, getattr(w, name))
    sr = NS(log=lambda *_: None)
    assert CV._compose(sr, tmp_path, CV._rows(tmp_path), "system", 1000) == 0  # type: ignore[arg-type]
    assert "[the entry written so far for this visit" in w.requests[2] and P2 in w.requests[2]
    assert "[the entry written so far" not in w.requests[1]
    entries, _ = assemble.parse_maps(tmp_path, ["map-01.md", "map-02.md"])
    groups = AV.regroup(tmp_path, entries, None)
    text = "\n".join(e["text"] for g in groups.values() for e in g)
    assert [text.count(p.split(" (FILE")[0]) for p in (P1, P2, P3)] == [1, 1, 1]


# ---- over the ceiling: one shorten repair ---------------------------------------------------
PAGES: dict[VR_Key, str] = {("ed.pdf", 1): "Neck pain after the collision. Denies loss of consciousness.",
         ("ed.pdf", 2): "BP 142/88. Pulse 76. Allergies: penicillin."}  # fmt: skip


def _entry(*paras: str) -> VC.Entry:
    return VC.Entry([f"{DATE}\n{HEAD} | History", *paras], "merged.md", "v001")


def test_an_entry_over_its_ceiling_asks_one_shorten_repair_and_drops_a_repeat():
    long = [
        "Patient reports neck pain after the collision. Denies loss of consciousness. (FILE: ed.pdf, p. 1)",
        "BP 142/88 and pulse 76. Allergies: penicillin. (FILE: ed.pdf, p. 2)",
        "Allergies: penicillin. BP 142/88. (FILE: ed.pdf, p. 2)",
    ]
    e = _entry(*long)
    v = VC.VisitPages("v001", "2025-03-04", HEAD, dict(PAGES), words=10)
    asked: list[dict] = []

    def ask(user: str, validate: Any, key: str) -> Any:
        asked.append(json.loads(user))
        return validate({"replace": [], "add": [], "drop": ["P3"]}, 0)

    r = VC.run_visit(e, v, {}, ask, "v001")
    assert len(asked) == 1 and asked[0]["shorten"]["to_words"] == 10
    assert "never a finding" in asked[0]["shorten"]["rule"]
    assert r.dropped == 1 and len(e.paras()) == 2
    assert r.long, "still over after the repair: kept and counted"
    assert not VC.held(r, VC.DEFAULT_HOLD, 0)


def test_a_shortening_that_loses_a_number_or_negation_is_refused():
    e = _entry(
        "Patient reports neck pain after the collision. Denies loss of consciousness. (FILE: ed.pdf, p. 1)",
        "BP 142/88 and pulse 76. Allergies: penicillin. (FILE: ed.pdf, p. 2)",
    )
    v = VC.VisitPages("v001", "2025-03-04", HEAD, dict(PAGES), words=5)
    reply = {"replace": [{"id": "P2", "t": "BP 142/88.", "pages": ["F:ed.pdf-p2"]},
                         {"id": "P1", "t": "Neck pain after the collision.", "pages": ["F:ed.pdf-p1"]}],
             "add": [], "drop": ["P1"]}  # fmt: skip

    def ask(user: str, validate: Any, key: str) -> Any:
        return validate(reply, 0)

    r = VC.run_visit(e, v, {}, ask, "v001")
    assert "pulse 76" in e.text and "Denies loss of consciousness" in e.text
    assert r.rejected == 3 and r.dropped == 0


def test_an_entry_within_its_ceiling_asks_nothing():
    e = _entry(
        "Neck pain after the collision. Denies loss of consciousness. (FILE: ed.pdf, p. 1)",
        "BP 142/88 and pulse 76. Allergies: penicillin. (FILE: ed.pdf, p. 2)",
    )
    v = VC.VisitPages("v001", "2025-03-04", HEAD, dict(PAGES), words=W.FLOOR)

    def ask(*_: Any) -> Any:
        raise AssertionError("no repair for an entry within its ceiling")

    assert not VC.run_visit(e, v, {}, ask, "v001").long


def test_the_defaults_are_a_guard_sized_above_the_findings():
    """60 a kept page, floor 500, caps own 2600, discharge 3200, study 1200,
    session 600; the repair fires only over 1.5 times the ceiling."""
    from jobs.medchron.visits import signals as S

    assert (W.PER_PAGE, W.FLOOR, W.OVER) == (60, 500, 1.5)
    assert W.CAPS == {S.PRIMARY_KIND: 2600, S.DISCHARGE_KIND: 3200, S.SECONDARY_KIND: 1200, S.SESSION_KIND: 600}
    assert not W.over(750, 500) and W.over(751, 500)


def test_a_shortening_that_loses_a_drug_or_a_finding_word_is_refused():
    e = _entry(
        "Neck pain and tenderness after the collision; given ibuprofen. (FILE: ed.pdf, p. 1)",
        "BP 142/88 and pulse 76. Allergies: penicillin. (FILE: ed.pdf, p. 2)",
    )
    pages = {("ed.pdf", 1): "Neck pain and tenderness after the collision. Given ibuprofen.",
             ("ed.pdf", 2): "BP 142/88. Pulse 76. Allergies: penicillin."}  # fmt: skip
    v = VC.VisitPages("v001", "2025-03-04", HEAD, pages, words=5)
    reply = {"replace": [{"id": "P1", "t": "Neck pain after the collision.", "pages": ["F:ed.pdf-p1"]},
                         {"id": "P2", "t": "BP 142/88 and pulse 76.", "pages": ["F:ed.pdf-p2"]}],
             "add": [], "drop": []}  # fmt: skip

    def ask(user: str, validate: Any, key: str) -> Any:
        return validate(reply, 0)

    r = VC.run_visit(e, v, {}, ask, "v001")
    assert "ibuprofen" in e.text and "tenderness" in e.text and "penicillin" in e.text
    assert r.rejected == 2


def test_terms_names_drugs_and_finding_words_but_not_admin_words():
    got = VC.terms("Given ibuprofen for neck tenderness; insurance card copied. (FILE: ed.pdf, p. 1)")
    assert "ibuprofen" in got and any(t.startswith("tender") for t in got)
    assert "insurance" not in got and "card" not in got
