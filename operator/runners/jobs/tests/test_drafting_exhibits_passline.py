"""The rehearsal's pass line for the exhibits, per matter (2026-12-02), through the job's stage.

Keep by default: the comparison with six hand-corrected sets found the hand
kept 92% of all pages, so "every page equal to the hand set" is not the bar.
A matter passes when, against its hand-corrected set
(``replay.compare.exhibit_pages``):

(a) no page of another person's records is kept;
(b) no page the hand kept is left out by code, outside the narrow rules'
    measured exceptions, each listed here and in the key;
(c) every page code keeps that the hand left out is kept and named for review.

Two invented matters: the kit's (no exception) and one exercising every narrow
rule beside the page each must not take, with one listed exception (a form
with the exact authorization title the hand kept: 1 of 3 such pages measured).
Every value is invented (``exhibits_build_kit``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import exhibits_build_kit as K
import test_drafting_exhibits_stage as T
import pytest

from jobs.drafting import exhibit_stage as S, exhibits as X
from jobs.drafting.replay import compare, key as key_mod


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    monkeypatch.setattr(S, "proven", lambda run_dir=None: True)


def _decided(m: K.Matter) -> list[dict[str, Any]]:
    return json.loads((m.data / X.PAGE_MAP).read_text())["rows"]


def _key(m: K.Matter, kept: dict[str, list[tuple[str, list[int]]]], left: list[tuple[str, int, str]],
         exceptions: list[tuple[str, int, str]] = ()) -> key_mod.Key:  # fmt: skip
    pages = [{"letter": letter, "documents": [{"sha256": m.sha[f], "kept": p} for f, p in docs],
              "excluded": [{"sha256": m.sha[f], "page": n, "class": c} for f, n, c in left] if i == 0 else []}
             for i, (letter, docs) in enumerate(kept.items())]  # fmt: skip
    exc = [{"sha256": m.sha[f], "page": n, "rule": r} for f, n, r in exceptions]
    return key_mod.parse({"served_sets": [{"type": "rfp", "set": "One"}], "exhibit_pages": pages,
                          "exhibit_exceptions": exc})  # fmt: skip


def test_the_kits_matter_meets_the_pass_line_with_no_exception(tmp_path):
    """The hand left out the firm's request letters and the wide release
    (code keeps them, named) and the two other-person pages inside the chart
    (the look finds them)."""
    m, run, rec = T._stage(tmp_path, T.Doorway(looks=T.LOOKS))
    assert rec is not None and rec["hold"] is None, run.logs
    left = [
        ("1", n, c)
        for n, c in [
            (1, "cover"),
            (2, "request_letter"),
            (3, "authorization"),
            (7, "vendor_index"),
            (8, "vendor_index"),
            (9, "blank"),
            (10, "other"),
            (11, "other"),
        ]
    ]
    left += [("2", n, "other") for n in range(1, 6)] + [("5", 1, "request_letter"), ("5", 2, "authorization")]
    kept = {"A": [("1", [4, 5, 6, 12, 13]), ("3", [1, 2])], "B": [("4", [1, 2])], "D": [("7", [1])]}
    sec = compare.exhibit_pages(_key(m, kept, left), _decided(m))
    assert sec.status == "ok", sec.mismatches


#: The second matter: each narrow rule's page beside the page it must not take.
RULES = [
    K.vendor_invoice(),  # 1 an invoice billed to the firm: kept, named (a lien bill is billed so too)
    K.record(1),  # 2
    K.titled_authorization(),  # 3 the exact title: out; the hand KEPT this one (the listed exception)
    K.record(2),  # 4
    K.intentionally_blank(),  # 5 out
    K.letter_naming_a_fax(),  # 6 a letter whose body names a fax cover sheet: kept, named
    K.esign_authorization(),  # 7 an e-signed authorization: out
    K.typed_invoice(),  # 8 an invoice not billed to the firm: kept
    K.record(3),  # 9
    K.record(3),  # 10 a repeated page: kept
]


def _resaved(pages: list[Any]) -> bytes:
    """The same pages saved again with a different title: other bytes, the same page prints."""
    import pymupdf

    doc = pymupdf.open(stream=K.pdf(pages), filetype="pdf")
    doc.set_metadata({"title": "Rescanned"})
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def _rules_matter(tmp_path: Path) -> tuple[K.Matter, Any, Any]:
    files = [
        K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", RULES),
        K.File("3", "Desert Imaging report.pdf", "/Medical/Desert Imaging", "medical_records",
               [K.statement_title(), K.statement_page(1), K.statement_page(2)]),
        K.File("4", "Valley Ortho ledger.pdf", "/Medical/Valley Ortho", "billing", [K.record(9), K.record(9)]),
        K.File("13", "Valley Ortho ledger (2).pdf", "/Medical/Valley Ortho", "billing",
               blob=_resaved([K.record(9), K.record(9)])),
    ]  # fmt: skip
    return T._stage(tmp_path, T.Doorway(), files)


def _rules_key(m: K.Matter, exceptions: list[tuple[str, int, str]]) -> key_mod.Key:
    kept = {"A": [("1", [2, 3, 4, 6, 8, 9, 10])], "B": [("4", [1, 2])]}
    left = [
        ("1", 1, "invoice"),
        ("1", 5, "blank"),
        ("1", 7, "authorization"),
        *[("3", n, "recorded_statement") for n in (1, 2, 3)],
        ("13", 1, "duplicate"),
        ("13", 2, "duplicate"),
    ]
    return _key(m, kept, left, exceptions)  # fmt: skip


def test_the_narrow_rules_matter_meets_the_pass_line_with_its_listed_exception(tmp_path):
    m, run, rec = _rules_matter(tmp_path)
    assert rec is not None and rec["hold"] is None, run.logs
    sec = compare.exhibit_pages(_rules_key(m, [("1", 3, "authorization")]), _decided(m))
    assert sec.status == "ok", sec.mismatches
    assert [n for n in sec.notes if "exception" in n] == [
        f"{m.sha['1'][:12]} p.3: kept in the key, left out here as authorization: an exception of the "
        "authorization rule"
    ]


def test_the_exception_must_be_listed_or_the_matter_fails(tmp_path):
    """FALSIFIER of (b): the same matter without its listed exception fails on that page alone."""
    m, _run, _rec = _rules_matter(tmp_path)
    sec = compare.exhibit_pages(_rules_key(m, []), _decided(m))
    assert sec.mismatches == [f"(b) {m.sha['1'][:12]} p.3: kept in the key (Exhibit A), left out here as authorization"]


def test_an_exception_excuses_only_its_own_rule(tmp_path):
    """Re-read 2026-12-02: an exception entry excused the page whatever rule
    took it out, and only printed the rule. Listed as another rule's
    exception, the page is a (b) mismatch. FALSIFIER: matching the page alone
    passes this matter."""
    m, _run, _rec = _rules_matter(tmp_path)
    sec = compare.exhibit_pages(_rules_key(m, [("1", 3, "blank")]), _decided(m))
    assert sec.mismatches == [f"(b) {m.sha['1'][:12]} p.3: kept in the key (Exhibit A), left out here as authorization"]


def test_a_replay_with_most_pages_unread_is_not_decided_never_a_pass(tmp_path):
    """Re-read 2026-12-02: pages still needing a read were only noted, so a $0
    replay with most pages unread compared almost nothing and passed. It is
    ``not_decided`` with the counts. FALSIFIER: the old section is ``ok``."""
    m, _run, _rec = _rules_matter(tmp_path)
    rows = _decided(m)
    for r in rows[: len(rows) - 2]:
        r["decision"] = "needs_read"
    sec = compare.exhibit_pages(_rules_key(m, [("1", 3, "authorization")]), rows)
    total = len({(r["sha256"], r["page"]) for r in rows})
    assert sec.status == "not_decided" and not sec.mismatches, (sec.status, sec.mismatches)
    assert f"{total - 2} of {total} pages need a picture read and were not compared" in sec.notes
    assert sec.rows[-1] == {"pages": total, "waiting": total - 2}
    from jobs.drafting import response_replay

    assert "not_decided" in response_replay.INCOMPLETE
