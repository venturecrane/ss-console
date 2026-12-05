"""A redo end to end through the real driver (2026-12-02, ``jobs/medchron/redo_seed.py``).

A delivered job's directory also holds what its merge and later stages wrote:
its filed body, its exhibit merges, its audit release, and SMD's hand
corrections. An earlier seeding carried the stale files into the redo, which
then shipped the old body (without its Prior Medical History) and the old
exhibit merges in its Limitations; a later one dropped SMD's corrections. This
test delivers a job, plants exactly those files in it, seeds a redo from it,
and runs the redo: the filed body is the redo's own, written visit first from
``visit_cut`` on (plan chron-visit-first), every visit placed by
relation.json, and it pays again only for what it wrote anew (no window, no
scanned-page label, no pre-incident triage or summary).
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs.medchron import dag, redo, redo_live, redo_seed
from jobs.medchron.visits import layout as LY
from jobs.stages import visit_check
from test_decisions_driver import REAL_MAP, _driver, _NoNetwork, _Stream, _text_msg
from jobs_testkit import seed_folders

OLD = "01M8TBR8000000000000000000"
TOKEN = f"{OLD}-0001"

#: The map's answer with a pre-incident visit added, so the job has a Prior
#: Medical History to summarize.
MAP = REAL_MAP.replace(
    "## ENTRIES\n",
    "## ENTRIES\n12/01/2025\nExample Clinic | Patient Complaints & Limitations\n\n"
    "The patient reports neck stiffness before the collision. (FILE: f1.pdf, p. 2)\n\n",
    1,
).replace("## INDEX\n", "## INDEX\n2025-12-01 | Example Clinic | M54.2 | f1.pdf\n", 1)
#: The redo writes visit first (plan chron-visit-first): the seeded page text
#: is given a date of service per visit, so ``visit_cut`` cuts two visits, the
#: pre-incident one and the one after the collision.
VISIT_PAGES = (
    "[p.1]\nExample Clinic\nOffice Visit\nDate of Service: 12/01/2025\n"
    "The patient reports neck stiffness before the collision.\n"
    "[p.2]\nExample Clinic\nOffice Visit\nDate of Service: 01/20/2026\n"
    "The patient reports neck pain after the collision rated 6 of 10.\n"
)
VISIT_HEAD = re.compile(r"^\[visit (v\d+) \| date of service (\d{2}/\d{2}/\d{4}) \| (.+?) \|")
FILE_HDR = re.compile(r"(?m)^(=== FILE: (.+?) \(fileId [^)]*\) ===)$")


def _visit_answer(text: str) -> str | None:
    """The writer's answer to a visit packet (one entry, citing the visit's
    first page, in the page's own words), or None for any other request."""
    m, heads = VISIT_HEAD.match(text), FILE_HDR.findall(text)
    if m is None or not heads:
        return None
    date, fac = m.group(2), m.group(3)
    said = (
        "neck stiffness before the collision"
        if date.endswith("2025")
        else "neck pain after the collision rated 6 of 10"
    )
    page = re.search(r"\[p\.(\d+)\]", text[text.index(heads[0][0]) :])
    cite = f"(FILE: {heads[0][1]}, p. {page.group(1) if page else 1})"
    y, mo, d = date[6:], date[:2], date[3:5]
    seen = "\n".join(f"{h} entries: 1" for h, _ in heads)
    return (
        f"## ENTRIES\n{date}\n{fac} | Patient Complaints & Limitations\n\nThe patient reports {said}. {cite}\n\n"
        f"## INDEX\n{y}-{mo}-{d} | {fac} | M54.2 | {heads[0][1]}\n\n## BILLING-DATES\nnone in this chunk\n\n"
        f"## CONFLICTS / REFERENCED-BUT-ABSENT\nnone observed\n\n## FILES-SEEN\n{seen}\n"
    )


def _said(date: str) -> str:
    return (
        "neck stiffness before the collision"
        if date.endswith("2025")
        else "neck pain after the collision rated 6 of 10"
    )


def _extract_answer(text: str) -> str:
    """The fact-list writer's extract (``compose_facts``, the default): the visit's one fact as a row."""
    m, heads = VISIT_HEAD.match(text), FILE_HDR.findall(text)
    assert m is not None and heads, "an extract request that is not a visit packet"
    page = re.search(r"\[p\.(\d+)\]", text[text.index(heads[0][0]) :])
    row = {"cat": "complaint", "fact": f"the patient reports {_said(m.group(2))}", "neg": False, "file": heads[0][1],
           "p": int(page.group(1)) if page else 1}  # fmt: skip
    return json.dumps({"rows": [row], "codes": ["M54.2"], "billing": [], "conflicts": [], "left_out": []})


def _write_answer(text: str) -> str:
    """The fact-list writer's write: each row in a paragraph of its own."""
    rows = json.loads(text)["rows"]
    return json.dumps({"paragraphs": [{"heading": "All Other Information",
                                       "text": f"{r['fact'][:1].upper()}{r['fact'][1:]}.", "rows": [r["id"]]}
                                      for r in rows]})  # fmt: skip


STALE_MERGE = [
    {
        "kept": 1,
        "kept_title": "Old Clinic",
        "dropped_old": 2,
        "files_kept": ["old-kept-copy.pdf"],
        "files_dropped": ["old-stale-duplicate.pdf"],
        "pages": 3,
    }
]


class _Client(_NoNetwork):
    """The driver's scripted client, with a pre-incident visit: the filter
    calls it material and the summary repeats its entries (so it cites only
    what they cite). Counts every paid call by kind."""

    def _kind(self, kw: dict[str, Any]) -> str:
        sysm = self._system(kw)
        if "triaging PRE-INCIDENT" in sysm:
            return "filter"
        if "Prior Medical History section" in sysm:
            return "summarize"
        if "ENTRY READ:" in sysm:
            return "entry_read"
        if "INDEPENDENT PRE-DELIVERY REVIEW" in sysm:
            return "review"
        if "classify single pages" in sysm:
            return "classify"
        if kw.get("tool_choice"):
            return "verify"
        if sysm.startswith("You label pages"):
            return "label"
        if sysm.startswith("You read one part of the record of ONE medical visit"):
            return "visit"
        if sysm.startswith("You check one part of the record of ONE medical visit"):
            return "visit_gap"
        if sysm.startswith("You write ONE entry"):
            return "visit_write"
        return "other"

    def _facts(self, kind: str, kw: dict[str, Any]) -> Any:
        content = kw["messages"][0]["content"]
        text = content if isinstance(content, str) else "".join(b.get("text", "") for b in content)
        self.calls.append(kw)
        if kind == "visit_gap":
            return _text_msg(json.dumps({"rows": []}))
        return _text_msg(_extract_answer(text) if kind == "visit" else _write_answer(text))

    def __init__(self) -> None:
        super().__init__()
        self.kinds: list[str] = []

    def create(self, **kw: Any) -> Any:
        self.kinds.append(self._kind(kw))
        if self.kinds[-1] in ("visit", "visit_gap", "visit_write"):
            return self._facts(self.kinds[-1], kw)
        if self.kinds[-1] == "summarize":
            self.calls.append(kw)
            return _text_msg(kw["messages"][0]["content"])
        return super().create(**kw)

    def stream(self, **kw: Any) -> Any:
        self.kinds.append(self._kind(kw))
        kind = self.kinds[-1]
        if kind in ("visit", "visit_gap", "visit_write"):
            return _Stream(self._facts(kind, kw))
        if kind == "filter":
            self.calls.append(kw)
            return _Stream(_text_msg("1 | MATERIAL | prior neck care, same region as the claim"))
        if kind == "summarize":
            self.calls.append(kw)
            return _Stream(_text_msg(kw["messages"][0]["content"]))
        if kind in ("entry_read", "review"):
            return super().stream(**kw)
        self.calls.append(kw)
        content = kw["messages"][0]["content"]
        text = content if isinstance(content, str) else "".join(b.get("text", "") for b in content)
        visit = _visit_answer(text)
        if visit is not None:
            self.kinds[-1] = "visit"
            return _Stream(_text_msg(visit))
        return _Stream(_text_msg(MAP))


def _set_job(job_dir: Path, **fields: Any) -> None:
    body = yaml.safe_load((job_dir / "job.yaml").read_text())
    body.update(fields)
    (job_dir / "job.yaml").write_text(yaml.safe_dump(body, sort_keys=False))


def test_a_seeded_redo_files_its_own_visits_and_pays_only_for_what_it_wrote_anew(
    tmp_path: Path,
    job_dir: Path,
    firm_config_path: Path,
    pricing_path: Path,
    data_root: Path,
    fake_pipeline: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_folders(data_root, ["MEDICAL"])
    first = _Client()
    o = _driver(job_dir, firm_config_path, pricing_path, client=first).run()[0]
    assert o.outcome == "delivered", o
    assert first.kinds.count("filter") == 1 and first.kinds.count("entry_read") >= 1, first.kinds
    sd = data_root / "example-matter"
    run = sd / "runs" / "alpha"
    delivered = (run / "final-chronology.md").read_text()
    assert "Prior Medical History" in delivered and "neck stiffness before the collision" in delivered

    # What the delivered job's merge and later stages left behind, made stale.
    (run / "entries_scoped_final.md").write_text("01/20/2026\nOLD BODY\nThe old filed body. (Exhibit 1 - p. 2)")
    (run / "entries_final.md").write_text("01/20/2026\nOLD BODY\nThe old filed body. (Exhibit 1 - p. 2)")
    (run / "exhibit_merges.json").write_text(json.dumps(STALE_MERGE))
    (sd / "drops.json").write_text(json.dumps({}))  # recorded nothing: a decision present would refuse the redo
    (run / "tripwire-release.json").write_text(json.dumps({"released": ["everything"]}))

    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(sd, staged, ["alpha"])
    shutil.move(str(sd), str(data_root / "old-delivered"))  # the redo reads only its staging
    sd.mkdir()
    assert redo_seed.seed(staged, sd, ["alpha"], [x.name for x in dag.stages_from(redo_seed.FROM_STAGE)])
    for stale in ("entries_scoped_final.md", "entries_final.md", "exhibit_merges.json", "tripwire-release.json"):
        assert not (run / stale).exists(), stale
    assert not (sd / "drops.json").exists()  # a decision file is never copied into a redo

    _set_job(job_dir, redo_of=OLD, redo_newer="none", redo_pages_before=3)
    (sd / "text" / "f1.txt").write_text(VISIT_PAGES)

    monkeypatch.setattr(redo, "record", lambda rd, dst, firm_form=None, convert=None: 2)
    # The lane's live answer just before filing: no newer chronology (``redo_live``).
    monkeypatch.setattr(redo_live, "ask", lambda _jd: "none")
    # visit_check is proven against real pages in its own tests; this scripted
    # writer's text is not the sample's pages, so its check passes here.
    monkeypatch.setattr(visit_check, "check", lambda *_a, **_k: visit_check.Result())
    again = _Client()
    d = _driver(job_dir, firm_config_path, pricing_path, client=again)
    o = d.run()[0]
    assert o.outcome == "delivered", o

    body = (run / "final-chronology.md").read_text()
    # The redo's own body, written visit first, and visit_cut's own record of it.
    assert "OLD BODY" not in body
    rec = json.loads((run / redo.VISITS_FILE).read_text())
    assert rec["form"] == "visit_first" and rec["counts"]["visits"] > 0 and isinstance(rec.get("check"), dict)
    assert (run / "entries_final.md").is_file()
    assert "neck pain after the collision" in body
    # The visit before the collision, which the old body lacked once copied.
    # relation.json placed it by code (this job names no injuries, so no visit
    # is history): no Prior Medical History block, no triage, and it is an
    # itemized entry (``medchron/visits/layout``).
    rel = json.loads((run / "relation.json").read_text())
    assert {v["relation"] for v in rel["visits"]} == {"treatment"}, rel["counts"]
    treat, hist = LY.split_body(body.split("## Medical Chronology\n", 1)[1].split("## Exhibit List", 1)[0])
    assert "Prior Medical History" not in body and LY.HEAD_LINE not in body and not hist
    assert "neck stiffness before the collision" in treat
    # Limitations name only the redo's own exhibit merges (here: none).
    assert "old-stale-duplicate.pdf" not in body and "old-kept-copy.pdf" not in body
    merges = run / "exhibit_merges.json"
    assert not merges.exists() or json.loads(merges.read_text()) == []
    # What the redo pays again is only what it wrote anew: one extract and one
    # write request per visit (the fact-list writer, ``compose_facts``) and an
    # entry read for each new entry (plan chron-visit-first),
    # and visit_cut's page labels, which the delivered windows job never asked
    # for. No pre-incident verdict and no summary: relation.json placed every
    # visit. No 12-page window is written, and no scanned-page label is paid again.
    # Three writes: the after-collision row runs 12 words against a 10-word ceiling, so it is asked once to be shorter.
    assert again.kinds.count("visit") == 2 and again.kinds.count("visit_write") == 3, again.kinds
    assert again.kinds.count("visit_gap") == 2, "one gap pass a chunk; each visit here is one chunk"
    assert "other" not in again.kinds and "classify" not in again.kinds
    assert again.kinds.count("label") >= 1 and "label" not in first.kinds, again.kinds
    assert "filter" not in again.kinds and "summarize" not in again.kinds, again.kinds
    assert again.kinds.count("entry_read") == 2, again.kinds
