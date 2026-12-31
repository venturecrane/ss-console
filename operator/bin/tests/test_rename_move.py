"""scripts/rename/move_document_deliverables.py run again, on a main that went on without it: a file another branch
adds or edits at an old place lands at the new one, says the new names, and still finds what it reads by path."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

TOOL = Path(__file__).resolve().parents[3] / "scripts" / "rename" / "move_document_deliverables.py"
FILES = {
    "operator/workrunner_adapters/new_part.py": (
        "from pathlib import Path\n\nfrom eight.plumbing import ops\nfrom workrunner.core import store\n"
        "from workrunner_adapters import handed\n\nHERE = Path(__file__).resolve().parent\n"
        'PACKS = Path(__file__).resolve().parents[1] / "packs"\nBESIDE = HERE / "part.md"\n'
        'AT = Path.home() / "workrunner" / "row"\nSAID = Path.home() / "state" / "monitor" / "eight"\n'
        'CMD = "runners/jobs/.venv/bin/python -m workrunner_adapters.new_part"\n'
    ),
    "operator/workrunner_adapters/part.md": "Run `python -m eight.tool`. Eight of the row's own files.\n",
    "operator/bin/reads.py": 'HOME = "~/workrunner/<row>"\nAT = "operator/eight/pages/worker.md"\n',
    "operator/packs/one.py": "",
}


@pytest.fixture
def tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("move_tool", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    for name, text in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    return module


def _git(at: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=at, check=True)  # noqa: S603 - git, with arguments these tests fix


def test_a_file_that_arrives_at_an_old_place_is_moved_and_says_the_new_names(tool: ModuleType, tmp_path: Path) -> None:
    assert tool.problems()
    moved, changed = tool.run(True, False)
    assert len(moved) == 2 and changed
    _git(tmp_path, "add", "-A")
    support = tmp_path / "operator" / "document_deliverables" / "support"
    said = (support / "new_part.py").read_text()
    for line in (
        "from document_deliverables.plumbing import ops",
        "from document_deliverables.runs.core import store",
        "from document_deliverables.support import handed",
        'PACKS = Path(__file__).resolve().parents[2] / "packs"',
        'BESIDE = HERE / "part.md"',
        'AT = Path.home() / "workrunner" / "row"',  # a stored place, which moves in slice E
        'SAID = Path.home() / "state" / "monitor" / "eight"',
        'CMD = "runners/tasks/.venv/bin/python -m document_deliverables.support.new_part"',
    ):
        assert line in said.splitlines()
    assert (support / "part.md").read_text() == (
        "Run `python -m document_deliverables.tool`. Eight of the row's own files.\n"
    )
    assert (tmp_path / "operator/bin/reads.py").read_text() == (
        'HOME = "~/workrunner/<row>"\nAT = "operator/document_deliverables/pages/worker.md"\n'
    )
    assert tool.problems() == [] and tool.run(True, False) == ([], [])


def test_the_check_says_a_climb_that_leads_nowhere_by_way_of_a_name_too(tool: ModuleType, tmp_path: Path) -> None:
    """FALSIFIER: read only `Path(__file__)...` written whole. Two tests and a generator were missed so on 2026-12-30."""
    tool.run(True, False)
    late = tmp_path / "operator/document_deliverables/support/late.py"
    late.write_text(
        'from pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nPACKS = HERE.parent / "packs"\n'
    )
    _git(tmp_path, "add", "-A")
    assert [p.split(" ")[0] for p in tool.problems()] == ["operator/document_deliverables/support/late.py:4:"]


def _later(tool: ModuleType, tmp_path: Path) -> None:
    """The move is made and committed, and work goes on after it."""
    tool.run(True, False)
    (tmp_path / "operator/document_deliverables/__init__.py").write_text("")
    _commit(tmp_path)


def _commit(at: Path) -> None:
    _git(at, "add", "-A")
    _git(at, "-c", "user.name=x", "-c", "user.email=x@example.invalid", "commit", "-qm", "x")


@pytest.mark.parametrize(
    "line",
    [
        "REPO = Path(__file__).resolve().parents[3]",
        "def repo(at: Path = Path(__file__).resolve().parents[2]) -> Path: return at",
        "CHECKED_IN = str(Path(__file__).resolve().parents[2])",
        "OPS = Path(__file__).resolve().parent.parent.parent",
        "HERE = Path(__file__).resolve().parent; TOP = str(HERE.parent.parent)",
        "PACKS = Path(handed.__file__).resolve().parents[2]",
    ],
)
def test_the_check_lists_a_climb_written_since_the_move_that_nothing_proves(
    tool: ModuleType, tmp_path: Path, line: str
) -> None:
    """No folder is said after it, so a wrong depth would pass unseen. FALSIFIER: list only a path that is not there."""
    support = tmp_path / "operator/document_deliverables/support"
    support.mkdir(parents=True)
    (support / "stood.py").write_text(f"from pathlib import Path\n{line}\n")
    _later(tool, tmp_path)
    assert tool.problems() == []  # the move's own were read when it was made
    (support / "stood.py").write_text(f"from pathlib import Path\n\n{line}\nSINCE = 1\n")
    (support / "late.py").write_text(f"from pathlib import Path\n{line}\n")
    _commit(tmp_path)
    (said,) = tool.problems()
    assert said.startswith("operator/document_deliverables/support/late.py:2: ") and "count it again" in said


def test_a_new_climb_that_a_folder_proves_or_that_stays_inside_is_not_listed(tool: ModuleType, tmp_path: Path) -> None:
    _later(tool, tmp_path)
    (tmp_path / "operator/document_deliverables/support/tests").mkdir()
    (tmp_path / "operator/document_deliverables/support/tests/late.py").write_text(
        "from pathlib import Path\n\nOPERATOR = Path(__file__).resolve().parents[3]\nPACKS = OPERATOR / 'packs'\n"
        "BESIDE = str(Path(__file__).resolve().parents[1])\n"
    )
    _commit(tmp_path)
    assert tool.problems() == []


def test_a_new_file_beside_the_images_own_is_listed_and_the_images_own_is_not(tool: ModuleType, tmp_path: Path) -> None:
    _later(tool, tmp_path)
    for name in (*tool.KEPT_PATHS, tool.FINISHER + "helper.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x\n")
    _commit(tmp_path)
    assert [p.split(":")[0] for p in tool.problems()] == [tool.FINISHER + "helper.md"]


@pytest.mark.parametrize(
    "name", ["operator/document_deliverables/support/new_part.py", "operator/bin/reads.py", "docs/a.md"]
)
def test_a_file_with_conflict_marks_is_named_by_the_check(tool: ModuleType, tmp_path: Path, name: str) -> None:
    """FALSIFIER: parse it as it is. The check then ends in a traceback that names no file."""
    _later(tool, tmp_path)
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text("A = 1\n<<<<<<< HEAD\nB = 1\n=======\nB = 2\n>>>>>>> main\n")
    _git(tmp_path, "add", "-A")
    assert tool.problems() == [f"{name}:2: conflict marks remain"]


def test_a_file_that_python_cannot_read_is_named_by_the_check(tool: ModuleType, tmp_path: Path) -> None:
    _later(tool, tmp_path)
    (tmp_path / "operator/document_deliverables/support/late.py").write_text("def (:\n")
    _git(tmp_path, "add", "-A")
    (said,) = tool.problems()
    assert said.startswith("operator/document_deliverables/support/late.py:1: not read as Python")


def test_a_file_that_says_both_names_is_left_and_the_check_says_so(
    tool: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: rewrite it. A test that both spellings are denied then reads the new one twice, and still passes."""
    both = 'DENIED = ("eight/save.py", "document_deliverables/save.py")\n'
    at = tmp_path / "operator/bin/walls.py"
    at.write_text(both)
    _git(tmp_path, "add", "-A")
    tool.run(True, False)
    _git(tmp_path, "add", "-A")
    assert at.read_text() == both and "it says both names" in capsys.readouterr().out
    assert [p.split(":")[0] for p in tool.problems()] == ["operator/bin/walls.py"]
