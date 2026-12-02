"""The firm's stand-alone Index of Exhibits (plan 2026-12-01, "The design", B,
second bullet; Examples 4 and 6; Named risks 3 and 4).

Written BEFORE the feature, as its answer key: the builder makes these pass.
Today (2026-12-01) the index is always written inside the production response
(``exhibit_index.write``, ``finish.py:408-413``). A firm that stated a later
rule asks for the index as its own document. One firm config value switches it
(``ALONE_PATH`` below), so a firm without it receives exactly what it does today.

Every name, file, number and sentence here is invented (Example / Exampletown).
"""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest

from drafting_testkit import make_inputs, make_job, seat_with, standard_docs
from jobs.drafting.revise import index_fix
from jobs.drafting.run import DraftingRun
from test_drafting_served import ResponsesClient, _response_doc, _set, _write_served

#: Where the firm's switch for the stand-alone index lives in drafting-firm.yaml,
#: and its "on" value. THE BUILDER MAY RENAME OR MOVE IT: change only this line
#: (and the firm file schema / lane-inputs-accepted.yaml registry that accept it).
ALONE_PATH: tuple[str, ...] = ("response_scope", "exhibits", "index_alone")

INDEX = "INDEX OF EXHIBITS"
#: The attorney notes file's name ends so (``finish.Finish._names``).
NOTES_SUFFIX = " - attorney notes.docx"
#: The firm's exhibit table (``response_scope.exhibits``, ``exhibit_plan``): the
#: two kinds of file the standard test matter holds, each in its own exhibit.
TABLE = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "Medical Bills", "categories": ["billing"]},
    ]
}
PROD = "Responses to Requests for Production, Set One"
SPECIAL = "Responses to Special Interrogatories, Set One"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path):
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _scope(alone: bool | None) -> dict[str, Any]:
    """The firm's ``response_scope`` section: the exhibit table, and the switch
    set when ``alone`` is not None."""
    fd: dict[str, Any] = {"response_scope": {"exhibits": copy.deepcopy(TABLE)}}
    if alone is not None:
        node = fd
        for k in ALONE_PATH[:-1]:
            node = node.setdefault(k, {})
        node[ALONE_PATH[-1]] = alone
    return fd["response_scope"]


def _production(n: int, produces: bool) -> str:
    """A production response document; each response produces from an exhibit
    when ``produces``, else names none (the unit then has no exhibit to index)."""
    doc = _response_doc("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", n)
    if not produces:
        return doc
    out = doc
    for i in range(1, n + 1):
        letter = "A" if i % 2 else "B"
        out = out.replace(
            f"RESPONSE TO REQUEST FOR PRODUCTION NO. {i}:\n\nResponding party responds.",
            f"RESPONSE TO REQUEST FOR PRODUCTION NO. {i}:\n\nResponding party will produce Exhibit {letter}.",
            1,
        )
    return out


def _run(tmp_path: Path, pricing: Path, alone: bool | None, produces: bool = True, sets: list | None = None):
    make_inputs(tmp_path / "inputs", response_scope=_scope(alone))
    jd = make_job(tmp_path / "job", cls="discovery_response")
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": "Please draft responses to the discovery."}))
    seat = seat_with(standard_docs())
    client = ResponsesClient(
        by_label={
            PROD: _production(2, produces),
            SPECIAL: _response_doc("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 2),
        }
    )
    r = DraftingRun(jd, inputs_dir=str(tmp_path / "inputs"), pricing=str(pricing), seat_factory=lambda: seat,
                    client=client, log=lambda _m: None, readback_pause=0.0)  # fmt: skip
    (r.data / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"], "matter_number": "100001"}))
    _write_served(r.job.job_dir, sets or [_set("requests_for_production", 2, "operator")])
    return r, seat


def _filed_texts(seat: Any) -> dict[str, str]:
    """Every Word file the job filed on the matter, by name, as plain text; the
    attorney notes left out (they name the index in their own lines)."""
    out: dict[str, str] = {}
    for i, row in enumerate(seat.sent, start=1):
        name = str(row["name"])
        if not name.endswith(".docx") or name.endswith(NOTES_SUFFIX):
            continue
        d = docx.Document(io.BytesIO(seat.blobs[f"up-{i}"]))
        out[row["name"]] = "\n".join(p.text for p in d.paragraphs) + "\n".join(
            c.text for t in d.tables for row_ in t.rows for c in row_.cells
        )
    return out


def _drafts(v: Any) -> list[str]:
    return [f["name"] for f in v.files if f.get("role") == "draft"]


# ---- Example 4: the switch on, a production set with exhibits -------------------------------------


def test_with_the_switch_on_the_index_is_its_own_document_and_the_response_holds_none(tmp_path, pricing):
    """Example 4. FALSIFIER: today the index is written inside the response and no
    index file is filed, so the response still holds the heading."""
    r, seat = _run(tmp_path, pricing, alone=True)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    texts = _filed_texts(seat)
    index_files = [n for n, t in texts.items() if INDEX in t.upper() and "RESPONSE TO REQUEST" not in t.upper()]
    responses = [n for n, t in texts.items() if "RESPONSE TO REQUEST FOR PRODUCTION NO. 1" in t.upper()]
    assert len(index_files) == 1, sorted(texts)
    assert len(responses) == 1 and INDEX not in texts[responses[0]].upper()
    index_text = texts[index_files[0]].upper()
    assert "EXHIBIT A: MEDICAL RECORDS" in index_text and "EXHIBIT B: MEDICAL BILLS" in index_text
    assert "(REQUEST NO. 1)" in index_text and "(REQUEST NO. 2)" in index_text
    assert index_files[0] in _drafts(v) or index_files[0] in {f["name"] for f in v.files}


# ---- the switch off: today's behaviour, unchanged ------------------------------------------------


@pytest.mark.parametrize("alone", [None, False])
def test_with_the_switch_off_or_absent_the_index_stays_inside_the_response(tmp_path, pricing, alone):
    """Named risk 6's twin for this rule: a firm without the value (or with it
    false) gets today's response, the index inside it. FAILS TODAY for a reason
    that is not this feature: the index's attorney-notes line says "written by
    code" (``exhibit_index.notes``) and the pre-delivery review refuses the
    system's own vocabulary (``review.py`` ``by code``), so every production
    response with an exhibit table ends ``review_held``. The builder fixes that
    line; ``False`` also needs the new value accepted."""
    r, seat = _run(tmp_path, pricing, alone=alone)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    texts = _filed_texts(seat)
    assert len(_drafts(v)) == 1
    (only,) = [t for t in texts.values() if "RESPONSE TO REQUEST FOR PRODUCTION NO. 1" in t.upper()]
    assert INDEX in only.upper() and "EXHIBIT A: MEDICAL RECORDS" in only.upper()
    assert not [n for n, t in texts.items() if INDEX in t.upper() and "RESPONSE TO REQUEST" not in t.upper()]


# ---- Named risk 3: a production unit with no exhibits writes no index file ----------------------


def test_a_production_unit_with_no_exhibit_writes_no_index_file_and_files_no_empty_one(tmp_path, pricing):
    """Named risk 3. FALSIFIER: an index file written for every production unit
    files an empty document beside the responses."""
    r, seat = _run(tmp_path, pricing, alone=True, produces=False)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    texts = _filed_texts(seat)
    assert len(_drafts(v)) == 1, _drafts(v)
    assert not [t for t in texts.values() if INDEX in t.upper()]
    assert not any("index" in str(f["name"]).lower() for f in v.files), [f["name"] for f in v.files]


def test_the_switch_on_a_job_with_no_production_set_changes_nothing(tmp_path, pricing):
    """A special interrogatory set alone, the switch on: no exhibit plan, no index,
    one draft. Fails today only because the firm file refuses the new value."""
    r, seat = _run(tmp_path, pricing, alone=True, sets=[_set("special_interrogatories", 2, "operator")])
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert len(_drafts(v)) == 1 and not [t for t in _filed_texts(seat).values() if INDEX in t.upper()]


# ---- the firm file accepts the value ---------------------------------------------------------------


def test_the_firm_file_accepts_the_switch_and_refuses_a_non_boolean(tmp_path):
    """The value validates where the builder puts it, and only as true or false.
    FALSIFIER today: the exhibit table is a closed shape, so the key is refused."""
    import yaml

    from jobs.drafting import firm

    def problems(root: Path, alone: Any) -> list[str]:
        make_inputs(root, response_scope=_scope(alone))
        return firm.validate(yaml.safe_load((root / "drafting-firm.yaml").read_text(encoding="utf-8")))

    assert problems(tmp_path / "ok", True) == []
    bad = problems(tmp_path / "bad", "yes")
    assert any(ALONE_PATH[-1] in p for p in bad), bad


# ---- Named risk 4 / Example 6: revise pairs each index file with its own response --------------


def test_an_index_inside_an_older_response_is_still_recomputed_in_place():
    """Example 6: an older delivered response whose index sits inside it is read
    as before (passes today; must keep passing)."""
    from jobs.drafting.revise import blocks, responses as rs

    md = "\n\n".join(
        [
            "RESPONSE TO REQUEST FOR PRODUCTION NO. 1:",
            "Responsive documents can be found at Exhibit A.",
            "RESPONSE TO REQUEST FOR PRODUCTION NO. 2:",
            "Responsive documents can be found at Exhibit A.",
            INDEX,
            "EXHIBIT A: SAMPLE RECORDS",
            "1. Records of Example Clinic (Request Nos. 1, 2)",
        ]
    )
    doc = rs.read(md + "\n")
    after = rs.read(blocks.build(doc, {"2": ["No responsive documents exist."]}))
    ch = index_fix.recompute(doc, index_fix.produced(doc), index_fix.produced(after))
    assert list(ch.edits.values()) == ["1. Records of Example Clinic (Request No. 1)"]


def test_a_lone_index_file_pairs_with_its_one_production_response_as_today():
    """One production response and its index file (passes today)."""
    prod = {"set_type": index_fix.PRODUCTION, "set_number": 1}
    idx = {"index": True, "set_number": 1}
    assert index_fix.pair([prod, idx], 1) == (0, "")


def test_two_production_responses_each_pair_with_their_own_index_file():
    """Named risk 4, "one row each": a request with two production sets now files
    two index files (one per response). FALSIFIER today: ``pair`` finds two
    production documents and refuses both index files ``index_unpaired``.
    The pairing key is ``name``, the field a real base record carries
    (``revise/set_run.py``; no record carries a set number): each index file is
    named after its response (``exhibit_index.alone_name``)."""
    from jobs.drafting.exhibit_index import alone_name

    one = "Responses - Production Set One - 100001 - 12-01-26.docx"
    two = "Responses - Production Set Two - 100001 - 12-01-26.docx"
    units = [
        {"set_type": index_fix.PRODUCTION, "name": one},
        {"index": True, "set_type": "", "name": alone_name(one)},
        {"set_type": index_fix.PRODUCTION, "name": two},
        {"index": True, "set_type": "", "name": alone_name(two)},
    ]
    assert index_fix.pair(units, 1) == (0, "")
    assert index_fix.pair(units, 3) == (2, "")
