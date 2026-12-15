"""The law pack's REAL medical_chronology kind on the fictional matter FX-0412, through the practice run.

The records are the shared fixture (packs/law_ca/tests/fixtures/chronology, laid out as a job's records are),
the doorway is the practice run's (case_folder.py, the seat driver's in shape), the runner is the real one,
and only the agents are stand-ins: the kind builder's own correct reader, writer, checker, sorter and image
reader (packs/law_ca/tests/chron_support.py), answering from the answer key. The score is held to key.json.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import chron_support as kind
from workrunner.ports.worker import WorkerReply, WorkTask
from workrunner_adapters import case_folder, rehearse_job

KEY = kind.KEY


class FixtureTools:
    """The fixture keeps each file as a folder of page texts; a page's "picture" is its image text where the
    fixture has one, else its text (the stand-in image reader reads text)."""

    def page_count(self, pdf: Path) -> int:
        raise AssertionError("the fixture's records are laid out already")

    def page_texts(self, pdf: Path, count: int, work: Path) -> list[str]:
        raise AssertionError("the fixture's records are laid out already")

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        image = pdf / f"page-{page:02d}.image.txt"
        shutil.copyfile(image if image.exists() else pdf / f"page-{page:02d}.txt", dest)

    def cut(self, pieces: Any, dest: Path) -> None:
        dest.write_bytes(b"%PDF " + json.dumps([[pdf.name, pages] for pdf, pages in pieces]).encode())

    def weighs(self, pdf: Path, pages: list[int]) -> int:
        """What the pages carry: their page files (the fixture keeps a file as a folder of pages)."""
        return sum(p.stat().st_size for n in pages for p in pdf.glob(f"page-{n:02d}*"))


class KindAgents:
    """The kind builder's stand-in agents behind the worker port: each run answered by its call key."""

    def __init__(self, case: str) -> None:
        self.case, self.runs = case, 0
        self.read, self.sort = kind.reader(case), kind.sorter()

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        self.runs += 1
        call_key = ":".join(idem_key.split(":")[3:-1])
        inputs = Path(task["inputs_dir"])
        kept = {str(p.relative_to(inputs)): p.read_bytes() for p in inputs.rglob("*") if p.is_file()}
        for name, data in self._made(call_key, kept).items():
            out = Path(task["out_dir"]) / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return WorkerReply(ok=True, usage_micros=1_000)

    def _made(self, call_key: str, kept: dict[str, bytes]) -> dict[str, Any]:
        if call_key.startswith("records:"):
            return {"read.json": self.read(json.loads(kept["batch.json"]))}
        if (visit := kind.visit_answer(call_key, kept)) is not None:
            return visit
        if call_key.startswith("sort:"):
            return {"sort.json": self.sort(json.loads(kept["files.json"]))}
        if call_key.startswith("images:"):
            return {"seen.json": kind.images_reader(kept)}
        raise KeyError(call_key)


def _case(tmp: Path, case: str) -> Path:
    folder = tmp / "case"
    (folder / "records").mkdir(parents=True)
    (folder / "records" / "manifest.json").write_text(json.dumps(kind.manifest(case)))
    (folder / "records" / "records").symlink_to(kind.FIXTURE / "records")
    client = {"matter": "FX-0412", "name": KEY["client"]["name"], "birth_date": KEY["client"]["birth_date"]}
    (folder / "client.json").write_text(json.dumps(client))
    (folder / "request.txt").write_text("Please prepare a medical chronology.")
    for part in ("base", "examples"):
        (folder / "library" / part).mkdir(parents=True)
        (folder / "library" / part / f"{part}.docx").write_bytes(kind.SHORT_FORM_BASE if part == "base" else b"PK firm")
    if case == "update":
        (folder / "delivered").mkdir()
        rows = {r["id"]: r["cells"] for r in KEY["update"]["must_stay_byte_identical"]}
        (folder / "delivered" / kind.CHRONOLOGY).write_bytes(
            kind.short_form_docx([rows[i] for i in ("R1", "R3", "R4", "R5")])
        )
        (folder / "delivered" / "Exhibit 3 - Palo_Verde_PT_Records.pdf").write_bytes(b"%PDF")
        (folder / "covered.json").write_text(json.dumps({"covered": KEY["update"]["covered_files"]}))
    return folder


def _run(tmp: Path, case: str) -> dict[str, Any]:
    args = rehearse_job.build_parser().parse_args(
        ["--kind", "medical_chronology", "--case", str(_case(tmp, case)), "--out", str(tmp / "out"),
         "--state", str(tmp / "state"), "--pages-left", "1000", "--cap-usd", "450"]
    )  # fmt: skip
    return case_folder.run_case(args, tools=FixtureTools(), worker=KindAgents(case))


def test_a_new_chronology_on_the_fixture_is_scored_to_its_answer_key(tmp_path: Path) -> None:
    score = _run(tmp_path, "new")
    assert score["ending"] == {"state": "finished", "question": None, "help": None}, score["ending"]
    new = KEY["new"]
    assert score["pages_read"] == new["pages_read"]
    assert score["rows"] == len(new["visits"])
    assert score["entries"] == len(new["visits"]), "one entry per visit"
    assert score["left_out"] == {w["code"]: 1 for w in new["whose"]["left_out"]}
    assert score["citations"]["made"] == score["citations"]["resolve"] > 0
    # Every value checked stands but the one date the text layer misprints, which the image read marks; the one
    # visit read from a page image is a row read from an image.
    assert score["value_checks"]["unconfirmed"] == 1 and score["value_checks"]["stands"] >= len(new["visits"]) - 1
    assert score["rows_from_images"] == sum(1 for e in new["entries"] if e.get("from_image"))
    assert score["exhibits"] > 0 and score["filed"] >= 3
    assert score["pages"]["image_pages"] == sum(
        1 for f in kind.manifest("new")["files"] for p in f["pages"] if not p["has_text_layer"]
    )
    assert score["usage_micros_per_page"] is not None and score["wall_s_per_page"] is not None


def test_an_update_on_the_fixture_reads_and_debits_only_the_new_file(tmp_path: Path) -> None:
    score = _run(tmp_path, "update")
    assert score["ending"]["state"] == "finished", score["ending"]
    assert score["pages_read"] == KEY["update"]["pages_read"] == KEY["update"]["pages_debited"]
    filed = sorted(p.name for p in (tmp_path / "out" / "filed").iterdir() if p.name != "receipts.json")
    assert kind.CHRONOLOGY in filed
    exhibits = [n for n in filed if n.startswith("Exhibit ")]
    assert exhibits and all(n.startswith("Exhibit 4 ") for n in exhibits)  # numbered on from the delivered Exhibit 3


class EmptyOnce(KindAgents):
    """The first run of read batch 1 leaves nothing (as an agent that never wrote its file does), at
    ``cost``; every other run answers. Through the real runner: the one more run is settled under its own key."""

    def __init__(self, case: str, cost: int = 1_000) -> None:
        super().__init__(case)
        self.cost, self.keys = cost, []

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        key = ":".join(idem_key.split(":")[3:-1])
        self.keys.append(key)
        if key == "records:0":
            self.runs += 1
            return WorkerReply(ok=False, error_code="no_output", usage_micros=self.cost)
        return super().run(idem_key, task)


def test_a_read_batch_that_left_nothing_is_read_once_more_and_the_chronology_finishes(tmp_path: Path) -> None:
    args = rehearse_job.build_parser().parse_args(
        ["--kind", "medical_chronology", "--case", str(_case(tmp_path, "new")), "--out", str(tmp_path / "out"),
         "--state", str(tmp_path / "state"), "--pages-left", "1000", "--cap-usd", "450"]
    )  # fmt: skip
    agents = EmptyOnce("new")
    score = case_folder.run_case(args, tools=FixtureTools(), worker=agents)
    assert score["ending"] == {"state": "finished", "question": None, "help": None}, score["ending"]
    assert score["rows"] == len(KEY["new"]["visits"])


def test_a_read_again_the_cap_has_no_room_for_asks_the_firm_as_any_refused_run_does(tmp_path: Path) -> None:
    """Pinned on purpose (2026-12-07, the money reads of the one-more-run change): the one more run reserves
    under the cap like any run, so when the cap has no room for it the firm is asked the cost question, with
    the empty run the only read paid. A change to this is a decision, not a side effect."""
    case = str(_case(tmp_path, "new"))
    # Room for the first read's ceiling (8 dollars) and the sorting before it, not for a second one once the
    # first has spent 30 cents.
    args = rehearse_job.build_parser().parse_args(
        ["--kind", "medical_chronology", "--case", case, "--out", str(tmp_path / "out"),
         "--state", str(tmp_path / "state"), "--pages-left", "1000", "--cap-usd", "8.2"]
    )  # fmt: skip
    agents = EmptyOnce("new", cost=300_000)
    score = case_folder.run_case(args, tools=FixtureTools(), worker=agents)
    assert score["ending"] == {"state": "waiting_client", "question": "cost_limit", "help": None}, score["ending"]
    reads = [k for k in agents.keys if k.startswith("records:")]
    assert reads == ["records:0"]  # the one more run was refused before it ran: one read paid


@pytest.fixture(autouse=True)
def _real_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    from workrunner_adapters import rehearse_job as rj

    monkeypatch.setattr(case_folder, "PACK_KINDS", rj.PACK_KINDS)


def test_the_saved_job_replays_through_the_structured_carriers_as_the_old_reader_read_it(tmp_path: Path) -> None:
    """chron_carrier_replay on a finished job's own state: every packet, fact row and entry the carriers give is
    what the old text readers gave on the same saved data ($0, counts only)."""
    from workrunner_adapters import chron_carrier_replay as replay

    assert _run(tmp_path, "new")["ending"]["state"] == "finished"
    got = replay.replay([tmp_path / "state"])
    assert got["jobs"] == 1 and got["unreadable"] == 0 and got["packets"] > 0 and got["entries"] > 0
    assert got["rows_carrier"] == got["rows_old_reader"] > 0
    assert not any(got[k] for k in ("packets_differ", "rows_regressed", "entries_not_printed_back",
                                    "entries_parts_not_their_text", "summaries_differ")), got  # fmt: skip
    assert replay.main(["--state", str(tmp_path / "state")]) == 0
