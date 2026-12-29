"""A firm's pinned style profiles (``paper_profiles``): a response
(``responses_to_<type>``) is pinned the same way as a set sent out. Every name
is invented; no model is called.
"""

from __future__ import annotations

from tasks.drafting import paper_profiles

SROG = "special_interrogatories"
R_SROG = f"responses_to_{SROG}"


def test_responses_profiles_are_pinned_like_sets():
    assert paper_profiles.validate({R_SROG: {"path": "x"}, "responses_to_form_interrogatories": {"path": "y"}}) == []
    assert paper_profiles.validate({"responses_to_bogus": {"path": "x"}})
