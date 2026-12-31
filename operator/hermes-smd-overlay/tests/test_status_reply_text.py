"""Each job lane's status tool hands the model the reply the broker rendered.

Since 2026-11-04 the broker adds ``reply_text`` (one text) or ``reply_texts``
(a held wording's choices) to a single-job status read, rendered by the same
code the bound send enforces (``workspace_broker/reply_text.py``). The overlay
renders nothing; it only must not drop the key while it projects the job, or
the DELIVER turn would have counts and no words, the shape that let the model
compose. FALSIFIER: remove ``reply_text`` from a lane's projected keys.
"""

from __future__ import annotations

import json

import pytest

TASK = "01M5ABCDEFGHJKMNPQRSTVWXYZ"
TEXT = "The ranked list is filed in the firm's Operator Library.\n\nNothing has been sent to anyone outside the firm."


class _Client:
    def __init__(self, task: dict) -> None:
        self.task = task

    def _one(self, *_a, **_k):
        return {"ok": True, "job": dict(self.task)}

    status = demand_status = drafting_status = litigation_status = _one
    negotiation_status = note_status = _one


WORK_KINDS = [
    # (submodule or "" for the package, tool, the job the broker returned)
    ("litigation", "litigation_task_status", {"state": "delivered", "reply_text": TEXT}),
    (
        "negotiation",
        "negotiation_task_status",
        {"kind": "notice", "state": "delivered", "message": "x", "reply_text": TEXT},
    ),
    ("demand", "demand_task_status", {"state": "delivered", "reply_text": TEXT}),
    ("drafting", "drafting_task_status", {"state": "delivered", "reply_text": TEXT}),
    ("", "_medchron_task_status", {"state": "delivered", "reply_text": TEXT}),
]


@pytest.mark.parametrize(("sub", "tool", "task"), WORK_KINDS, ids=[t for _s, t, _j in WORK_KINDS])
def test_the_status_tool_keeps_the_brokers_reply_text(
    sub: str, tool: str, task: dict, monkeypatch
) -> None:
    from tests.conftest import load_plugin

    pkg = load_plugin("hermes-smd-tasks")
    mod = getattr(pkg, sub) if sub else pkg
    monkeypatch.setattr(mod, "TasksBrokerClient", lambda: _Client(task))
    out = json.loads(getattr(mod, tool)({"task_id": TASK}))
    assert out["job"]["reply_text"] == TEXT


def test_a_held_wordings_choices_survive_the_projection(monkeypatch) -> None:
    from tests.conftest import load_plugin

    mod = load_plugin("hermes-smd-tasks").litigation
    texts = ["Nothing was changed: Pat ...", "Nothing was changed: Sam ..."]
    monkeypatch.setattr(
        mod, "TasksBrokerClient", lambda: _Client({"state": "held", "reply_texts": texts})
    )
    assert json.loads(mod.litigation_task_status({"task_id": TASK}))["job"]["reply_texts"] == texts
