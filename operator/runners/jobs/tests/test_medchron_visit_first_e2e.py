"""A visit-first redo with the fact-list writer, from ``visit_cut`` to the hold before filing, at $0.

WHY (2026-12-05). The held redo of a real chronology stopped three times after
the writer: a residual entry's repair carried every page of the file and was
too large to send (``visit_check``), a care-guard visit the prose writer found
nothing in was held as "a visit with no entry" (``compose_visits``), and the
entry read refused the document because it had an Other Medical History
section (``entry_audit``). ``test_medchron_redo_e2e`` missed all three: it
names no injury a region table knows (so every visit is treatment and the
document has one section), it replaces ``visit_check.check`` (so no repair
request is ever built), and every visit in it has a fact.

This job has all of them, and nothing from ``visit_cut`` on is replaced: two
undated therapy pages outside every visit (a residual window, whose entry
carries a score no page holds, so the check asks for a repair), a
pre-incident routine physical (Other Medical History), a treatment visit, a
fax cover dated like a visit with no medical fact on it, and a visit whose
extract finds no row but whose page carries care (the prose writer, which
finds nothing). It is seeded from a delivered job as a redo held before
filing and must stop at ``redo_held_for_smd``. Every name, date and value is
invented.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from jobs.medchron import dag, redo, redo_hold, redo_live, redo_seed
from jobs.medchron.visits import layout as LY
from jobs.stages import entry_audit_io as EAIO
from jobs_testkit import seed_folders
from test_decisions_driver import _driver, _Stream, _text_msg
from test_medchron_redo_e2e import FILE_HDR, OLD, TOKEN, VISIT_HEAD, _Client, _set_job

#: One file: two undated therapy pages outside every visit (a residual window), then a page per visit.
PAGES = (
    "[p.1]\nExample Therapy Group\nTherapy flowsheet\n"
    "Cervical range of motion exercises were completed with mild stiffness.\n"
    "[p.2]\nExample Therapy Group\nTherapy flowsheet\n"
    "Cervical stretching was repeated and tolerated well.\n"
    "[p.3]\nSample Family Practice\nOffice Visit\nDate of Service: 06/10/2024\n"
    "Chief Complaint: Routine physical.\nThe patient is well and has no complaints today.\n"
    "[p.4]\nExample Clinic\nOffice Visit\nDate of Service: 01/20/2026\n"
    "Chief Complaint: neck pain after the collision rated 6 of 10.\n"
    "[p.5]\nExample Clinic\nFax Cover Sheet\nDate of Service: 02/03/2026\n"
    "Cc:\nRecords department\nPages to follow: 4\n"
    "[p.6]\nExample Clinic\nOffice Visit\nDate of Service: 02/17/2026\n"
    "Assessment: cervical strain, improving with therapy.\n"
)
#: What the extract finds per visit date: the fax cover and the care-guard visit find nothing.
FACTS = {"01/20/2026": "the patient reports neck pain after the collision rated 6 of 10"}


def _text(kw: dict[str, Any]) -> str:
    content = kw["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


def _extract(text: str) -> str:
    m, heads = VISIT_HEAD.match(text), FILE_HDR.findall(text)
    assert m is not None and heads, "an extract request that is not a visit packet"
    fact = FACTS.get(m.group(2))
    page = re.search(r"\[p\.(\d+)\]", text[text.index(heads[0][0]) :])
    rows = [{"cat": "complaint", "fact": fact, "neg": False, "file": heads[0][1],
             "p": int(page.group(1)) if page else 1}] if fact else []  # fmt: skip
    return json.dumps({"rows": rows, "codes": [], "billing": [], "conflicts": [], "left_out": []})


def _write(text: str) -> str:
    rows = json.loads(text)["rows"]
    return json.dumps({"paragraphs": [{"heading": "All Other Information",
                                       "text": f"{r['fact'][:1].upper()}{r['fact'][1:]}.", "rows": [r["id"]]}
                                      for r in rows]})  # fmt: skip


EMPTY_PROSE = (
    "## ENTRIES\n\n## INDEX\n\n## BILLING-DATES\nnone in this chunk\n\n"
    "## CONFLICTS / REFERENCED-BUT-ABSENT\nnone observed\n\n## FILES-SEEN\n{seen}\n"
)
#: The residual window's answer: one entry citing the window's first page, with a score no page
#: holds, so the check asks for a repair (which must carry only the page the entry cites).
RESIDUAL = (
    "## ENTRIES\n01/22/2026\nExample Therapy Group | All Other Information\n\n"
    "Cervical range of motion exercises were completed with mild stiffness rated 8 of 10. (FILE: f1.pdf, p. 1)\n\n"
    "## INDEX\n\n## BILLING-DATES\nnone in this chunk\n\n## CONFLICTS / REFERENCED-BUT-ABSENT\nnone observed\n\n"
    "## FILES-SEEN\n=== FILE: f1.pdf (fileId f1) === entries: 1\n"
)


class _Job(_Client):
    """The redo end-to-end client, answering this job's visits; every request text is kept by kind."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: list[tuple[str, str]] = []

    def _facts(self, kind: str, kw: dict[str, Any]) -> Any:
        text = _text(kw)
        self.calls.append(kw)
        self.texts.append((kind, text))
        if kind == "visit_gap":
            return _text_msg(json.dumps({"rows": []}))
        return _text_msg(_extract(text) if kind == "visit" else _write(text))

    def _mine(self, kind: str, text: str) -> str | None:
        if kind != "other":
            return None
        if VISIT_HEAD.match(text):  # the prose writer, on the care-guard visit: nothing
            seen = "\n".join(f"{h} entries: 0" for h, _ in FILE_HDR.findall(text))
            return "prose", EMPTY_PROSE.format(seen=seen)
        if text.lstrip().startswith("{") and '"problems"' in text:  # a check's repair: nothing to change
            return "repair", json.dumps({"replace": [], "add": [], "drop": []})
        if "=== FILE:" in text:  # the residual window
            return "window", RESIDUAL
        return None

    def stream(self, **kw: Any) -> Any:
        text = _text(kw)
        got = self._mine(self._kind(kw), text)
        if got is None:
            self.texts.append((self._kind(kw), text))
            return super().stream(**kw)
        self.kinds.append(got[0])
        self.calls.append(kw)
        self.texts.append((got[0], text))
        return _Stream(_text_msg(got[1]))

    def create(self, **kw: Any) -> Any:
        text = _text(kw)
        got = self._mine(self._kind(kw), text)
        if got is None:
            return super().create(**kw)
        self.kinds.append(got[0])
        self.calls.append(kw)
        self.texts.append((got[0], text))
        return _text_msg(got[1])


def test_a_visit_first_fact_list_redo_runs_from_visit_cut_to_the_hold_before_filing(
    tmp_path: Path,
    job_dir: Path,
    firm_config_path: Path,
    pricing_path: Path,
    data_root: Path,
    fake_pipeline: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_folders(data_root, ["MEDICAL"])
    o = _driver(job_dir, firm_config_path, pricing_path, client=_Client()).run()[0]
    assert o.outcome == "delivered", o
    sd = data_root / "example-matter"
    run = sd / "runs" / "alpha"
    (sd / "drops.json").write_text(json.dumps({}))
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(sd, staged, ["alpha"])
    shutil.move(str(sd), str(data_root / "old-delivered"))
    sd.mkdir()
    assert redo_seed.seed(staged, sd, ["alpha"], [x.name for x in dag.stages_from(redo_seed.FROM_STAGE)])
    _set_job(job_dir, redo_of=OLD, redo_newer="none", redo_pages_before=3, redo_hold_before_file=True,
             injuries="neck pain")  # fmt: skip
    (sd / "text" / "f1.txt").write_text(PAGES)
    monkeypatch.setattr(redo, "record", lambda rd, dst, firm_form=None, convert=None: 2)
    monkeypatch.setattr(redo_live, "ask", lambda _jd: "none")

    again = _Job()
    o = _driver(job_dir, firm_config_path, pricing_path, client=again).run()[0]
    assert o.outcome == "held" and redo_hold.CODE in str(o.reason), (o, again.kinds)

    rec = json.loads((run / redo.VISITS_FILE).read_text())
    assert rec["form"] == "visit_first" and rec["counts"]["residual_windows"] >= 1, rec["counts"]
    rel = json.loads((run / "relation.json").read_text())
    assert {v["relation"] for v in rel["visits"]} == {"treatment", "history"}, rel["counts"]
    body = (run / "final-chronology.md").read_text()
    treat, hist = LY.split_body(body.split("## Medical Chronology\n", 1)[1].split("## Exhibit List", 1)[0])
    assert "06/10/2024" in hist and "06/10/2024" not in treat, "the routine physical is Other Medical History"
    assert "neck pain after the collision" in treat

    # 1. The residual entry's repair was sent, carrying only the page it cites.
    repairs = [json.loads(t) for k, t in again.texts if k == "repair"]
    assert repairs, again.kinds
    assert all(len(r["pages"]) == 1 and "range of motion" in r["pages"][0]["text"] for r in repairs), repairs
    assert rec["check"]["repair_too_large"] == 0, rec["check"]
    # 2. The fax cover and the care-guard visit are left out and counted, never held for "no entry".
    assert again.kinds.count("prose") == 1, again.kinds
    assert "02/03/2026" not in treat and "02/17/2026" not in treat, treat
    assert rec["check"]["visits_without_entry"] == 0, rec["check"]
    # 3. The entry read audited the treatment entries and skipped the history entry by rule.
    audit = json.loads((run / EAIO.RECORD).read_text())
    assert audit["history_entries_skipped"] == 1 and "skipped by rule" in audit["history_rule"], audit
    assert again.kinds.count("entry_read") >= 1, again.kinds
    assert not any("06/10/2024" in t for k, t in again.texts if k == "entry_read")
