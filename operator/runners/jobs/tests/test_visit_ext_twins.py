"""A unit file whose name already ends in its extension (an email attachment
row: name "scan.pdf", ext ".pdf") is spelled two ways: ``exhibit_map.json``
keys it "scan.pdf.pdf" (``assemble``: name joined to ext), while its packet,
``visits.json`` and the entries spell it "scan.pdf" (``filing.full_name``), the
very name the exhibit map gives its near twin (name "scan", ext ".pdf").
``visit_check`` numbers a packet's pages by the file id in its FILE header, so
the visit's pages, a repair's citations and the coverage gate all name the
right exhibit. Every file, name and date here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import test_visit_relation as VR

from jobs.medchron.visits import cut as CUT, layout as LY, packets as PK, record as REC
from jobs.stages import coverage, visit_check as VC

FILES = [{"id": "att-1", "name": "scan.pdf", "ext": ".pdf"}, {"id": "doc-2", "name": "scan", "ext": ".pdf"}]
TEXT = {
    "att-1": VR.doc(VR.page(VR.CLINIC, "09/10/2025", "Chief complaint: neck pain.", "Blood pressure 128/84.")),
    "doc-2": VR.doc(VR.page(VR.SPINE, "10/02/2025", "Chief complaint: low back pain.", "Pulse 77.")),
}
#: As ``assemble`` writes it: name + ext, so the attachment's key doubles its extension.
EXHIBIT = {"scan.pdf.pdf": 1, "scan.pdf": 2}


def _run(tmp_path: Path) -> tuple[Path, dict]:
    slug, unit = tmp_path / "matter", "u1"
    (slug / "units").mkdir(parents=True)
    (slug / "units" / f"{unit}.json").write_text(json.dumps(FILES), encoding="utf-8")
    d = slug / "runs" / unit
    d.mkdir(parents=True)
    rows = {("scan.pdf", 1): {"dates": [{"d": "09/10/2025", "r": "service"}], "facility": VR.CLINIC}}
    c = CUT.cut(FILES, read=lambda f: TEXT[f["id"]], labels=VR.Rows(rows))
    rec = REC.write(d, c, PK.build(c, 128000), PK.packet_chars(128000))
    (d / "exhibit_map.json").write_text(json.dumps(EXHIBIT), encoding="utf-8")
    return d, rec


def test_both_files_are_spelled_alike_in_the_packets_and_apart_in_the_exhibit_map(tmp_path):
    d, rec = _run(tmp_path)
    kept = {w["file_id"]: w["file"] for v in rec["visits"] for w in v["kept"]}
    assert kept == {"att-1": "scan.pdf", "doc-2": "scan.pdf"}, kept
    assert VC.exhibit_ids(d, EXHIBIT) == {"att-1": 1, "doc-2": 2}


def test_a_visit_from_the_attachment_numbers_as_its_own_exhibit(tmp_path):
    d, rec = _run(tmp_path)
    pages = VC.visit_pages(d, rec, EXHIBIT)
    by_file = {k[0] for vid, v in pages.items() if vid != VC.RESIDUAL for k in v.pages}
    assert by_file == {1, 2}, "the attachment's pages are Exhibit 1, never its twin's Exhibit 2 or a bare name"
    att = next(v for v in pages.values() if v.date == "2025-09-10")
    assert set(att.pages) == {(1, 1)} and all(isinstance(k[0], int) for k in att.also)


def test_a_repair_of_the_attachments_entry_cites_exhibits_and_the_gate_sees_the_file(tmp_path):
    d, rec = _run(tmp_path)
    pages = VC.visit_pages(d, rec, EXHIBIT)
    v = next(v for v in pages.values() if v.date == "2025-09-10")
    e = VC.Entry([f"09/10/2025\n{VR.CLINIC} | Office Visit", "Neck pain; blood pressure 128/84. (Exhibit 1 - p. 1)"],
                 "entries.md")  # fmt: skip
    assert "E1-p1" in VC.repair_request(e, v, VC.Result()), "the page is offered to the repair by its exhibit"
    reply = VC.validator(e, v)({
        "replace": [{"id": "P1", "t": "Neck pain (FILE: scan.pdf, p. 1); blood pressure 128/84.", "pages": ["E1-p1"]}],
        "add": [{"after": "P1", "t": "Seen at the clinic.", "pages": ["E1-p1"]}],
    }, 1)  # fmt: skip
    assert reply is not None
    r = VC.Result()
    VC.apply_repair(e, v, reply, dict(EXHIBIT), r)
    assert r.accepted == 2 and "(FILE:" not in e.text, e.text
    assert e.text.count("(Exhibit 1 - p. 1)") == 3, e.text
    (d / "entries_final.md").write_text(e.text + "\n", encoding="utf-8")
    files, hollow = coverage.cited_files(d.parent.parent, d.name) or (set(), set())
    assert files == {"scan.pdf.pdf"} and not hollow, "the gate counts the attachment cited, not its twin"


def test_plan_matches_the_attachments_entry_to_its_visit(tmp_path):
    d, rec = _run(tmp_path)
    (d / "entries.md").write_text(
        f"09/10/2025\n{VR.CLINIC} | Office Visit\n\nNeck pain; blood pressure 128/84. (Exhibit 1 - p. 1)\n",
        encoding="utf-8",
    )
    p = VC.plan(d, rec, keep=False)
    assert [e.vid for e in p.entries] and p.entries[0].vid == next(
        k for k, v in p.visits.items() if v.date == "2025-09-10"
    ), [(e.vid, e.text[:40]) for e in p.entries]


def test_a_history_entry_cites_the_attachment_not_its_twin(tmp_path):
    d, rec = _run(tmp_path)
    vid = next(str(v["vid"]) for v in rec["visits"] if v["date"] == "2025-09-10")
    rec["packets"] = [p for p in rec["packets"] if str(p.get("vid")) != vid]  # a HISTORY visit is never sent
    (d / REC.NAME).write_text(json.dumps(rec), encoding="utf-8")
    entry = f"09/10/2025\n{VR.CLINIC} | Office Visit\n\nOffice visit. Pages of this visit: (FILE: scan.pdf, p. 1)"
    rel = {"visits": [{"vid": vid, "date": "2025-09-10", "relation": "history", "entry": entry}]}
    (d / "relation.json").write_text(json.dumps(rel), encoding="utf-8")
    seen = {f["vid"]: f["seen"] for f in LY.history_fragments(d)}
    assert seen == {vid: {"scan.pdf": {"att-1"}}}, "assemble resolves its cite to the attachment's own id"
    from jobs.stages.assemble import Resolver

    names = [f["name"] + f["ext"] for f in FILES]
    resolve = Resolver(names, {f["id"]: n for f, n in zip(FILES, names)})
    resolve.scope = seen[vid]
    assert resolve("scan.pdf") == "scan.pdf.pdf", "the attachment, not its twin"
