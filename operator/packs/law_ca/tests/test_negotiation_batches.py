"""The negotiation watch's read batches packed by size as well as by count (packs/law_ca/negotiation/batches.py,
job.py ``documents_step``/``read_step``/``stage_step``): no batch is larger than one read call can carry, a
document longer than that is read in parts cut where its messages begin, every naming still lands on its own
file id and the document's own message number, and a slot too large for the job's cap stops before it pays.
Made-up documents only; the sizes are built from the budget, never from any one slot."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.negotiation import batches, job, reads
from workrunner.api import Done, NeedHelp
from workrunner.core import declaration
from workrunner.ports.model import ModelReply

KIND = Path(__file__).resolve().parents[1] / "kinds" / "negotiation_offers"
B = job.BATCH_CHARS
MARK = "Example Mutual offers $25,000.00 to resolve all claims."


def _head(n: int) -> str:
    return f"=== MESSAGE {n} | letter | from: a@example.test | to: b@example.test | dated: not shown ==="


def _render(bodies: list[str]) -> str:
    """A document as the seat's ``messages.render`` lays it out."""
    return "\n\n".join(f"{_head(n)}\n{b}" for n, b in enumerate(bodies))


def _body(size: int, line: str = "Routine correspondence about the file, nothing offered.") -> str:
    reps = max(size // (len(line) + 1), 1)
    return "\n".join([line] * reps)


def _doc(fid: str, bodies: list[str]) -> dict[str, Any]:
    return {"file_id": fid, "name": f"{fid}.pdf", "matter": "m-1", "messages": len(bodies), "text": _render(bodies)}


def _numbers(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"^=== MESSAGE (\d+) \| ", text, re.MULTILINE)]


# -- the budget ------------------------------------------------------------------------------------------------


def test_the_budget_is_what_one_reads_ceiling_buys_less_the_margin() -> None:
    tokens = job.READ_CEILING_MICROS / batches.INPUT_MICROS_PER_TOKEN
    assert B == int(tokens * batches.CHARS_PER_TOKEN * batches.SAFETY)
    assert B / batches.CHARS_PER_TOKEN < 1_000_000  # inside the model's context window, in tokens
    assert batches.budget(2 * job.READ_CEILING_MICROS) > B  # it follows the ceiling, nothing typed in


def test_the_jobs_cap_constant_is_the_kinds_and_the_new_stop_is_declared_smds() -> None:
    decl = declaration.load(KIND / "kind.toml")
    assert decl.cap_micros == job.JOB_CAP_MICROS
    assert job.OVER_CAP in decl.stops
    from workspace_broker import stop_owners

    assert stop_owners.owner(job.OVER_CAP) == "smd"


# -- packing ---------------------------------------------------------------------------------------------------


def _packed(docs: list[dict[str, Any]]) -> list[list[tuple[dict[str, Any], str]]]:
    return batches.pack(batches.entries(docs, B), job.BATCH, B)


def _batch_size(batch: list[tuple[dict[str, Any], str]]) -> int:
    return sum(batches.weight(e, t) for e, t in batch)


def test_one_huge_document_alone_is_read_in_parts_that_each_fit_and_lose_no_message() -> None:
    bodies = [_body(B // 25) for _ in range(80)]  # about three budgets of text, in 80 messages
    packed = _packed([_doc("huge", bodies)])
    entries = [e for batch in packed for e, _t in batch]
    assert len(entries) >= 3 and all(_batch_size(batch) <= B for batch in packed)
    assert {e["file_id"] for e in entries} == {"huge"} and [e["part"] for e in entries] == list(
        range(1, len(entries) + 1)
    )
    held = [n for batch in packed for _e, t in batch for n in _numbers(t)]
    assert held == list(range(80))  # every message once, in order, under its own number
    for e, t in (x for batch in packed for x in batch):
        assert (_numbers(t)[0], _numbers(t)[-1]) == (e["first_message"], e["last_message"])
        assert e["messages"] == 80  # the document's own count, never the part's


def test_several_medium_documents_that_together_exceed_the_budget_go_in_several_whole_batches() -> None:
    docs = [_doc(f"d{i}", [_body(int(B * 0.3))]) for i in range(7)]  # about 2.1 budgets, none alone too long
    packed = _packed(docs)
    assert len(packed) == 3 and all(_batch_size(batch) <= B for batch in packed)
    assert all("part" not in e for batch in packed for e, _t in batch)  # nothing split
    assert [e["file_id"] for batch in packed for e, _t in batch] == [f"d{i}" for i in range(7)]


def test_the_count_limit_still_holds_for_many_short_documents() -> None:
    packed = _packed([_doc(f"s{i}", ["short"]) for i in range(45)])
    assert [len(b) for b in packed] == [job.BATCH, job.BATCH, 5]


def test_a_document_exactly_at_the_limit_is_whole_and_one_character_more_is_split() -> None:
    size = B - batches.PART_ROOM
    head = len(_head(0)) + 1
    at = _doc("at", ["x" * (size - head)])
    assert len(at["text"]) == size
    assert len(batches.entries([at], B)) == 1
    over = _doc("over", ["x\n" * ((size - head) // 2 - 10), "y" * 40])
    assert len(over["text"]) > size
    split = batches.entries([over], B)
    assert len(split) == 2 and all(len(t) <= size for _e, t in split)


def test_one_message_longer_than_a_part_is_cut_into_pieces_each_led_by_its_own_header() -> None:
    long = _body(int(B * 2.5)) + "\n\n" + MARK
    entries = batches.entries([_doc("one", ["before", long, "after"])], B)
    assert len(entries) >= 3 and all(len(t) <= B - batches.PART_ROOM for _e, t in entries)
    pieces = [t for _e, t in entries if 1 in _numbers(t)]
    assert len(pieces) >= 3 and all(_head(1) in p for p in pieces)
    joined = "".join(p.split(_head(1) + "\n", 1)[1].split("\n\n" + _head(2))[0] for p in pieces)
    assert re.sub(r"\s+", "", joined) == re.sub(r"\s+", "", long)  # nothing lost or doubled


def test_a_header_line_quoted_inside_a_message_is_not_a_cut() -> None:
    quoted = _head(7) + "\nquoted from an old email"  # out of sequence: part of message 1's body
    bodies = [_body(int(B * 0.6)), _body(int(B * 0.6)) + "\n" + quoted, "last"]
    entries = batches.entries([_doc("q", bodies)], B)
    starts = [_numbers(t)[0] for _e, t in entries]
    assert starts == [0, 1] and [e["last_message"] for e, _t in entries] == [0, 2]


# -- a part's namings ------------------------------------------------------------------------------------------


def test_every_later_part_of_an_email_starts_with_the_email_that_sent_it() -> None:
    """A part holding only the attached letter would show nothing that sent it."""
    text = _render(["Please see our demand.", _body(900), _body(900)]).replace("0 | letter", "0 | email", 1)
    cut = batches.parts(text, 3, 1200)
    assert [(p["first"], p["last"]) for p in cut] == [(0, 0), (1, 1), (2, 2)]
    assert all(len(p["text"]) <= 1200 for p in cut)
    assert all(p["text"].startswith("=== MESSAGE 0 | email |") and "Please see our demand." in p["text"] for p in cut)
    assert all(p["first"] > 0 for p in cut[1:])  # the repeat is no message of that part
    long_first = _render([_body(900), _body(900)]).replace("0 | letter", "0 | email", 1)
    assert not batches.parts(long_first, 2, 1200)[-1]["text"].startswith("=== MESSAGE 0")


def test_a_part_keeps_only_the_message_numbers_it_holds_and_both_parts_go_to_one_file_id() -> None:
    index = [
        {"doc": 1, "file_id": "f", "messages": 10, "part": 1, "parts": 2, "first_message": 0, "last_message": 4},
        {"doc": 2, "file_id": "f", "messages": 10, "part": 2, "parts": 2, "first_message": 5, "last_message": 9},
    ]
    ev = {"sentence": MARK, "kind": "offer", "amount": 25000}
    raw = {"documents": [{"doc": 1, "events": [{**ev, "message": 3}, {**ev, "message": 7}]},
                         {"doc": 2, "events": [{**ev, "message": 7}, {**ev, "message": 10}]}]}  # fmt: skip
    got = reads.parse(raw, index)
    assert [n["message"] for n in got["f"]] == [3, reads.NO_MESSAGE, 7, reads.NO_MESSAGE]


# -- the job, end to end on a fake context ---------------------------------------------------------------------


class Ctx:
    """The job's context: a planned folder, kept files by sha256, and a model that names the message holding
    ``MARK`` in each document of its request, by the number printed on that message."""

    def __init__(self, tmp: Path, docs: list[dict[str, Any]], cap_left: int | None = None) -> None:
        tmp.mkdir(parents=True, exist_ok=True)
        (tmp / "documents.json").write_text(json.dumps({"documents": docs}))
        self.folder, self.cap_left = tmp, cap_left
        self.files: dict[str, bytes] = {}
        self.results: dict[str, Any] = {}
        self.calls: list[tuple[str, int]] = []

    def inputs(self) -> dict[str, Any]:
        return {"job": "j1", **({"cap_left_micros": self.cap_left} if self.cap_left is not None else {})}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        return {"path": str(self.folder)} if target == "documents" else {"direct": True}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.files[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.files[ref["sha256"]]

    def result_of(self, step: str) -> Any:
        return self.results[step]

    def should_pause(self) -> bool:
        return False

    def model(self, key: str, request: dict[str, Any]) -> ModelReply:
        texts = {}
        for block in request["messages"][0]["content"]:
            name, _nl, body = block["text"].partition("\n")
            texts[name.removeprefix("=== inputs/").removesuffix(" ===")] = body
        self.calls.append((key, sum(len(t) for t in texts.values())))
        out = []
        for e in json.loads(texts["index.json"]):
            body = texts[e["file"]]
            at = body.find(MARK)
            events = []
            if at >= 0:
                n = _numbers(body[:at])[-1]
                events = [{"message": n, "sentence": MARK, "kind": "offer", "amount": 25000, "by": "Example Mutual"}]
            out.append({"doc": e["doc"], "events": events})
        return ModelReply(content={"json": {"documents": out}, "stop_reason": "end_turn"}, cost_micros=1000)

    def effect(self, verb: str, target: str, payload: dict[str, Any]) -> None:
        self.results["effect"] = payload


def _run(ctx: Ctx) -> dict[str, Any]:
    for step in ("documents", "read", "stage"):
        got = job.run_step(step, ctx)  # type: ignore[arg-type]
        assert isinstance(got, Done), got
        ctx.results[step] = got.result
    return ctx.results["effect"]


def test_a_long_document_read_in_parts_stages_once_with_three_reads_naming_its_own_message(tmp_path: Path) -> None:
    bodies = [_body(B // 20) for _ in range(50)]
    bodies[37] += "\n" + MARK  # in a late part, under the document's own number 37
    docs = [_doc("short", ["hello", MARK]), _doc("long", bodies), _doc("none", ["nothing here"])]
    ctx = Ctx(tmp_path, docs)
    staged = _run(ctx)
    assert [d["file_id"] for d in staged["documents"]] == ["short", "long", "none"]  # each file once, in order
    by = {d["file_id"]: d["reads"] for d in staged["documents"]}
    assert all(len(r) == job.READS for r in by.values())
    assert [[n["message"] for n in read] for read in by["long"]] == [[37]] * 3
    assert [[n["message"] for n in read] for read in by["short"]] == [[1]] * 3
    assert by["none"] == [[], [], []]
    assert all(size <= B for _k, size in ctx.calls)  # no call over the budget
    assert len(ctx.calls) == 3 * len(ctx.results["documents"]["batches"]) > 3
    # A batch's three reads run one after another, so the second and third find its inputs cached.
    assert [k for k, _s in ctx.calls[:3]] == ["read:1:1", "read:2:1", "read:3:1"]


def test_a_slot_whose_reads_would_cost_more_than_the_job_may_spend_stops_before_any_read(tmp_path: Path) -> None:
    docs = [_doc(f"d{i}", [_body(int(B * 0.9))]) for i in range(4)]  # four full batches: over ten dollars
    ctx = Ctx(tmp_path / "big", docs)
    got = job.run_step("documents", ctx)  # type: ignore[arg-type]
    assert isinstance(got, NeedHelp) and got.stop_code == job.OVER_CAP
    assert "4 documents in 4 batches" in got.tried and not ctx.calls and not ctx.files
    # The same slot under a lower cap the sitting passes stops too; one full batch fits the kind's own cap.
    assert isinstance(job.run_step("documents", Ctx(tmp_path / "low", docs[:1], cap_left=1_000_000)), NeedHelp)
    assert isinstance(job.run_step("documents", Ctx(tmp_path / "one", docs[:1])), Done)


@pytest.mark.parametrize("n", [1, 2])
def test_one_or_two_full_batches_fit_the_kinds_cap(tmp_path: Path, n: int) -> None:
    docs = [_doc(f"d{i}", [_body(int(B * 0.9))]) for i in range(n)]
    assert isinstance(job.run_step("documents", Ctx(tmp_path, docs)), Done)
