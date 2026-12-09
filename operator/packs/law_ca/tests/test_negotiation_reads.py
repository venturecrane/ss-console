"""A negotiation read run's events.json as code takes it (packs/law_ca/negotiation/reads.py), and the kind's
declaration: three reads, ten dollars a job, its stops. Made-up values only."""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.negotiation import job, reads
from workrunner.core import declaration

KIND = Path(__file__).resolve().parents[1] / "kinds" / "negotiation_offers"
INDEX = [
    {"doc": 1, "file": "doc-1.txt", "file_id": "f1", "name": "Offer.eml", "matter": "24-1", "messages": 2},
    {"doc": 2, "file": "doc-2.txt", "file_id": "f2", "name": "Letter.pdf", "matter": "24-1", "messages": 1},
]
SAID = "Sample Mutual offers $15,000.00 to resolve all claims."


def test_each_event_a_read_names_is_kept_per_document_with_every_document_listed() -> None:
    raw = {
        "documents": [
            {
                "doc": 1,
                "events": [{"message": 1, "sentence": SAID, "kind": "offer", "amount": 15000, "by": "Sample Mutual"}],
            }
        ]
    }
    got = reads.parse(raw, INDEX)
    assert got == {
        "f1": [{"message": 1, "sentence": SAID, "kind": "offer", "amount": 15000.0, "by": "Sample Mutual"}],
        "f2": [],  # a document the read gave no entry for names nothing
    }


@pytest.mark.parametrize(
    ("event", "message"),
    [({"message": 2}, reads.NO_MESSAGE), ({"message": -3}, reads.NO_MESSAGE), ({"message": "1"}, reads.NO_MESSAGE),
     ({"message": True}, reads.NO_MESSAGE), ({"message": 0}, 0)],
)  # fmt: skip
def test_a_message_the_document_does_not_hold_is_kept_as_naming_none(event: dict[str, object], message: int) -> None:
    raw = {"documents": [{"doc": 1, "events": [{"sentence": SAID, "kind": "offer", "amount": 15000, **event}]}]}
    assert reads.parse(raw, INDEX)["f1"][0]["message"] == message


def test_what_is_not_an_event_of_a_listed_kind_or_document_is_dropped() -> None:
    raw = {
        "documents": [
            {"doc": 1, "events": [{"message": 0, "sentence": SAID, "kind": "rejection"}, "junk"]},
            {"doc": 9, "events": [{"message": 0, "sentence": SAID, "kind": "offer"}]},
            {"doc": 2, "events": "not a list"},
            "junk",
        ]
    }
    assert reads.parse(raw, INDEX) == {"f1": [], "f2": []}


def test_an_amount_that_is_not_a_positive_number_is_none() -> None:
    for amount in (0, -5, "15000", True, None):
        raw = {
            "documents": [
                {"doc": 1, "events": [{"message": 0, "sentence": SAID, "kind": "acceptance", "amount": amount}]}
            ]
        }
        assert reads.parse(raw, INDEX)["f1"][0]["amount"] is None


@pytest.mark.parametrize("raw", [None, [], {"documents": None}, {"events": []}, "text"])
def test_a_file_without_a_documents_list_is_unusable(raw: object) -> None:
    with pytest.raises(reads.ReadUnusable):
        reads.parse(raw, INDEX)


def test_the_kind_declares_three_reads_its_cap_and_its_stops() -> None:
    decl = declaration.load(KIND / "kind.toml")
    assert decl.cap_micros == 10_000_000 and job.READS == 3
    assert {job.WORK_FAILED, "brief_version_unknown"} <= set(decl.stops)
    assert [s.id for s in decl.steps] == ["documents", "read", "stage"]
    # Its one effect is the staged record; the seat's writer decides and enters.
    assert [(s.id, s.effects) for s in decl.steps if s.effects] == [("stage", (job.STAGE,))]
    assert "{out_dir}/events.json" in (Path(job.BRIEF_DIR) / "read_v1.txt").read_text()


def test_a_read_names_at_most_as_many_events_in_a_document_as_the_seat_writer_takes() -> None:
    many = [{"message": 0, "sentence": SAID, "kind": "offer", "amount": n + 1} for n in range(reads.MAX_EVENTS + 5)]
    got = reads.parse({"documents": [{"doc": 1, "events": many}]}, INDEX)["f1"]
    assert len(got) == reads.MAX_EVENTS and got[0]["amount"] == 1.0


JOINT = [{**INDEX[0], "plaintiffs": ["Dana Example", "Sam Example"]}]


@pytest.mark.parametrize(
    ("said", "kept"),
    [("Dana Example", "Dana Example"), ("  Sam  ", "Sam"), (None, None), ("", None), ("   ", None), (1, None),
     ("x" * 300, "x" * reads.MAX_BY)],
)  # fmt: skip
def test_on_a_joint_matter_each_event_carries_the_plaintiff_the_read_names(said: object, kept: object) -> None:
    event = {"message": 0, "sentence": SAID, "kind": "offer", "plaintiff": said}
    assert reads.parse({"documents": [{"doc": 1, "events": [event]}]}, JOINT)["f1"][0]["plaintiff"] == kept


def test_on_a_matter_with_one_plaintiff_no_event_carries_a_name() -> None:
    event = {"message": 0, "sentence": SAID, "kind": "offer", "plaintiff": "Dana Example"}
    assert "plaintiff" not in reads.parse({"documents": [{"doc": 1, "events": [event]}]}, INDEX)["f1"][0]
