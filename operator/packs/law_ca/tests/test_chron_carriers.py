"""What the chronology's steps hand each other is structure code builds and code reads, never a text parsed back.

The class (2026-12-10): a packet's FILE header misread when a file name held a bracket (#4504), and a heading
menu joined by " / " misread when a firm heading held a slash (#4505). Neither value here is taken from those
two cases: a file name holding "=== ", brackets, quotes and a line separator (U+2028), and a firm heading
holding " | ", " / ", a colon and brackets, beside a facility whose name holds " | ". Each goes through the
whole kind (test_chron_odd_values.py), and each carrier round-trips exactly (here); on ordinary data every text a run is given, and every entry
the firm sees, is byte for byte what it was.

Every name, date and value is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from packs.law_ca.chronology import common, entry_parts as EP, pages as P
from packs.law_ca.chronology.facts import packet as PK, reading as RD, write as FW
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from packs.law_ca.tests.test_chron_odd_values import ODD_FACILITY, ODD_FILE, ODD_HEADING


def test_a_menu_is_a_json_list_and_a_reply_maps_onto_it_whole() -> None:
    hd = FW.Headings((ODD_HEADING, "Findings", "A: B", "[Plan]"))
    assert json.loads(hd.menu()) == list(hd.canon)
    for h in hd.canon:
        assert hd.canon_heading(h) == h and hd.canon_heading(f"  {h.upper()}: ") == h
    for half in ("Discharge", "Follow-up: Plan [as ordered]", "Return", "A", "B", "Plan"):
        assert hd.canon_heading(half) is None, half


# ---- the carriers round-trip exactly -------------------------------------------------------------------------


def _odd_packet() -> PK.Packet:
    lines = ("=== FILE: not a header (fileId x) ===", "[p.9] not a page mark", 'Said "fine" [sic].', "")
    blocks = (
        PK.Block(ODD_FILE, ODD_FILE, (), (PK.Page(3, lines), PK.Page(4, ("BP 120/80.",)))),
        PK.Block("plain.pdf", "plain.pdf", ("[addendum: lines plain.pdf adds to x p.1; the rest repeats it]",),
                 (PK.Page(1, ("Pulse 70.",)),)),
    )  # fmt: skip
    return PK.Packet(
        "[visit v001 | date of service 03/04/2025 | A | B | every print of this one visit follows]\n\n", blocks
    )


def test_a_packet_round_trips_through_its_json_and_code_reads_its_pages_from_the_structure() -> None:
    packet = _odd_packet()
    assert PK.Packet.from_json(json.loads(json.dumps(packet.to_json()))) == packet
    chunk = packet.whole()
    assert chunk.pages() == {ODD_FILE: {3, 4}, "plain.pdf": {1}}
    assert (
        chunk.page_texts()[(ODD_FILE, 3)] == "=== FILE: not a header (fileId x) ===\n[p.9] not a page mark\n"
        'Said "fine" [sic].'
    )
    text = packet.text()
    assert "\n\\=== FILE: not a header" in text and "\n\\[p.9] not a page mark" in text, "record lines escaped"
    assert " " not in text and f"=== FILE: {ODD_FILE.replace(chr(0x2028), ' ')} (fileId" in text
    for said in (ODD_FILE, ODD_FILE.replace(" ", " "), f" {ODD_FILE.replace(chr(0x2028), '  ')} "):
        assert chunk.resolve(said) == (ODD_FILE, ODD_FILE), repr(said)
    assert chunk.resolve("plain") is None and chunk.resolve('"Intake" [v2]') is None
    rows, bad = chunk.rows_of({"rows": [{"cat": "exam", "fact": "BP 120/80", "file": ODD_FILE.replace(" ", " "),
                                         "p": 4}, {"cat": "exam", "fact": "x", "file": ODD_FILE, "p": 9}]}, "p0")  # fmt: skip
    assert [(r.fact, r.cites) for r in rows] == [("BP 120/80", ((ODD_FILE, ODD_FILE, 4),))] and bad == 1


def test_an_entry_round_trips_and_its_citations_are_its_own_pages() -> None:
    hd = FW.Headings((ODD_HEADING, "Findings"))
    cites = {(ODD_FILE, 3), (ODD_FILE, 4), ("Report (2).pdf", 7)}
    parts = EP.Parts("03/04/2025", ODD_FACILITY, [EP.Section(ODD_HEADING, [EP.code_para("Pain 6/10.", cites)]),
                                                  EP.Section("Findings", [EP.code_para("BP 120/80.", {(ODD_FILE, 4)})])])  # fmt: skip
    assert EP.from_json(json.loads(json.dumps(EP.to_json(parts)))) == parts
    text = EP.render(parts)
    assert text.splitlines()[1] == f"{ODD_FACILITY} | {ODD_HEADING}"
    assert (
        parts.sections[0].paras[0].pages() == cites
        and EP.summary(parts) == f"{ODD_HEADING}\nPain 6/10.\nFindings\nBP 120/80."
    )
    read = EP.parse(text, hd, [ODD_FILE, "Report (2).pdf"])
    assert EP.render(read) == text, "a text read as parts prints back exactly"
    assert read.facility == ODD_FACILITY and [s.heading for s in read.sections] == [ODD_HEADING, "Findings"]
    assert [p.pages() for _, p in read.paragraphs()] == [cites, {(ODD_FILE, 4)}]
    assert EP.summary(read) == EP.summary(parts)


def test_a_file_page_key_round_trips_whatever_the_name_holds() -> None:
    for name in (ODD_FILE, "a#b#c.pdf", "#", "x # 12.pdf"):
        key = P.key(name, 12)
        assert (key.rpartition("#")[0], int(key.rpartition("#")[2])) == (name, 12)


# ---- on ordinary data, nothing a run reads and nothing the firm sees changes -----------------------------------


def test_on_ordinary_data_every_run_reads_the_text_the_old_reader_gave(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    step, _ = cs.run(ctx)
    assert step == "file"
    kept = json.loads(ctx.kept(ctx.results["visits"]["packets"]))
    for vid, packets in kept.items():
        for raw in packets:
            packet = PK.load(raw)
            text = packet.text()
            legacy = PK.Legacy(text)
            assert [c.text for c in packet.chunks()] == RD.chunks(text), vid
            assert [c.text for c in packet.chunks(1)] == RD.chunks(text, 1), vid
            for new, old in zip(packet.chunks(1), legacy.chunks(1), strict=True):
                assert new.page_texts() == old.page_texts() and new.pages() == old.pages()
            assert packet.care_text() == legacy.care_text()
    for vid, raw in ctx.results["check"]["entry_parts"].items():
        assert EP.render(EP.from_json(raw)) == ctx.results["check"]["entry_texts"][vid], vid


def test_a_task_that_kept_its_packets_and_entries_as_texts_runs_on_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job mid-run when this lands kept texts: the old reader reads them, and every request is the same."""
    (tmp_path / "fresh").mkdir()
    (tmp_path / "old").mkdir()
    fresh = vs.Ctx(tmp_path / "fresh")
    cs.run(fresh)
    old = vs.Ctx(tmp_path / "old")
    cs.run(old, until="visits")
    packets = json.loads(old.kept(old.results["visits"]["packets"]))
    texts = {vid: [PK.load(p).text() for p in ps] for vid, ps in packets.items()}
    old.results["visits"]["packets"] = common.ref(common.keep_json(old, "packets.json", texts), "packets.json")
    cs.run(old, until="revise")
    old.results["revise"].pop("entry_parts")
    step, _ = cs.run(old)
    assert step == "file"
    for key, given in fresh.given.items():
        assert old.given.get(key) == given, key
    assert old.results["check"]["rows"] == fresh.results["check"]["rows"]
