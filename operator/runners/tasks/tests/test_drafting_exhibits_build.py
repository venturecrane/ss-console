"""The exhibit build, PR 1 ($0, dark): the built PDFs, the Index read through
``exhibit_plan.load``, the build-versus-index check, the falsifier, and the
dark path.

Names the builder fills in (besides those in ``test_drafting_exhibits_pages``):
``build(data, outdir)`` returns one record per exhibit it built
(``letter``, ``path``, ``pages``: the PDF's page count, ``documents``:
``[{"id", "pages": [kept source pages]}]`` in Index order) and builds nothing
for an exhibit with a page still ``needs_read``; ``check(data, built)`` is None
when the exhibits and the Index agree, else a reason starting ``exhibit_hold``;
``run(data, firm_data, facts)`` is the dark entry, None and no file written
unless ``response_scope.exhibits.build`` is true. The answer key gains
``exhibit_pages`` (``[{"letter", "documents": [{"sha256", "kept": [..]}],
"excluded": [{"sha256", "page", "class"}]}]``) and
``replay.compare.exhibit_pages(key, rows)`` scores decided rows against it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import exhibits_build_kit as K
from tasks.drafting import exhibit_plan as xp


def _built(tmp_path: Path, files: list[K.File] | None = None) -> tuple[K.Matter, list[dict], list[dict]]:
    from tasks.drafting import exhibits as X

    m = K.make(tmp_path, files if files is not None else K.main_files())
    rows = K.decided(m)
    return m, rows, X.build(m.data, tmp_path / "out")


@pytest.fixture
def built(tmp_path: Path) -> tuple[K.Matter, list[dict], list[dict]]:
    return _built(tmp_path)


def _letters(plan: dict) -> dict[str, list[str]]:
    return {e["letter"]: [str(f["id"]) for f in e["files"]] for e in plan["exhibits"]}


# ---- the built exhibit -------------------------------------------------------------------------------


def test_each_exhibit_is_a_cover_then_its_kept_pages_in_index_order(built):
    m, _rows, out = built
    assert {b["letter"]: [(str(d["id"]), list(d["pages"])) for d in b["documents"]] for b in out} == K.WANT
    for b in out:
        texts = K.page_texts(Path(b["path"]))
        kept = [(str(d["id"]), p) for d in b["documents"] for p in d["pages"]]
        assert len(texts) == b["pages"] == 1 + len(kept)
        assert f"EXHIBIT {b['letter']}" in K.norm(texts[0]).upper()
        for got, (fid, p) in zip(texts[1:], kept):
            assert K.norm(got) == K.norm(K.page_texts(m.paths[fid])[p - 1]), (b["letter"], fid, p)


def test_the_leading_paper_a_narrow_rule_names_is_out_and_the_firms_letter_is_kept(built):
    """Example 3 (keep by default, 2026-12-02): the fax cover, the e-signed
    authorization and the word index are not in Exhibit A; the firm's request
    letter is kept, first, and named for review."""
    m, rows, out = built
    a = next(b for b in out if b["letter"] == "A")
    first = K.page_texts(Path(a["path"]))[1]
    assert K.norm(first) == K.norm(K.page_texts(m.paths["1"])[1])
    assert K.by_page(rows)[("1", 2)]["decision"] == "keep_named"
    every = K.norm(" ".join(K.page_texts(Path(a["path"]))))
    assert "FAX COVER SHEET" not in every and "DocuSign Envelope ID" not in every and "WORD INDEX" not in every


def test_no_page_of_another_person_is_in_any_built_exhibit(built):
    _m, _rows, out = built
    every = " ".join(K.norm(t) for b in out for t in K.page_texts(Path(b["path"])))
    assert K.OTHER not in every and K.OTHER_DOB not in every and K.OTHER_MRN not in every


# ---- the Index reads through exhibit_plan.load ------------------------------------------------------


def test_a_document_with_no_kept_page_leaves_its_exhibit_and_the_index(built):
    """Example 2 (another person's chart) and a packet of a fax cover and an
    e-signed authorization: absent from both."""
    m, _rows, out = built
    plan = xp.load(m.data)
    assert plan is not None
    placed = {i for v in _letters(plan).values() for i in v}
    assert not placed & {"2", "8"}
    assert not {str(d["id"]) for b in out for d in b["documents"]} & {"2", "8"}


def test_a_firm_never_row_still_excludes(built):
    m, _rows, out = built
    plan = xp.load(m.data)
    assert plan is not None
    assert {f["id"]: f["reason"] for f in plan["left_out"]}.get("6") == "an insurance letter"
    assert "6" not in {str(d["id"]) for b in out for d in b["documents"]}


# ---- a page still needing a read: nothing built for that exhibit -------------------------------------


def test_an_exhibit_with_a_page_needing_a_read_is_not_built_and_the_others_are(tmp_path):
    files = [
        K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records",
               [K.record(1), K.SCANNED, K.record(2)]),
        K.File("4", "Valley Ortho ledger.pdf", "/Medical/Valley Ortho", "billing", [K.record(9)]),
        K.File("9", "scene photo 1.jpg", "/Photos", "photographs", blob=K.jpg()),
    ]  # fmt: skip
    _m, _rows, out = _built(tmp_path, files)
    assert {b["letter"] for b in out} == {"B"}


# ---- the build-versus-index check ---------------------------------------------------------------------


def test_the_check_passes_when_the_exhibits_and_the_index_agree(built):
    from tasks.drafting import exhibits as X

    m, _rows, out = built
    assert X.check(m.data, out) is None


@pytest.mark.parametrize("tamper", ["reorder", "drop_document", "page_count"])
def test_the_check_holds_the_exhibits_when_they_disagree_with_the_index(built, tamper):
    from tasks.drafting import exhibits as X

    m, _rows, out = built
    bad = json.loads(json.dumps(out))
    a = next(b for b in bad if b["letter"] == "A")
    if tamper == "reorder":
        a["documents"].reverse()
    elif tamper == "drop_document":
        a["documents"].pop()
    else:
        a["documents"][0]["pages"].pop()
    got = X.check(m.data, bad)
    assert isinstance(got, str) and got.startswith("exhibit_hold"), got


# ---- the falsifier: the replay must fail on keep-all -----------------------------------------------


#: The hand-corrected set: the firm's request letters and the wide
#: authorization left out, which code keeps and names (pass line (c)).


# ---- dark: no build key, nothing changes -------------------------------------------------------------
