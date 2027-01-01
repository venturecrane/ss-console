"""What an Operator has stored comes up the same on this image, which renames nothing.

The volume and the database are made here as ``img-202701010126-62713583`` leaves them: every folder, file, table and
column by its name of today, with that image's links and views beside them, and inside them what was written before the
names changed, which nothing rewrites. The boot block is run as it is written.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

OPERATOR = Path(__file__).resolve().parents[2]
ROOTS = [
    OPERATOR,
    OPERATOR / "hermes-smd-overlay",
    OPERATOR / "connectors/_contract",
    OPERATOR / "workspace_broker/tests",
]
sys.path[:0] = [str(p) for p in ROOTS if str(p) not in sys.path]

import names_before  # noqa: E402 - the path is set just above
from records_contract import both_names  # noqa: E402 - the path is set just above
from workspace_broker import bound_replies  # noqa: E402 - the path is set just above
from workspace_broker.audit_ledger import LedgerWriter  # noqa: E402 - the path is set just above
from workspace_broker.drafting_ledger import DraftingLedger  # noqa: E402 - the path is set just above

TASK = "01KTJ0BX0000000000000000AA"
REF = "<ask@firm.example>"
REPLY = f"drafting_task:{TASK}:1:delivered"
REPLY_WAS = f"drafting_job:{TASK}:1:delivered"
REASONS = ["document_too_long", "gate_refused"]
SWITCHES = {"today's": ("handed_reasons", "handed_options"), "the one before": ("handover_reasons", "handover_options")}


class Seat:
    def __init__(self, root: Path) -> None:
        self.root, self.tree, self.db = root, root / "opt/data/tasks", root / "audit.db"

    def boot(self) -> str:
        """One boot: a new /run, the block, then the broker's own start on the database."""
        shutil.rmtree(self.root / "run", ignore_errors=True)
        (self.root / "run").mkdir()
        text = (OPERATOR / "templates/entrypoint-work-kinds.sh").read_text(encoding="utf-8")
        block = text[text.index("# >>> tasks-volume") : text.index("# <<< tasks-volume")]
        script = f"""set -euo pipefail
log() {{ echo "$*"; }}
install() {{ mkdir -p "${{@: -1}}"; }}
mountpoint() {{ return 1; }}
mount() {{ rmdir "$3"; ln -s "$2" "$3"; }}
SMD_AUTHORED_KINDS=drafting
SMD_TASKS_VOLUME_ROOT="{self.root}"
SMD_LAYOUT_TASKS_RUN=/run/smd-tasks SMD_LAYOUT_TASKS_DATA=/opt/data/tasks
{block}
echo "KINDS=$SMD_AUTHORED_KINDS"
"""
        ran = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)  # noqa: S603 - this repo's own boot block over a temp dir
        assert ran.returncode == 0, ran.stderr
        LedgerWriter(str(self.db)).ensure_schema()
        DraftingLedger(str(self.db))
        return ran.stdout

    def reads(self) -> dict[str, object]:
        """What the programs of this image find of the work done before it."""
        at = self.tree / "drafting-tasks" / TASK
        with sqlite3.connect(self.db) as conn:
            record = [both_names.row(json.loads(md)) for (md,) in conn.execute("SELECT metadata FROM audit_log")]
            spent = conn.execute("SELECT task_id, cents FROM drafting_spend").fetchall()
            tasks = conn.execute("SELECT count(*) FROM drafting_tasks").fetchone()
        conn.close()
        said = yaml.safe_load((self.tree / "kind-proofs.yaml").read_text(encoding="utf-8"))
        return {
            "envelope": both_names.read_json(at / "envelope.json"),
            "opened": [Path(p).read_text("utf-8") for p in both_names.read_json(at / "matter.json")["files"]],
            "switch": {name: both_names.switch(said, name) for name in both_names.SWITCHES},
            "holds": both_names.read_json(self.tree / f"kind-holds/{TASK}.json"),
            "record": record,
            "replied": bound_replies.claimed(str(self.db), REPLY),
            "again": bound_replies.claim(str(self.db), REPLY, "graph-1", REF, "s"),
            "spent": spent,
            "month": DraftingLedger(str(self.db)).spend_between("a", "z"),  # what its limit is held against
            "tasks": tasks,
        }

    def volume(self) -> dict[str, str]:
        """Every name on the volume, with what it holds or points at."""
        return {
            str(p.relative_to(self.tree)): os.readlink(p) if p.is_symlink() else p.read_text("utf-8")
            for p in self.tree.rglob("*")
            if p.is_symlink() or p.is_file()
        }


@pytest.fixture(params=SWITCHES)
def seat(request: pytest.FixtureRequest, tmp_path: Path) -> Seat:
    """A seat at rest on the image before, with one task its first release began and one reply sent."""
    s = Seat(tmp_path)
    at = s.tree / "drafting-tasks" / TASK
    (at / "data/raw").mkdir(parents=True)
    (at / "data/raw/letter.txt").write_text("the letter")
    (s.tree / "drafting-jobs").symlink_to("drafting-tasks")
    saved = tmp_path / f"run/smd-jobs/drafting-jobs/{TASK}/data/raw/letter.txt"
    (at / "envelope.json").write_text(json.dumps({"job_id": TASK, "lane": "drafting"}))
    (at / "matter.json").write_text(json.dumps({"job_id": TASK, "files": [str(saved)]}))
    (s.tree / "volume-epoch.state").write_text("epoch=2\noutcome=moved\nfiles_before=3\nfiles_after=3\n")
    reasons, options = SWITCHES[request.param]
    (s.tree / "kind-proofs.yaml").write_text(
        f"schema: 1\nlanes: {{}}\nrevoked: []\n{reasons}: {json.dumps(REASONS)}\n{options}: [exhibits]\n"
    )
    (s.tree / "kind-proofs.runtime.json").write_text("{}")
    (s.tree / "kind-holds").mkdir()
    (s.tree / f"kind-holds/{TASK}.json").write_text(json.dumps({"job_id": TASK, "lane": "drafting"}))
    DraftingLedger(str(s.db))
    assert bound_replies.claim(str(s.db), REPLY_WAS, "graph-1", REF, "s")
    LedgerWriter(str(s.db)).append({"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "t", "metadata": "{}"})
    with sqlite3.connect(s.db) as conn:  # in the words of the release that wrote them
        conn.execute("INSERT INTO drafting_spend (task_id, at, cents) VALUES (?, 't', 7)", (TASK,))
        conn.execute("UPDATE bound_replies SET binding_key = ?", (REPLY_WAS,))
        conn.execute("UPDATE audit_log SET metadata = ?", (json.dumps({"reply_binding": REPLY_WAS, "job_id": TASK}),))
        names_before.views(conn)
    conn.close()
    return s


def test_what_the_image_before_left_comes_up_the_same(seat: Seat) -> None:
    """MUTATION: drop the /run/smd-jobs link, a word from both_names, or the switch's second spelling."""
    volume = seat.volume()
    for _ in range(2):
        log = seat.boot()
        assert log == "KINDS=drafting\n"
        assert seat.volume() == volume
        assert seat.reads() == {
            "envelope": {"task_id": TASK, "work_kind": "drafting"},
            "opened": ["the letter"],
            "switch": {"handed_reasons": REASONS, "handed_options": ["exhibits"]},
            "holds": {"task_id": TASK, "work_kind": "drafting"},
            "record": [{"reply_binding": REPLY, "task_id": TASK}],
            "replied": True,  # the reply is known as sent, and is never sent again
            "again": False,
            "spent": [(TASK, 7)],
            "month": 7,
            "tasks": (0,),
        }
    with sqlite3.connect(seat.db) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'").fetchall() == []
    conn.close()


def test_no_older_folder_is_needed(seat: Seat) -> None:
    """Started without that image's links, it comes up and makes none of them."""
    (seat.tree / "drafting-jobs").unlink()
    assert seat.boot() == "KINDS=drafting\n"
    assert not (seat.tree / "drafting-jobs").exists()
