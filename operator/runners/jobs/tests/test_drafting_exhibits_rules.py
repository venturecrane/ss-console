"""The exhibit build's own guards beyond the answer key (``jobs.drafting.exhibits``),
the replay stage and the workspace command. Every value is invented
(``exhibits_build_kit``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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
    rows = K.by_page(K.decided(K.make(tmp_path, [_chart([K.record(1), K.other_consent()])]), facts=facts, looks={}))
    assert rows[("1", 1)]["decision"] == "keep_named"
    assert rows[("1", 2)]["whose"] == "unconfirmed" and rows[("1", 2)]["decision"] == "keep_named"


def _word(tmp_path, monkeypatch, convert) -> dict:
    from jobs.drafting import page_limits

    monkeypatch.setattr(page_limits, "soffice", lambda: None if convert is None else "/bin/soffice")
    if convert is not None:
        monkeypatch.setattr(page_limits, "convert", convert)
    f = K.File("1", "Narrative report.docx", "/Medical/Valley Ortho", "medical_records", blob=b"PK\x03\x04 invented")
    return _rows(tmp_path, [f])


def test_a_word_file_is_converted_and_its_pages_kept(tmp_path, monkeypatch):
    """The hand kept all three Word files placed on the six matters, whole (2026-12-02)."""

    def convert(src: Path, out: Path) -> Path:
        (out / (src.stem + ".pdf")).write_bytes(K.pdf([K.record(1), K.record(2)]))
        return out / (src.stem + ".pdf")

    rows = _word(tmp_path, monkeypatch, convert)
    assert [rows[("1", n)]["decision"] for n in (1, 2)] == ["keep", "keep"]
    out = X.build(tmp_path / "data", tmp_path / "out")
    assert [(d["id"], list(d["pages"])) for b in out for d in b["documents"]] == [("1", [1, 2])]


@pytest.mark.parametrize("convert", [None, "fails"], ids=["no converter", "conversion fails"])
def test_a_word_file_the_job_cannot_convert_is_left_out_and_named_never_built(tmp_path, monkeypatch, convert):
    from jobs.drafting import page_limits

    def fails(_src: Path, _out: Path) -> Path:
        raise page_limits.Unmeasured("the PDF conversion failed (CalledProcessError)")

    rows = _word(tmp_path, monkeypatch, None if convert is None else fails)
    assert rows[("1", 1)]["decision"] == "leave_out_named" and rows[("1", 1)]["unbuildable"]


def test_word_conversions_stop_at_the_jobs_total_and_the_rest_are_named(tmp_path, monkeypatch):
    """Release re-read 2026-12-02: each conversion had its own limit and none
    in all, so twenty slow files could take an hour. Once the job's total is
    spent no conversion starts; the file is left out and named. FALSIFIER:
    without the total the converter is called and the file is kept."""
    from jobs.drafting import exhibit_word, page_limits

    calls: list[str] = []

    def convert(src: Path, out: Path) -> Path:
        calls.append(src.name)
        (out / (src.stem + ".pdf")).write_bytes(K.pdf([K.record(1)]))
        return out / (src.stem + ".pdf")

    spent = tmp_path / "data" / exhibit_word.DIR / exhibit_word.SPENT
    spent.parent.mkdir(parents=True)
    spent.write_text(str(page_limits.CONVERT_TOTAL_S))
    rows = _word(tmp_path, monkeypatch, convert)
    assert calls == [] and rows[("1", 1)]["decision"] == "leave_out_named" and rows[("1", 1)]["unbuildable"]


def test_each_conversion_adds_its_time_to_the_total(tmp_path, monkeypatch):
    from jobs.drafting import exhibit_word, page_limits

    def convert(src: Path, out: Path) -> Path:
        (out / (src.stem + ".pdf")).write_bytes(K.pdf([K.record(1)]))
        return out / (src.stem + ".pdf")

    _word(tmp_path, monkeypatch, convert)
    assert 0.0 < exhibit_word._spent(tmp_path / "data") < page_limits.CONVERT_TOTAL_S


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
    # Pages kept here that this short key holds in no exhibit never fail (lead, 2026-12-02).
    assert sec.status == "ok", sec.mismatches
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
    # No look here ($0): the two other-person pages inside the client's chart
    # are kept and named for it; the request letter is kept and named.
    assert a["letter"] == "A" and a["documents"][0] == {"id": "1", "kept": "2, 4-6, 10-13"}
    assert a["left_out"]["other"] == 5
    assert a["review_by"] == {"firm_paper": 3, "unconfirmed": 2}
    assert K.OTHER not in out and K.CLIENT not in out and "Patient" not in out
    assert not (m.data / xp.PAGE_MAP).exists()


# ---- reading is linear in the pages (defect 2, 2026-12-01: 1,531 pages took about 40 minutes) -----------


def _shared(tmp_path: Path, n: int) -> K.Matter:
    return K.make(tmp_path, [K.File("1", "Scanned records.pdf", "/Medical/X", "medical_records",
                                    blob=K.shared_scan_pdf(n))])  # fmt: skip


def _spy(monkeypatch) -> list[str]:
    """Every call of pymupdf's per-page image questions, by name."""
    import pymupdf

    calls: list[str] = []
    for name in ("get_images", "get_image_rects", "get_image_info"):
        real_fn = getattr(pymupdf.Page, name)

        def spy(self, *a, _n=name, _f=real_fn, **k):
            calls.append(_n)
            return _f(self, *a, **k)

        monkeypatch.setattr(pymupdf.Page, name, spy)
    return calls


@pytest.mark.parametrize("n", [40, 120])
def test_the_shared_readers_ask_for_a_shared_image_list_once(tmp_path, monkeypatch, n):
    """``get_images`` walks the page's whole image dictionary and
    ``get_image_rects`` decodes an image per call; when every page shares one
    dictionary both were as long as the file. ``record_layers`` and
    ``vision_pages`` (and so the exhibit read) ask for the shared list once,
    never ask where each image is, and ask a page where its pictures are drawn
    only when its cover decides, whatever the file's size."""
    calls = _spy(monkeypatch)
    m = _shared(tmp_path, n)
    calls.clear()
    rows = X.read_pages(m.data, K.firm(), K.FACTS)
    assert len(rows) == n
    assert calls.count("get_images") == 2  # one per open: record_layers, vision_pages
    assert "get_image_rects" not in calls and calls.count("get_image_info") <= n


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


#: What ``pdf.record_layers`` (image flags, one digit a page) and
#: ``readable.vision_pages`` answered on these files BEFORE the linear rewrite
#: (recorded 2026-12-01 from the code at c29b7cb0c). The rewrite must not move one page.
RECORDED = {
    "mixed": ("0101100101011001", [2, 4, 10, 12]),
    "shared": ("111111111111", [2, 4, 6, 8, 10, 12]),
    "cover": ("1111111111", [1, 6, 8, 9]),
}


@pytest.mark.parametrize("name", sorted(RECORDED))
def test_the_shared_readers_answer_as_before_page_by_page(tmp_path, name):
    from jobs.matter import pdf
    from jobs.matter.readable import vision_pages

    blob = {"mixed": lambda: K.pdf(K.mixed_pages(16)), "shared": lambda: K.shared_scan_pdf(12), "cover": K.cover_pdf}
    p = tmp_path / f"{name}.pdf"
    p.write_bytes(blob[name]())
    layers = pdf.record_layers(p)
    got = (
        "".join("1" if x["has_image"] else "0" for x in layers),
        vision_pages(p, [(x["page"], x["text"]) for x in layers]),
    )
    assert got == RECORDED[name]
    assert [x["text"] for x in layers] == K.page_texts(p)


def _replayed(tmp_path: Path, looks: dict[str, str]) -> dict[tuple[str, int], dict]:
    from jobs.drafting import exhibit_reads as R
    from jobs.stages import whose_page

    m = _saved(tmp_path)
    if looks:
        sha, model = whose_page.prompt_sha(), whose_page.DEFAULT_MODEL
        R._save(m.data / R.LOOKS, {f"{k}:{sha}:{model}": v for k, v in looks.items()})
    matter, work = S.Matter.at(m.data), tmp_path / "work"
    real.work_data(matter, work)
    rows = real.exhibit_pages(matter, work, {"record": json.loads((m.data / "scope.json").read_text())}, K.firm())
    return {(str(r["id"]), int(r["page"])): r for r in rows}


def test_the_replay_applies_the_looks_the_job_saved_at_no_cost(tmp_path):
    """Rehearsal 2 item 5 (2026-12-02): after one real job saves its reads and
    looks, the replay decides every page from them at $0. The ledger's page 2
    ties to no one; its saved look says it is another person's."""
    rows = _replayed(tmp_path, {"4:2": "other"})
    assert rows[("4", 2)]["whose"] == "other" and rows[("4", 2)]["decision"] == "leave_out_named"


def test_a_page_the_replay_has_no_saved_look_for_waits_never_decided_unlooked(tmp_path):
    """FALSIFIER: without the waiting mark the page is kept and named as if looked at."""
    rows = _replayed(tmp_path, {})
    assert rows[("4", 2)]["decision"] == "needs_read"


# ---- the neighbour rule (rehearsal 2, 2026-12-02) ----------------------------------------------


def _sig(named=True, mrns=(), pic=False, other_dob=False, conflict=False, client_dob=False, subject=None,
         relative=False, other_subject=False) -> dict:  # fmt: skip
    return {"named": named, "mrns": set(mrns), "pic": pic, "other_dob": other_dob, "conflict": conflict,
            "client_dob": client_dob, "head": "", "subject": named if subject is None else subject, "relative": relative,
            "other_subject": other_subject}  # fmt: skip


def _neigh(middle: dict, *, before=True, after=True, other_page: dict | None = None) -> str:
    from jobs.drafting import exhibit_pages_rules as P

    sig = {0: _sig(client_dob=before), 1: middle, 2: _sig(client_dob=after)}
    if other_page is not None:
        sig[3] = other_page
    rows = [{"id": "1", "page": i + 1} for i in range(len(sig))]
    P.whose(rows, sig)
    return rows[1]["whose"]


def test_a_page_naming_the_client_between_two_of_the_clients_pages_is_the_clients_with_no_look():
    assert _neigh(_sig()) == "client"


@pytest.mark.parametrize(
    "case",
    ["names no one", "a picture code did not read", "another record number", "no client page after",
     "no client page before", "another date of birth in the file", "another patient's name in the file",
     "the client is not the page's subject", "a relative or payer named", "another person is the page's subject"],
)  # fmt: skip
def test_the_neighbour_rule_leaves_the_page_to_the_look_when_any_condition_fails(case):
    """Each condition alone sends the page to the look."""
    got = {
        "names no one": lambda: _neigh(_sig(named=False)),
        "a picture code did not read": lambda: _neigh(_sig(pic=True)),
        "another record number": lambda: _neigh(_sig(mrns={"X9"})),
        "no client page after": lambda: _neigh(_sig(), after=False),
        "no client page before": lambda: _neigh(_sig(), before=False),
        "another date of birth in the file": lambda: _neigh(_sig(), other_page=_sig(other_dob=True, named=False)),
        "another patient's name in the file": lambda: _neigh(_sig(), other_page=_sig(conflict=True)),
        "the client is not the page's subject": lambda: _neigh(_sig(subject=False)),
        "a relative or payer named": lambda: _neigh(_sig(relative=True)),
        "another person is the page's subject": lambda: _neigh(_sig(other_subject=True)),
    }[case]()
    assert got == "unconfirmed"


@pytest.mark.parametrize(
    ("text", "mine", "other"),
    [
        ("Patient: Avery Testerman\nSeen today.", True, False),
        ("TESTERMAN, AVERY Q.\nSeen today.", True, False),
        ("Re: Avery Q. Testerman   DOB 03/14/1981\nSeen today.", True, False),
        ("Patient: Avery Testerman-Mullins\nSeen today.", False, True),
        ("Mullins-Testerman, Avery\nSeen today.", False, True),
        ("MULLINS, ROWAN\ncc: Avery Testerman\nSeen today.", False, True),
        ("PROGRESS NOTE\nReferred by: Avery Testerman\nSeen today.", False, False),
        ("PROGRESS NOTE\nAvery Testerman was seen walking.", False, False),
    ],
)  # fmt: skip
def test_the_client_counts_only_as_the_pages_own_subject_by_whole_name(text, mine, other):
    """Review round 9: a positive match on the page's subject line, with
    hyphen- and apostrophe-safe name ends; a name anywhere else is neither."""
    from jobs.drafting import exhibit_pages_rules as P

    assert P._subject(text, P._full_name({"Testerman"}, {"Avery"})) == (mine, other)


@pytest.mark.parametrize("line", ["cc: A", "Referred by A", "Responsible party: A", "Accompanied by A", "Guardian: A",
                                  "Son of A", "Wife: A"])  # fmt: skip
def test_the_second_guard_names_relatives_companions_and_copies(line):
    from jobs.drafting import exhibit_pages_rules as P

    assert P.NOT_SUBJECT.search(line)


@pytest.mark.parametrize("name", ["Avery Testerman IV", "Avery Testerman III", "Avery Testerman Jr."])
def test_a_generational_suffix_is_never_the_clients_surname(name):
    """FALSIFIER (2026-12-04): before the court words had one home this reader
    skipped "jr sr ii iii" but not "iv", so "Avery Testerman IV" read the
    surname as "IV", and a page saying "IV fluids" named the client."""
    from jobs.drafting import exhibit_pages_rules as P

    surnames, firsts, _dob = P.client({"client_name": name})
    assert surnames == {"Testerman"} and firsts == {"Avery"}
