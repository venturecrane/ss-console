"""Single chokepoint for registering overlay plugin tools with Hermes.

Hermes' tool registry stores whatever ``schema`` dict a plugin passes to
``ctx.register_tool`` and, in ``tools/registry.py::get_definitions()``, emits the
model-facing tool definition as ``{"type": "function", "function": {**entry.schema,
"name": entry.name}}``. The Anthropic/OpenAI serialization in
``model_tools.py`` then reads the parameters as ``schema["parameters"]["properties"]``
and does **not** spread ``entry.description`` — so both the parameter schema and the
description must live *inside* the registered schema dict, in the OpenAI **function
shape**::

    {"description": "...", "parameters": {"type": "object", "properties": {...}}}

Overlay plugins historically authored each schema as a *bare* JSON-schema object
(``{"type": "object", "properties": {...}}``) and passed it straight through. Hermes
then found no top-level ``parameters`` key and advertised every overlay tool to the
model with empty parameters — the model saw the tool name but could not pass any
argument (``query``, ``message_id``, ``mailbox``, ...). Routing every registration
through :func:`register_wrapped_tool` makes that shape impossible to get wrong.

It is also where a renamed tool is offered under its older name (``records_contract.older_names``),
so no plugin has to remember to: a skill of the release before asks whether that name is
among the tools, and Hermes' "Did you mean" answers only a call.
"""

from __future__ import annotations

from functools import wraps
from typing import Any

from records_contract.older_names import by_older_argument, older_name


def _hearing_older_arguments(schema: dict[str, Any], handler: Any) -> tuple[dict[str, Any], Any]:
    """``schema`` and ``handler`` taking each renamed argument under its older name too.

    Hermes refuses an argument a closed schema does not declare, so the older one is
    declared; the handler sees today's name only, and today's wins when both are given.
    """
    parameters = schema["parameters"]
    properties = parameters.get("properties") or {}
    today = by_older_argument(properties)
    if not today:
        return schema, handler
    older = {
        was: {**properties[now], "description": f"The same as {now}, under its earlier name."}
        for was, now in today.items()
    }

    @wraps(handler)
    def heard(args: dict[str, Any], **kwargs: Any) -> Any:
        given = {today[k]: v for k, v in args.items() if k in today}
        return handler({**given, **{k: v for k, v in args.items() if k not in today}}, **kwargs)

    return {**schema, "parameters": {**parameters, "properties": {**properties, **older}}}, heard


def register_wrapped_tool(
    ctx: Any,
    *,
    name: str,
    toolset: str,
    schema: dict[str, Any],
    handler: Any,
    description: str = "",
    **kwargs: Any,
) -> None:
    """Register a tool, wrapping a bare JSON-schema into the function shape.

    ``schema`` may be either a bare JSON-schema object
    (``{"type": "object", "properties": {...}}``) or an already-wrapped function
    schema (``{"description": ..., "parameters": {...}}``). The wrap is
    idempotent: a schema that already carries a ``parameters`` key is passed
    through unchanged (its description is backfilled from ``description`` only if
    absent). Everything else (``requires_env``, ``emoji``, ``check_fn``, ...) is
    forwarded to ``ctx.register_tool`` untouched via ``**kwargs``.

    A renamed tool is registered twice: the older entry has the same parameters and
    the same handler, and says in one line which tool it is. A renamed argument is
    taken under both names, whatever the tool is called.
    """
    if "parameters" in schema:
        wrapped: dict[str, Any] = {**schema}
        if description and "description" not in wrapped:
            wrapped["description"] = description
    else:
        wrapped = {"description": description, "parameters": schema}

    wrapped, handler = _hearing_older_arguments(wrapped, handler)
    offered = [(name, wrapped, description)]
    if (older := older_name(name)) != name:
        same = f"The same tool as {name}, under its earlier name. Call one of them, once."
        offered.append((older, {**wrapped, "description": same}, same))
    for called, said, line in offered:
        ctx.register_tool(
            name=called,
            toolset=toolset,
            schema=said,
            handler=handler,
            description=line,
            **kwargs,
        )
