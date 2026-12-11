"""An exhibit's title needs no agent proposal: code reads provider names a page prints as its source.

Every provider, matter and person here is invented: none is built from a real matter (Law 15).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import letterhead as LH
from packs.law_ca.chronology import provider_groups as PG
from packs.law_ca.tests import chron_support as s
from records_contract import exhibits as EX

COUNSELOR = "Rowan Ellery Tate"
#: Prose of the kind every record carries: the job's ordinary words, in lowercase.
PROSE = (
    "the patient reports past medical history and past surgical history as reviewed; care timeline continued; "
    "hospital info sheet and department notes; class schedule; fax services were used to send records; "
    "board certified in internal medicine; services provided by the department."
)


def _pages(texts: dict[str, list[str]]) -> Any:
    return lambda f: texts.get(f, [])


def _names(pages: list[str]) -> set[str]:
    return LH.names(pages, LH.lowercase_words([*pages, PROSE]))


def test_a_provider_field_and_a_bare_name_give_the_person_with_no_credential() -> None:
    field = f"Session Summary\nTherapist: {COUNSELOR}\nDate of session: 01/02/2025\n{PROSE}"
    bare = f"{COUNSELOR}\nIndividual session\n{PROSE}"
    assert _names([field]) == {COUNSELOR}
    assert _names([bare]) == {COUNSELOR}


def test_headings_and_form_fields_give_no_candidate() -> None:
    page = (
        "PAST MEDICAL HISTORY\nPast Surgical History\nCare Timeline (continued)\nHospital INFO\n"
        "Department: Behavioral Health Services\nClass: Outpatient\n"
        f"{PROSE}"
    )
    fax = f"Fax Services  (555) 010-0199\n01/02/2025 10:41 Page 3 of 9\n{PROSE}"
    board = f"Board Certified in Internal Medicine\n{PROSE}"
    assert _names([page]) == set()
    assert _names([fax]) == set()
    assert _names([board]) == set()


def test_a_letterhead_with_its_address_gives_the_facility() -> None:
    page = f"Harborview Wellness Clinic\n400 Example Ave, Suite 2, Elmdale CA\n{PROSE}"
    assert _names([page]) == {"Harborview Wellness Clinic"}


def _bundle(head_on: list[bool]) -> tuple[dict[str, str], dict[str, list[str]]]:
    texts = {}
    for i, on in enumerate(head_on, start=1):
        head = f"Therapist: {COUNSELOR}\n" if on else "Session record\n"
        texts[f"S{i}.pdf"] = [f"{head}Session {i}. {PROSE}", "Plan: continue weekly."]
    return dict.fromkeys(texts, EX.UNATTRIBUTED), texts


def _pool(texts: dict[str, list[str]]) -> set[str]:
    lower = LH.lowercase_words([t for ts in texts.values() for t in ts])
    return set().union(*(LH.names(t, lower) for t in texts.values()))


def test_a_labelled_field_therapist_names_her_bundle_with_no_proposal() -> None:
    first, texts = _bundle([True, True, True])
    got = PG.titles(dict(first), first, set(), _pool(texts), {}, _pages(texts))
    assert set(got.values()) == {COUNSELOR}


def test_a_name_on_two_of_three_files_titles_nothing() -> None:
    first, texts = _bundle([True, True, False])
    assert COUNSELOR in _pool(texts)
    got = PG.titles(dict(first), first, set(), _pool(texts), {}, _pages(texts))
    assert set(got.values()) == {EX.UNATTRIBUTED}


def test_a_tie_in_printed_pages_goes_to_the_name_more_sources_gave_never_by_name_order() -> None:
    # Both printed on every page of both members; the stray header sorts first by name but one source gave it.
    texts = {"A.pdf": ["Aaron Stray Header. Oakmont General Hospital. Visit."],
             "B.pdf": ["Aaron Stray Header. Oakmont General Hospital. Labs."]}  # fmt: skip
    first = {"A.pdf": "Oakmont ED", "B.pdf": "Oakmont Labs"}
    texts = {f: [f"{first[f]}. {t[0]}"] for f, t in texts.items()}
    pool = {"Aaron Stray Header": 1, "Oakmont General Hospital": 3, "Oakmont ED": 1, "Oakmont Labs": 1}
    got = PG.titles(dict.fromkeys(first, "x"), first, set(), pool, {}, _pages(texts))
    assert set(got.values()) == {"Oakmont General Hospital"}


def test_a_shut_name_with_trailing_punctuation_stays_barred() -> None:
    texts = {f"C{i}.pdf": ["Coastline Records Group. Copy of records. Lindqvist Spine Clinic visit."] for i in (1, 2)}
    first = {"C1.pdf": "Lindqvist Spine Clinic", "C2.pdf": "Lindqvist Spine Clinic North"}
    texts["C2.pdf"] = ["Coastline Records Group. Copy. Lindqvist Spine Clinic North visit."]
    pool = {"Coastline Records Group.": 4, "COASTLINE  records group": 4}
    got = PG.titles(dict.fromkeys(first, "x"), first, {"Coastline Records Group"}, pool, {}, _pages(texts))
    assert not any("coastline" in v.casefold() for v in got.values()), got


def test_the_group_step_titles_an_unattributed_file_from_its_provider_field_alone(tmp_path: Path) -> None:
    # Through the kind: the therapy file's provider is read by no visit row and no label, the agent proposes
    # nothing for it, and its pages print a practice's name only as a provider field at their head.
    file = "Palo_Verde_PT_Records.pdf"
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    for e in ctx.results["measure"]["entries"]:
        if any(c["file"] == file for c in e["cites"]):
            e["provider"] = ""
    labels = ctx.results["labels"]
    texts = json.loads(ctx.kept(labels["texts"]))
    for k in [k for k in texts if k.startswith(file + "#")]:
        body = texts[k].replace("PALO VERDE PHYSICAL THERAPY", "Outpatient record")
        texts[k] = f"Provider: Lakeshore Rehab Partners\n{body}"
        labels["labels"].get(k, {})["facility"] = ""
    labels["texts"] = ctx.keep("texts.json", json.dumps(texts).encode())
    assert s.run(ctx)[0] == "file"
    group = ctx.results["group"]
    assert not any(v["name"] == "Lakeshore Rehab Partners" for v in group["groups"])  # never proposed
    assert group["file_provider"][file] == "Lakeshore Rehab Partners"
