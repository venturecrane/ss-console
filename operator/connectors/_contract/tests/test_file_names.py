"""A party's printed name as a part of a file name (records_contract.file_names). Invented names."""

from __future__ import annotations

from pathlib import Path

import pytest

from records_contract import file_names


@pytest.mark.parametrize(
    ("printed", "want"),
    [
        ("JOHN SMITH, individually and d/b/a SMITH TRUCKING", "JOHN SMITH, individually and d-b-a SMITH TRUCKING"),
        ("ACME\\WEST LLC", "ACME-WEST LLC"),
        ("RE: KIT VALE", "RE KIT VALE"),
        ('OLA "THE BOSS" MARSH*?<>|', "OLA THE BOSS MARSH"),
        ("ROE HAULING, INC.", "ROE HAULING, INC"),
        ("  DANA\tROE\n ", "DANA ROE"),
    ],
)
def test_a_party_name_never_makes_a_file_name_a_path_or_refused(printed: str, want: str) -> None:
    got = file_names.part(printed)
    assert got == want
    # Whatever the caption prints, the name is one file name: its last part is all of it.
    name = f"Form Interrogatories, Set One - {got}.pdf"
    assert Path(name).name == name and not any(c in name for c in ':*?"<>|')
