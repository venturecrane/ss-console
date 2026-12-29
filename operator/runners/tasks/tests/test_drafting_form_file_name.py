"""A filled form's file name for a party whose printed name holds a path separator or a refused character
(tasks/drafting/forms/propound.py ``file_name``, records_contract.file_names). Invented names."""

from __future__ import annotations

from pathlib import Path

import pytest

from tasks.drafting.forms import propound


@pytest.mark.parametrize(
    ("party", "tail"),
    [
        ("JOHN SMITH, individually and d/b/a SMITH TRUCKING", "JOHN SMITH, individually and d-b-a SMITH TRUCKING.pdf"),
        ("ACME\\WEST LLC", "ACME-WEST LLC.pdf"),
        ("RE: KIT VALE.", "RE KIT VALE.pdf"),
    ],
)
def test_a_party_name_never_makes_the_forms_name_a_path(party: str, tail: str) -> None:
    name = propound.file_name(1, party)
    assert Path(name).name == name and name.endswith(f" - {tail}") and name.startswith("Form Interrogatories, Set")
