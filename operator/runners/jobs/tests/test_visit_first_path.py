"""The visit-first writer end to end at $0, on a fictional sample matter
(plan chron-visit-first, piece 1: visit_cut -> map -> assemble -> merge).

The front half of the sample build runs as production does (extract, vision
fed its checkpoints, build_units, identity; ``medchron/sample/pipeline``).
Then the unit is put in the visit-first form and the real stages run:
``visit_cut`` cuts the visits, ``map`` sends every packet and residual window
to a scripted stand-in writer (one cited paragraph per print it is shown,
through ``StageRun.client_factory`` as ``tests/replay_writer.py`` does), and
``assemble`` and ``merge`` join what came back. The packet size is cut small,
so large visits go out in parts, and the parts' fragments come back joined.

What it proves: every visit key comes out as exactly one entry; every request
the writer got is a visit packet or a residual window; every encounter the
matter's spec authored lands in exactly one visit (or on a residual page);
and nothing reaches a model: a request the stand-in does not recognise
raises.
"""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
import yaml

from jobs.medchron.sample import pipeline, spec
from jobs.medchron.visits import packets as K
from jobs.stages import assemble, compose, merge, visit_cut

SPECS = Path(__file__).resolve().parents[3] / "customers" / "pilot-smokeball" / "seed" / "records"
MATTER = "ramirez-pi103"
VISIT_HEAD = re.compile(r"^\[visit (v\d+) \| date of service (\d{2}/\d{2}/\d{4}) \| (.+?) \| every print")
FILE_HDR = re.compile(r"(?m)^(=== FILE: (.+?) \(fileId [^)]*\) ===)$")
PAGE = re.compile(r"\[p\.(\d+)\]")


class StandInWriter:
    """Answers the writer as a model would in shape: one entry per visit
    packet, one paragraph per print it holds, each citing that print's first
    page; a residual window has no entries. The fact-list writer
    (``compose_facts``, the default): a packet's extract lists one row per
    print it holds, on that print's first page, and a write states each row in
    a paragraph of its own. Anything else raises."""

    def __init__(self, heading: str) -> None:
        self.heading = heading
        self.requests: list[str] = []
        self.index: list[str] = []
        self.writes: list[str] = []
        self.lock = threading.Lock()
        self.messages = NS(create=self._create, stream=self._stream, batches=None)

    def answer(self, text: str) -> str:
        heads = FILE_HDR.findall(text)
        if not heads:
            raise AssertionError("a request with no FILE header reached the model client")
        with self.lock:
            self.requests.append(text)
        seen = "\n".join(f"{h} | entries: 1" for h, _ in heads)
        m = VISIT_HEAD.match(text)
        if m is None:
            return ("## ENTRIES\nnone in this chunk\n\n## INDEX\nnone in this chunk\n\n## BILLING-DATES\n"
                    "none in this chunk\n\n## CONFLICTS / REFERENCED-BUT-ABSENT\nnone observed\n\n## FILES-SEEN\n"
                    + "\n".join(f"{h} | nothing extractable: no dated encounter" for h, _ in heads) + "\n")  # fmt: skip
        _vid, date, fac = m.groups()
        paras = []
        for k, (h, name) in enumerate(heads):
            rest = text[text.index(h) + len(h) :]
            page = PAGE.search(rest)
            cite = f"(FILE: {name}, p. {page.group(1)})" if page else f"(FILE: {name})"
            paras.append(f"The record of this print states finding number {k + 1}. {cite}")
        y, mo, d = date[6:], date[:2], date[3:5]
        entry = f"{date}\n{fac} | {self.heading}\n{self.heading}\n" + "\n\n".join(paras)
        return (
            f"## ENTRIES\n{entry}\n\n## INDEX\n{y}-{mo}-{d} | {fac} | -- | {heads[0][1]}\n\n"
            "## BILLING-DATES\nnone in this chunk\n\n## CONFLICTS / REFERENCED-BUT-ABSENT\nnone observed\n\n"
            f"## FILES-SEEN\n{seen}\n"
        )

    def extract(self, text: str) -> str:
        """A packet's rows: one per print, "finding number k" on its first page."""
        heads = FILE_HDR.findall(text)
        if not heads or VISIT_HEAD.match(text) is None:
            raise AssertionError("an extract request that is not a visit packet")
        with self.lock:
            self.requests.append(text)
        rows = []
        for k, (h, name) in enumerate(heads):
            page = PAGE.search(text[text.index(h) + len(h) :])
            if page:
                rows.append({"cat": "exam", "fact": f"finding number {k + 1} of this print", "neg": False,
                             "file": name, "p": int(page.group(1))})  # fmt: skip
        return json.dumps({"rows": rows, "codes": [], "billing": [], "conflicts": [], "left_out": []})

    def write(self, text: str) -> str:
        """Each row stated in a paragraph of its own, under the one heading."""
        req = json.loads(text)
        with self.lock:
            self.writes.append(text)
        paras = [{"heading": self.heading, "text": f"The record states {r['fact']}.", "rows": [r["id"]]}
                 for r in req["rows"]]  # fmt: skip
        return json.dumps({"paragraphs": paras})

    def _reply(self, params: dict[str, Any]) -> NS:
        content = params["messages"][0]["content"]
        text = content if isinstance(content, str) else "".join(b.get("text", "") for b in content)
        system = params.get("system")
        system = system if isinstance(system, str) else "".join(b.get("text", "") for b in system or [])
        if system.startswith("You label pages"):  # visit_cut's labeller: no date on any page
            with self.lock:
                self.index.append(text)
            reply = json.dumps({"pages": [{"page": int(p), "dates": []} for p in PAGE.findall(text)]})
        elif system.startswith("You read one part of the record of ONE medical visit"):
            reply = self.extract(text)
        elif system.startswith("You check one part of the record of ONE medical visit"):
            reply = json.dumps({"rows": []})  # the gap pass: nothing missed
        elif system.startswith("You write ONE entry"):
            reply = self.write(text)
        else:
            reply = self.answer(text)
        usage = NS(input_tokens=len(text) // 4, output_tokens=len(reply) // 4)
        usage.cache_read_input_tokens = usage.cache_creation_input_tokens = 0
        return NS(content=[NS(type="text", text=reply)], stop_reason="end_turn", usage=usage)

    def _create(self, **params: Any) -> NS:
        return self._reply(params)

    def _stream(self, **params: Any) -> Any:
        msg = self._reply(params)

        class _S:
            def __enter__(self) -> "_S":
                return self

            def __exit__(self, *a: Any) -> bool:
                return False

            def get_final_message(self) -> NS:
                return msg

        return _S()


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    plan = spec.load(SPECS / f"{MATTER}.yaml")
    root = tmp_path_factory.mktemp("visit-first")
    b = pipeline.Build(plan, root)
    blobs = pipeline.write_records(plan, root / "records", b.log.append)
    (root / "job").mkdir(parents=True)
    (root / "job" / "job.yaml").write_text(yaml.safe_dump(pipeline._job_yaml(plan, root), sort_keys=False))
    (root / "job" / "firm.yaml").write_text(yaml.safe_dump(pipeline.firm_config(plan), sort_keys=False))
    pipeline._lay_out(b, blobs)
    sr = pipeline._stage_run(b)
    pipeline._seed_front(b, sr)
    d = b.slug_dir / "runs" / b.unit
    d.mkdir(parents=True, exist_ok=True)
    (d / "form.json").write_text(json.dumps({"visits": "visit_first"}), encoding="utf-8")
    writer = StandInWriter(plan.encounters[0].paras[0].heading)
    # A fresh run: the front half's StageRun caches a doorway built on the refusing client.
    sr = replace(pipeline._stage_run(b), client_factory=lambda: writer)
    mp = pytest.MonkeyPatch()
    mp.setattr(K, "PACKET_SHARE", 0.02)  # ~2,600 characters: large visits go out in parts
    try:
        rcs = {name: fn(sr) for name, fn in (("visit_cut", visit_cut.run), ("map", compose.run),
                                              ("assemble", assemble.run), ("merge", merge.run))}  # fmt: skip
    finally:
        mp.undo()
    return {"plan": plan, "d": d, "writer": writer, "rcs": rcs, "log": b.log}


def _entries(text: str) -> list[tuple[str, str]]:
    out = []
    for chunk in re.split(r"(?m)^(?=\d{2}/\d{2}/\d{4}\s*$)", text):
        lines = chunk.strip().splitlines()
        if len(lines) > 1 and re.fullmatch(r"\d{2}/\d{2}/\d{4}", lines[0].strip()):
            mo, d, y = lines[0].strip().split("/")
            out.append((f"{y}-{mo}-{d}", lines[1].split("|")[0].strip()))
    return out


def test_every_stage_finished_and_the_writer_got_only_packets_and_windows(ran):
    assert ran["rcs"] == {"visit_cut": 0, "map": 0, "assemble": 0, "merge": 0}, "\n".join(ran["log"][-60:])
    rec = json.loads((ran["d"] / "visits.json").read_text(encoding="utf-8"))
    assert len(ran["writer"].requests) == len(rec["packets"])
    files = {k.split(":")[0] for k in rec["page_labels"]}
    assert len(ran["writer"].index) >= len(files) >= 1, "every file's record pages are labelled"
    assert all(v["date"] is None for v in rec["page_labels"].values()), "a page printing no date keys nothing"
    assert json.loads((ran["d"] / "visit_recut.json").read_text(encoding="utf-8"))["changed"] is False
    assert any(int(p["parts"]) > 1 for p in rec["packets"]), "the small packet size splits some visit"
    kinds = Counter(p["kind"] for p in rec["packets"])
    assert kinds[K.VISIT] >= len(rec["visits"]) and kinds[K.RESIDUAL] >= 1


def test_every_visit_key_is_one_entry(ran):
    rec = json.loads((ran["d"] / "visits.json").read_text(encoding="utf-8"))
    got = _entries((ran["d"] / "entries.md").read_text(encoding="utf-8"))
    got += _entries((ran["d"] / "merged.md").read_text(encoding="utf-8"))
    counts = Counter(got)
    assert all(n == 1 for n in counts.values()), [k for k, n in counts.items() if n > 1]
    want = {(v["date"], v["facility"]) for v in rec["visits"] if v["facility"]}
    assert want <= set(counts), want - set(counts)
    assert len(got) == len(rec["visits"])


def test_every_authored_encounter_lands_in_exactly_one_visit(ran):
    plan, rec = ran["plan"], json.loads((ran["d"] / "visits.json").read_text(encoding="utf-8"))
    pages_of: dict[str, set[tuple[str, int]]] = {}
    for v in rec["visits"]:
        rows = v["kept"] + v["aside"] + v["addenda"]
        pages_of[v["vid"]] = {(r["file_id"], p) for r in rows for p in r["pages"]}
    residual = {(r["file_id"], p) for r in rec["residual"] for p in r["pages"]}
    for e in plan.encounters:
        fac = plan.providers[e.provider].facility
        hits = [v["vid"] for v in rec["visits"] if (v["date"], v["facility"]) == (e.date, fac)]
        assert len(hits) == 1, (e.date, fac, hits)
        for para in e.paras:
            page = (plan.doc(para.doc).file_id, para.page)
            assert page in pages_of[hits[0]] or page in residual, (e.date, fac, page)


def test_a_packet_answer_is_counted_by_code():
    one = "## ENTRIES\n01/02/2025\nA | B\nB\nText. (FILE: a.pdf, p. 1)\n\n## INDEX\n"
    assert K.entry_count(one) == 1 and K.accepted(one)
    assert not K.accepted(
        one.replace("\n\n## INDEX", "\n\n01/02/2025\nA | C\nC\nMore. (FILE: a.pdf, p. 2)\n\n## INDEX")
    )
