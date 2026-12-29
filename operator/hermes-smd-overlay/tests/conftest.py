"""Shared test fixtures for the hermes-smd-overlay test suite.

Provides:
  - A minimal fake ``PluginContext`` that records every ``register_hook`` call,
    so tests can assert which hooks a plugin attaches to.
  - A ``load_plugin`` helper that imports a plugin package by its directory
    name. Plugin directory names contain hyphens (e.g. ``hermes-smd-audit``)
    which are not valid Python identifiers, so we load each plugin's
    ``__init__.py`` directly via ``importlib.util``.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

# The decision corpus's reach check (tests/decisions/reach.py): a test file that
# reaches _relay_draft or _evaluate_tool_call must be in the corpus selection,
# or a full run of this suite fails naming it.
from tests.decisions.reach import (  # noqa: F401 - pytest hooks, collected by name
    pytest_configure,
    pytest_runtest_protocol,
    pytest_sessionfinish,
)


class FakePluginContext:
    """Minimal stand-in for Hermes' ``PluginContext``.

    Records every ``register_hook(name, callback)`` invocation into
    ``self.registered``, a dict mapping hook name to list of callbacks, and
    every ``register_tool(...)`` into ``self.tools`` keyed by tool name.
    Tests inspect both to assert what a plugin's ``register`` entry point
    attached.
    """

    def __init__(self) -> None:
        self.registered: dict[str, list[Callable[..., Any]]] = {}
        self.tools: dict[str, dict[str, Any]] = {}

    def register_hook(self, name: str, callback: Callable[..., Any]) -> None:
        self.registered.setdefault(name, []).append(callback)

    def register_tool(self, *, name: str, **kwargs: Any) -> None:
        self.tools[name] = {"name": name, **kwargs}


@pytest.fixture(autouse=True)
def _sent_lines_dir(monkeypatch, tmp_path_factory) -> None:
    """Every test keeps sent-line labels (``shared.sent_lines``) in its own
    directory, never under a real ``HERMES_HOME``."""
    monkeypatch.setenv("SMD_SENT_LINES_DIR", str(tmp_path_factory.mktemp("sent_lines")))


@pytest.fixture(autouse=True)
def _request_card_files(monkeypatch, tmp_path_factory) -> None:
    """Every test keeps the request index and card state (``shared.request_index``
    / ``shared.request_cards``) in its own directory, never under /opt/data."""
    base = tmp_path_factory.mktemp("request_cards")
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(base / "requests.db"))
    monkeypatch.setenv("SMD_REQUEST_CARDS_DB_PATH", str(base / "smd-gate" / "request_cards.db"))


@pytest.fixture(autouse=True)
def _fresh_turn_provenance() -> None:
    """Every test starts with no inbound origins, no taint, no per-turn prompt marks and
    no job wakes. ``bound_this_turn`` (the participant fence's anchor and the
    reply relay's origin) refuses a session that was handed two emails, and a
    previous test's ``s1`` is not this test's."""
    from shared import firm_captions, inbound, turn_sources

    inbound.SESSION_INBOUND_ORIGIN._reset_for_tests()
    inbound.SESSION_TAINT._tainted.clear()
    inbound.PENDING._by_session.clear()
    turn_sources.TURN_SOURCES._reset_for_tests()
    firm_captions._reset_for_tests()


@pytest.fixture(autouse=True)
def _no_held_unknown_sends() -> None:
    """A send a previous test left with an unknown outcome is not this test's:
    ``shared.unknown_sends`` would refuse the same body here."""
    from shared import unknown_sends

    unknown_sends._reset_for_tests()


@pytest.fixture(autouse=True)
def _hook_workers_inline(monkeypatch) -> None:
    """End-of-turn hook work runs on the caller's thread, so a test that drives a
    hook can assert right after it (``shared.hook_worker.INLINE``). The
    concurrency falsifiers turn it off to exercise the real worker."""
    from shared import hook_worker

    monkeypatch.setattr(hook_worker, "INLINE", True)


@pytest.fixture
def fake_ctx() -> FakePluginContext:
    """Return a fresh ``FakePluginContext`` for each test."""
    return FakePluginContext()


def sent(requests: list[dict[str, Any]], action: str) -> dict[str, Any]:
    """The last request a fake broker recorded with ``action``. A broker socket
    is shared with any background thread an earlier test left running, so the
    last request recorded need not be this test's (CI 2026-12-03: a stray
    request with no envelope landed between a submit and its read)."""
    mine = [r for r in requests if r.get("action") == action]
    assert mine, (
        f"no {action} request reached the broker; saw {[r.get('action') for r in requests]}"
    )
    return mine[-1]


def load_plugin(plugin_name: str) -> ModuleType:
    """Load a plugin module by its directory name (handles hyphens).

    Plugin directories use hyphens (``hermes-smd-audit``) which are not
    valid in dotted Python module paths. We bypass the normal import
    machinery by loading the plugin's ``__init__.py`` directly via
    ``importlib.util.spec_from_file_location``. The resulting module is
    registered under a sanitized name (``plugin_hermes_smd_audit``).

    The sanitized name is also registered in ``sys.modules`` BEFORE the
    loader executes so that relative imports inside ``__init__.py``
    (``from . import emit, schemas, ...``) resolve correctly. Without
    pre-registration, Python's import machinery can't find the parent
    package and the submodule imports raise ``ImportError``.
    """
    import sys

    root = Path(__file__).parent.parent
    init_path = root / "plugins" / plugin_name / "__init__.py"
    sanitized = f"plugin_{plugin_name.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(
        sanitized,
        init_path,
        submodule_search_locations=[str(init_path.parent)],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load plugin spec for {plugin_name!r}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[sanitized] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(sanitized, None)
        raise
    _no_live_sweeper(module)
    return module


class _NoSweeperThread:
    """What a loaded plugin's sweeper start returns in a test: a thread that never ran."""

    def is_alive(self) -> bool:
        return False


def _no_live_sweeper(module: ModuleType) -> None:
    """No timer thread a plugin's ``register`` starts ever runs in a test.

    Both plugins with a ``sweeper`` start one: the reply plugin's held-reply sweeper and the
    establishment plugin's rule-lapse sweeper. A live one runs every 30 seconds for the rest of the
    run with the module state and environment of whatever test is running then. The held-reply one
    claimed a later test's approved review row and sent it through its own stale plugin instance (CI
    2026-12-10, ``test_matter_file_facts``). The rule-lapse one sent
    ``establish_pending`` to whichever test's fake broker was installed, failing that test's "nothing
    reached the broker" check (CI 2026-12-11 on #4512, #4546 and #4552:
    ``test_rule_request_loop.py`` and ``test_establishment_plugin.py``). tests/test_no_stray_sweeper.py
    pins both. A test drives a sweep itself (``_review_once``, ``run_sweep_once``,
    ``_sweep_lapses_once``) or patches the start it wants."""
    sweeper = getattr(module, "sweeper", None)
    if sweeper is not None and hasattr(sweeper, "start_sweeper_thread"):
        sweeper.start_sweeper_thread = lambda **_kw: _NoSweeperThread()


def write_seat_yaml(
    path: Path, *, lanes: Any = (), smokeball: bool = False, skills: Any = ()
) -> Path:
    """A minimal customer.yaml authoring ``lanes`` (by enabling each lane's skill),
    any extra ``skills``, and the Smokeball connector when ``smokeball`` is set
    (ADR 0100: authored is derived from config, so a test authors the same way)."""
    import yaml

    from shared import capabilities

    names = [capabilities.JOB_LANES[work_kind] for work_kind in lanes] + list(skills)
    doc: dict[str, Any] = {
        "customer_id": "test-seat",
        "personas": [{"name": "operator", "skills": [{"name": n} for n in names]}],
        "connectors": {"smokeball": {"backend": "mcp:smokeball"}} if smokeball else {},
    }
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return path


@pytest.fixture
def authors_everything(monkeypatch, tmp_path_factory) -> Path:
    """Point the live config at a seat that authors every job lane and Smokeball:
    the shape every seat had before ADR 0100 gated tools on what it authors."""
    from shared import capabilities

    path = write_seat_yaml(
        tmp_path_factory.mktemp("seat") / "customer.yaml",
        lanes=list(capabilities.JOB_LANES),
        smokeball=True,
    )
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    return path


@pytest.fixture
def voice_certified(monkeypatch):
    """The voice gate treats this test's autonomous outside send as certified.

    Since the sample-transform fallback was replaced by a fail-closed one (ss ADR
    0083 decision 6), an autonomous outside send of a class that declares no voice
    spec is always a draft. A test of ANOTHER gate on that path (the content
    floor, the matter gate, send-as, the recipient class) states that the voice
    gate is not what it is testing by using this fixture; the voice gate's own
    behaviour is tested in test_voice_live_gate.py and test_voice_gate_spec_regime.py."""
    plugin = load_plugin("hermes-smd-trust")
    monkeypatch.setattr(plugin.enforce.voice_gate, "check_voice_gate", lambda **_kw: None)


class StubReader:
    """``shared.reply_reader.read`` with its answers given by the test: ``says`` maps an asked line's id to
    its answer (none given is ``not_an_answer``), and None is a reply that could not be read. ``asked`` and
    ``bodies`` keep what each call was given."""

    def __init__(self) -> None:
        self.says: dict[Any, str] | None = {}
        self.asked: list[list[dict[str, Any]]] = []
        self.bodies: list[str] = []

    def read(self, asked, body, *, message_id=""):
        from shared import reply_reader

        self.asked.append(asked)
        self.bodies.append(body)
        rows = reply_reader._rows(body)
        spans = reply_reader._lay_out(asked, rows).spans
        if not spans or not asked:
            return reply_reader._reading(rows, spans)
        if self.says is None:
            return reply_reader._reading(rows, spans, unread=True)
        said = {str(line): answer for line, answer in self.says.items()}
        found = {}
        for item in asked:
            answer = said.get(item["id"], reply_reader.NOT_AN_ANSWER)
            assert answer in item["allowed"]
            found[item["id"]] = (answer, tuple(range(1, len(spans) + 1)))
        return reply_reader._reading(rows, spans, answers=found)


@pytest.fixture
def reader(monkeypatch) -> StubReader:
    from shared import reply_reader

    stub = StubReader()
    monkeypatch.setattr(reply_reader, "read", stub.read)
    return stub
