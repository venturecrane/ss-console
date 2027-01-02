"""SMD retires a library item by its ledger id (``establish_intake/library_retire.py``, 2026-12-08): an
example goes out of use and no reader returns it; retiring it again changes nothing; a base in use is
never retired on its own. The file stays where it is: only the ledger changes. Every name is made up."""

from __future__ import annotations

from pathlib import Path

import pytest
from core.caretaker import firm_library as lib

from establish_intake import library_accept as LA
from establish_intake import library_retire as R
from shared import library_ledger as L
from tests.library_fixtures import FakeVault, sha
from tests.test_library_stock import SLUG, _ledger, _vault

KIND = "medical_chronology"
AT = "2026-12-08T17:00:00Z"
WHY = "an old-format chronology the firm no longer uses"


def _bytes(n: int) -> bytes:
    return f"made-up library file {n}".encode()


def _entry(n: int, contract: str = L.EXAMPLE) -> L.Entry:
    return L.Entry(
        kind=KIND,
        attorney=None,
        file_id=f"file-{n:04d}",
        version="v1",
        sha256=sha(_bytes(n)),
        contract=contract,
        accepted_by="smd:from-firm-filing:x",
        accepted_at="2026-12-01T17:00:00Z",
    )


BASE, OLD, NEW = _entry(1, L.STYLES), _entry(2), _entry(3)


def _seat(tmp_path: Path) -> tuple[FakeVault, LA.Vault]:
    fake = FakeVault({lib.copy_key(SLUG, sha(_bytes(n))): _bytes(n) for n in (1, 2, 3, 9)})
    fake.objects[lib.ledger_key(SLUG)] = L.dump_ledger(L.Ledger(entries=(BASE, OLD, NEW)))
    return fake, _vault(tmp_path, fake)


def _retire(vault: LA.Vault, eid: str, confirm: str | None = None) -> dict:
    return R.run(vault, KIND, eid, by="Pat SMD", why=WHY, confirm=confirm, at=AT)


def test_a_retired_example_is_out_of_use_with_who_when_and_why_and_its_file_untouched(
    tmp_path: Path,
) -> None:
    fake, vault = _seat(tmp_path)
    dry = _retire(vault, R.entry_id(OLD))
    assert dry["status"] == "dry_run" and fake.puts == []  # the dry run writes nothing
    assert (
        _retire(vault, R.entry_id(OLD), confirm="0" * 16)["status"] == "rejected"
        and fake.puts == []
    )
    done = _retire(vault, R.entry_id(OLD), confirm=dry["digest"])
    assert done["status"] == "installed", done
    ledger = _ledger(fake)
    assert ledger.examples_for(KIND, None, None) == (NEW,)  # never returned again
    gone = [e for e in ledger.superseded if R.entry_id(e) == R.entry_id(OLD)]
    assert [e.retired for e in gone] == [{"by": "Pat SMD", "at": AT, "why": WHY}]
    assert ledger.entry_for(KIND, None) == BASE
    assert (
        lib.previous_ledger_key(SLUG) in fake.objects
    )  # the ledger before, kept as every write keeps it
    assert not any(k.startswith(lib.copy_key(SLUG, "")) for k in fake.deletes)  # no file removed


def test_retiring_an_item_twice_changes_nothing(tmp_path: Path) -> None:
    fake, vault = _seat(tmp_path)
    _retire(vault, R.entry_id(OLD), confirm=_retire(vault, R.entry_id(OLD))["digest"])
    before, puts = fake.objects[lib.ledger_key(SLUG)], list(fake.puts)
    again = R.run(
        vault, KIND, R.entry_id(OLD), by="Pat SMD", why=WHY, confirm=None, at="2026-12-09T09:00:00Z"
    )
    assert (
        again["status"] == "unchanged"
        and fake.puts == puts
        and fake.objects[lib.ledger_key(SLUG)] == before
    )


def test_a_base_in_use_is_never_retired_and_once_replaced_it_may_be(tmp_path: Path) -> None:
    fake, vault = _seat(tmp_path)
    refused = _retire(vault, R.entry_id(BASE))
    assert (
        refused["status"] == "rejected" and "accept its replacement first" in refused["reasons"][0]
    )
    assert fake.puts == []
    replaced = L.accept(
        _ledger(fake), _entry(9, L.STYLES)
    )  # its replacement accepted: BASE is superseded
    fake.objects[lib.ledger_key(SLUG)] = L.dump_ledger(replaced)
    done = _retire(vault, R.entry_id(BASE), confirm=_retire(vault, R.entry_id(BASE))["digest"])
    assert done["status"] == "installed"
    ledger = _ledger(fake)
    assert ledger.entry_for(KIND, None).file_id == "file-0009"
    assert [e.retired["why"] for e in ledger.superseded if e.file_id == "file-0001"] == [WHY]


@pytest.mark.parametrize(
    ("eid", "by", "why", "said"),
    [
        ("file-7777@v1", "Pat SMD", WHY, "holds no entry"),
        ("file-0002@v1", " ", WHY, "retired.by is empty"),
        ("file-0002@v1", "Pat SMD", "", "retired.why is empty"),
    ],
)
def test_an_unknown_id_or_an_unnamed_retirement_is_refused(
    tmp_path: Path, eid: str, by: str, why: str, said: str
) -> None:
    fake, vault = _seat(tmp_path)
    out = R.run(vault, KIND, eid, by=by, why=why, confirm=None, at=AT)
    assert out["status"] == "rejected" and said in out["reasons"][0] and fake.puts == []


def test_a_retired_entry_among_those_in_use_is_no_ledger() -> None:
    doc = {"schema_version": 1, "entries": [], "superseded": []}
    raw = L.parse_ledger(L.dump_ledger(L.Ledger(entries=(OLD,))))
    import json

    doc = json.loads(L.dump_ledger(raw))
    doc["entries"][0]["retired"] = {"by": "Pat SMD", "at": AT, "why": WHY}
    assert any("belongs in superseded" in p for p in L.validate_ledger(doc))
