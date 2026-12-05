"""The attorney's request as a checklist: one item per change he asked for.

A model reads the request and the brief's section titles and returns JSON;
code decides whether that JSON is a checklist. An item is kept only when:

* its ``kind`` is one of ``KINDS`` and its ``params`` fit that kind's shape;
* its ``quote`` is the attorney's own words, found in the request text (as
  words: case and spacing aside), so no item exists he did not ask for; or,
  for a ``rule`` item (``RULE_KIND``), its source is a rule of the firm's in
  force, named by id (``rule_items``: code authors these, never a model);
* its ``target`` names exactly one section of the brief, or ``document``
  (every section), or, for a formatting item, the whole file.

A checklist that fails any of that is asked for once more, told exactly what
failed; failing again, the job stops (``revise_unchecked``) for SMD. Nothing
here edits the brief.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from ..verify.items import parse_json
from . import sections as sec

KINDS = ("remove_citations", "shorten_section", "restructure_section", "formatting", "replace_text", "other")
#: The kinds of citation a ``remove_citations`` item may name (``checks.CITES``).
CITE_KINDS = ("record", "deposition", "case", "statute", "all")
#: The renderer's firm style keys a formatting item may set
#: (``drafting-firm.yaml`` ``format.layout.<class>``, brief-format's schema).
LAYOUT_KEYS: dict[str, tuple[Any, Any, Any]] = {
    "line_spacing": (float, 1.0, 3.0),
    "heading_line_spacing": (float, 1.0, 3.0),
    # Exact points; each wins over its multiple (a body at exact 24 pt is a
    # 12 pt brief double spaced; its headings then take 24 pt too).
    "line_spacing_pt": (float, 6.0, 72.0),
    "heading_line_spacing_pt": (float, 6.0, 72.0),
    "heading_space_before_pt": (float, 0.0, 48.0),
    "heading_space_after_pt": (float, 0.0, 48.0),
    "table_font_pt": (float, 8.0, 20.0),
    "table_border_pt": (float, 0.0, 6.0),
    "table_header_fill": (str, None, None),
    "table_total_fill": (str, None, None),
    # The first page and signature block (briefpage.py, frontpage.py).
    "front_single_spaced": (bool, None, None),
    "front_attorney_gap_lines": (int, 0, 10),
    "front_court_gap_lines": (int, 0, 10),
    "front_caption_gap_lines": (int, 0, 10),
    "caption_rule_below": ("rule", None, None),
    "signature_date_beside": (bool, None, None),
    "signature_single_spaced": (bool, None, None),
    "signature_gap_lines": (int, 0, 10),
    # Lettered subparts of a form interrogatory response, in inches (subparts.py).
    "subpart_indent_in": (float, 0.0, 3.0),
}
_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")
MAX_ITEMS = 40


@dataclass
class Item:
    id: str
    quote: str
    kind: str
    target: str
    params: dict[str, Any] = field(default_factory=dict)
    #: Where the item comes from: "" (a quote from the request) or
    #: ``rule:<rule id>`` (a standing rule of the firm's, ``rule_items``).
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ChecklistError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems)[:600])
        self.problems = problems


def _words(s: str) -> str:
    """Words only: quotes, dashes and spacing differ between a mail client and
    a model's copy; the words do not."""
    return " ".join(re.findall(r"\w+", str(s or "").lower()))


def _quoted(quote: str, request_text: str) -> bool:
    q = _words(quote)
    return bool(q) and f" {q} " in f" {_words(request_text)} "


def _int(v: Any, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _strs(v: Any, n: int = 30) -> bool:
    return isinstance(v, list) and len(v) <= n and all(isinstance(x, str) and x.strip() for x in v)


def _layout_problems(layout: Any) -> list[str]:
    if not isinstance(layout, dict) or not layout:
        return ["a formatting item carries params.layout, a non-empty object"]
    out = []
    for k, v in layout.items():
        spec = LAYOUT_KEYS.get(k)
        if spec is None:
            out.append(f"layout key {k!r} is not one of {sorted(LAYOUT_KEYS)}")
            continue
        typ, lo, hi = spec
        if typ is str:
            if not (isinstance(v, str) and _HEX.match(v)):
                out.append(f"layout {k} is a six-digit RRGGBB colour")
        elif typ is bool:
            if not isinstance(v, bool):
                out.append(f"layout {k} is true or false")
        elif typ == "rule":
            if not (isinstance(v, bool) or v == "left"):
                out.append(f'layout {k} is true, false or "left" (ending at the caption\'s vertical line)')
        elif typ is int:
            if not (isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi):
                out.append(f"layout {k} is a whole number from {lo} to {hi}")
        elif not (isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= float(v) <= hi):
            out.append(f"layout {k} is a number from {lo} to {hi}")
    return out


#: A formatting ask without a number ("more space before the headings"):
#: the layout value is the model's step, and code requires it to go beyond
#: the value the filed brief already has (``run.py``).
RELATIVE = ("more", "less")


def _relative(p: dict[str, Any]) -> list[str]:
    if "relative" in p and p["relative"] not in RELATIVE:
        return [f"params.relative is one of {list(RELATIVE)}"]
    return []


def _cites(p: dict[str, Any]) -> list[str]:
    if p.get("cite_kind") not in CITE_KINDS:
        return [f"remove_citations names params.cite_kind, one of {list(CITE_KINDS)}"]
    return []


def _shorten(p: dict[str, Any]) -> list[str]:
    out: list[str] = []
    lims = {k: p.get(k) for k in ("max_paragraphs", "max_sentences", "max_words") if k in p}
    ratio = p.get("max_ratio")
    if not lims and ratio is None:
        out.append("shorten_section names a limit: max_paragraphs, max_sentences, max_words or max_ratio")
    out += [f"params.{k} is a whole number" for k, v in lims.items() if not _int(v, 1, 5000)]
    if ratio is not None and not (isinstance(ratio, (int, float)) and 0.05 <= float(ratio) < 1.0):
        out.append("params.max_ratio is a fraction under 1")
    return out


def _restructure(p: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if not any(k in p for k in ("subheadings", "into_list", "move_before", "move_after")):
        out.append("restructure_section names subheadings, into_list, move_before or move_after")
    if "subheadings" in p and not _strs(p["subheadings"]):
        out.append("params.subheadings is a list of heading titles")
    if "into_list" in p and not isinstance(p["into_list"], bool):
        out.append("params.into_list is true or false")
    out += [
        f"params.{k} names a section"
        for k in ("move_before", "move_after")
        if k in p and not (isinstance(p[k], str) and p[k].strip())
    ]
    return out


def _replace(p: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if not (isinstance(p.get("old"), str) and p["old"].strip()):
        out.append("replace_text names params.old, the words to replace")
    if not isinstance(p.get("new"), str):
        out.append("replace_text names params.new (may be empty to delete)")
    return out


_BY_KIND = {
    "remove_citations": _cites,
    "shorten_section": _shorten,
    "restructure_section": _restructure,
    "formatting": lambda p: _layout_problems(p.get("layout")) + _relative(p),
    "replace_text": _replace,
}


def _param_problems(kind: str, p: dict[str, Any]) -> list[str]:
    out = [f"params.{k} is a list of phrases" for k in ("must_include", "must_exclude") if k in p and not _strs(p[k])]
    check = _BY_KIND.get(kind)
    return out + (check(p) if check else [])


#: An item whose source is a standing rule of the firm's, not the request's
#: words. Not one of ``KINDS``: the request's checklist never carries it.
RULE_KIND = "rule"


def rule_items(rules: list[dict[str, Any]]) -> list[Item]:
    """One item per rule in force, authored by code from the rule itself: its
    id is the source, its text the quote, its phrases the firm's exact words
    (``rules.phrases``)."""
    from .rules import phrases

    return [
        Item(
            f"r{n}",
            str(r["text"]),
            RULE_KIND,
            sec.DOCUMENT,
            {"rule_id": str(r["rule_id"]), "phrases": phrases(r)},
            source=f"rule:{r['rule_id']}",
        )
        for n, r in enumerate(rules, 1)
    ]


def _rule_item_problems(it: dict[str, Any], rules: list[dict[str, Any]] | None) -> list[str]:
    rid = str((it.get("params") or {}).get("rule_id") or "")
    known = {str(r["rule_id"]): r for r in rules or []}
    if rid not in known:
        return [f"its source is a rule in force, named by params.rule_id (not {rid!r})"]
    if it.get("source") != f"rule:{rid}" or it.get("quote") != known[rid]["text"]:
        return ["its source is rule:<id> and its quote that rule's own text"]
    return []


def validate(
    raw: Any, request_text: str, brief: list[sec.Section], rules: list[dict[str, Any]] | None = None
) -> list[Item]:
    """The checklist, or ``ChecklistError`` naming every problem. ``rules``:
    the rules in force, the only source a ``rule`` item may name."""
    got = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(got, list) or not got:
        raise ChecklistError(["the answer is an object with a non-empty items list"])
    if len(got) > MAX_ITEMS:
        raise ChecklistError([f"at most {MAX_ITEMS} items"])
    problems: list[str] = []
    items: list[Item] = []
    for n, it in enumerate(got, 1):
        if not isinstance(it, dict):
            problems.append(f"item {n} is an object")
            continue
        iid = str(it.get("id") or f"c{n}").strip()[:16] or f"c{n}"
        kind, quote = it.get("kind"), it.get("quote")
        target = str(it.get("target") or "").strip()
        raw_params = it.get("params")
        params: dict[str, Any] = dict(raw_params) if isinstance(raw_params, dict) else {}
        where = f"item {iid}"
        if kind == RULE_KIND:
            problems += [f"{where}: {p}" for p in _rule_item_problems(it, rules)]
            items.append(Item(iid, str(quote or ""), RULE_KIND, sec.DOCUMENT, params, str(it.get("source") or "")))
            continue
        if kind not in KINDS:
            problems.append(f"{where}: kind is one of {list(KINDS)}")
            continue
        if not (isinstance(quote, str) and _quoted(quote, request_text)):
            problems.append(f"{where}: quote is the attorney's own words, copied from the request")
        if kind == "formatting":
            target = target or sec.DOCUMENT
        elif not sec.find(brief, target):
            problems.append(f"{where}: target {target!r} names no single section of the brief (or 'document')")
        problems += [f"{where}: {p}" for p in _param_problems(str(kind), params)]
        items.append(Item(iid, str(quote or ""), str(kind), target, dict(params)))
    if len({i.id for i in items}) != len(items):
        problems.append("item ids are unique")
    if problems:
        raise ChecklistError(problems)
    return items


SYSTEM = (
    "You turn an attorney's email asking for changes to a filed brief into a checklist, one item per change he "
    'asks for. Return ONLY a JSON object {"items": [...]}. Each item: {"id": "c1", "quote": <his exact '
    'words for this change, copied from the email>, "kind": one of '
    + json.dumps(list(KINDS))
    + ', "target": <a section title exactly as listed, or "document">, "params": {...}}.\n'
    'params by kind: remove_citations {"cite_kind": one of '
    + json.dumps(list(CITE_KINDS))
    + '}; shorten_section {"max_paragraphs"|"max_sentences"|"max_words": int, or "max_ratio": fraction}; '
    'restructure_section {"subheadings": [titles in order] | "into_list": true | "move_before"|"move_after": '
    'section title}; formatting {"layout": {keys among '
    + json.dumps(sorted(LAYOUT_KEYS))
    + "}} (line_spacing 2.0 is double spacing; fills are RRGGBB; *_gap_lines are counts of blank lines; "
    'caption_rule_below is true or "left"; when he asks for more or less of something without a number, '
    'add "relative": "more" or "less" and give the value one step beyond what he has); replace_text {"old": words in the brief, '
    '"new": his replacement}; other {}. Any item may add "must_include" / "must_exclude": [phrases he '
    "states]. Never invent a change he did not ask for, a number he did not give, or new facts; when he asks for "
    "something the brief would need new facts for, still make the item (kind other) with his words."
)


def user(request_text: str, brief: list[sec.Section], problems: list[str] | None = None) -> str:
    titles = "\n".join(f"- {s.title}" for s in brief if s.heading)
    if not titles:
        # A letter set in bold lines, not headings, is one section (``sections.find``):
        # every item names it as the whole document.
        titles = f"- {sec.DOCUMENT} (no section headings: name every item's target '{sec.DOCUMENT}')"
    out = f"THE ATTORNEY'S EMAIL:\n{request_text}\n\nTHE BRIEF'S SECTION TITLES:\n{titles}\n"
    if problems:
        out += "\nYOUR LAST CHECKLIST WAS REFUSED BY CODE FOR:\n" + "\n".join(f"- {p}" for p in problems)
    return out


def parse(text: str) -> Any:
    return parse_json(text)
