"""Two whole-job ties the replay of a saved job found (plan chron-visit-first).
Every file, name and date here is invented.

1. A file set aside whole as a copy of another file's page (a window copy,
   ``visits.json`` ``residual_aside``), alone or with its other pages left out
   as administrative or billing, is explained to the coverage gate, never held.
2. An entry written from a visit packet keeps that visit, a visit with no
   facility on its letterhead too: assemble records the provider line it gave
   each visit (``assemble_visits.LABELS``) and ``visit_check.match`` reads it,
   so a same-date visit at a named facility never takes its entry.
"""

from __future__ import annotations

import json
from pathlib import Path

import test_visit_relation as VR

from jobs.medchron.visits import packets as PK, record as REC, relation as RL
from jobs.stages import assemble_visits as AV, coverage, visit_check as VC


def _record(d: Path, c: object, extra: dict | None = None) -> dict:
    return REC.write(d, c, PK.build(c, 128000), PK.packet_chars(128000), extra)  # type: ignore[arg-type]


def test_a_whole_window_copy_of_another_file_is_explained(tmp_path):
    text = VR.MISC + " Signed by the custodian."
    c = VR.CUT.cut({"a.pdf": VR.doc(text), "b.pdf": VR.doc(text)}, labels=VR.Rows({}))
    rec = _record(tmp_path, c)
    assert [r["file_id"] for r in rec["residual_aside"]] == ["b.pdf"] and not any(
        r["file_id"] == "b.pdf" for r in rec["residual"]
    ), "b.pdf is a whole window copy of a.pdf"
    got = coverage.set_aside_files(tmp_path)
    assert set(got) == {"b.pdf"} and "a.pdf" in got["b.pdf"], got


def test_a_window_copy_whose_other_page_is_left_out_is_explained_and_one_with_care_is_not(tmp_path):
    text = VR.MISC + " Signed by the custodian."
    c = VR.CUT.cut({"a.pdf": VR.doc(text), "b.pdf": VR.doc(text, VR.MISC.replace("ten", "five") + " Thanks.")},
                   labels=VR.Rows({}))  # fmt: skip
    rec = _record(tmp_path, c)
    assert [r["pages"] for r in rec["residual"] if r["file_id"] == "b.pdf"] == [[2]]
    assert "b.pdf" not in coverage.set_aside_files(tmp_path), "page 2 is still read in a window"
    left = {"admin": 1, "billing": 0, "pages": [["b.pdf", 2]]}
    (tmp_path / RL.NAME).write_text(json.dumps({"visits": [], "left_out": left}), encoding="utf-8")
    assert "b.pdf" in coverage.set_aside_files(tmp_path), "page 1 a copy, page 2 left out: nothing lost"


def _vp(vid: str, facility: str, page: int) -> VC.VisitPages:
    v = VC.VisitPages(vid, "2025-09-10", facility)
    v.pages[(1, page)] = "text\n"
    return v


def _entry(provider: str, page: int) -> VC.Entry:
    return VC.Entry(
        [f"09/10/2025\n{provider} | Office Visit", f"Seen for neck pain. (Exhibit 1 - p. {page})"], "entries.md"
    )


def test_a_visit_without_a_facility_keeps_its_own_entry_beside_a_same_date_visit(tmp_path):
    visits = {"v01": _vp("v01", "", 1), "v02": _vp("v02", "Mesa Verde Spine Center", 2), VC.RESIDUAL: _vp("r", "", 9)}
    own, other = _entry("Dr. Ana Ruiz", 3), _entry("Mesa Verde Spine Center", 2)  # its cite is on no packet page
    VC.match([own, other], visits, {})
    assert (own.vid, other.vid) == ("", "v02"), "without the recorded line the facility-less entry is residual"
    AV.write_labels(tmp_path, {"v01": "Dr. Ana Ruiz", "v02": "Mesa Verde Spine Center"})
    own.vid = other.vid = ""
    VC.match([own, other], visits, {}, AV.read_labels(tmp_path))
    assert (own.vid, other.vid) == ("v01", "v02")


def test_two_visits_given_one_provider_line_split_by_their_citations():
    visits = {"v01": _vp("v01", "", 1), "v02": _vp("v02", "Mesa Verde Spine Center", 2)}
    labels = {"v01": "Mesa Verde Spine Center", "v02": "Mesa Verde Spine Center"}
    first, second = _entry("Mesa Verde Spine Center", 1), _entry("Mesa Verde Spine Center", 2)
    VC.match([first, second], visits, {}, labels)
    assert (first.vid, second.vid) == ("v01", "v02")


def test_assemble_records_each_visits_provider_line(tmp_path):
    rec = {"visits": [{"vid": "v01", "date": "2025-09-10", "facility": ""},
                      {"vid": "v02", "date": "2025-09-10", "facility": "Mesa Verde Spine Center"}],
           "packets": [{"i": 1, "kind": REC.VISIT, "vid": "v01"}, {"i": 2, "kind": REC.VISIT, "vid": "v02"}]}  # fmt: skip
    (tmp_path / REC.NAME).write_text(json.dumps({"form": REC.VISIT_FIRST, **rec}), encoding="utf-8")
    frags = [
        {"src": "map-01.md", "date": "2025-09-10", "provider": "Dr. Ana Ruiz",
         "text": "09/10/2025\nDr. Ana Ruiz | Office Visit\n\nSeen.", "key": "dr ana ruiz"},
        {"src": "map-02.md", "date": "2025-09-10", "provider": "Spine Ctr",
         "text": "09/10/2025\nSpine Ctr | Office Visit\n\nSeen.", "key": "spine ctr"},
    ]  # fmt: skip
    groups = AV.regroup(tmp_path, frags, None)
    assert len(groups) == 2
    assert AV.read_labels(tmp_path) == {"v01": "Dr. Ana Ruiz", "v02": "Mesa Verde Spine Center"}
