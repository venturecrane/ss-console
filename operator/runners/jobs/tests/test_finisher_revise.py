"""The finisher's code gate (drafting/finisher): proposed edit rows applied in
the filed Word file's own runs and proven, or refused by name.

Every name, date, figure and sentence here is invented (Example / Exampletown);
the documents are built in the test, and no test makes a model call.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.shared import Pt
from lxml import etree

from jobs.drafting.finisher import accept as gate, edits as ed_mod, replay

FILE = "EX-0001 Example Ledger.txt"
LEDGER = "Example Ledger. On March 3, 2024 Exampletown Clinic billed $1,250.00 for the visit of Pat Example."
QUOTE = "On March 3, 2024 Exampletown Clinic billed $1,250.00"


def _doc() -> bytes:
    d = docx.Document()
    d.add_paragraph("EXAMPLE RESPONSES TO SPECIAL INTERROGATORIES")
    p = d.add_paragraph()
    p.add_run("The responding party states that the visit was ")
    b = p.add_run("routine")
    b.bold = True
    tail = p.add_run(" and nothing more was billed.")
    tail.italic = True
    tail.font.size = Pt(13)
    d.add_paragraph("The responding party reserves every objection stated above.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Provider"
    t.cell(0, 1).text = "Exampletown Clinic of record"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


BASE = _doc()


def _body(blob: bytes) -> list[bytes]:
    return [etree.tostring(el, method="c14n") for el in docx.Document(io.BytesIO(blob)).element.body]


def _texts(blob: bytes) -> list[str]:
    return [p.text for p in docx.Document(io.BytesIO(blob)).paragraphs]


def _ok(rows: list[dict[str, Any]], sources: dict[str, str] | None = None) -> gate.Accepted:
    got = gate.accept(BASE, "Please fix the second paragraph.", rows, sources or {}, coverage=False)
    assert isinstance(got, gate.Accepted), got
    return got


def _codes(rows: Any, sources: dict[str, str] | None = None) -> list[str]:
    got = gate.accept(BASE, "request", rows, sources or {}, coverage=False)
    assert isinstance(got, gate.Refused), got
    return got.codes


# ---- accepted, and only those runs change -----------------------------------------------
def test_correct_edit_changes_only_its_runs_and_keeps_formatting() -> None:
    got = _ok([{"region": "block:2", "old": "visit was routine", "new": "visit was brief"}])
    before, after = _body(BASE), _body(got.docx_bytes)
    assert [i for i, (a, b) in enumerate(zip(before, after)) if a != b] == [1]
    p = docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[1]
    assert p.text == "The responding party states that the visit was brief and nothing more was billed."
    runs = p.runs
    assert [r.text for r in runs] == [
        "The responding party states that the visit was brief",
        "",
        " and nothing more was billed.",
    ]
    assert runs[2].italic and runs[2].font.size == Pt(13)
    assert got.report["touched_blocks"] == ["block:2"] and got.report["changed_text_leaves"] == 2


def test_new_words_inside_one_run_keep_that_runs_formatting() -> None:
    got = _ok([{"region": "anchor:reserves every objection", "old": "every", "new": "each"}])
    p = docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[2]
    assert p.text == "The responding party reserves each objection stated above."
    b = _ok([{"region": "block:2", "old": "routine", "new": "short"}])
    run = docx.Document(io.BytesIO(b.docx_bytes)).paragraphs[1].runs[1]
    assert run.text == "short" and run.bold


def test_two_rows_and_a_table_cell() -> None:
    got = _ok(
        [
            {"region": "block:2", "old": "states that", "new": "says that"},
            {"region": "block:2", "old": "nothing more", "new": "nothing else"},
            {"region": "block:4", "old": "of record", "new": "as listed"},
        ]
    )
    d = docx.Document(io.BytesIO(got.docx_bytes))
    assert d.paragraphs[1].text == "The responding party says that the visit was routine and nothing else was billed."
    assert d.tables[0].cell(0, 1).text == "Exampletown Clinic as listed"


def test_sourced_fact_is_accepted_and_reported() -> None:
    row = {
        "region": "block:2",
        "old": "visit was routine",
        "new": "visit on 3/3/2024 cost $1,250.00",
        "source": {"file": FILE, "page": 2, "quote": QUOTE},
    }
    got = _ok([row], {FILE: LEDGER})
    rep = got.report["sourced_facts"][0]
    assert rep["file"] == FILE and rep["page"] == 2
    where = {f["fact"]: f["found_in"] for f in rep["facts"]}
    # A new date or figure is sourced only by the request or the row's quote,
    # compared by value: the quote prints "March 3, 2024", the row "3/3/2024".
    assert where == {"3/3/2024": f"quote:{FILE}", "$1,250.00": f"quote:{FILE}"}


def test_a_fact_already_in_the_block_needs_no_source() -> None:
    _ok([{"region": "block:4", "old": "of record", "new": "of record, Exampletown Clinic"}])


# ---- each refusal by name -------------------------------------------------------------
@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"region": "block:2", "old": "routine", "new": "x", "extra": 1}],
        [{"region": "block:2", "old": "", "new": "x"}],
        [{"region": "para 2", "old": "routine", "new": "x"}],
        [{"region": "block:2", "old": "routine", "new": "routine"}],
        [{"region": "block:2", "old": "routine", "new": "a\nb"}],
        [{"region": "block:2", "old": "routine", "new": "x", "source": {"file": FILE}}],
        [{"region": "block:2", "old": "routine", "new": "x", "source": {"file": FILE, "quote": QUOTE, "page": "2"}}],
    ],
)
def test_malformed_rows(rows: Any) -> None:
    assert _codes(rows) == ["edit_malformed"]


@pytest.mark.parametrize(
    "row,code",
    [
        ({"region": "block:2", "old": "visit was ordinary", "new": "x"}, "old_not_found"),
        ({"region": "block:2", "old": "responding party", "new": "party"}, "old_not_unique"),
        ({"region": "block:3", "old": "routine", "new": "short"}, "old_outside_region"),
        ({"region": "block:9", "old": "routine", "new": "short"}, "region_unknown"),
        ({"region": "anchor:responding party", "old": "routine", "new": "short"}, "region_unknown"),
        ({"region": "block:2", "old": "routine", "new": "short, per Dr. Quarry"}, "unsourced_fact"),
        ({"region": "block:2", "old": "routine", "new": "on June 9, 2030"}, "unsourced_fact"),
        ({"region": "block:2", "old": "routine", "new": "billed at $77.10"}, "unsourced_fact"),
    ],
)
def test_place_and_fact_refusals(row: dict[str, Any], code: str) -> None:
    assert code in _codes([row])


def test_overlapping_rows_are_refused() -> None:
    rows = [
        {"region": "block:2", "old": "visit was routine", "new": "visit was short"},
        {"region": "block:2", "old": "routine and", "new": "brief and"},
    ]
    assert "edits_overlap" in _codes(rows)


def test_old_across_a_tab_is_refused() -> None:
    d = docx.Document()
    p = d.add_paragraph()
    p.add_run("Example Left")
    p.add_run().add_tab()
    p.add_run("Example Right")
    buf = io.BytesIO()
    d.save(buf)
    got = gate.prove_rows(buf.getvalue(), [{"region": "block:1", "old": "LeftExample", "new": "x"}])
    assert isinstance(got, gate.Refused) and got.codes == ["old_not_found"]
    tabbed = ed_mod.read_para(docx.Document(io.BytesIO(buf.getvalue())).paragraphs[0]._p, 0)
    assert tabbed.text == "Example Left\tExample Right" and tabbed.chars[12] is None


#: The date is printed as no source prints it, so only a quote can source it.
SRC = {"region": "block:2", "old": "visit was routine", "new": "visit on 3/3/2024 cost $1,250.00"}


@pytest.mark.parametrize(
    "source,sources,code",
    [
        ({"file": "EX-9 Missing.txt", "quote": QUOTE}, {FILE: LEDGER}, "source_file_unknown"),
        ({"file": FILE, "quote": "March 3"}, {FILE: LEDGER}, "source_quote_short"),
        (
            {"file": FILE, "quote": "On March 3, 2024 Exampletown Clinic billed $9,250.00"},
            {FILE: LEDGER},
            "source_quote_not_in_file",
        ),
        ({"file": FILE, "quote": "billed $1,250.00 for the visit of Pat Example"}, {FILE: LEDGER}, "fact_not_in_quote"),
    ],
)
def test_source_refusals(source: dict[str, Any], sources: dict[str, str], code: str) -> None:
    assert _codes([{**SRC, "source": source}], sources) == [code]


def test_a_change_outside_the_rows_is_refused() -> None:
    def tamper(doc: Any) -> None:
        doc.paragraphs[2].runs[0].text += " (changed)"

    got = gate.prove_rows(BASE, [{"region": "block:2", "old": "routine", "new": "short"}], after_apply=tamper)
    assert isinstance(got, gate.Refused) and got.codes == ["outside_edit"]


def test_a_formatting_change_in_the_edited_paragraph_is_refused() -> None:
    def tamper(doc: Any) -> None:
        doc.paragraphs[1].runs[2].italic = False

    got = gate.prove_rows(BASE, [{"region": "block:2", "old": "routine", "new": "short"}], after_apply=tamper)
    assert isinstance(got, gate.Refused) and got.codes == ["outside_edit"]


def test_a_readback_that_is_not_the_rows_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    real = gate._expected
    monkeypatch.setattr(gate, "_expected", lambda *a: [t + "!" for t in real(*a)])
    got = gate.prove_rows(BASE, [{"region": "block:2", "old": "routine", "new": "short"}])
    assert isinstance(got, gate.Refused) and got.codes == ["text_mismatch"]


# ---- the base version -------------------------------------------------------------------
V = [
    {"versionId": "v1", "lastUpdated": "2026-01-02T10:00:00Z", "sha256": "a" * 64},
    {"versionId": "v3", "dateModified": "2026-01-04T09:00:00+00:00", "sha256": "c" * 64},
    {"versionId": "v2", "lastUpdated": "2026-01-03T10:00:00", "sha256": "b" * 64},
]


def test_newest_and_still_newest() -> None:
    assert gate.newest(V)["versionId"] == "v3"
    assert gate.still_newest("c" * 64, V) and not gate.still_newest("b" * 64, V)
    later = [*V, {"versionId": "v4", "lastUpdated": "2026-01-05T00:00:00Z", "sha256": "d" * 64}]
    assert not gate.still_newest("c" * 64, later)


@pytest.mark.parametrize(
    "versions",
    [
        [],
        [{"versionId": "v1", "lastUpdated": "2026-01-02T10:00:00Z"}],
        [{"versionId": "v1", "sha256": "a" * 64}],
        [
            {"versionId": "v1", "lastUpdated": "2026-01-02T10:00:00Z", "sha256": "a" * 64},
            {"versionId": "v2", "lastUpdated": "2026-01-02T10:00:00Z", "sha256": "b" * 64},
        ],
    ],
)
def test_newest_refuses_what_it_cannot_order(versions: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError):
        gate.newest(versions)


# ---- the replay CLI -------------------------------------------------------------------
def _save(path: Path, paragraphs: list[str]) -> Path:
    d = docx.Document()
    for t in paragraphs:
        p = d.add_paragraph()
        head, _, rest = t.partition(" ")
        p.add_run(head + " ").bold = True
        p.add_run(rest)
    d.save(str(path))
    return path


PRIOR = [
    "RESPONSE TO INTERROGATORY NO. 1: The responding party saw Exampletown Clinic once.",
    "RESPONSE TO INTERROGATORY NO. 2: The responding party paid the bill in full.",
    "RESPONSE TO INTERROGATORY NO. 3: The responding party has no further records after June 1, 2029.",
]
FINAL = [
    "RESPONSE TO INTERROGATORY NO. 1: The responding party saw Exampletown Clinic twice.",
    "RESPONSE TO INTERROGATORY NO. 2: The responding party paid the bill of $1,250.00 in full.",
    "RESPONSE TO INTERROGATORY NO. 3: The responding party has no further records after June 1, 2029.",
]


def test_replay_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / FILE).write_text(LEDGER, encoding="utf-8")
    (tmp_path / "r.txt").write_text("Please say twice, and give the amount.", encoding="utf-8")
    args = ["--prior", str(_save(tmp_path / "p.docx", PRIOR)), "--final", str(_save(tmp_path / "f.docx", FINAL))]
    args += ["--request", str(tmp_path / "r.txt"), "--sources", str(tmp_path / "src")]
    assert replay.main(args) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["mechanics"]["accepted"] and rep["text_equal_to_final"]
    assert rep["rows"] == 2 and rep["not_expressible"] == []
    # The final's new figure is printed in the ledger, but a new figure needs the
    # request or a quote: a hand final cites none, so it is reported as evidence.
    assert rep["unsourced_facts_in_hand_final"]["rows"] == 1 and not rep["full_gate"]["accepted"]
    assert {s["case"]: s["refused_for_it"] for s in rep["seeded"]} == {
        "old_not_in_base": True,
        "old_twice": True,
        "new_fact_no_source": True,
        "source_quote_not_in_file": True,
        "neighbour_changed": True,
        "transposition": True,
    }
    moved = next(s for s in rep["seeded"] if s["case"] == "transposition")
    assert moved["moved"] == "June 1, 2029"
    assert rep["counts"]["seeded_refused_for_reason"] == 6 and rep["sources"]["read"] == [FILE]


def test_replay_transposition_is_refused_for_the_moved_value(tmp_path: Path) -> None:
    """MUTATION: let ``facts.Corpus.where`` find a value anywhere in the
    document and the transposed row is accepted (``refused_for_it`` False)."""
    prior = _save(tmp_path / "p.docx", PRIOR).read_bytes()
    rows = [{"region": "block:2", "old": "the bill in", "new": "the bill of $1,250.00 in"}]
    row, value = replay.transposition(prior, "Please give the amount.", rows) or ({}, "")
    assert value == "June 1, 2029" and row["new"] == "the bill of June 1, 2029 in"
    got = [s for s in replay.seeds(prior, "Please give the amount.", rows, {}) if s["case"] == "transposition"]
    assert got[0]["refused_for_it"] is True
    # A value the request itself states is no transposition: none is seeded.
    assert replay.transposition(prior, "Please say June 1, 2029.", rows) is None


def test_replay_wrong_round(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    wrong = [PRIOR[0].replace("once", "on June 9, 2030"), PRIOR[1], PRIOR[2]]
    (tmp_path / "r.txt").write_text("Please say twice.", encoding="utf-8")
    args = ["--prior", str(_save(tmp_path / "p.docx", PRIOR)), "--final", str(_save(tmp_path / "f.docx", FINAL))]
    args += ["--wrong", str(_save(tmp_path / "w.docx", wrong)), "--request", str(tmp_path / "r.txt")]
    assert replay.main(args) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["verdict"] == ["unsourced_fact"] and rep["wrong_vs_final"]["differing"] == 2
    right = [FINAL[0], PRIOR[1], PRIOR[2]]
    args[args.index("--wrong") + 1] = str(_save(tmp_path / "w2.docx", right))
    assert replay.main(args) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "accepted"


def test_derive_says_what_rows_cannot(tmp_path: Path) -> None:
    prior = _save(tmp_path / "p.docx", PRIOR).read_bytes()
    final = _save(tmp_path / "f.docx", [*PRIOR, "RESPONSE TO INTERROGATORY NO. 4: Example added."]).read_bytes()
    rows, cannot = replay.derive(prior, final)
    assert rows == [] and cannot == ["1 paragraph(s) added at 4: rows only change words"]
