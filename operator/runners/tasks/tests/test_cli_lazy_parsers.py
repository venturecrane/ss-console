"""Three subcommands' parsers are built only when they run (``tasks/__main__.py``).

``firmbase``, ``library-setup`` and ``library-stock`` import the drafting kind's
modules to build their arguments. Built eagerly, every child (a chronology's
included) imported them, and almost any drafting change moved the chronology's
kind fingerprint, so a release could never pause a running chronology. Each is
now a stand-in carrying its name and help; its handler puts the real parser in
its place and parses again. What a person sees must not change: the top-level
help, each subcommand's help, usage and errors are compared here with the tree
as it was built before, every real parser in its own place.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
from typing import Any

import pytest

from tasks import __main__ as cli
from tasks.firmbase.cli import add_parser as firmbase_parser
from tasks.library_setup.cli import add_parser as setup_parser
from tasks.library_setup.listing import add_parser as list_parser
from tasks.library_setup.stock import add_parser as stock_parser

REAL = {
    "firmbase": firmbase_parser,
    "library-setup": setup_parser,
    "library-stock": stock_parser,
    "library-list": list_parser,
}


def _parse(parser: argparse.ArgumentParser, argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            parser.parse_args(argv)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


def _eager() -> argparse.ArgumentParser:
    """The tree as it was: each real parser built in its own place, in order."""
    p, sub = cli._tree()
    for name, add in REAL.items():
        one = argparse.ArgumentParser(prog="tasks").add_subparsers(dest="cmd", required=True)
        add(one)
        sub.choices[name] = one.choices[name]
    return p


def _lazy(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> tuple[int, str, str]:
    """As a child runs it: the stand-in tree parses, then the handler parses again."""
    monkeypatch.setattr(cli, "_dispatch", lambda a: 0)
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            args = cli._tree()[0].parse_args(argv)
            assert args.fn is cli._cmd_later
            cli._cmd_later(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


def test_each_stand_in_carries_its_real_parsers_help():
    _p, sub = cli._tree()
    helps = {c.dest: c.help for c in sub._choices_actions}
    for name, add in REAL.items():
        one = argparse.ArgumentParser(prog="tasks").add_subparsers(dest="cmd", required=True)
        add(one)
        assert helps[name] == one._choices_actions[0].help
    assert _parse(cli._tree()[0], ["--help"]) == _parse(_eager(), ["--help"])


@pytest.mark.parametrize(
    "argv",
    [
        ["firmbase", "--help"],
        ["firmbase"],
        ["firmbase", "nosuch"],
        ["firmbase", "make", "--help"],
        ["firmbase", "make"],
        ["library-setup", "--help"],
        ["library-setup"],
        ["library-setup", "--bogus", "x"],
        ["library-stock", "-h"],
        ["library-stock"],
        ["library-stock", "--kind", "bad"],
        ["library-list", "--help"],
        ["library-list"],
    ],
)
def test_help_usage_and_errors_are_the_real_parsers(argv: list[str], monkeypatch):
    assert _lazy(argv, monkeypatch) == _parse(_eager(), argv)


def test_a_mistyped_subcommand_reads_as_before():
    assert _parse(cli._tree()[0], ["libary-stock"]) == _parse(_eager(), ["libary-stock"])


def test_a_parsed_command_reaches_its_real_handler(monkeypatch):
    seen: dict[str, Any] = {}
    monkeypatch.setattr(cli, "_dispatch", lambda a: seen.setdefault("args", a) and 0)
    cli._cmd_later(argparse.Namespace(cmd="library-setup", rest=["/tmp/job", "--inputs", "/x"]))
    a = seen["args"]
    assert (a.cmd, a.task_dir, a.inputs) == ("library-setup", "/tmp/job", "/x")
    assert a.fn.__module__ == "tasks.library_setup.cli"


def test_building_the_tree_imports_no_drafting_module():
    """FALSIFIER: the eager tree imported ``tasks.drafting.firm`` through ``library_setup.stock``."""
    code = (
        "import json, sys\n"
        "from tasks import __main__ as m\n"
        "m._tree()\n"
        "print(json.dumps(sorted(n for n in sys.modules if n.startswith(('tasks.drafting', 'tasks.firmbase',"
        " 'tasks.library_setup')))))\n"
    )
    # A fresh interpreter: this test module already imported the real parsers.
    out = subprocess.run(  # noqa: S603 - argv is this interpreter and a literal script; no untrusted input
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env={**os.environ}
    ).stdout
    assert json.loads(out) == []
