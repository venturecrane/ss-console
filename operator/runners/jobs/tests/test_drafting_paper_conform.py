"""A first draft put into the firm's habits from its pinned style profile
(``paper/conform.py``, called from ``finish._render_unit``).

Both kinds a firm sends: a set sent out (keyed by its set type) and a
response (``responses_to_<type>``). With no profile pinned the job never
calls it and the delivered file is what it was. A departure the code does not
rewrite goes in the attorney notes and never holds the job. Every name, term
and profile value is invented; no model is called.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from drafting_testkit import ScriptedClient, make_inputs, make_job, seat_with, standard_docs
from jobs_testkit import make_pdf
from jobs.drafting import paper_profiles
from jobs.drafting.paper import conform
from jobs.drafting.paper.profile import StyleProfile, Template
from jobs.drafting.run import DraftingRun
from test_drafting_run import CHECKER, DISCOVERY_DRAFT
from test_drafting_served import ResponsesClient, _response_doc, _set, _write_served

SROG = "special_interrogatories"
R_SROG = f"responses_to_{SROG}"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path: Path) -> Path:
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _profile(kind: str, **values) -> StyleProfile:
    base = {
        "definitions.present": [True],
        "definitions.numbered": [False],
        "term_quote.mark": ["curly"],
        "term_quote.punct": ["inside"],
    }
    base.update({k.replace("__", "."): v for k, v in values.items()})
    return StyleProfile(type=kind, firm="Example Firm", documents=4, templates=[Template("A", 4, base)])


def _inputs(root: Path, profiles: dict[str, StyleProfile | str]) -> Path:
    """The firm's inputs with each profile written, pinned and named in ``paper_profiles``."""
    make_inputs(root)
    y = root / "drafting-firm.yaml"
    data = yaml.safe_load(y.read_text(encoding="utf-8"))
    for kind, prof in profiles.items():
        rel = f"profiles/{kind}.json"
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(prof, StyleProfile):
            prof.save(p)
        else:
            p.write_text(prof, encoding="utf-8")
        data["inputs"][rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        data.setdefault(paper_profiles.KEY, {})[kind] = {"path": rel}
    y.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return root


def _job(
    tmp_path: Path, pricing: Path, client, cls: str, request: str, profiles: dict, extra: list | None = None
) -> tuple[DraftingRun, list]:
    inputs = _inputs(tmp_path / "inputs", profiles)
    docs = [*standard_docs(), *(extra or [])]
    jd = make_job(tmp_path / "job", cls=cls)
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": request}))
    log: list[str] = []
    r = DraftingRun(
        jd,
        inputs_dir=str(inputs),
        pricing=str(pricing),
        seat_factory=lambda: seat_with(docs),
        client=client,
        log=log.append,
        readback_pause=0.0,
    )
    return r, log


def _paras(r: DraftingRun, v) -> list[str]:
    import docx

    from jobs.demand import deliver

    draft = next(f for f in v.files if f.get("role", "draft") == "draft")
    path = deliver.out_dir(r.data) / draft["name"]
    return [p.text for p in docx.Document(str(path)).paragraphs if p.text.strip()]


def _notes(r: DraftingRun) -> list[str]:
    return [n for p in sorted(r.data.rglob("rendered.json")) for n in json.loads(p.read_text())["notes"]]


def _set_job(tmp_path, pricing, profiles):
    request = "Please draft special interrogatories, set one."
    client = ScriptedClient(draft=DISCOVERY_DRAFT)
    r, log = _job(tmp_path, pricing, client, "discovery_set", request, profiles)
    return r, r.run(), log


RESPONSE_WITH_DEFS = _response_doc("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 2).replace(
    "# RESPONSES\n\n",
    '# DEFINITIONS\n\n1. "RESPONDING PARTY" means Gamma Example.\n\n'
    '2. "VEHICLE" or "VEHICLES", means the invented truck.\n\n# RESPONSES\n\n',
)


#: The served paper as the matter file holds it: caption, its own definitions,
#: then the requests. The job's request text is cut from it at the first label.
PAPER = (
    "PROPOUNDING PARTY: Delta Example Corporation\nRESPONDING PARTY: Gamma Example\nSET NO.: One\n\n"
    "DEFINITIONS\n\n{defs}\n\n" + "\n\n".join(f"REQUEST NO. {i}: Example request {i}." for i in (1, 2))
)


def _response_job(tmp_path, pricing, profiles, paper: str | None = None):
    """A response job whose served set was found in the matter file (its
    ``source``: a document the job pulls and reads like any other); ``paper``
    None: a set SMD named by hand, with no paper behind it."""
    client = ResponsesClient(by_label={"Responses to Special Interrogatories, Set One": RESPONSE_WITH_DEFS})
    extra = [] if paper is None else [("d9", "Special Interrogatories.pdf", make_pdf(paper.split("\n\n")), "f-plead")]
    r, log = _job(
        tmp_path, pricing, client, "discovery_response", "Please draft responses to the discovery on matter 100001.",
        profiles, extra,
    )  # fmt: skip
    (r.data / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"], "matter_number": "100001"}))
    _write_served(r.job.job_dir, [{**_set(SROG, 2, "operator"), **({"source": "d9"} if paper else {})}])
    return r, r.run(), log


# ---- the rewrite itself ----------------------------------------------------------------------

DRAFT = """# TITLE

## DEFINITIONS

The following definitions apply.

1. "YOU" means the responding party.

2. "VEHICLE" or "VEHICLES", means the invented truck of {{FILL: date}}.

## SPECIAL INTERROGATORIES

SPECIAL INTERROGATORY NO. 1:

State all facts "YOU" contend show "VEHICLE" means nothing.
"""


def test_the_openings_take_the_firms_habits_and_nothing_else_moves():
    prof = _profile(SROG, plural_join=["and"])
    out, said = conform.draft(DRAFT, prof)
    assert "“YOU” means the responding party." in out  # no comma added where the draft had none
    # Words between and after the terms are as drafted, whatever the firm's join.
    assert "“VEHICLE” or “VEHICLES”, means the invented truck of {{FILL: date}}." in out
    assert "1. " not in out.split("## SPECIAL")[0]  # unnumbered, as the firm's papers are
    # Every line that is not a definition's opening is as drafted, the requests included.
    keep = [ln for ln in DRAFT.splitlines() if not ln[:3].strip(". ").isdigit()]
    assert keep == [ln for ln in out.splitlines() if not ln.startswith("“")]
    assert said and "template A" in said[0]


def test_numbering_is_added_where_the_firm_numbers_and_only_when_the_draft_is_one_way():
    unnumbered, _ = conform.draft(DRAFT, _profile(SROG))
    again, _ = conform.draft(unnumbered, _profile(SROG, definitions__numbered=[True]))
    assert "1. “YOU” means" in again and "2. “VEHICLE” or “VEHICLES”, means" in again
    mixed = DRAFT.replace('2. "VEHICLE"', '"VEHICLE"')
    out, _ = conform.draft(mixed, _profile(SROG, definitions__numbered=[True], term_quote__mark=["straight"]))
    assert '1. "YOU" means' in out and '\n"VEHICLE" or "VEHICLES", means' in out  # numbers left as drafted


def test_a_field_the_firms_papers_disagree_on_is_left_as_drafted():
    prof = _profile(SROG, term_quote__mark=["curly", "straight"], term_quote__punct=["inside", "outside"])
    out, _ = conform.draft(DRAFT, prof)
    assert '"YOU" means' in out and '"VEHICLES", means' in out


def test_no_definitions_or_no_template_changes_nothing():
    plain = "# TITLE\n\nSPECIAL INTERROGATORY NO. 1:\n\nState facts.\n"
    assert conform.draft(plain, _profile(SROG)) == (plain, [])
    assert conform.draft(DRAFT, StyleProfile(type=SROG)) == (DRAFT, [])


ONE = '# T\n\n## DEFINITIONS\n\n"YOU" means the invented party.\n\n## SPECIAL INTERROGATORIES\n\nAsk.\n'


@pytest.mark.parametrize("punct", ["inside", "outside"])
def test_no_comma_is_added_where_the_draft_has_none(punct):
    # r56: the profile measures that comma on a plural's first term and on
    # "X," as used herein, means; neither calls for one before "means".
    out, _ = conform.draft(ONE, _profile(SROG, term_quote__punct=[punct]))
    assert "“YOU” means the invented party." in out
    assert out.count(",") == ONE.count(",")


def test_a_comma_the_draft_has_is_moved_or_taken_off_and_a_period_never():
    outside = ONE.replace('"YOU" means', '"YOU", means')
    assert "“YOU,” means" in conform.draft(outside, _profile(SROG))[0]
    assert "“YOU” means" in conform.draft(outside, _profile(SROG, term_quote__punct=["none"]))[0]
    dotted = ONE.replace('"YOU" means', '"U.S." means')
    out, _ = conform.draft(dotted, _profile(SROG, term_quote__punct=["none"]))
    assert "“U.S.” means" in out


def test_a_request_after_a_label_the_region_does_not_know_is_never_touched():
    # r56: FORM INTERROGATORY is no label to the section finder, so the section
    # ran into the requests and a request opening "PROPERTY" means was renumbered.
    md = (
        '# T\n\n## DEFINITIONS\n\n"YOU" means the invented party.\n\n'
        'FORM INTERROGATORY NO. 1.1:\n\n"PROPERTY" means, as YOU use it, what?\n'
    )
    out, said = conform.draft(md, _profile(SROG, definitions__numbered=[True]))
    assert out == md and "left as drafted" in said[0]  # a quoted line after the section: not sure


def test_a_section_with_a_quoted_paragraph_it_cannot_read_is_left_as_drafted():
    # r56: only the capitalized opening was numbered and curled; the rest stayed.
    md = ONE.replace(
        '"YOU" means the invented party.\n',
        '"YOU" means the invented party.\n\n"Document" means any invented writing.\n\n'
        'The term "CAR" means the invented car.\n',
    )
    out, said = conform.draft(md, _profile(SROG, definitions__numbered=[True]))
    assert out == md
    assert said and "left as drafted" in said[0]


def test_quote_marks_stay_when_a_definition_quotes_something_else():
    md = ONE.replace("the invented party.", 'the invented party and its "agents".')
    out, _ = conform.draft(md, _profile(SROG, definitions__numbered=[True]))
    assert '1. "YOU" means the invented party and its "agents".' in out  # numbered; no mixed quote marks


def test_a_quoted_term_with_a_number_is_no_request_label():
    md = ONE.replace('"YOU" means the invented party.', '"YOU" means the party.\n\n"RECORD NO. 1" means a page.')
    out, _ = conform.draft(md, _profile(SROG))
    assert "“YOU” means" in out and "“RECORD NO. 1” means" in out


def test_numbers_are_added_only_when_every_paragraph_is_an_opening():
    md = ONE.replace("invented party.\n", "invented party.\n\n(a) and each invented agent.\n")
    out, _ = conform.draft(md, _profile(SROG, definitions__numbered=[True]))
    assert "\n“YOU” means" in out and "1." not in out  # quotes taken, numbers left as drafted


SERVED = 'SPECIAL INTERROGATORY NO. 1: "YOU" means the invented party. State facts.'


def test_a_response_restating_the_served_definitions_is_left_as_drafted():
    # r56: the opponent's quoted definitions were restyled and their verb changed.
    md = ONE.replace('"YOU" means', '1. "YOU" or "YOUR" means')
    prof = _profile(R_SROG, plural_join=["and"], definitions__numbered=[False])
    assert conform.draft(md, prof, SERVED)[0] == md
    assert conform.draft(md, prof, None)[0] == md  # no served paper in hand: not sure
    own = conform.draft(md, prof, "SPECIAL INTERROGATORY NO. 1: State facts.")[0]
    assert "\n“YOU” or “YOUR” means" in own  # the response's own definitions take the marks, never a word
    # A served term as a PDF may extract it, spaces inside the quote marks.
    assert conform.draft(md, prof, "DEFINITIONS\n“ YOU ” means the invented defendant.")[0] == md


INSTRUCTED = (
    "# T\n\n## DEFINITIONS AND INSTRUCTIONS\n\n1. These invented requests are continuing.\n\n"
    '2. Answer each separately.\n\n{a}"YOU" means the invented party.\n\n{b}"PERSON" means a person.'
    "\n\n## SPECIAL INTERROGATORIES\n\nSPECIAL INTERROGATORY NO. 1:\n\nState facts.\n"
)


@pytest.mark.parametrize(("drafted", "numbered"), [(("", ""), True), (("3. ", "4. "), False)])
def test_numbers_shared_with_instructions_before_the_definitions_are_left_as_drafted(drafted, numbered):
    # r58: on, the definitions were numbered 1, 2 after instructions 1, 2; off, "3.", "4." were stripped.
    md = INSTRUCTED.format(a=drafted[0], b=drafted[1])
    out, _ = conform.draft(md, _profile(SROG, definitions__numbered=[numbered]))
    assert f"\n{drafted[0]}“YOU” means" in out and f"\n{drafted[1]}“PERSON” means" in out
    assert out.replace("“", '"').replace("”", '"') == md


# ---- r57's repros: each changed words or left a half-styled section ---------------------------

H = "# T\n\n## DEFINITIONS\n\n"
T = "\n\n## SPECIAL INTERROGATORIES\n\nSPECIAL INTERROGATORY NO. 1:\n\nState facts.\n"


@pytest.mark.parametrize("join", ["or", "and"])
def test_two_quoted_terms_keep_their_joining_word_and_verb(join):
    # "PLAINTIFF" and "DEFENDANT" mean names two things, not a term and its plural.
    md = H + '"PLAINTIFF" and "DEFENDANT" mean the invented parties.\n\n"YOU" means Plaintiff.' + T
    out, _ = conform.draft(md, _profile(SROG, plural_join=[join]))
    assert "“PLAINTIFF” and “DEFENDANT” mean the invented parties." in out
    assert conform.draft(md, _profile(SROG, term_quote__mark=["straight"], plural_join=[join]))[0] == md


def test_a_case_number_wrapped_inside_a_definition_ends_nothing():
    md = H + '"ACTION" means the invented suit filed as\nCASE NO. 26-0001.\n\n"VEHICLE" means the truck.' + T
    out, _ = conform.draft(md, _profile(SROG, definitions__numbered=[True]))
    assert "1. “ACTION” means the invented suit filed as\nCASE NO. 26-0001.\n\n2. “VEHICLE” means" in out


def test_a_label_like_paragraph_inside_the_definitions_leaves_them_all_as_drafted():
    md = H + '"ACTION" means the invented suit filed as\n\nCASE NO. 26-0001.\n\n"VEHICLE" means the truck.' + T
    assert conform.draft(md, _profile(SROG, definitions__numbered=[True]))[0] == md


@pytest.mark.parametrize("label", ["Request No. 1:", "RESPONSE TO REQUEST NUMBER 1:", "Interrogatory 1:"])
def test_a_label_the_region_does_not_know_never_lets_the_rewrite_into_the_requests(label):
    md = H + "“YOU” means Plaintiff.\n\n“VEHICLE” means the truck.\n\n" + label + "\n\n“INCIDENT” means a thing.\n"
    out, said = conform.draft(md, _profile(SROG, term_quote__mark=["straight"], definitions__numbered=[True]))
    assert out == md and "left as drafted" in said[0]


@pytest.mark.parametrize(
    "body",
    [
        'As used below, “SUBJECT PROPERTY” refers to the lot.\n\n"YOU" means Plaintiff.',  # quote before the first
        '"YOU," means Plaintiff.\n"VEHICLE," means the truck.',  # two openings in one paragraph
        '"YOU" means Plaintiff, and\n"VEHICLE" means the truck.',  # a quote-led continuation line
    ],
)
def test_a_section_it_cannot_split_for_sure_is_left_as_drafted(body):
    md = H + body + T
    assert conform.draft(md, _profile(SROG, term_quote__mark=["straight"], term_quote__punct=["outside"]))[0] == md


def test_an_odd_profile_value_never_fails_the_job(tmp_path, pricing):
    # r56: a list where a value belongs loads, then the attorney note raised.
    r, v, _log = _set_job(tmp_path, pricing, {SROG: _profile(SROG, definitions__marker=[["caps"]])})
    assert v.outcome == "delivered", (v.stage, v.reason)

    odd = _profile(SROG, term_quote__mark=[["curly"]], plural_join=[{"x": 1}])

    class Run:
        cls, firm, logged = "discovery_set", object(), []

        def log(self, line):
            self.logged.append(line)

    class U:
        variant, instruction = SROG, None

    import unittest.mock as mock

    with (
        mock.patch.object(conform, "for_unit", return_value=odd),
        mock.patch.object(conform, "draft", side_effect=TypeError("x")),
    ):
        assert conform.at_render(Run(), U(), ONE) == (ONE, odd, (), ())
    assert any("not applied" in line for line in Run.logged)


def test_the_numbered_note_reads_as_a_sentence():
    assert (
        conform._YES_NO[False] == "this draft's definitions are not numbered; the firm's finished papers number them."
    )
    assert "yes" not in conform._YES_NO[True] and "no;" not in conform._YES_NO[True]


def test_the_profile_type_of_each_kind():
    assert conform.profile_type("discovery_set", SROG) == SROG
    assert conform.profile_type("discovery_response", SROG) == R_SROG
    assert conform.profile_type("mediation_brief", SROG) is None
    assert conform.profile_type("discovery_set", None) is None


def test_responses_profiles_are_pinned_like_sets():
    assert paper_profiles.validate({R_SROG: {"path": "x"}, "responses_to_form_interrogatories": {"path": "y"}}) == []
    assert paper_profiles.validate({"responses_to_bogus": {"path": "x"}})


def test_with_no_profile_pinned_the_firm_is_never_read():
    class NoRoot:
        data = {"paper_profiles": {SROG: {"path": "p.json"}}}

        @property
        def root(self):
            raise AssertionError("read the firm's files with no profile for this type")

    assert conform.for_unit(NoRoot(), "discovery_response", SROG, print) is None
    assert conform.for_unit(object(), "discovery_set", SROG, print) is None


# ---- the job: a set sent out -----------------------------------------------------------------


def test_a_set_sent_out_is_drafted_in_the_firms_habits(tmp_path, pricing):
    r, v, log = _set_job(tmp_path, pricing, {SROG: _profile(SROG)})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = _paras(r, v)
    assert "“INCIDENT” means the collision on January 15, 2026 (ER record 1-15-26, p. 1)." in text
    assert "“PERSON” means a natural person." in text
    assert any("firm style (template A)" in line for line in log)


def test_a_set_with_no_profile_pinned_is_delivered_as_drafted(tmp_path, pricing):
    r, v, log = _set_job(tmp_path, pricing, {})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = " ".join(_paras(r, v))
    assert '"INCIDENT" means' in text and "“" not in text
    assert not any("firm style" in line for line in log)
    assert not any(n.startswith("Firm style") for n in _notes(r))


def test_a_habit_left_unchanged_goes_in_the_attorney_notes_and_the_set_is_delivered(tmp_path, pricing):
    # The firm sets its Definitions title in capitals; code never rewrites a title.
    r, v, _log = _set_job(tmp_path, pricing, {SROG: _profile(SROG, definitions__marker=["caps"])})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert [n for n in _notes(r) if n.startswith("Firm style")] == [
        "Firm style, the Definitions title: this draft has bold; the firm's finished papers have capitals."
    ]


def test_a_set_in_every_habit_the_firm_keeps_has_no_style_note(tmp_path, pricing):
    r, v, _log = _set_job(tmp_path, pricing, {SROG: _profile(SROG, definitions__marker=["bold"])})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not [n for n in _notes(r) if n.startswith("Firm style")]


def test_a_profile_that_does_not_read_delivers_the_set_as_drafted(tmp_path, pricing):
    r, v, log = _set_job(tmp_path, pricing, {SROG: "not json"})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert '"INCIDENT" means' in " ".join(_paras(r, v))
    assert any("profile does not read" in line for line in log)


# ---- the job: a response ---------------------------------------------------------------------


def test_a_response_is_drafted_in_the_firms_habits(tmp_path, pricing):
    paper = PAPER.format(defs='"INCIDENT" means the invented collision.')
    r, v, _log = _response_job(tmp_path, pricing, {R_SROG: _profile(R_SROG, plural_join=["and"])}, paper)
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = _paras(r, v)
    assert "“RESPONDING PARTY” means Gamma Example." in text
    assert "“VEHICLE” or “VEHICLES”, means the invented truck." in text  # its words and commas as drafted
    assert not [n for n in _notes(r) if n.startswith("Firm style")]


def test_a_response_whose_served_paper_defines_the_same_terms_keeps_their_words(tmp_path, pricing):
    # r57: the served set's request text starts at its first label, so the
    # opponent's definitions are not in it; the guard reads the whole paper.
    paper = PAPER.format(defs='"VEHICLE" or "VEHICLES" means the invented truck.')
    r, v, log = _response_job(tmp_path, pricing, {R_SROG: _profile(R_SROG)}, paper)
    assert v.outcome == "delivered", (v.stage, v.reason)
    plan = json.loads((r.data / "served-plan.json").read_text())["sets"][0]
    assert "VEHICLE" not in plan["request_text"]  # what the drafter is given never holds them
    text = " ".join(_paras(r, v))
    assert '"VEHICLE" or "VEHICLES", means the invented truck.' in text and "“" not in text
    assert any("served paper may define" in line for line in log)


def test_a_response_to_a_set_with_no_paper_on_disk_is_left_as_drafted(tmp_path, pricing):
    r, v, log = _response_job(tmp_path, pricing, {R_SROG: _profile(R_SROG)})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert "“" not in " ".join(_paras(r, v))
    assert any("served paper may define" in line for line in log)


def test_a_response_with_only_a_set_profile_pinned_is_delivered_as_drafted(tmp_path, pricing):
    r, v, _log = _response_job(tmp_path, pricing, {SROG: _profile(SROG)})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = " ".join(_paras(r, v))
    assert '"RESPONDING PARTY" means' in text and "“" not in text
