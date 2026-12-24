"""The one loader of the one property list (control/checklist.toml, whose head says what each field means).

A list that is not in form does not load: ids are unique, each row has one callable and one outcome on failure, and
no row names a kind of document, a firm or a person. The names it may not hold are read from where they live (the
workspaces' own file and the seats' and packs' folders), never typed here; a person's name is caught by its capital letter.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

OPERATOR = Path(__file__).resolve().parents[1]
FILE = Path(__file__).with_name("checklist.toml")
WORKSPACES = OPERATOR / "ops-machine" / "workspaces.json"
CUSTOMERS = OPERATOR / "customers"
PACKS = OPERATOR / "packs"

CODE, REASONING = "code", "reasoning"
SEND_BACK, HOLD = "send_back", "hold"
DOCUMENT, ACT = "document", "act"
FIRST, MAIN, LAST, ACTED, READING = "first", "main", "last", "acted", "reading"

_ONE_OF = {
    "check": (CODE, REASONING),
    "on_fail": (SEND_BACK, HOLD),
    "list": (DOCUMENT, ACT),
    "when": (FIRST, MAIN, LAST, ACTED, READING),
}
_ID = re.compile(r"[a-z]+(_[a-z]+)+")
_RUNS = re.compile(r"[a-z_]+(\.[a-z_]+)*:[a-z_]+")


class NotInForm(ValueError):
    """The list, or a row of it, is not one the control may run."""


@dataclass(frozen=True)
class Property:
    id: str
    says: str
    check: str
    runs: str
    on_fail: str
    not_verified_when: tuple[str, ...]
    plants: bool
    list: str
    when: str
    reply: bool
    worth: int


@dataclass(frozen=True)
class Checklist:
    version: int
    properties: tuple[Property, ...]
    sha256: str

    def rows(self, when: str, check: str, lists: Iterable[str] = (DOCUMENT, ACT)) -> list[Property]:
        wanted = tuple(lists)
        return [p for p in self.properties if p.when == when and p.check == check and p.list in wanted]


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", text.lower())) + " "


def known_names(workspaces: Path = WORKSPACES, customers: Path = CUSTOMERS, packs: Path = PACKS) -> set[str]:
    """Every kind of document the work runner knows, every firm we serve and every pack, as their own homes name them."""
    spaces = json.loads(workspaces.read_text(encoding="utf-8"))["workspaces"]
    names = set(spaces)
    for space in spaces.values():
        names.update((space.get("workrunner") or {}).get("enabled_kinds") or [])
    for home in (customers, packs):
        if home.is_dir():
            names.update(d.name for d in home.iterdir() if d.is_dir() and not d.name.startswith(("_", ".")))
    return names


def _row(raw: Any, names: set[str]) -> Property:
    wanted = {f.name for f in fields(Property)}
    if not isinstance(raw, dict) or set(raw) != wanted:
        raise NotInForm(f"a row has exactly the fields {sorted(wanted)}")
    for key in ("id", "says", "runs"):
        if not isinstance(raw[key], str):
            raise NotInForm(f"{key} is not text")
    said = raw["id"]
    if not _ID.fullmatch(said):
        raise NotInForm(f"{said}: an id is lower-case words joined by underscores")
    if not _RUNS.fullmatch(raw["runs"]):
        raise NotInForm(f"{said}: runs is one module:callable")
    for key, allowed in _ONE_OF.items():
        if raw[key] not in allowed:
            raise NotInForm(f"{said}: {key} is one of {allowed}")
    if not all(isinstance(raw[k], bool) for k in ("plants", "reply")):
        raise NotInForm(f"{said}: plants and reply are true or false")
    codes = raw["not_verified_when"]
    if not isinstance(codes, list) or not all(isinstance(c, str) and c for c in codes):
        raise NotInForm(f"{said}: not_verified_when is a list of codes")
    if raw["plants"] != (raw["check"] == REASONING):
        raise NotInForm(f"{said}: every reasoning property is planted, and no other")
    if type(raw["worth"]) is not int or (raw["worth"] > 0) != (raw["check"] == REASONING):
        raise NotInForm(f"{said}: a reasoning property, and no other, has a worth above nought")
    text = _words(said.replace("_", " ")) + _words(raw["says"])
    if any(_words(n) in text for n in names) or re.search(r"\s\W*[A-Z]", raw["says"]):
        raise NotInForm(f"{said}: names a kind of document, a firm, a pack or a person")
    return Property(**{**raw, "not_verified_when": tuple(codes)})


def load(path: Path = FILE, names: set[str] | None = None) -> Checklist:
    data = path.read_bytes()
    doc = tomllib.loads(data.decode("utf-8"))
    raw = doc.get("property")
    if not isinstance(doc.get("version"), int) or not isinstance(raw, list) or not raw:
        raise NotInForm("the list has a version and at least one property")
    barred = known_names() if names is None else names
    rows = tuple(_row(r, barred) for r in raw)
    ids = [r.id for r in rows]
    if twice := sorted({i for i in ids if ids.count(i) > 1}):
        raise NotInForm(f"ids used twice: {twice}")
    return Checklist(doc["version"], rows, hashlib.sha256(data).hexdigest())


def built(row: Property) -> Callable[..., Any] | None:
    """The row's callable, or None when its module or name is not written yet. Any other fault in it is raised."""
    module, _, name = row.runs.partition(":")
    try:
        return getattr(importlib.import_module(module), name, None)
    except ModuleNotFoundError as err:
        if err.name == module:
            return None
        raise


__all__ = [
    "ACT",
    "ACTED",
    "CODE",
    "DOCUMENT",
    "FIRST",
    "HOLD",
    "LAST",
    "MAIN",
    "READING",
    "REASONING",
    "SEND_BACK",
    "Checklist",
    "NotInForm",
    "Property",
    "built",
    "known_names",
    "load",
]
