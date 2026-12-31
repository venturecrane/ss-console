"""What the library holds of the firm's served form sets, per attorney (document_deliverables/support/form_sets.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_current_copies_for_another_attorney_are_their_own_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three current-form copies, all another attorney's. The library read says
    none_for_attorney (never none_current), and the note says so. FALSIFIER: fold the two facts into one bool and
    the note claims the library holds none of the firm's served sets."""
    from document_deliverables.support import form_sets

    rows = [{"file": f"{c}.pdf", "form": form_sets.FORM, "revision": form_sets.CURRENT, "attorney": "Other Partner"}
            for c in "abc"]  # fmt: skip
    (tmp_path / form_sets.INDEX).write_text(json.dumps(rows))
    monkeypatch.setattr(form_sets, "attorney_has_copy", lambda folder, attorney: False)
    held = form_sets.counts(tmp_path, "Jane Associate")
    assert held["forms_state"] == form_sets.NONE_FOR_ATTORNEY and held["forms_ready"] is False
    assert form_sets.counts(tmp_path / "empty", "Jane Associate")["forms_state"] == form_sets.NONE_CURRENT
    assert form_sets.counts(tmp_path, None)["forms_state"] == form_sets.READY
