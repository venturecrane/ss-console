"""The request planner's work_order kind, dry, on the real runner (planner design v2, PR 1). Made-up matter.

The agent program is played by a fake command that writes block.json with the span the test sets for each
read. Code admits the block (block.admit), the shared rules plan the order (records_contract.order), and the
rehearsal scores it against an answer key and measures how alike each set type is across defendants. Each
rule's row names its FALSIFIER.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.work_order import block, job
from workrunner.core import declaration
from workrunner_adapters import order_rehearsal, rehearse_job

KIND = Path(__file__).resolve().parents[1] / "kinds" / "work_order"
CONTRACT = Path(__file__).resolve().parents[3] / "connectors" / "_contract" / "records_contract"

SPAN = (
    "v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT, a public entity; "
    "and DOES 1 through 50, inclusive, Defendants."
)
PAGE = (
    "ZETA EXAMPLE LAW\n123 Example Way\nAttorneys for Plaintiff\n\n"
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nCOUNTY OF EXAMPLE\n\n"
    "OMEGA EXAMPLE, an individual,\n          Plaintiff,\n"
    "v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC;\nGAMMA EXAMPLE DISTRICT, a public entity; "
    "and DOES 1 through 50,\ninclusive, Defendants.\n\nCase No. 24-0001\nCOMPLAINT FOR DAMAGES\n"
)
THREE = ["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", "GAMMA EXAMPLE DISTRICT"]
ASK = "Hi, please prepare special interrogatories to each defendant still in the action. Thanks"


@pytest.fixture(autouse=True, scope="module")
def _the_contract_is_this_checkouts() -> None:
    """A step's child imports records_contract from site-packages (workrunner/core/executor.py CHILD_ENV): a
    stale copy is named here instead of failing as a wrong order."""
    import records_contract

    installed = Path(records_contract.__file__).resolve().parent
    stale = sorted(p.name for p in CONTRACT.glob("*.py") if not (installed / p.name).is_file()
                   or (installed / p.name).read_bytes() != p.read_bytes())  # fmt: skip
    if stale:
        pytest.fail(f"records_contract in this python ({installed}) is not this checkout's ({', '.join(stale)} differ)")


# -- the block, admitted by code ----------------------------------------------------------------------------


def test_a_span_both_reads_return_on_page_one_is_admitted_and_cut_from_the_role_word():
    got = block.admit(SPAN, " ".join(SPAN.split()), PAGE, PAGE)
    assert isinstance(got, block.Block)
    assert got.block.startswith("ALPHA EXAMPLE CORP") and got.block.endswith("inclusive") and got.role == "Defendants"


@pytest.mark.parametrize(
    "a, b, page, code",
    [
        (SPAN, SPAN.replace("BETA", "BETTA"), PAGE, block.READS_DIFFER),  # FALSIFIER: admit one read alone
        (SPAN.replace("BETA", "BETTA"), SPAN.replace("BETA", "BETTA"), PAGE, block.NOT_ON_PAGE),  # not as printed
        (SPAN[3:], SPAN[3:], PAGE, block.NO_V_MARK),
        (SPAN[: -len(" Defendants.")], SPAN[: -len(" Defendants.")], PAGE, block.NO_ROLE_WORD),
        (None, SPAN, PAGE, block.NO_SPAN),
        (SPAN, SPAN, PAGE.replace("SUPERIOR COURT", "").replace("COUNTY OF", "").replace("COMPLAINT", "")
         .replace("Case No.", "").replace("Plaintiff", ""), block.NO_CAPTION),
    ],
)  # fmt: skip
def test_a_span_code_cannot_confirm_is_refused_with_its_code(a, b, page, code):
    assert block.admit(a, b, block.caption_column(page), page) == code


def test_a_span_running_past_the_first_role_word_is_refused():
    """FALSIFIER: admit a span with a role word inside and a cross-defendant joins the defendants."""
    page = PAGE.replace("Defendants.", "Defendants.\nAND RELATED CROSS-ACTION, Cross-Defendants.")
    span = SPAN + " AND RELATED CROSS-ACTION, Cross-Defendants."
    assert block.admit(span, span, page, page) == block.INSIDE


@pytest.mark.parametrize(
    "name, kind",
    [
        ("Complaint for Damages.pdf", "complaint"),
        ("First Amended Complaint.pdf", "complaint"),
        ("Cross-Complaint of Beta.pdf", "cross_complaint"),
        ("Request for Dismissal - Gamma.pdf", "dismissal"),
        ("Answer to Complaint - Alpha.pdf", "answer"),
        ("Summons on Complaint.pdf", None),
        ("Police Report.pdf", None),
    ],
)
def test_the_pleadings_are_listed_by_name(name, kind):
    assert block.pleading_kind(name) == kind


def test_the_operative_complaint_is_the_highest_amendment_and_never_a_guess_between_two():
    first = {"id": "1", "name": "Complaint.pdf"}
    fac = {"id": "2", "name": "First Amended Complaint.pdf"}
    sac = {"id": "3", "name": "SAC filed.pdf"}
    assert block.operative([first, fac, sac]) == sac
    assert block.operative([first, {"id": "4", "name": "Complaint copy.pdf"}]) is None
    assert block.operative([]) is None


# -- the kind on the real runner ---------------------------------------------------------------------------

FAKE = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
inputs = Path(re.search(r"Your inputs folder: (.+)", task).group(1).strip())
state = Path(sys.argv[1])
n = len(list(state.glob("read-*")))
(state / f"read-{n}").write_text((inputs / "page1.txt").read_text())
plan = json.loads(os.environ["FAKE_SPANS"])
said = plan[min(n, len(plan) - 1)]
if said == "COPY":  # a careful read: the span exactly as the page it was given prints it
    m = re.search(r"\\bv\\..*?Defendants?\\.", (inputs / "page1.txt").read_text(), re.S)
    said = " ".join(m.group(0).split()) if m else None
if said != "NOFILE":
    (out / "block.json").write_text(json.dumps({"span": said}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0}))
"""

SETS = {
    "srog-alpha.txt": ("special_interrogatories", "ALPHA EXAMPLE CORP"),
    "srog-beta.txt": ("special_interrogatories", "BETA EXAMPLE LLC"),
    "srog-gamma.txt": ("special_interrogatories", "GAMMA EXAMPLE DISTRICT"),
    "rfa-alpha.txt": ("requests_for_admission", "ALPHA EXAMPLE CORP"),
    "rfa-beta.txt": ("requests_for_admission", "BETA EXAMPLE LLC"),
}


def _set(party: str, kind: str, extra: str = "") -> str:
    body = " ".join(f"Request {i}: state each fact about the incident on the example road." for i in range(1, 30))
    return (
        f"PROPOUNDING PARTY: Plaintiff\nRESPONDING PARTY: {party}\n{kind.upper()}, SET ONE, TO {party}\n{body}\n{extra}"
    )


def _key(tmp: Path, *, beta_extra: str = "") -> Path:
    keyed = tmp / "key"
    keyed.mkdir()
    for name, (kind, party) in SETS.items():
        (keyed / name).write_text(_set(party, kind, beta_extra if name == "rfa-beta.txt" else ""))
    key = {"parties": THREE, "sets": [{"path": n, "type": k, "party": p} for n, (k, p) in SETS.items()]}
    (keyed / "key.json").write_text(json.dumps(key))
    return keyed / "key.json"


def _run(tmp: Path, spans: list[Any], *, ask: str = ASK, records: list[dict[str, Any]] | None = None,
         page: str | None = PAGE, key: Path | None = None, more: dict[str, str] | None = None) -> dict[str, Any]:  # fmt: skip
    src = tmp / "src"
    (src / "Pleadings").mkdir(parents=True)
    if page is not None:
        (src / "Pleadings" / "Complaint for Damages.txt").write_text(page)
    for rel, text in (more or {}).items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    (src / "Pleadings" / "Answer of Alpha.txt").write_text("ANSWER")
    (src / "Investigation").mkdir()
    (src / "Investigation" / "Police Report.txt").write_text("report")
    (tmp / "fake.py").write_text(FAKE)
    (tmp / "ask.txt").write_text(ask)
    (tmp / "fake-state").mkdir()
    argv = ["--kind", "work_order", "--src", str(src), "--ask-file", str(tmp / "ask.txt"), "--matter", "24-0001",
            "--out", str(tmp / "out"), "--state", str(tmp / "state"),
            "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp / 'fake-state'}", "--timeout-s", "60"]  # fmt: skip
    if records is not None:
        (tmp / "parties.json").write_text(json.dumps({"parties": records}))
        argv += ["--parties", str(tmp / "parties.json")]
    if key is not None:
        argv += ["--key", str(key)]
    os.environ["FAKE_SPANS"] = json.dumps(spans)
    try:
        return order_rehearsal.run(rehearse_job.build_parser().parse_args(argv), rehearse_job.PACK_KINDS)
    finally:
        del os.environ["FAKE_SPANS"]


def test_each_defendant_still_in_the_action_is_one_line_each_scored_against_the_hand_finished_sets(tmp_path):
    line = _run(tmp_path, [SPAN, SPAN], key=_key(tmp_path))
    assert line["ending"] == {"state": "finished", "help": None}
    assert line["order"]["ending"] == "planned" and line["order"]["lines"] == 3 and line["order"]["parties"] == 3
    assert line["order"]["reads"] == {"spans_agree": True, "admitted": True, "refused": None, "complaint": True,
                                      "pleadings": 2}  # fmt: skip
    assert line["score"] == {"key_parties": 3, "order_parties": 3, "matched": 3, "missing_positions": [], "extra": 0,
                             "met": True}  # fmt: skip
    assert line["alike"]["special_interrogatories"] == {"sets": 3, "min": 1.0, "mean": 1.0, "near_identical": True}
    assert line["alike"]["requests_for_admission"]["near_identical"] is True
    # the reads saw page 1 only, the complaint's (never the answer or the report)
    reads = sorted((tmp_path / "fake-state").glob("read-*"))
    assert len(reads) == 2 and all(r.read_text() == block.caption_column(PAGE) for r in reads)


def test_a_set_type_that_differs_across_defendants_is_not_near_identical(tmp_path):
    """FALSIFIER: score the sets unmasked, or never compare them, and the measure says nothing."""
    extra = " ".join(f"Admit that clause {i} of the example contract binds you." for i in range(40))
    line = _run(tmp_path, [SPAN, SPAN], key=_key(tmp_path, beta_extra=extra))
    assert line["alike"]["requests_for_admission"]["near_identical"] is False
    assert line["alike"]["special_interrogatories"]["near_identical"] is True


def test_two_reads_that_differ_admit_no_block_and_a_many_party_scope_is_held(tmp_path):
    """FALSIFIER: take the first read alone and a mis-copied block becomes the parties."""
    line = _run(tmp_path, [SPAN, SPAN.replace("BETA EXAMPLE LLC; ", "")], key=_key(tmp_path))
    assert line["ending"] == {"state": "waiting_help", "help": "scope_without_parties"}
    assert line["order"]["ending"] == "scope_without_parties" and line["order"]["reads"]["refused"] == "reads_differ"
    assert line["score"]["met"] is False and line["score"]["order_parties"] == 0


def test_no_complaint_reads_nothing_and_one_record_party_is_not_planned(tmp_path):
    line = _run(tmp_path, [SPAN], ask="Please prepare special interrogatories to the defendant.", page=None,
                records=[{"name": "Omega Example", "side": "client"}, {"name": "Alpha Example Corp", "side": "other"}])  # fmt: skip
    assert line["order"]["ending"] == "not_planned" and line["order"]["reads"]["complaint"] is False
    assert not list((tmp_path / "fake-state").glob("read-*")) and line["usage_micros"] == 0


def test_a_stated_count_holds_and_the_records_are_differences_never_a_change(tmp_path):
    records = [{"name": "Alpha Example Corp", "side": "other"}, {"name": "Beta Example LLC", "side": "other"},
               {"name": "Delta Example Inc", "side": "other"}]  # fmt: skip
    line = _run(tmp_path, [SPAN, SPAN], ask="SROGs to each defendant please.", records=records)
    assert line["order"]["ending"] == "planned" and line["order"]["lines"] == 3
    assert line["order"]["differences"] == ["party_not_in_records", "record_party_not_in_caption"]
    assert line["order"]["reply_lines"] == 3
    held = _run(tmp_path / "four", [SPAN, SPAN], ask="SROGs to all four defendants please.", records=records)
    assert held["ending"] == {"state": "waiting_help", "help": "stated_count_differs"}


def test_a_read_with_no_usable_file_runs_once_more_then_stops(tmp_path):
    line = _run(tmp_path, ["NOFILE", "NOFILE"])
    assert line["ending"] == {"state": "waiting_help", "help": "work_failed"} and line["order"] is None


def test_a_read_saying_the_page_has_no_span_admits_nothing(tmp_path):
    line = _run(tmp_path, [None, None], ask="Please prepare SROGs to each defendant.")
    assert line["order"]["ending"] == "scope_without_parties" and line["order"]["reads"]["refused"] == "no_span"


def test_a_span_must_be_text_or_null():
    assert job.span_of({"span": None}) is None and job.span_of({"span": "v. A, Defendant."}) == "v. A, Defendant."
    for bad in ({}, {"span": 3}, None, []):
        with pytest.raises(job.Unusable):
            job.span_of(bad)


def test_the_kind_declares_its_steps_cap_stops_and_no_effect():
    decl = declaration.load(KIND / "kind.toml")
    assert [s.id for s in decl.steps] == ["index", "block", "plan", "settle"]
    assert decl.effects == {} and all(not s.effects for s in decl.steps)
    raw = tomllib.loads((KIND / "kind.toml").read_text())
    from records_contract import order

    assert set(order.HELD) <= set(raw["stops"]) and job.WORK_FAILED in raw["stops"]
    block_step = next(s for s in raw["step"] if s["id"] == "block")
    assert block_step["timeout_s"] >= len([k for keys in job.BLOCK_RUNS for k in keys]) * job.RUN_TIMEOUT_S


# -- review, 2026-12-09 -------------------------------------------------------------------------------------

#: Page 1 as pdftotext -layout prints a pleading (chron_records.py page_texts): line numbers down the left,
#: the ")" column, the case number and title to its right. Invented names.
LAYOUT = """\
 1   ZETA EXAMPLE LAW
     123 Example Way
 2   Attorneys for Plaintiff
 3
 4                       SUPERIOR COURT OF THE STATE OF CALIFORNIA
 5                                  COUNTY OF EXAMPLE
 6
 7   OMEGA EXAMPLE, an individual,              )   Case No. 24-0001
                                                )
 8                  Plaintiff,                  )   COMPLAINT FOR DAMAGES
                                                )
 9         v.                                   )   1. Negligence
                                                )   2. Premises Liability
10   ALPHA EXAMPLE CORP, a corporation;         )
     BETA EXAMPLE LLC; GAMMA EXAMPLE            )
11   DISTRICT, a public entity; and DOES 1      )
     through 50, inclusive,                     )
12                                              )
                    Defendants.                 )
13                                              )
14        Plaintiff alleges as follows:
"""


def _planned_names(tmp: Path) -> list[str]:
    conn = sqlite3.connect(tmp / "state" / "state.db")
    try:
        (raw,) = conn.execute("SELECT result_json FROM step_results WHERE step = 'plan'").fetchone()
    finally:
        conn.close()
    return [p["name_as_printed"] for p in json.loads(raw)["parties"]]


def test_a_layout_page_is_cut_to_its_caption_column_before_any_name_is_cut(tmp_path):
    """Review: the span carried line numbers, ")" marks and the right column into the names ("9 ALPHA",
    "BETA 10 LLC"). FALSIFIER: show the reads page 1 whole and admit on it, and the names carry numbers."""
    column = block.caption_column(LAYOUT)
    assert "Case No" not in column and ")" not in column and "10   ALPHA" not in column
    line = _run(tmp_path, ["COPY", "COPY"], page=LAYOUT, ask="SROGs to each defendant.")
    assert line["order"]["ending"] == "planned" and line["order"]["parties"] == 3, line["order"]
    assert _planned_names(tmp_path) == THREE


PER_PARTY = PAGE.replace(
    "v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC;\nGAMMA EXAMPLE DISTRICT, a public entity; "
    "and DOES 1 through 50,\ninclusive, Defendants.",
    "v.\nALPHA EXAMPLE CORP, a corporation,\n        Defendant,\nBETA EXAMPLE LLC,\n        Defendant.",
)


def test_a_caption_printing_defendant_after_each_party_is_never_one_party():
    """Review: a span stopping at the first "Defendant" passed as the whole block. FALSIFIER: admit without
    looking past the role word and BETA is never served."""
    span = "v. ALPHA EXAMPLE CORP, a corporation, Defendant,"
    assert block.admit(span, span, block.caption_column(PER_PARTY), PER_PARTY) == block.PARTIES_FOLLOW


def test_a_short_block_ending_et_al_is_refused():
    page = PAGE.replace(
        "BETA EXAMPLE LLC;\nGAMMA EXAMPLE DISTRICT, a public entity; and DOES 1 through 50,\ninclusive", "et al."
    )
    span = "v. ALPHA EXAMPLE CORP, a corporation; et al., Defendants."
    assert block.admit(span, span, block.caption_column(page), page) == block.INSIDE


@pytest.mark.parametrize(
    "name, kind",
    [
        ("Application for Order re Complaint.pdf", None),
        ("Stipulation to File Amended Complaint.pdf", None),
        ("Order on Complaint.pdf", None),
        ("Declaration re Complaint.pdf", None),
        ("Exhibit A to Complaint.pdf", None),
        ("Proposed First Amended Complaint.pdf", None),
        ("Amendment to Complaint (Doe 1).pdf", "doe_amendment"),
    ],
)
def test_papers_about_the_complaint_are_not_the_complaint(name, kind):
    """FALSIFIER: drop an exclusion and a proposed or exhibit copy can be taken as the operative complaint."""
    assert block.pleading_kind(name) == kind


def test_amendments_past_the_fourth_rank_in_order():
    """FALSIFIER: rank only up to the fourth and the Fifth and Sixth tie, so no complaint is read."""
    names = [
        "Complaint.pdf",
        "Fourth Amended Complaint.pdf",
        "Fifth Amended Complaint.pdf",
        "6th Amended Complaint.pdf",
    ]
    assert [block.amendment(n) for n in names] == [0, 4, 5, 6]
    assert (
        block.operative([{"id": str(i), "name": n} for i, n in enumerate(names)])["name"] == "6th Amended Complaint.pdf"
    )


def test_only_the_matters_own_pleadings_folder_counts():
    """FALSIFIER: list every folder and an exemplar's complaint becomes this matter's caption."""
    rows = [{"id": "1", "name": "Complaint.pdf", "folder": "Pleadings"},
            {"id": "2", "name": "First Amended Complaint.pdf", "folder": "Pleadings/Exemplars"},
            {"id": "3", "name": "Second Amended Complaint.pdf", "folder": "Document Library"},
            {"id": "4", "name": "Third Amended Complaint.pdf", "folder": "Correspondence"}]  # fmt: skip
    assert [p["id"] for p in job.pleadings(rows)] == ["1"]


DOE = "AMENDMENT TO COMPLAINT\nUpon the filing of the complaint, the plaintiff, being ignorant of the true name of the defendant and having designated the defendant in the complaint by the fictitious name of: DOE 1 and having discovered the true name of the defendant to be: DELTA EXAMPLE INC amends the complaint by substituting the true name.\n"


def test_a_doe_amendment_adds_its_defendant_and_a_dismissal_is_named_not_dropped(tmp_path):
    """Review: the true name a Doe amendment gives was never on the block, and a dismissal was a silent
    question. FALSIFIER: ignore the Doe amendment, or drop on a dismissal, and the count is wrong."""
    assert block.doe_name(DOE) == "DELTA EXAMPLE INC"
    line = _run(tmp_path, [SPAN, SPAN], ask="SROGs to each defendant still in the action.",
                more={"Pleadings/Amendment to Complaint (Doe 1).txt": DOE,
                      "Pleadings/Request for Dismissal - Gamma.txt": "REQUEST FOR DISMISSAL"})  # fmt: skip
    assert line["order"]["ending"] == "planned" and line["order"]["parties"] == 4
    assert line["order"]["differences"] == ["dismissal_on_file"]


def test_an_unreadable_doe_amendment_holds(tmp_path):
    line = _run(tmp_path, [SPAN, SPAN], more={"Pleadings/Doe Amendment.txt": "a scan with no words"})
    assert line["ending"] == {"state": "waiting_help", "help": "doe_amendment_unread"}


@pytest.mark.parametrize("role, defends", [("Defendant", True), ("Defendants", True), ("Cross-Defendant", False),
                                           ("Cross Defendant", False), ("Plaintiff", False)])  # fmt: skip
def test_only_a_defendant_role_makes_our_client_a_defendant(role, defends):
    """Review: "defendant" inside "Cross-Defendant" counted as defending. FALSIFIER: match the word anywhere."""
    assert job.defends(role) is defends


def test_our_client_on_the_block_is_never_covered(tmp_path):
    records = [{"name": "Beta Example LLC", "side": "client", "roles": ["Defendant"]},
               {"name": "Alpha Example Corp", "side": "other"}, {"name": "Gamma Example District", "side": "other"}]  # fmt: skip
    line = _run(tmp_path, [SPAN, SPAN], ask="SROGs to each defendant.", records=records)
    assert line["order"]["ending"] == "planned" and line["order"]["parties"] == 2 and line["order"]["differences"] == []
