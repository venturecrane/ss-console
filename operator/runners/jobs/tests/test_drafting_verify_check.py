"""The authority store (``drafting/verify/authorities``) round-trips its files. Synthetic values."""

from __future__ import annotations

from pathlib import Path

import pytest
from jobs.drafting.verify import authorities


# ---- the tests -------------------------------------------------------------------------------


def test_authority_store_files_round_trip(tmp_path: Path) -> None:
    d = tmp_path / "authorities"
    d.mkdir()
    cite = "Howell v. Hamilton Meats & Provisions, Inc. (2011) 52 Cal.4th 541"
    (d / f"{authorities.slug(cite)}.md").write_text(
        authorities.render_entry(cite, "https://x.test", "2026-11-04", "Text.")
    )
    (d / "broken.md").write_text("no frontmatter")
    with pytest.raises(authorities.AuthorityError):
        authorities.Store.from_dir(d)
    (d / "broken.md").unlink()
    st = authorities.Store.from_dir(d)
    assert st.lookup(cite) is not None and st.citation(authorities.slug(cite)) == cite
    assert st.passage("nope", ["x"]) == ""
    long = "a" * 40_000 + " paid or incurred " + "b" * 40_000
    assert (
        "paid or incurred" in authorities.cut(long, ["incurred"]) and len(authorities.cut(long, ["incurred"])) < 10_000
    )
