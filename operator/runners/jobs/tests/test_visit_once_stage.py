"""The `visit_once` stage (``stages/visit_once``) over a scripted calls module:
one test per named risk in docs/plans/chron-visit-once/plan.md, and the
`each_writeup` form leaving merged.md byte-equal to the union at $0. No test
makes a paid call. Every name, date, page and value here is invented."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import yaml

from jobs.medchron import form as FORM
from jobs.stages import merge_falsify as mf, visit_once as vo, visit_once_calls as VC
from test_compose_stages import _sr, firm_headings  # noqa: F401 - firm_headings is a fixture

FIRST = "Patient Complaints & Limitations"
REDO_OF = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
REAL_MONEY = vo.money
WRITERS = ("First", "Second", "Third", "Fourth")
FILLER = (
    "and the clinic narrative restates the account of the encounter at length with routine wording about "
    "the course of care, the intake, the waiting room and the general course of the appointment"
)


@dataclass
class Fact:  # the calls module's shape (``visit_once_calls.Fact``)
    id: str
    text: str
    pages: list
    label: str
    date: str


class Pricing:
    def price_row(self, row: dict) -> float:
        return float(row.get("usd") or 0.0)


@dataclass
class V:
    """One invented visit: its date, exhibit, pages and the value each page states."""

    day: int
    ex: int = 1
    pages: tuple[int, ...] = tuple(range(1, 11))
    label: str = ""
    fragments: int = 3
    extra: tuple[tuple[int, str], ...] = ()  # (page, a whole paragraph's prose) added to the union

    @property
    def mdy(self) -> str:
        return f"01/{self.day:02d}/2026"

    def value(self, pg: int) -> int:
        return 20 + self.day * 3 + pg

    def entry(self) -> str:
        head = self.mdy + (f" ({self.label})" if self.label else "")
        out = [head, f"Example Clinic | {FIRST}", ""]
        for pg in self.pages:
            for k in range(self.fragments):
                out += [
                    f"{WRITERS[k]} writeup: neck pain rated {self.value(pg)} {FILLER}. (Exhibit {self.ex} - p. {pg})",
                    "",
                ]
        for pg, prose in self.extra:
            out += [f"{prose} (Exhibit {self.ex} - p. {pg})", ""]
        return "\n".join(out).rstrip() + "\n"


def _seed(sr, visits: list[V]) -> Path:
    d = sr.slug_dir / "runs" / sr.unit.unit
    d.mkdir(parents=True, exist_ok=True)
    union = "\n\n".join(v.entry().rstrip() for v in visits)
    (d / "merged_union.md").write_text(union, encoding="utf-8")
    (d / "merged.md").write_text(union, encoding="utf-8")
    cl = "".join(
        f"##### CLUSTER 2026-01-{v.day:02d} | exampleclinic ({v.fragments} fragments)\n"
        + "\n---FRAGMENT-BREAK---\n".join("fragment" for _ in range(v.fragments))
        + "\n\n"
        for v in visits
    )
    (d / "clusters.md").write_text(cl, encoding="utf-8")
    return d


class Calls:
    """A scripted ``visit_once_calls``: facts from each page's value, merges
    that keep each fact, an empty reader. Override per test."""

    def __init__(self, visits: list[V], *, no_text: set[tuple[int, int]] = frozenset()):
        self.texts = {(v.ex, pg): f"Neck pain {v.value(pg)} on {v.mdy}." for v in visits for pg in v.pages}
        for v in visits:
            for pg, prose in v.extra:
                self.texts[(v.ex, pg)] = self.texts.get((v.ex, pg), "") + " " + prose
        for k in no_text:
            self.texts.pop(k, None)
        self.by_page = {(v.ex, pg): v for v in visits for pg in v.pages}
        self.asked: list[str] = []
        self.piece_pages: dict[str, list[str]] = {}
        self.repairs: list[str] = []
        self.reader_replies: list[list[str] | None] = []
        self.spent = 0.0

    def page_texts(self, sr, cited):
        return {p: self.texts[p] for p in cited if p in self.texts}

    def fact_for(self, pid: str, n: int, page: str) -> list[Fact]:
        ex, pg = (int(x) for x in page[1:].split("p"))
        v = self.by_page.get((ex, pg))
        if v is None:
            return []
        return [Fact(f"{pid}.f{n}", f"Neck pain rated {v.value(pg)}", [page], "history", v.mdy)]

    per_piece = 0.01

    def facts(self, sr, pieces):
        for pid, pages in pieces:  # one model call per piece, the stage's guard before each
            if sr.before_request is not None:
                sr.before_request(vo.STAGE)
            self.asked.append(pid)
            self.piece_pages[pid] = [page for page, _ in pages]
            self.spent += self.per_piece
        return {
            pid: [f for n, (page, _) in enumerate(pages) for f in self.fact_for(pid, n, page)] for pid, pages in pieces
        }

    def merge_label(self, sr, label, facts):
        return [(f.text, [f.id]) for f in facts]

    def repair(self, sr, heading, sentences, missing):
        self.repairs.append(heading)
        return []

    def reader(self, sr, delivered, final_text):
        return self.reader_replies.pop(0) if self.reader_replies else []

    def usd_spent(self, sr, pricing=None):
        return self.spent


@pytest.fixture
def stage(job_dir, firm_headings, data_root, monkeypatch):
    log: list[str] = []
    cfg = yaml.safe_load(firm_headings.read_text())
    cfg.setdefault("chronology", {})["visits"] = "once"
    firm_headings.write_text(yaml.safe_dump(cfg))
    sr = _sr(job_dir, firm_headings, data_root, log=log)
    monkeypatch.setattr(vo, "money", lambda _sr: (100.0, 0.0, Pricing()))
    return sr, log


def _use(monkeypatch, calls) -> None:
    monkeypatch.setattr(vo, "_calls", lambda: calls)


def _record(d: Path) -> dict:
    return json.loads((d / "visit_once.json").read_text())


def _entries(d: Path) -> list[str]:
    return [e["body"] for e in mf.parse_entries((d / "merged.md").read_text())]


def test_each_writeup_form_leaves_merged_byte_equal_to_the_union_at_no_cost(stage, monkeypatch):  # risk 11
    sr, _ = stage
    d = _seed(sr, [V(5)])
    (d / "merged.md").write_text("stale")
    monkeypatch.setattr(FORM, "visits_form", lambda _sr: "each_writeup")
    monkeypatch.setattr(vo, "_calls", lambda: pytest.fail("each_writeup touches no paid call"))
    assert vo.run(sr) == 0
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()
    assert _record(d)["dollars"] == 0.0


def test_an_eligible_visit_is_composed_once_shorter_and_with_every_page(stage, monkeypatch):
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    calls = Calls([v])
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    (out,) = _entries(d)
    assert out.splitlines()[0] == v.mdy and out.splitlines()[1].startswith("Example Clinic | ")
    assert len(out.split()) < 0.5 * len(v.entry().split())
    for pg in v.pages:
        assert f"rated {v.value(pg)}" in out
    rec = _record(d)
    assert rec["composed"] == 1 and rec["fell_back"] == 0 and rec["words_after"] < rec["words_before"]
    assert calls.asked == ["x1-0"], "ten pages, one piece"


def test_a_fact_dated_the_next_day_on_a_shared_page_is_not_used(stage, monkeypatch):  # risk 1
    sr, _ = stage
    v = V(30)
    d = _seed(sr, [v])
    calls = Calls([v])
    calls.texts[(1, 10)] += " Next day 01/31/2026: pain 77."
    real = calls.fact_for

    def fact_for(pid, n, page):
        got = real(pid, n, page)
        if page == "E1p10":
            got.append(Fact(f"{pid}.f99", "Pain rated 77", [page], "history", "01/31/2026"))
        return got

    calls.fact_for = fact_for
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    assert "77" not in _entries(d)[0]
    assert _record(d)["composed"] == 1


def test_two_timed_doses_are_never_merged_into_one_sentence(stage, monkeypatch):  # risk 2
    sr, _ = stage
    v = V(7, pages=tuple(range(11, 21)))
    d = _seed(sr, [v])
    calls = Calls([v])
    calls.texts[(1, 12)] += " Morphine 4 mg IV at 0810."
    calls.texts[(1, 14)] += " Morphine 4 mg IV at 0940."
    real = calls.fact_for

    def fact_for(pid, n, page):
        got = real(pid, n, page)
        dose = {"E1p12": "0810", "E1p14": "0940"}.get(page)
        if dose:
            got.append(Fact(f"{pid}.m{n}", f"Morphine 4 mg IV at {dose}", [page], "medications", v.mdy))
        return got

    calls.fact_for = fact_for

    def ask(sr, kind, key, system, user, validate):  # the model joins both doses; the calls module refuses
        rows = json.loads(user.split("\n\n", 1)[1])
        if not user.startswith("LABEL: medications"):
            return validate([{"t": r["t"], "from": [r["id"]]} for r in rows], 1)
        return validate([{"t": "Morphine 4 mg IV at 0810 and 0940.", "from": [r["id"] for r in rows]}], 1)

    monkeypatch.setattr(VC, "_ask", ask)
    monkeypatch.setattr(VC, "_system", lambda name, sr: name)
    calls.merge_label = VC.merge_label
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    out = _entries(d)[0]
    assert "0810 and 0940" not in out
    assert "Morphine 4 mg IV at 0810" in out and "Morphine 4 mg IV at 0940" in out
    assert _record(d)["composed"] == 1


def test_a_number_on_no_cited_page_drops_the_sentence_and_its_paragraph_returns(stage, monkeypatch):  # risk 3
    sr, _ = stage
    v = V(9, pages=tuple(range(1, 31)))
    d = _seed(sr, [v])
    calls = Calls([v])
    calls.texts[(1, 3)] = f"Neck pain {v.value(3)} recorded at 1430."
    real = calls.fact_for

    def fact_for(pid, n, page):
        got = real(pid, n, page)
        if page == "E1p3":  # 1430 written as 2:30 PM is the same time; the value itself is misread
            got = [Fact(got[0].id, f"Neck pain rated {v.value(3) + 500} at 2:30 PM", [page], "history", v.mdy)]
        return got

    calls.fact_for = fact_for
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    rec = _record(d)
    assert rec["invented_dropped"] == 1 and rec["net_paragraphs"] == 3 and rec["composed"] == 1
    out = _entries(d)[0]
    assert f"rated {v.value(3) + 500}" not in out
    assert f"First writeup: neck pain rated {v.value(3)}" in out, "the delivered paragraph came back whole"


def test_the_largest_visit_falling_back_holds_the_stage_after_three(stage, monkeypatch):  # risk 4
    sr, _ = stage
    vs = [V(3, pages=tuple(range(1, 21))), V(4), V(6)]
    d = _seed(sr, vs)
    calls = Calls(vs)
    real = calls.fact_for

    def fact_for(pid, n, page):  # the largest visit's facts lose every value
        return [Fact(f.id, "Neck pain noted", f.pages, f.label, f.date) if f.date == vs[0].mdy else f
                for f in real(pid, n, page)]  # fmt: skip

    calls.fact_for = fact_for
    _use(monkeypatch, calls)
    assert vo.run(sr) == vo.EXIT_HELD
    rec = _record(d)
    assert rec["fell_back"] >= 1 and "held" in rec
    assert "put-back paragraphs over 40% of the entry" in rec["fell_back_by_reason"]
    assert calls.repairs, "repair was asked per heading before the net"
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()


def test_the_budget_runs_out_at_visit_141_of_180(stage, monkeypatch):  # risk 5
    sr, _ = stage
    vs = [V(k % 28 + 1, ex=k + 1) for k in range(180)]
    _seed(sr, vs)
    _use(monkeypatch, Calls(vs))
    per = 10 * vo.RATE
    monkeypatch.setattr(vo, "money", lambda _sr: (141 * per + per / 2, 0.0, Pricing()))
    p = vo.plan(sr)
    assert (p["eligible"], p["selected"], p["not_selected"]) == (180, 141, 39)
    assert p["not_selected_words"] > 0 and p["projected_compose_usd"] == round(141 * per, 2)


def test_not_selected_visits_pass_through_and_are_counted(stage, monkeypatch):  # risk 5
    sr, _ = stage
    vs = [V(k + 1, ex=k + 1) for k in range(5)]
    d = _seed(sr, vs)
    _use(monkeypatch, Calls(vs))
    monkeypatch.setattr(vo, "money", lambda _sr: (3 * 10 * vo.RATE + 0.1, 0.0, Pricing()))
    assert vo.run(sr) == 0
    rec = _record(d)
    assert rec["composed"] == 3 and rec["not_selected"] == 2
    union = mf.parse_entries((d / "merged_union.md").read_text())
    out = _entries(d)
    assert sum(a == b["body"] for a, b in zip(out, union)) == 2


def test_a_redo_whose_prior_edits_exceed_eight_percent_does_not_start(stage, monkeypatch):  # risk 6
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    (d / "entries.md").write_text("SINGLES")
    sr.job = replace(sr.job, redo_of=REDO_OF)
    prior = sr.slug_dir.parent / vo.PRIOR_DIR / "runs" / sr.unit.unit
    prior.mkdir(parents=True)
    (prior / "entry_read.json").write_text(json.dumps({"applied": 900}))
    monkeypatch.setattr(vo, "_sentences", lambda text: 9000 if text == "SINGLES" else 0)
    calls = Calls([v])
    calls.facts = lambda *a: pytest.fail("a refused redo spends nothing")
    _use(monkeypatch, calls)
    assert vo.run(sr) == vo.EXIT_REFUSED
    assert "refused" in _record(d)
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()
    (prior / "entry_read.json").write_text(json.dumps({"applied": 700}))
    calls.facts = Calls([v]).facts
    assert vo.run(sr) == 0, "under 8% the redo starts"


def test_a_visit_citing_a_page_with_no_text_is_left_as_written(stage, monkeypatch):  # risk 7
    sr, _ = stage
    a, b = V(5), V(6, ex=9)
    d = _seed(sr, [a, b])
    _use(monkeypatch, Calls([a, b], no_text={(9, 4)}))
    assert vo.run(sr) == 0
    union = mf.parse_entries((d / "merged_union.md").read_text())
    out = _entries(d)
    assert out[1] == union[1]["body"] and out[0] != union[0]["body"]
    rec = _record(d)
    assert rec["ineligible"] == 1 and rec["fell_back"] == 0


def test_a_billing_date_entry_stays_exactly_as_merged(stage, monkeypatch):  # risk 8
    sr, _ = stage
    v = V(5, label="billing date")
    d = _seed(sr, [v])
    _use(monkeypatch, Calls([v]))
    assert vo.run(sr) == 0
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()
    assert _record(d)["ineligible"] == 1


def test_a_job_paused_after_group_across_the_release_keeps_the_old_form(stage, monkeypatch):  # risk 9
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    (d / "state.json").write_text(json.dumps({"stages": {"group": {"status": "done"}}}))
    monkeypatch.setattr(vo, "_calls", lambda: pytest.fail("the old form spends nothing"))
    assert vo.run(sr) == 0
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()
    assert json.loads((d / "form.json").read_text())["visits"] == "each_writeup"


def test_a_paragraph_the_reader_flags_returns_whole(stage, monkeypatch):  # risk 10
    sr, _ = stage
    vitals = "Vitals recorded by RN Alvarez at the start of the encounter."
    v = V(5, extra=((2, vitals),))
    d = _seed(sr, [v])
    calls = Calls([v])
    pid = f"P{len(v.pages) * v.fragments + 1}"
    calls.reader_replies = [[pid], []]
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    out = _entries(d)[0]
    assert f"{vitals} (Exhibit 1 - p. 2)" in out
    rec = _record(d)
    assert rec["composed"] == 1 and rec["reader_paragraphs"] == 1


def test_a_piece_whose_facts_never_validated_falls_back_its_visit(stage, monkeypatch):
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    calls = Calls([v])
    calls.facts = lambda sr, pieces: {}
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()
    assert _record(d)["fell_back"] == 1


def test_the_union_is_made_from_merged_md_when_merge_predates_it(stage, monkeypatch):
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    (d / "merged_union.md").unlink()
    monkeypatch.setattr(FORM, "visits_form", lambda _sr: "each_writeup")
    assert vo.run(sr) == 0
    assert (d / "merged_union.md").read_text() == (d / "merged.md").read_text()


def test_the_dry_run_names_the_selection_and_its_price(stage, monkeypatch):
    sr, _ = stage
    vs = [V(5), V(6, ex=2)]
    _seed(sr, vs)
    _use(monkeypatch, NS(page_texts=Calls(vs).page_texts))
    lines = vo.rehearse(sr)
    assert any("selected: 2" in ln for ln in lines) and any("page_citations: 20" in ln for ln in lines)


def test_the_stage_falsifier_restores_a_visit_that_lost_a_citation():
    a, b = V(5), V(6, ex=2)
    union = "\n\n".join(v.entry().rstrip() for v in (a, b))
    visits = [vo.Visit(i, s, e, union[s:e].strip(), 3) for i, (s, e) in enumerate(vo.spans(union))]
    short = a.entry().split("\n\n")[0] + "\n\nNeck pain rated 36. (Exhibit 1 - p. 1)\n"
    results = {0: vo.Result("composed", text=short, words_before=500, words_after=9)}
    assert vo._assemble(union, visits, results) == union
    assert results[0].status == "fell_back" and results[0].reason.startswith("stage falsifier")


# ---- the 2026-12-03 review's findings ----------------------------------------------------
def test_an_undated_fact_on_a_page_another_dated_entry_cites_is_not_used(stage, monkeypatch):  # finding 3
    sr, _ = stage
    a, b = V(30, pages=tuple(range(1, 14))), V(31, pages=tuple(range(13, 23)))
    d = _seed(sr, [a, b])
    calls = Calls([a, b])
    calls.texts[(1, 13)] += " Next day: pain 88."
    real = calls.fact_for

    def fact_for(pid, n, page):
        got = real(pid, n, page)
        if page == "E1p13":
            got.append(Fact(f"{pid}.u{n}", "Pain rated 88", [page], "history", ""))
        return got

    calls.fact_for = fact_for
    _use(monkeypatch, calls)
    assert vo.run(sr) == 0
    out = _entries(d)
    assert "rated 88" not in out[0] and "rated 88" not in out[1]


def test_pieces_are_cut_from_every_eligible_visit_so_a_resume_never_moves_them(stage, monkeypatch):  # finding 6
    sr, _ = stage
    a, b = V(5, pages=tuple(range(1, 11))), V(6, pages=tuple(range(11, 21)), fragments=2)
    _seed(sr, [a, b])
    calls = Calls([a, b])
    _use(monkeypatch, calls)
    monkeypatch.setattr(vo, "money", lambda _sr: (10 * vo.RATE + 0.05, 0.0, Pricing()))
    assert vo.run(sr) == 0
    assert calls.asked == ["x1-0"]
    assert calls.piece_pages["x1-0"] == [f"E1p{k}" for k in range(1, 13)], "the cut holds the unselected visit's pages"


def test_a_resume_prices_against_the_spend_at_the_first_start(stage, monkeypatch):  # finding 6
    sr, _ = stage
    vs = [V(k + 1, ex=k + 1) for k in range(3)]
    d = _seed(sr, vs)
    _use(monkeypatch, Calls(vs))
    price = 10 * vo.RATE
    started = {"in_progress": True, "start_spent_usd": 0.0, "start_stage_usd": 0.0}
    (d / "visit_once.json").write_text(json.dumps(started))
    # the job's spend now counts the interrupted attempt's own; the budget does not shrink by it twice
    monkeypatch.setattr(vo, "money", lambda _sr: (3 * price + 0.1, 2 * price, Pricing()))
    assert vo.run(sr) == 0
    rec = _record(d)
    assert rec["composed"] == 3 and rec["not_selected"] == 0 and "in_progress" not in rec
    # FALSIFIER: a fresh start prices against the spend now
    assert vo.run(sr) == 0
    assert _record(d)["composed"] == 1


def test_a_call_the_budget_cannot_fit_stops_the_stage_and_the_visit_keeps_its_union_entry(stage, monkeypatch):  # 8
    sr, _ = stage
    big, small = V(5, pages=tuple(range(1, 31))), V(6, ex=2, fragments=2)
    d = _seed(sr, [big, small])
    calls = Calls([big, small])
    calls.per_piece = 1.0
    _use(monkeypatch, calls)
    monkeypatch.setattr(vo, "money", lambda _sr: (40 * vo.RATE + 0.05, 0.0, Pricing()))
    assert vo.run(sr) == 0
    assert calls.asked == ["x1-0", "x1-1"], "the third piece's call did not fit; the next visit never started"
    rec = _record(d)
    # The stopped visit is not a fall-back: it and the next are not_selected (2026-12-03).
    assert rec["fell_back"] == 0 and rec["composed"] == 0 and rec["not_selected"] == 2
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()


def test_the_cap_is_what_the_month_leaves_and_the_reserve_counts_later_stages(stage, monkeypatch):  # finding 8
    sr, _ = stage
    from jobs import paid

    monkeypatch.setattr(paid, "load_pricing", lambda: Pricing())
    monkeypatch.setattr(paid, "budget", lambda *a: NS(refresh=lambda: 1.5))
    monkeypatch.setattr(vo, "money", REAL_MONEY)
    sr.job = replace(sr.job, month_cents_used=int(round((sr.cfg.monthly_budget_usd - 4.0) * 100)))
    cap, spent, _ = vo.money(sr)
    assert cap == pytest.approx(4.0) and spent == 1.5
    asked: list[str] = []
    sr.later_usd = lambda after: (asked.append(after), 7.25)[1]
    assert vo.reserve(sr, Pricing()) == 7.25 and asked == [vo.STAGE]


def test_a_redo_without_its_prior_copy_does_not_start_and_a_non_redo_never_reads_one(stage, monkeypatch):  # 7
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    calls = Calls([v])
    calls.facts = lambda *a: pytest.fail("a refused redo spends nothing")
    _use(monkeypatch, calls)
    sr.job = replace(sr.job, redo_of=REDO_OF)
    assert vo.run(sr) == vo.EXIT_REFUSED
    assert "side copy" in _record(d)["refused"]
    # a job that is not a redo never reads redo-prior, whatever it holds
    sr.job = replace(sr.job, redo_of=None)
    prior = sr.slug_dir.parent / vo.PRIOR_DIR / "runs" / sr.unit.unit
    prior.mkdir(parents=True)
    (prior / "entry_read.json").write_text(json.dumps({"applied": 10**6}))
    (prior / "usage-ledger.jsonl").write_text(json.dumps({"stage": "audit", "usd": 99.0}) + "\n")
    assert vo.prior_dir(sr) is None and vo.reserve(sr, Pricing()) == 0.0
    calls.facts = Calls([v]).facts
    assert vo.run(sr) == 0 and _record(d)["composed"] == 1


def test_a_composed_visit_that_would_open_another_entry_falls_back_alone():  # finding 9
    a, b = V(5), V(6, ex=2)
    union = "\n\n".join(v.entry().rstrip() for v in (a, b))
    visits = [vo.Visit(i, s, e, union[s:e].strip(), 3) for i, (s, e) in enumerate(vo.spans(union))]
    second = union[visits[1].start : visits[1].end].strip()
    split = second.replace("\n\nSecond writeup", "\n\n01/07/2026\n\nSecond writeup", 1)
    short_a = a.entry().replace("Second writeup", "Writeup")
    results = {
        0: vo.Result("composed", text=short_a.strip(), words_before=500, words_after=400),
        1: vo.Result("composed", text=split, words_before=500, words_after=400),
    }
    out = vo._assemble(union, visits, results)
    assert results[0].status == "composed" and results[1].status == "fell_back"
    assert results[1].reason == "stage falsifier: entry count"
    assert len(vo.spans(out)) == 2 and out.endswith(second)


def test_a_held_unit_released_by_smd_copies_the_union_at_no_cost(stage, monkeypatch):  # finding 13
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    FORM.visits_form(sr)  # recorded `once` at the first start
    assert vo.main(["release", "--slug-dir", str(sr.slug_dir), "--unit", sr.unit.unit, "--why", "held twice"]) == 0
    rec = json.loads((d / "form.json").read_text())
    assert rec["visits"] == "each_writeup" and "held twice" in rec["visits_why"]
    (d / "merged.md").write_text("stale")
    monkeypatch.setattr(vo, "_calls", lambda: pytest.fail("a released unit spends nothing"))
    assert vo.unpaid(sr) and vo.run(sr) == 0
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()


def test_every_file_visit_once_writes_is_on_the_exhibit_merges_lists(stage, monkeypatch):  # finding 11
    """The exhibit merge rewrites the files it lists and declares the rest; a
    file visit_once leaves carrying an exhibit number must be one or the other."""
    from jobs.stages import visit_once_calls
    from test_exhibit_merge import NUMBER, _listed

    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    _use(monkeypatch, Calls([v]))
    assert vo.run(sr) == 0
    answers = d / visit_once_calls.DIR
    answers.mkdir(exist_ok=True)
    (answers / "repair-0.json").write_text(json.dumps({"text": "(Exhibit 1 - p. 2)"}))
    found = [
        "runs/alpha/" + p.relative_to(d).as_posix()
        for p in sorted(d.rglob("*"))
        if p.is_file() and NUMBER.search(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert "runs/alpha/merged_union.md" in found and "runs/alpha/visit_once/repair-0.json" in found
    assert [r for r in found if not _listed(r)] == []


def test_a_redo_reserves_only_stages_after_this_one_whatever_name_the_ledger_uses(stage):
    # The map writes ledger rows as "compose" and billing_extract as "billing":
    # both ran before visit_once and a redo reuses them, so neither is reserved.
    sr, _ = stage
    sr.job = replace(sr.job, redo_of=REDO_OF)
    prior = sr.slug_dir.parent / vo.PRIOR_DIR / "runs" / sr.unit.unit
    prior.mkdir(parents=True)
    rows = [("compose", 40.0), ("billing", 4.0), ("merge", 3.0), ("audit", 50.0), ("review", 6.0)]
    (prior / "usage-ledger.jsonl").write_text("".join(json.dumps({"stage": s, "usd": u}) + "\n" for s, u in rows))
    assert vo.reserve(sr, Pricing()) == 56.0
