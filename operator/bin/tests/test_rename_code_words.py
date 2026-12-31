"""scripts/rename/code_words.py --check: a use of an old name whose definition has already been changed.

It went unseen on 2026-12-29: a branch's file, merged after the rename, still called a function by the name it no
longer had, and the check left it out as "not defined here"."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

TOOL = Path(__file__).resolve().parents[3] / "scripts" / "rename" / "code_words.py"
DEFINES = "class Row:\n    task_age: int = 0\n\n\ndef open_task(task_row): ...\n\n\nTASK_LIMIT = 3\n"


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("code_words_tool", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _left(tool: ModuleType, text: str, defines: str = DEFINES, meanings: dict | None = None) -> list[str]:
    return tool.gone({"operator/a.py": defines, "operator/b.py": text}, {"a", "b", "operator"}, meanings or {})


@pytest.mark.parametrize(
    "text",
    [
        "from a import open_job\n",
        "import a\n\na.open_job(1)\n",
        "import a\n\nprint(a.JOB_LIMIT)\n",
        "def f(row):\n    return row.job_age\n",
        "import a\n\na.open_task(job_row=1)\n",
        "def f():\n    return open_job(1)\n",
    ],
)
def test_a_use_whose_definition_was_renamed_is_said(tool: ModuleType, text: str) -> None:
    assert len(_left(tool, text)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "from a import open_task\n\nopen_task(1)\n",
        "from outside_software import open_job\n\nopen_job(1)\n",
        "def f(x):\n    return x.nightly_job\n",
        '"""open_job was its name once."""\n',
    ],
)
def test_a_name_that_is_right_is_not(tool: ModuleType, text: str) -> None:
    assert _left(tool, text) == []


def test_an_old_name_still_defined_somewhere_is_not(tool: ModuleType) -> None:
    assert _left(tool, "import a\n\na.open_job(1)\n", DEFINES + "\n\ndef open_job(): ...\n") == []


def test_a_word_that_means_something_else_in_that_file_is_not(tool: ModuleType) -> None:
    assert _left(tool, "import a\n\na.open_job(1)\n", meanings={"operator/b.py": ({"job"}, set())}) == []


#: A module that answers for each call of a contract, and for nothing else.
DOOR = "{0}\n\ndef __getattr__(call):\n    if call not in {1}:\n        raise AttributeError(call)\n    return call\n"
CONTRACT = 'CALLS: dict[str, int] = {"open_job": 1}\nOTHER = {"shut_job": 1}\n'
RENAMED = "def open_task(): ...\n\n\ndef shut_task(): ...\n"


@pytest.mark.parametrize(
    "files",
    [
        {"operator/door.py": DOOR.format(CONTRACT, "CALLS")},
        {"operator/door.py": DOOR.format("from kept.calls import CALLS", "CALLS"), "operator/kept/calls.py": CONTRACT},
        {"operator/door.py": DOOR.format("from kept import CALLS as C", "C"), "operator/kept/__init__.py": CONTRACT},
    ],
)
def test_a_call_a_module_answers_from_its_contract_is_defined_and_no_other_name_is(
    tool: ModuleType, files: dict[str, str]
) -> None:
    """FALSIFIER: count the keys of every dictionary, or leave the door out of what is defined."""
    uses = {"operator/a.py": RENAMED, "operator/b.py": "import door\n\ndoor.open_job()\ndoor.shut_job()\n"}
    (left,) = tool.gone(files | uses, {"a", "b", "door", "kept", "operator"}, {})
    assert left.startswith("operator/b.py:4: shut_job ")
    shut = {path: text.replace("def __getattr__(", "def answer(") for path, text in files.items()}
    assert len(tool.gone(shut | uses, {"a", "b", "door", "kept", "operator"}, {})) == 2


def test_this_tree_has_none(tool: ModuleType) -> None:
    root = TOOL.parents[2]
    assert tool.gone(*tool.python_files(root), tool.other_meanings()) == []


@pytest.fixture(scope="module")
def own(tool: ModuleType) -> ModuleType:
    sys.path.insert(0, str(TOOL.parent))
    return importlib.import_module("own_names")


@pytest.mark.parametrize(
    ("query", "said"),
    [
        # The month's cost limit, 2026-12-30: merged after the tables moved, with no conflict, and it counted nothing.
        ("SELECT json_extract(metadata, '$.job_id') FROM audit_log WHERE action_type = ?", "job_id"),
        ("SELECT SUM(cents) FROM drafting_spend WHERE json_extract(envelope, '$.lane') = ?", "lane"),
        ("SELECT owed_id FROM handover_deliveries", "handover_deliveries"),
        ("SELECT json_extract(metadata, '$.task_id') FROM audit_log", None),
        ("SELECT state FROM tasks WHERE name = ?", None),
    ],
)
def test_a_store_asked_by_the_name_before_is_said(own: ModuleType, query: str, said: str | None) -> None:
    asks = {"operator/workspace_broker/new_limit.py": f"def spent(conn):\n    return conn.execute({query!r})\n"}
    found = own.asks_before(TOOL.parents[2], asks)
    assert [line.split(" for ")[1].split(",")[0] for line in found] == ([said] if said else [])
