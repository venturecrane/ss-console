"""vision in-process, against a scripted SDK client (no network) and real PDFs."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS

import yaml

from tasks.medchron import config as config_mod
from tasks.stages import vision as vision_stage
from tasks.stages import transcript
from tasks.stages.base import StageRun
from jobs_testkit import FakeSeat, make_pdf

PROSE = "Patient seen in clinic today for follow up of neck pain after the collision. " * 8


class Usage:
    input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 100, 20, 0, 0


def _msg(text: str, stop: str = "end_turn") -> NS:
    return NS(content=[NS(type="text", text=text)], stop_reason=stop, usage=Usage())


class Scripted:
    """messages.create answers from `reply(params)`; batches never used unless
    the levers name the stage."""

    def __init__(self, reply):
        self.calls: list[dict] = []
        self._reply = reply
        self.messages = NS(create=self._create, batches=None)

    def _create(self, **params):
        self.calls.append(params)
        return self._reply(params)


def _task(task_dir: Path) -> NS:
    """The chronology envelope a stage reads (``StageRun.job``): the fields of
    the job.yaml the vision stage looks at, and its units."""
    body = yaml.safe_load((task_dir / "job.yaml").read_text(encoding="utf-8"))
    return NS(
        path=task_dir / "job.yaml",
        slug=body["slug"],
        matter_id=body["matter"]["id"],
        units=[NS(**u) for u in body["units"]],
        update=None,
        install_root=body.get("install_root"),
    )


def _sr(task_dir: Path, firm_config_path: Path, data_root: Path, client, log: list[str] | None = None) -> StageRun:
    task = _task(task_dir)
    cfg = config_mod.load(str(firm_config_path))
    lines = log if log is not None else []
    return StageRun(
        task=task,
        cfg=cfg,
        unit=task.units[0],
        slug_dir=data_root / "example-matter",
        decided={},
        log=lines.append,
        seat_factory=lambda: FakeSeat([], [], {}),
        client_factory=lambda: client,
    )


def _seed_scan(sr: StageRun, files: dict[str, tuple[str, bytes]]) -> None:
    raw = sr.slug_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    with (sr.slug_dir / "raw_manifest.jsonl").open("w") as fh:
        for fid, (name, data) in files.items():
            p = raw / f"{fid}.pdf"
            p.write_bytes(data)
            fh.write(
                json.dumps(
                    {
                        "id": fid,
                        "name": name,
                        "ext": ".pdf",
                        "folder": "/MEDICAL",
                        "ok": True,
                        "path": str(p),
                        "sha256": fid * 8,
                    }
                )
                + "\n"
            )
    (sr.slug_dir / "scan_queue.json").write_text(
        json.dumps(
            [
                {"id": fid, "name": name, "folder": "/MEDICAL", "ext": ".pdf", "scan": True}
                for fid, (name, _) in files.items()
            ]
        )
    )


# ---- vision --------------------------------------------------------------------
def test_vision_transcribes_every_page_checkpoints_and_ledgers_pages(
    task_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    client = Scripted(lambda p: _msg("Dr. Example saw the patient on 01/02/2026. [illegible] signature."))
    sr = _sr(task_dir, firm_config_path, data_root, client)
    _seed_scan(sr, {"s1": ("scanned fax.pdf", make_pdf(["", "", ""]))})
    assert vision_stage.run(sr) == 0
    text = (sr.slug_dir / "text" / "s1.txt").read_text()
    assert text.count("(machine transcription)") == 3 and "[p.3]" in text
    partial = [json.loads(line) for line in (sr.slug_dir / "partial" / "s1.jsonl").read_text().splitlines()]
    assert sorted(r["page"] for r in partial) == [1, 2, 3]  # pages are read at once: rows land as they finish
    row = json.loads((sr.slug_dir / "ocr_results.jsonl").read_text().splitlines()[-1])
    assert row == {
        "id": "s1",
        "name": "scanned fax.pdf",
        "pages": 3,
        "pages_out": 3,
        "failed_pages": 0,
        "illegible_marks": 3,
    }
    ledger = [
        json.loads(line) for line in (sr.slug_dir / "runs" / "alpha" / "usage-ledger.jsonl").read_text().splitlines()
    ]
    assert len(ledger) == 3 and all(
        r["stage"] == "vision" and r["pages"] == 1 and r["model"] == "claude-sonnet-5" for r in ledger
    )
    assert sorted(r["custom_id"] for r in ledger) == ["s1-p1", "s1-p2", "s1-p3"]
    # the request shape: system marked, one image + the instruction, no effort field
    p = client.calls[0]
    assert p["system"][0].get("cache_control") and "output_config" not in p
    assert [b["type"] for b in p["messages"][0]["content"]] == ["image", "text"]
    # a second run has nothing to do
    client.calls.clear()
    assert vision_stage.run(sr) == 0 and client.calls == []


def test_vision_resumes_from_the_checkpoint_and_marks_refusals(
    task_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    def reply(p):
        return _msg("nope", stop="refusal")

    client = Scripted(reply)
    sr = _sr(task_dir, firm_config_path, data_root, client)
    _seed_scan(sr, {"s1": ("fax.pdf", make_pdf(["", ""]))})
    (sr.slug_dir / "partial").mkdir(parents=True)
    (sr.slug_dir / "partial" / "s1.jsonl").write_text(json.dumps({"page": 1, "text": "page one done earlier"}) + "\n")
    assert vision_stage.run(sr) == 0
    assert len(client.calls) == 1  # only page 2 was sent
    text = (sr.slug_dir / "text" / "s1.txt").read_text()
    assert "page one done earlier" in text and vision_stage.REFUSED in text
    row = json.loads((sr.slug_dir / "ocr_results.jsonl").read_text().splitlines()[-1])
    assert row["failed_pages"] == 1 and row["pages_out"] == 2


def test_vision_exits_1_when_a_batch_is_still_processing(
    task_dir: Path, firm_config_path: Path, data_root: Path, tmp_path: Path
) -> None:
    """The frozen script printed 'never returned' under VISION DONE and exited
    0; the driver would have marched on to build_units over a missing file."""

    class Batches:
        def __init__(self):
            self.created = []

        def create(self, requests):
            self.created.append(requests)
            return NS(id="b1")

        def retrieve(self, bid):
            return NS(processing_status="in_progress")

        def results(self, bid):
            return []

    b = Batches()
    client = NS(messages=NS(create=None, batches=b))
    cfg = json.loads(json.dumps(__import__("jobs_testkit").FIRM_CONFIG))
    cfg["levers"]["batch_stages"] = ["vision"]
    fc = tmp_path / "firm-batch.yaml"
    fc.write_text(yaml.safe_dump(cfg))
    log: list[str] = []
    sr = _sr(task_dir, fc, data_root, client, log=log)
    sr.doorway.max_wait_s = 0
    sr.doorway.poll_s = 0
    _seed_scan(sr, {"s1": ("fax.pdf", make_pdf(["", ""]))})
    assert vision_stage.run(sr) == 1
    assert len(b.created) == 1 and not (sr.slug_dir / "text" / "s1.txt").exists()
    assert (sr.slug_dir / "batch" / "batch-vision-0.json").is_file()
    assert any("still processing; rerun resumes it" in line for line in log)


def _extracted(sr: StageRun, rows: list[dict]) -> None:
    sr.slug_dir.mkdir(parents=True, exist_ok=True)
    (sr.slug_dir / "text").mkdir(exist_ok=True)
    with (sr.slug_dir / "extracted.jsonl").open("w") as fh:
        for r in rows:
            if r.get("text"):
                tp = sr.slug_dir / "text" / f"{r['id']}.txt"
                tp.write_text(r.pop("text"))
                r.setdefault("text_path", str(tp))
                r.setdefault("chars", tp.stat().st_size)
            fh.write(json.dumps(r) + "\n")


def _scan_rec(rec_id: str = "s1", name: str = "IMG_0001") -> dict:
    return {"id": rec_id, "name": name, "folder": "/Beta_Example", "ext": ".jpg", "scan": True}


def _recorded(sr, rec_id: str = "s1", name: str = "IMG_0001", **over) -> None:
    """The row vision writes when it completes a document."""
    row = {"id": rec_id, "name": name, "pages": 1, "pages_out": 1, "failed_pages": 0, "illegible_marks": 0}
    row.update(over)
    with (sr.slug_dir / "ocr_results.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def test_a_transcript_that_varies_by_bytes_keeps_its_disposition(
    task_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    """Transcription is not byte-identical between runs. The SAME phone
    screenshot came back at 44, 53 and 57 bytes on three runs of one client matter
    (2026-09-15) against a byte threshold of 50: disposed of once, unexplained
    twice, and the second and third runs held at the coverage gate on a
    document that had been read correctly. Words move by ones where bytes
    move by tens, and on 82 real scans the contentless cluster sat at 0-3
    words against a next value of 25.

    Falsifier: counting bytes instead of words turns the 53B and 57B variants
    PRESENT and this goes red.
    """
    from tasks.stages.transcript import CONTENTLESS, PRESENT, transcript_state

    sr = _sr(task_dir, firm_config_path, data_root, None)
    variants = {
        "v44": "[p.1] (machine transcription)\n11:56 M M 75%",
        "v53": "[p.1] (machine transcription)\n11:56 [illegible] MM \u00b7",
        "v57": "[p.1] (machine transcription)\n11:56 M M | 75% | [illegible]",
        "photo": "[p.1] (machine transcription)\n[illegible] The image shows a photograph of a garage floor with "
        "an epoxy spill near the entry, a visible trip hazard along the seam, and standing water at the drain.",
    }
    (sr.slug_dir / "text").mkdir(parents=True, exist_ok=True)
    for rid, body in variants.items():
        (sr.slug_dir / "text" / f"{rid}.txt").write_text(body)
        _recorded(sr, rid, rid)
    states = {rid: transcript_state(sr.slug_dir, rid)[0] for rid in variants}
    assert states == {"v44": CONTENTLESS, "v53": CONTENTLESS, "v57": CONTENTLESS, "photo": PRESENT}, states
    sizes = {rid: len(variants[rid].encode()) for rid in variants}
    assert sizes["v44"] < 50 < sizes["v53"] < sizes["v57"], "the fixture straddles the old byte cutoff on purpose"


def test_vision_does_not_re_transcribe_a_contentless_page(
    task_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    """The same constant made vision re-read, and re-PAY for, every short
    transcription on every resume."""
    sr = _sr(task_dir, firm_config_path, data_root, None)
    _extracted(sr, [_scan_rec()])
    (sr.slug_dir / "text" / "s1.txt").write_text("[p.1] (machine transcription)\nView motion photo")
    _recorded(sr)
    state, _ = transcript.transcript_state(sr.slug_dir, "s1", transcript.recorded_ids(sr.slug_dir))
    assert state not in transcript.UNREAD, "vision must treat this as already read"
