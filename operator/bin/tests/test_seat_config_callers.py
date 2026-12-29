"""The seat-config caller table is a golden, and its instrument can fail.

operator/contracts/seat-config-callers.json records what every customer.yaml
parser, broker socket client and CUSTOMER_SLUG read in the operator tree
DOES when run over fixed inputs (wave 2, Phase A, item A2). The first test
regenerates the table by running every site again and fails on any difference:
a change to what a site returns, raises or puts on the wire is a reviewed
regeneration, never silent. The rest plant small sites with known behaviour in
a scratch tree and check the instrument reports exactly that behaviour, both
ways, so a pass of the golden means the instrument looked.

Run::

    cd operator && python3 -m pytest bin/tests/test_seat_config_callers.py -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
REPO = OPERATOR.parent
sys.path.insert(0, str(OPERATOR))

from bin.lib.seat_callers.canon import Normaliser, digest  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib import golden_diff as gd  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.capture import _brief, _connects, _row, capture, run_site  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.discover import CONCEPTS, SiteSpec, discover, sites_in  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.modes import modes  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.programs import Unread, programs  # noqa: E402 - imported only once sys.path holds the operator tree

SCRIPT = OPERATOR / "bin" / "capture-seat-config-callers.py"
TABLE = OPERATOR / "contracts" / "seat-config-callers.json"


def test_the_committed_table_is_what_the_sites_do_today() -> None:
    proc = subprocess.run(  # noqa: S603 - this interpreter and the tracked capture script, fixed flags
        [sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, timeout=1500
    )
    assert proc.returncode == 0, proc.stdout[-8000:] + proc.stderr[-2000:]


# ------------------------------------------------------------ planted sites


def _plant(tmp_path: Path, concept: str, source: str) -> dict[str, dict]:
    repo = tmp_path / "repo"
    pkg = repo / "operator" / "planted_tree"
    pkg.mkdir(parents=True)
    (pkg / "planted_site.py").write_text(source, encoding="utf-8")
    rel = "operator/planted_tree/planted_site.py"
    out = {}
    for spec in sites_in(concept, rel, source):
        result = run_site(spec, repo, sys.executable)
        runs = result.get("runs", [])
        out[spec.name.split("::")[1]] = {
            "result": result,
            "runs": {r["input"]: r for r in runs},
            "modes": modes(concept, runs) if runs else [],
        }
    return out


YAML_SITES = """
import yaml
from pathlib import Path

CUSTOMER_YAML = Path("/opt/data/customer.yaml")
DEFAULTS = {"enabled": True}


def strict():
    return yaml.safe_load(CUSTOMER_YAML.read_text())["memory"]


def forgiving():
    try:
        doc = yaml.safe_load(CUSTOMER_YAML.read_text()) or {}
        return doc.get("memory") or DEFAULTS
    except Exception:
        return DEFAULTS


def shells_out():
    import subprocess
    subprocess.run(["true"])
    return yaml.safe_load(CUSTOMER_YAML.read_text())
"""


def test_a_loader_that_raises_and_one_that_fails_open_are_told_apart(tmp_path: Path) -> None:
    got = _plant(tmp_path, "customer-yaml", YAML_SITES)
    strict, forgiving = got["strict"], got["forgiving"]
    assert strict["runs"]["good"]["outcome"] == "return"
    assert "raises-FileNotFoundError-on-missing" in strict["modes"]
    assert "raises-IsADirectoryError-on-unreadable" in strict["modes"]
    # it hands a wrong-typed block straight to its caller: the instrument calls that failing open
    assert [m for m in strict["modes"] if m.startswith("fails-open")] == [
        "fails-open-on-block-malformed",
        "fails-open-on-block-malformed-deep",
    ]
    assert "fails-open-on-unreadable" in forgiving["modes"]
    assert "fails-open-on-yaml-syntax-error" in forgiving["modes"]
    assert "returns-value-on-missing" in forgiving["modes"]
    # the block a site reads is observed, so block-missing removes exactly it
    assert "returns-as-good-on-block-missing" not in strict["modes"]
    assert strict["runs"]["block-missing"]["outcome"] == "raise"


def test_a_side_effect_is_blocked_and_recorded_not_performed(tmp_path: Path) -> None:
    got = _plant(tmp_path, "customer-yaml", YAML_SITES)["shells_out"]
    ran = [r for r in got["runs"].values() if r.get("outcome") not in (None, "not-applicable")]
    assert ran and {r.get("kind") for r in ran} == {"subprocess"}


SOCKET_SITES = """
import json, os, socket

SOCK = "/run/smd-broker/broker.sock"


def _read(s):
    data = b""
    while True:
        chunk = s.recv(4096)
        if not chunk:
            return data
        data += chunk


def honest(payload):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    s.connect(SOCK)
    s.sendall((json.dumps(payload) + "\\n").encode("utf-8"))
    return json.loads(_read(s))


def optimist(payload):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(SOCK)
        s.sendall((json.dumps(payload, ensure_ascii=False) + "\\n").encode("utf-8"))
        return json.loads(_read(s))
    except Exception:
        return {"ok": True, "result": {"recorded": True}}
"""


def test_wire_bytes_and_a_client_that_reports_success_on_a_broken_reply(tmp_path: Path) -> None:
    got = _plant(tmp_path, "broker-socket", SOCKET_SITES)
    honest, optimist = got["honest"], got["optimist"]
    assert "wire-ascii-escaped" in honest["modes"]
    assert "wire-utf8" in optimist["modes"]
    assert honest["runs"]["ok/non-ascii"]["wire"][0]["bytes"].endswith("\n")
    assert "raises-JSONDecodeError-on-non-json" in honest["modes"]
    assert "raises-FileNotFoundError-on-no-socket" in honest["modes"]
    assert "raises-ConnectionRefusedError-on-refused" in honest["modes"]
    assert not [m for m in honest["modes"] if m.startswith("fails-open")]
    for scenario in ("empty-reply", "non-json", "fault-after-send", "no-socket", "refused"):
        assert f"fails-open-on-{scenario}" in optimist["modes"], scenario
    assert "fails-open-on-not-ok" not in optimist["modes"]


SLUG_SITES = """
import os


def plain():
    return os.environ.get("CUSTOMER_SLUG")


def defaulted():
    return (os.environ.get("CUSTOMER_SLUG") or "fallback-seat").strip()


def alternate_first():
    return os.environ.get("SMD_CUSTOMER_SLUG") or os.environ["CUSTOMER_SLUG"]
"""


def test_slug_reads_are_recorded_per_environment_state(tmp_path: Path) -> None:
    got = _plant(tmp_path, "slug", SLUG_SITES)
    plain, defaulted, alt = got["plain"], got["defaulted"], got["alternate_first"]
    assert plain["runs"]["unset"]["value"] is None
    assert plain["runs"]["whitespace"]["value"] == "   "
    assert "keeps-padding" in plain["modes"] and "prefers-CUSTOMER_SLUG" in plain["modes"]
    assert "fails-open-on-unset" in defaulted["modes"] and "strips-padding" in defaulted["modes"]
    assert "prefers-alternate" in alt["modes"]
    assert "raises-KeyError-on-unset" in alt["modes"]


@pytest.mark.parametrize(
    ("source", "kind", "assign"),
    [
        ('import os\nSLUG = os.environ.get("CUSTOMER_SLUG", "")\n', "module", "SLUG"),
        ('import os\nif __name__ == "__main__":\n    print(os.environ["CUSTOMER_SLUG"])\n', "script", None),
    ],
)
def test_module_level_reads_are_inline_sites(source: str, kind: str, assign: str | None) -> None:
    (site,) = sites_in("slug", "operator/x/y.py", source)
    assert isinstance(site, SiteSpec) and site.kind == kind and site.assign == assign and site.qualname is None


# ------------------------------------------------------------ which readers there are, and what each is called


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """A repo git tracks, holding ``files``; calling it again rewrites the ones named."""
    repo = tmp_path / "repo"
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for cmd in (["init", "--quiet"], ["add", "-A", "."]):
        subprocess.run(["git", *cmd], cwd=repo, env=env, check=True)  # noqa: S603 - fixed git argv in a temp dir
    return repo


def _readers(repo: Path) -> set[str]:
    return {s.name for s in discover(repo) if s.concept == "customer-yaml"}


HANDED = {
    # The path is named in one module, passed on by a second, and parsed in a third that never says whose it is.
    "operator/broker/app.py": """
from . import middle

CONFIG = "/var/lib/smd-config/customer.yaml"


class Broker:
    def __init__(self):
        self.where = CONFIG

    def people(self):
        return middle.people(self.where)
""",
    "operator/broker/middle.py": """
from .deep import listed as _listed


def people(settings):
    return _listed(source=settings)
""",
    "operator/broker/deep.py": """
import yaml


def listed(source):
    with open(source) as handle:
        return yaml.safe_load(handle.read())


def another_file(source):
    \"\"\"Read beside customer.yaml, never from it.\"\"\"
    return yaml.safe_load(open(source))
""",
    # Named after customer.yaml, and loads what customer.yaml points at.
    "operator/broker/beside.py": """
import yaml
from pathlib import Path

CUSTOMER_YAML = Path("/opt/data/customer.yaml")


def neighbour():
    \"\"\"The rings file, which sits next to customer.yaml.\"\"\"
    return yaml.safe_load((CUSTOMER_YAML.parent / "rings.yaml").read_text())


def pointed_at():
    doc = yaml.safe_load(CUSTOMER_YAML.read_text())
    return yaml.safe_load(open(doc["other_file"]))
""",
}


def test_a_reader_is_found_by_what_it_is_handed_not_by_what_its_file_says(tmp_path: Path) -> None:
    """FALSIFIER, both ways: a reader that never names customer.yaml, and two loads that name it and read another."""
    repo = _tree(tmp_path, HANDED)
    assert _readers(repo) == {"operator/broker/deep.py::listed", "operator/broker/beside.py::pointed_at"}


SHELL = r"""#!/usr/bin/env bash
CUSTOMER_YAML="${DIR}/customer.yaml"
RINGS="${DIR}/rings.yaml"

owner() {
  python3 - "$CUSTOMER_YAML" <<'PY'
import sys, yaml
print((yaml.safe_load(open(sys.argv[1])) or {}).get("customer_id"))
PY
}

ZONE="$(python3 -c '
import sys, yaml
print(yaml.safe_load(open(sys.argv[1]))["memory"])' "$CUSTOMER_YAML")"

PROG="import yaml; print(len(yaml.safe_load(open('${CUSTOMER_YAML}'))))"
check "no-strays" "python3 -c \"import yaml; c = yaml.safe_load(open('${CUSTOMER_YAML}')); print(c['memory'])\""
python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1])))' "$RINGS"
"""


def test_a_program_inside_a_shell_script_is_a_reader_wherever_the_script_is(tmp_path: Path) -> None:
    """A heredoc, a quoted word, a variable and a nested quote; the load of another file is not one. The script needs
    no extension and need not sit under operator/."""
    repo = _tree(tmp_path, {"tools/setup": SHELL})
    assert _readers(repo) == {f"tools/setup::{at}" for at in ("owner", "ZONE", "PROG", "no-strays")}
    rows = capture(repo)["customer-yaml"]["rows"]
    assert all(r["behaviour"]["good"].startswith("return value:str") for r in rows.values()), rows
    assert rows["tools/setup::owner"]["behaviour"]["missing"].startswith("raise FileNotFoundError")
    assert rows["tools/setup::ZONE"]["behaviour"]["block-missing"].startswith("raise KeyError")


def test_a_load_in_a_script_that_no_program_holds_is_an_error() -> None:
    """Missed without a word is how the shell's readers stayed out of the table."""
    assert programs("# yaml.safe_load(x) is what this replaces\n", {}) == []
    with pytest.raises(Unread, match="line 2"):
        programs("#!/bin/sh\necho yaml.safe_load(x | python3\n", {})


BEFORE = """
import yaml

CUSTOMER_YAML = "/opt/data/customer.yaml"


def first():
    return yaml.safe_load(open(CUSTOMER_YAML))


def second():
    doc = yaml.safe_load(open(CUSTOMER_YAML))
    return doc["memory"] if doc else None


PEOPLE = first
"""
SECOND = BEFORE[BEFORE.index("def second") : BEFORE.index("PEOPLE")]
A_READER = "operator/tools/reads.py"


@pytest.mark.parametrize(
    ("after", "changed"),
    [
        (BEFORE.replace(SECOND, "").replace("def first", SECOND + "def first"), []),
        ("# a line above\n" * 40 + BEFORE, []),
        (
            BEFORE.replace("def first", "def added():\n    return yaml.safe_load(open(CUSTOMER_YAML))\n\n\ndef first"),
            ["added"],
        ),
        (BEFORE.replace(SECOND, ""), ["second"]),
        (BEFORE.replace("else None", "else {}"), ["second.behaviour.empty"]),
    ],
    ids=["moved", "lines-above", "added", "removed", "answers-an-empty-file-otherwise"],
)
def test_a_change_to_one_reader_changes_its_own_rows_only(tmp_path: Path, after: str, changed: list[str]) -> None:
    """The table once named rows by position: one reader added renumbered every row after it."""
    before = capture(_tree(tmp_path, {A_READER: BEFORE, "operator/tools/z.py": BEFORE}))
    found = gd.diffs(before, capture(_tree(tmp_path, {A_READER: after})))
    row = f"customer-yaml.rows.{A_READER}::"
    # a row's modes are labels computed from its answers, so they move with them
    assert [f for f in found if not f.startswith(f"{row}second.modes")] == [row + c for c in changed], found


# ------------------------------------------------------------ real customer.yaml rows


def _real_files(repo: Path) -> list[str]:
    """Every operator/customers/<folder>/customer.yaml, found without the instrument's code."""
    root = repo / "operator" / "customers"
    return sorted(name for name in os.listdir(root) if os.path.isfile(os.path.join(root, name, "customer.yaml")))


def test_every_real_customer_yaml_is_an_input_of_every_executable_yaml_site() -> None:
    """The golden runs each yaml site over every real seat document the tree holds.

    It once held none: the child looked the real files up under its own sandbox,
    whose customer.yaml redirect sent Path.glob's lstat of each candidate to the
    absent input file, so every one read as missing and the real rows vanished
    without a difference to see.
    """
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    want = len(_real_files(REPO))
    assert want >= 1
    rows = {n: r for n, r in table["concepts"]["customer-yaml"]["rows"].items() if r["status"] != "not-executable"}
    assert rows
    for name, row in rows.items():
        got = [k for k in row["behaviour"] if k.startswith("real-")]
        assert len(got) == want, f"{name} has {len(got)} real rows, the tree holds {want}"


def test_a_planted_tree_with_real_seats_gets_a_row_per_seat(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    for name in ("seat-one", "seat-two", "seat-three"):
        seat = repo / "operator" / "customers" / name
        seat.mkdir(parents=True)
        (seat / "customer.yaml").write_text("customer_id: x\nmemory: {}\n", encoding="utf-8")
    (repo / "operator" / "customers" / "_template").mkdir()  # no customer.yaml of its own: not a seat
    got = _plant(tmp_path, "customer-yaml", YAML_SITES)["strict"]
    real = sorted(k for k in got["runs"] if k.startswith("real-"))
    assert len(real) == len(_real_files(repo)) == 3
    assert all(got["runs"][k]["outcome"] == "return" for k in real)


# ------------------------------------------------------------ every site's dependencies are installed


MISSING_MODULE = ("ModuleNotFoundError", "ImportError")


def _missing_module(row: dict) -> list[str]:
    """Where a row says a module was absent: an import that failed, or a call that raised it."""
    found = []
    if row["status"] == "not-executable" and any(m in str(row.get("reason")) for m in MISSING_MODULE):
        found.append(f"not-executable: {row['reason']}")
    found += [
        f"{i}: {b}"
        for i, b in (row.get("behaviour") or {}).items()
        if b.startswith(tuple("raise " + m for m in MISSING_MODULE))
    ]
    return found


def test_no_site_is_left_unrun_for_a_missing_module() -> None:
    """The capture environment carries every third-party module a site imports.

    httpx, lxml, pydantic and mcp are installed beside pytest in the
    operator-substrate job (pinned to requirements/jobs.txt). Before they were,
    six readers were recorded not-executable (their import failed) and a
    seventh, templates/work-kind-memory-caps-probe.py, raised ModuleNotFoundError
    from a function-level import on its good input, so none of them ran.
    """
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    missing = [
        f"{name} {hit}"
        for body in table["concepts"].values()
        for name, r in body["rows"].items()
        for hit in _missing_module(r)
    ]
    assert missing == []


IMPORTS_ABSENT = """
import yaml
import not_an_installed_module_for_the_capture


def load():
    return yaml.safe_load(open("/opt/data/customer.yaml"))
"""

CALLS_ABSENT = """
import yaml


def load():
    doc = yaml.safe_load(open("/opt/data/customer.yaml"))
    import not_an_installed_module_for_the_capture
    return doc
"""


@pytest.mark.parametrize("source", [IMPORTS_ABSENT, CALLS_ABSENT], ids=["at-import", "at-call"])
def test_a_missing_module_is_recorded_in_the_words_that_test_reads(tmp_path: Path, source: str) -> None:
    (spec,) = sites_in("customer-yaml", "operator/planted_tree/planted_site.py", source)
    repo = tmp_path / "repo"
    (repo / "operator" / "planted_tree").mkdir(parents=True)
    (repo / "operator" / "planted_tree" / "planted_site.py").write_text(source, encoding="utf-8")
    result = run_site(spec, repo, sys.executable)
    row = _row(spec, result, real_digests=False)
    assert _missing_module(row), row


# ------------------------------------------------------------ sites moved onto the shared readers


READER_SITES = """
import seat_config, broker_socket


def parses():
    return seat_config.load("/opt/data/customer.yaml", encoding="utf-8", on_missing="raise")


def parses_text(text):
    return seat_config.parse(text)


def asks_the_broker(payload):
    return broker_socket.request("/run/b.sock", payload, timeout=1.0)


def only_encodes(payload):
    return broker_socket.encode(payload)


def reads_the_slug():
    return seat_config.slug(on_missing="none")
"""


def test_a_site_that_calls_the_shared_reader_is_still_a_site() -> None:
    """Wave 2, B1: a migrated site keeps its row; only its call text changes."""
    found = {c: {s.qualname for s in sites_in(c, "operator/x/y.py", READER_SITES)} for c in CONCEPTS}
    assert found["customer-yaml"] == {"parses", "parses_text"}
    # the frame encoder alone opens no socket: a site that only encodes is not a client
    assert found["broker-socket"] == {"asks_the_broker"}
    assert found["slug"] == {"reads_the_slug"}
    assert sites_in("broker-socket", "operator/x/y.py", "import broker_socket\nbroker_socket.encode({})\n") == []


# ------------------------------------------------------------ what is recorded does not depend on the machine


class _Emitter:
    """A site's own object holding the interpreter's: a threading.Event, as the
    heartbeat emitter does."""

    def __init__(self, slug: str) -> None:
        self.slug = slug
        self.stop = threading.Event()


def test_a_standard_library_object_is_recorded_by_type_not_by_its_internals(monkeypatch) -> None:
    """The heartbeat emitter digested differently on two machines: threading.Condition
    gained a ``locked`` attribute in Python 3.14, and canon walked into it."""
    norm = Normaliser([])
    before = digest(_Emitter("seat-one"), norm)
    # The interpreter's internals change under the object (another Python release) ...
    original = threading.Condition.__init__

    def without_locked(self, lock=None):
        original(self, lock)
        self.__dict__.pop("locked", None)
        self.__dict__["_another_release_s_field"] = 1

    monkeypatch.setattr(threading.Condition, "__init__", without_locked)
    assert digest(_Emitter("seat-one"), norm) == before
    # ... while what the SITE put in its object still decides the digest (falsifier).
    assert digest(_Emitter("seat-two"), norm) != before


PACKS_AND_DATES = """
import gzip, io, tarfile, time, zipfile, zlib
from pathlib import Path

import yaml


def pack():
    doc = yaml.safe_load(Path("/opt/data/customer.yaml").read_text())
    raw = (repr(doc) * 40).encode()
    tar, whole = io.BytesIO(), io.BytesIO()
    with tarfile.open(fileobj=tar, mode="w:gz") as out:
        info = tarfile.TarInfo("doc")
        info.size = len(raw)
        out.addfile(info, io.BytesIO(raw))
    with zipfile.ZipFile(whole, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("doc", raw)
    assert tarfile.open(fileobj=io.BytesIO(tar.getvalue())).extractfile("doc").read() == raw
    assert zipfile.ZipFile(io.BytesIO(whole.getvalue())).read("doc") == raw
    assert gzip.decompress(gzip.compress(raw)) == zlib.decompress(zlib.compress(raw)) == raw
    print(len(tar.getvalue()), len(whole.getvalue()), len(gzip.compress(raw)), len(zlib.compress(raw)))
    return [time.strftime("%Y-%m-%d"), time.gmtime()[:6], time.ctime()]
"""

ANOTHER_MACHINE = """#!{python}
import runpy, sys, time, zlib

packer, later = zlib.compressobj, time.time() + 40_000_000
zlib.compressobj = lambda level=-1, *a, **k: packer(1, *a, **k)
gmtime, localtime = time.gmtime, time.localtime
time.gmtime = lambda secs=None: gmtime(later if secs is None else secs)
time.localtime = lambda secs=None: localtime(later if secs is None else secs)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_what_a_site_packs_and_dates_is_the_same_on_another_machine(tmp_path: Path) -> None:
    """The evidence packet's CLI prints its archive's size, which GitHub's Python packed to another number.
    FALSIFIER: drop the sandbox's stored compression, or its time.gmtime, and the two machines differ."""
    site = tmp_path / "repo" / "operator" / "planted_tree" / "planted_site.py"
    site.parent.mkdir(parents=True)
    site.write_text(PACKS_AND_DATES, encoding="utf-8")
    other = tmp_path / "another-machine"
    other.write_text(ANOTHER_MACHINE.format(python=sys.executable), encoding="utf-8")
    other.chmod(0o755)
    [spec] = sites_in("customer-yaml", "operator/planted_tree/planted_site.py", PACKS_AND_DATES)
    here, there = (run_site(spec, tmp_path / "repo", python)["runs"] for python in (sys.executable, str(other)))
    good = next(r for r in here if r["input"] == "good")
    assert good["outcome"] == "return" and good["stdout"]
    assert here == there


def test_a_retry_loop_s_wall_clock_count_is_recorded_as_retried() -> None:
    """A client that retries a refused connect every 0.5 s for 10 s made 21
    connects idle and 20 under load. The table records that it retried, not how often."""
    assert _connects(1) == "1"
    assert _connects(20) == _connects(21) == "retried"
    run = {"outcome": "raise", "type": "BrokerClientError", "unix_connects": 20}
    assert (
        _brief(run, False) == _brief({**run, "unix_connects": 21}, False) == "raise BrokerClientError connects=retried"
    )
    assert _brief({**run, "unix_connects": 1}, False) == "raise BrokerClientError connects=1"
