"""A kind the library holds no example of, filled from the firm's own papers by the lead at request time
(row_tools examples-find / examples-keep, 2026-12-22). What a paper is and whose is the lead's; code checks exactly,
stores, caps and never dead-ends. The firm, its seat and its papers are the keeper's invented world (stock_world.py).
Every name, id and word here is invented."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the tasks venv's")
pytest.importorskip("tasks.firmbase.own_papers", reason="the task runner is the tasks venv's")

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper as K
from document_deliverables.support import row_examples
from document_deliverables.seat.calls import seat_stock
from document_deliverables.library.keeper import stock_keeper_state as S
from document_deliverables.support.tests import stock_world as W
from document_deliverables.support.tests import voice_fake

AVERY, BLAIR = W.ATTORNEYS[0], W.ATTORNEYS[1]
ROW = "01HFINDFINDFINDFINDFINDFIN"
#: A kind no registry names, as a reader would name it from the firm's papers.
LIEN = "Notice of Lien Example"
LIEN_KEY = "notice_of_lien_example"


def _signed(title: str, signer: str, token: str) -> bytes:
    top = [f"{signer} (SBN 300)", "Example Law Group", title]
    return W.docx([*top, *[f"para{token} {i}" for i in range(80)], "Respectfully submitted,", signer])


def _root_writer(side: dict[str, Any]) -> dict[str, Any]:
    """The root writer's own refusals (library_accept.refusals) on what the broker spooled: the seat's acceptance
    as it would run it, but for the examples switch the seat's customer.yaml holds."""
    import base64
    import importlib.util
    import sys

    if importlib.util.find_spec("establish_intake") is None:  # CI's tasks venv: the overlay's own tree
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hermes-smd-overlay"))
    from establish_intake import library_accept as LA

    acc = LA.Acceptance(kind=side["kind"], attorney=side.get("attorney"), file_id=str(side["source_file_id"]),
                        version="v", contract="example", accepted_by="smd:test", accepted_at="now",
                        data=base64.b64decode(side["data_b64"]), set_type=side.get("set_type"))  # fmt: skip
    refused = [r for r in LA.refusals(acc)[0] if r != LA.EXAMPLES_HELD]
    return {"status": "rejected", "reasons": refused} if refused else {"status": "installed", "reasons": []}


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> W.World:
    w = W.firm(tmp_path)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    w.answer = _root_writer
    w.add("M02", "N1", "Notice of Lien - Example.docx", _signed("NOTICE OF LIEN", AVERY, "n1"), "2026-07-01T00:00:00Z")
    w.add("M03", "N2", "Notice of Lien to Insurer.docx", _signed("NOTICE OF LIEN", BLAIR, "n2"), "2026-08-01T00:00:00Z")
    w.add(
        "M04",
        "N3",
        "Lien Notice OURS.docx",
        _signed("NOTICE OF LIEN", AVERY, "n3"),
        "2026-09-01T00:00:00Z",
        owner="U-op",
    )
    w.record([("r1", "2026-08-30T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M04/documents/files",
                                                  "returned_id": "N3", "status": 200})])  # fmt: skip
    seat = W.seat(w, monkeypatch)
    assert K.Keeper(seat, S.home(tmp_path / "wr"), log=lambda _m: None).run() == "ok"  # listings and the record
    return w


class Seat:
    """The workspace's seat calls as the lead's tools make them: files pulled from the world, the library read
    from what the writer installed (as the seat's library script reads its ledger, by kind)."""

    def __init__(self, world: W.World) -> None:
        self.w, self.pulled, self.why_not = world, [], "not_held"

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_files":
            self.pulled.append(args["matter_id"])
            out, failed = {}, {}
            for fid, name in args["files"].items():
                if fid not in self.w.blobs:
                    failed[fid] = self.why_not  # seat_errors.why_not_read: a 404 unless a test says otherwise
                    continue
                (Path(args["dest"]) / name).write_bytes(self.w.blobs[fid])
                out[fid] = hashlib.sha256(self.w.blobs[fid]).hexdigest()
            return {"ok": True, "sha256": out, "failed": failed}
        if op == "library":
            held = [e for e in self.w.examples if e["kind"] == args["kind"]]
            for i, e in enumerate(held):
                (Path(args["examples_dir"]) / f"example {i}.docx").write_bytes(self.w.blobs[e["file_id"]])
            return {"ok": True, "kinds": sorted({e["kind"] for e in self.w.examples})}
        if op == "voice":
            return voice_fake.answer(args)
        return {"ok": True, "whose": {}} if op == "lead_attorney" else {"ok": True}


def _stock(world: W.World, monkeypatch: pytest.MonkeyPatch) -> Any:
    return W.seat(world, monkeypatch)


def _row_home(world: W.World) -> Path:
    home = world.root / "wr" / ROW
    home.mkdir(parents=True, exist_ok=True)
    return home


def test_a_kind_no_list_names_goes_round_trip_from_the_lead_to_its_next_lay(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The open kind end to end: the lead finds the firm's own papers of a kind no registry names, keeps one by
    the reader's name for the kind, the broker's real verb and the root writer's own checks take it, and the
    library read lays it out for the next draft of that kind.

    FALSIFIER: the library's slots were a typed list, so the firm's complaints, and any kind nobody listed, had
    no place to go: three were drafted from no example of the firm's own."""
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    assert row_examples.find(seat, home, LIEN, stock) == "2"
    out = capsys.readouterr().out
    assert "=== CANDIDATE N2" in out and "=== CANDIDATE N1" in out and "N3" not in out  # ours never shown
    assert out.index("CANDIDATE N2") < out.index("CANDIDATE N1")  # newest first
    folder = row_examples.folder(home, LIEN_KEY)
    assert sorted(p.name for p in folder.glob("*.docx")) == ["N1.docx", "N2.docx"]
    where = {"attorney": AVERY.upper(), "signed_as": AVERY, "why": "a signed notice to a lienholder", "describe": "A notice of lien",
             "new_kind": True}  # fmt: skip
    said = row_examples.keep(seat, home, {"id": ROW, "matter_id": "M09"}, LIEN, "N1", where, stock)
    assert said == "1", capsys.readouterr().out
    assert [(e["file_id"], e["kind"]) for e in world.examples if e["kind"] == LIEN_KEY] == [("N1", LIEN_KEY)]
    assert not folder.exists()  # the firm's papers pulled for the find are gone once one is kept
    laid = home / "library" / LIEN_KEY / "examples"
    assert [p.read_bytes() for p in laid.glob("*.docx")] == [world.blobs["N1"]]
    kept = S.read_json(S.home(world.root / "wr") / F.KEPT, {})
    assert kept["N1"]["by"] == "lead" and kept["N1"]["attorney"] == AVERY
    assert F.kinds(S.home(world.root / "wr"))[LIEN_KEY]["describe"] == "A notice of lien"


@pytest.mark.parametrize(
    ("fid", "where", "said"),
    [
        ("N9", {"attorney": AVERY, "why": "w", "new_kind": True}, "not_from_this_find"),
        ("N2", {"attorney": "Nobody Atall", "why": "w", "describe": "d", "new_kind": True}, "refused"),
        ("N2", {"attorney": BLAIR, "why": "", "new_kind": True}, "refused"),
        (
            "N2",
            {"attorney": BLAIR, "signed_as": BLAIR, "why": "w", "new_kind": True},
            "refused",
        ),  # a new kind with no description
        ("N2", {"attorney": BLAIR, "why": "w", "describe": "d"}, "unknown_kind"),  # a new kind not asked for
        ("N2", {"attorney": BLAIR, "why": "w", "describe": "d", "new_kind": True}, "refused"),  # no line quoted
    ],
)
def test_a_keep_is_checked_exactly_and_nothing_is_submitted_when_it_fails(
    world: W.World, monkeypatch: pytest.MonkeyPatch, fid: str, where: dict[str, Any], said: str
) -> None:
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    before = list(world.submitted)
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, fid, where, stock) == said
    assert world.submitted == before


def test_an_operator_upload_is_refused_even_when_the_record_grows_after_the_find(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat, stock, home, keeper = Seat(world), _stock(world, monkeypatch), _row_home(world), S.home(world.root / "wr")
    row_examples.find(seat, home, LIEN, stock)
    doc = S.read_json(keeper / "record.json", {})
    doc["rows"].append({"phase": "result", "method": "PUT", "path": "/matters/M02/documents/files/N1/content",
                        "status": 200, "ts": "2026-09-02T00:00:00Z"})  # fmt: skip
    S.write_json(keeper / "record.json", doc)
    where = {"attorney": AVERY, "signed_as": AVERY, "why": "w", "describe": "d", "new_kind": True}
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "refused"


def _styled(blob: bytes, style: str) -> bytes:
    """The same paper with one more paragraph style, named ``style``, in its styles part."""
    import io
    import zipfile

    src, out = zipfile.ZipFile(io.BytesIO(blob)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "word/styles.xml":
                extra = f'<w:style w:type="paragraph" w:styleId="X1"><w:name w:val="{style}"/></w:style>'
                data = data.replace(b"</w:styles>", extra.encode() + b"</w:styles>")
            z.writestr(item, data)
    return out.getvalue()


def test_the_keep_judges_the_file_as_the_keeper_does_and_refuses_every_operator_paper(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the keep asked only whether the write record named the file's id, so a draft the Operator wrote
    and someone saved again as a new file, a file under the Operator's own owner id, and a file carrying the
    Operator's own styles were all kept as the firm's own work. The keeper's own judgment (uploader.verdict with
    the file's bytes) refuses each; the firm's paper is still kept."""
    keeper = S.home(world.root / "wr")
    draft = _signed("NOTICE OF LIEN", AVERY, "n7")
    world.add("M06", "N7", "Notice of Lien Resaved.docx", draft, "2026-10-02T00:00:00Z")
    world.add("M07", "N8", "Notice of Lien Styled.docx", _styled(_signed("NOTICE OF LIEN", BLAIR, "n8"), "SMD Body"),
              "2026-10-03T00:00:00Z")  # fmt: skip
    for mid in ("M06", "M07"):
        S.write_json(keeper / "listing" / f"{mid}.json", {"rows": [
            {k: v for k, v in r.items() if k != "folder"} | {"folder_id": "F-root"} for r in world.files[mid]]})  # fmt: skip
    doc = S.read_json(keeper / "record.json", {})
    doc["rows"].append({"phase": "result", "method": "PUT", "path": "/matters/M09/documents/files/Z9/content",
                        "status": 200, "ts": "2026-10-01T00:00:00Z",
                        "body_sha256": hashlib.sha256(draft).hexdigest()})  # the Operator wrote these bytes first  # fmt: skip
    S.write_json(keeper / "record.json", doc)
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    assert row_examples.find(seat, home, LIEN, stock) == "4"  # N1, N2, N7, N8: the listing row alone cannot tell
    where = {"attorney": AVERY, "signed_as": AVERY, "why": "w", "describe": "A notice of lien", "new_kind": True}
    before = list(world.submitted)
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N7", where, stock) == "refused"  # re-saved draft
    assert (
        row_examples.keep(seat, home, {"id": ROW}, LIEN, "N8", {**where, "attorney": BLAIR, "signed_as": BLAIR}, stock)
        == "refused"
    )
    found_at = row_examples.folder(home, LIEN_KEY)
    found = F.found(found_at)
    found["N1"]["ownerId"] = "U-op"  # the id every file the Operator created carries
    F.save_found(found_at, found)
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "refused"
    assert world.submitted == before
    assert (
        row_examples.keep(seat, home, {"id": ROW}, LIEN, "N2", {**where, "attorney": BLAIR, "signed_as": BLAIR}, stock)
        == "1"
    )
    judge = F.Judge(keeper, F._written(keeper))
    assert judge.verdict(found["N2"], world.blobs["N2"], found["N2"]["sha256"]) == (False, "firm_by_record")
    assert judge.verdict(F.found(found_at).get("N7") or {"id": "N7", "dateCreated": "2026-10-02T00:00:00Z"},
                         draft, hashlib.sha256(draft).hexdigest())[1] == "operator_bytes"  # fmt: skip


def test_a_seat_before_open_kinds_is_said_in_one_line_and_never_waited_on(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tasks.library_setup import stock as stock_mod

    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    monkeypatch.setattr(stock_mod, "open_example_kind", lambda _k: False)  # the seat's older stock
    where = {"attorney": AVERY, "signed_as": AVERY, "why": "w", "describe": "d", "new_kind": True}
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "seat_behind"
    assert "THE SEAT HAS NOT TAKEN THE RELEASE" in capsys.readouterr().out


def test_a_settled_row_keeps_none_of_the_papers_a_find_pulled(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    from document_deliverables.seat.calls import seat_home

    seat, home = Seat(world), _row_home(world)
    row_examples.find(seat, home, LIEN, _stock(world, monkeypatch))
    assert row_examples.folder(home, LIEN_KEY).is_dir()
    seat_home.drop_matter_side(home)
    assert not row_examples.folder(home, LIEN_KEY).exists()


def test_the_kinds_named_are_capped_and_the_cap_is_said(tmp_path: Path) -> None:
    keeper = tmp_path / "k"
    for i in range(F.MAX_KINDS):
        assert F.kind_problem(keeper, f"kind_{i:03d}", "d") == ""
        F.record_kind(keeper, f"kind_{i:03d}", "d", "lead")
    assert F.kind_problem(keeper, "one_more", "d") == "kinds_cap"
    assert F.kind_problem(keeper, "kind_001", "") == ""  # a kind already named needs no description
    assert F.kind_problem(keeper, "demand_letter", "d") == "registry_kind_needs_its_slot"


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Notice of Lien", "notice_of_lien"),
        ("  MEMO  ", "memo"),
        ("demand_letter.pre_suit", "demand_letter.pre_suit"),
        ("../../etc", "etc"),
        ("!!!", None),
        ("9 lives", None),
    ],  # fmt: skip
)
def test_a_readers_name_for_a_kind_becomes_one_slot_key(name: str, key: str | None) -> None:
    assert F.kind_key(name) == key


def test_the_extract_shows_both_ends_tables_and_footers(tmp_path: Path) -> None:
    import io

    import docx

    d = docx.Document()
    for i in range(100):
        d.add_paragraph(f"line {i}")
    d.add_table(rows=1, cols=2).rows[0].cells[0].text = "cell text"
    d.sections[0].footer.paragraphs[0].text = "footer words"
    buf = io.BytesIO()
    d.save(buf)
    (tmp_path / "x.docx").write_bytes(buf.getvalue())
    got = F.extract(tmp_path / "x.docx").splitlines()
    assert got[0] == "line 0" and got[F.HEAD - 1] == f"line {F.HEAD - 1}" and "line 50" not in got
    assert "line 99" in got and "cell text |" in got and "[margin] footer words" in got


# ---- one kind, however it is spelled (review of 2026-12-22) ------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Discovery Responses", "discovery_response"),
        ("Demand_Letter.Pre_Suit", "demand_letter.pre_suit"),
        ("Complaints", "complaint"),
        ("Medical Chronologies", "medical_chronology"),
        ("Deposition Outlines", "depo_outline"),  # the registry's library title
        ("cross-complaint", "cross_complaint"),
        ("Demand Letters", "demand_letter"),  # a kind with variants: its bare key, never a slot of its own
    ],
)
def test_a_spelling_of_a_kind_there_is_is_that_kind(tmp_path: Path, name: str, key: str) -> None:
    """FALSIFIER: only exact registry names mapped, so a plural or a separator made a new kind that dodged the
    real kind's set type, variant and cap."""
    assert F.resolve(tmp_path / "k", name) == (key, "")
    assert F.resolve(tmp_path / "k", name, new_kind=True) == (key, "")  # asking for a new one changes nothing


def test_a_held_kinds_spelling_is_that_kind_and_a_new_kind_must_be_asked_for(tmp_path: Path) -> None:
    keeper = tmp_path / "k"
    F.record_kind(keeper, "notice_of_lien_example", "A notice of lien", "lead")
    assert F.resolve(keeper, "Notices of Lien Example") == ("notice_of_lien_example", "")
    assert F.resolve(keeper, "Letter of Protection Example") == (None, "unknown_kind")
    assert F.resolve(keeper, "Letter of Protection Example", True) == ("letter_of_protection_example", "")
    assert F.resolve(keeper, "!!!", True) == (None, "kind_name")


def test_a_keep_of_an_unknown_kind_names_the_kinds_there_are(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    assert "--new-kind" in capsys.readouterr().out
    where = {"attorney": AVERY, "why": "w", "describe": "d"}
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "unknown_kind"
    out = capsys.readouterr().out
    assert "KINDS THERE ARE: " in out and "discovery_response" in out


def test_the_root_compares_kinds_in_the_same_form() -> None:
    import importlib.util
    import sys

    if importlib.util.find_spec("establish_intake") is None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hermes-smd-overlay"))
    from establish_intake import library_accept as LA

    names = ["Discovery Responses", "statuses", "addresses", "Notices", "Chronologies", "x.y_z", "Brief-s", "SBN 9"]
    assert [F.form(n) for n in names] == [LA.kind_form(n) for n in names]
    assert (F.PER_ATTORNEY, F.MAX_KINDS) == (LA.EXAMPLES_PER_SLOT, LA.MAX_OPEN_KINDS)


# ---- the library matter, the verbs' words, two keeps at once ------------------------------------------------------


def test_the_document_librarys_own_matter_is_never_a_source(world: W.World) -> None:
    keeper = S.home(world.root / "wr")
    doc = S.read_json(keeper / "matters.json", {})
    rows, _ = F.candidates(keeper, set(), F.words_of(LIEN_KEY))
    assert "N2" in {r["id"] for r in rows}
    S.write_json(keeper / "matters.json", {**doc, "library": {"matter_id": "M03", "state": "ok"}})
    rows, _ = F.candidates(keeper, set(), F.words_of(LIEN_KEY))
    assert "N2" not in {r["id"] for r in rows} and "N1" in {r["id"] for r in rows}
    S.write_json(keeper / "matters.json", {**doc, "library": {"matter_id": "", "state": "unreadable"}})
    assert F.candidates(keeper, set(), F.words_of(LIEN_KEY)) == ([], "library_unreadable")


def test_a_listing_name_as_the_seat_writes_it_has_no_extension_and_is_still_found(world: W.World) -> None:
    """The seat's listing keeps Word files only and writes each name without its extension, dots and all."""
    keeper = S.home(world.root / "wr")

    def row(rid: str, name: str, **extra: Any) -> dict[str, Any]:
        return {"dateCreated": "2026-01-02", "dateModified": "2026-01-03", "folder_id": "FX", "id": rid,
                "name": name, "ownerId": "OX", "sizeBytes": 4096, "versionId": "VX", **extra}  # fmt: skip

    S.write_json(keeper / "listing" / "MZ9.json", {"rows": [
        row("Z1", "resp. frogs v2.final"), row("Z2", "Resp Frogs Smithx"),
        row("Z3", "resp frogs scan", fileExtension=".pdf")]})  # fmt: skip
    counts: dict[str, int] = {}
    rows, why = F.candidates(keeper, set(), F.words_of("frogs"), counts=counts)
    ids = {r["id"] for r in rows}
    assert why == "" and {"Z1", "Z2"} <= ids and "Z3" not in ids
    assert counts["not_word"] == 1 and counts["kept"] == len(rows)


@pytest.mark.parametrize("by_flag", [False, True])
def test_examples_keep_takes_a_kind_of_many_words(
    world: W.World, monkeypatch: pytest.MonkeyPatch, by_flag: bool
) -> None:
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    monkeypatch.setattr(row_examples, "_stock", lambda _s: stock)
    assert row_examples.run("examples-find", seat, home, {"id": ROW}, LIEN.split(), {}) == "2"
    where: dict[str, Any] = {"attorney": AVERY, "signed_as": AVERY, "why": "w", "describe": "d", "new_kind": True}
    rest = LIEN.split() + ([] if by_flag else ["N1"])
    monkeypatch.setattr("document_deliverables.support.row_library.library", lambda *_a: "1")
    assert (
        row_examples.run("examples-keep", seat, home, {"id": ROW}, rest, {**where, "id": "N1" if by_flag else ""})
        == "1"
    )
    assert row_examples.run("examples-keep", seat, home, {"id": ROW}, ["N1"], where) == "usage"


def test_two_keeps_of_one_file_never_both_reach_the_seat(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the held check ran outside the lock and kept.json was written only after install, so a lead
    and another lead could both install one file, even under two kinds."""
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    keeper = S.home(world.root / "wr")
    row_examples.find(seat, home, LIEN, stock)
    cand = F.found(row_examples.folder(home, LIEN_KEY))["N1"]
    inner: list[str] = []
    real = stock.submit

    def submit(pick: dict[str, Any]) -> dict[str, Any]:
        inner.append(
            F.keep(stock, keeper, cand, AVERY, "Lien Letter Example", "w", "lead", "d", new_kind=True, signed_as=AVERY)
        )
        return real(pick)

    monkeypatch.setattr(stock, "submit", submit)
    assert (
        F.keep(stock, keeper, cand, AVERY, LIEN, "w", "lead", "d", new_kind=True, signed_as=AVERY) == f"kept {LIEN_KEY}"
    )
    assert inner == ["refused already_held"]
    assert [e["file_id"] for e in world.examples if e["file_id"] == "N1"] == ["N1"]
    assert S.read_json(keeper / F.PENDING, {}) == {}  # the mark is gone once the keep ends


def test_a_failed_install_names_no_kind_and_leaves_no_mark(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    keeper = S.home(world.root / "wr")
    row_examples.find(seat, home, LIEN, stock)
    cand = F.found(row_examples.folder(home, LIEN_KEY))["N1"]
    monkeypatch.setattr(stock, "submit", lambda _p: {"status": "rejected", "reasons": ["seat_said_no"]})
    assert F.keep(stock, keeper, cand, AVERY, LIEN, "w", "lead", "d", new_kind=True, signed_as=AVERY).startswith(
        "not_kept rejected"
    )
    assert LIEN_KEY not in F.kinds(keeper) and S.read_json(keeper / F.PENDING, {}) == {}


def test_a_seat_that_gives_nothing_marks_nothing_and_a_second_find_asks_again(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    blobs = dict(world.blobs)
    world.blobs.clear()
    assert row_examples.find(seat, home, LIEN, stock) == "none_pulled"
    assert not row_examples.folder(home, LIEN_KEY).exists()
    world.blobs.update(blobs)
    assert row_examples.find(seat, home, LIEN, stock) == "2"


def test_a_rows_find_pulls_once_even_when_the_seat_is_behind(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    from tasks.library_setup import stock as stock_mod

    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    monkeypatch.setattr(stock_mod, "open_example_kind", lambda _k: False)
    where = {"attorney": AVERY, "signed_as": AVERY, "why": "w", "describe": "d", "new_kind": True}
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "N1", where, stock) == "seat_behind"
    pulled = list(seat.pulled)
    assert row_examples.find(seat, home, LIEN, stock) == "2" and seat.pulled == pulled


def test_two_rows_finds_are_their_own(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat, stock = Seat(world), _stock(world, monkeypatch)
    one, two = _row_home(world), world.root / "wr" / "01HFINDOTHEROTHEROTHEROTHE"
    two.mkdir(parents=True)
    row_examples.find(seat, one, LIEN, stock)
    row_examples.find(seat, two, LIEN, stock)
    monkeypatch.setattr("document_deliverables.support.row_library.library", lambda *_a: "1")
    where = {"attorney": AVERY, "signed_as": AVERY, "why": "w", "describe": "d", "new_kind": True}
    assert row_examples.keep(seat, one, {"id": ROW}, LIEN, "N1", where, stock) == "1"
    assert not row_examples.folder(one, LIEN_KEY).exists()
    assert sorted(p.name for p in row_examples.folder(two, LIEN_KEY).glob("*.docx")) == ["N1.docx", "N2.docx"]


CHART = "Claim Chart"
CHART_KEY = "claim_chart"


def _listed(world: W.World, *mids: str) -> None:
    """The keeper's listing cache, as a fresh listing read would write it, for papers added after the fixture."""
    keeper = S.home(world.root / "wr")
    for mid in mids:
        S.write_json(keeper / "listing" / f"{mid}.json", {"rows": [
            {k: v for k, v in r.items() if k != "folder"} | {"folder_id": "F-root"} for r in world.files[mid]]})  # fmt: skip


def _lead_says_ours(extract: str) -> bool:
    """The fake lead's reading: a paper is ours when a roster attorney signs it below its closing."""
    tail = extract.split("Sincerely,")[-1].split("Respectfully submitted,")[-1]
    return any(name in tail for name in W.ATTORNEYS)


def test_whose_a_paper_is_rests_on_a_line_quoted_from_the_paper(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: a keep took the lead's attorney name on its word, so another firm's letter addressed to our
    attorney, or a paper whose signature the lead misread, was kept as our attorney's own. The lead now quotes the
    line it relied on, and code checks that line is in the paper and names that attorney."""
    opposing = [f"Para {i} of the claim." for i in range(40)]
    world.add("M11", "O1", "Notice of Lien Reply.docx", W.docx(["Other Side Firm LLP", f"Dear {AVERY}:", *opposing,
              "Sincerely,", "Dana Opposer", "Other Side Firm LLP"]), "2026-10-05T00:00:00Z")  # fmt: skip
    world.add("M10", "T1", "Notice of Lien Joint.docx", W.docx(["Example Law Group", "NOTICE OF LIEN", *opposing,
              "Respectfully submitted,", f"/s/ {AVERY}", AVERY, "/s/ Blair O\u2019Thornbury", BLAIR]),
              "2026-10-06T00:00:00Z")  # fmt: skip
    _listed(world, "M10", "M11")
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    row_examples.find(seat, home, LIEN, stock)
    found = F.found(row_examples.folder(home, LIEN_KEY))
    assert not _lead_says_ours(F.extract(Path(found["O1"]["path"])))  # so the lead keeps nothing of it
    assert _lead_says_ours(F.extract(Path(found["T1"]["path"])))
    where = {"attorney": AVERY, "why": "w", "describe": "A notice of lien", "new_kind": True}
    before = list(world.submitted)
    for quoted in ("Dana Opposer", f"{AVERY}, Esq.", "x" * 201):  # the other side's signer; a line not there
        assert (
            row_examples.keep(seat, home, {"id": ROW}, LIEN, "O1", {**where, "signed_as": quoted}, stock) == "refused"
        )
        assert "signed_as_not_in_paper" in capsys.readouterr().out
    none = {**where, "signed_as": "none", "authored_because": "matter_attorney"}  # M11 is Blair's matter
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "O1", none, stock) == "refused"
    assert world.submitted == before
    monkeypatch.setattr("document_deliverables.support.row_library.library", lambda *_a: "1")
    two = {**where, "attorney": BLAIR, "signed_as": "/s/ BLAIR O'THORNBURY"}  # one of two signers, folded
    assert row_examples.keep(seat, home, {"id": ROW}, LIEN, "T1", two, stock) == "1"
    kept = S.read_json(S.home(world.root / "wr") / F.KEPT, {})["T1"]
    assert (kept["attorney"], kept["signed_as"]) == (BLAIR, "/s/ BLAIR O'THORNBURY")


def test_an_unsigned_paper_is_the_matters_attorneys_only(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unsigned chart shows no line of any attorney's: it is kept only as the matter's responsible attorney's
    (M10's is Avery), and only when the lead says that is why."""
    world.add("M10", "C1", "Claim Chart.docx", W.docx(["CLAIM CHART", *[f"Row {i} | a | b" for i in range(40)]]),
              "2026-10-07T00:00:00Z")  # fmt: skip
    _listed(world, "M10")
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    assert row_examples.find(seat, home, CHART, stock) == "1"
    where = {"why": "w", "describe": "A claim chart", "new_kind": True, "signed_as": "none"}
    for who in ({"attorney": BLAIR, "authored_because": "matter_attorney"}, {"attorney": AVERY}):
        assert row_examples.keep(seat, home, {"id": ROW}, CHART, "C1", {**where, **who}, stock) == "refused"
    monkeypatch.setattr("document_deliverables.support.row_library.library", lambda *_a: "1")
    ok = {**where, "attorney": AVERY, "authored_because": "matter_attorney"}
    assert row_examples.keep(seat, home, {"id": ROW}, CHART, "C1", ok, stock) == "1"
    assert [e["file_id"] for e in world.examples if e["kind"] == CHART_KEY] == ["C1"]


@pytest.mark.parametrize(
    ("text", "name", "quoted", "ok"),
    [
        ("By: \u201cAvery\u201d Quill\u2013Feather,  Esq.", AVERY, 'by: "avery" quill-feather, esq.', True),
        ("Avery Quill-Feather Jr.", "Avery Quill-Feather Jr.", "Avery Quill-Feather Jr.", True),  # surname, not Jr
        ("Example Law Group", AVERY, "Example Law Group", False),  # the firm's line, no surname
        ("Quill-Featherstone", AVERY, "Quill-Featherstone", False),  # a longer surname is not hers
        ("", AVERY, "", False),
        ("By: Avery Quill Feather", AVERY, "By: Avery Quill Feather", True),  # a space for the hyphen
        ("Dana Doe-Smith", "Dana Doe", "Dana Doe-Smith", False),  # "Doe" is not "Doe-Smith"
        ("Dana Doe, for Ray Doe-Smith", "Dana Doe", "Dana Doe, for Ray Doe-Smith", True),  # her own word is there
        ("Quill-Feather Law", AVERY, "[margin] Quill-Feather Law", True),  # copied with the extract's tag
    ],
)
def test_the_quote_check_folds_and_needs_the_surname(text: str, name: str, quoted: str, ok: bool) -> None:
    assert (F.signed_check(text, name, quoted, "", lambda: None) == "") is ok


def test_a_paper_whose_only_firm_line_is_its_footer_is_kept_by_that_line(
    world: W.World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: the find shows a footer line tagged ``[margin]`` and the check compared the quote with the paper's
    own words, so a footer copied exactly as shown was refused. A keep with no line at all is refused first."""
    import io

    import docx

    doc = docx.Document()
    doc.core_properties.author = doc.core_properties.last_modified_by = "Office Staff"  # as the world's papers
    for i in range(40):
        doc.add_paragraph(f"Row {i} | a | b")
    doc.sections[0].footer.paragraphs[0].text = f"Prepared by {AVERY} of Example Law Group"
    buf = io.BytesIO()
    doc.save(buf)
    world.add("M10", "F1", "Claim Chart.docx", buf.getvalue(), "2026-10-08T00:00:00Z")
    _listed(world, "M10")
    seat, stock, home = Seat(world), _stock(world, monkeypatch), _row_home(world)
    assert row_examples.find(seat, home, CHART, stock) == "1"
    shown = next(line for line in capsys.readouterr().out.splitlines() if line.startswith(F.MARGIN))
    where = {"attorney": AVERY, "why": "w", "describe": "A claim chart", "new_kind": True}
    before = list(world.submitted)
    assert row_examples.keep(seat, home, {"id": ROW}, CHART, "F1", where, stock) == "refused"
    assert "signed_as_needed" in capsys.readouterr().out and world.submitted == before
    monkeypatch.setattr("document_deliverables.support.row_library.library", lambda *_a: "1")
    assert row_examples.keep(seat, home, {"id": ROW}, CHART, "F1", {**where, "signed_as": shown}, stock) == "1"


def test_a_paper_is_kept_only_as_the_attorney_its_own_words_name(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a keep took the attorney the reader said, so a paper signed by one attorney could be kept as
    another's example. The line the reader quotes must be in the paper and name that attorney."""
    keeper, seat, stock, home = S.home(world.root / "wr"), Seat(world), _stock(world, monkeypatch), _row_home(world)
    assert row_examples.find(seat, home, LIEN, stock) == "2"
    cand = F.found(row_examples.folder(home, LIEN_KEY))["N2"]  # signed by the second attorney
    said = F.keep(stock, keeper, cand, AVERY, LIEN, "w", "lead", "A notice of lien", None, new_kind=True,
                  signed_as=AVERY)  # fmt: skip
    assert said == "refused signed_as_not_in_paper"
    said = F.keep(stock, keeper, cand, AVERY, LIEN, "w", "lead", "A notice of lien", None, new_kind=True,
                  signed_as=BLAIR)  # fmt: skip
    assert said == "refused signed_as_not_in_paper"  # her line, not his surname
    assert F.keep(stock, keeper, cand, BLAIR, LIEN, "w", "lead", "A notice of lien", None, new_kind=True,
                  signed_as=BLAIR).startswith("kept")  # fmt: skip
