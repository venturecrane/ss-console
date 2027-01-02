"""THE RAILS (2027-01-01): what a litigation list's $0 dry child (document_deliverables/support/litigation_dry.py) ends on, as
it was before the code moved, kept in rails_litigation_ending.json. Every matter, name and date is invented
(litigation_testkit.py). The other four programs: document_deliverables/tests/test_rails_endings.py.

After a deliberate change: ``RAILS_WRITE=1`` and this file writes the ending there is now.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from pathlib import Path

import fitz
import pytest

from litigation_testkit import M1, LitSeat, make_task, matter_docs
from tasks.dry_seat import WRITES_LOG, DryRunSeat
from document_deliverables.matter_file.paid.stub_client import StubClient
from test_litigation_dry_child import _lay_reads, _pricing, _run, _saved_reads, no_network

__all__ = ["_pricing", "no_network"]  # the fixtures
ENDING = Path(__file__).with_name("rails_litigation_ending.json")


def _words(at: Path) -> str:
    """A filed document's own words and parts, without the times, the id and the packing its file carries."""
    if not zipfile.is_zipfile(at):
        with fitz.open(at) as pdf:
            return hashlib.sha256("\f".join(str(page.get_text()) for page in pdf).encode()).hexdigest()
    with zipfile.ZipFile(at) as z:
        parts = [(n, z.read(n)) for n in sorted(z.namelist()) if not n.startswith("docProps/")]
    return hashlib.sha256(repr(parts).encode()).hexdigest()


@pytest.mark.parametrize("saved", [True, False])
def test_the_dry_child_ends_as_it_did(tmp_path: Path, no_network: list[object], saved: bool) -> None:
    make_task(tmp_path / "dry")
    laid = _lay_reads(_saved_reads(tmp_path), tmp_path / "dry" / "data") if saved else 0
    fake, out, client = LitSeat({M1: matter_docs()}), tmp_path / "out", StubClient()
    v = _run(tmp_path, "dry", DryRunSeat(fake, out, slug="example-seat", probe="/x/seat-probe.sh"), client).run()
    log = (out / WRITES_LOG).read_text() if (out / WRITES_LOG).is_file() else ""
    got = {
        "ending": [v.verdict, v.reason],
        "reads_laid": laid,
        "model_asked": len(client.calls),
        "filed": {p.name: _words(p) for p in (out / "filed").iterdir()} if (out / "filed").is_dir() else {},
        "sent": re.findall(r"<workspace_seat\.\w+>", log),
    }
    assert fake.created == fake.sent == no_network == []
    kept = json.loads(ENDING.read_text(encoding="utf-8")) if ENDING.is_file() else {}
    name = "saved reads laid" if saved else "no saved reads"
    if os.environ.get("RAILS_WRITE"):
        ENDING.write_text(json.dumps({**kept, name: got}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    else:
        assert json.loads(json.dumps(got)) == kept[name]
