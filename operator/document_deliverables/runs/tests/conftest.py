"""The ``rt`` fixture: a runtime on its own tmp_path (both files and the lock), so tests run in parallel."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.tests._support import make_runtime


@pytest.fixture
def rt(tmp_path: Path) -> Runtime:
    return make_runtime(tmp_path)
