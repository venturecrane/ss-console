"""A two-section chronology rendered end to end at $0, on the fictional
sample matter (plan chron-visit-first, the layout piece).

The front half of the sample build runs as production does; the unit is put
in the visit-first form and the real stages run from ``visit_cut`` to
``render``, with the scripted stand-in writer of ``test_visit_first_path``.
The matter's earliest visit is forced to HISTORY (the sample's injuries
otherwise make every visit treatment), and one residual page is forced into
the listing, so both sections exist.

What it proves: the HISTORY visit is never sent to the writer; its code-written
entry is printed once, under "## Other Medical History" after every treatment
entry, its citations numbered like the others; the timeline and the Diagnostic
Highlights read treatment only while the provider table keeps everyone; the
listed page and every billing page are in no window and in no section of the
document, and Limitations states their counts in one sentence; the rendered
document has the two tables; and an update into it is refused by name.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

import pytest
import yaml

from jobs.medchron import dag_visits
from jobs.medchron.sample import pipeline, spec
from jobs.medchron.update import body as B, docx_md
from jobs.medchron.visits import layout as LY, listing as LS, packets as K, page_kinds as PGK, relation as RL
from jobs.stages import (assemble, build_doc, compose, exhibits, group, merge, render, repair, scope, summarize,
                         visit_check, visit_cut)  # fmt: skip
from test_visit_first_path import MATTER, SPECS, StandInWriter

ENTRY_HEAD = re.compile(r"(?m)^\d{2}/\d{2}/\d{4}\s*$")


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    plan = spec.load(SPECS / f"{MATTER}.yaml")
    root = tmp_path_factory.mktemp("two-sections")
    b = pipeline.Build(plan, root)
    blobs = pipeline.write_records(plan, root / "records", b.log.append)
    (root / "job").mkdir(parents=True)
    (root / "job" / "job.yaml").write_text(yaml.safe_dump(pipeline._job_yaml(plan, root), sort_keys=False))
    (root / "job" / "firm.yaml").write_text(yaml.safe_dump(pipeline.firm_config(plan), sort_keys=False))
    pipeline._lay_out(b, blobs)
    sr = pipeline._stage_run(b)
    pipeline._seed_front(b, sr)
    d = b.slug_dir / "runs" / b.unit
    d.mkdir(parents=True, exist_ok=True)
    (d / "form.json").write_text(json.dumps({"visits": "visit_first"}), encoding="utf-8")
    writer = StandInWriter(plan.encounters[0].paras[0].heading)
    sr = replace(pipeline._stage_run(b), client_factory=lambda: writer)
    forced: dict[str, Any] = {}
    decide, listing = RL.decide, LS.listing

    def forced_decide(c: Any, claim: Any) -> dict[str, RL.Decision]:
        out = decide(c, claim)
        first = min(c.visits.values(), key=lambda v: (v.date, v.vid))
        out[first.vid] = replace(out[first.vid], relation=RL.HISTORY, rule="forced by the test")
        forced["vid"], forced["date"] = first.vid, first.date
        return out

    def forced_listing(c: Any, cfg: Any) -> list[LS.Listed]:
        """The sample's own listing, and one no-care page forced into it (its first residual page not listed)."""
        rows = listing(c, cfg)
        taken = LS.listed_pages(rows)
        fc, page = next((f, p) for f in c.files for p, _, _ in f.residual
                        if (str(f.file["id"]), p) not in taken and f.residual_pages.get(p) != "billing")  # fmt: skip
        rows.append(LS.Listed(PGK.OTHER, str(fc.file["id"]), fc.name, [page]))
        forced["listed"] = (fc.name, page)
        forced["runs"] = len(rows)
        return rows

    checked: list[str] = []

    def spy_check(e: Any, v: Any, alias: Any, cover: bool = True) -> visit_check.Result:
        """The stand-in's paragraphs are not graded here (``test_visit_check`` grades the checks):
        every entry visit_check checks is recorded, and passes."""
        checked.append(e.text)
        return visit_check.Result()

    mp = pytest.MonkeyPatch()
    mp.setattr(visit_check, "check", spy_check)
    mp.setattr(RL, "decide", forced_decide)
    mp.setattr(LS, "listing", forced_listing)
    mp.setattr(K, "PACKET_SHARE", 0.02)
    rcs: dict[str, int] = {}
    try:
        for name, fn in (("visit_cut", visit_cut.run), ("map", compose.run), ("repair_truncated", repair.run),
                         ("assemble", assemble.run), ("merge", merge.run), ("visit_check", dag_visits.visit_check),
                         ("group", group.run), ("filter", scope.run), ("exhibits", exhibits.run)):  # fmt: skip
            rcs[name] = fn(sr)
            assert rcs[name] == 0, (name, "\n".join(b.log[-30:]))
        # condense, answered: the stand-in's entries are already short.
        (d / "entries_condensed.md").write_text((d / "entries_final.md").read_text(encoding="utf-8"), encoding="utf-8")
        for name, fn in (("summarize", summarize.run),):
            rcs[name] = fn(sr)
        pipeline.icd.vendor(b.plan, b.root / "install")
        for name, fn in (("build_doc", build_doc.run), ("render", render.run)):
            rcs[name] = fn(sr)
            assert rcs[name] == 0, (name, "\n".join(b.log[-30:]))
    finally:
        mp.undo()
    md = (d / "final-chronology.md").read_text(encoding="utf-8")
    docx = next(b.out_dir.glob("*.docx"))
    return {"d": d, "b": b, "writer": writer, "rcs": rcs, "forced": forced, "md": md, "docx": docx,
            "checked": checked}  # fmt: skip


def _body(md: str) -> str:
    return md.split("## Medical Chronology\n", 1)[1].split("## Exhibit List", 1)[0]


def test_the_history_visit_is_not_sent_and_its_code_entry_is_written(ran):
    rel = json.loads((ran["d"] / RL.NAME).read_text(encoding="utf-8"))
    rec = json.loads((ran["d"] / "visits.json").read_text(encoding="utf-8"))
    vid = ran["forced"]["vid"]
    assert vid not in {p.get("vid") for p in rec["packets"]}, "a HISTORY visit is never sent to the writer"
    (row,) = [r for r in rel["visits"] if r["vid"] == vid]
    assert row["relation"] == RL.HISTORY and row["entry"].splitlines()[0] == "/".join(
        row["date"].split("-")[1:] + row["date"].split("-")[:1]
    )
    assert rel["listed"] and all(set(r) == {"kind", "file_id", "file", "pages"} for r in rel["listed"])
    assert ran["rcs"]["summarize"] == 0 and not (ran["d"] / "preincident_triage.txt").exists()


def test_visit_check_checks_every_treatment_entry_and_never_the_code_entry(ran):
    f = ran["forced"]
    y, mo, dd = f["date"].split("-")
    assert ran["checked"], "visit_check checked the writer's entries"
    assert not any(t.startswith(f"{mo}/{dd}/{y}") and "Pages of this visit:" in t for t in ran["checked"])


def test_treatment_entries_come_first_then_the_heading_note_and_the_history_entry(ran):
    body = _body(ran["md"])
    treat, hist = LY.split_body(body)
    assert body.count(LY.HEAD_LINE) == 1 and LY.NOTE in body
    assert not re.search(r"(?m)^(?:## )?Prior Medical History\s*$", body), "no Prior Medical History block"
    f = ran["forced"]
    y, mo, dd = f["date"].split("-")
    hist_heads = ENTRY_HEAD.findall(hist)
    assert [h.strip() for h in hist_heads] == [f"{mo}/{dd}/{y}"], hist_heads
    assert "Pages of this visit: (Exhibit " in hist and "(FILE:" not in hist, "its citations are numbered"
    treat_dates = [h.strip() for h in ENTRY_HEAD.findall(treat)]
    assert treat_dates and f"{mo}/{dd}/{y}" not in treat_dates
    iso = [f"{t[6:]}-{t[:2]}-{t[3:5]}" for t in treat_dates]
    assert iso == sorted(iso), "treatment entries by date"


def test_admin_and_billing_pages_are_in_no_window_and_limitations_count_them(ran):
    md = ran["md"]
    rel = json.loads((ran["d"] / RL.NAME).read_text(encoding="utf-8"))
    rec = json.loads((ran["d"] / "visits.json").read_text(encoding="utf-8"))
    name, page = ran["forced"]["listed"]
    fid = next(r["file_id"] for r in rel["listed"] if r["file"] == name and page in r["pages"])
    gone = {(f, p) for f, p in rel["left_out"]["pages"]}
    billing = {(r["file_id"], int(p)) for r in rec["residual"] for p, w in r["whole_pages"].items() if w == "billing"}
    assert (fid, page) in gone and billing <= gone and rel["left_out"]["billing"] == len(billing)
    sent = {(f, p) for k in rec["packets"] for f, p in k["pages"]}
    assert not gone & sent, "no window carries an administrative or billing page"
    assert "Other Pages" not in md and name not in md.split("## Exhibit List", 1)[1].split("## Records Reviewed", 1)[0]
    lim = md.split("## Records Reviewed and Limitations", 1)[1]
    lo = rel["left_out"]
    assert "Other Medical History holds 1 visit, each listed with its pages." in lim
    assert (
        f"{lo['admin']} administrative page{'' if lo['admin'] == 1 else 's'} (consents, authorizations, court and "
        f"insurer papers, blank pages) and {lo['billing']} billing page{'' if lo['billing'] == 1 else 's'} in the "
        "records are not summarised." in lim
    ), lim


def test_the_provider_table_keeps_everyone_and_the_highlights_read_treatment_only(ran):
    md = ran["md"]
    hist_prov = LY.split_body(_body(md))[1].strip().splitlines()[1].split("|")[0].strip()
    table = md.split("## Treatment Timeline", 1)[1].split("## ", 1)[0]
    assert hist_prov in table
    ents = [e for e in build_doc.parse_entries(_body(md))]
    assert sum(e["history"] for e in ents) == 1


def test_the_rendered_document_has_two_tables_and_no_list_of_other_pages(ran):
    tables = docx_md.section_tables(ran["docx"], docx_md.SUMMARY)
    assert len(tables) == 2 and len(tables[1]) == 1
    assert not any("Other Pages" in t for _s, _st, _b, t in docx_md.structure(ran["docx"]))
    with pytest.raises(B.TwoSections):
        docx_md.docx_to_md(ran["docx"], set())
