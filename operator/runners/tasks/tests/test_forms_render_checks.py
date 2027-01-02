"""The firm's form-responses policy is refused when a sentence, a label or a key is wrong.
Every sentence, name and value here is invented for the test."""

from __future__ import annotations

from typing import Any

import pytest

from tasks.drafting.forms import render_body


def test_policy_errors() -> None:
    with pytest.raises(render_body.PolicyError):
        render_body.policy_from_mapping({"sentences": {"none": "x"}})
    with pytest.raises(render_body.PolicyError):
        render_body.policy_from_mapping({**_policy_raw(), "label": "NO {x}"})
    with pytest.raises(render_body.PolicyError):
        render_body.policy_from_mapping({**_policy_raw(), "extra": 1})


def _policy_raw() -> dict[str, Any]:
    return {"sentences": {"none": "a", "no_information": "b", "not_applicable": "c"}}
