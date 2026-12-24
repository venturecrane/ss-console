"""The rules a pack sets for a piece of work, run without knowing any of them (control/pack.py ``Pack.rules``). A pack
with none for this work has nothing broken: the row is met. A request that names no pack, or one that is not there, is
the control's own fault and holds the work."""

from __future__ import annotations

from dataclasses import replace

from control.checklist import Property
from control.checklist_run import Ctx, Fault, Found
from control.items import code_inputs as code
from control.items import reasoning_inputs as given
from control.pack import PackRule


def _run(ctx: Ctx, mendable: bool) -> list[Found]:
    out: list[Found] = []
    for rule in (r for r in given.pack(ctx).rules(ctx) if r.mendable is mendable):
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
