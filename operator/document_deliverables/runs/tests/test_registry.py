"""The registry refuses a plug-in outside its kind's directory and a kind declared twice (review finding 8)."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.core.registry import Registry

_PLAIN = 'version = 1\n[cost]\ncap_micros = 1\n[[step]]\nid = "s"\nmode = "code"\n'
_PLUGIN = "def run_step(s, c): pass\ndef check_step(s, c, r): pass\n"


def _kind_dir(root: Path, name: str, kind: str, plugin: str) -> Path:
    d = root / name
    d.mkdir()
    (d / "kind.toml").write_text(f'kind = "{kind}"\nplugin = "{plugin}"\n' + _PLAIN)
    (d / "plugin.py").write_text(_PLUGIN)
    return d


@pytest.mark.parametrize("escape", ["absolute", "dotdot", "subdir", "symlink"])
def test_a_plugin_outside_its_kind_directory_is_refused(tmp_path: Path, escape: str) -> None:
    root = tmp_path / "kinds"
    root.mkdir()
    outside = tmp_path / "outside_plugin.py"
    outside.write_text(_PLUGIN)
    plugin = {"absolute": str(outside), "dotdot": "../../outside_plugin.py", "subdir": "sub/plugin.py"}.get(
        escape, "link.py"
    )
    d = _kind_dir(root, "k", "escapee", plugin)
    if escape == "symlink":
        (d / "link.py").symlink_to(outside)
    if escape == "subdir":
        (d / "sub").mkdir()
        (d / "sub" / "plugin.py").write_text(_PLUGIN)
    reg = Registry([root])
    assert reg.get("escapee") is None
    assert [(r.code, r.kind) for r in reg.refused] == [("plugin_outside_kind", "escapee")]
    # Falsifier: the same kind naming its own plugin.py loads.
    (d / "kind.toml").write_text('kind = "escapee"\nplugin = "plugin.py"\n' + _PLAIN)
    reg.scan()
    assert reg.get("escapee") is not None and reg.refused == []


def test_two_declarations_of_one_kind_are_both_refused(tmp_path: Path) -> None:
    a = _kind_dir(tmp_path, "a", "twin", "plugin.py")
    b = _kind_dir(tmp_path, "b", "twin", "plugin.py")
    _kind_dir(tmp_path, "c", "single", "plugin.py")
    reg = Registry([tmp_path])
    assert reg.get("twin") is None and reg.get("single") is not None
    assert sorted((r.code, r.kind, str(r.dir)) for r in reg.refused) == [
        ("duplicate_kind", "twin", str(a)),
        ("duplicate_kind", "twin", str(b)),
    ]
    assert all(str(a) in r.detail and str(b) in r.detail for r in reg.refused)
