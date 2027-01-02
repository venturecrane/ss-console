"""The optional ``opening_demand`` section of ``drafting-firm.yaml``, checked when
the firm's settings load (the attorney's rule of 2026-11-04: the brief's opening
demand is the total of the damages chart)::

    opening_demand:
      mediation_brief:
        marker: "{{ATTORNEY: the opening demand}}"   # where the skeleton reserves it
        chart: "III. DAMAGES SUMMARY"                 # the section whose chart is summed
        column: "Billed"                              # the chart's column summed
        sentence: "Plaintiff's opening demand is {total}."   # the firm's own words"""

from __future__ import annotations

from typing import Any


KEY = "opening_demand"
FIELDS = ("marker", "chart", "column", "sentence")


def validate(body: Any, classes: tuple[str, ...]) -> list[str]:
    if not isinstance(body, dict):
        return [f"{KEY}: expected a map of class to rule"]
    out = []
    for cls, rule in body.items():
        where = f"{KEY}.{cls}"
        if cls not in classes:
            out.append(f"{where}: unknown class (expected {list(classes)})")
        elif not isinstance(rule, dict) or set(rule) != set(FIELDS):
            out.append(f"{where}: expected exactly {list(FIELDS)}")
        elif not all(isinstance(rule[k], str) and rule[k].strip() for k in FIELDS):
            out.append(f"{where}: every field is text")
        elif "{total}" not in rule["sentence"] or not rule["marker"].startswith("{{"):
            out.append(f"{where}: the sentence carries {{total}} and the marker is a {{{{...}}}} slot")
    return out
