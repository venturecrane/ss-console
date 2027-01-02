"""A visit's pages read as fact rows (``facts.reading``, ``facts.visit``), at $0.

What it proves: a packet is read in chunks of at most 12 pages, each opening with the visit line and its
FILE header; a reply's row on a page its chunk does not show is dropped and counted; a chunk whose every
row was dropped runs once more; the gap run sees the rows found so far; a packet's fact rows come before its
gap rows; the visit's rows are merged and numbered; a visit with no row is held, sent to prose or listed.
Ported from the chunk and row cases of the old route's ``runners/tasks/tests/test_visit_fact_list.py``.

Every name, word and number here is invented.
"""

from __future__ import annotations

import json
import re
from typing import Any

from packs.law_ca.chronology.facts import reading as RD, visit as NV

#: A row's canonical key.
KEY = ("concept", "site", "side", "status", "value", "when")

HEAD = "[visit v001 | date of service 03/04/2025 | Northgate Clinic | every print of this one visit follows]"


def packet(files: dict[str, list[int]]) -> str:
    body = [HEAD]
    for n, (name, pages) in enumerate(files.items(), 1):
        body.append(f"=== FILE: {name} (fileId f{n}) ===")
        body += [f"[p.{p}]\nTenderness over the trapezius on page {p}." for p in pages]
    return "\n".join(body) + "\n"


def row(fact: str, file: str, p: int, cat: str = "exam", **key: Any) -> dict[str, Any]:
    return {"cat": cat, "fact": fact, "neg": False, "file": file, "p": p, **key}


def test_a_thirty_page_packet_is_read_in_three_chunks_each_with_its_header() -> None:
    got = RD.chunks(packet({"a.pdf": list(range(1, 31))}))
    assert [len(re.findall(r"(?m)^\[p\.\d+\]", c)) for c in got] == [12, 12, 6]
    assert all(c.startswith(HEAD) and "=== FILE: a.pdf (fileId f1) ===" in c for c in got)
    assert RD.chunks(packet({"a.pdf": list(range(1, 31))}), 0) == [packet({"a.pdf": list(range(1, 31))})]
    assert RD.chunks(packet({"a.pdf": [1, 2]})) == [packet({"a.pdf": [1, 2]})], "a packet that fits is itself"


def test_a_chunk_that_starts_inside_a_file_repeats_its_header_and_never_cuts_a_page() -> None:
    got = RD.chunks(packet({"a.pdf": list(range(1, 11)), "b.pdf": [1, 2, 3, 4]}))
    assert len(got) == 2 and "=== FILE: b.pdf (fileId f2) ===\n[p.1]" in got[0] and got[1].count("=== FILE:") == 1
    assert "[p.3]\nTenderness over the trapezius on page 3." in got[1]


def test_a_row_on_a_page_its_chunk_does_not_show_is_dropped_and_counted() -> None:
    chunk = RD.chunks(packet({"a.pdf": list(range(1, 31))}))[0]
    kept, dropped = RD.on_pages([row("neck pain", "a.pdf", 1), row("deltoid spasm", "a.pdf", 20)], chunk)
    assert [r["fact"] for r in kept] == ["neck pain"] and dropped == 1


def test_a_chunk_whose_every_row_was_dropped_runs_once_more() -> None:
    chunk = packet({"a.pdf": [1]})
    assert NV.again({"rows": [row("neck pain", "a.pdf", 9), {"cat": "nope"}]}, chunk)
    assert not NV.again({"rows": [row("neck pain", "a.pdf", 1), row("x", "a.pdf", 9)]}, chunk), "one row kept"
    assert not NV.again({"rows": []}, chunk), "an empty reply is a valid answer: nothing medical on the pages"
    assert "Read again" in NV.AGAIN_NOTE


def test_the_gap_run_sees_the_pages_and_the_rows_found_so_far() -> None:
    chunk = packet({"a.pdf": [1, 2]})
    text = NV.gap_input(chunk, {"rows": [row("neck pain", "a.pdf", 1, "complaint"), row("x", "a.pdf", 9)]}, 2)
    pages, listed = text.split("[rows already listed from these pages; return only facts none of them states]\n")
    assert pages.rstrip() == chunk.rstrip()
    assert json.loads(listed) == [{"id": "c2.1", "cat": "complaint", "fact": "neck pain"}], "the dropped row is not"


def test_a_packets_rows_put_every_chunks_fact_rows_before_its_gap_rows() -> None:
    text = packet({"a.pdf": list(range(1, 15))})
    one, two = RD.chunks(text)
    chunks = [
        NV.Chunk(one, {"rows": [row("neck pain", "a.pdf", 1, "complaint")], "codes": ["S13.4XXA"]},
                 {"rows": [row("paraspinal tenderness", "a.pdf", 2)]}),
        NV.Chunk(two, {"rows": [row("trapezius spasm", "a.pdf", 13), row("off", "a.pdf", 1)]}, None),
    ]  # fmt: skip
    got = NV.packet_rows(text, chunks, "p1")
    assert [r.fact for r in got.rows] == ["neck pain", "trapezius spasm", "paraspinal tenderness"]
    assert [r.id for r in got.rows] == ["p1.1", "p1.2", "p1.3"] and got.unparsed == 1 and got.gap == 1
    assert got.lists["codes"] == ["S13.4XXA"] and got.rows[1].cites == (("f1", "a.pdf", 13),)


def test_the_visits_rows_are_merged_and_numbered() -> None:
    a = packet({"a.pdf": [1]})
    b = packet({"b.pdf": [4]})
    first = NV.packet_rows(a, [NV.Chunk(a, {"rows": [row("cervical strain", "a.pdf", 1, "impression")]})], "p1")
    second = NV.packet_rows(b, [NV.Chunk(b, {"rows": [row("Final diagnosis: cervical strain", "b.pdf", 4, "history"),
                                                       row("BP 124/88", "b.pdf", 4, "vital")]})], "p2")  # fmt: skip
    rows, stats = NV.visit_rows([first, second])
    assert [(r.id, r.fact) for r in rows] == [("R1", "cervical strain"), ("R2", "BP 124/88")]
    assert rows[0].cites == (("f1", "a.pdf", 1), ("f1", "b.pdf", 4)), "the second print's page kept"
    assert stats["rows_in"] == 3 and stats["rows_out"] == 2 and stats["unparsed"] == 0


def test_a_row_carries_its_canonical_key_and_a_missing_or_unknown_field_reads_empty() -> None:
    text = packet({"a.pdf": [1]})
    reply = {"rows": [row("Advil 400 mg", "a.pdf", 1, "medication", concept=" Ibuprofen ", side="upper",
                          status="given", value="400 mg", when="09:30"), row("neck pain", "a.pdf", 1, "complaint")]}  # fmt: skip
    rows, bad = RD.rows_of(reply, text, "p1")
    assert bad == 0
    assert {k: getattr(rows[0], k) for k in KEY} == {"concept": "ibuprofen", "site": "", "side": "", "status": "given",
                                      "value": "400 mg", "when": "09:30"}  # fmt: skip
    assert {k: getattr(rows[1], k) for k in KEY} == dict.fromkeys(KEY, "")


def test_a_reply_that_is_not_the_shape_is_not_valid() -> None:
    assert RD.valid({"rows": "x"}) is None and RD.valid("rows") is None
    assert RD.valid([row("neck pain", "a.pdf", 1)]) == {"rows": [row("neck pain", "a.pdf", 1)], "codes": [],
                                                       "billing": [], "conflicts": [], "left_out": []}  # fmt: skip


def test_a_visit_with_no_row_is_held_sent_to_prose_or_listed() -> None:
    assert NV.no_row(unparsed=2, care=False) == NV.PROSE
    assert NV.no_row(unparsed=0, care=True) == NV.PROSE
    assert NV.no_row(unparsed=0, care=False) == NV.NO_FACT


def test_a_rows_category_is_one_of_nine_or_a_named_synonym_of_one() -> None:
    text = packet({"a.pdf": [1]})
    cats = ["history", "complaint", "exam", "vital", "result", "impression", "medication", "treatment", "plan"]
    synonyms = {"hpi": "history", "allergy": "history", "allergies": "history", "symptom": "complaint",
                "symptoms": "complaint", "ros": "complaint", "examination": "exam", "vitals": "vital",
                "results": "result", "lab": "result", "imaging": "result", "diagnosis": "impression",
                "assessment": "impression", "medications": "medication", "procedure": "treatment",
                "instructions": "plan", "follow-up": "plan"}  # fmt: skip
    names = cats + list(synonyms) + ["Vital ", "other", ""]
    rows, bad = RD.rows_of({"rows": [row(f"fact {n}", "a.pdf", 1, c) for n, c in enumerate(names)]}, text, "p1")
    assert [x.cat for x in rows] == cats + list(synonyms.values()) + ["vital"] and bad == 2


def named_packet(files: dict[str, list[int]]) -> str:
    """A packet as the chronology kind renders it (``visit_steps.render``): each header's fileId is the file name."""
    body = [HEAD]
    for name, pages in files.items():
        body.append(f"=== FILE: {name} (fileId {name}) ===")
        body += [f"[p.{p}]\nTenderness over the trapezius on page {p}." for p in pages]
    return "\n".join(body) + "\n"


#: A download's copy suffix, as firm file names often carry it.
BRACKETED = "Spine Consult 2-11-25 (1).pdf"


def test_a_file_whose_name_has_a_bracket_keeps_its_header_and_pages() -> None:
    text = named_packet({"a.pdf": [1], BRACKETED: [3, 4]})
    assert RD.headers(text)[1] == (f"=== FILE: {BRACKETED} (fileId {BRACKETED}) ===", BRACKETED, BRACKETED)
    assert RD.pages(text) == {"a.pdf": {1}, BRACKETED: {3, 4}}
    assert RD.page_texts(text)[(BRACKETED, 4)] == "Tenderness over the trapezius on page 4."


def test_rows_citing_a_file_whose_name_has_a_bracket_parse() -> None:
    text = named_packet({BRACKETED: [3, 4]})
    reply = {"rows": [row("neck pain", BRACKETED, 3, "complaint"), row("trapezius spasm", BRACKETED, 4)]}
    rows, bad = RD.rows_of(reply, text, "p1")
    assert bad == 0 and [r.cites for r in rows] == [((BRACKETED, BRACKETED, 3),), ((BRACKETED, BRACKETED, 4),)]
    kept, dropped = RD.on_pages([row("neck pain", BRACKETED, 4), row("off", BRACKETED, 9)], text)
    assert [r["fact"] for r in kept] == ["neck pain"] and dropped == 1


def test_a_file_whose_name_has_a_bracket_is_chunked_as_a_plain_name_is() -> None:
    rename = {"a.pdf": "a (1).pdf", "b.pdf": "b (2).pdf"}
    plain = RD.chunks(named_packet({"a.pdf": list(range(1, 11)), "b.pdf": list(range(1, 9))}))
    odd = RD.chunks(named_packet({rename["a.pdf"]: list(range(1, 11)), rename["b.pdf"]: list(range(1, 9))}))
    assert len(plain) == 2 and [re.sub(r"[ab]\.pdf", lambda m: rename[m.group(0)], c) for c in plain] == odd
    assert odd[1].startswith(HEAD) and odd[1].count("=== FILE: b (2).pdf (fileId b (2).pdf) ===") == 1
