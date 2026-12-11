"""Where a revision of a filed propounded set puts a new definition
(``revise/propounded_define.place``, the one rule both writers share), and
which writer a revision uses when the firm pins a style profile
(``paper_profiles.for_sets``).

The cause this defends: a definition that did not go in alphabetically went
to the end of the Definitions REGION, which runs to the next heading or bold
line or the first request, so it landed after the Instructions. Every set
here is invented and built in Word; the markdown writer reads it as the job
does (``prior.docx_to_md``), the paper writer reads the same file. $0.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import paper_testkit as kit
import pytest
from docx import Document
from test_drafting_revise_propounded_paper import _add_client, _kit_seat, _parts
from test_drafting_revise_propounded_run import NAMES, SROG, _run
from test_drafting_revise_propounded_run import world  # noqa: F401 - the seat fixture the job tests share

from jobs import filing
from jobs.drafting import paper_profiles
from jobs.drafting.paper import blocks, learn, ops as paper_ops
from jobs.drafting.paper.carry import Refused
from jobs.drafting.revise import prior, propounded as pp, propounded_define as pd, propounded_paper as ppr
from jobs.drafting.revise import propounded_set as ps

#: Not alphabetical, so a new term goes after the last one.
UNORDERED = ["“YOU,” means the invented responding party.", "“INCIDENT,” means the invented event."]
DEFINE = '"VEHICLE" means the invented car.'


def _set(
    tmp: Path,
    name: str,
    defs: list[str],
    after: list[tuple[str, str]],
    defs_title: str = "bold",
    topic: str = "vehicle topic",
) -> Path:
    """A set: caption, a Definitions titled ``defs_title`` (``bold``,
    ``heading`` or ``none`` for no Definitions at all), what follows them, two requests."""
    doc = Document()
    kit.caption(doc, "PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE", "ONE")
    if defs_title == "bold":
        kit._bold(doc, "DEFINITIONS")
    elif defs_title == "heading":
        doc.add_heading("DEFINITIONS", 2)
    for d in defs:
        doc.add_paragraph(d)
    for kind, text in after:
        kit._bold(doc, text) if kind == "bold" else doc.add_paragraph(text)
    for k in (1, 2):
        kit._bold(doc, f"SPECIAL INTERROGATORY NO. {k}:")
        doc.add_paragraph(f"State each fact about the invented {topic} {k}.")
    path = tmp / f"{name}.docx"
    doc.save(str(path))
    return path


def _md_order(md: str) -> list[str]:
    """The paragraphs from the Definitions title to the first request, in order."""
    start, end = md.index("DEFINITIONS"), md.index("SPECIAL INTERROGATORY NO. 1")
    paras = [p.strip().strip("*#").strip() for p in md[start:end].split("\n\n")]
    return [p for p in paras if p][1:]


def _paper_order(paper: Any) -> list[str]:
    texts = [b.text for b in paper.blocks]
    return texts[texts.index("DEFINITIONS") + 1 : texts.index("SPECIAL INTERROGATORY NO. 1:")]


#: Each layout the Definitions can be followed by, and the paragraphs after the new definition.
LAYOUTS = {
    "a bold Instructions title": ("bold", [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")]),
    "a capitals Instructions line": ("bold", [("p", "INSTRUCTIONS"), ("p", "Answer each one separately.")]),
    "a heading Definitions title": ("heading", [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")]),
    "the requests directly": ("bold", []),
}


@pytest.mark.parametrize("layout", sorted(LAYOUTS))
def test_a_new_last_definition_stays_inside_the_definitions(tmp_path: Path, layout: str) -> None:
    """FALSIFIER: insert at the end of the Definitions region, and in two of
    these four layouts (a capitals Instructions line, a heading
    Definitions title) the new definition lands after the Instructions."""
    title, after = LAYOUTS[layout]
    f = _set(tmp_path, "s", UNORDERED, after, title)
    want = [*UNORDERED, "“VEHICLE,” means the invented car.", *[t for _k, t in after]]
    md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
    assert why is None and _md_order(md) == want
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert _paper_order(rev.paper) == want  # the paper writer agrees, from the same file


def test_a_definition_goes_before_the_first_definition_that_uses_its_term(tmp_path: Path) -> None:
    """FALSIFIER: place by the alphabet or at the end only, and VEHICLE is
    defined after INCIDENT, which already uses it (the firm defines a term
    before its first use)."""
    defs = ["“YOU,” means the invented responding party.", "“INCIDENT,” means the invented crash of the vehicle."]
    f = _set(tmp_path, "s", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")])
    md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
    assert why is None
    assert [p.split(" means")[0] for p in _md_order(md)[:3]] == ["“YOU,”", "“VEHICLE,”", "“INCIDENT,”"]
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert [t.split(" means")[0] for t in _paper_order(rev.paper)[:3]] == ["“YOU,”", "“VEHICLE,”", "“INCIDENT,”"]


def test_numbered_definitions_number_the_new_one_and_those_after_it(tmp_path: Path) -> None:
    """FALSIFIER: number from the region's end, or skip the renumbering, and
    two definitions share a number or the Instructions hold one."""
    alpha = ['1. "INCIDENT" means the invented event.', '2. "YOU" means the invented responding party.']
    f = _set(tmp_path, "a", alpha, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")], "heading")
    md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
    assert why is None
    assert _md_order(md)[:3] == ['1. "INCIDENT" means the invented event.', '2. "VEHICLE" means the invented car.',
                                 '3. "YOU" means the invented responding party.']  # fmt: skip
    unordered = ['1. "YOU" means the invented responding party.', '2. "INCIDENT" means the invented event.']
    g = _set(tmp_path, "u", unordered, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")], "heading")
    md, why = pd.define(prior.docx_to_md(g), "VEHICLE", DEFINE)
    assert why is None
    assert _md_order(md) == [*unordered, '3. "VEHICLE" means the invented car.', "INSTRUCTIONS",
                             "Answer each one separately."]  # fmt: skip
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(g)), "VEHICLE", "means the invented car.")
    assert _paper_order(rev.paper)[2:4] == ['3. "VEHICLE" means the invented car.', "INSTRUCTIONS"]


def test_a_last_definitions_lettered_parts_stay_with_it(tmp_path: Path) -> None:
    """FALSIFIER: stop at the last definition's own line, or read a part in
    capitals as a title, and the new one splits IDENTIFY from its (a) and (b)."""
    for k, parts in enumerate((["(a) the invented name;", "(b) the invented address."],
                               ["(A) THE INVENTED NAME;", "(B) THE INVENTED ADDRESS."])):  # fmt: skip
        defs = ["“YOU,” means the invented responding party.", "“IDENTIFY,” means to state:", *parts]
        f = _set(tmp_path, f"s{k}", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")])
        md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
        assert why is None
        want = [*defs, "“VEHICLE,” means the invented car.", "INSTRUCTIONS", "Answer each one separately."]
        assert _md_order(md) == want
        rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
        assert _paper_order(rev.paper) == want


def test_a_title_the_reader_keeps_in_the_definitions_still_ends_the_last_one(tmp_path: Path) -> None:
    """A second bold title the reader takes for the Definitions' own
    ("DEFINITIONS AND INSTRUCTIONS NOTE") leaves its text attached to the last
    definition. FALSIFIER: end the last definition at its last block, and the
    paper writer puts the new one after that title's text, outside the
    definitions. (The same words as a plain line are the definition's own:
    only a whole section name is a title unmarked, final review 12-03.)"""
    note = "DEFINITIONS AND INSTRUCTIONS NOTE"
    f = _set(tmp_path, "s", UNORDERED, [("bold", note), ("p", "Answer each one separately.")])
    want = [*UNORDERED, "“VEHICLE,” means the invented car.", note, "Answer each one separately."]
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert _paper_order(rev.paper) == want
    md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
    assert why is None and _md_order(md) == want


class _FollowUps:
    """Follow-ups and additions whose words are the only uses of the new term."""

    def definition(self, term: str, quote: str) -> str:
        return f'"{term}" means the invented example car.'

    def additions(self, *a: Any, **k: Any) -> list[str]:
        return ["Describe the invented vehicle damage."]

    def follow_ups(self, *a: Any, **k: Any) -> list[tuple[int, str]]:
        return [(1, "Describe the vehicle you drove."), (2, "State the vehicle's invented color.")]


@pytest.mark.parametrize("kind", ["add follow-up questions", "add one more"])
def test_a_term_first_used_in_the_new_requests_goes_in_the_definitions(tmp_path: Path, kind: str) -> None:
    """The "add follow-ups" replay of 12-03: new requests AND a new term whose
    only uses are in them. FALSIFIER: count a use in a request as a first use,
    and the definition lands among the requests, outside the Definitions."""
    after = [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")]
    f = _set(tmp_path, "s", UNORDERED, after, topic="topic")  # the filed set never says "vehicle"
    md = prior.docx_to_md(f)
    unit = pp.read_unit(NAMES[SROG], SROG, md)
    asks = [pp.Op("add", kind, number_quote="one more" if "more" in kind else ""),
            pp.Op("define", "define vehicle", term="VEHICLE")]  # fmt: skip
    res = ps.ask_unit(md, unit, asks, _FollowUps())  # type: ignore[arg-type]
    assert any(o["op"] == "define" for o in res.ops) and any(o["op"] != "define" for o in res.ops)
    rev = paper_ops.run(paper_ops.read_filed(blocks.read_docx(f)), res.ops)
    want = [*UNORDERED, "“VEHICLE,” means the invented example car.", "INSTRUCTIONS", "Answer each one separately."]
    assert _paper_order(rev.paper) == want
    whole = ps.revise_unit(md, unit, asks, _FollowUps())  # type: ignore[arg-type]
    assert _md_order(whole.md) == want


def test_lettered_definitions_are_left_as_filed_with_the_reason(tmp_path: Path) -> None:
    """Definitions labelled "a.", "b." are not ones code reads: no definition
    is added and nothing moves (FALSIFIER: guess a place, and the set gains a
    paragraph in a form the firm never wrote)."""
    defs = ["a. “YOU,” means the invented responding party.", "b. “INCIDENT,” means the invented event."]
    f = _set(tmp_path, "s", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")])
    md = prior.docx_to_md(f)
    out, why = pd.define(md, "VEHICLE", DEFINE)
    assert out == md and "no Definitions code can read" in (why or "")
    with pytest.raises(Refused) as e:
        paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert e.value.code == "revise_define"


def test_a_set_with_no_definitions_is_left_as_filed_with_the_reason(tmp_path: Path) -> None:
    """FALSIFIER: make a Definitions section, and the set gains a title and a
    layout the attorney never asked for and no profile was consulted on."""
    f = _set(tmp_path, "s", [], [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")], "none")
    md = prior.docx_to_md(f)
    out, why = pd.define(md, "VEHICLE", DEFINE)
    assert out == md and "no Definitions code can read" in (why or "")
    with pytest.raises(Refused) as e:
        paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert e.value.code == "revise_define"


def test_a_revision_adding_no_definition_moves_none(tmp_path: Path) -> None:
    """FALSIFIER: touch the Definitions on every revision, and an add-only
    revision rewrites paragraphs the attorney never mentioned."""
    f = _set(tmp_path, "s", UNORDERED, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")])
    md = prior.docx_to_md(f)
    unit = pp.read_unit(NAMES[SROG], SROG, md)

    class Two:
        def additions(self, *a: Any, **k: Any) -> list[str]:
            return ["Describe the invented cause.", "Identify every invented witness."]

    res = ps.revise_unit(md, unit, [pp.Op("add", "add two more", number_quote="two more")], Two())  # type: ignore[arg-type]
    assert _md_order(res.md) == _md_order(md)
    paper = paper_ops.read_filed(blocks.read_docx(f))
    rev = paper_ops.run(paper, [{"op": "add", "items": ["Describe the invented cause."]}])
    defs_ids = set(paper.definitions_region.ids) | set(paper.instructions.ids)
    assert _paper_order(rev.paper)[: len(UNORDERED) + 2] == _paper_order(paper)[: len(UNORDERED) + 2]
    touched = {getattr(e, "id", None) or getattr(e, "after", None) for e in rev.edits}
    assert rev.edits and not touched & defs_ids


# ---- the second review's five (12-03) ----------------------------------------------------------------------
ZA = ["“ZEBRA,” means a horse.", "“APPLE,” means fruit."]
MANGO_MD, MANGO = '"MANGO" means the invented fruit.', "“MANGO,” means the invented fruit."


def _both(f: Path, term: str = "MANGO", md_text: str = MANGO_MD) -> tuple[list[str], list[str]]:
    """The Definitions-to-first-request paragraphs after each writer adds ``term``."""
    md, why = pd.define(prior.docx_to_md(f), term, md_text)
    assert why is None, why
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), term, md_text.split('" ', 1)[1])
    return _md_order(md), _paper_order(rev.paper)


@pytest.mark.parametrize("word", ["Instructions", "INSTRUCTIONS", "General Instructions", "Preliminary Statement",
                                  "General Objections", "instructions"])  # fmt: skip
@pytest.mark.parametrize("text", ["Answer each one fully.", "Answer each one fully, naming each MANGO."])
def test_f1_a_plain_section_word_ends_the_definitions(tmp_path: Path, word: str, text: str) -> None:
    """F1: a plain line naming a known section, in any case, opens that
    section. FALSIFIER: read only capitals or bold as a title, and MANGO lands
    after "Answer each one fully." (outside the Definitions), and an
    instruction that names MANGO reads as APPLE's use, so MANGO goes before it."""
    f = _set(tmp_path, "s", ZA, [("p", word), ("p", text)])
    assert _both(f) == ([*ZA, MANGO, word, text],) * 2


def test_f1_a_definition_line_without_a_period_is_not_a_section(tmp_path: Path) -> None:
    """Only a known section's name ends the Definitions: a part line with no
    period ("the invented striped horse") stays the definition's own."""
    defs = ["“ZEBRA,” means a horse.", "“APPLE,” means:", "the invented red fruit"]
    f = _set(tmp_path, "s", defs, [("p", "Instructions"), ("p", "Answer each one fully.")])
    assert _both(f) == ([*defs, MANGO, "Instructions", "Answer each one fully."],) * 2


@pytest.mark.parametrize("parts", [["A. THE INVENTED NAME;", "B. THE INVENTED ADDRESS."],
                                   ["1) THE INVENTED NAME;", "2) THE INVENTED ADDRESS."],
                                   ["(a) THE INVENTED NAME;", "(b) THE INVENTED ADDRESS."],
                                   ["A. the invented name;", "B. the invented address."]])  # fmt: skip
def test_f2_sub_parts_in_capitals_stay_with_their_definition(tmp_path: Path, parts: list[str]) -> None:
    """F2: "A. ...", "1) ...", "(a) ..." in capitals are parts of the
    definition above. FALSIFIER: read a capitals part as a title, and MANGO
    goes between APPLE and its parts."""
    defs = [*ZA, *parts]
    f = _set(tmp_path, "s", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one fully.")])
    assert _both(f) == ([*defs, MANGO, "INSTRUCTIONS", "Answer each one fully."],) * 2


def _never_before(got: list[str], term: str) -> None:
    """No paragraph before ``term``'s definition shows it in capitals (the lead's rule, 12-03)."""
    at = next(k for k, g in enumerate(got) if g.strip('“"').startswith(term))
    assert not any(pd.uses(term).search(g) for g in got[:at]), got


@pytest.mark.parametrize(("used", "first"), [("one who CARES for the invented horse", False),
                                             ("one who cares for the invented horse", False),
                                             ("the invented SCAR", False), ("the invented CARS", True),
                                             ("the invented cars", True), ("the invented car", True),
                                             ("the invented CAR", True)])  # fmt: skip
def test_f3_a_use_is_the_whole_term_or_its_plural(tmp_path: Path, used: str, first: bool) -> None:
    """F3: whole word, exact term, plural only +s (+es only after s, x, z,
    ch or sh). FALSIFIER: match "CAR" inside "CARES" or "SCAR", and CAR goes
    before ZEBRA; and the capitals step no longer writes "cares" as "CARES"."""
    defs = [f"“ZEBRA,” means {used}.", "“APPLE,” means fruit."]
    f = _set(tmp_path, "s", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one fully.")])
    want = ["CAR", "ZEBRA", "APPLE"] if first else ["ZEBRA", "APPLE", "CAR"]
    for got in _both(f, "CAR", '"CAR" means the invented vehicle.'):
        assert [g.split("”")[0].strip("“,") for g in got] == [*want, "INSTRUCTIONS", "Answer each one fully."]
        assert ("cares" in got[0] or "CARES" in got[0]) if "ares" in used.lower() else True  # left as filed
        _never_before(got, "CAR")


@pytest.mark.parametrize(("used", "first"), [("the invented person who drove", True), ("the invented PERSON", True),
                                             ("each invented Person", True), ("the invented personnel", False),
                                             ("the invented personal car", False)])  # fmt: skip
def test_f4_placement_reads_the_text_as_filed(tmp_path: Path, used: str, first: bool) -> None:
    """F4, as the lead settled it (12-03): the firm defines a term before its
    first use, and defining PERSON puts "person" in capitals
    (``capitalize``), so a lower-case "person" IS a use once filed; a word
    that only holds it ("personnel") is not. FALSIFIER: read the text before
    the capitals step, and ZEBRA files "the invented PERSON" above PERSON's
    definition."""
    defs = [f"“ZEBRA,” means {used}.", "“APPLE,” means fruit."]
    f = _set(tmp_path, "s", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one fully.")])
    want = ["PERSON", "ZEBRA", "APPLE"] if first else ["ZEBRA", "APPLE", "PERSON"]
    for got in _both(f, "PERSON", '"PERSON" means the invented human.'):
        assert [g.split("”")[0].strip("“,") for g in got] == [*want, "INSTRUCTIONS", "Answer each one fully."]
        _never_before(got, "PERSON")


@pytest.mark.parametrize(
    ("kinds", "seat", "want"),
    [
        ((SROG,), ppr.OBSERVE, ppr.ENFORCE),  # the pinned kind alone: the paper writer
        ((SROG, "requests_for_admission"), ppr.OBSERVE, ppr.OBSERVE),  # an unpinned kind too: the seat's switch
        (("requests_for_admission",), ppr.OBSERVE, ppr.OBSERVE),
        (("requests_for_admission",), ppr.ENFORCE, ppr.ENFORCE),  # the seat's switch, as before
        (("",), ppr.OBSERVE, ppr.OBSERVE),  # a set whose kind is not yet known
    ],
)
def test_f5_only_a_kind_with_a_pinned_profile_goes_to_the_paper_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kinds: tuple[str, ...], seat: str, want: str
) -> None:
    """F5: a firm pins a profile for special interrogatories only.
    FALSIFIER: switch the whole firm on any pinned profile, and its requests
    for admission revise with the paper writer and no profile of theirs."""
    monkeypatch.setattr(ppr, "current_mode", lambda log: seat)
    run = _bare_run(tmp_path / "r", {paper_profiles.KEY: {SROG: {"path": "profiles/srog.json"}}}, kinds)
    assert run._paper() is (want == ppr.ENFORCE)
    assert json.loads((run.data / "state.json").read_text())[ppr.SWITCH] == want


def test_f5_a_firm_pinning_nothing_keeps_todays_writer() -> None:
    """No firm pins ``paper_profiles`` today: every revision keeps the seat's switch."""
    assert not paper_profiles.for_sets({}, [SROG])
    assert not paper_profiles.for_sets({paper_profiles.KEY: {}}, [SROG, "requests_for_production"])


@pytest.mark.parametrize("title", ["bold", "heading"])
@pytest.mark.parametrize(("kind", "line"), [("p", "II. INSTRUCTIONS"), ("p", "B. INSTRUCTIONS"), ("p", "1. INSTRUCTIONS"),
                                            ("bold", "II. INSTRUCTIONS"), ("bold", "1. INSTRUCTIONS")])  # fmt: skip
def test_final_a_numbered_section_title_is_a_title_not_a_part(tmp_path: Path, title: str, kind: str, line: str) -> None:
    """Final review 1: a section title carrying a part number ("II.
    INSTRUCTIONS") opens that section. FALSIFIER: test for a part before the
    section name, and VEHICLE lands after the Instructions (a paper writer
    regression from main)."""
    after = [(kind, line), ("p", "Answer each one separately.")]
    f = _set(tmp_path, "s", UNORDERED, after, title)
    want = [*UNORDERED, "“VEHICLE,” means the invented car.", line, "Answer each one separately."]
    md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
    assert why is None and _md_order(md) == want
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert _paper_order(rev.paper) == want


@pytest.mark.parametrize(
    "defs",
    [
        ["“YOU,” means the invented responding party.", "“WRITING,” means as the invented code says, including:",
         "ANY HANDWRITING OR PRINTING"],
        ["“YOU,” means the invented responding party.", "“IDENTIFY,” means to state:",
         "Declaration of the invented witness"],
    ],
)  # fmt: skip
def test_final_a_continuation_line_stays_with_its_definition(tmp_path: Path, defs: list[str]) -> None:
    """Final review 2: a plain line is a title only when its WHOLE words name
    a section, or it is bold or a heading. FALSIFIER: take any capitals line,
    or any line opening with a section word ("Declaration of ..."), for a
    title, and VEHICLE cuts the definition from its last line."""
    f = _set(tmp_path, "s", defs, [("bold", "INSTRUCTIONS"), ("p", "Answer each one separately.")])
    want = [*defs, "“VEHICLE,” means the invented car.", "INSTRUCTIONS", "Answer each one separately."]
    md, why = pd.define(prior.docx_to_md(f), "VEHICLE", DEFINE)
    assert why is None and _md_order(md) == want
    rev = paper_ops.define(paper_ops.read_filed(blocks.read_docx(f)), "VEHICLE", "means the invented car.")
    assert _paper_order(rev.paper) == want


# ---- which writer: a firm with a profile -------------------------------------------------------------------
def _bare_run(tmp: Path, data: dict[str, Any], kinds: tuple[str, ...] = (SROG,)) -> Any:
    from jobs.drafting.revise.propounded_run import PropoundedSetRun

    run = PropoundedSetRun.__new__(PropoundedSetRun)
    run.data = tmp
    run.data.mkdir(parents=True, exist_ok=True)
    run.log = lambda m: None
    run.firm = SimpleNamespace(data=data)
    run.units = [{"name": f"{k}.docx", "file_id": f"f{n}", "set_type": k} for n, k in enumerate(kinds)]
    (run.data / "state.json").write_text("{}")
    return run


@pytest.mark.parametrize(
    ("pinned", "want"),
    [
        ({SROG: {"path": "profiles/srog.json"}}, ppr.ENFORCE),
        ({}, ppr.OBSERVE),
        ({"responses_to_special_interrogatories": {"path": "profiles/r.json"}}, ppr.OBSERVE),
    ],
)
def test_a_firm_that_pins_a_set_profile_revises_with_the_paper_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pinned: dict[str, Any], want: str
) -> None:
    """FALSIFIER: read only the seat's switch, and a firm with its profile on
    file revises with the writer that never reads it; switch on any profile at
    all, and a firm with only a response profile changes writers."""
    monkeypatch.setattr(ppr, "current_mode", lambda log: ppr.OBSERVE)
    run = _bare_run(tmp_path / "r", {paper_profiles.KEY: pinned} if pinned else {})
    assert run._paper() is (want == ppr.ENFORCE)
    assert json.loads((run.data / "state.json").read_text())[ppr.SWITCH] == want


def test_a_firm_with_a_profile_files_the_paper_writers_set(world, monkeypatch: pytest.MonkeyPatch) -> None:
    """The job end to end with the seat's switch off and a profile pinned:
    FALSIFIER: leave the switch in charge, and the markdown writer files."""
    import drafting_testkit
    import yaml

    seed = kit.set_docx(world / "learn.docx", kit.SetSpec(n=4, declaration=False))
    prof = learn.learn(SROG, [seed])
    made = drafting_testkit.make_inputs

    def with_profile(root: Path, **over: Any) -> Path:
        out = made(root, **over)
        (out / "profiles").mkdir(exist_ok=True)
        prof.save(out / "profiles" / "srog.json")
        data = yaml.safe_load((out / "drafting-firm.yaml").read_text())
        data[paper_profiles.KEY] = {SROG: {"path": "profiles/srog.json"}}
        data["inputs"]["profiles/srog.json"] = hashlib.sha256((out / "profiles" / "srog.json").read_bytes()).hexdigest()
        (out / "drafting-firm.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
        return out

    monkeypatch.setattr(drafting_testkit, "make_inputs", with_profile)
    monkeypatch.setattr(ppr, "current_mode", lambda log: ppr.OBSERVE)
    seat = _kit_seat(world)
    filed = seat.files["file-0001"][0]
    v, run = _run(world, seat, _add_client(), "Please add two more.")
    assert v.outcome == "delivered", (v.stage, v.reason)
    d = run.data / "units" / "00"
    ops = json.loads((d / ppr.OPS_FILE).read_text())
    (world / "f.docx").write_bytes(filed)
    ppr.render(world / "f.docx", ops, prof, world / "want.docx")
    assert _parts(seat.files["file-0001"][-1]) == _parts(filing.ready_bytes((world / "want.docx").read_bytes()))
