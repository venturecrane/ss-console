"""$0 shadow comparison of the response readers on a folder of filed Word files.

    python -m jobs.drafting.paper.responses_rehearse <dir-of-docx>

For every .docx it runs today's readers over the markdown the live lane makes
of the file (``revise/prior.docx_to_md``): ``revise/responses.read``,
``exhibit_index.read_responses`` (production responses) and
``amended.our_responses``; and the paper model (``paper/responses``) over the
Word blocks. Per file it reports whether they agree on the item numbers, each
item's request text, whether each item has response words, each item's cited
exhibit letters, and the index of exhibits row by row.

A disagreement names the file, the item number or index row, and the field,
never the text itself: the output may be read outside the firm's workspace.
Exit 0 when every file agrees (two readers that both refuse a file agree), 1
otherwise. No model call, no network, no seat.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .. import amended as amended_mod, exhibit_index
from ..revise import prior, responses as old_mod
from . import responses as new_mod, vocab
from .model import Unread

RFP = "requests_for_production"


@dataclass
class Report:
    name: str
    #: How each side read the file: "read", or "unread: <why>".
    old: str = "read"
    new: str = "read"
    items: int = 0
    rows: int = 0
    diffs: list[str] = field(default_factory=list)

    @property
    def agrees(self) -> bool:
        both_unread = self.old != "read" and self.new != "read"
        return both_unread or (self.old == self.new == "read" and not self.diffs)


def _key(text: str) -> str:
    return vocab.norm(old_mod.plain(text))


def _old_request(doc: old_mod.Document, r: old_mod.Response) -> str:
    text = old_mod.plain(doc.request_of(r))
    m = vocab.LABEL.match(text)
    return text[m.end() :] if m else text


def _old_words(doc: old_mod.Document, r: old_mod.Response) -> str:
    return amended_mod.words(old_mod.plain(doc.text_of(r)))


def _numbers(field_name: str, old: list[str], new: list[str]) -> list[str]:
    if old == new:
        return []
    only_old = [n for n in old if n not in new]
    only_new = [n for n in new if n not in old]
    if not only_old and not only_new:
        return [f"{field_name}: same numbers in another order"]
    return [f"{field_name}: only the old reader has {only_old}, only the model has {only_new}"]


def _compare_items(doc: old_mod.Document, rs: new_mod.Responses) -> list[str]:
    out = _numbers("item numbers", doc.numbers, [str(n) for n in rs.numbers])
    new_by = {str(r.number): r for r in rs.items}
    for r in doc.responses:
        n = new_by.get(r.number)
        if n is None:
            continue
        words = _old_words(doc, r)
        if _key(_old_request(doc, r)) != _key(n.request):
            out.append(f"item {r.number}: request text")
        if bool(words) != n.answered:
            out.append(f"item {r.number}: answer presence")
        if exhibit_index.letters_in(words) != list(n.cites):
            out.append(f"item {r.number}: cites")
    return out


def _compare_index(doc: old_mod.Document, rs: new_mod.Responses) -> list[str]:
    old = [(e.letter, _key(e.title)) for e in doc.index.exhibits] if doc.index else []
    new = [(r.letter, _key(r.title)) for r in rs.index]
    if len(old) != len(new):
        return [f"index rows: the old reader has {len(old)}, the model has {len(new)}"]
    out = []
    for k, (a, b) in enumerate(zip(old, new, strict=True), start=1):
        if a[0] != b[0]:
            out.append(f"index row {k}: letter")
        if a[1] != b[1]:
            out.append(f"index row {k}: title")
    return out


def _compare_rfp(md: str, rs: new_mod.Responses) -> list[str]:
    """``exhibit_index.read_responses``: the production reader's numbers and cites."""
    got = exhibit_index.read_responses(md)
    out = _numbers("item numbers (exhibit_index)", [str(n) for n in got], [str(n) for n in rs.numbers])
    by = rs.by_number()
    for n, words in got.items():
        if n in by and exhibit_index.letters_in(words) != list(by[n].cites):
            out.append(f"item {n}: cites (exhibit_index)")
    return out


def _compare_amended(md: str, set_type: str, rs: new_mod.Responses) -> list[str]:
    """``amended.our_responses``: the amended lane's numbers and response presence."""
    got = amended_mod.our_responses(md, set_type)
    out = _numbers("item numbers (amended)", list(got), [str(n) for n in rs.numbers])
    by = {str(r.number): r for r in rs.items}
    for n, words in got.items():
        if n in by and bool(words) != by[n].answered:
            out.append(f"item {n}: answer presence (amended)")
    return out


def compare(path: Path) -> Report:
    rep = Report(path.name)
    md = prior.docx_to_md(path)
    try:
        doc: old_mod.Document | None = old_mod.read(md)
    except old_mod.ResponsesUnread as e:
        doc, rep.old = None, f"unread: {e}"
    rs = new_mod.read_docx(path)
    if isinstance(rs, Unread):
        rep.new = f"unread: {rs.region}: {rs.why}"
    if doc is None or isinstance(rs, Unread):
        return rep
    rep.items, rep.rows = len(rs.items), len(rs.index)
    rep.diffs = _compare_items(doc, rs) + _compare_index(doc, rs)
    if doc.set_type == RFP:
        rep.diffs += _compare_rfp(md, rs)
    if doc.responses:
        rep.diffs += _compare_amended(md, doc.set_type, rs)
    return rep


def _line(rep: Report) -> str:
    if rep.old == rep.new == "read":
        verdict = "agree" if rep.agrees else f"{len(rep.diffs)} disagreement(s)"
        return f"{rep.name}: {verdict} ({rep.items} items, {rep.rows} index rows)"
    if rep.agrees:
        return f"{rep.name}: agree, both readers refuse it (old {rep.old}; model {rep.new})"
    return f"{rep.name}: disagree on reading it (old {rep.old}; model {rep.new})"


def rehearse(folder: Path) -> int:
    files = sorted(folder.glob("*.docx"))
    if not files:
        print(f"no .docx files in {folder}")
        return 1
    bad = 0
    for f in files:
        rep = compare(f)
        print(_line(rep))
        for d in rep.diffs:
            print(f"  {d}")
        bad += not rep.agrees
    print(f"{len(files)} files, {len(files) - bad} agree, {bad} not")
    return 0 if bad == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.paper.responses_rehearse")
    ap.add_argument("folder", type=Path)
    a = ap.parse_args(argv)
    return rehearse(a.folder)


if __name__ == "__main__":
    sys.exit(main())
