"""A firm's own served court form in its document library (2026-12-13): the ledger's
``court_form`` contract (``shared/library_ledger.py``), its root writer
(``establish_intake/library_form.py``) and the seat's copy of it
(``core/caretaker/firm_library.py``). The tests that matter: a court form is kept and its
copy laid down, but no base or example reader ever returns it; a file that is
not a whole PDF of a known form is refused with nothing written; retiring one
prunes its copy from the seat. Every name, id and byte is made up."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from core.caretaker import firm_library as lib

from establish_intake import library_accept as LA
from establish_intake import library_form as F
from establish_intake import library_retire as R
from shared import library_ledger as L
from tests.library_fixtures import FIXED, FakeVault, docx, p, sha
from tests.test_library_stock import NOW, SLUG, _ledger, _vault


def pdf(tag: str = "a") -> bytes:
    """A tiny whole PDF: one empty page, its cross-reference table and end marker."""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        f"<< /Producer (made-up {tag}) >>".encode(),
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 4 0 R >>\n".encode()
    out += f"startxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


SET_ONE, SET_TWO = pdf("one"), pdf("two")


def _side(data: bytes, **over) -> dict:
    side = {
        "form": "DISC-001",
        "revision": "2024-01-01",
        "attorney": "atty-lee",
        "case_class": "motor_vehicle",
        "answering_kind": "person",
        "file_id": "lib-0101",
        "version": "1",
        "source_file_id": "matter-file-0202",
        "sha256": sha(data),
    }
    side.update(over)
    return side


def _dir(tmp_path: Path, data: bytes, name: str = "made", **over) -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / F.COPY).write_bytes(data)
    (d / F.SIDECAR).write_text(json.dumps(_side(data, **over)), encoding="utf-8")
    return d


def _court_form(data: bytes, n: int = 1, **desc) -> L.Entry:
    return L.Entry(
        kind="discovery_set",
        attorney=None,
        file_id=f"lib-{n:04d}",
        version="1",
        sha256=sha(data),
        contract=L.COURT_FORM,
        accepted_by="smd:from-firm-filing:matter-file-x",
        accepted_at=NOW,
        court_form={
            "form": "DISC-001",
            "revision": "2024-01-01",
            "case_class": "other",
            "answering_kind": None,
            "source_file_id": f"matter-file-{n:04d}",
            **desc,
        },
    )


def _base(data: bytes, kind: str = "discovery_set") -> L.Entry:
    return L.Entry(
        kind=kind,
        attorney=None,
        file_id="lib-base",
        version="v1",
        sha256=sha(data),
        contract=L.STYLES,
        accepted_by="admin@firm.example",
        accepted_at=NOW,
    )


def _keep(tmp_path: Path, fake: FakeVault, d: Path, check_only: bool = False) -> dict:
    return F.keep(d, _vault(tmp_path, fake), check_only=check_only, now=NOW)


# ---- the ledger --------------------------------------------------------------------------


def test_a_court_form_is_kept_but_no_base_or_example_reader_returns_it() -> None:
    base_bytes = docx(p("[[a]]"))
    ledger = L.accept(L.accept(L.Ledger(), _court_form(SET_ONE)), _base(base_bytes))
    back = L.parse_ledger(L.dump_ledger(ledger))
    assert back == ledger
    assert back.entry_for("discovery_set", None).contract == L.STYLES  # the base, never the form
    assert all(
        not e.is_court_form for t in L.TYPED_EXAMPLE_KINDS for e in back.examples_for(t, None, None)
    )
    assert [e.file_id for e in back.court_forms("DISC-001", "2024-01-01")] == ["lib-0001"]
    assert back.court_forms("DISC-001", "2016-01-01") == ()
    assert sha(SET_ONE) in back.file_shas()  # the seat installs its copy


def test_a_court_form_alone_is_no_base_for_its_kind() -> None:
    """The variation the base reader was not built from: a slot holding only a court form."""
    ledger = L.accept(L.Ledger(), _court_form(SET_ONE))
    assert ledger.entry_for("discovery_set", None) is None
    with_attorney = L.accept(L.Ledger(), replace(_court_form(SET_TWO), attorney="atty-lee"))
    assert with_attorney.entry_for("discovery_set", "atty-lee") is None


def test_court_forms_join_their_slot_in_order_and_the_same_copy_changes_nothing() -> None:
    one = L.accept(L.Ledger(), _court_form(SET_ONE, 1))
    two = L.accept(
        one, _court_form(SET_TWO, 2, case_class="motor_vehicle", answering_kind="company")
    )
    assert [e.file_id for e in two.court_forms("DISC-001", "2024-01-01")] == [
        "lib-0001",
        "lib-0002",
    ]
    assert L.accept(two, _court_form(SET_ONE, 1)) == two
    assert two.superseded == ()


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"kind": "memo"}, "kind must be one of"),
        ({"court_form": None}, "court_form must be an object"),
        ({"court_form": {"form": "DISC-001"}}, "court_form must be an object"),
        ({"set_type": "form_interrogatories"}, "set_type"),
        (
            {"replaces": {"file_id": "x", "version": "1", "sha256": "0" * 64}},
            "replaces must be null",
        ),
        ({"court_form": {**_court_form(SET_ONE).court_form, "case_class": "slip"}}, "case_class"),
        (
            {"court_form": {**_court_form(SET_ONE).court_form, "answering_kind": "trust"}},
            "answering_kind",
        ),
        (
            {"court_form": {**_court_form(SET_ONE).court_form, "form": "disc 1"}},
            "court form number",
        ),
        ({"court_form": {**_court_form(SET_ONE).court_form, "revision": "Jan 2024"}}, "revision"),
        (
            {"court_form": {**_court_form(SET_ONE).court_form, "source_file_id": " "}},
            "source_file_id",
        ),
    ],
)
def test_a_malformed_court_form_entry_refuses_the_ledger(change: dict, says: str) -> None:
    doc = json.loads(L.dump_ledger(L.accept(L.Ledger(), _court_form(SET_ONE))))
    doc["entries"][0].update(change)
    if change.get("court_form", 1) is None:
        del doc["entries"][0]["court_form"]
    problems = L.validate_ledger(doc)
    assert any(says in pr for pr in problems), problems


def test_a_court_form_description_on_any_other_entry_refuses_the_ledger() -> None:
    doc = json.loads(L.dump_ledger(L.accept(L.Ledger(), _base(docx(p("[[a]]"))))))
    doc["entries"][0]["court_form"] = _court_form(SET_ONE).court_form
    assert any("court_form entry only" in pr for pr in L.validate_ledger(doc))


def test_the_same_court_form_twice_refuses_the_ledger() -> None:
    doc = json.loads(L.dump_ledger(L.accept(L.Ledger(), _court_form(SET_ONE))))
    doc["entries"].append(dict(doc["entries"][0]))
    assert any("same court form twice" in pr for pr in L.validate_ledger(doc))


# ---- the writer --------------------------------------------------------------------------


def test_a_served_form_is_written_copy_first_ledger_last_and_laid_down_by_its_digest(
    tmp_path: Path,
) -> None:
    fake = FakeVault()
    out = _keep(tmp_path, fake, _dir(tmp_path, SET_ONE))
    assert out["status"] == "installed", out
    assert fake.puts == [lib.copy_key(SLUG, sha(SET_ONE)), lib.ledger_key(SLUG)]
    (entry,) = _ledger(fake).court_forms("DISC-001", "2024-01-01")
    assert (entry.file_id, entry.attorney, entry.kind) == ("lib-0101", "atty-lee", "discovery_set")
    assert (
        entry.court_form["source_file_id"] == "matter-file-0202"
    )  # provenance, not the file named
    assert entry.accepted_by == "smd:from-firm-filing:matter-file-0202"
    spec = tmp_path / "specs"
    copy = spec / lib.copy_rel(sha(SET_ONE))
    assert (
        copy.name.endswith(".docx") and copy.read_bytes() == SET_ONE
    )  # a PDF under the digest's name
    read = L.read_installed(spec)
    assert read.status == L.OK and read.ledger.entry_for("discovery_set", "atty-lee") is None
    again = _keep(tmp_path, fake, _dir(tmp_path, SET_ONE, name="again"))
    assert again["unchanged"] is True and fake.puts.count(lib.ledger_key(SLUG)) == 1


def test_a_second_form_keeps_the_first_and_a_base_change_prunes_neither(tmp_path: Path) -> None:
    fake = FakeVault()
    _keep(tmp_path, fake, _dir(tmp_path, SET_ONE))
    out = _keep(
        tmp_path, fake, _dir(tmp_path, SET_TWO, name="two", file_id="lib-0303", answering_kind=None)
    )
    assert out["status"] == "installed", out
    base = docx(p("[[a]]"))
    fake.objects[lib.copy_key(SLUG, sha(base))] = base
    fake.objects[lib.ledger_key(SLUG)] = L.dump_ledger(L.accept(_ledger(fake), _base(base)))
    result = lib.apply_library(
        s3_client=fake, bucket=fake.bucket, slug=SLUG, spec_dir=tmp_path / "specs"
    )
    assert result.pruned == ()
    for data in (SET_ONE, SET_TWO, base):
        assert (tmp_path / "specs" / lib.copy_rel(sha(data))).read_bytes() == data


def test_a_rev_2008_set_is_kept_as_box_evidence_and_an_unknown_revision_is_still_refused(
    tmp_path: Path,
) -> None:
    fake = FakeVault()
    out = _keep(tmp_path, fake, _dir(tmp_path, SET_ONE, revision="2008-01-01"))
    assert out["status"] == "installed", out
    ledger = _ledger(fake)
    assert [e.file_id for e in ledger.court_forms("DISC-001", "2008-01-01")] == ["lib-0101"]
    assert ledger.court_forms("DISC-001", "2024-01-01") == ()  # never read as the current form
    for rev in ("2016-01-01", "2008-07-01"):
        bad = _keep(tmp_path, fake, _dir(tmp_path, SET_TWO, name=f"r{rev}", revision=rev))
        assert bad["status"] == "rejected" and "not one this code keeps" in bad["reasons"][0]
    assert len(_ledger(fake).entries) == 1


def test_check_only_runs_every_check_and_writes_nothing(tmp_path: Path) -> None:
    fake = FakeVault()
    out = _keep(tmp_path, fake, _dir(tmp_path, SET_ONE), check_only=True)
    assert out["status"] == "checked" and fake.puts == []


@pytest.mark.parametrize(
    ("data", "over", "says"),
    [
        (docx(p("[[a]]")), {}, "not a whole PDF"),
        (SET_ONE[:-8], {"sha256": sha(SET_ONE[:-8])}, "not a whole PDF"),
        (b"", {"sha256": sha(b"")}, "empty"),
        (SET_ONE, {"sha256": sha(SET_TWO)}, "does not hash"),
        (SET_ONE, {"form": "DISC-002"}, "not one this code keeps"),
        (SET_ONE, {"revision": "2016-01-01"}, "not one this code keeps"),
        (SET_ONE, {"case_class": "premises"}, "case class"),
        (SET_ONE, {"answering_kind": "trust"}, "answering party kind"),
        (SET_ONE, {"attorney": ""}, "attorney"),
        (SET_ONE, {"file_id": "matter-file-0202"}, "the library file is the matter file"),
        (SET_ONE, {"version": ""}, "version is empty"),
        (SET_ONE, {"extra": 1}, "must carry exactly"),
    ],
)
def test_a_file_that_is_not_a_known_whole_form_is_refused_with_nothing_written(
    tmp_path: Path, data: bytes, over: dict, says: str
) -> None:
    fake = FakeVault()
    for check_only in (True, False):
        out = _keep(tmp_path, fake, _dir(tmp_path, data, name=f"d{check_only}", **over), check_only)
        assert out["status"] == "rejected" and any(says in r for r in out["reasons"]), out
    assert fake.puts == []


def test_a_missing_key_is_refused(tmp_path: Path) -> None:
    d = _dir(tmp_path, SET_ONE)
    side = json.loads((d / F.SIDECAR).read_text())
    del side["source_file_id"]
    (d / F.SIDECAR).write_text(json.dumps(side))
    out = _keep(tmp_path, FakeVault(), d)
    assert out["status"] == "rejected" and "must carry exactly" in out["reasons"][0]


def test_a_vault_ledger_that_cannot_be_read_writes_nothing(tmp_path: Path) -> None:
    fake = FakeVault({lib.ledger_key(SLUG): b"not json"})
    out = _keep(tmp_path, fake, _dir(tmp_path, SET_ONE))
    assert out["status"] == "error" and fake.puts == []


def test_a_word_acceptance_never_writes_a_court_form(tmp_path: Path) -> None:
    acc = LA.Acceptance(
        kind="discovery_set",
        attorney=None,
        file_id="lib-1",
        version="1",
        contract=L.COURT_FORM,
        accepted_by="admin@firm.example",
        accepted_at=NOW,
        data=docx(),
        fixed_strings=FIXED,
    )
    problems, _ = LA.refusals(acc)
    assert LA.COURT_FORM_ELSEWHERE in problems


# ---- retiring one --------------------------------------------------------------------------


def test_retiring_a_court_form_takes_it_out_of_use_and_prunes_its_copy(tmp_path: Path) -> None:
    fake = FakeVault()
    _keep(tmp_path, fake, _dir(tmp_path, SET_ONE))
    _keep(tmp_path, fake, _dir(tmp_path, SET_TWO, name="two", file_id="lib-0303"))
    vault = _vault(tmp_path, fake)
    dry = F.retire(
        vault,
        "lib-0101@1",
        by="Pat SMD",
        why="a set served on the old revision",
        confirm=None,
        at=NOW,
    )
    assert dry["status"] == "dry_run", dry
    done = F.retire(
        vault,
        "lib-0101@1",
        by="Pat SMD",
        why="a set served on the old revision",
        confirm=dry["digest"],
        at=NOW,
    )
    assert done["status"] == "installed", done
    ledger = _ledger(fake)
    assert [e.file_id for e in ledger.court_forms("DISC-001", "2024-01-01")] == ["lib-0303"]
    assert ledger.superseded[0].retired["by"] == "Pat SMD"
    spec = tmp_path / "specs"
    assert not (spec / lib.copy_rel(sha(SET_ONE))).exists()  # gone from the seat
    assert (spec / lib.copy_rel(sha(SET_TWO))).read_bytes() == SET_TWO


def test_retire_refuses_an_id_that_names_no_court_form(tmp_path: Path) -> None:
    base = docx(p("[[a]]"))
    fake = FakeVault({lib.copy_key(SLUG, sha(base)): base})
    fake.objects[lib.ledger_key(SLUG)] = L.dump_ledger(L.accept(L.Ledger(), _base(base)))
    out = F.retire(
        _vault(tmp_path, fake), "lib-base@v1", by="Pat SMD", why="x", confirm=None, at=NOW
    )
    assert out["status"] == "rejected" and "not a kept court form" in out["reasons"][0]
    assert R.entry_id(_ledger(fake).entries[0]) == "lib-base@v1"


# ---- pins --------------------------------------------------------------------------------


def test_the_tiny_pdf_is_whole() -> None:
    assert F.copy_problems(SET_ONE, hashlib.sha256(SET_ONE).hexdigest()) == []
