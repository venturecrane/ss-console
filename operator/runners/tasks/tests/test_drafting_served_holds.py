"""Per-paper holds in the served file (2026-11-30).

One paper nobody can settle is HELD for SMD (an SMD set with a plain
reason) and the task drafts the rest; only a task whose every set is held stops.
Every name, number and date is invented.
"""

from __future__ import annotations

import json

from tasks.drafting import served
from served_set_kit import CLIENT, DEF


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
