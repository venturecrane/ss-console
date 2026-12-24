"""The rules a pack sets for a piece of work, run without knowing any of them.

THE PACK'S SIDE, not written yet: a module ``packs/<pack>/control_rules.py`` with

    def rules(ctx: Ctx) -> list[PackRule]      # those that apply to this work, [] when none does

The request's row names its pack (``pack``). While the pack has no such module the row is not built: it holds the work
in earnest and is "not verified" in a rehearsal, exactly as a row with no callable (checklist_run ``NOT_BUILT``).
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from control.checklist import Property
from control.checklist_run import NOT_BUILT, NOT_VERIFIED, Ctx, Fault, Found
from control.items import code_inputs as code


@dataclass(frozen=True)
class PackRule:
    id: str
    mendable: bool  # whether the lead can put it right
    run: Callable[[Ctx], list[Found]]  # "met" or "broken", at least one


def _rules(ctx: Ctx) -> list[PackRule] | None:
    pack = str(ctx.row.get("pack") or "")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", pack):
        raise Fault("no_pack")
    name = f"packs.{pack}.control_rules"
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as err:
        if err.name == name:
            return None
        raise
    return list(module.rules(ctx))


def _run(ctx: Ctx, mendable: bool) -> list[Found]:
    rules = _rules(ctx)
    if rules is None:
        return [Found(NOT_VERIFIED, code=NOT_BUILT)]
    out: list[Found] = []
    for rule in (r for r in rules if r.mendable is mendable):
        found = rule.run(ctx)
        if not found:
            raise Fault("pack_rule_said_nothing")
        out += [replace(f, item=f"{rule.id}:{f.item}") for f in found if f.status != "met"]
    return code.all_of(out)


def pack_rules(ctx: Ctx, row: Property) -> list[Found]:
    return _run(ctx, True)


def pack_rules_past_fixing(ctx: Ctx, row: Property) -> list[Found]:
    return _run(ctx, False)


__all__ = ["PackRule", "pack_rules", "pack_rules_past_fixing"]
