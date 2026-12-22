"""Whether this python can run a job of a lane: every module the lane imports importable, and our own packages
read from this checkout, never a copy installed beside it.

    python -m workrunner_adapters.lane_python --check-kind <kind>     exit 0 yes, 1 no (one line why)
    python -m workrunner_adapters.lane_python --check-all             every lane's modules (ops-jobs-venv)
    python -m workrunner_adapters.lane_python --copies                copies of ours to remove (ops-jobs-venv)
    python -m workrunner_adapters.lane_python --pin-collisions        a pin owning one of our names (CI)

bin/ops-workrunner-run asks before it starts a job's driver, with the claim's kind. A job runs in the
workspace's jobs venv (operator/runners/jobs/.venv, made and kept current by ops-machine/bin/ops-jobs-venv),
and a step runs in a child that sees only that python's own site-packages (workrunner/core/executor.py
CHILD_ENV), so whatever the lane imports must be installed there. Each module is imported, not only found,
so an older install that lacks a module fails here, before anything is taken.

OUR OWN PACKAGES (``jobs``, ``smokeball_connector``, ``records_contract``) must resolve inside this checkout:
an install that COPIED them (not editable) goes stale at the next pull while the checkout moves on, and a job
then runs one version of the pack against another of the contract. Such a copy is reported as stale like a
missing module, so the run refreshes the venv (editable) once before it would hold the job.

THE PINS. ops-jobs-venv writes the sha256 of the pin file it installed (operator/requirements/jobs.txt)
beside the venv; a venv whose pins are not this checkout's is stale too, so a new pinned dependency is
installed before a job needs it, not discovered at an import inside a step.

THE CHECKOUT'S OWN SOURCE is the folder a project of this checkout builds a package from (``our_sources``,
e.g. operator/workrunner, operator/connectors/smokeball/smokeball_connector), never merely a path under the
checkout: the jobs venv itself lives in the operator tree (runners/jobs/.venv), so "under the checkout" took
every copy installed in it for the checkout's own code, and on the firm's workspace (2026-12-08) hid real
copies of workrunner and workrunner_adapters from every check (``in_checkout``).

tests/test_lane_python.py derives each lane's contract modules from the pack's own imports, so NEEDED is the
one place they are written.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import json
import re
import sys
import sysconfig
import tomllib
from pathlib import Path

#: This checkout's operator tree: where our own packages must be read from.
OPERATOR = Path(__file__).resolve().parents[1]
#: The pin file the venv was installed from (ops-jobs-venv), and where the venv keeps its sha256.
PINS = OPERATOR / "requirements" / "jobs.txt"
PINS_STAMP = ".jobs-pins.sha256"
#: Our own packages: never a copy installed beside the checkout.
OURS = ("jobs", "smokeball_connector", "records_contract")
#: The runner itself, as a step's child imports it (PYTHONPATH the operator tree): read from the checkout.
FRAME = ("workrunner", "workrunner_adapters")
#: Where this checkout's distributables declare their packages: the operator project and each runner and
#: connector beside it. A package any of them builds is ours, and no copy of it belongs in a venv.
PROJECTS = ("pyproject.toml", "runners/*/pyproject.toml", "connectors/*/pyproject.toml")
COMMON = ("jobs", "smokeball_connector")
NEEDED: dict[str, tuple[str, ...]] = {
    # The document kinds: a revision's new exhibit is checked against the request's words by the contract's
    # own rule (packs/law_ca/documents/revise/pairing.py); every made Word file is checked and scrubbed for
    # marks of ours before it is filed (documents/code_checks.py, job.py: records_contract.file_marks). The demand
    # is one of them: it drafts on the shared document job, its lay-out is the jobs runner's own code
    # (jobs/demand/workspace_layout.py), and it walls a transcribed page by the contract's rule
    # (packs/law_ca/demand/steps.py).
    # The request planner (packs/law_ca/kinds/work_order) runs ahead of a document kind, in its lane: the
    # contract's matter reader and the work order's checks.
    # A discovery set's form interrogatories are filled and gated on the firm's own fillable copy of the
    # court's form, read and rendered with pymupdf, its boxes read off the page images with numpy
    # (jobs/drafting/forms/propound.py). A matter page is read from its text layer or its picture by the contract's one
    # rule (packs/law_ca/documents/prepared.py, records_contract.page_reading).
    "drafting": (
        *COMMON,
        "docx",
        "pymupdf",
        "numpy",
        "records_contract",
        "records_contract.file_marks",
        "records_contract.file_names",
        "records_contract.relate",
        "records_contract.matters",
        "records_contract.order",
        "records_contract.order_rules",
        "records_contract.page_reading",
        "records_contract.set_names",
        "records_contract.wall",
    ),
    # The chronology's exhibits are named and numbered by the contract's one copy of the firm's standard,
    # shared with the old route (packs/law_ca/chronology/exhibits.py); each records page is read from its text
    # layer or its picture by the contract's one rule (chron_records.py, records_contract.page_reading).
    "chron": (
        *COMMON,
        "docx",
        "olefile",
        "extract_msg",
        "records_contract",
        "records_contract.exhibits",
        "records_contract.page_reading",
        "records_contract.providers",
    ),
    # The negotiation watch: its kind is stdlib only; its sitting splits messages and decides with the
    # jobs runner's own code (negotiation_sitting.py).
    "negotiation": COMMON,
    # Documents from one matter's file: the kind is the records contract's rules and nothing else
    # (packs/law_ca/matter_documents/job.py); its sitting fetches the files the runs open through the seat's
    # own pull, the jobs runner's code (records_sitting.py, seat_calls ``pull_files``).
    "records": (
        *COMMON,
        "records_contract",
        "records_contract.internal",
        "records_contract.matters",
        "records_contract.picks",
        "records_contract.relate",
    ),
    # The litigation status list and its reports: the jobs runner's own litigation job, run unchanged in a child
    # (litigation_sitting.py): its workbook, its PDF reads and its model doorway.
    "litigation_list": (*COMMON, "openpyxl", "pymupdf", "yaml", "anthropic", "httpx"),
    # The hand-over's general kind (packs/general): the firm's pack's revision engine (docx-free, but the
    # jobs runner's matter pulls), the one shared check before filing.
    "handover": (*COMMON, "records_contract", "records_contract.filing_check"),
}
#: The work runner's kinds that are not a document class (seat_job KIND_OF): their lanes.
LANE_OF_KIND = {
    "medical_chronology": "chron",
    "revise_medical_chronology": "chron",
    "negotiation_offers": "negotiation",
    "matter_documents": "records",
    "litigation_status": "litigation_list",
    "as_asked": "handover",
    "work_order": "drafting",
}


def lane_of_kind(kind: str) -> str:
    """The lane a switched-on kind runs in (a document class and its revision are the drafting lane's)."""
    return LANE_OF_KIND.get(kind, "drafting")


def _norm(name: str) -> str:
    """A distribution's name as packaging compares names (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _at(data: object, *keys: str) -> object:
    """``data[k1][k2]...``, or None where a level is missing or not a table."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _projects() -> list[tuple[Path, object, list[str]]]:
    """Each project file of this checkout that parses: its folder, its ``[project] name`` as written, and the
    package entries its wheel lists whose last part is a plain identifier (never "", ".", ".." or a path that
    names no folder). A project file that cannot be read or parsed, or says something else there, adds
    nothing."""
    out: list[tuple[Path, object, list[str]]] = []
    for pattern in PROJECTS:
        for project in OPERATOR.glob(pattern):
            try:
                data = tomllib.loads(project.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):  # ValueError covers bad TOML and bad UTF-8
                continue
            listed = _at(data, "tool", "hatch", "build", "targets", "wheel", "packages")
            entries = [e for e in (listed if isinstance(listed, list) else []) if isinstance(e, str)]
            out.append(
                (project.parent, _at(data, "project", "name"), [e for e in entries if Path(e).name.isidentifier()])
            )
    return out


def our_projects() -> tuple[set[str], set[str]]:
    """What this checkout's projects build: their packages (``[tool.hatch.build.targets.wheel] packages``, each a
    plain importable name) and their distribution names (``[project] name``, normalised)."""
    packages: set[str] = set()
    names: set[str] = set()
    for _, name, entries in _projects():
        if isinstance(name, str) and name:
            names.add(_norm(name))
        packages.update(Path(entry).name for entry in entries)
    return packages, names


def our_sources() -> set[Path]:
    """The folders this checkout's projects build their packages from (each project's folder joined with a
    package entry, resolved): the only places the checkout's own source of a package is."""
    return {(folder / entry).resolve() for folder, _, entries in _projects() for entry in entries}


def our_packages() -> set[str]:
    """Every package this checkout's projects build."""
    return our_projects()[0]


def _sites() -> list[Path]:
    paths = sysconfig.get_paths()
    return list(dict.fromkeys(Path(paths[k]) for k in ("purelib", "platlib")))


#: Where the checkout's own source is (``our_sources``) and where this python installs (its site-packages),
#: both resolved: read once, before any module is imported, and handed to ``in_checkout``.
Places = tuple[set[Path], set[Path]]


def places() -> Places:
    return our_sources(), {site.resolve() for site in _sites()}


def in_checkout(path: Path, where: Places | None = None) -> bool:
    """Whether ``path`` (resolved, so a link counts as what it points at) is this checkout's own source: one of
    ``our_sources`` or under one, and under none of this python's site-packages. Being under the checkout is not
    enough: the jobs venv lives inside it (runners/jobs/.venv), and what is installed there is a copy."""
    sources, sites = places() if where is None else where
    resolved = path.resolve()
    if any(site == resolved or site in resolved.parents for site in sites):
        return False
    return any(src == resolved or src in resolved.parents for src in sources)


def installed_copies() -> list[tuple[str, Path]]:
    """Copies of our packages installed in this python's own site-packages (a plain ``pip install`` of the
    operator project or a wheel), each (package, path): read or not, they are not this checkout. Only a direct
    child of site-packages is ever listed: each name comes from ``our_projects``, which keeps only a plain
    identifier (never "", ".", ".." or a path), and the path is built as ``site / name``. Whether a
    distribution owns it does not matter. A link into the checkout's source is not a copy (``in_checkout``);
    a folder in a venv that itself lives in the checkout is. An editable install puts no package folder there,
    so it never shows here."""
    ours = our_packages()
    where = places()
    found: list[tuple[str, Path]] = []
    for site in _sites():
        for name in sorted(ours):
            for path in (site / name, site / f"{name}.py"):
                if not (path.exists() or path.is_symlink()):
                    continue
                if not in_checkout(path, where):
                    found.append((name, path))
    return found


def _editable(dist: importlib.metadata.Distribution) -> bool:
    try:
        info = json.loads(dist.read_text("direct_url.json") or "{}")
        return bool(info.get("dir_info", {}).get("editable"))
    except (ValueError, TypeError, AttributeError):
        return False  # unreadable: not shown to be editable, so its files are looked at


def _installed() -> list[tuple[str, importlib.metadata.Distribution]]:
    """Each distribution installed in this python's own site-packages that has a name, with that name."""
    out = []
    for dist in importlib.metadata.distributions(path=[str(s) for s in _sites()]):
        meta = dist.metadata
        # Asked with `in` first: from Python 3.15 a missing field raises KeyError, and a nameless one is passed
        # over (PackageMetadata declares no .get before 3.12, the version the type check reads).
        name = meta["Name"] if meta is not None and "Name" in meta else None
        if isinstance(name, str) and name:
            out.append((name, dist))
    return out


def _tops(dist: importlib.metadata.Distribution) -> set[str] | None:
    """The top-level entries a distribution's record lists (``packs``, ``six.py``), or None when its record
    cannot be read (importlib.metadata raises TypeError on a malformed RECORD row): such a distribution may own
    anything, so it is never passed over."""
    try:
        files = dist.files or []
    except TypeError:
        return None
    return {Path(str(f)).parts[0] for f in files if Path(str(f)).parts}


def _owning() -> list[tuple[str, Path, tuple[str, importlib.metadata.Distribution] | None]]:
    """Each copy (package, path) with the installed distribution, not editable, whose files hold it (its name
    and itself), or None. A distribution whose record cannot be read is taken to own every copy, so the copy
    lists as that distribution's (a conflict unless it is one of ours) rather than as a loose folder to
    delete."""
    copies = installed_copies()
    if not copies:
        return []  # nothing to own: the installed distributions are not read
    owner: dict[Path, tuple[str, importlib.metadata.Distribution]] = {}
    for name, dist in _installed():
        if _editable(dist):
            continue
        tops = _tops(dist)
        for _, path in copies:
            if tops is None or path.name in tops:
                owner.setdefault(path, (name, dist))
    return [(pkg, path, owner.get(path)) for pkg, path in copies]


def _owners() -> list[tuple[str, Path, str | None]]:
    """Each copy (package, path) with the name of the distribution that holds it, or None."""
    return [(pkg, path, held[0] if held else None) for pkg, path, held in _owning()]


def _reaches_out(dist: importlib.metadata.Distribution) -> bool:
    """Whether uninstalling ``dist`` could delete anything but this venv's own install: a file its record lists
    resolves into the checkout's source or outside this python's prefix (a folder of it replaced by a link, at
    any depth: an uninstall deletes each listed file through the link). A record that cannot be read could list
    anything, so it reaches out too."""
    try:
        files = dist.files or []
    except TypeError:
        return True
    prefix = Path(sys.prefix).resolve()
    where = places()
    for listed in files:
        real = Path(str(dist.locate_file(listed))).resolve()
        if not (real == prefix or prefix in real.parents) or in_checkout(real, where):
            return True
    return False


def pin_collisions() -> list[tuple[str, str]]:
    """Each (package, distribution) where a distribution installed here that is not one of our projects ships a
    top-level folder or module named like one of our packages: in the jobs venv that folder is reported as a
    conflict and the refresh stops, so every job on the workspace would wait. CI runs this on the venv it builds
    from the pins (``--pin-collisions``), so such a pin fails there first. A distribution whose record cannot
    be read is reported with the package ``?``."""
    packages, names = our_projects()
    found: set[tuple[str, str]] = set()
    for name, dist in _installed():
        if _norm(name) in names:
            continue
        tops = _tops(dist)
        if tops is None:
            found.add(("?", name))
            continue
        modules = {top.removesuffix(".py") for top in tops}
        found.update((package, name) for package in packages & modules)
    return sorted(found)


def copy_owners() -> list[str]:
    """For removal (ops-jobs-venv ``--copies``), one line per thing to do: ``dist <name>`` for one of OUR
    distributions (a project of this checkout) that holds a copy, ``path <path>`` for a copy no distribution
    owns, and ``conflict <path> <distribution>`` for a copy another distribution owns: never removed (it may be
    a third party's folder that shares one of our names), so it stays listed and the refresh stops on it. One of
    ours whose files reach outside this venv's install (``_reaches_out``) is a conflict too: its uninstall would
    delete through the link, the checkout's own source among what it reaches."""
    _, names = our_projects()
    out: list[str] = []
    for _, path, held in _owning():
        if held is None:
            out.append(f"path {path}")
        elif _norm(held[0]) not in names:
            out.append(f"conflict {path} {held[0]}")
        elif _reaches_out(held[1]):
            out.append(f"conflict {path} {held[0]} (its files reach outside site-packages)")
        else:
            out.append(f"dist {held[0]}")
    return list(dict.fromkeys(out))


def _copies_missing() -> list[str]:
    out = []
    for name, path, dist in _owners():
        whose = f", owned by the distribution {dist}" if dist else ""
        out.append(f"{name} (a copy installed at {path}{whose}, not this checkout)")
    return out


def _copied(name: str, module: object, where: Places) -> bool:
    """Whether one of our own packages was read from outside this checkout's source (an installed copy)."""
    if name.split(".")[0] not in (*OURS, *FRAME):
        return False
    path = getattr(module, "__file__", None)
    if not isinstance(path, str):
        return False  # a namespace or a stand-in: nothing on disk to compare
    return not in_checkout(Path(path), where)


def pins_current(prefix: Path | None = None) -> bool:
    """Whether this python's venv was installed from this checkout's pin file (the stamp ops-jobs-venv wrote)."""
    stamp = (prefix or Path(sys.prefix)) / PINS_STAMP
    try:
        return stamp.read_text().strip() == hashlib.sha256(PINS.read_bytes()).hexdigest()
    except OSError:
        return False


def missing(lane: str) -> list[str]:
    """The modules a run of ``lane`` needs that this python cannot import, or reads from an installed copy, and
    the pins when the venv was installed from other ones."""
    out = [] if pins_current() else ["requirements/jobs.txt (the venv's pins are not this checkout's)"]
    return out + modules_missing((*FRAME, *NEEDED[lane])) + _copies_missing()


def modules_missing(names: tuple[str, ...]) -> list[str]:
    """Of ``names``, those this python cannot import, or reads from an installed copy of ours."""
    where = places()  # before any import: an import must not change what the checkout is
    out = []
    for name in names:
        try:
            module = importlib.import_module(name)
        except ImportError:
            out.append(name)
            continue
        if _copied(name, module, where):
            out.append(f"{name} (an installed copy, not this checkout)")
    return out


def every_lane_missing() -> list[str]:
    """What any lane would find missing, the pins aside: ops-jobs-venv reads this (``--check-all``) to decide
    whether the venv already is what it would make, so a module a lane needs, ours or a pinned one, is
    installed by a refresh rather than reported current."""
    lanes = modules_missing(tuple(dict.fromkeys(name for lane in NEEDED.values() for name in lane)))
    return lanes + _copies_missing()


def not_runnable_here(lane: str) -> str | None:
    """None when this python holds everything a run of ``lane`` needs; else the one line that says what is
    missing."""
    gone = missing(lane)
    if not gone:
        return None
    return f"cannot run {lane} in {sys.executable}: {', '.join(gone)}; run it with the jobs venv, refreshed"


def refused_here(lane: str) -> bool:
    """True, with its one line on stderr, when this python cannot run a job of ``lane``."""
    why = not_runnable_here(lane)
    if why:
        print(why, file=sys.stderr)
    return bool(why)


def main(argv: list[str]) -> int:
    """``--check-kind <kind>``: exit 0 when this python can run a job of that kind, else 1 with the one line.
    ``--check-all``: exit 0 when it holds every lane's modules (the pins aside), else 1 with what is missing.
    ``--copies``: what holds a copy of our packages in this python's site-packages, one line each.
    ``--pin-collisions``: exit 1, one line each, when a distribution not ours ships one of our package names."""
    if argv == ["--copies"]:
        print("\n".join(copy_owners()))
        return 0
    if argv == ["--pin-collisions"]:
        clashes = pin_collisions()
        for package, dist in clashes:
            print(f"{package} is shipped by the distribution {dist}, not one of this checkout's projects")
        return 1 if clashes else 0
    if argv == ["--check-all"]:
        gone = every_lane_missing()
        if gone:
            print(f"missing for some lane in {sys.executable}: {', '.join(gone)}", file=sys.stderr)
        return 1 if gone else 0
    if len(argv) != 2 or argv[0] != "--check-kind":
        print(
            "usage: python -m workrunner_adapters.lane_python"
            " --check-kind <kind> | --check-all | --copies | --pin-collisions"
        )
        return 2
    return 1 if refused_here(lane_of_kind(argv[1])) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
