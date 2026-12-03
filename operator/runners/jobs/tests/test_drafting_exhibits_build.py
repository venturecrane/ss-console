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
from jobs.drafting import exhibit_index as xi, exhibit_plan as xp
from jobs.drafting.replay import compare, key as key_mod


def _built(tmp_path: Path, files: list[K.File] | None = None) -> tuple[K.Matter, list[dict], list[dict]]:
    from jobs.drafting import exhibits as X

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


def test_the_index_lists_exactly_the_documents_the_exhibits_hold_in_order(built):
    """Example 1: the exhibits and the Index line up one for one."""
    m, _rows, out = built
    plan = xp.load(m.data)
    assert plan is not None
    held = {b["letter"]: [str(d["id"]) for d in b["documents"]] for b in out}
    assert {k: v for k, v in _letters(plan).items() if v} == held
    text, rec = xi.write(K.PRODUCTION + K.CLOSE, plan)
    listed = {e["letter"]: list(e["files"]) for e in rec["listed"]}
    assert listed == {k: [m.files[i].name for i in v] for k, v in held.items()}
    assert "Inpatient chart.pdf" not in text and "Wage request packet.pdf" not in text


def test_a_document_with_no_kept_page_leaves_its_exhibit_and_the_index(built):
    """Example 2 (another person's chart) and a packet of a fax cover and an
    e-signed authorization: absent from both."""
    m, _rows, out = built
    plan = xp.load(m.data)
    assert plan is not None
    placed = {i for v in _letters(plan).values() for i in v}
    assert not placed & {"2", "8"}
    assert not {str(d["id"]) for b in out for d in b["documents"]} & {"2", "8"}


def test_an_exhibit_left_with_nothing_is_not_built_and_a_response_citing_it_is_a_finding(built):
    """Example 6: the wage file held only a fax cover and an e-signed authorization, so no Exhibit E."""
    m, _rows, out = built
    plan = xp.load(m.data)
    assert plan is not None and _letters(plan)["E"] == []
    assert "E" not in {b["letter"] for b in out}
    cites_e = K.PRODUCTION.replace(
        "Responding Party will produce Exhibit D.", "Responding Party will produce Exhibit E."
    )
    assert any("Exhibit E (WAGE LOSS) holds no document" in why for _n, why in xi.findings(cites_e, plan))


def test_an_objections_only_set_is_delivered_as_today(tmp_path):
    """Example 8: the decide step changes nothing for a set that produces nothing."""
    today = K.make(tmp_path / "today", K.main_files(), K.firm(build=None))
    plan_today = xp.load(today.data)
    m = K.make(tmp_path / "built", K.main_files())
    K.decided(m)
    plan_built = xp.load(m.data)
    assert plan_today is not None and plan_built is not None
    assert xi.write(K.OBJECTIONS + K.CLOSE, plan_built)[0] == xi.write(K.OBJECTIONS + K.CLOSE, plan_today)[0]
    assert xi.write(K.OBJECTIONS + K.CLOSE, plan_built)[0] == K.OBJECTIONS + K.CLOSE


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
    from jobs.drafting import exhibits as X

    m, _rows, out = built
    assert X.check(m.data, out) is None


@pytest.mark.parametrize("tamper", ["reorder", "drop_document", "page_count"])
def test_the_check_holds_the_exhibits_when_they_disagree_with_the_index(built, tamper):
    from jobs.drafting import exhibits as X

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
HAND = {**K.WANT, "A": [("1", [4, 5, 6, 12, 13]), ("3", [1, 2])]}


def _key(m: K.Matter) -> key_mod.Key:
    excluded = [
        {"sha256": m.sha["1"], "page": n, "class": c}
        for n, c in [(1, "cover"), (2, "request_letter"), (3, "authorization"),
                     (7, "vendor_index"), (8, "vendor_index"), (9, "blank"), (10, "other"), (11, "other")]
    ] + [{"sha256": m.sha["2"], "page": n, "class": "other"} for n in range(1, 6)]  # fmt: skip
    excluded += [{"sha256": m.sha["5"], "page": 1, "class": "request_letter"},
                 {"sha256": m.sha["5"], "page": 2, "class": "authorization"}]  # fmt: skip
    pages = [
        {"letter": letter, "documents": [{"sha256": m.sha[fid], "kept": kept} for fid, kept in docs],
         "excluded": excluded if letter == "A" else []}
        for letter, docs in HAND.items()
    ]  # fmt: skip
    return key_mod.parse({"served_sets": [{"type": "rfp", "set": "One"}], "exhibit_pages": pages})


def test_the_replay_scores_the_decided_pages_clean_against_the_key(built):
    m, rows, _out = built
    sec = compare.exhibit_pages(_key(m), rows)
    assert sec.status == "ok", sec.mismatches


def test_a_page_the_hand_left_out_kept_here_never_fails_the_matter(built):
    """The hand set is not matched page for page (lead, 2026-12-02): the firm's
    request letter the hand left out passes kept, named or not.
    FALSIFIER: the old pass line (c) failed it kept and not named."""
    m, rows, _out = built
    for decision in ("keep", "keep_named"):
        kept = [{**r, "decision": decision} if (r["id"], r["page"]) == ("1", 2) else r for r in rows]
        sec = compare.exhibit_pages(_key(m), kept)
        assert sec.status == "ok", (decision, sec.mismatches)


def test_a_hand_kept_page_left_out_and_listed_passes_and_is_printed(built):
    """Pass line (b): a client page left out but named for review is listed, so
    it never fails; the note prints it. FALSIFIER: the old line (b) failed it."""
    m, rows, _out = built
    listed = [{**r, "decision": "leave_out_named"} if (r["id"], r["page"]) == ("1", 4) else r for r in rows]
    sec = compare.exhibit_pages(_key(m), listed)
    assert sec.status == "ok", sec.mismatches
    assert any(f"{m.sha['1'][:12]} p.4: kept in the key, left out here and listed" in x for x in sec.notes)


def test_the_replay_fails_a_hand_kept_page_left_out_unless_it_is_a_listed_exception(built):
    """Pass line (b): a page the hand kept and code left out fails; listed as
    a narrow rule's measured exception in the key, it is printed instead."""
    m, rows, _out = built
    lost = [{**r, "decision": "leave_out", "kind": "cover"} if (r["id"], r["page"]) == ("1", 4) else r for r in rows]
    sec = compare.exhibit_pages(_key(m), lost)
    assert sec.mismatches == [f"(b) {m.sha['1'][:12]} p.4: kept in the key (Exhibit A), left out here as cover"]
    key = _key(m)
    key.exhibit_exceptions[(m.sha["1"], 4)] = "cover"
    sec = compare.exhibit_pages(key, lost)
    assert sec.status == "ok" and any("an exception of the cover rule" in x for x in sec.notes), sec.notes


def test_the_replay_fails_when_decide_keeps_every_page(built):
    """The instrument can fail: keep-all must be reported, naming another person's kept pages."""
    m, rows, _out = built
    keep_all = [{**r, "decision": "keep"} for r in rows]
    sec = compare.exhibit_pages(_key(m), keep_all)
    assert sec.status == "mismatch"
    assert any(m.sha["2"][:12] in x for x in sec.mismatches), sec.mismatches
    assert any(m.sha["1"][:12] in x and "10" in x for x in sec.mismatches), sec.mismatches


# ---- dark: no build key, nothing changes -------------------------------------------------------------


def test_without_the_build_switch_the_plan_and_the_index_are_byte_identical(tmp_path):
    from jobs.drafting import exhibits as X

    m = K.make(tmp_path, K.main_files(), K.firm(build=None))
    before_files = sorted(p.name for p in m.data.iterdir())
    before_plan = json.dumps(xp.load(m.data), sort_keys=True)
    before_index = xi.write(K.PRODUCTION + K.CLOSE, xp.load(m.data) or {})[0]
    assert X.run(m.data, K.firm(build=None), K.FACTS) is None
    assert X.run(m.data, K.firm(build=False), K.FACTS) is None
    assert sorted(p.name for p in m.data.iterdir()) == before_files
    assert json.dumps(xp.load(m.data), sort_keys=True) == before_plan
    assert xi.write(K.PRODUCTION + K.CLOSE, xp.load(m.data) or {})[0] == before_index
    assert "Inpatient chart.pdf" in before_index  # today's index still names it: the module is what changes that
