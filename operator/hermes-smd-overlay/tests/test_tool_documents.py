"""Every registered tool that takes free text declares whether it makes a whole document (``shared.tool_documents``,
the document fence's input). All values are invented.

The rule of what "takes free text" means is one file, the connector SDK's ``schema_text.py`` (stdlib only), loaded
here by path so the overlay's tests and the connectors' conformance suite read the same rule.
"""

from __future__ import annotations

import importlib.util
import tomllib
from pathlib import Path
from typing import Any

import pytest

from shared import tool_documents
from tests import _registration_surface as surface
from tests.conftest import load_plugin

OPERATOR = Path(__file__).resolve().parents[2]
CONNECTORS = OPERATOR / "connectors"
DRAFT = "# Brief\n\nThe invented facts."


def _schema_text() -> Any:
    path = CONNECTORS / "_sdk" / "operator_connector_sdk" / "schema_text.py"
    spec = importlib.util.spec_from_file_location("schema_text_for_overlay_tests", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCHEMA_TEXT = _schema_text()


def _manifest_documents() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for manifest in sorted(CONNECTORS.glob("*/manifest.toml")):
        connector = tomllib.loads(manifest.read_text(encoding="utf-8"))["connector"]
        server = connector["name"].replace("-", "_")
        for tool, arg in connector.get("tool_documents", {}).items():
            out[f"mcp_{server}_{tool}"] = None if arg == SCHEMA_TEXT.NO_DOCUMENT else arg
    return out


def _overlay_schemas() -> dict[str, dict[str, Any]]:
    """Every overlay tool any authored seat registers, with the schema it registers."""
    schemas: dict[str, dict[str, Any]] = {}
    original = surface.RecordingContext.register_tool

    def record(self, *, name: str, **kwargs: Any) -> None:
        schema = kwargs.get("schema") or {}
        schemas[name] = schema.get("parameters", schema) if isinstance(schema, dict) else {}
        original(self, name=name, **kwargs)

    surface.RecordingContext.register_tool = record  # type: ignore[method-assign]
    try:
        for seat in surface.authored_seats():
            surface.collect(seat, load_plugin)
    finally:
        surface.RecordingContext.register_tool = original  # type: ignore[method-assign]
    return schemas


@pytest.fixture(scope="module")
def overlay_schemas() -> dict[str, dict[str, Any]]:
    return _overlay_schemas()


def undeclared(schemas: dict[str, dict[str, Any]], declared: Any) -> list[str]:
    """The registered tools that take free text and have not declared either way."""
    return sorted(
        n for n, s in schemas.items() if SCHEMA_TEXT.free_text_args(s) and n not in declared
    )


def test_the_connector_declarations_are_each_manifests_own() -> None:
    connectors = {k: v for k, v in tool_documents.DOCUMENT_ARG.items() if k.startswith("mcp_")}
    assert connectors == _manifest_documents()


def test_every_overlay_tool_that_takes_free_text_has_declared(overlay_schemas) -> None:
    assert overlay_schemas, "no overlay tool was registered"
    assert undeclared(overlay_schemas, tool_documents.DOCUMENT_ARG) == []


def test_a_new_tool_that_carries_a_document_under_any_name_fails_until_declared(
    overlay_schemas,
) -> None:
    """FALSIFIER: the reviewer's four names, and one nobody listed, each on a tool nobody declared."""
    for arg in ("markdown", "content", "html", "body_markdown", "brief_text"):
        added = {
            **overlay_schemas,
            "invented_make_brief": {"type": "object", "properties": {arg: {"type": "string"}}},
        }
        assert undeclared(added, tool_documents.DOCUMENT_ARG) == ["invented_make_brief"], arg


def test_each_declared_overlay_argument_is_one_its_tool_takes(overlay_schemas) -> None:
    for name, arg in tool_documents.DOCUMENT_ARG.items():
        if name.startswith("mcp_"):
            continue
        assert name in overlay_schemas, f"{name} is declared but no seat registers it"
        if arg is not None:
            assert arg in SCHEMA_TEXT.free_text_args(overlay_schemas[name]), name


def test_the_overlay_tools_that_make_a_whole_document() -> None:
    made = {k: v for k, v in tool_documents.DOCUMENT_ARG.items() if v}
    assert made["smd_deliver_draft"] == "body"
    assert made["mcp_smokeball_render_docx_draft"] == "draft_markdown"
    assert "mcp_smokeball_create_memo" not in made and "smd_send_message" not in made


@pytest.mark.parametrize(
    ("tool", "args", "document"),
    [
        ("mcp_smokeball_render_docx_draft", {"draft_markdown": DRAFT}, True),
        ("mcp_smokeball_render_docx_draft", {"draft_markdown": "  "}, False),
        ("mcp_smokeball_add_file", {"content_base64": "JVBERi0x", "file_name": "a.pdf"}, False),
        ("mcp_smokeball_add_workbook", {"sheets": [{"name": "s"}]}, True),
        (
            "mcp_smokeball_create_memo",
            {"text": DRAFT * 200},
            False,
        ),  # declared none: a long note is still a note
        ("invented_vendored_tool", {"markdown": DRAFT * 100}, True),  # undeclared: read by size
        ("invented_vendored_tool", {"markdown": DRAFT}, False),
        ("invented_vendored_tool", {"rows": [{"cell": DRAFT}] * 100}, True),
        ("invented_vendored_tool", "not a dict", False),
    ],
)
def test_carries_document(tool, args, document) -> None:
    assert tool_documents.carries_document(tool, args) is document
