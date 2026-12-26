"""One email that asks for several things: each is a task of the request, saved on the matter it named, in one reply.
Every value is invented."""

from __future__ import annotations

import itertools
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from eight import save, tool
from eight.plumbing import cost, files, library, ops, thread
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, MATTER, ROW, sha
from eight.tests.stand import Stand, stand
from eight.tests.test_strip import word

__all__ = ["stand"]  # the fixture
MEMO, LIST, BRIEF = "01MEMO", "01LIST", "01BRIEF"
FAR = "matter-2"


@pytest.fixture
def two(stand: Stand) -> Stand:
    """A memo on the request's own matter, and a list a ready-made run files on another."""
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
    hands(two, *reversed(order))
    assert two.go() == "filed" and two.go() == "filed"
    assert {m: sorted(names) for m, names in on(two).items()} == {
        MATTER: sorted([f"{MEMO}.docx", f"{BRIEF}.docx"]), FAR: [f"{LIST}.docx"]
    }  # fmt: skip
    assert two.replies() == ["All of it is there."] and len(two.sent()) == 3
    record = two.seat.deliveries[ROW]
    assert [(f["name"], f["task"]) for f in record["files"]] == [(f"{t}.docx", t) for t in reversed(order)]
    (staged,) = [c.args for c in two.seat.calls if c.op == "handover_stage"]
    assert sorted(staged["tasks"]) == sorted(order)


def test_a_memo_that_joins_a_list_with_no_matter_named_is_saved_on_the_one_the_agents_set(two: Stand) -> None:
    two.seat.rows[ROW]["envelope"] = {}
    two.seat.ask(ROW, LIST, FAR, "listing", asked="the list")
    two.seat.ask(ROW, MEMO)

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


def test_a_folder_is_looked_for_on_the_files_own_matter_alone(two: Stand) -> None:
    """FALSIFIER: look for every file's folder on every matter, and a name that is two folders on one stops both."""
    two.seat.matters[FAR]["folders"] = {
        "l": {"name": "Lists", "parent": ""}, "x": {"name": "Old", "parent": ""}, "y": {"name": "New", "parent": ""},
        "x1": {"name": "Work", "parent": "x"}, "y1": {"name": "Work", "parent": "y"},
    }  # fmt: skip
    listed = made(two, LIST, folder_name="Lists")
    two.does["worker"] = lambda: two.back("new_document", "Here.", made(two, MEMO), listed)
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"], FAR: [f"{LIST}.docx"]}


def test_a_task_with_no_matter_yet_saves_nothing(two: Stand) -> None:
    two.seat.ask(ROW, BRIEF)
    hands(two, MEMO, BRIEF)
    hands(two, MEMO, step="fix refused")
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx"]}
    assert "No matter is set" in two.given("fix refused")


def test_papers_with_no_matter_yet_beside_a_memo_that_has_one_are_put_right_by_setting_it_again(two: Stand) -> None:
    """FALSIFIER: say it is set already since the request is on it, and nothing the Worker can do lets them go."""
    two.seat.ask(ROW, BRIEF)
    two.does["worker"] = lambda: two.back("new_document", "Both.", made(two, MEMO), made(two, BRIEF))

    def sets() -> None:
        assert "No matter is set" in two.given("fix refused")
        for _ in range(2):
            assert "The matter is set." in sets_matter(two)
        assert len([c for c in two.seat.calls if c.op == "handover_matter"]) == 1
        two.back("new_document", "Both.", made(two, MEMO), made(two, BRIEF))

    two.does["fix refused"] = sets
    assert two.go() == "filed" and on(two) == {MATTER: [f"{MEMO}.docx", f"{BRIEF}.docx"]}


def sets_matter(stand: Stand) -> str:
    row, out = thread.still_ours(stand.seat, stand.row_home), list[str]()
    assert not isinstance(row, str)
    files.set_matter(stand.seat, row, "1001", MATTER, out.append)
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


def test_the_agents_are_shown_every_task_with_its_id_and_how_to_read_its_matter(two: Stand) -> None:
    memo, listed = lines(two)
    assert memo == f"TASK {MEMO}: what the email asks, on matter {MATTER}"
    assert listed == f"TASK {LIST}: listing, on matter {FAR}. Your tools read that one with `--task {LIST}`"
    two.seat.ask(ROW, BRIEF)
    assert lines(two)[2].endswith("on matter not set yet")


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


@pytest.mark.parametrize("named", [{}, {"task": "first"}])
def test_a_seat_not_updated_yet_is_asked_as_before_and_its_one_task_need_not_be_named(
    stand: Stand, named: dict[str, str]
) -> None:
    """FALSIFIER: send it ids its stage does not take."""
    stand.seat.shows_tasks = False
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
    kept = {"lane": "listing", "submitted": [{"id": LIST, "envelope": {"a": 1}}, {"id": BRIEF, "envelope": {"a": 2}}]}
    stand.seat.rows[ROW]["envelope"] = kept | {"matter": {"id": MATTER, "number": "1001"}}
    got = ops.handover_row(stand.seat, owed_id=ROW)
    assert got["row"]["tasks"] == [{"id": "", "lane": "listing", "matter_id": MATTER, "envelope": {}}]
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
    ("lanes", "document_class", "most"),
    [
        ([""], "", 50), (["long"], "", 90), (["", "long"], "", 90), (["long", ""], "", 90), (["long", "long"], "", 90),
        (["long", "longer"], "", 120), (["longer", "", "long"], "", 120), (["letter", "long"], "", 90),
        (["letter"], "long_paper", 50), (["", "letter"], "long_paper", 90), (["letter", ""], "long_paper", 50),
    ],
)  # fmt: skip
def test_the_limit_is_the_largest_of_the_tasks_own_and_never_their_sum(
    lanes: list[str], document_class: str, most: float
) -> None:
    raw = {"document_class": document_class, "envelope": {"lane": lanes[0]}}
    raw["tasks"] = [{"id": str(n), "lane": lane, "matter_id": None, "envelope": {}} for n, lane in enumerate(lanes)]
    assert cost.limit({"limit_usd": 50, "ready_made": RUNS}, raw) == most


@pytest.mark.parametrize("on", [MATTER, FAR, None])
@pytest.mark.parametrize("envelope", [{}, {"a": 1}])
def test_a_task_counts_for_the_limit_whichever_matter_it_is_on(on: str | None, envelope: Any) -> None:
    """FALSIFIER: count only those on the request's own matter."""
    memo = {"id": MEMO, "lane": "", "matter_id": MATTER, "envelope": {}}
    raw = {"matter_id": MATTER, "envelope": {"lane": ""}}
    raw["tasks"] = [memo, {"id": BRIEF, "lane": "long", "matter_id": on, "envelope": envelope}]
    assert cost.limit({"limit_usd": 50, "ready_made": RUNS}, raw) == 90


def test_a_task_that_joins_later_never_changes_the_limit_the_request_was_taken_with(two: Stand) -> None:
    two.judged(0, "{}")
    two.settings["ready_made"][0] |= {k: v for k, v in RUNS[1].items() if k != "name"}
    before = (two.row_home / cost.LIMIT).read_text()
    two.seat.ask(ROW, BRIEF, MATTER, "longer")
    row = ops.handover_row(two.seat, owed_id=ROW)["row"]
    assert float(before) == 50 < cost.limit(two.settings, row)  # taken again now, it would be another
    hands(two, MEMO)
    assert two.go() == "filed" and (two.row_home / cost.LIMIT).read_text() == before


# -- work on two matters -----------------------------------------------------------------------------------------------


@pytest.fixture
def apart(two: Stand) -> Stand:
    """Two asks the agents make, a memo on the request's own matter and a brief on another."""
    two.seat.rows[ROW]["envelope"] = {}
    two.seat.ask(ROW, MEMO, MATTER)
    two.seat.ask(ROW, BRIEF, FAR)
    return two


def uses(stand: Stand, verb: str, *rest: str, task: str = "", signer: str = "") -> tuple[bool, str]:
    """The agents' own command, and what it said."""
    out: list[str] = []
    ok = tool.run(verb, stand.seat, stand.row_home, list(rest), out.append, signer, task=task)
    return ok, "\n".join(out)


def scan(stand: Stand, matter: str, words: str, name: str = "Note.png") -> str:
    """A file on a matter whose one page the firm has already had read."""
    stand.seat.readings[sha(words.encode())] = {1: words}
    return stand.seat.add_file(name, words.encode(), matter, "w")


def laid(at: Path) -> str:
    """Everything that lies under a folder, by name and by word."""
    return "\n".join(f"{p.name} {p.read_text(errors='replace')}" for p in at.rglob("*") if p.is_file())


@pytest.mark.parametrize("order", [(MEMO, BRIEF), (BRIEF, MEMO)])
def test_two_memos_on_two_matters_are_each_read_from_and_saved_on_their_own_with_one_reply(
    apart: Stand, order: tuple[str, str]
) -> None:
    """FALSIFIER: read every task on the request's matter, or refuse the one on another."""
    of, words = {MEMO: MATTER, BRIEF: FAR}, {MEMO: "The red car.", BRIEF: "The blue boat."}
    fids = {t: scan(apart, of[t], words[t]) for t in order}

    def works() -> None:
        given = []
        for t in order:
            assert uses(apart, "list", task=t)[0] and uses(apart, "fetch", fids[t], task=t)[0]
            ok, said = uses(apart, "read", fids[t], "1", task=t)
            (page,) = Path(said.split(" are in ")[1].partition(", each")[0]).glob("1.txt")
            assert ok and words[t] in page.read_text()
            given.append({**made(apart, t), "path": apart.work(f"{t}.docx", page.read_text())})
        apart.back("new_document", "Both are there.", *given)

    apart.does["worker"] = works
    before = {m: len(apart.seat.files(m)) for m in (MATTER, FAR)}
    assert before == {MATTER: 1, FAR: 1} and apart.go() == "filed"
    assert on(apart) == {MATTER: ["Note.png", f"{MEMO}.docx"], FAR: ["Note.png", f"{BRIEF}.docx"]}
    assert apart.replies() == ["Both are there."]
    pulled = [(c.args["matter_id"], *c.args["files"]) for c in apart.seat.calls if c.op == "pull_files"]
    assert pulled == [(of[t], fids[t]) for t in order]


def test_one_matters_pages_never_lie_in_the_others_folder_whichever_is_read_last(apart: Stand) -> None:
    """FALSIFIER: keep one folder and wipe it on a change, or keep one and do not."""
    near, far = scan(apart, MATTER, "The red car.", "Red.png"), scan(apart, FAR, "The blue boat.", "Blue.png")
    for t, fid in ((MEMO, near), (BRIEF, far), (MEMO, near)):
        assert uses(apart, "list", task=t)[0]
        assert uses(apart, "fetch", fid, task=t)[0] and uses(apart, "read", fid, "1", task=t)[0]
    other = apart.row_home / files.MATTERS
    assert "blue boat" in laid(other) and "Blue" in laid(other)
    assert "red car" not in laid(other) and "Red" not in laid(other)
    mine = "\n".join(laid(apart.row_home / d) for d in ("case-files", "pages"))
    assert "red car" in mine and "blue boat" not in mine and "Blue" not in mine
    ok, said = uses(apart, "read", far, "1", task=MEMO)
    assert not ok and "not here: `fetch` it first" in said
    assert "NOT FETCHED" in uses(apart, "fetch", far, task=MEMO)[1]


@pytest.mark.parametrize(
    ("verb", "rest"),
    [("list", ()), ("fetch", ("f",)), ("read", ("f", "1")), ("save", ("f", "1", "x")), ("library", ())],
)
@pytest.mark.parametrize("task", ["", "01OTHER"])
def test_which_matter_is_meant_is_asked_and_never_guessed(
    apart: Stand, verb: str, rest: tuple[str, ...], task: str
) -> None:
    """FALSIFIER: go by the request's own, and the brief is written from the memo's matter."""
    ok, said = uses(apart, verb, *rest, task=task)
    assert not ok and "Add `--task`" in said and MEMO in said and BRIEF in said
    assert [c.op for c in apart.seat.calls if c.op in ("matter_listing", "pull_files", "library")] == []


def test_with_one_matter_for_the_agents_no_task_need_be_named(two: Stand) -> None:
    fid = scan(two, MATTER, "The red car.")
    assert uses(two, "list")[0] and uses(two, "fetch", fid)[0]
    assert (two.row_home / "case-files").is_dir() and not (two.row_home / files.MATTERS).exists()


@pytest.mark.parametrize("task", ["", "01ANY"])
def test_a_request_with_no_tasks_is_read_as_before(stand: Stand, task: str) -> None:
    stand.seat.shows_tasks = False
    fid = scan_on_first(stand)
    assert uses(stand, "list", task=task)[0] and uses(stand, "fetch", fid, task=task)[0]
    assert files.fetched(stand.row_home, fid) and not (stand.row_home / files.MATTERS).exists()


def scan_on_first(stand: Stand) -> str:
    return stand.seat.add_file("Note.png", b"A note.")


@pytest.mark.parametrize("wrong", [False, True])
def test_a_new_version_goes_only_over_a_copy_fetched_for_its_own_task(apart: Stand, wrong: bool) -> None:
    """FALSIFIER: look for the copy among all that was fetched."""
    fid = apart.seat.add_file("Theirs.docx", word("Theirs."), FAR, "w")

    def revises(task: str) -> None:
        assert uses(apart, "fetch", fid, task=BRIEF)[0]
        changed = {"path": apart.work(words="Theirs and ours."), "file_id": fid, "task": task}
        apart.back("revision", "It is changed.", changed)

    apart.does["worker"] = lambda: revises(MEMO if wrong else BRIEF)
    apart.does["fix refused"] = lambda: revises(BRIEF)
    assert apart.go() == "filed" and on(apart) == {FAR: ["Theirs.docx"]}
    assert apart.seat.files(FAR)[0]["version"] == 2
    assert ("fix refused" in apart.steps()) is wrong
    if wrong:
        assert f"a new version of {fid}: `fetch` that file for its task" in apart.given("fix refused")


def test_a_new_version_on_the_other_matter_is_made_again_when_the_client_changed_the_file(apart: Stand) -> None:
    """FALSIFIER: go on from the copy of the matter's own folder, and the client's edit is lost."""
    fid = apart.seat.add_file("Theirs.docx", word("Theirs."), FAR, "w")

    def revises(words: str) -> None:
        assert uses(apart, "fetch", fid, task=BRIEF)[0]
        changed = {"path": apart.work(words=words), "file_id": fid, "task": BRIEF}
        apart.back("revision", "It is changed.", changed)

    def first() -> None:
        revises("Ours.")
        apart.seat.matters[FAR]["files"][fid]["data"] = word("Theirs, edited.")

    apart.does["worker"] = first
    apart.does["fix refused"] = lambda: revises("Theirs, edited, and ours.")
    assert apart.go() == "filed" and "the client has changed a document" in apart.given("fix refused")
    assert apart.seat.files(FAR)[0]["version"] == 2


def test_a_later_draft_is_known_by_the_files_of_its_own_matter(apart: Stand) -> None:
    """FALSIFIER: go by the list of the request's matter: a second file beside the one it is a draft of."""
    fid = apart.seat.add_file("Brief.docx", word("One."), FAR, "w")

    def drafts() -> None:
        assert uses(apart, "list", task=BRIEF)[0]
        apart.back("new_document", "Here.", made(apart, MEMO, "Brief v2.docx"), made(apart, BRIEF, "Brief v3.docx"))

    apart.does["worker"] = drafts
    hands(apart, MEMO, step="fix refused")
    assert apart.go() == "filed"
    told = apart.given("fix refused")
    assert f"Brief v3.docx is a later draft of Brief.docx, which is on the matter: `fetch` {fid}" in told
    assert "Brief v2.docx is a later draft" not in told


@pytest.mark.parametrize("task", [BRIEF, MEMO])
def test_a_paper_is_attached_only_from_its_own_tasks_matter(apart: Stand, task: str) -> None:
    fid = apart.seat.add_file("Paper.pdf", b"%PDF-1.4 invented", FAR, "w")

    def attaches() -> None:
        assert uses(apart, "fetch", fid, task=BRIEF)[0]
        apart.back("answer", "The paper is attached.", attach=[{"file_id": fid, "task": task}])

    apart.does["worker"] = attaches
    apart.does["fix refused"] = lambda: apart.back("answer", "It could not be attached.")
    assert apart.go() == "filed"
    if task == BRIEF:
        (paper,) = apart.seat.deliveries[ROW]["attach"]
        assert (paper["file_id"], paper["task"]) == (fid, BRIEF)
    else:
        assert f"{fid} cannot be attached: `fetch` it for its task" in apart.given("fix refused")
        assert not apart.seat.deliveries[ROW].get("attach")


def test_a_kinds_papers_are_laid_out_for_each_matter_apart(apart: Stand) -> None:
    """Two tasks of one kind can have two people who sign. FALSIFIER: lay the second over the first."""
    for name in ("Robin Doe", "Sam Poe"):
        paper = {"kind": "memo", "role": "examples", "data": word(f"By {name}."), "attorney": name}
        apart.seat.library.append(paper)
    people = [{"name": n, "emails": [f"{n[0]}@example.test"]} for n in ("Robin Doe", "Sam Poe")]
    apart.seat.firm_files[library.ROSTER] = json.dumps({"schema_version": 1, "attorneys": people})
    assert thread.lay(apart.seat, apart.row_home, _row(apart), lambda _line: None)
    said = [uses(apart, "library", "memo", task=t, signer=n)[1] for t, n in ((MEMO, "Robin Doe"), (BRIEF, "Sam Poe"))]
    assert "CHOSEN FOR Robin Doe" in said[0] and "CHOSEN FOR Sam Poe" in said[1]
    chosen = [json.loads(p.read_text())["attorney"] for p in sorted(apart.row_home.rglob("choice.json"))]
    assert sorted(chosen) == ["robin doe", "sam poe"]


def _row(stand: Stand) -> Any:
    return thread.still_ours(stand.seat, stand.row_home)


def test_files_of_the_matter_the_request_had_before_are_taken_away_and_the_other_tasks_stay(apart: Stand) -> None:
    near, far = scan(apart, MATTER, "The red car.", "Red.png"), scan(apart, FAR, "The blue boat.", "Blue.png")
    assert uses(apart, "fetch", near, task=MEMO)[0] and uses(apart, "fetch", far, task=BRIEF)[0]
    apart.seat.add_matter("matter-3", "1003", "Invented Three")
    row = apart.seat.rows[ROW]
    row["matter_id"], row["envelope"]["tasks"][0]["matter_id"] = "matter-3", "matter-3"
    assert uses(apart, "list", task=MEMO)[0]
    assert "red car" not in laid(apart.row_home / "case-files") and "blue boat" in laid(apart.row_home / files.MATTERS)


# -- one matter's papers are never another's ---------------------------------------------------------------------------


@pytest.mark.parametrize(("of", "saved_for"), [(MEMO, BRIEF), (BRIEF, MEMO)])
@pytest.mark.parametrize("how", ["as it lies", "copied under another name", "its page as text"])
def test_what_was_read_of_one_matter_is_never_saved_on_another(apart: Stand, of: str, saved_for: str, how: str) -> None:
    """FALSIFIER: go by where the file lies alone, and a copy of it goes; or by the other tasks' folders alone, and what
    was read of the request's own matter goes to another client's."""
    matter = {MEMO: MATTER, BRIEF: FAR}
    data = word("Their words.")
    apart.seat.readings[sha(data)] = {1: "Their page."}
    fid = apart.seat.add_file("Theirs.docx", data, matter[of], "w")

    def hands_back() -> None:
        assert uses(apart, "fetch", fid, task=of)[0] and uses(apart, "read", fid, "1", task=of)[0]
        here = files.at(apart.row_home, apart.seat.rows[ROW], matter[of])
        path = files.fetched(here, fid) if how != "its page as text" else here / "pages" / fid / "1.txt"
        assert path is not None
        if how == "copied under another name":
            made(apart, saved_for)  # the work folder
            path = Path(shutil.copy(path, apart.rec.work / "Ours.docx"))
        apart.back("new_document", "Here.", {"path": str(path), "folder_name": "Work", "task": saved_for})

    apart.does["worker"] = hands_back
    apart.does["fix refused"] = lambda: apart.back("answer", "It was not made.")
    assert apart.go() == "filed" and not apart.sent()
    assert "nothing of one is saved on another" in apart.given("fix refused")


def test_a_paper_both_matters_hold_is_taken_for_either(apart: Stand) -> None:
    """FALSIFIER: refuse whatever another matter holds too, and one form kept on both can go to neither."""
    fids = {t: apart.seat.add_file("Form.docx", word("A form."), m, "w") for t, m in ((MEMO, MATTER), (BRIEF, FAR))}

    def works() -> None:
        for t, fid in fids.items():
            assert uses(apart, "fetch", fid, task=t)[0]
        apart.back(
            "new_document", "Here.", {**made(apart, BRIEF, "Ours.docx"), "path": apart.work("Ours.docx", "A form.")}
        )

    apart.does["worker"] = works
    assert apart.go() == "filed" and "fix refused" not in apart.steps() and apart.replies() == ["Here."]


def test_nothing_is_handed_back_from_another_matters_folder_even_a_paper_both_hold(apart: Stand) -> None:
    """FALSIFIER: go by what the file holds alone, and where it was taken from is never looked at."""
    fids = {t: apart.seat.add_file("Form.docx", word("A form."), m, "w") for t, m in ((MEMO, MATTER), (BRIEF, FAR))}

    def works() -> None:
        for t, fid in fids.items():
            assert uses(apart, "fetch", fid, task=t)[0]
        path = files.fetched(files.at(apart.row_home, apart.seat.rows[ROW], FAR), fids[BRIEF])
        apart.back("new_document", "Here.", {"path": str(path), "folder_name": "Work", "task": MEMO})

    apart.does["worker"] = works
    apart.does["fix refused"] = lambda: apart.back("answer", "It was not made.")
    assert apart.go() == "filed" and "nothing of one is saved on another" in apart.given("fix refused")


TAKES_NO_TASK = [
    ("thread", ()), ("new", ()), ("related", ()), ("cases", ("invented",)),
    ("ready", ()), ("ready", ("run", "start")), ("ready", ("run", "status")),
]  # fmt: skip


@pytest.mark.parametrize(("verb", "rest"), TAKES_NO_TASK)
def test_a_task_given_where_none_is_taken_is_said_and_nothing_runs(
    apart: Stand, verb: str, rest: tuple[str, ...]
) -> None:
    """FALSIFIER: drop it, and a run that reads the request's own matter is taken for one of the other's."""
    ran = apart.root / "ran"
    start = ["{python}", "-c", f"open({str(ran)!r}, 'w')"]
    apart.settings["ready_made"] = [{"name": "run", "describe": "A run.", "start": start, "share_of_limit": 0.5}]
    held = laid(apart.row_home)
    out: list[str] = []
    assert not tool.run(verb, apart.seat, apart.row_home, list(rest), out.append, settings=apart.settings, task=BRIEF)
    said = " ".join(out)
    assert f"`{verb}` takes no `--task`: nothing was done." in said
    assert ("read that matter's pages yourself" in said) is (verb == "ready")
    assert [c.op for c in apart.seat.calls if c.op not in ("handover_row", "handover_stage")] == []
    assert laid(apart.row_home) == held and not ran.exists()


def test_a_name_given_where_none_is_taken_is_said_too(apart: Stand) -> None:
    ok, said = uses(apart, "list", task=MEMO, signer="Robin Doe")
    assert not ok and "`list` takes no `--for`: nothing was done." in said


@pytest.mark.parametrize("task", [MEMO, BRIEF])
def test_a_ready_made_run_is_named_for_unread_pages_of_the_requests_own_matter_alone(apart: Stand, task: str) -> None:
    fid = apart.seat.add_file("Scan.png", b"no words", MATTER if task == MEMO else FAR, "w")
    assert uses(apart, "fetch", fid, task=task)[0]
    said = uses(apart, "read", fid, "1", task=task)[1]
    assert "UNREAD: pages 1" in said and ("`ready` names a run" in said) is (task == MEMO)


@pytest.mark.parametrize("verb", tool.BY_TASK)
@pytest.mark.parametrize("own", [True, False])
def test_a_task_with_no_matter_is_said_before_anything_runs_and_takes_nothing_away(
    apart: Stand, verb: str, own: bool
) -> None:
    """FALSIFIER: go on with no matter, and the pages an agent read of the request's own are wiped as another's."""
    fid = apart.seat.add_file("Scan.png", b"no words", MATTER, "w")
    reading = Path(apart.work("reading.txt"))
    reading.write_text("What the scan says.")
    assert thread.lay(apart.seat, apart.row_home, _row(apart), lambda _line: None)
    assert uses(apart, "list", task=MEMO)[0] and uses(apart, "fetch", fid, task=MEMO)[0]
    assert uses(apart, "save", fid, "1", str(reading), task=MEMO)[0] and uses(apart, "library", "memo", task=MEMO)[0]
    apart.seat.ask(ROW, LIST)
    if not own:  # none has one
        for t in (row := apart.seat.rows[ROW])["envelope"]["tasks"]:
            t["matter_id"] = None
        row["matter_id"] = ""
    held, calls = laid(apart.row_home), len(apart.seat.calls)
    assert "What the scan says." in held
    rest = {"fetch": [fid], "read": [fid, "1"], "save": [fid, "1", str(reading)], "library": ["memo"]}.get(verb, [])
    ok, said = uses(apart, verb, *rest, task=LIST if own else "")
    assert not ok and said == files.NO_MATTER
    assert [c.op for c in apart.seat.calls[calls:]] == ["handover_row"] and laid(apart.row_home) == held


SPACES = json.loads((cost.OPERATOR / "ops-machine" / "workspaces.json").read_text())["workspaces"].values()
OWN = [(w["eight"], r) for w in SPACES for r in (w.get("eight") or {}).get("ready_made") or [] if r.get("own_matter")]


def test_each_run_that_reads_one_matter_says_so_to_the_agents() -> None:
    assert OWN and all("the request's own matter" in r["describe"] for _firm, r in OWN)


@pytest.mark.parametrize("on", [MATTER, FAR, None])
@pytest.mark.parametrize("first", [True, False])
def test_a_run_that_cannot_read_a_tasks_matter_never_raises_the_limit_for_it(on: str | None, first: bool) -> None:
    """With each firm's real settings. FALSIFIER: count it, and a memo may spend what only that run was approved for."""
    limited = [(firm, r) for firm, r in OWN if "limit_usd" in r]
    assert limited
    for firm, r in limited:
        task = {"id": BRIEF, "lane": r["limit_for"]["envelope.lane"][0], "matter_id": on, "envelope": {}}
        memo = {"id": MEMO, "lane": "", "matter_id": MATTER, "envelope": {}}
        raw = {"matter_id": MATTER, "envelope": {"lane": ""}, "tasks": [task, memo] if first else [memo, task]}
        assert cost.elsewhere(raw) == ({BRIEF} if on == FAR else set())
        assert cost.limit(firm, raw) == (firm["limit_usd"] if on == FAR else r["limit_usd"])
        assert cost.limit(firm, raw | {"matter_id": ""}) == r["limit_usd"]  # not set yet: it may still be this one


# -- the matter of one task --------------------------------------------------------------------------------------------


@pytest.fixture
def unset(two: Stand) -> Stand:
    """Two asks for two matters, neither of which the email gave."""
    row = two.seat.rows[ROW]
    row["envelope"], row["matter_id"], row["matter_number"] = {}, "", ""
    two.seat.add_matter("matter-3", "1003", "Invented Three")
    for task in (MEMO, BRIEF):
        two.seat.ask(ROW, task)
    return two


def matters(stand: Stand) -> dict[str, str]:
    """Each task's matter, as the seat gives it."""
    return {t["id"]: t["matter_id"] or "" for t in _row(stand).raw["tasks"]}


def sets(stand: Stand) -> list[dict[str, Any]]:
    return [c.args for c in stand.seat.calls if c.op == "handover_matter"]


@pytest.mark.parametrize("order", [(MEMO, BRIEF), (BRIEF, MEMO)])
def test_two_asks_with_no_matter_are_each_set_corrected_and_saved_on_their_own(unset: Stand, order: Any) -> None:
    """FALSIFIER: leave the task out of any one call, and it moves the other's matter with its own."""
    right = {MEMO: ("1001", MATTER), BRIEF: ("1002", FAR)}

    def corrects() -> None:
        for t in order:
            assert uses(unset, "matter", "1003", "matter-3", task=t)[0]
        held = dict.fromkeys(right, "matter-3")
        assert matters(unset) == held
        for t in order:
            assert uses(unset, "matter", *right[t], task=t)[0]
            held[t] = right[t][1]
            assert matters(unset) == held and unset.seat.rows[ROW]["matter_id"] == held[MEMO]
        unset.back("new_document", "Both.", made(unset, MEMO), made(unset, BRIEF))

    unset.does["worker"] = corrects
    assert unset.go() == "filed" and unset.replies() == ["Both."]
    assert on(unset) == {MATTER: [f"{MEMO}.docx"], FAR: [f"{BRIEF}.docx"]}


@pytest.mark.parametrize("already", [False, True])
def test_with_several_to_set_and_none_named_it_asks_which_and_changes_nothing(unset: Stand, already: bool) -> None:
    """FALSIFIER: go on, and one matter is set for both; or, both set already, a correction of one moves both."""
    if already:
        assert uses(unset, "matter", "1001", MATTER, task=MEMO)[0] and uses(unset, "matter", "1002", FAR, task=BRIEF)[0]
    before, asked = matters(unset), len(sets(unset))
    ok, said = uses(unset, "matter", "1003", "matter-3")
    assert not ok and "Add `--task`" in said and MEMO in said and BRIEF in said
    assert matters(unset) == before and len(sets(unset)) == asked


def test_a_task_that_is_not_the_requests_is_said_and_nothing_is_set(unset: Stand) -> None:
    ok, said = uses(unset, "matter", "1001", MATTER, task="01OTHER")
    assert not ok and MEMO in said and not sets(unset)


def test_the_only_one_with_no_matter_needs_no_task_named(two: Stand) -> None:
    two.seat.ask(ROW, BRIEF)
    assert uses(two, "matter", "1002", FAR)[0] and matters(two) == {MEMO: MATTER, LIST: FAR, BRIEF: FAR}
    assert uses(two, "matter", "1001", MATTER)[0] and matters(two) == {MEMO: MATTER, LIST: FAR, BRIEF: MATTER}


@pytest.mark.parametrize("task", ["", MEMO, LIST])
def test_a_matter_the_ask_itself_named_stays(two: Stand, task: str) -> None:
    two.seat.add_matter("matter-3", "1003", "Invented Three")
    before = matters(two)
    ok, said = uses(two, "matter", "1003", "matter-3", task=task)
    assert not ok and "it stays" in said and matters(two) == before


def test_one_task_being_on_a_matter_does_not_pass_for_all(two: Stand) -> None:
    """FALSIFIER: say it is set since the list is on it, and the memo is taken to be there too."""
    ok, said = uses(two, "matter", "1002", FAR)
    assert not ok and "it stays" in said and matters(two) == {MEMO: MATTER, LIST: FAR}


@pytest.mark.parametrize("landed", [BEFORE, AFTER])
@pytest.mark.parametrize("other", ["", FAR])
def test_a_lost_answer_is_judged_by_the_task_named_alone(unset: Stand, landed: str, other: str) -> None:
    """FALSIFIER: look whether every task, or any, is on it."""
    if other:
        assert uses(unset, "matter", "1002", other, task=MEMO)[0]
    unset.seat.fail(landed, "connection_reset_error", "handover_matter")
    ok, said = uses(unset, "matter", "1001", MATTER, task=BRIEF)
    assert ok is (landed == AFTER) and ("not seen to be set" in said) is (landed == BEFORE)
    assert matters(unset) == {MEMO: other, BRIEF: MATTER if landed == AFTER else ""}
    unset.seat.fail(BEFORE, "connection_reset_error", "handover_matter")
    assert not uses(unset, "matter", "1001", MATTER, task=MEMO)[0]  # the other's being on it says nothing of this one


@pytest.mark.parametrize("task", ["", "01ANY"])
def test_a_request_kept_as_one_piece_has_its_matter_set_as_before(stand: Stand, task: str) -> None:
    stand.seat.rows[ROW] |= {"envelope": {}, "matter_id": "", "matter_number": ""}
    assert uses(stand, "matter", "1001", MATTER, task=task)[0] and stand.seat.rows[ROW]["matter_id"] == MATTER
    assert all("task" not in args for args in sets(stand))


def test_the_operators_guess_is_confirmed_for_the_requests_first_task_alone(unset: Stand) -> None:
    unset.seat.rows[ROW] |= {"inferred_matter_id": MATTER, "inferred_matter_number": "1001"}
    assert uses(unset, "matter", "1002", FAR, task=BRIEF)[0] and matters(unset) == {MEMO: "", BRIEF: FAR}
    assert uses(unset, "matter", "1001", MATTER, task=MEMO)[0] and matters(unset) == {MEMO: MATTER, BRIEF: FAR}


@pytest.mark.parametrize("task", ["", MEMO])
def test_a_memo_that_names_its_matter_keeps_it_though_the_list_before_it_was_set_here(unset: Stand, task: str) -> None:
    unset.seat.rows[ROW]["envelope"] = {}
    unset.seat.ask(ROW, LIST, lane="listing", asked="the list")
    assert uses(unset, "matter", "1002", FAR)[0]
    unset.seat.ask(ROW, MEMO, MATTER)
    uses(unset, "matter", "1003", "matter-3", task=task)
    assert matters(unset)[MEMO] == MATTER
