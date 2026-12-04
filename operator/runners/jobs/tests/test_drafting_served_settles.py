"""The finder settles by code what the papers themselves decide (2026-12-03).

WHY. 8 of 58 drafting misses (2026-11-21 to 12-01) stopped at the step that
reads which set was served: ``served_ambiguous`` 5, ``served_scan`` 1,
``served_other_set`` 1, ``served_unnumbered`` 1. Where the paper itself
decides the answer, code now takes it from the paper, and keeps the hold only
where it genuinely cannot tell (a wrong served set is worse than a hold):

* a party, set number or date the read names off the page: the paper's own
  party line, the one set number it prints, no date (the listed date stands in);
* a read not in the closed shape: asked once more;
* a count the read could not check (it saw only part of the paper): the
  paper's own unbroken numbering, when it provably ends at the signature;
* two papers under one label: word-for-word the same requests are one set;
  else the one with a proof of service, served no earlier, is the set;
* a scanned discovery paper: transcribed before the read, as the transcription
  stage would anyway, then read as any other.

Every name, number and date is invented; the read is injected (no model).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_drafting_served_find import CLIENT, DEF, END, Fake, head, matter, rfp, run, srog, stop_of, values

from jobs.drafting import served, served_find, served_holds as holds


def _sets(jd: Path) -> list[dict]:
    return json.loads((jd / served.FILE).read_text())["sets"]


def _report(jd: Path) -> dict:
    return json.loads((jd / served_find.REPORT).read_text())


def _row(jd: Path, doc_id: str) -> dict:
    return next(r for r in _report(jd)["candidates"] if r.get("id") == doc_id)


def _drafted(jd: Path) -> list[served.ServedSet]:
    return [s for s in served.read(jd, [CLIENT]) if s.drafted_by == "operator"]


# ---- a value the read names off the page: the paper's own ------------------------------------


def test_an_asking_party_the_read_names_off_the_page_is_the_papers_own_party_line(tmp_path):
    """MUTATION: return the CHECK hold when the party is off the page and the set is held."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, propounding_party="Defendant OMEGA LLC")}))
    (s,) = _drafted(jd)
    assert s.propounding_party == f"Defendant {DEF}"  # the REQUESTING PARTY line, as printed
    assert _row(jd, "s1")["read_said"] == {"propounding_party": "Defendant OMEGA LLC"}


def test_a_responding_party_the_read_names_off_the_page_is_the_line_and_must_still_be_our_client(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, responding_party="Plaintiff G. EXAMPLE")}))
    assert _drafted(jd)[0].responding_party == "Plaintiff GAMMA EXAMPLE"
    # The paper's line names another party: held (never a default to our client).
    pages = srog(4)
    pages[0] = pages[0].replace("RESPONDING PARTY: Plaintiff GAMMA EXAMPLE", "RESPONDING PARTY: Defendant OMEGA LLC")
    data2, jd2 = matter(tmp_path / "b", [{"id": "s1", "name": "s.pdf", "pages": pages}])
    read = values("special_interrogatories", 4, responding_party="Plaintiff GAMMA EXAMPLE SR.")
    # The record names OMEGA LLC on the other side: its only set is not ours.
    fake = Fake({"SPECIAL": read})
    assert stop_of(lambda: _find(data2, jd2, fake, [CLIENT], ["Omega LLC"])) == "served_none"
    # A party the record does not name is no evidence either way: SMD checks it.
    data3, jd3 = matter(tmp_path / "c", [{"id": "s1", "name": "s.pdf", "pages": pages}])
    assert stop_of(lambda: run(data3, jd3, Fake({"SPECIAL": read}))) == "served_ambiguous"


def test_a_set_number_on_no_set_line_is_the_one_number_the_paper_prints(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, set_number=2)}))
    (s,) = _drafted(jd)
    assert s.set_number == 1 and _row(jd, "s1")["read_said"] == {"set_number": 2}


def test_a_set_number_the_paper_does_not_print_is_still_held(tmp_path):
    """No SET line and no set in the title: nothing on the paper settles the read's number."""
    first = srog(4)[0].replace(", SET ONE", "").replace("SET NO.: ONE\n", "")
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": [first, *srog(4)[1:]]}])
    read = values("special_interrogatories", 4, set_number=2)
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_ambiguous"


def test_a_date_served_the_paper_does_not_print_is_dropped_not_held(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, date="2026-09-09")}))
    assert len(_drafted(jd)) == 1
    row = _row(jd, "s1")
    assert row["values"]["date_served"] is None and row["read_said"] == {"date_served": "2026-09-09"}


# ---- a read out of shape: asked once more ------------------------------------------------------


class Twice(Fake):
    """The first answer per paper out of the closed shape, the next as given."""

    def ask(self, text: str) -> str:
        self.seen.append(text)
        return '{"not": "the closed shape"}' if len(self.seen) % 2 else json.dumps(next(iter(self.by_word.values())))


def test_a_read_out_of_its_closed_shape_is_asked_once_more(tmp_path):
    """MUTATION: one attempt in ``Reader.read`` and the set is held (READ)."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    fake = Twice({"SPECIAL": values("special_interrogatories", 4)})
    run(data, jd, fake)
    assert len(_drafted(jd)) == 1 and _report(jd)["reads"] == 2


# ---- a count the read could not check: the paper's own numbering --------------------------------


def _long(n: int = 30, per: int = 6, gap_page: bool = False, dated_at: int = 0) -> list[str]:
    """A special interrogatory set over many pages: the read sees the first three and the last."""
    body = [f"{i}. State example fact {i}.\nRESPONSE:\n" for i in range(1, n + 1)]
    if dated_at:
        body.insert(dated_at, "Dated: September 30, 2026\n")
    pages = ["SPECIAL INTERROGATORIES\n" + "".join(body[:per])]
    pages += ["".join(body[k : k + per]) for k in range(per, len(body), per)]
    if gap_page:
        pages.insert(3, "")
    return [head("SPECIAL INTERROGATORIES"), *pages, END]


def test_a_count_from_a_read_that_saw_part_of_the_paper_is_the_papers_own_unbroken_run(tmp_path):
    """MUTATION: drop ``_count_from_text`` and the set is held served_unnumbered."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _long()}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 12)}))
    (s,) = _drafted(jd)
    assert (s.request_count, s.first_number, s.last_number) == (30, 1, 30)
    assert _row(jd, "s1")["count_from_text"] == {"read": 12, "numbered": 30}


@pytest.mark.parametrize(
    "pages",
    [
        _long(gap_page=True),  # a page with no text could carry requests
        _long(dated_at=15),  # a "Dated" line inside the run: requests go on after it
    ],
    ids=["textless-page", "requests-after-the-end"],
)
def test_a_run_that_does_not_provably_end_keeps_the_hold(tmp_path, pages):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}])
    read = values("special_interrogatories", 12)
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_unnumbered"


def test_a_read_that_saw_every_page_and_disagrees_keeps_the_hold(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)}])
    read = values("special_interrogatories", 5)
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_unnumbered"


# ---- two papers under one label ----------------------------------------------------------------


def test_two_papers_with_the_same_requests_word_for_word_are_one_set(tmp_path):
    """The second carries no SET line, so the copies were not folded before the reads."""
    plain = srog(4)
    copy = [plain[0].replace("SET NO.: ONE\n", ""), *plain[1:]]
    docs = [{"id": "s1", "name": "a.pdf", "pages": plain},
            {"id": "s2", "name": "b.pdf", "pages": copy, "kind": "attachment"}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4)}))
    assert [s.source for s in _drafted(jd)] == ["s1"] and [s["source"] for s in _sets(jd)] == ["s1"]
    assert _row(jd, "s2")["verdict"] == "copy"


def _unproven(n: int) -> list[str]:
    """A set with a dated signature and no proof of service."""
    return [*srog(n)[:2], "Dated: October 1, 2026\nBETA EXAMPLE\n"]


def test_of_two_papers_under_one_label_the_one_with_a_proof_of_service_is_the_set(tmp_path):
    """MUTATION: drop the proof tie-break in ``settle_label`` and both are held (TWO)."""
    docs = [{"id": "s1", "name": "a.pdf", "pages": srog(5)}, {"id": "s2", "name": "b.pdf", "pages": _unproven(3)}]
    data, jd = matter(tmp_path, docs)
    reads = {"fact 5.": values("special_interrogatories", 5), "SPECIAL": values("special_interrogatories", 3)}
    run(data, jd, Fake(reads))
    assert [s.source for s in _drafted(jd)] == ["s1"]
    held = next(s for s in _sets(jd) if s["source"] == "s2")
    assert held["drafted_by"] == "smd" and held["held"] == holds.UNPROVEN.format(name="a.pdf")
    assert holds.reviewing(held["held"])  # the reply never says we are preparing responses to it


def test_the_paper_without_proof_listed_later_leaves_both_held(tmp_path):
    docs = [{"id": "s1", "name": "a.pdf", "pages": srog(5)},
            {"id": "s2", "name": "b.pdf", "pages": _unproven(3), "created": "2026-10-20T09:00:00"}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    fake = Fake({"fact 5.": values("special_interrogatories", 5),
                 "SPECIAL": values("special_interrogatories", 3, date=None)})  # fmt: skip
    assert stop_of(lambda: run(data, jd, fake)) == "served_ambiguous"


# ---- a scanned discovery paper: transcribed before the read -------------------------------------


def _scan_matter(tmp_path: Path) -> tuple[Path, Path]:
    scan = {"id": "x1", "name": "Def_SROGs-Set_One.pdf", "pages": ["", "", ""], "folder": "/Discovery"}
    return matter(tmp_path, [scan, {"id": "p1", "name": "p.pdf", "pages": rfp()}])


def _transcriber(data: Path, pages: list[str] | None, calls: list[list[str]], said: bool = True):
    def transcribe(ids: list[str]) -> bool:
        calls.append(list(ids))
        if pages is not None:
            for i in ids:
                body = "\n".join(f"[p.{n}] (machine transcription)\n{t}" for n, t in enumerate(pages, 1))
                (data / "text" / f"{i}.txt").write_text(body, encoding="utf-8")
        return said

    return transcribe


def _run_with(data: Path, jd: Path, fake: Fake, transcribe) -> None:
    reader = fake.reader()
    reader.transcribe = transcribe
    served_find.find(data, jd, "Please draft responses to the discovery.", reader, clients=[CLIENT])


READS = {"SPECIAL": values("special_interrogatories", 4),
         "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}  # fmt: skip


def test_a_scanned_served_set_is_transcribed_then_read_and_drafted(tmp_path):
    """MUTATION: skip ``_transcribed`` and the scan is held for SMD."""
    data, jd = _scan_matter(tmp_path)
    calls: list[list[str]] = []
    _run_with(data, jd, Fake(READS), _transcriber(data, srog(4), calls))
    assert calls == [["x1"]]
    assert sorted(s.source for s in _drafted(jd)) == ["p1", "x1"]


def test_a_scan_its_transcription_leaves_unreadable_is_still_held_never_dropped(tmp_path):
    data, jd = _scan_matter(tmp_path)
    _run_with(data, jd, Fake(READS), _transcriber(data, ["[transcription failed]"] * 3, []))
    held = next(s for s in _sets(jd) if s["source"] == "x1")
    assert held["drafted_by"] == "smd" and held["held"] == holds.SCAN
    data2, jd2 = _scan_matter(tmp_path / "b")
    _run_with(data2, jd2, Fake(READS), _transcriber(data2, None, [], said=False))  # nothing transcribed
    assert next(s for s in _sets(jd2) if s["source"] == "x1")["held"] == holds.SCAN


def test_scan_pages_counts_what_the_transcription_would_read(tmp_path):
    data = tmp_path
    rows = [{"id": "a", "transcribe": "all", "pages": 7, "source_path": "/x/a.pdf"},
            {"id": "b", "transcribe": [2, 3], "pages": 9, "source_path": "/x/b.pdf"},
            {"id": "c", "transcribe": [], "pages": 4, "source_path": "/x/c.pdf"},
            {"id": "d", "transcribe": "all", "pages": 5}]  # fmt: skip
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert served_find.scan_pages(data, ["a", "b", "c", "d"]) == 9
    assert served_find.scan_pages(data, ["c"]) == 0


def test_the_early_transcription_reads_only_the_named_papers_and_the_stage_never_pays_for_them_again(tmp_path):
    """The REAL ``transcribe.run`` through the REAL doorway and ledger, at $0 (a fake client)."""
    import pymupdf
    from test_transcribe_handwriting_field import Client

    from jobs.demand import transcribe
    from jobs.ledger import Ledger
    from jobs.llm import Doorway

    data = tmp_path / "data"
    data.mkdir()
    rows = []
    for rid in ("scan-a", "scan-b"):
        pdf = tmp_path / f"{rid}.pdf"
        doc = pymupdf.open()
        doc.new_page()
        doc.save(str(pdf))
        (data / f"{rid}.txt").write_text("[p.1]\n\x01\n", encoding="utf-8")
        rows.append({"id": rid, "name": f"{rid}.pdf", "source_path": str(pdf), "pages": 1, "transcribe": "all",
                     "text_path": str(data / f"{rid}.txt")})  # fmt: skip
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    client = Client("HANDWRITING: no\nSPECIAL INTERROGATORIES, SET ONE")
    door = Doorway(ledger=Ledger(data / "usage-ledger.jsonl"), client=client, log=lambda _m: None)
    transcribe.run(data, door, "claude-sonnet-5", lambda _m: None, 1, only=frozenset({"scan-a"}))
    early = (data / "scan-a.txt").read_text(encoding="utf-8")
    assert client.calls == 1 and "SPECIAL INTERROGATORIES" in early
    assert "\x01" in (data / "scan-b.txt").read_text(encoding="utf-8")  # not named: untouched
    assert not (data / "transcribed.json").exists()  # the full run writes it
    transcribe.run(data, door, "claude-sonnet-5", lambda _m: None, 1)
    assert client.calls == 2  # scan-b only: scan-a's page was checkpointed
    assert (data / "scan-a.txt").read_text(encoding="utf-8") == early
    assert json.loads((data / "transcribed.json").read_text()) == ["scan-a.pdf", "scan-b.pdf"]


def test_a_transcribed_page_mark_still_splits_the_paper_into_pages(tmp_path):
    data, _jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": ["x"]}])
    (data / "text" / "s1.txt").write_text("[p.1] (machine transcription)\nONE\n[p.2]\nTWO\n", encoding="utf-8")
    (d,) = served_find.docs(data)
    assert d.pages == {1: "ONE", 2: "TWO"}


# ---- review findings (2026-12-03): where a settlement could pick a wrong set ---------------------

ZETA = "Zeta Example"
BOTH = "RESPONDING PARTY: Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE"


def _to(pages: list[str], line: str) -> list[str]:
    return [pages[0].replace("RESPONDING PARTY: Plaintiff GAMMA EXAMPLE", line), *pages[1:]]


def _find(data: Path, jd: Path, fake: Fake, clients: list[str], others: list[str] | None = None) -> None:
    """``others``: the record's other side (the seat passes ``served_docs.other_side``, from caption.json)."""
    served_find.find(data, jd, "Please draft responses to the discovery.", fake.reader(), clients=clients,
                     other_side=others)  # fmt: skip


def test_a_read_count_above_the_papers_numbering_is_never_corrected_down(tmp_path):
    """A page missing from the file: the requests run 1-24, the read counts 30.
    MUTATION: drop the ``said > len(found)`` guard and the job drafts 24, leaving 6 unanswered."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _long(n=24)}])
    read = values("special_interrogatories", 30)
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_unnumbered"


@pytest.mark.parametrize("set_word", ["ONE", "TWO"])
def test_a_read_that_saw_the_start_and_counts_the_first_number_keeps_the_hold(tmp_path, set_word):
    """The 11-30 shape: the text numbers 25 to 30 over many pages and the read counts 25.
    Code cannot tell a later set's continued numbering from a file missing Nos. 1 to 24."""
    items = [f"{i}. State example fact {i} with its full wording.\nRESPONSE:\n" for i in range(25, 31)]
    pages = [
        head("SPECIAL INTERROGATORIES", set_word=set_word),
        "SPECIAL INTERROGATORIES\n" + items[0],
        *items[1:],
        END,
    ]
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}])
    read = values("special_interrogatories", 25, set_number=2 if set_word == "TWO" else 1)
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_unnumbered"


def test_a_job_where_every_set_names_another_responding_party_ends_no_served_set_found(tmp_path):
    """The 12-01 shape: nothing in the file was served on our client. No candidate is promoted,
    and the stop says no served set was found, not that one is ambiguous. Only on positive
    evidence: the line names the record's other side and nothing else (F2).
    MUTATION: drop the THEIRS branch in ``served_parties.check_parties`` and this is served_ambiguous;
    count an unknown line as THEIRS (``party_lines.line_sides``) and the second half is served_none."""
    pages = _to(srog(4), "RESPONDING PARTY: Defendant OMEGA LLC")
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}])
    read = values("special_interrogatories", 4, responding_party="Defendant OMEGA LLC")
    assert stop_of(lambda: _find(data, jd, Fake({"SPECIAL": read}), [CLIENT], ["Omega, LLC"])) == "served_none"
    assert not (jd / served.FILE).exists()  # no candidate promoted
    # The same line beside a word no record party covers ("OMEGA LLC and SIGMA TRUST"): SMD checks it.
    other = _to(srog(4), "RESPONDING PARTY: Defendants OMEGA LLC and SIGMA TRUST")
    data2, jd2 = matter(tmp_path / "b", [{"id": "s1", "name": "s.pdf", "pages": other}])
    got = stop_of(lambda: _find(data2, jd2, Fake({"SPECIAL": read}), [CLIENT], ["Omega LLC"]))
    assert got == "served_ambiguous"


@pytest.mark.parametrize("said", ["Plaintiff G. EXAMPLE", "GAMMA EXAMPLE"], ids=["read-off-page", "read-on-page"])
def test_a_responding_line_naming_our_client_beside_another_party_is_held(tmp_path, said):
    """One response cannot answer for two plaintiffs when one is not ours.
    MUTATION: let a JOINT line through ``served_parties.check_parties`` and the set drafts for both."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), BOTH)}])
    read = values("special_interrogatories", 4, responding_party=said)
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_ambiguous"


def test_a_responding_line_naming_only_our_clients_still_drafts(tmp_path):
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), BOTH)}])
    read = values("special_interrogatories", 4, responding_party="G. EXAMPLE")
    _find(data, jd, Fake({"SPECIAL": read}), [CLIENT, ZETA])
    (s,) = [s for s in _sets(jd) if s["drafted_by"] == "operator"]
    assert s["responding_party"] == "Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE"


def test_a_line_that_merely_contains_our_clients_name_is_not_ours():
    from jobs.drafting import served_page

    assert not served_page.ours("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT])
    assert served_page.ours("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT, ZETA])
    assert served_page.ours("Plaintiff GAMMA EXAMPLE", [CLIENT])
    assert not served_page.ours("", [CLIENT])


@pytest.mark.parametrize("set_line", [False, True], ids=["settled-at-the-label", "folded-before-the-read"])
def test_the_same_requests_to_two_co_plaintiffs_are_two_sets_never_a_copy(tmp_path, set_line):
    """Both co-plaintiffs are our clients: each set is drafted as its own unit, with its own
    label (the draft's title and file name, ``finish._names``).
    MUTATION: drop the responding party from ``one_label``'s key (or from ``_same_set``) and
    ZETA's set is marked a copy of GAMMA's, or both are held."""
    zeta = _to(srog(4), "RESPONDING PARTY: Plaintiff ZETA EXAMPLE")
    if not set_line:
        zeta[0] = zeta[0].replace("SET NO.: ONE\n", "")
    docs = [{"id": "s1", "name": "a.pdf", "pages": srog(4)}, {"id": "s2", "name": "b.pdf", "pages": zeta},
            {"id": "p1", "name": "p.pdf", "pages": rfp()}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    reads = {"DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19),
             "ZETA": values("special_interrogatories", 4, responding_party="Plaintiff ZETA EXAMPLE"),
             "SPECIAL": values("special_interrogatories", 4)}  # fmt: skip
    _find(data, jd, Fake(reads), [CLIENT, ZETA])
    assert not [r for r in _report(jd)["candidates"] if r.get("verdict") == "copy"]
    mine = served.read(jd, [CLIENT, ZETA])
    assert {s.source for s in mine if s.drafted_by == "operator"} == {"s1", "s2", "p1"}
    labels = [u["label"] for u in served.plan_units(mine) if u["variant"] == "special_interrogatories"]
    assert sorted(labels) == [
        "Responses to Special Interrogatories, Set One for Plaintiff GAMMA EXAMPLE",
        "Responses to Special Interrogatories, Set One for Plaintiff ZETA EXAMPLE",
    ]
    # A label no other set shares keeps its plain form.
    plain = {s.label for s in mine if s.set_type != "special_interrogatories"}
    assert {u["label"] for u in served.plan_units(mine) if u["variant"] != "special_interrogatories"} == plain


# ---- second review (2026-12-03): hold only on positive evidence of a non-client ----------------


@pytest.mark.parametrize(
    "line,client",
    [("Plaintiff GAMMA EXAMPLE, JR.", "Gamma Example Jr."), ("Plaintiff GAMMA EXAMPLE, JR.", CLIENT),
     ("Plaintiff, GAMMA EXAMPLE", CLIENT)],
    ids=["jr-client-jr", "jr-client-plain", "comma-after-role"],
)  # fmt: skip
def test_a_responding_line_with_a_suffix_or_a_comma_after_the_role_is_ours(tmp_path, line, client):
    """MUTATION: drop "jr" or "plaintiff" from ``party_words.LINE_FILLER`` and the line keeps a word
    no party covers: our client's set is held."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), "RESPONDING PARTY: " + line)}])
    _find(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, responding_party=line)}), [client])
    assert [s["source"] for s in _sets(jd) if s["drafted_by"] == "operator"] == ["s1"]


def test_our_own_response_with_a_suffix_on_its_responding_line_is_still_ours():
    """``served_find._response`` drops a response whose RESPONDING line is not ours."""
    from jobs.drafting import served_page

    from jobs.drafting.party_lines import names_client

    assert served_page.ours("Plaintiff GAMMA EXAMPLE, JR.", [CLIENT])
    assert served_page.ours("Plaintiff, GAMMA EXAMPLE", [CLIENT])
    # Beside a party the record does not name, the line is not ours alone (a set on it is held),
    # but a response on it still names our client, so it is never dropped as the other side's.
    assert not served_page.ours("Plaintiff GAMMA EXAMPLE, County of Example", [CLIENT])
    assert names_client("Plaintiff GAMMA EXAMPLE, County of Example", [CLIENT])


@pytest.mark.parametrize(
    "line", ["Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE, JR.", "Plaintiffs, GAMMA EXAMPLE and ZETA EXAMPLE"]
)
def test_a_suffix_or_a_comma_after_the_role_never_hides_a_second_party(line):
    """MUTATION: count a line as ours when any client is found (not every word covered, in
    ``party_lines.line_sides``) and our client's response is drafted for both."""
    from jobs.drafting import served_page

    assert not served_page.ours(line, [CLIENT])
    assert served_page.ours(line, [CLIENT, ZETA])


def test_a_responding_line_broken_over_two_lines_is_read_whole(tmp_path):
    """MUTATION: read only the first line of a party value and the set drafts for our client alone."""
    line = "RESPONDING PARTY: Plaintiffs GAMMA EXAMPLE and\nZETA EXAMPLE"
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), line)}])
    read = values("special_interrogatories", 4, responding_party="Plaintiff GAMMA EXAMPLE")
    assert stop_of(lambda: run(data, jd, Fake({"SPECIAL": read}))) == "served_ambiguous"


@pytest.mark.parametrize("said", ["", "G. Example"], ids=["empty", "initials"])
def test_a_drawn_form_with_no_printed_responding_line_is_never_nothing_served(tmp_path, said):
    """No positive evidence of a non-client: SMD checks it (served_ambiguous), never served_none;
    a read's guess at a drawn party never picks one of two clients.
    MUTATION: drop the guess guard in ``served_parties.form_parties`` and "G. Example" drafts for GAMMA."""
    from test_drafting_served_find import form

    other = values("form_interrogatories", 62, date=None, propounding_party="Delta Example Corporation",
                   responding_party=said)  # fmt: skip
    data, jd = matter(tmp_path, [{"id": "f1", "name": "Form Rogs.pdf", "pages": form()}])
    assert stop_of(lambda: _find(data, jd, Fake({"DISC-001": other}), [CLIENT, ZETA])) == "served_ambiguous"


def test_initials_on_the_printed_line_name_our_client_and_never_end_nothing_served(tmp_path):
    """An initial stands for a given name only when the record's other side is known; an initial
    that fits a client and an other-side party both is held (JOINT), never guessed; with no other
    side on record, "G. EXAMPLE" is no evidence of which Example, so it is held.
    MUTATION: drop the initial match in ``party_lines._run`` and the first set is held; allow
    initials with no other side (``line_sides``) and the third drafts."""
    line = "RESPONDING PARTY: Plaintiff G. EXAMPLE"
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), line)}])
    read = values("special_interrogatories", 4, responding_party="Plaintiff G. EXAMPLE")
    _find(data, jd, Fake({"SPECIAL": read}), [CLIENT], [DEF])
    assert [s["source"] for s in _sets(jd) if s["drafted_by"] == "operator"] == ["s1"]
    assert served.read(jd, [CLIENT], others=[DEF])  # served.json's own check agrees with the finder
    data2, jd2 = matter(tmp_path / "b", [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), line)}])
    got = stop_of(lambda: _find(data2, jd2, Fake({"SPECIAL": read}), [CLIENT], ["George Example"]))
    assert got == "served_ambiguous"
    data3, jd3 = matter(tmp_path / "c", [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), line)}])
    assert stop_of(lambda: _find(data3, jd3, Fake({"SPECIAL": read}), [CLIENT])) == "served_ambiguous"


# ---- the party line, read against the matter record (``party_lines``, 2026-12-03) -------------

MU = "Mu Example"
GAL_THROUGH = "Plaintiff MU EXAMPLE, a minor, by and through her Guardian ad Litem, GAMMA EXAMPLE"
GAL_FOR = "GAMMA EXAMPLE, Guardian ad Litem for MU EXAMPLE"


@pytest.mark.parametrize("line", [GAL_THROUGH, GAL_FOR], ids=["by-and-through", "guardian-for"])
@pytest.mark.parametrize("clients", [[MU], [MU, CLIENT]], ids=["minor-only", "minor-and-guardian"])
def test_a_minor_responding_through_a_guardian_ad_litem_is_ours(tmp_path, line, clients):
    """F4: the guardian's phrasing describes the minor's representative, never a second responding
    party, so the minor's set drafts whether the record lists the minor alone or both.
    MUTATION: drop either guardian pattern from ``party_words.LINE_DESCRIBES`` and the minor-only
    case is held (the guardian's name is a word no client covers)."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), "RESPONDING PARTY: " + line)}])
    _find(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, responding_party=line)}), clients)
    assert [s["source"] for s in _sets(jd) if s["drafted_by"] == "operator"] == ["s1"]


@pytest.mark.parametrize(
    "line,clients,others,side",
    [
        ("Plaintiff GAMMA EXAMPLE", [CLIENT], [], "ours"),
        ("Plaintiff EXAMPLE, GAMMA Q.", [CLIENT], [], "ours"),  # surname first, a middle initial
        ("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT, ZETA], [], "ours"),
        ("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT], [ZETA], "joint"),  # R1 on the record
        ("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT], [], "unknown"),  # R1 off the record
        ("Defendant DELTA EXAMPLE CORPORATION, a California corporation", [CLIENT], [DEF], "theirs"),
        ("Defendant OMEGA LLC", [CLIENT], [], "unknown"),  # F2: no record party, no evidence
        ("Defendant OMEGA LLC and DOES 1 through 20, inclusive", [CLIENT], ["Omega LLC"], "theirs"),
        ("Plaintiff", [CLIENT], [], "unknown"),
        ("Plaintiff J. D.", ["John D."], ["Acme"], "unknown"),  # initials alone never name a party
    ],
)  # fmt: skip
def test_line_sides_reads_a_party_line_against_the_record(line, clients, others, side):
    """MUTATION: make ``line_sides`` return OURS when any client is found (ignoring uncovered words)
    and the R1 off-record row reads ours; THEIRS on no party found and the F2 row reads theirs."""
    from jobs.drafting.party_lines import line_sides

    assert line_sides(line, clients, others) == side


def test_our_response_whose_line_names_our_client_beside_more_still_answers_its_set(tmp_path):
    """A response paper is the other side's only when its line names no client of ours.
    MUTATION: require the whole line to be ours (``served_page.ours``) in ``served_find._response``
    and our response is dropped as the other side's, so its served set is drafted again."""
    from test_drafting_served_find import THREE, response, three_docs

    mine = response("SPECIAL INTERROGATORIES", responding="Plaintiff GAMMA EXAMPLE, individually and as Trustee")
    data, jd = matter(tmp_path, [*three_docs(), {"id": "r1", "name": "Resp SROGs.pdf", "pages": mine,
                                                 "created": "2026-10-30T09:00:00"}])  # fmt: skip
    run(data, jd, Fake(THREE))
    assert [s.set_type for s in served.read(jd, [CLIENT])] == ["requests_for_production", "form_interrogatories"]


def test_a_two_line_responding_party_naming_the_other_side_is_held_never_drafted(tmp_path):
    """F5: the R1 line wrapped after "and", with the second plaintiff on the record's other side.
    MUTATION: drop the wrap join in ``served_page._value`` and the set drafts for GAMMA alone."""
    line = "RESPONDING PARTY: Plaintiffs GAMMA EXAMPLE and\nZETA EXAMPLE"
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), line)}])
    read = values("special_interrogatories", 4, responding_party="Plaintiff GAMMA EXAMPLE")
    assert stop_of(lambda: _find(data, jd, Fake({"SPECIAL": read}), [CLIENT], [ZETA])) == "served_ambiguous"


# ---- third review (2026-12-03): one test of ours, routine caption shapes, labels -----------------

JOHN = "John Doe"


@pytest.mark.parametrize(
    "client,line",
    [(JOHN, "Defendant J. DOE"), ("John Q. Doe", "Defendant DOE, JOHN Q."), ("John Q. Doe", "Defendant J. Q. DOE"),
     ("John Doe Jr.", "Defendant JOHN DOE"), ("Doe, John", "Defendant JOHN DOE"), (JOHN, "Defendant DOE JOHN")],
)  # fmt: skip
def test_a_set_the_finder_takes_as_ours_passes_served_jsons_own_check(tmp_path, client, line):
    """HIGH 1: the finder and ``served._ours`` decide by one test (``line_sides``), so a set the
    finder writes is never refused as not ours (``served_invalid``, the whole job failing).
    MUTATION: put ``parties.same`` back in ``served._ours`` and these raise served_invalid."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": _to(srog(4), "RESPONDING PARTY: " + line)}],
                      facts={"client_names": [client]})  # fmt: skip
    _find(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, responding_party=line)}), [client], [DEF])
    (s,) = served.read(jd, [client], others=[DEF])
    assert s.drafted_by == "operator" and s.responding_party == line


@pytest.mark.parametrize(
    "line,clients,others,side",
    [
        # HIGH 1: a surname is never an initial, and no initial stands without the other side known.
        ("Defendant JOHN D.", [JOHN], ["Acme Corp."], "unknown"),
        ("Defendant J. DOE", [JOHN], [], "unknown"),
        ("Defendant J. DOE", [JOHN], ["Jim Smith"], "ours"),
        # HIGH 2: routine role words and descriptions of our own client.
        ("Defendants and Cross-Complainants JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant/Cross-Complainant JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Cross-Defendant JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Intervenor JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE dba DOE PLUMBING", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE, individually and doing business as DOE PLUMBING", [JOHN], ["Acme"], "ours"),
        ("Plaintiff JANE DOE, an individual and as successor in interest to JOHN DOE, deceased",
         ["Jane Doe"], ["Acme"], "ours"),
        ("Defendant JOHN DOE, as Trustee of the DOE FAMILY TRUST", [JOHN], ["Acme"], "ours"),
        ("Real Party in Interest JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE erroneously sued as JON DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE, a.k.a. JACK DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE, also known as JACK DOE", [JOHN], ["Acme"], "ours"),
        # ...but the phrase stops at " and ": a second responding party after it is never swallowed.
        ("Defendants JOHN DOE dba DOE PLUMBING and JANE ROE", [JOHN], ["Acme"], "unknown"),
        # LOW: a client's name inside a longer other-side name is that party's.
        ("Defendant ACME HOLDINGS CORP.", ["Acme Corp."], ["Acme Holdings Corp."], "theirs"),
        ("Defendant JOHN DOE TRUCKING", [JOHN], ["John Doe Trucking"], "theirs"),
        ("Defendant JOHN DOE", [JOHN], ["John Doe Trucking"], "ours"),
        # A line ending on "and": its second party was never read.
        ("Defendants JOHN DOE and", [JOHN], ["Acme"], "unknown"),
    ],
)  # fmt: skip
def test_line_sides_on_the_third_reviews_shapes(line, clients, others, side):
    """MUTATION: drop a role word or a description from ``party_words`` (its row reads unknown),
    the surname rule or the no-other-side rule from ``party_lines._spans`` (a held row reads ours),
    the longest-match rule from ``party_lines._found`` (a LOW row reads joint), or the dangling
    "and" rule (the last row reads ours)."""
    from jobs.drafting.party_lines import line_sides

    assert line_sides(line, clients, others) == side


def test_a_wrapped_value_never_runs_into_the_next_label():
    """MED 3. MUTATION: drop the label check in ``served_page._value`` and the SET line joins the party."""
    from jobs.drafting.served_page import _value
    from jobs.drafting.served_slice import RESPONDING

    head = "PROPOUNDING PARTY: Plaintiff JANE ROE\nRESPONDING PARTY: Defendant JOHN DOE, an individual,\nSET NO.: ONE\n"
    assert _value(RESPONDING, head) == "Defendant JOHN DOE, an individual,"
    blank = "RESPONDING PARTY: Defendants JOHN DOE and\n\nSET NO.: ONE\n"
    assert _value(RESPONDING, blank) == "Defendants JOHN DOE and"
    assert (
        _value(RESPONDING, "RESPONDING PARTY: Defendants JOHN DOE and\nJANE DOE\n")
        == "Defendants JOHN DOE and JANE DOE"
    )


def test_a_drawn_forms_guess_counts_one_client_spelled_twice_as_one(tmp_path):
    """MED 4: facts name "Gamma Example" and the caption "Gamma Q. Example": one client, so the read's
    name for the drawn party is taken, not held as a pick between two.
    MUTATION: count ``len(clients)`` in ``served_parties.form_parties`` and the form is held."""
    from test_drafting_served_find import form

    both = [CLIENT, "Gamma Q. Example"]
    read = values("form_interrogatories", 62, date=None, propounding_party="Delta Example Corporation",
                  responding_party="Gamma Example")  # fmt: skip
    data, jd = matter(tmp_path, [{"id": "f1", "name": "Form Rogs.pdf", "pages": form()}], facts={"client_names": both})
    _find(data, jd, Fake({"DISC-001": read}), both)
    (s,) = _sets(jd)
    assert not s.get("held") and s["responding_party"] == "Gamma Example"


def test_a_drawn_forms_guess_among_two_clients_is_held(tmp_path):
    """The twin of MED 4: two different clients, and the read names one for a form whose fill-ins are
    drawn (the name is on no page): that is the read's pick between two, so the set is held.
    MUTATION: take the read's name whatever the count (``guess = False``) and it is answered as Gamma."""
    from test_drafting_served_find import form

    both = [CLIENT, "Omega R. Sample"]
    read = values("form_interrogatories", 62, date=None, propounding_party="Delta Example Corporation",
                  responding_party=CLIENT)  # fmt: skip
    data, jd = matter(tmp_path, [{"id": "f1", "name": "Form Rogs.pdf", "pages": form()}], facts={"client_names": both})
    assert stop_of(lambda: _find(data, jd, Fake({"DISC-001": read}), both)) == "served_ambiguous"


# ---- the same set served on two parties is two papers, never a copy (2026-12-03) ---------------
#
# The real miss (invented values here): the other side served one form set and one special set,
# word for word, on our client and on another party. Each of ours was marked a copy of the other
# party's twin and never read; the twin was then held as not ours. Which one survived turned on the
# file order alone (the production set's twin came second, so ours was kept).

OMEGA = "Plaintiff OMEGA SAMPLE"


def _forms(tmp_path: Path, ours_first: bool) -> list[dict]:
    from test_drafting_served_find import form

    docs = []
    for doc_id, name, marker in (("fo", "FRogs1.pdf", ""), ("ft", "FRogs1 to OMEGA.pdf", "SERVED ON OMEGA\n")):
        p = tmp_path / name
        p.write_bytes(b"invented form bytes " + name.encode())
        docs.append({"id": doc_id, "name": name, "path": str(p), "pages": [*form(), marker + END]})
    return docs if ours_first else docs[::-1]


@pytest.mark.parametrize("ours_first", [True, False], ids=["ours-first", "twin-first"])
def test_one_form_served_on_our_client_and_another_party_is_two_papers_whichever_comes_first(
    tmp_path, monkeypatch, ours_first
):
    """A form prints no responding line code can read, so its pixel read alone cannot make it a copy.
    MUTATION: let two unread responding parties match in ``served_fold._same_set`` and ours is a copy."""
    from jobs.drafting.forms import read_stage

    monkeypatch.setattr(read_stage, "pixel_read", lambda path: {"checked": ["1.1", "6.4"], "form_revision": "R1"})
    docs = [*_forms(tmp_path, ours_first), {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    data, jd = matter(tmp_path, docs)
    mine = {"set_type": "form_interrogatories", "set_number": 1, "propounding_party": "Delta Example Corporation",
            "responding_party": "Gamma Example", "request_count": 2, "date_served": None}  # fmt: skip
    reads = {"SERVED ON OMEGA": {**mine, "responding_party": "Omega Sample"}, "DISC-001": mine,
             "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}  # fmt: skip
    _find(data, jd, Fake(reads), [CLIENT], [OMEGA, DEF])
    assert not [r for r in _report(jd)["candidates"] if r.get("verdict") == "copy"]
    by = {s["source"]: s for s in _sets(jd)}
    assert not by["fo"].get("held") and by["ft"].get("held")  # ours answered; the twin is SMD's to check


@pytest.mark.parametrize("ours_first", [True, False], ids=["ours-first", "twin-first"])
def test_one_special_set_served_on_our_client_and_another_party_is_two_papers_whichever_comes_first(
    tmp_path, ours_first
):
    """MUTATION: drop the responding party from ``served_fold._same_set`` and ours is a copy of the twin."""
    docs = [{"id": "so", "name": "SRogs1.pdf", "pages": srog(4)},
            {"id": "st", "name": "SRogs1 to OMEGA.pdf", "pages": _to(srog(4), f"RESPONDING PARTY: {OMEGA}")}]  # fmt: skip
    data, jd = matter(tmp_path, docs if ours_first else docs[::-1])
    reads = {"OMEGA": values("special_interrogatories", 4, responding_party=OMEGA),
             "SPECIAL": values("special_interrogatories", 4)}  # fmt: skip
    _find(data, jd, Fake(reads), [CLIENT], [OMEGA, DEF])
    assert not [r for r in _report(jd)["candidates"] if r.get("verdict") == "copy"]
    assert [s.source for s in _drafted(jd)] == ["so"]


def test_a_paper_with_no_responding_line_code_can_read_is_never_a_copy():
    """Unread on either paper is no match (``served_fold._same_set``); one party read on both is."""
    from jobs.drafting import served_fold

    key = ("special_interrogatories", 1, "Defendant X", "1,2|a|b", "Plaintiff GAMMA EXAMPLE")
    assert served_fold._same_set(key, key)
    for a, b in (("", ""), ("", key[4]), (key[4], "")):
        assert not served_fold._same_set((*key[:4], a), (*key[:4], b))


# ---- a read that leaves a number empty is not a failed read (2026-12-03) -----------------------
#
# The same job held our special set with "the read did not return its values in the closed shape",
# twice: a read that left the set number or the count empty, or gave one as a word, failed whole,
# though the paper prints its SET line and numbers its own requests.


@pytest.mark.parametrize("count", [None, "twenty-one", "21"], ids=["null", "word", "string"])
@pytest.mark.parametrize("set_number", [None, "ONE"], ids=["no-set", "set-word"])
def test_a_text_set_read_with_no_count_or_set_number_takes_both_from_the_paper(tmp_path, count, set_number):
    """MUTATION: keep the old closed shape (a whole number or a failed read) in ``parse_values`` and the
    set is held as unread; or drop the None case in ``_count_from_text`` and it is held as unnumbered."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "SRogs1.pdf", "pages": srog(21)}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 21, set_number=set_number, request_count=count)}))
    (s,) = _drafted(jd)
    assert (s.set_number, s.request_count) == (1, 21) and served.numbering(s.request_text) == list(range(1, 22))
    assert _row(jd, "s1")["count_from_text"] == {"read": None, "numbered": 21}


def test_a_set_number_no_read_names_and_the_paper_prints_twice_is_held(tmp_path):
    """MUTATION: take the first printed number in ``served_parties.check_common`` and Set One is guessed."""
    pages = srog(4)
    pages[0] += "SET NO.: TWO\n"
    data, jd = matter(
        tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    )
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, set_number=None),
                        "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}))  # fmt: skip
    held = next(s for s in _sets(jd) if s["source"] == "s1")
    assert held["held"] == holds.CHECK


def test_a_count_no_read_gives_and_no_proven_end_is_held_never_guessed(tmp_path):
    """The run must provably end at the signature or proof of service: a paper with no end line is held.
    MUTATION: accept the numbering's own length without ``run_ends`` and four requests are guessed."""
    pages = srog(4)[:2]  # no signature, no proof of service
    data, jd = matter(
        tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    )
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, request_count=None),
                        "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}))  # fmt: skip
    held = next(s for s in _sets(jd) if s["source"] == "s1")
    assert held["held"] == holds.UNNUMBERED


# ---- one reader of the party lines, in every shape a caption prints (2026-12-03) ---------------
#
# The real miss (invented values here): the other side's production and special sets printed
# "PROPOUNDING PARTIES" and the party with no colon, beside "RESPONDING PARTY:" with one. The asking
# line was no line, so the paper classified as nothing, was held as a title only, and the job
# stopped with no set served. The production requests also sat under "DOCUMENT PRODUCTION", a
# heading the title list does not know, after numbered definitions.

_ASKS = {
    "colon": "PROPOUNDING PARTY: Defendant {d}\n",
    "parties-no-colon": "PROPOUNDING PARTIES   Defendant {d}\n",
    "party-next-line": "PROPOUNDING PARTIES\nDefendant {d}\n",
    "word-broken": "PROPOUNDING\nPARTY:   Defendant {d}\n",
    "party-slash-parties": "PROPOUNDING PARTY/PARTIES Defendant {d}\n",
    "mixed-case": "Propounding Party:  Defendant {d}\n",
}
_ANSWERS = {"colon": "RESPONDING PARTY: Plaintiff GAMMA EXAMPLE\n",
            "no-colon-next-line": "RESPONDING PARTIES\nPlaintiff GAMMA EXAMPLE\n"}  # fmt: skip
_KINDS = {
    "requests_for_production": ("REQUESTS FOR PRODUCTION OF DOCUMENTS", "DOCUMENT PRODUCTION", 35),
    "special_interrogatories": ("SPECIAL INTERROGATORIES", "SPECIAL INTERROGATORIES", 52),
}


def _lined(kind: str, ask: str, answer: str) -> list[str]:
    from test_drafting_served_find import CAPTION, bare

    title, heading, n = _KINDS[kind]
    first = CAPTION + f"DEFENDANT DELTA EXAMPLE CORPORATION'S {title}, SET ONE\n"
    first += _ASKS[ask].format(d=DEF) + _ANSWERS[answer] + "SET NO.: ONE\n"
    return [first, bare(heading, n), END]


@pytest.mark.parametrize("answer", list(_ANSWERS))
@pytest.mark.parametrize("ask", list(_ASKS))
@pytest.mark.parametrize("kind", list(_KINDS))
def test_a_party_line_in_any_caption_shape_is_a_served_set_on_our_client(tmp_path, kind, ask, answer):
    """MUTATION: put the colon back as required in ``served_slice._party_line`` (no colon-free
    branch) and the paper is no set; drop ``_whole_run`` and the production requests are read
    with the definitions."""
    from jobs.drafting import served_docs, served_page

    pages = _lined(kind, ask, answer)
    d = served_docs.Doc("s1", "x.pdf", "/Discovery", dict(enumerate(pages, 1)), "2026-10-01", "sha", ext=".pdf")
    assert served_page.classify(d) == ("served", kind)
    assert served_page._value(served_page._ASKING, d.first) == f"Defendant {DEF}"
    n = _KINDS[kind][2]
    data, jd = matter(tmp_path, [{"id": "s1", "name": "x.pdf", "pages": pages}])
    word = "SPECIAL" if kind == "special_interrogatories" else "PRODUCTION OF DOCUMENTS"
    run(data, jd, Fake({word: values(kind, n)}))
    (s,) = _drafted(jd)
    assert (s.set_type, s.propounding_party, s.request_count) == (kind, f"Defendant {DEF}", n)
    assert served.numbering(s.request_text) == list(range(1, n + 1))


def test_the_two_no_colon_sets_of_one_matter_are_both_found_never_served_other_set(tmp_path):
    """The real job's shape: both papers no-colon on the asking line, nothing else served."""
    docs = [{"id": "r1", "name": "RFP Set One.pdf", "pages": _lined("requests_for_production", "parties-no-colon", "colon")},
            {"id": "s1", "name": "SROG Set One.pdf", "pages": _lined("special_interrogatories", "parties-no-colon", "colon")}]  # fmt: skip
    data, jd = matter(tmp_path, docs)
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 52),
                        "PRODUCTION OF DOCUMENTS": values("requests_for_production", 35)}))  # fmt: skip
    assert sorted((s.source, s.request_count) for s in _drafted(jd)) == [("r1", 35), ("s1", 52)]


def _pleading(pages: list[str]) -> list[str]:
    """The pages on pleading paper as a text layer reads it (measured 2026-12-03 on the real sets):
    each line opens with its margin number, 1 to 28 down every page, a blank line is the number
    alone, and the "Dated" line prints with none."""
    lines = [ln for p in pages for ln in [*p.splitlines(), ""]]
    out = []
    for at in range(0, len(lines), 26):
        chunk = ["", *lines[at : at + 26], ""]
        chunk += [""] * (28 - len(chunk))
        out.append("\n".join(f"    {ln}" if ln.startswith("Dated") else f"{n:2d}          {ln}".rstrip()
                             for n, ln in enumerate(chunk, 1)))  # fmt: skip
    return out


@pytest.mark.parametrize("kind", list(_KINDS))
def test_a_set_on_pleading_paper_with_margin_numbers_on_each_line_is_found_and_sliced(tmp_path, kind):
    """The 201142 papers: "17   1.   Please produce ..." and "PROPOUNDING PARTIES  Defendant X".
    MUTATION: drop ``strip_page`` from ``served_docs._pages`` and no request number opens a line."""
    pages = _pleading(_lined(kind, "parties-no-colon", "colon"))
    assert pages[0].splitlines()[0].startswith(" 1") and len(pages) > 3
    data, jd = matter(tmp_path, [{"id": "s1", "name": "x.pdf", "pages": pages}])
    n = _KINDS[kind][2]
    word = "SPECIAL" if kind == "special_interrogatories" else "PRODUCTION OF DOCUMENTS"
    run(data, jd, Fake({word: values(kind, n)}))
    (s,) = _drafted(jd)
    assert (s.propounding_party, s.request_count) == (f"Defendant {DEF}", n)
    assert served.numbering(s.request_text) == list(range(1, n + 1))
    assert " 17 " not in s.request_text


def test_a_no_colon_party_label_in_prose_is_no_party_line():
    """A sentence that opens with the words is no line: only the capitals a caption prints, or a colon."""
    from jobs.drafting import served_page

    for prose in ("Responding Party shall answer each request.\n", "RESPONDING PARTY shall answer.\n"):
        assert served_page._value(served_page._RESPONDING, prose) == ""
    # Prose in capitals (review of #4365): a possessive, a comma, an upper-case verb.
    # MUTATION: let any no-colon capitals label be a line (``(?![ \t]*[a-z:])``) and each reads as one.
    for prose in ("RESPONDING PARTY'S ATTORNEYS OF RECORD AND AGENTS\n", "RESPONDING PARTY, OMEGA SAMPLE, AND AGENTS\n",
                  "RESPONDING PARTY SHALL ANSWER EACH INTERROGATORY\n"):  # fmt: skip
        assert served_page._value(served_page._RESPONDING, prose) == "", prose
    assert served_page._value(served_page._ASKING, "PROPOUNDING PARTY Defendant OMEGA\n") == "Defendant OMEGA"


def test_an_asking_line_that_names_no_party_of_the_record_never_stands_in_for_the_read(tmp_path):
    """The read's asking party is off the page and the paper's asking line names no party the
    record knows: held, never taken. MUTATION: drop the known-side check in ``check_parties``."""
    pages = srog(4, "PROPOUNDING")
    pages[0] = pages[0].replace(f"PROPOUNDING PARTY: Defendant {DEF}", "PROPOUNDING PARTY: Counsel of record")
    others = ["Defendant DELTA EXAMPLE CORPORATION"]
    data, jd = matter(
        tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    )
    reads = {"SPECIAL": values("special_interrogatories", 4, propounding_party="Defendant OMEGA LLC"),
             "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}  # fmt: skip
    _find(data, jd, Fake(reads), [CLIENT], others)
    assert next(s for s in _sets(jd) if s["source"] == "s1")["held"] == holds.CHECK


@pytest.mark.parametrize(
    "label", ["Set No.: One", "Case No. 24CV0001\nSET NO.: ONE", "Trial date none set\nSET NO.: ONE"]
)
def test_a_party_printed_beside_its_label_ending_in_a_comma_is_whole(tmp_path, label):
    """ "RESPONDING PARTY: Plaintiff, GAMMA EXAMPLE," then a mixed-case label line: the value stops at
    its own line (main drafted it). MUTATION: let a same-line value go on after a comma."""
    pages = srog(4)
    pages[0] = pages[0].replace("RESPONDING PARTY: Plaintiff GAMMA EXAMPLE\nSET NO.: ONE",
                                f"RESPONDING PARTY: Plaintiff, GAMMA EXAMPLE,\n{label}")  # fmt: skip
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}])
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 4, responding_party="Plaintiff, GAMMA EXAMPLE")}))
    (s,) = _drafted(jd)
    assert s.source == "s1"


def test_a_count_no_read_gives_never_settles_on_a_run_code_located_without_a_heading(tmp_path):
    """No heading the title list knows, and a sub-list "1. ... 2. ..." inside the last request is the
    one unbroken run to the end: the count is no count. MUTATION: let a located run settle a None count."""
    reqs = "".join(f"{i}. State example fact {i}.\n" for i in range(1, 21))
    body = (
        "DEFINITIONS\n1. YOU means plaintiff.\n2. INCIDENT means the collision.\n"
        + reqs
        + "1. the name;\n2. the address.\n"
    )
    pages = [srog(4)[0], body, END]
    data, jd = matter(
        tmp_path, [{"id": "s1", "name": "s.pdf", "pages": pages}, {"id": "p1", "name": "p.pdf", "pages": rfp()}]
    )
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 20, request_count=None),
                        "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}))  # fmt: skip
    assert next(s for s in _sets(jd) if s["source"] == "s1")["held"] == holds.UNNUMBERED
