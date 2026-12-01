"""The exhibit build's own guards beyond the answer key (``jobs.drafting.exhibits``),
the replay stage and the workspace command. Every value is invented
(``exhibits_build_kit``)."""

from __future__ import annotations

import json
from pathlib import Path

import exhibits_build_kit as K
from jobs.drafting import exhibit_plan as xp, exhibits as X
from jobs.drafting.replay import compare, key as key_mod, real, stages as S


def _rows(tmp_path: Path, files: list[K.File], facts: dict | None = None) -> dict:
    return K.by_page(K.decided(K.make(tmp_path, files), facts=facts))


def _chart(pages: list) -> K.File:
    return K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", pages)


def test_a_heading_another_persons_page_carries_never_confirms_the_client(tmp_path):
    """The client's own heading also tops another person's page: a page with
    that heading and nothing else stays unconfirmed (kept and named)."""
    head = "VALLEY ORTHOPAEDICS CLINIC - OFFICE VISIT"
    stray = f"{head}\nPatient: {K.OTHER}   DOB: {K.OTHER_DOB}\nNursing note: the patient rested comfortably today.\n"
    bare = f"{head}\nFollow up visit. The patient reports improvement in neck pain and sleeps through the night.\n"
    rows = _rows(tmp_path, [_chart([K.record(1), stray, bare])])
    assert rows[("1", 2)]["whose"] == "other"
    assert rows[("1", 3)]["whose"] == "unconfirmed" and rows[("1", 3)]["decision"] == "keep_named"


def test_a_heading_shared_only_with_client_pages_confirms(tmp_path):
    bare = "VALLEY ORTHOPAEDICS CLINIC - OFFICE VISIT\nFollow up visit. The patient reports improvement.\n"
    rows = _rows(tmp_path, [_chart([K.record(1), bare])])
    assert rows[("1", 2)]["whose"] == "client" and rows[("1", 2)]["decision"] == "keep"


def test_a_record_number_on_both_kinds_of_page_proves_nothing(tmp_path):
    shared = "XR-40001"
    mine = K.record(1, mrn=shared)
    theirs = K.other_page(1).replace(K.OTHER_MRN, shared)
    only = f"RADIOLOGY ADDENDUM\nMRN: {shared}\nNo acute findings on the comparison study today.\n"
    rows = _rows(tmp_path, [_chart([mine, theirs, only])])
    assert rows[("1", 3)]["whose"] == "unconfirmed" and rows[("1", 3)]["decision"] == "keep_named"


def test_without_the_clients_birth_date_nothing_is_confirmed_by_it_and_nothing_is_left_out_for_it(tmp_path):
    facts = {k: v for k, v in K.FACTS.items() if k != "client_dob"}
    rows = _rows(tmp_path, [_chart([K.record(1), K.other_consent()])], facts)
    assert rows[("1", 1)]["decision"] == "keep_named"
    assert rows[("1", 2)]["whose"] == "unconfirmed" and rows[("1", 2)]["decision"] == "keep_named"


def test_a_word_file_is_left_out_and_named_never_built(tmp_path):
    f = K.File("1", "Narrative report.docx", "/Medical/Valley Ortho", "medical_records", blob=b"PK\x03\x04 invented")
    rows = _rows(tmp_path, [f])
    assert rows[("1", 1)]["decision"] == "leave_out_named"


def test_a_document_with_a_page_still_to_read_stays_in_its_exhibit(tmp_path):
    m = K.make(tmp_path, [_chart([K.SCANNED, K.SCANNED])])
    K.decided(m)
    plan = xp.load(m.data)
    assert plan is not None and [f["id"] for e in plan["exhibits"] for f in e["files"]] == ["1"]
    assert X.build(m.data, tmp_path / "out") == []


def test_the_build_switch_runs_the_whole_path(tmp_path):
    m = K.make(tmp_path, K.main_files())
    rec = X.run(m.data, K.firm(), K.FACTS)
    assert rec is not None and rec["hold"] is None
    assert {b["letter"] for b in rec["built"]} == set(K.WANT)
    assert (m.data / X.BUILT).is_file() and (m.data / xp.PAGE_MAP).is_file()


def test_a_missing_built_file_is_held(tmp_path):
    m = K.make(tmp_path, K.main_files())
    rec = X.run(m.data, K.firm(), K.FACTS)
    assert rec is not None
    Path(rec["built"][0]["path"]).unlink()
    assert str(X.check(m.data, rec["built"])).startswith("exhibit_hold")


def _saved(tmp_path: Path) -> K.Matter:
    m = K.make(tmp_path / "job", K.main_files())
    (m.data / "manifest.json").write_text("[]")
    (m.data / "facts.json").write_text(json.dumps(K.FACTS))
    return m


def test_the_replay_stage_decides_the_saved_pages_without_touching_the_saved_matter(tmp_path):
    m = _saved(tmp_path)
    before = sorted(p.name for p in m.data.iterdir())
    matter = S.Matter.at(m.data)
    work = tmp_path / "work"
    real.work_data(matter, work)
    scoped = {"record": json.loads((m.data / "scope.json").read_text())}
    rows = real.exhibit_pages(matter, work, scoped, K.firm())
    key = key_mod.parse({"served_sets": [{"type": "rfp", "set": "One"}], "exhibit_pages": [
        {"letter": "A", "documents": [{"sha256": m.sha["1"], "kept": [4, 5, 6, 12, 13]}],
         "excluded": [{"sha256": m.sha["2"], "page": n, "class": "other"} for n in range(1, 6)]}]})  # fmt: skip
    sec = compare.exhibit_pages(key, rows)
    assert sec.status == "mismatch"  # Desert Imaging and the other exhibits are kept but not in this short key
    assert not any(m.sha["2"][:12] in x for x in sec.mismatches) and not any(
        m.sha["1"][:12] in x for x in sec.mismatches
    )
    assert sorted(p.name for p in m.data.iterdir()) == before


def test_the_workspace_command_prints_counts_and_no_page_text(tmp_path, capsys):
    m = _saved(tmp_path)
    (tmp_path / "firm.yaml").write_text(json.dumps(K.firm()))
    assert X.main([str(m.data), "--firm", str(tmp_path / "firm.yaml"), "--work", str(tmp_path / "w")]) == 0
    out = capsys.readouterr().out
    a = json.loads(out.splitlines()[0])
    assert a["letter"] == "A" and a["documents"][0] == {"id": "1", "kept": "4-6, 12-13"}
    assert a["left_out"]["other"] == 7
    assert K.OTHER not in out and K.CLIENT not in out and "Patient" not in out
    assert not (m.data / xp.PAGE_MAP).exists()


# ---- reading is linear in the pages (defect 2, 2026-12-01: 1,531 pages took about 40 minutes) -----------


def _shared(tmp_path: Path, n: int) -> K.Matter:
    return K.make(tmp_path, [K.File("1", "Scanned records.pdf", "/Medical/X", "medical_records",
                                    blob=K.shared_scan_pdf(n))])  # fmt: skip


def test_reading_never_asks_a_page_for_its_image_list(tmp_path, monkeypatch):
    """``get_images`` and ``get_image_rects`` walk the page's whole resource
    dictionary; when every page shares one, that walk is as long as the file."""
    import pymupdf

    calls: list[str] = []
    for name in ("get_images", "get_image_rects", "get_image_info"):
        real_fn = getattr(pymupdf.Page, name)

        def spy(self, *a, _n=name, _f=real_fn, **k):
            calls.append(_n)
            return _f(self, *a, **k)

        monkeypatch.setattr(pymupdf.Page, name, spy)
    m = _shared(tmp_path, 40)
    calls.clear()
    rows = X.read_pages(m.data, K.firm(), K.FACTS)
    assert len(rows) == 40 and calls == []


def test_reading_time_grows_linearly_with_the_pages(tmp_path):
    """Four times the pages in under eight times the time (the quadratic took 15x)."""
    import time

    def secs(n: int) -> float:
        m = _shared(tmp_path / str(n), n)
        t = time.perf_counter()
        X.read_pages(m.data, K.firm(), K.FACTS)
        return time.perf_counter() - t

    secs(20)  # warm the imports
    small, large = secs(100), secs(400)
    assert large < 8 * small + 0.5, (small, large)


def test_the_one_page_picture_test_agrees_with_the_shared_one(tmp_path):
    """``exhibits._layers`` re-states ``readable.vision_pages`` per page without
    the image list; on an ordinary file the two pick the same pages."""
    from jobs.matter.readable import vision_pages

    short = "VALLEY ORTHOPAEDICS CLINIC\nFollow up in two weeks.\n"
    pages = [K.record(1), K.SCANNED, short, K.Stamped(short, 1), K.Stamped(K.record(2), 2), K.BLANK, K.garbled()]
    m = K.make(tmp_path, [_chart(pages)])
    layers = X._layers(m.paths["1"])  # pyright: ignore[reportPrivateUsage]
    assert layers is not None
    pictured = set(vision_pages(m.paths["1"], [(p["page"], p["text"]) for p in layers]))
    assert pictured == {2, 4}
    assert {p["page"] for p in layers if not p["usable"] and not p["blank"]} == {2, 4, 7}
    assert [p["page"] for p in layers if p["blank"]] == [6]
