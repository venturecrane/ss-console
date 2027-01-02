"""The drafting task's deterministic parts: the firm inputs' closed schema, the
envelope, the Howell table, the caption diff, and the section 2030.050 rule.

Every value is invented. Each rule has a case that must FAIL alongside the
case that passes, so a check that cannot fail is caught here.
"""

from __future__ import annotations


import pytest
import yaml
from drafting_testkit import make_inputs
from tasks.drafting import render
from tasks.drafting import firm as firm_mod

# ---- firm inputs ---------------------------------------------------------------------


def test_the_inputs_load_and_every_file_is_pinned(tmp_path):
    root = make_inputs(tmp_path / "in")
    firm = firm_mod.load(root)
    assert firm.model("compose") == "claude-sonnet-5"
    assert firm.rehearsal_matters == ("OPS-LIBRARY",)
    (root / "house-style.md").write_text("edited by hand", encoding="utf-8")
    with pytest.raises(firm_mod.DraftingConfigError, match="does not match the pin"):
        firm_mod.load(root)


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda d: d["budget"].update(per_job_cap=5), "unknown key"),
        (lambda d: d.update(switches={}), "unknown section"),
        (lambda d: d.update(levers={"check_scope": "all"}), "levers.check_scope"),
        (lambda d: d["classes"].pop("depo_outline"), "classes.depo_outline: required"),
        (lambda d: d["format"]["mediation_brief_sections"].pop(), "exactly 11"),
        (lambda d: d["format"].update(discovery_label_style="italic"), "discovery_label_style"),
        (lambda d: d["classes"]["memo"]["prompts"].pop("audit"), "prompts: expected exactly"),
        (lambda d: d["inputs"].pop("pos.md"), "attachments.pos: pos.md is not pinned"),
        (lambda d: d["selection"].pop("exclude_name_patterns"), "exclude_name_patterns: required"),
        (lambda d: d["models"].update(compose="claude-unknown-9"), "no known output maximum"),
        (lambda d: d["format"]["layout"]["memo"].update(spacing=2), "layout.memo.spacing: unknown key"),
        (lambda d: d["format"]["layout"]["mediation_brief"].update(heading_underline=[True]), "expected bool3"),
        (lambda d: d["format"]["layout"].update(letter={}), "layout.letter: unknown class"),
    ],
)
def test_a_schema_miss_refuses_rather_than_defaulting(tmp_path, mutate, match):
    root = make_inputs(tmp_path / "in")
    data = yaml.safe_load((root / "drafting-firm.yaml").read_text())
    mutate(data)
    (root / "drafting-firm.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(firm_mod.DraftingConfigError, match=match):
        firm_mod.load(root)
    assert firm_mod.main([str(root)]) == 1


def test_delivery_is_optional_and_absent_means_no_rehearsal_matter(tmp_path):
    root = make_inputs(tmp_path / "in")
    data = yaml.safe_load((root / "drafting-firm.yaml").read_text())
    data.pop("delivery")
    (root / "drafting-firm.yaml").write_text(yaml.safe_dump(data))
    assert firm_mod.load(root).rehearsal_matters == ()


# ---- the Howell table --------------------------------------------------------------------

EOB = {"id": "e1", "name": "Northfield PT EOB.pdf"}


# ---- section 2030.050: cumulative ----------------------------------------------------------


def _set(n: int, responding: str = "DELTA EXAMPLE") -> str:
    items = "\n\n".join(f"SPECIAL INTERROGATORY NO. {i}\n\nState a fact." for i in range(1, n + 1))
    return (
        "| | |\n| --- | --- |\n| PROPOUNDING PARTY: | GAMMA EXAMPLE |\n"
        f"| RESPONDING PARTY: | {responding} |\n\n# DEFINITIONS\n\n{items}\n\n**PROOF OF SERVICE**\n\nServed.\n"
    )


def _digest(*lines: str) -> str:
    return "## MEDICAL | x\nnothing\n\n## DISCOVERY-SETS\n" + "\n".join(lines) + "\n\n## FILES-SEEN\n- x\n"


PRIOR20 = "Special Interrogatories, Set One | One | Gamma Example -> Delta Example | special interrogatories | 20 | 03/01/2026 | FILE: SROG set one.pdf, p. 1"
PRIOR10 = PRIOR20.replace("| 20 |", "| 10 |")
UNREADABLE = PRIOR20.replace("| 20 |", "| not readable |")
#: The served copy: the set's own title and its proof of service.
SERVED = {
    "SROG set one.pdf": (
        "PLAINTIFF GAMMA EXAMPLE'S SPECIAL INTERROGATORIES, SET ONE\nPROPOUNDING PARTY: GAMMA EXAMPLE\n"
        "RESPONDING PARTY: DELTA EXAMPLE\nSET NO.: ONE\n...\nPROOF OF SERVICE\nServed by mail."
    )
}
#: The 2026-10-12 incident's shape: a matter memo ABOUT discovery, indexed as a set.
MEMO_ROW = (
    "Sprogs uploaded | not readable | Gamma Example -> Delta Example | special interrogatories | not readable | "
    "undated | FILE: Note re discovery.pdf, p. 1"
)
MEMO = {"Note re discovery.pdf": "DRAFTED FORM ROGS, RFAS AND SPROGS UPLOADED TO THE RESPONSE TOOL."}
UNSERVED = {
    "SROG set one.pdf": (
        "PLAINTIFF GAMMA EXAMPLE'S SPECIAL INTERROGATORIES, SET ONE\nPROPOUNDING PARTY: GAMMA EXAMPLE\n"
        "RESPONDING PARTY: DELTA EXAMPLE\nDraft, not served."
    )
}


@pytest.mark.parametrize(
    "n, lines, corpus, attach",
    [
        (20, [PRIOR20], SERVED, True),  # (a) 20 + 20 served before
        (36, [], {}, True),  # (b) 36, no prior
        (20, [PRIOR10], SERVED, False),  # (c) 20 + 10
        (20, [PRIOR20], {}, False),  # a row no served copy bears out never counts
        (20, [PRIOR20], UNSERVED, False),  # the set itself, but nothing shows it served
        (36, [UNREADABLE], SERVED, True),  # over on this set alone; paragraph 4 to the attorney
        (20, [UNREADABLE], SERVED, False),  # an unreadable count never turns into a declaration
        (35, [MEMO_ROW], MEMO, False),  # the incident: exactly 35 and a memo about discovery
        (20, [PRIOR20.replace("Delta Example", "Someone Else")], SERVED, False),  # prior to another party
        (35, [], {}, False),
    ],
)
def test_the_declaration_rule_counts_only_served_prior_sets(n, lines, corpus, attach):
    d = render.decl_decision(_set(n), _digest(*lines), corpus)
    assert d.attach is attach


#: The same rows and copy for a set of requests for admission (section 2033.050).
RFA20 = PRIOR20.replace("Special Interrogatories", "Requests for Admission").replace(
    "special interrogatories", "requests for admission"
)
RFA_SERVED = {k: v.replace("SPECIAL INTERROGATORIES", "REQUESTS FOR ADMISSION") for k, v in SERVED.items()}


@pytest.mark.parametrize(
    "n, lines, corpus, attach",
    [
        (20, [RFA20], RFA_SERVED, True),
        (36, [], {}, True),
        (20, [RFA20], {}, False),  # a row no served copy bears out never counts
        (20, [PRIOR20], SERVED, False),  # interrogatories never count toward the admissions limit
        (20, [RFA20.replace("Delta Example", "Someone Else")], RFA_SERVED, False),
        (35, [], {}, False),
    ],
)
def test_an_admission_set_counts_only_served_prior_admission_sets(n, lines, corpus, attach):
    doc = _set(n).replace("SPECIAL INTERROGATORY NO.", "REQUEST FOR ADMISSION NO.")
    d = render.decl_decision(doc, _digest(*lines), corpus)
    assert d.variant == "requests_for_admission" and d.this_set == n
    assert d.attach is attach


def test_a_set_whose_parties_are_not_stated_never_gets_a_declaration_from_a_prior_set():
    unstated = _set(20, responding="`{{FILL: responding party | pleading}}`")
    d = render.decl_decision(unstated, _digest(PRIOR20), SERVED)
    assert d.attach is False and d.unreadable


def test_the_drafters_refusal_and_the_notes_split():
    doc, notes = render.split_notes("# Draft\n\nBody.\n\n=== ATTORNEY NOTES ===\n\n## NOT IN RECORD\n")
    assert "ATTORNEY NOTES" not in doc and notes.startswith("## NOT IN RECORD")


def test_a_digest_without_discovery_sets_reads_no_prior():
    assert render.prior_sets("## MEDICAL\nx\n") == []
    assert len(render.prior_sets(_digest(PRIOR20, PRIOR20))) == 1  # deduplicated across chunks
