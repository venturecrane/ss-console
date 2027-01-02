"""One email that asks for several things: each is a task of the request, saved on the matter it named, in one reply.
Every value is invented."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.delivery import save
from document_deliverables.matter_file import files
from document_deliverables.coordinator import limit, thread
from document_deliverables.plumbing import firm
from document_deliverables.seat import ops
from document_deliverables.tests.plumbing.fake_seat import AFTER, BEFORE, MATTER, ROW, sha
from document_deliverables.tests.stand import Stand, stand

__all__ = ["stand"]  # the fixture
MEMO, LIST, BRIEF = "01MEMO", "01LIST", "01BRIEF"
FAR = "matter-2"


@pytest.fixture
def two(stand: Stand) -> Stand:
    """A memo on the matter the agents read, and a list a ready-made run files on another."""
    stand.seat.add_matter(FAR, "1002", "Invented Two")
    for matter in (MATTER, FAR):
        stand.seat.matters[matter]["folders"]["w"] = {"name": "Work", "parent": ""}
    ask(stand, MEMO, LIST)
    return stand


def ask(stand: Stand, *tasks: str) -> None:
    stand.seat.rows[ROW]["envelope"] = {}
    for t in tasks:
        if t == LIST:  # its checks accepted a whole envelope: a ready-made run makes it
            stand.seat.ask(ROW, t, FAR, "listing", asked="the list")
        else:
            stand.seat.ask(ROW, t, MATTER)


def made(stand: Stand, task: str, name: str = "", **over: Any) -> dict[str, Any]:
    name = name or f"{task}.docx"
    return {"path": stand.work(name, f"The work of {name}."), "folder_name": "Work", "task": task, **over}


def hands(stand: Stand, *tasks: str, step: str = "worker") -> None:
    stand.does[step] = lambda: stand.back("new_document", "All of it is there.", *(made(stand, t) for t in tasks))


def on(stand: Stand) -> dict[str, list[str]]:
    """What was saved, by matter."""
    return {m: [f["name"] for f in stand.seat.files(m)] for m in (MATTER, FAR) if stand.seat.files(m)}


@pytest.mark.parametrize("order", list(itertools.permutations((MEMO, LIST, BRIEF))))
def test_each_deliverable_is_saved_on_its_own_matter_and_one_reply_names_them_all(two: Stand, order: Any) -> None:
    """FALSIFIER: save every file on the request's matter, or send a reply for each."""
    ask(two, *order)
    two.judged(0, json.dumps({"built": [LIST]}))
    hands(two, *reversed(order))
    assert two.go() == "filed" and two.go() == "filed"
    assert {m: sorted(names) for m, names in on(two).items()} == {
        MATTER: sorted([f"{MEMO}.docx", f"{BRIEF}.docx"]), FAR: [f"{LIST}.docx"]
    }  # fmt: skip
    assert two.replies() == ["All of it is there."] and len(two.sent()) == 3
    record = two.seat.deliveries[ROW]
    assert [(f["name"], f["task"]) for f in record["files"]] == [(f"{t}.docx", t) for t in reversed(order)]
    assert "built" not in save.load(two.row_home / save.SENT)
    (staged,) = [c.args for c in two.seat.calls if c.op == "handover_stage"]
    assert sorted(staged["tasks"]) == sorted(order)


def test_a_memo_that_joins_a_list_with_no_matter_named_is_saved_on_the_one_the_agents_set(two: Stand) -> None:
    two.seat.rows[ROW]["envelope"] = {}
    two.seat.ask(ROW, LIST, FAR, "listing", asked="the list")
    two.seat.ask(ROW, MEMO)
    two.judged(0, json.dumps({"built": [LIST]}))

    def works() -> None:
        assert "not set yet" in lines(two)[0]
        number = two.seat.rows[ROW]["matter_number"] or "1001"
        assert two.seat.call("handover_matter", owed_id=ROW, number=number, id=MATTER)["ok"]
        two.back("new_document", "Both.", made(two, LIST), made(two, MEMO))

    two.does["worker"] = works
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"], FAR: [f"{LIST}.docx"]}


def test_a_list_made_before_a_memo_joins_is_still_handed_back_after_the_requests_matter_changed(two: Stand) -> None:
    """The request opens as the list's, on its matter; the memo comes while the list is being made."""
    ask(two, LIST)
    two.judged(0, json.dumps({"built": [LIST]}))

    def works() -> None:
        two.back("new_document", "The list.", made(two, LIST))
        two.seat.ask(ROW, MEMO, MATTER)

    two.does["worker"] = works
    two.does["lead again"] = lambda: "1. Both.\nLEAD: PLAN"
    hands(two, LIST, MEMO, step="worker again")
    assert two.go() == "filed" and len(two.replies()) == 1
    assert on(two) == {MATTER: [f"{MEMO}.docx"], FAR: [f"{LIST}.docx"]}


def test_a_worker_that_names_no_task_or_one_not_asked_is_sent_back(two: Stand) -> None:
    """FALSIFIER: take the request's first, and a file goes to a matter nobody named."""
    two.does["worker"] = lambda: two.back(
        "new_document", "Here.", made(two, "01OTHER", "One.docx"), made(two, "", "Two.docx")
    )
    hands(two, MEMO, step="fix refused")
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"]}
    told = two.given("fix refused")
    assert all(f"{n} names no task of this request" in told for n in ("One.docx", "Two.docx")) and LIST in told


def test_the_matter_a_worker_writes_down_is_never_looked_at(two: Stand) -> None:
    two.does["worker"] = lambda: two.back("new_document", "Here.", made(two, MEMO, matter_id=FAR))
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"]}


@pytest.mark.parametrize("said", [{}, {"built": []}, {"built": [MEMO]}])
def test_a_file_for_another_matter_that_no_run_made_is_refused_and_the_rest_goes(
    two: Stand, said: dict[str, Any]
) -> None:
    """FALSIFIER: save it, made by an agent that could not read that matter's file."""
    two.judged(0, json.dumps(said))
    hands(two, MEMO, LIST)
    hands(two, MEMO, step="fix refused")
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"]} and len(two.replies()) == 1
    assert f"WRONG: not saved: {LIST}.docx" in two.given("fix refused")


def test_a_folder_is_looked_for_on_the_files_own_matter_alone(two: Stand) -> None:
    """FALSIFIER: look for every file's folder on every matter, and a name that is two folders on one stops both."""
    two.seat.matters[FAR]["folders"] = {
        "l": {"name": "Lists", "parent": ""}, "x": {"name": "Old", "parent": ""}, "y": {"name": "New", "parent": ""},
        "x1": {"name": "Work", "parent": "x"}, "y1": {"name": "Work", "parent": "y"},
    }  # fmt: skip
    two.judged(0, json.dumps({"built": [LIST]}))
    listed = made(two, LIST, folder_name="Lists")
    two.does["worker"] = lambda: two.back("new_document", "Here.", made(two, MEMO), listed)
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"], FAR: [f"{LIST}.docx"]}


def test_a_task_with_no_matter_yet_saves_nothing(two: Stand) -> None:
    two.seat.ask(ROW, BRIEF)
    hands(two, MEMO, BRIEF)
    hands(two, MEMO, step="fix refused")
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"]}
    assert "no matter is set" in two.given("fix refused")


def test_papers_with_no_matter_yet_beside_a_memo_that_has_one_are_put_right_by_setting_it_again(two: Stand) -> None:
    """FALSIFIER: say it is set already since the request is on it, and nothing the Worker can do lets them go."""
    two.seat.ask(ROW, BRIEF)
    two.does["worker"] = lambda: two.back("new_document", "Both.", made(two, MEMO), made(two, BRIEF))

    def sets() -> None:
        assert "no matter is set" in two.given("fix refused")
        for told in ("The matter is set.", "already the one set"):
            assert told in sets_matter(two)
        two.back("new_document", "Both.", made(two, MEMO), made(two, BRIEF))

    two.does["fix refused"] = sets
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx", f"{BRIEF}.docx"]}


def sets_matter(stand: Stand) -> str:
    row, out = thread.still_ours(stand.seat, stand.row_home), list[str]()
    assert not isinstance(row, str)
    files.set_matter(stand.seat, stand.row_home, row, "1001", MATTER, out.append)
    return " ".join(out)


@pytest.mark.parametrize("landed", [BEFORE, AFTER])
def test_a_lost_answer_is_not_taken_for_set_while_a_task_still_has_no_matter(two: Stand, landed: str) -> None:
    """FALSIFIER: look at the request's own matter alone, which was right before."""
    two.seat.ask(ROW, BRIEF)
    two.seat.fail(landed, "connection_reset_error", "handover_matter")
    said = sets_matter(two)
    assert ("The matter is set." in said) is (landed == AFTER)


@pytest.mark.parametrize("reads", ["", "worker", "checker"])
@pytest.mark.parametrize("while_", ["worker", "checker", "handover_stage"])
def test_a_task_that_joins_after_the_plan_sends_it_back_to_the_lead_with_nothing_saved(
    two: Stand, while_: str, reads: str
) -> None:
    """FALSIFIER: stage with the ids the finish reads, not those laid out for the Lead, and the last thing asked for
    is passed over by all of them. Or keep those where the agents' own ``thread`` writes, and one that ``reads`` it after
    the task joined has it pass for planned."""
    call, late = two.seat.call, [BRIEF]

    def joins(op: str, **args: Any) -> dict[str, Any]:
        if op == while_ and late:
            two.seat.ask(ROW, late.pop(), MATTER)
        return call(op, **args)

    two.seat.call = joins  # type: ignore[method-assign]
    hands(two, MEMO)
    if while_ != "handover_stage":
        does = two.does.get(while_)
        two.does[while_] = lambda: (two.seat.ask(ROW, late.pop(), MATTER), does and does())[1]
    if reads:
        then = two.does.get(reads)
        two.does[reads] = lambda: (then and then(), lines(two))[0]
    saved: list[Any] = []

    def looks() -> str:
        saved.append(two.sent())
        assert BRIEF in "\n".join(lines(two))
        return "1. Both.\nLEAD: PLAN"

    two.does["lead again"] = looks
    hands(two, MEMO, BRIEF, step="worker again")
    assert two.go() == "filed" and saved == [[]]
    assert on(two) == {MATTER: [f"{MEMO}.docx", f"{BRIEF}.docx"]} and len(two.replies()) == 1


def lines(stand: Stand) -> list[str]:
    out: list[str] = []
    row = thread.still_ours(stand.seat, stand.row_home)
    assert not isinstance(row, str) and thread.lay(stand.seat, stand.row_home, row, out.append)
    return [line for line in out if line.startswith("TASK ")]


def test_the_agents_are_shown_every_task_with_its_id_and_whether_they_can_read_its_matter(two: Stand) -> None:
    memo, listed = lines(two)
    assert memo == f"TASK {MEMO}: what the email asks, on matter {MATTER}"
    assert listed == f"TASK {LIST}: listing, on matter {FAR}. Your tools do not read it: its ready-made run does"
    two.seat.ask(ROW, BRIEF, FAR, "listing")  # of the same kind, and no run was settled for it
    assert lines(two)[2].endswith("Your tools do not read it: this request cannot make it, so it is `left`")


@pytest.mark.parametrize("form", ["new_document", "answer"])
def test_what_was_not_made_goes_to_the_seat_in_the_workers_words(two: Stand, form: str) -> None:
    """FALSIFIER: drop it, and a request answered in words tells nobody at SMD what was asked for and not made."""
    given = [made(two, MEMO)] if form == "new_document" else []
    two.does["worker"] = lambda: two.back(form, "The brief was not made.", *given, left=" the brief for Invented Two ")
    assert two.go() == "filed" and two.replies() == ["The brief was not made."]
    assert two.seat.deliveries[ROW]["left"] == "the brief for Invented Two"


@pytest.mark.parametrize("left", ["", "  ", None])
def test_nothing_left_is_not_said(two: Stand, left: Any) -> None:
    two.does["worker"] = lambda: two.back("new_document", "Here.", made(two, MEMO), left=left)
    assert two.go() == "filed" and "left" not in two.seat.deliveries[ROW]


def test_a_full_social_security_number_never_leaves_in_what_was_left(two: Stand) -> None:
    two.does["worker"] = lambda: two.back("new_document", "Here.", made(two, MEMO), left="the form for 000-12-3456")
    hands(two, MEMO, step="fix refused")
    assert two.go() == "filed" and "holds a full Social Security number" in two.given("fix refused")


def test_what_a_request_with_no_tasks_left_out_reaches_a_seat_that_takes_it(stand: Stand) -> None:
    """FALSIFIER (2026-12-30): only a request with tasks passed it on, so what another left out was told to nobody."""
    stand.seat.shows_tasks = False
    stand.does["worker"] = lambda: stand.back("new_document", "Here.", made(stand, "", "Work.docx"), left="a brief")
    assert stand.go() == "filed" and stand.seat.deliveries[ROW]["left"] == "a brief"


@pytest.mark.parametrize("named", [{}, {"task": "first"}])
def test_a_seat_not_updated_yet_is_asked_as_before_and_its_one_task_need_not_be_named(
    stand: Stand, named: dict[str, str]
) -> None:
    """FALSIFIER: send it ids its stage does not take."""
    stand.seat.shows_tasks = False
    stand.seat.supports.remove("left")
    file = {"path": "", "folder_name": "Work", **named}
    stand.does["worker"] = lambda: stand.back("new_document", "Here.", {**file, "path": stand.work()}, left="a brief")
    assert stand.go() == "filed" and on_first(stand) == ["Work.docx"]
    assert "left" not in stand.seat.deliveries[ROW]
    (staged,) = [c.args for c in stand.seat.calls if c.op == "handover_stage"]
    assert staged == {"owed_id": ROW}


def on_first(stand: Stand) -> list[str]:
    return [f["name"] for f in stand.seat.files(MATTER)]


@pytest.mark.parametrize("shows", [True, False])
def test_a_request_the_seat_keeps_as_one_piece_of_work_has_no_tasks_to_name(stand: Stand, shows: bool) -> None:
    """With the seat's option off, on a row written before it, and on a seat not updated yet. FALSIFIER: go by the tasks
    the seat reads out of its lists, and each is judged alone where the seat cannot say which was not made."""
    stand.seat.shows_tasks = shows
    kept = {
        "work_kind": "listing",
        "submitted": [{"id": LIST, "envelope": {"a": 1}}, {"id": BRIEF, "envelope": {"a": 2}}],
    }
    stand.seat.rows[ROW]["envelope"] = kept | {"matter": {"id": MATTER, "number": "1001"}}
    got = ops.handed_row(stand.seat, owed_id=ROW)
    assert got["row"]["tasks"] == [{"id": "", "work_kind": "listing", "matter_id": MATTER, "envelope": {}}]
    assert "tasks" not in got["supports"] and lines(stand) == []
    stand.does["worker"] = lambda: stand.back("new_document", "Here.", made(stand, LIST, "Work.docx"))
    assert stand.go() == "filed" and on_first(stand) == ["Work.docx"]
    (staged,) = [c.args for c in stand.seat.calls if c.op == "handover_stage"]
    assert staged == {"owed_id": ROW}


def test_a_plan_kept_before_files_had_a_matter_of_their_own_is_finished_on_the_requests(stand: Stand) -> None:
    path = Path(stand.work())
    kept = {"path": str(path), "name": "Work.docx", "folder_name": "Work", "file_id": "", "base": ""}
    kept |= {"base_sha256": "", "sha256": sha(path.read_bytes()), "bytes": path.stat().st_size}
    (said,) = save.save_all(stand.row_home, stand.seat, {"matter_id": MATTER, "files": [kept]})
    assert on_first(stand) == ["Work.docx"] and "task" not in said


# -- the cost limit ----------------------------------------------------------------------------------------------------

RUNS = [
    {"name": "long", "limit_usd": 90, "limit_for": {"envelope.lane": ["long"], "document_class": ["long_paper"]},
     "limit_not_for": {"envelope.lane": ["letter"]}},
    {"name": "longer", "limit_usd": 120, "limit_for": {"envelope.lane": ["longer"]}},
]  # fmt: skip


@pytest.mark.parametrize(
    ("work_kinds", "document_class", "most"),
    [
        ([""], "", 50), (["long"], "", 90), (["", "long"], "", 90), (["long", ""], "", 90), (["long", "long"], "", 90),
        (["long", "longer"], "", 120), (["longer", "", "long"], "", 120), (["letter", "long"], "", 90),
        (["letter"], "long_paper", 50), (["", "letter"], "long_paper", 90), (["letter", ""], "long_paper", 50),
    ],
)  # fmt: skip
def test_the_limit_is_the_largest_of_the_tasks_own_and_never_their_sum(
    work_kinds: list[str], document_class: str, most: float
) -> None:
    raw = {"document_class": document_class, "envelope": {"work_kind": work_kinds[0]}}
    raw["tasks"] = [
        {"id": str(n), "work_kind": work_kind, "matter_id": None, "envelope": {}}
        for n, work_kind in enumerate(work_kinds)
    ]
    assert firm.request_limit({"limit_usd": 50, "ready_made": RUNS}, raw) == most


@pytest.mark.parametrize(
    ("work_kind", "matter", "envelope", "most"),
    [("long", FAR, {}, 50), ("long", FAR, {"a": 1}, 90), ("long", MATTER, {}, 90), ("long", None, {}, 90)],
)
@pytest.mark.parametrize("on", [MATTER, None])
def test_a_task_no_agent_can_make_here_never_raises_the_limit(
    work_kind: str, matter: str | None, envelope: Any, most: float, on: str | None
) -> None:
    """FALSIFIER: count it, and a run for it can start with the money, on the matter the request is on."""
    memo = {"id": MEMO, "work_kind": "", "matter_id": on, "envelope": {}}
    raw = {"matter_id": on, "envelope": {"work_kind": ""}}
    raw["tasks"] = [memo, {"id": BRIEF, "work_kind": work_kind, "matter_id": matter, "envelope": envelope}]
    assert firm.request_limit({"limit_usd": 50, "ready_made": RUNS}, raw) == (most if on else 90)


def test_a_task_that_joins_later_never_changes_the_limit_the_request_was_taken_with(two: Stand) -> None:
    two.judged(0, "{}")
    two.settings["ready_made"][0] |= {k: v for k, v in RUNS[1].items() if k != "name"}
    before = (two.row_home / limit.LIMIT).read_text()
    two.seat.ask(ROW, BRIEF, MATTER, "longer")
    row = ops.handed_row(two.seat, owed_id=ROW)["row"]
    assert float(before) == 50 < firm.request_limit(two.settings, row)  # taken again now, it would be another
    hands(two, MEMO)
    assert two.go() == "filed" and (two.row_home / limit.LIMIT).read_text() == before
