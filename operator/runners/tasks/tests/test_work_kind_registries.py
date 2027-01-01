"""Every daemon kind of work is registered in every runner-side table that names kinds of work.

A kind of work added to ``tasks.work_kinds.WORK_KINDS`` (every kind of work is there, the
chronology and the demand kind of work among them) must also appear in each registry the
runner keys by kind name, or the kind of work runs while one of its edges silently
falls through: its reply is watched under no kind, its proof key is
``unknown-lane``, ``lane-proof`` cannot find its queue, ``rewake`` refuses it,
an authored memory cap never reaches its cgroup, or its holds are classified
by an accident of the default branch.

Data-driven on purpose: the kind names come from each module's own ``WORK_KIND``
class attribute, so a new kind of work is covered the moment ``work_kind_modules.py`` names it.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from types import ModuleType

import pytest

from tasks import work_kinds, work_kind_memory, work_kind_proof, work_kind_proof_cli, work_kind_modules, rewake
from tasks.medchron import work_kind as medchron_work_kind
from tasks.proof import holds, watch


def _work_kind_name(mod: ModuleType) -> str:
    """The ``WORK_KIND`` of the kind class this module defines (not one it imports)."""
    names = {
        cls.__dict__["WORK_KIND"]
        for _n, cls in inspect.getmembers(mod, inspect.isclass)
        if cls.__module__ == mod.__name__ and "WORK_KIND" in cls.__dict__
    }
    assert len(names) == 1, f"{mod.__name__} must define exactly one lane class with a WORK_KIND (found {names})"
    return names.pop()


def _short(mod: ModuleType) -> str:
    return mod.__name__.rsplit(".", 1)[-1]


#: ``lanes._module`` is the daemon's own fixed name -> module table.
MODULES = [work_kind_modules._module(name) for name in work_kind_modules.WORK_KINDS]
#: Kinds of work that take tasks from a queue (a module with ``QUEUE_ENV``, plus the
#: chronology kind's own queue). A watch-only kind of work (the SMD note) has none.
QUEUED = [m for m in MODULES if m is medchron_work_kind or hasattr(m, "QUEUE_ENV")]
#: Kinds of work whose child joins the shared demand cgroup.
DEMAND_CGROUP = [m for m in MODULES if m is not medchron_work_kind and hasattr(m, "MEMORY_ENV")]


def test_every_work_kind_module_names_its_work_kind() -> None:
    names = [_work_kind_name(m) for m in MODULES]
    assert len(names) == len(set(names)), f"two lane modules share a WORK_KIND: {names}"
    assert "medchron" in names and "demand" in names


@pytest.mark.parametrize("mod", MODULES, ids=_short)
def test_every_work_kind_has_a_reply_kind(mod: ModuleType) -> None:
    work_kind = _work_kind_name(mod)
    assert work_kind in watch.REPLY_KIND, f"proof.watch.REPLY_KIND has no entry for lane {work_kind!r}"
    assert re.fullmatch(r"[a-z_]+_task", watch.REPLY_KIND[work_kind])


@pytest.mark.parametrize("mod", QUEUED, ids=_short)
def test_every_queued_work_kind_has_a_proof_skill_and_key(mod: ModuleType) -> None:
    work_kind = _work_kind_name(mod)
    assert work_kind in work_kind_proof.SKILLS, f"work_kind_proof.SKILLS has no skill for lane {work_kind!r}"
    key = work_kind_proof.work_kind_key(work_kind, {})
    assert key.split(".", 1)[0] == work_kind_proof.SKILLS[work_kind]
    assert work_kind_proof.KEY_RE.match(key), key


@pytest.mark.parametrize("mod", QUEUED, ids=_short)
def test_every_queued_work_kind_has_its_queue_and_tasks_dirs(mod: ModuleType) -> None:
    work_kind = _work_kind_name(mod)
    assert work_kind in work_kind_proof_cli.QUEUES, f"work_kind_proof_cli.QUEUES has no queue for lane {work_kind!r}"
    assert work_kind in work_kind_proof_cli.TASKS, f"work_kind_proof_cli.TASKS has no jobs dir for lane {work_kind!r}"
    assert work_kind in rewake.TASKS, f"rewake.TASKS has no jobs dir for lane {work_kind!r}"
    if mod is not medchron_work_kind:
        # The seat entrypoints export the kind's queue under the run dir by the
        # same names the CLI looks in (``<kind>-queue``, ``<kind>-jobs``).
        assert work_kind_proof_cli.QUEUES[work_kind] == f"{work_kind}-queue"
        assert work_kind_proof_cli.TASKS[work_kind] == f"{work_kind}-tasks"


def test_queue_and_tasks_dirs_are_distinct() -> None:
    assert len(set(work_kind_proof_cli.QUEUES.values())) == len(work_kind_proof_cli.QUEUES)
    assert len(set(work_kind_proof_cli.TASKS.values())) == len(work_kind_proof_cli.TASKS)


@pytest.mark.parametrize("mod", DEMAND_CGROUP, ids=_short)
def test_every_demand_cgroup_work_kind_reads_the_authored_demand_cap(mod: ModuleType) -> None:
    # Every kind of work other than the chronology runs its child in the shared demand
    # cgroup; an authored ``demand`` cap must reach each one's own env.
    assert mod.MEMORY_ENV in work_kind_memory.WORK_KIND_ENVS["demand"], (
        f"{mod.__name__}.MEMORY_ENV ({mod.MEMORY_ENV}) is missing from work_kind_memory.WORK_KIND_ENVS['demand']"
    )


def test_the_chronology_cap_is_its_own() -> None:
    assert work_kind_memory.WORK_KIND_ENVS["medchron"] == (medchron_work_kind.MEMORY_MAX_ENV,)


@pytest.mark.parametrize("mod", MODULES, ids=_short)
def test_every_work_kind_is_classified_by_holds_or_named_as_using_the_default(mod: ModuleType) -> None:
    work_kind = _work_kind_name(mod)
    # A kind of work with its own table pages an unknown reason (an unrecognised hold
    # never goes unseen); a kind of work on the default branch never pages from here
    # and must be named where holds.py says so, so the choice is deliberate.
    cls, page = holds.classify(work_kind, "zz_never_a_code: registry probe")
    assert cls in holds.CLASSES
    if page is not None:
        return
    src = Path(holds.__file__).read_text(encoding="utf-8")
    default = re.search(r"# ([A-Za-z ,]+) holds are not classified here yet", src)
    assert default, "holds.classify no longer names the lanes that use its default branch"
    named = {w.lower() for w in re.findall(r"[A-Za-z]+", default.group(1))} - {"and"}
    assert work_kind in named, f"lane {work_kind!r} has no hold table and is not named as using the default in holds.py"


_OPERATOR = Path(__file__).resolve().parents[3]


def _frozenset_literal(path: Path, name: str) -> set[str]:
    """The string members of ``NAME = frozenset({...})`` in another package's
    source (read as text: the broker and the overlay are not importable here)."""
    src = path.read_text(encoding="utf-8")
    m = re.search(rf"^{name} = frozenset\(\s*\{{([^}}]*)\}}\s*\)", src, re.MULTILINE)
    assert m, f"{path.name} no longer defines {name} as a frozenset literal"
    return set(re.findall(r'"([a-z_]+)"', m.group(1)))


def _heartbeat(mod: ModuleType) -> str:
    work_kind = _work_kind_name(mod)
    cls = next(c for _n, c in inspect.getmembers(mod, inspect.isclass) if c.__dict__.get("WORK_KIND") == work_kind)
    return str(cls.HEARTBEAT)


@pytest.mark.parametrize("mod", MODULES, ids=_short)
def test_every_work_kind_heartbeat_is_read_by_the_seat_fleet_facts(mod: ModuleType) -> None:
    # The overlay sums every kind's heartbeat into the fleet table's task counts;
    # a kind of work it does not list runs tasks the console never sees.
    beat = _heartbeat(mod)
    src = (_OPERATOR / "hermes-smd-overlay" / "shared" / "fleet_facts.py").read_text(encoding="utf-8")
    assert f'"{beat}",' in src, (
        f"fleet_facts.WORK_KIND_HEARTBEATS does not read {beat!r} (lane {_work_kind_name(mod)!r})"
    )


@pytest.mark.parametrize("mod", MODULES, ids=_short)
def test_every_work_kind_can_record_a_delivery_proof_under_its_reply_kind(mod: ModuleType) -> None:
    # proof/watch.py alerts under the kind's name and binds under its reply
    # kind; the broker refuses a kind of work or reply kind it does not know.
    work_kind = _work_kind_name(mod)
    # The broker's delivery_proof.WORK_KINDS and the overlay's heartbeat
    # DELIVERY_PROOF_LANES are work_kinds.WORK_KINDS, generated from
    # operator/contracts/work-kinds.yaml into each tree (each tree's
    # test_task_work_kind_lists.py holds its constant to it), so the kind of work must be declared.
    assert work_kind in work_kinds.WORK_KINDS, f"operator/contracts/work-kinds.yaml lacks {work_kind!r}"
    broker = _OPERATOR / "workspace_broker" / "delivery_proof.py"
    assert watch.REPLY_KIND[work_kind] in _frozenset_literal(broker, "REPLY_KINDS")
