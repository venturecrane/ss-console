"""What a seat stores is said in the Product Definition's names (docs/plans/product-definition/code-names.md, slice E).

A program holds a field by the name it is stored under, and hears what was stored under the name before through
``records_contract/both_names.py``; a table, a column, a folder and a file are the new ones wherever they are said. This holds the second
half over every program's own text, and the first by following what a program reads from a store, or puts in one
(``stored_name_use.py``): code written before the names moved merges without a conflict and then finds nothing. What
each writer stores is held where the writer is tested, and what every reader hears in ``test_seat_reads_both_names.py``.

A shell script's own Python is not read, nor is a value kept on an object between two of its methods.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
for at in (
    Path(__file__).parent,
    OPERATOR,
    OPERATOR / "runners/tasks",
    OPERATOR / "connectors/_contract",
    OPERATOR / "workspace_broker/tests",
):
    sys.path.insert(0, str(at))

import names_before  # noqa: E402 - the path is set just above
import stored_name_use  # noqa: E402 - the path is set just above
from bin.lib.work_kind_fingerprints import seat_shipped  # noqa: E402 - the path is set just above
from records_contract import both_names  # noqa: E402 - the path is set just above
from tasks import work_kind_proof, work_kinds  # noqa: E402 - the path is set just above
from workspace_broker import smd_owed  # noqa: E402 - the path is set just above

#: The folders beside the task runner that a seat is shipped with it.
SHIPPED = tuple(
    sorted(
        {str(Path(f).parent) for f in seat_shipped.walk(OPERATOR).files if f.endswith(".py") and "__init__" not in f}
    )
)
SEAT = ("workspace_broker", "core", "runners/tasks/tasks", "hermes-smd-overlay/shared", "hermes-smd-overlay/plugins",
        *SHIPPED)  # fmt: skip
#: A folder or a file of the seat's run directory under the name before.
PLACE = re.compile(r"(?<![\w-])((demand|drafting|litigation|negotiation|\{\w+\}|X)-jobs|lane-(proofs|holds?))\b")
SQL = re.compile(r"\b(INSERT INTO|UPDATE|SELECT|DELETE FROM|CREATE (TABLE|INDEX|UNIQUE))\b")
#: A table or a column under the name before. One asked for by a new name and answered ``AS`` the known one, which the
#: program holds, is no column; nor is a field read inside a JSON text.
STORED = re.compile(
    r"(?<!AS )(?<!\$\.)(?<![\w:])("
    + "|".join(sorted({*names_before.TABLES, *names_before.LATER_TABLES, *names_before.COLUMNS}))
    + r")\b"
)
#: Programs that say a name before and store nothing under it, each with why.
ELSEWHERE = {
    "runners/tasks/tasks/workspace_take.py": "a hold kept before the move is still found in its task's folder",
}
#: Everywhere the seat's Python lives.
IMAGE = ("workspace_broker", "core", "runners", "hermes-smd-overlay", "connectors", "templates", "adapter", "safety_substrate",
         "skills", *SHIPPED)  # fmt: skip


def said(source: str) -> set[str]:
    """The names before that a program's text says as a place, or in its SQL; its docstrings say nothing to a store."""
    tree = ast.parse(source)
    prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    texts = [t for n in ast.walk(tree) if id(n) not in prose and (t := stored_name_use.text_of(n)) is not None]
    return {m.group(1) for t in texts for m in PLACE.finditer(t)} | {
        m.group(1) for t in texts if SQL.search(t) for m in STORED.finditer(t)
    }


def test_no_seat_program_names_a_table_a_folder_or_a_file_the_way_it_was() -> None:
    programs = {
        str(p.relative_to(OPERATOR)): said(p.read_text(encoding="utf-8"))
        for root in SEAT
        for p in (OPERATOR / root).rglob("*.py")
        if not {"tests", "build", ".venv"} & set(p.parts)
    }
    assert len(programs) > 300  # the roots still hold the seat's programs
    assert {f: sorted(w) for f, w in programs.items() if w and f not in ELSEWHERE} == {}
    assert sorted(f for f in ELSEWHERE if not programs[f]) == [], "an entry that excuses nothing goes"


def test_this_release_says_it_writes_the_new_names_and_starts_from_them() -> None:
    assert both_names.IMAGE == {"writes": 2, "undoes": 2, "reads_from": 2}
    assert work_kinds.KIND_TASKS_DIR == {
        "medchron": "tasks",
        **{k: f"{k}-tasks" for k in ("demand", "drafting", "litigation", "negotiation")},
    }
    assert work_kind_proof.AUTHORED_NAME == "kind-proofs.yaml"


def test_every_owed_kind_a_program_holds_that_has_a_new_name_is_stored_under_it() -> None:
    kinds = {v for k, v in vars(smd_owed).items() if k.startswith("KIND_") and isinstance(v, str)}
    renamed = {k for k in kinds if both_names.heard(k.replace("task", "job")) == k != k.replace("task", "job")}
    assert renamed and not [k for k in kinds if "job" in both_names.stored_word(k)]
    assert all(both_names.heard(both_names.stored_word(k)) == k for k in kinds)


@pytest.mark.parametrize(
    "line",
    [
        'at = run_dir / "demand-jobs"',
        'at = run_dir / f"{kind}-jobs"',
        'p = run_dir / "lane-proofs.yaml"',
        'conn.execute("INSERT INTO drafting_spend (job_id, at) VALUES (?, ?)")',
        'conn.execute("SELECT text FROM handover_deliveries")',
        'conn.execute(f"UPDATE drafting_waiting SET after_job_id = ? WHERE {where}")',
    ],
)
def test_the_check_can_fail(line: str) -> None:
    assert said(line)
    assert not said('"""' + line.replace('"', "'") + '"""')


@pytest.mark.parametrize(
    "line",
    ['q = "SELECT task_id AS job_id FROM drafting_spend"', "q = \"SELECT json_extract(m, '$.job_id') FROM audit_log\""],
)
def test_a_known_name_held_or_read_is_no_store(line: str) -> None:
    assert not said(line)


def test_no_seat_program_reads_or_stores_a_name_as_it_was() -> None:
    """``both_names`` says the names before from its list, so nothing needs an excuse.

    ``job.json`` had one while a program held its keys by the names before and the file was written as it held them. A
    program holds them by today's now, so the file says today's. No release reads another's: each writes it afresh
    before every run and every resume (``test_seat_reads_both_names.test_every_kind_of_work_reads_its_saved_request``)."""
    sources = stored_name_use.seat_sources(OPERATOR, IMAGE)
    assert len(sources) > 1000  # the roots still hold the seat's programs
    found = stored_name_use.uses(sources)
    assert found == [], "go through records_contract/both_names.py"


def built(program: ast.Module) -> list[str]:
    """Each stored word of before that a program makes out of what it holds (``f"handover_{form}"``)."""
    out = []
    for node in ast.walk(program):
        if not isinstance(node, ast.JoinedStr):
            continue
        fixed = [n.value if isinstance(n, ast.Constant) else None for n in node.values]
        shape = "".join(r"\w+" if text is None else re.escape(str(text)) for text in fixed).partition(":")[0]
        if re.search("job|handover", shape) and any(re.fullmatch(shape, was) for was in both_names.WORDS.values()):
            out.append(ast.unparse(node))
    return out


def test_no_program_makes_a_stored_word_of_before_from_its_parts() -> None:
    """No list of whole words finds one: a request closed as one that asked for nothing was found by nobody."""
    programs = [p for root in (*IMAGE, "document_deliverables") for p in (OPERATOR / root).rglob("*.py")]
    ours = [p for p in programs if not {"tests", "build", ".venv"} & set(p.parts) and p.name != "both_names.py"]
    assert len(ours) > 1000
    said_by = {str(p.relative_to(OPERATOR)): built(ast.parse(p.read_text(encoding="utf-8"))) for p in ours}
    assert {name: found for name, found in said_by.items() if found} == {}
    for old in ('f"handover_{form}"', 'f"{kind}_job:{i}"'):
        assert built(ast.parse(old))
    assert not built(ast.parse('f"handed_{form}"'))


ROWS = "rows = conn.execute('SELECT * FROM smd_owed').fetchall()\n"
#: How a program goes wrong, each in the least code that does it. The first four are the drafting cost limit's, which
#: merged beside the move without a conflict and would have counted nothing (the fourth is a table, held above).
ASKED_AS_IT_WAS = {
    "a stored envelope's kind of work": """
def tasks_of(env):
    return list(env["tasks"])
def kinds(owed: sqlite3.Row):
    return {str(t["lane"]) for t in tasks_of(json.loads(owed["envelope_json"] or "{}"))}
""",
    "how a row was closed, against a constant": 'WHY = "handover_delivered"\n'
    + ROWS
    + 'n = [r["closed_why"] == WHY for r in rows]',
    "a field inside a Record entry": """conn.execute("SELECT 1 FROM audit_log WHERE json_extract(metadata, '$.job_id') = ?", (i,))""",
    "a nested field, in another column": """q = f"SELECT json_extract(x.{col}, '$.was.prior_job_id') FROM {table} x\"""",
    "a word given to a query by its caller": """
def find(conn, kind):
    return conn.execute("SELECT 1 FROM smd_owed WHERE kind = ?", (kind,))
find(conn, "job_stopped")
""",
    "the start of a stored key": ROWS + 'n = [r["kind"].startswith("drafting_job:") for r in rows]',
    "a table looked up by a stored word": 'LANES = {"job_stopped": "drafting"}\n'
    + ROWS
    + 'n = [LANES[r["kind"]] for r in rows]',
    "a key made of a word and an id": 'conn.execute("SELECT 1 FROM t WHERE k = ?", (f"handover_delivered:{i}",))',
    "a stored text known by its column": 'def f(row: Any):\n    return json.loads(row["delivery_json"])["prior_job"]',
    "a word said in a query": """conn.execute("SELECT 1 FROM smd_owed WHERE closed_why LIKE 'handover_covered:%'")""",
    "a word of a row taken apart": """
KINDS = frozenset({"job_stopped"})
for i, kind in conn.execute("SELECT id, kind FROM smd_owed"):
    if kind in KINDS: pass
""",
    "a word under another column's name": """
for r in conn.execute("SELECT closed_why AS w FROM smd_owed"):
    if r["w"] == "handover_delivered": pass
""",
    "a task's own saved file": 'd = json.loads((folder / "served.json").read_text())\nn = d.get("by_lane")',
    "a file read through an open handle": 'with open(p) as fh:\n    for line in fh:\n        n = json.loads(line)["wake_job_id"]',
    "the switch in the authored proofs file": 'n = yaml.safe_load(p.read_text()).get("handover_reasons")',
    "a column of a whole row": ROWS + 'n = [r["job_id"] for r in rows]',
    "a key asked after": 'd = json.loads(p.read_text())\nif "lane" in d: pass',
    "a request saved": '(folder / "envelope.json").write_text(json.dumps({"lane": lane}))',
    "a field put in a row": 'conn.execute("INSERT INTO t (envelope_json) VALUES (?)", (json.dumps([{"job_id": i}]),))',
    "a file written through a handle": 'json.dump({"prior_job": i}, fh)',
}


@pytest.mark.parametrize("how", ASKED_AS_IT_WAS)
def test_a_name_read_or_stored_as_it_was_is_caught(how: str) -> None:
    assert _uses(ASKED_AS_IT_WAS[how])


#: The same names where they are no store's, or have been through ``both_names``.
FREE = {
    "a request on the socket": 'd = json.loads(conn.recv(100))\nn = d["job_id"]',
    "said in a call": 'client.request({"action": "alert", "lane": "drafting", "job_id": i})\nalert(broker, lane="drafting")',
    "what a call answers": 'n = client.request({"action": "row"})["job_id"]',
    "a program's own mapping": 'd = {"lane": 1}\nn = d["lane"]',
    "a word held and compared": 'kind = "job_stopped"\nif kind == "job_stopped": pass',
    "a word where none was renamed": ROWS + 'n = [r["document_class"] == "job_stopped" for r in rows]',
    "a column answered by its known name": 'for r in conn.execute("SELECT *, task_id AS job_id FROM t"):\n    n = r["job_id"]',
    "another's field of the new name": 'n = json.loads(p.read_text())["task_id"]',
    "a file heard": 'n = both_names.read_json(p)["task_id"]',
    "an envelope heard": ROWS + 'n = [both_names.read_text(r["envelope_json"])["work_kind"] for r in rows]',
    "a request heard and put back as it was heard": """
env = both_names.read_text(row["envelope_json"])
conn.execute("UPDATE smd_owed SET envelope_json = ?", (json.dumps({**env, "seat_notes": {}}),))
""",
    "a word heard": ROWS + 'n = [both_names.heard(r["closed_why"] or "") == "handed_delivered" for r in rows]',
    "a word given both ways": 'conn.execute("SELECT 1 FROM t WHERE kind IN (?, ?)", both_names.spellings("task_stopped"))',
    "a field asked for both ways": "conn.execute(f\"SELECT {both_names.sql('task_id')} FROM audit_log\")",
    "stored through both_names": 'p.write_text(both_names.stored_json({"work_kind": kind}))',
    "said in words": '"""``json_extract(metadata, \'$.job_id\')`` WHERE kind = \'job_stopped\'"""',
}


@pytest.mark.parametrize("how", FREE)
def test_a_known_name_that_is_no_stores_is_free(how: str) -> None:
    assert _uses(FREE[how]) == []


def _uses(source: str) -> list[stored_name_use.Use]:
    top = "import json, sqlite3, yaml\nfrom records_contract import both_names\n"
    return stored_name_use.uses({"workspace_broker/one.py": top + source})


def test_what_one_program_reads_is_followed_into_another() -> None:
    reads = "import json\ndef held(p):\n    return json.loads(p.read_text())\n"
    asks = "from .reads import held\ndef kind(p):\n    return held(p)[{!r}]\n"
    two = {"workspace_broker/reads.py": reads, "workspace_broker/asks.py": asks.format("lane")}
    assert [(u.path, u.name) for u in stored_name_use.uses(two)] == [("workspace_broker/reads.py", "lane")]
    assert not stored_name_use.uses(two | {"workspace_broker/asks.py": asks.format("work_kind")})
