"""Revise mode (drafting/revise): an attorney's changes to a filed brief, made
to that brief, checked in code, filed as new versions of the same files.

Every name, number and sentence is invented (Example / Exampletown). No test
makes a model call: the model doorways are scripted, so each test pins what
CODE does with a model's answer, including a wrong one.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from tasks import work_kind_proof
from tasks.drafting.outcome import DraftingFailed
from tasks.drafting.revise import prior

BRIEF = """**SUPERIOR COURT OF THE STATE OF EXAMPLE**

| Plaintiff: Pat Example | Case No. CV-0001 |
| --- | --- |

# I. INTRODUCTION

Plaintiff Pat Example was injured on March 3, 2024, when a delivery van struck her car (FILE: Police Report.pdf, p. 2).

# IV. STATEMENT OF FACTS

The van ran a red light at Main and First (FILE: Police Report.pdf, p. 3). A witness saw it (Lee Dep. 12:4-9).

Ms. Example went by ambulance to Exampletown General (FILE: EMS Run Sheet.pdf, p. 1). She was admitted.

She followed up with Dr. Rowe for six months (FILE: Rowe Records.pdf, pp. 4-9). She still has pain.

# V. LIABILITY

A driver who runs a red light is negligent per se. Smith v. Jones (2001) 12 Cal.4th 345, 350. The van's driver ran the light.

# VI. DAMAGES

| Provider | Billed | Paid |
| --- | --- | --- |
| Exampletown General | $41,200.00 | $12,000.00 |
| Dr. Rowe | $8,100.00 | $3,000.00 |

Her past medical specials total $49,300.00 billed. Her future care is expected to continue.

# X. SUMMARY OF CASE VALUE

{{ATTORNEY: settlement authority, the target figure, and any bracket}}

# XI. CONCLUSION

Plaintiff asks the mediator to recognize the strength of her case.
"""

REQUEST = """Thanks. A few changes please:
1. Take out the record cites in the statement of facts.
2. Remove the case citations from the liability section.
3. Shorten the statement of facts to two paragraphs.
4. Break damages into Past Medical and Future Medical subheadings.
5. Double space the whole brief, headings too.
6. Make the table font 10 point.
7. In the conclusion change "recognize the strength of her case" to "value her case fairly".
8. The conclusion should ask for a fair resolution.
9. Add the surgeon's deposition testimony on causation.
"""


FACTS_SHORT = """# IV. STATEMENT OF FACTS

The van ran a red light at Main and First. A witness saw it.

Ms. Example went by ambulance to Exampletown General and followed up with Dr. Rowe for six months. She still has pain.

"""
LIABILITY_EDIT = """# V. LIABILITY

A driver who runs a red light is negligent per se. The van's driver ran the light.

"""
DAMAGES_EDIT = """# VI. DAMAGES

## Past Medical

| Provider | Billed | Paid |
| --- | --- | --- |
| Exampletown General | $41,200.00 | $12,000.00 |
| Dr. Rowe | $8,100.00 | $3,000.00 |

Her past medical specials total $49,300.00 billed.

## Future Medical

Her future care is expected to continue.

"""
CONCLUSION_EDIT = """# XI. CONCLUSION

Plaintiff asks the mediator to value her case fairly and to reach a fair resolution.
"""


def scripted_edit(overrides: dict[str, str] | None = None):
    """The edit doorway: the answer for a section, picked by its heading."""
    answers = {
        "IV. STATEMENT OF FACTS": FACTS_SHORT,
        "V. LIABILITY": LIABILITY_EDIT,
        "VI. DAMAGES": DAMAGES_EDIT,
        "XI. CONCLUSION": CONCLUSION_EDIT,
        **(overrides or {}),
    }
    calls: list[str] = []

    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        assert stage == "revise-edit"
        section = user.split("THE SECTION AS FILED:\n", 1)[1]
        head = section.splitlines()[0].lstrip("# ").strip()
        calls.append(head)
        return json.dumps({"text": answers[head]})

    ask.calls = calls  # type: ignore[attr-defined]
    return ask


# ---- the base: the filed brief, proven -----------------------------------------------------
@pytest.fixture
def renderer(tmp_path: Path):
    from drafting_testkit import make_inputs
    from tasks.drafting import firm as firm_mod
    from tasks.drafting import render

    fmt = firm_mod.load(str(make_inputs(tmp_path / "inputs"))).data["format"]

    def r(md: str, out: Path, layout: dict | None = None) -> Path:
        f = json.loads(json.dumps(fmt))
        if layout:
            f.setdefault("layout", {}).setdefault("mediation_brief", {}).update(layout)
        return render.render(md, "mediation_brief", out, f)[0]

    return r


def test_the_filed_docx_reads_back_into_markdown_that_prints_it(tmp_path, renderer) -> None:
    filed = renderer(BRIEF, tmp_path / "filed.docx")
    rec = prior.resolve(filed, [], lambda md, p: renderer(md, p), tmp_path)
    assert rec["source"] == "filed"
    assert prior.prove((tmp_path / "base.md").read_text(), filed, lambda md, p: renderer(md, p), tmp_path) == []


def test_the_prior_tasks_markdown_wins_only_when_it_prints_the_filed_file(tmp_path, renderer) -> None:
    filed = renderer(BRIEF, tmp_path / "filed.docx")
    stale = BRIEF.replace("She still has pain.", "She has recovered.")
    rec = prior.resolve(filed, [("prior_task", stale), ("prior_job2", BRIEF)], lambda md, p: renderer(md, p), tmp_path)
    assert rec["source"] == "prior_job2" and rec["tried"][0].startswith("prior_task:")


def test_a_base_nothing_proves_stops_before_any_edit(tmp_path, renderer) -> None:
    filed = renderer(BRIEF, tmp_path / "filed.docx")
    with pytest.raises(DraftingFailed, match="revise_base_unproven"):
        prior.resolve(filed, [], lambda md, p: renderer(md.replace("pain", "ache"), p), tmp_path)


# ---- new versions in place -----------------------------------------------------------------
class VersionSeat:
    """A matter with versioned files: a new version keeps the id and moves versionId."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = {fid: [b] for fid, b in files.items()}
        self.sent: list[str] = []
        self.moved_by_firm: set[str] = set()

    def _vid(self, fid: str) -> str:
        return f"{fid}{len(self.files[fid]):032x}"

    def file_meta(self, matter_id: str, fid: str) -> dict:
        return {
            "id": fid,
            "versionId": self._vid(fid),
            "isDeleted": False,
            "folder": {"id": "folder-0001"},
            "name": {"notes-0001": "Brief - attorney notes", "draft-0001": "Brief"}[fid],
            "fileExtension": ".docx",
            "sizeBytes": len(self.files[fid][-1]),
        }

    def mint(self, matter_id: str, ids: list[str]) -> list[dict]:
        return [{"id": i, "url": f"https://example.invalid/{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        blob = self.files[url.rsplit("/", 1)[1]][-1]
        dest.write_bytes(blob)
        return len(blob)

    def add_file_version(self, matter_id, fid, data, *, expected_version, expected_folder=None, expected_name=None):
        assert expected_version == self._vid(fid) and expected_folder == "folder-0001"
        assert expected_name == self.file_meta(matter_id, fid)["name"] + ".docx"
        self.sent.append(fid)
        self.files[fid].append(data)
        return {"fileId": fid}


def _plan(tmp_path: Path, seat: VersionSeat) -> list[dict]:
    out = []
    for role, fid, name in (
        ("draft", "draft-0001", "Brief.docx"),
        ("attorney_notes", "notes-0001", "Brief - attorney notes.docx"),
    ):
        new = tmp_path / f"new-{role}.docx"
        new.write_bytes(f"revised {role}".encode())
        base = seat.files[fid][-1]
        out.append(
            {
                "role": role,
                "file_id": fid,
                "name": name,
                "local_path": str(new),
                "sha256": hashlib.sha256(new.read_bytes()).hexdigest(),
                "bytes": new.stat().st_size,
                "base_sha256": hashlib.sha256(base).hexdigest(),
                "base_version": seat._vid(fid),
            }
        )
    return out


# ---- the envelope and the kind key ---------------------------------------------------------
REVISE = {
    "prior_task_id": "01JAAAAAAAAAAAAAAAAAAAAAAA",
    "folder_id": "folder-0001",
    "files": [{"role": "draft", "file_id": "draft-0001", "name": "Brief.docx", "size": 10, "sha256": "a" * 64}],
}


def test_a_revision_waits_for_its_own_proof_run() -> None:
    env = {"document_class": "mediation_brief"}
    assert work_kind_proof.work_kind_key("drafting", env) == "document-drafter.mediation_brief"
    key = work_kind_proof.work_kind_key("drafting", {**env, "revise": REVISE})
    assert key == "document-drafter.revise_mediation_brief" and work_kind_proof.KEY_RE.match(key)


# ---- the whole task, off the seat -----------------------------------------------------------
class RunSeat(VersionSeat):
    def matter_number(self, matter_id: str) -> str | None:
        from demand_testkit import MATTER

        return "100001" if matter_id == MATTER else None
