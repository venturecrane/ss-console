"""2026-11-23: a discovery request named four individual defendants; the
caption was read from a filing's fee summary, whose short caption printed one
of them, because the summary's name carried "Complaint" and a later date than
the complaint. The party plan stopped after the task was paid.

Two rules, as falsifiers: a filing's paperwork never outranks a pleading, a
summons or a notice; and when the caption read omits a party the request names
that the matter record holds, the stage reads the next court document. A name in
neither still stops (``parties``). Invented names throughout.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drafting_testkit import COMPLAINT
from tasks.drafting import caption


def _files(tmp_path: Path, names: list[str]) -> None:
    rows = []
    for i, name in enumerate(names):
        src, txt = tmp_path / f"{i}.pdf", tmp_path / f"{i}.txt"
        src.write_bytes(b"%PDF")
        txt.write_text(COMPLAINT, encoding="utf-8")
        rows.append({"id": str(i), "name": name, "text_path": str(txt), "source_path": str(src)})
    (tmp_path / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def _picked(tmp_path: Path, names: list[str]) -> list[str]:
    _files(tmp_path, names)
    return [f"{d['name']} ({d['kind']})" for d in caption.source_documents(tmp_path)]


def test_a_fee_summary_never_outranks_the_complaint_it_names(tmp_path):
    got = _picked(tmp_path, ["Complaint 2-1-26", "Complaint Fee Summary 2-3-26", "Filing Receipt 2-3-26"])
    assert got[0] == "Complaint 2-1-26 (pleading)"
    assert set(got[1:]) == {"Complaint Fee Summary 2-3-26 (filing)", "Filing Receipt 2-3-26 (filing)"}


def test_a_summons_outranks_a_notice_and_a_fee_summary_is_read_only_when_alone(tmp_path):
    assert _picked(tmp_path, ["Notice of Hearing 3-1-26", "Summons 2-1-26"])[0] == "Summons 2-1-26 (summons)"
    assert _picked(tmp_path, ["Complaint Fee Summary 2-3-26"]) == ["Complaint Fee Summary 2-3-26 (filing)"]
    assert caption.source_document(tmp_path)["kind"] == "filing"


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Complaint for Damages and Attorney Fees.pdf", "pleading"),  # a fee word in a pleading's title
        ("First Amended Complaint; Proof of Service.pdf", "pleading"),  # service attached to the pleading
        ("Summons and Complaint.pdf", "pleading"),  # never a summons below an answer
        ("Answer to Complaint; Proof of Service.pdf", "answer"),
        ("Complaint Fee Summary.pdf", "filing"),  # the 11-23 paper: its paperwork words win
        ("Complaint Filing Receipt.pdf", "filing"),
        ("Proof of Service of Summons.pdf", "filing"),  # paperwork: the POS form prints a short title
        ("Summons on Complaint.pdf", "pleading"),
        ("Summons.pdf", "summons"),
        ("Proof of Service.pdf", "filing"),
        ("Motion for Attorney Fees.pdf", "filing"),
        ("Notice of Hearing.pdf", "notice"),
    ],
)
def test_a_pleading_or_answer_word_wins_over_a_fee_or_summons_word(name, kind):
    assert caption._kind(name) == kind


def test_summons_and_complaint_outranks_an_answer(tmp_path):
    got = _picked(tmp_path, ["Answer 4-1-26", "Summons and Complaint 2-1-26"])
    assert got[0] == "Summons and Complaint 2-1-26 (pleading)"


# ---- 2026-11-30: a matter with no court paper (an arbitration) ---------------------------------
# The caption is printed only on page 1 of the discovery sets served on our client. With no
# complaint, answer, summons or notice in the file, the stage reads the served set the task
# planned, ranked below every court paper. Invented names and numbers throughout.

#: The record's other side is the uninsured driver, a person the served set's caption never names.
