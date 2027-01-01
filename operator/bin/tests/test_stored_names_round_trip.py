"""A seat goes to the release that stores the new names, back to the one before, and forward again, and loses nothing.

The two boots are run as they are written: this release's from ``templates/entrypoint-work-kinds.sh``, the one
before's from ``fixtures/stored_names/release-before.txt``, over one volume and one database, with a task part way
through. Then again with every boot cut off before each thing it changes.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

OPERATOR = Path(__file__).resolve().parents[2]
ROOTS = [OPERATOR, OPERATOR / "hermes-smd-overlay", OPERATOR / "connectors/_contract"]
sys.path[:0] = [str(p) for p in ROOTS if str(p) not in sys.path]

from records_contract import both_names  # noqa: E402 - the path is set just above
from workspace_broker import bound_replies, task_tables  # noqa: E402 - the path is set just above
from workspace_broker.audit_ledger import LedgerWriter  # noqa: E402 - the path is set just above
from workspace_broker.drafting_ledger import DraftingLedger  # noqa: E402 - the path is set just above

TASK = "01KTJ0BX0000000000000000AA"
REF = "<ask@firm.example>"
#: Each release's boot block, and which names it uses.
THIS = (OPERATOR / "templates/entrypoint-work-kinds.sh", 1)
BEFORE = (OPERATOR / "bin/tests/fixtures/stored_names/release-before.txt", 0)
#: What the block may change the volume with; each is counted, and a cut boot ends before the next one.
CHANGES = ("mv", "rm", "ln", "rmdir")
REASONS = ["document_too_long", "gate_refused"]


def _switch(at: Path) -> dict[str, object]:
    """The handed request switch as its readers take it, from either name of each key."""
    said = yaml.safe_load(at.read_text(encoding="utf-8"))
    return {name: both_names.switch(said, name) for name in both_names.SWITCHES}


class Seat:
    def __init__(self, root: Path) -> None:
        self.root, self.tree, self.db = root, root / "opt/data/tasks", root / "audit.db"
        self.tree.mkdir(parents=True)

    def boot(self, release: tuple[Path, int], cut: int | None = None, kinds: str = "drafting", broken: str = "") -> str:
        """One boot of ``release``: the tables, then the volume. ``cut`` ends it before change number ``cut``, where 0
        is before the tables and 1 between them and the first change to the volume. ``broken``: the command that fails every time."""
        text, side = release[0].read_text(encoding="utf-8"), release[1]
        if cut != 0:
            with sqlite3.connect(self.db) as conn:
                task_tables.settle(conn, later=side)
            conn.close()
        else:
            return ""
        block = text[text.index("# >>> jobs-volume") : text.index("# <<< jobs-volume")]
        counted = "".join(f'{c}() {{ step; {"false" if c == broken else "command " + c} "$@"; }}\n' for c in CHANGES)
        script = f"""set -e
n=0
step() {{ n=$((n + 1)); if [ "$n" = "{cut if cut is not None else ""}" ]; then exit 99; fi; }}
{counted}log() {{ echo "$*"; }}
install() {{ mkdir -p "${{@: -1}}"; }}
mountpoint() {{ return 0; }}
SMD_AUTHORED_KINDS={kinds}
SMD_TASKS_VOLUME_ROOT="{self.root}"
SMD_LAYOUT_TASKS_RUN=/run/smd-tasks SMD_LAYOUT_TASKS_DATA=/opt/data/tasks
{block}
echo "KINDS=$SMD_AUTHORED_KINDS"
"""
        ran = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)  # noqa: S603 - this repo's own boot block over a temp dir
        assert ran.returncode in ({0} if cut is None and not broken else {0, 1, 99}), ran.stderr
        return ran.stdout if ran.returncode == 0 else "cut"

    # What the release running now would find, asked of the readers both releases have.
    def folder(self, side: int) -> Path:
        return self.tree / ("drafting-jobs", "drafting-tasks")[side] / TASK

    def reads(self, side: int) -> dict[str, object]:
        at = self.folder(side)
        saved = both_names.read_json(at / "matter.json")
        proofs = self.tree / ("lane-proofs", "kind-proofs")[side]
        holds = self.tree / ("lane-holds", "kind-holds")[side]
        with sqlite3.connect(self.db) as conn:
            counts = task_tables.rows(conn)
            record = [both_names.row(json.loads(md)) for (md,) in conn.execute("SELECT metadata FROM audit_log")]
            spent = conn.execute(f"SELECT {('job_id', 'task_id')[side]}, cents FROM drafting_spend").fetchall()  # noqa: S608 - one of two names typed here
        conn.close()
        return {
            "envelope": both_names.read_json(at / "envelope.json"),
            "opened": [Path(p).read_text(encoding="utf-8") for p in saved["files"]],
            "switch": _switch(proofs.with_suffix(".yaml")),
            "runtime": proofs.with_name(proofs.name + ".runtime.json").read_text(encoding="utf-8"),
            "holds": both_names.read_json(holds / f"{TASK}.json"),
            "record": record,
            # The reply is known as sent, and is never sent again.
            "replied": bound_replies.claimed(str(self.db), REPLY),
            "again": bound_replies.claim(str(self.db), REPLY, "graph-1", REF, "s"),
            "spent": spent,
            "counts": sorted(counts.values()),
        }

    def shape(self) -> list[str]:
        """Every name on the volume, a link with what it points at."""
        return sorted(
            f"{p.relative_to(self.tree)}{' -> ' + os.readlink(p) if p.is_symlink() else ''}"
            for p in self.tree.rglob("*")
            if p.name != "volume-epoch.state"
        )


REPLY = f"drafting_task:{TASK}:1:delivered"
REPLY_WAS = f"drafting_job:{TASK}:1:delivered"


def _reply(seat: Seat, key: str) -> None:
    """The reply that tells the requester, sent once: claimed under the task, and entered in the Record."""
    assert bound_replies.claim(str(seat.db), key, "graph-1", REF, "s")
    said = json.dumps({"reply_binding": key, "task_id": TASK, "work_kind": "drafting"})
    LedgerWriter(str(seat.db)).append({"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "t", "metadata": said})


@pytest.fixture
def seat(tmp_path: Path) -> Seat:
    """A seat as the release before leaves it at rest, its task part way through."""
    s = Seat(tmp_path)
    at = s.folder(0)
    (at / "data/raw").mkdir(parents=True)
    paper = at / "data/raw/letter.txt"
    paper.write_text("the letter")
    (at / "envelope.json").write_text(json.dumps({"job_id": TASK, "lane": "drafting", "lane_key": "d.memo"}))
    (at / "matter.json").write_text(json.dumps({"job_id": TASK, "files": [str(paper)]}))
    (s.tree / "volume-epoch.state").write_text("epoch=2\n")
    (s.tree / "lane-proofs.yaml").write_text(
        f"schema: 1\nlanes: {{}}\nrevoked: []\nhandover_reasons: {json.dumps(REASONS)}\nhandover_options: [exhibits]\n"
    )
    (s.tree / "lane-proofs.runtime.json").write_text("{}")
    (s.tree / "lane-holds").mkdir()
    (s.tree / "lane-holds" / f"{TASK}.json").write_text(json.dumps({"job_id": TASK, "lane": "drafting"}))
    DraftingLedger(str(s.db))
    with sqlite3.connect(s.db) as conn:
        conn.execute("INSERT INTO drafting_spend (task_id, at, cents) VALUES (?, 't', 7)", (TASK,))
        task_tables.settle(conn, later=0)
    conn.close()
    _reply(s, REPLY)
    with sqlite3.connect(s.db) as conn:  # in the spelling of the release before, which nothing after rewrites
        conn.execute("UPDATE bound_replies SET binding_key = ?", (REPLY_WAS,))
        conn.execute("UPDATE audit_log SET metadata = ?", (json.dumps({"reply_binding": REPLY_WAS, "job_id": TASK}),))
    conn.close()
    return s


def test_there_and_back_and_there_again(seat: Seat) -> None:
    """MUTATION: drop the link, a folder from the boot's list, a name from the tables' list, or the switch's second
    spelling, and a step reads something else."""
    before, shapes = seat.reads(0), []
    assert before["opened"] == ["the letter"]
    assert before["switch"] == {"handed_reasons": REASONS, "handed_options": ["exhibits"]}
    assert before["record"] == [{"reply_binding": REPLY, "task_id": TASK}]
    assert (before["replied"], before["again"]) == (True, False)
    for release in (THIS, BEFORE, THIS, BEFORE):
        log, side = seat.boot(release), release[1]
        assert "KINDS=drafting\n" in log and "REFUSED" not in log, log
        assert seat.reads(side) == before
        shapes.append(seat.shape())
        again = seat.boot(release)  # a second boot changes nothing
        assert not re.search(r" (now|again)\b", again) and seat.shape() == shapes[-1]
    assert (shapes[0], shapes[1]) == (shapes[2], shapes[3])
    assert "drafting-jobs -> drafting-tasks" in shapes[0] and "drafting-tasks -> drafting-jobs" in shapes[1]


def test_what_this_release_wrote_is_read_by_the_one_before(seat: Seat) -> None:
    """The unseen half: a task and a reply that start after the move, then the seat is put back."""
    seat.boot(THIS)
    at = seat.folder(1)
    env = both_names.read_json(at / "envelope.json") | {"prior_task_id": TASK}
    (at / "envelope.json").write_text(json.dumps(both_names.stored(env)))
    (at / "matter.json").write_text(
        json.dumps(both_names.stored({"task_id": TASK, "files": [str(at / "data/raw/letter.txt")]}))
    )
    second = REPLY.replace(":1:", ":2:")
    _reply(seat, second)
    with sqlite3.connect(seat.db) as conn:
        assert (
            conn.execute("SELECT binding_key FROM bound_replies ORDER BY rowid").fetchall()[1][0][:14]
            == "drafting_task:"
        )
    conn.close()
    assert "job_id" not in (at / "envelope.json").read_text() + (at / "matter.json").read_text()
    now = seat.reads(1)
    assert now["record"][1] == {"reply_binding": second, "task_id": TASK, "work_kind": "drafting"}  # type: ignore[index]
    seat.boot(BEFORE)
    assert seat.reads(0) == now
    seat.boot(THIS)
    assert seat.reads(1) == now


@pytest.mark.parametrize("then", [THIS, BEFORE], ids=["finished", "put back"])
@pytest.mark.parametrize("cut_release", [THIS, BEFORE], ids=["this", "before"])
def test_a_boot_cut_off_before_any_change_is_finished_by_the_next(
    tmp_path: Path, seat: Seat, cut_release: tuple[Path, int], then: tuple[Path, int]
) -> None:
    """MUTATION: rename the folder after its link, or make the way back's link after its rename."""
    if cut_release is BEFORE:
        seat.boot(THIS)
    start, before = tmp_path / "start.tar", seat.reads(1 - cut_release[1])
    keep = ["opt", "audit.db"]
    subprocess.run(["tar", "-C", str(seat.root), "-cf", str(start), *keep], check=True)  # noqa: S603 - a temp dir of this test's
    whole = None
    for cut in range(60):
        subprocess.run(["rm", "-rf", *(str(seat.root / k) for k in keep)], check=True)  # noqa: S603 - a temp dir of this test's
        subprocess.run(["tar", "-C", str(seat.root), "-xf", str(start)], check=True)  # noqa: S603 - a temp dir of this test's
        ended = seat.boot(cut_release, cut=cut)
        log = seat.boot(then)
        assert "KINDS=drafting\n" in log and "REFUSED" not in log, (cut, log)
        assert seat.reads(then[1]) == before, cut
        # A folder never moved has no link to it.
        real = [name for name in seat.shape() if " -> " not in name]
        whole = whole or real
        assert real == whole, cut
        if ended not in ("", "cut"):
            assert cut > 5
            return
    pytest.fail("the boot never reached its end")


@pytest.mark.parametrize("kinds", ["drafting", "drafting,medchron,demand,litigation,negotiation,records"])
@pytest.mark.parametrize("release", [THIS, BEFORE], ids=["this", "before"])
def test_two_proofs_files_that_differ_never_stop_a_kind_of_work(
    seat: Seat, release: tuple[Path, int], kinds: str
) -> None:
    """The old file outlived a boot, and the vault's newer one was installed beside it under the name this release
    reads: that one stands. MUTATION: refuse on the difference, as a check of the switch did, and no boot recovers."""
    if release is BEFORE:
        seat.boot(THIS)
    name = ("lane-proofs.yaml", "kind-proofs.yaml")
    was, now = seat.tree / name[1 - release[1]], seat.tree / name[release[1]]
    newer = was.read_text().replace("gate_refused", "no_reply")
    assert newer != was.read_text()
    now.write_text(newer)
    for _ in range(3):
        log = seat.boot(release, kinds=kinds)
        assert f"KINDS={kinds}\n" in log and "REFUSED" not in log, log
        assert now.read_text() == newer and not was.exists()


@pytest.mark.parametrize("fails", CHANGES)
def test_one_failed_change_is_put_right_by_the_next_boot(seat: Seat, fails: str) -> None:
    """A full disk at one boot: whatever that boot did, the vault's file lands under the new name before the next."""
    before = seat.reads(0)
    seat.boot(THIS, broken=fails)
    old, new = seat.tree / "lane-proofs.yaml", seat.tree / "kind-proofs.yaml"
    if old.exists():
        new.write_text(old.read_text())
    for _ in range(2):
        log = seat.boot(THIS)
        assert "KINDS=drafting\n" in log and "REFUSED" not in log, log
    assert seat.reads(1) == before


def test_a_path_this_release_saved_opens_after_a_cut_boot_and_a_put_back(tmp_path: Path, seat: Seat) -> None:
    """A task begun here saves its folder's new name in full. The seat is put back, boots this release again, is cut
    off, and starts the one before. MUTATION: take the link that release left away before the folder has moved."""
    seat.boot(THIS)
    saved = seat.folder(1) / "data/raw/letter.txt"
    seat.boot(BEFORE)
    assert saved.read_text() == "the letter"
    start = tmp_path / "start.tar"
    subprocess.run(["tar", "-C", str(seat.root), "-cf", str(start), "opt", "audit.db"], check=True)  # noqa: S603 - a temp dir of this test's
    for cut in range(60):
        subprocess.run(["rm", "-rf", str(seat.root / "opt"), str(seat.db)], check=True)  # noqa: S603 - a temp dir of this test's
        subprocess.run(["tar", "-C", str(seat.root), "-xf", str(start)], check=True)  # noqa: S603 - a temp dir of this test's
        ended = seat.boot(THIS, cut=cut)
        seat.boot(BEFORE)
        assert saved.read_text() == "the letter", cut
        assert not list(seat.tree.glob("*.link")), cut
        if ended not in ("", "cut"):
            assert cut > 5
            return
    raise AssertionError("no boot ran to its end")


def test_the_tables_cut_off_half_way_are_as_they_were(seat: Seat) -> None:
    """The move is one transaction: a machine that dies inside it leaves the names it had."""
    before = seat.reads(0)
    dies = (
        "import os, sqlite3, sys\nfrom workspace_broker import task_tables as t\n"
        "t._view = lambda *a: os._exit(9)\nt.settle(sqlite3.connect(sys.argv[1]))\n"
    )
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": ":".join(map(str, ROOTS))}
    ran = subprocess.run([sys.executable, "-c", dies, str(seat.db)], env=env, check=False)  # noqa: S603 - this test's own lines
    assert ran.returncode == 9
    assert seat.reads(0) == before
    seat.boot(THIS)
    assert seat.reads(1) == before
