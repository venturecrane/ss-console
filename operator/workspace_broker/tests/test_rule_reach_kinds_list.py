"""The broker carries a rule's reach for every kind on the firm's one list (2026-12-23).

Until now the broker bounded a rule at ten kinds (``rule_reach.MAX_KINDS = 10``),
the old length of the rules store's own list, and the signing attorney's
preference path refused a kind outside those ten. The list
(``shared/kinds_list.py``, generated from ``operator/contracts/document-kinds.yaml``)
now holds more, so a rule "for all our documents" (every kind) would have been
refused forever, and a complaint rule could never be kept. Names are made up.
"""

from __future__ import annotations

import pytest

from workspace_broker import preference_record, rule_reach
from workspace_broker.establishment_validation import EstablishmentValidationError

try:
    from shared import kinds_list
except ImportError:  # pragma: no cover - the jobs runner's venv
    from jobs import kinds_list  # pyright: ignore[reportMissingImports]

OWED = "01JABCDEFGHJKMNPQRSTVWXYZ0"


def test_the_bound_is_the_lists_length():
    assert rule_reach.MAX_KINDS == len(kinds_list.KEYS)


def test_a_rule_for_every_kind_on_the_list_is_carried():
    got = rule_reach.reach_of({"doc_kinds": list(kinds_list.KEYS)})
    assert got["doc_kinds"] == list(kinds_list.KEYS)


def test_one_more_than_the_list_is_refused():
    with pytest.raises(EstablishmentValidationError, match="distinct kind slugs"):
        rule_reach.reach_of({"doc_kinds": [*kinds_list.KEYS, "site_survey_report"]})


def test_the_signers_preference_path_takes_a_complaint():
    owed, _text, kind, signer, _prop = preference_record._checked(
        {"owed_id": OWED, "kind": "complaint", "signer": "Avery Quill", "quote": "Plead every element of each count."}
    )
    assert (owed, kind, signer) == (OWED, "complaint", "Avery Quill")


def test_the_signers_preference_path_refuses_a_kind_off_the_list():
    with pytest.raises(preference_record.NotTheirRule, match="not a kind"):
        preference_record._checked(
            {"owed_id": OWED, "kind": "site_survey_report", "signer": "Avery Quill", "quote": "Say it plainly."}
        )
