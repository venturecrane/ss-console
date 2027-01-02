"""A checked list is expanded only against the numbers the form carries."""

from __future__ import annotations

import pytest

from tasks.drafting.forms import checked


def test_validate_count_checksum() -> None:
    with pytest.raises(checked.CheckedError, match="not in the form's order"):
        checked.validate(["2.2", "2.1"], 2)
    with pytest.raises(checked.CheckedError, match="9.9 is not"):
        checked.validate(["9.9"], 1)
