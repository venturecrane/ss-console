"""Served-set reading: the finder stops and the amended ask, plus the synthetic matter-file shapes the served tests share.

Each falsifier is a synthetic matter file (every name, number and date
invented). The read is injected: no test calls a model. The shapes follow the
2026-11-20 measurement of real served sets: REQUESTING as often as
PROPOUNDING PARTY, bare "n." numbering under a section heading, blank
"RESPONSE:" lines, the Judicial Council form typed by its footer, and every set
listed twice as identical bytes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tasks.drafting import outcome, served

CLIENT = "Gamma Example"
DEF = "DELTA EXAMPLE CORPORATION"
CAPTION = (
    "ALPHA EXAMPLE (SBN 000001)\nAttorneys for Defendant DELTA EXAMPLE CORPORATION\n"
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nGAMMA EXAMPLE, Plaintiff,\nv.\n"
    "DELTA EXAMPLE CORPORATION, Defendant.\nCase No. 30-0001\n"
)


def head(title: str, asking: str = "REQUESTING", set_word: str = "ONE") -> str:
    return (
        CAPTION + f"DEFENDANT DELTA EXAMPLE CORPORATION'S {title}, SET {set_word}\n"
        f"{asking} PARTY: Defendant {DEF}\nRESPONDING PARTY: Plaintiff GAMMA EXAMPLE\nSET NO.: {set_word}\n"
    )


def bare(heading: str, n: int) -> str:
    defs = "DEFINITIONS\n1. YOU means the responding party.\n2. INCIDENT means the collision.\n"
    items = "\n".join(f"{i}. State example fact {i}.\nRESPONSE:\n" for i in range(1, n + 1))
    return f"{defs}{heading}\n{items}"


END = "Dated: October 1, 2026\nBETA EXAMPLE\nPROOF OF SERVICE\nServed by mail on October 1, 2026.\n"
FORM_PAGE = "DISC-001\nFORM INTERROGATORIES - GENERAL\nSec. 17.1 REQUESTS FOR ADMISSION\nPage {n} of 8\n"


def srog(n: int = 22, asking: str = "REQUESTING") -> list[str]:
    return [head("SPECIAL INTERROGATORIES", asking), bare("SPECIAL INTERROGATORIES", n), END]


def rfp(n: int = 19) -> list[str]:
    title = "DEMAND FOR PRODUCTION AND INSPECTION OF DOCUMENTS"
    return [head(title, "PROPOUNDING"), bare(title, n), END]


def form() -> list[str]:
    return [FORM_PAGE.format(n=i) for i in range(1, 9)]


#: What a served response paper of ours shows: its proof of service (``served_papers.was_served``).
SERVED_ON = "PROOF OF SERVICE\nServed by email on October 30, 2026.\n"


def response(kind_title: str, responding: str = "Plaintiff GAMMA EXAMPLE") -> list[str]:
    return [
        CAPTION + f"PLAINTIFF GAMMA EXAMPLE'S RESPONSES TO {kind_title}, SET ONE\n"
        f"PROPOUNDING PARTY: Defendant {DEF}\nRESPONDING PARTY: {responding}\nSET NO.: ONE\n",
        "RESPONSE TO SPECIAL INTERROGATORY NO. 1: Gamma Example.\n",
        SERVED_ON,
    ]


def matter(tmp_path: Path, docs: list[dict], facts: dict | None = None) -> tuple[Path, Path]:
    data, jd = tmp_path / "job" / "data", tmp_path / "job"
    (data / "text").mkdir(parents=True)
    ext, corpus, listing = [], [], []
    for d in docs:
        tp = data / "text" / f"{d['id']}.txt"
        # A Word file's text carries no page marks (``stages/extract``): "text" is written as is.
        body = d["text"] if "text" in d else "\n".join(f"[p.{i}]\n{t}" for i, t in enumerate(d["pages"], 1))
        tp.write_text(body, encoding="utf-8")
        ext.append({"id": d["id"], "name": d["name"], "folder": d.get("folder", "/Discovery"),
                    "kind": d.get("kind", "file"), "ext": d.get("ext", ".pdf"), "text_path": str(tp),
                    "pages": len(d.get("pages", [1])), "transcribe": []})  # fmt: skip
        corpus.append({"id": d["id"], "sha256": d.get("sha", d["id"]), "path": d.get("path", "")})
        listing.append({"id": d["id"], "name": d["name"], "created": d.get("created", "2026-10-02T09:00:00")})
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ext), encoding="utf-8")
    (data / "corpus.json").write_text(json.dumps(corpus), encoding="utf-8")
    (data / "manifest.json").write_text(json.dumps(listing), encoding="utf-8")
    (data / "facts.json").write_text(json.dumps(facts or {"client_names": [CLIENT]}), encoding="utf-8")
    return data, jd


def values(set_type: str, count: int, *, date: str | None = "2026-10-01", **over) -> dict:
    v = {"set_type": set_type, "set_number": 1, "propounding_party": f"Defendant {DEF}",
         "responding_party": "Plaintiff GAMMA EXAMPLE", "request_count": count, "date_served": date}  # fmt: skip
    return {**v, **over}


THREE = {
    "SPECIAL INTERROGATORIES, SET": values("special_interrogatories", 22),
    "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19),
    "DISC-001": values(
        "form_interrogatories",
        62,
        date=None,
        propounding_party="Delta Example Corporation",
        responding_party="Gamma Example",
    ),  # fmt: skip
}


def three_docs() -> list[dict]:
    return [
        {"id": "s1", "name": "Def SROGs Set One.pdf", "pages": srog()},
        {"id": "s1b", "name": "Def SROGs Set One.pdf", "pages": srog(), "sha": "s1", "folder": "/Discovery/Served"},
        {"id": "p1", "name": "Def RFPs.pdf", "pages": rfp()},
        {"id": "f1", "name": "Form Rogs.pdf", "pages": form()},
    ]


# ---- answered, prior drafts, the request ------------------------------------------------------


def _delivered(jd: Path, kind: str, doc: str, party: str = f"Defendant {DEF}", task: str = "01PRIORJOB") -> None:
    """An earlier Operator task on the same matter that delivered ``doc`` for one served set."""
    (jd / "job.json").write_text(json.dumps({"matter_id": "m-1"}))
    d = jd.parent / task
    (d / "data").mkdir(parents=True, exist_ok=True)
    (d / "job.json").write_text(json.dumps({"matter_id": "m-1"}))
    (d / "data" / served.PLAN).write_text(json.dumps({"sets": [
        {"set_type": kind, "set_number": 1, "propounding_party": party}]}))  # fmt: skip
    (d / "data" / served.OUTCOMES).write_text(json.dumps({"sets": [
        {"set": "x", "drafted_by": "operator", "status": "filed", "document": doc}]}))  # fmt: skip


# ---- the stops ---------------------------------------------------------------------------------


def test_every_finder_stop_is_a_reason_code_and_a_plan_stop_with_a_next_step():
    from tasks import task_notes

    assert set(served.FIND_STOPS) <= set(outcome.REASON_CODES) and set(served.FIND_STOPS) <= set(served.PLAN_STOPS)
    assert set(served.FIND_STOPS) <= set(task_notes.DRAFTING_NEXT)


# ---- the third $0 replay's shapes (2026-11-20; invented values) ------------------------------


@pytest.mark.parametrize(
    "request_text, amended",
    [
        ("Draft responses to their amended RFPs, responses are due on the 12th.", False),
        ("They served supplemental interrogatories; please draft responses.", False),
        ("Please prepare amended responses to the special interrogatories.", True),
        ("We need further responses to the form interrogatories on matter 100001.", True),
        ("Draft supplemental answers to the interrogatories.", True),
        ("Please amend our responses to the requests for production.", True),
    ],
)
def test_amended_matches_only_when_it_qualifies_our_responses(request_text, amended):
    """A1: the other side's amended or supplemental SETS are not a request for amended responses."""
    from tasks.drafting import served_papers

    assert served_papers.asks_amended(request_text) is amended
