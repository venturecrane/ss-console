"""Reader as an input (design 2026-11-06, piece 7): each kind's reader from the
document-kind registry, and the record beside each document naming the reader
and the profile in effect (``operator_connector_sdk.library.readers``).

The proof: the record names the reader and the existing profile that carried
it, and a reader with no profile of its own is carried by the path's base, said
so.
"""

from __future__ import annotations

import pytest

from operator_connector_sdk.library import readers


# ---- the registry's reader, and the record --------------------------------------------------


@pytest.mark.parametrize(
    "path,kind,variant,want",
    [
        (readers.DEMAND_TASK, "demand_letter", "pre_suit", ("adjuster", "registry", "adjuster")),
        (readers.DEMAND_TASK, "demand_letter", "litigation", ("opposing_counsel", "variant", "firm_base")),
        (readers.DRAFTING_TASK, "mediation_brief", None, ("mediator", "registry", "court")),
        (readers.DRAFTING_TASK, "discovery_set", None, ("opposing_counsel", "registry", "court")),
        (readers.DRAFTING_TASK, "discovery_response", None, ("opposing_counsel", "registry", "court")),
        (readers.DRAFTING_TASK, "memo", None, ("internal", "registry", "internal")),
        (readers.DRAFTING_TASK, "depo_outline", None, ("internal", "registry", "internal")),
        (readers.CHAT_TOOL, "memo", None, ("internal", "registry", "firm_base")),
        (readers.CHAT_TOOL, "letter", None, (None, "addressee_unknown", "firm_base")),
    ],
)
def test_each_kind_has_its_registry_reader_and_only_an_existing_profile(path, kind, variant, want):
    got = readers.record(path, kind, variant)
    assert (got["reader"], got["reader_from"], got["profile"]) == want
    assert readers.record_problems(got) == []
    assert got["profile_lives_in"]


def test_a_letter_takes_its_addressees_reader_when_the_roles_name_one():
    got = readers.record(readers.CHAT_TOOL, "letter", addressee="adjuster")
    assert (got["reader"], got["reader_from"], got["profile"]) == ("adjuster", "addressee_role", "firm_base")
    assert readers.record(readers.CHAT_TOOL, "letter", addressee="nobody")["reader"] is None
