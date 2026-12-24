"""Which arguments can carry free text (schema_text.free_text_args): the rule the document declarations rest on."""

from __future__ import annotations

from operator_connector_sdk.schema_text import free_text_args


def test_unbounded_strings_arrays_and_objects_carry_free_text() -> None:
    schema = {
        "type": "object",
        "properties": {
            "markdown": {"type": "string"},
            "html": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "rows": {"type": "array", "items": {"type": "object"}},
            "payload": {"type": "object"},
            "either": {"type": ["string", "null"]},
            "kind": {"type": "string", "enum": ["a", "b"]},
            "fixed": {"const": "x", "type": "string"},
            "short": {"type": "string", "maxLength": 40},
            "count": {"type": "integer"},
            "flag": {"type": "boolean"},
        },
    }
    assert free_text_args(schema) == ["markdown", "html", "rows", "payload", "either"]


def test_a_schema_with_no_properties_has_none() -> None:
    assert free_text_args({}) == []
    assert free_text_args(None) == []
    assert free_text_args({"properties": []}) == []
