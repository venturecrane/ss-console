"""An exhibit's title needs no agent proposal: code reads provider names from the head of each page.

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

COUNSELOR = "Rowan Ellery Tate, LMFT"


def _pages(texts: dict[str, list[str]]) -> Any:
    return lambda f: texts.get(f, [])


def test_the_head_of_a_page_gives_a_person_with_a_credential_and_a_facility_never_a_page_title() -> None:
    page = (
        f"{COUNSELOR}  |  Suite 210, 14 Invented Row\n"
        "Harborview Wellness Clinic, 400 Example Ave\n"
        "PROGRESS NOTE\n"
        "Emergency Department Record\n"
        "Physical Therapy Evaluation\n"
        "Client reports improved sleep."
    )
    got = LH.names([page])
    assert {COUNSELOR, "Rowan Ellery Tate", "Harborview Wellness Clinic"} <= got
    assert not got & {"PROGRESS NOTE", "Emergency Department Record", "Physical Therapy Evaluation"}
    # Only the head of the page: a name in the body is not a letterhead.
    body = "\n".join(["x"] * LH.HEAD_LINES + ["Lantern Hill Medical Center"])
    assert "Lantern Hill Medical Center" not in LH.names([body])


def _bundle(head_on: list[bool]) -> tuple[dict[str, str], dict[str, list[str]]]:
    texts = {}
    for i, on in enumerate(head_on, start=1):
        head = f"{COUNSELOR}\nSuite 210, 14 Invented Row\n" if on else "Fax cover\n"
        texts[f"S{i}.pdf"] = [f"{head}Session {i}. Client reports improved sleep.", "Plan: continue weekly."]
    return dict.fromkeys(texts, EX.UNATTRIBUTED), texts


def test_a_bundle_whose_provider_is_only_in_letterhead_lines_is_titled_with_it_with_no_proposal() -> None:
    # No proposal, no visit row, no label: the pool is only what code read off the pages.
    first, texts = _bundle([True, True, True])
    pool = set().union(*(LH.names(t) for t in texts.values()))
    got = PG.titles(dict(first), first, set(), pool, {}, _pages(texts))
    assert set(got.values()) == {COUNSELOR}  # the fuller printed form stands for the name alone


def test_a_letterhead_name_on_two_of_three_files_titles_nothing() -> None:
    first, texts = _bundle([True, True, False])
    pool = set().union(*(LH.names(t) for t in texts.values()))
    assert COUNSELOR in pool
    got = PG.titles(dict(first), first, set(), pool, {}, _pages(texts))
    assert set(got.values()) == {EX.UNATTRIBUTED}


def test_the_group_step_titles_an_unattributed_file_from_its_letterhead_alone(tmp_path: Path) -> None:
    # Through the kind: the therapy file's provider is read by no visit row and no label, and the agent proposes
    # nothing for it; its pages print a practice's name at their head.
    file = "Palo_Verde_PT_Records.pdf"
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    for e in ctx.results["measure"]["entries"]:
        if any(c["file"] == file for c in e["cites"]):
            e["provider"] = ""
    labels = ctx.results["labels"]
    texts = json.loads(ctx.kept(labels["texts"]))
    for k in [k for k in texts if k.startswith(file + "#")]:
        texts[k] = texts[k].replace("PALO VERDE PHYSICAL THERAPY", "LAKESHORE REHAB CENTER")
        labels["labels"].get(k, {})["facility"] = ""
    labels["texts"] = ctx.keep("texts.json", json.dumps(texts).encode())
    assert s.run(ctx)[0] == "file"
    group = ctx.results["group"]
    assert not any(v["name"] == "LAKESHORE REHAB CENTER" for v in group["groups"])  # never proposed
    assert group["file_provider"][file] == "LAKESHORE REHAB CENTER"
