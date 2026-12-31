"""``record.page`` says whether SMD was paged, so a caller that pages once can page again after one that did not go."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from document_deliverables import record


@pytest.mark.parametrize(("url", "code", "went"), [("https://hc.invalid/x", 0, True), ("https://hc.invalid/x", 22, False),
                                                   ("", 0, False)])  # fmt: skip
def test_a_page_that_did_not_go_says_so(monkeypatch: pytest.MonkeyPatch, url: str, code: int, went: bool) -> None:
    monkeypatch.setenv("OPS_HC_URL", url)
    monkeypatch.setattr(record.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=code))
    assert record.page("monitor row1 invented") is went
