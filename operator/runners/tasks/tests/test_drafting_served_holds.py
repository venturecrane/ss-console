"""Per-paper holds and the finder's evidence rules (``served_holds.py``, 2026-11-30).

One paper the finder cannot settle is HELD for SMD (an SMD set with a plain
reason) and the task drafts the rest; only a task whose every set is held stops.
Every name, number and date is invented; the read is injected (no model).
"""

from __future__ import annotations

import json

import pytest
from tasks.drafting import served
from tasks.drafting import served_holds as holds
from test_drafting_served_find import CLIENT, DEF


@pytest.fixture(autouse=True)
def _firm_told(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests read the lines a held set gives the firm: the switch on
    (``served_holds.TELL_FIRM``; off is ``test_drafting_hold_firm_switch.py``)."""
    from tasks.drafting import served_holds

    monkeypatch.setattr(served_holds, "TELL_FIRM", True)


# ---- the closed file: a held row, and files written before the key ----------------------------


def test_a_hand_served_json_written_before_the_held_key_still_validates(tmp_path):
    srog_text = "\n".join(f"SPECIAL INTERROGATORY NO. {i}:\nState example fact {i}." for i in range(1, 4))
    old = {"sets": [
        {"set_type": "special_interrogatories", "set_number": 1, "propounding_party": DEF,
         "responding_party": CLIENT, "request_count": 3, "request_text": srog_text, "drafted_by": "operator"},
        # A form set held by #4267, before ``held`` existed: SMD's, its source named, no count.
        {"set_type": "form_interrogatories", "set_number": 1, "propounding_party": DEF,
         "responding_party": CLIENT, "drafted_by": "smd", "source": "f1"},
    ]}  # fmt: skip
    got = served.parse(json.dumps(old).encode(), tmp_path, [CLIENT])
    assert [s.held for s in got] == ["", ""] and got[1].request_count is None


# ---- what the firm and SMD read for a held paper ---------------------------------------------

_FILL = {"word": "Plaintiff", "role": "plaintiff", "label": "x", "party": "y", "name": "n.pdf", "names": "n.pdf",
         "theirs": "1", "ours": "2", "lines": "a", "line": "b"}  # fmt: skip


def test_every_hold_reason_is_either_reviewed_or_prepared_never_both():
    reasons = {v for k, v in vars(holds).items() if k[0] != "_" and k.isupper() and isinstance(v, str) and "SMD" in v}
    assert set(holds.REVIEW).isdisjoint(holds.PREPARED) and reasons == set(holds.REVIEW) | set(holds.PREPARED)
    assert all(holds.reviewing(t.format(**_FILL)) for t in holds.REVIEW)
    assert not any(holds.reviewing(t.format(**_FILL)) for t in holds.PREPARED)
