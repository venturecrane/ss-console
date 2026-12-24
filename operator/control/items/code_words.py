"""The words of the files and the reply: their quotes, their sums, and what must not be in them."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from control.checklist import Property
from control.checklist_run import Ctx, Fault, Found
from control.items import code_inputs as code
from control.items import code_tables
from control.items import reasoning_inputs as given
from records_contract import file_marks
from records_contract.order_facts import flat, on_page


def _claim(said: Any) -> str:
    """A claim keeps its item while it says the same, wherever it stands in the list."""
    return "claim " + hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()[:12]


# -- quotes ----------------------------------------------------------------------------------------------------


def _no_fetch(_url: str) -> str:
    raise Fault("no_fetch_here")


def _law_page(ctx: Ctx, url: str) -> str:
    """A page of the law as it was kept for this request. Nothing is fetched here."""
    from workrunner_adapters.result_law import Law

    return Law(ctx.row_home, _no_fetch).text(url) or ""


class _Pages:
    """A page's words by the name or id its file goes by: what was read of it, and the file's own text."""

    def __init__(self, ctx: Ctx) -> None:
        self.matter = given.matter(ctx)
        self.own = {p.name: p.filed.path for p in code.pieces(ctx)}
        self._layers: dict[Path, list[str]] = {}

    def of(self, said: str, page: int) -> list[str]:
        name = self.matter.names.get(said, said)
        read = self.matter.pages.get((name, page), "")
        path = self.matter.fetched.get(name) or self.own.get(name)
        if path is not None and path not in self._layers:
            data = path.read_bytes()
            self._layers[path] = (code.page_texts(data) or []) if data[:5] == b"%PDF-" else []
        layer = self._layers[path] if path is not None else []
        return [t for t in (read, layer[page - 1] if 1 <= page <= len(layer) else "") if given.words_on(t)]


def _quote_wrong(ctx: Ctx, pages: _Pages, c: Any) -> str:
    if not isinstance(c, dict) or not isinstance(c.get("quote"), str) or not flat(c["quote"]):
        return "A claim gives the words it rests on (quote), and its file and page, or its url."
    if "url" in c and "file" not in c:
        text = _law_page(ctx, str(c["url"]))
        if not text:
            return "No page of an official source is kept for this url, so the quote cannot be looked up."
        return "" if on_page([text], 1, c["quote"]) else "These words are not on the page at this url."
    if not isinstance(c.get("file"), str) or type(c.get("page")) is not int:
        return "A claim names its file and the number of the page."
    found = pages.of(c["file"], c["page"])
    if not found:
        return f"No words are kept of page {c['page']} of {c['file']}: read it, or cite a page that was read."
    return "" if any(on_page([t], 1, c["quote"]) for t in found) else f"Not on page {c['page']} of {c['file']}."


def quotes(ctx: Ctx, row: Property) -> list[Found]:
    """Every claim and every bill the result cites. A page nobody read is no page the quote is on."""
    cited: list[Any] = []
    for key in ("claims", "bills"):
        said = ctx.result.get(key) or []
        if not isinstance(said, list):
            return [Found("broken", key, why=f"{key} is not a list.")]
        cited += said
    pages, out = _Pages(ctx), []
    for c in cited:
        if why := _quote_wrong(ctx, pages, c):
            quote = str(c.get("quote") or "") if isinstance(c, dict) else ""
            out.append(Found("broken", _claim(c), place="claims", quote=quote, why=why))
    return code.all_of(out)


# -- sums ------------------------------------------------------------------------------------------------------


def _bill_cents(bill: Any) -> int | None:
    return code_tables.cents(str(bill.get("amount") or "")) if isinstance(bill, dict) else None


def _sum_wrong(said: Any, bills: Sequence[Any]) -> str:
    if not isinstance(said, dict) or (total := code_tables.cents(str(said.get("amount") or ""))) is None:
        return "A sum gives its amount, and the places in bills it adds and takes off."
    add, less = said.get("add") or [], said.get("less") or []
    places = [*add, *less] if isinstance(add, list) and isinstance(less, list) else []
    if not add or not places or not all(type(i) is int and 0 <= i < len(bills) for i in places):
        return "A sum adds and takes off bills by their places in the list, from 0."
    if len(set(places)) != len(places):
        return "A sum names one bill twice."
    each = {i: _bill_cents(bills[i]) for i in places}
    if None in each.values():
        return "A bill in this sum has no amount that can be read."
    worked = sum(each[i] or 0 for i in add) - sum(each[i] or 0 for i in less)
    return "" if worked == total else f"It says {said['amount']}; its bills come to {code_tables.money(worked)}."


def _bill_wrong(bill: Any) -> str:
    amount = _bill_cents(bill)
    if amount is None:
        return "A bill gives one amount."
    return (
        ""
        if amount in code_tables.amounts(str(bill.get("quote") or ""))
        else "The words quoted do not say this amount."
    )


def totals(ctx: Ctx, row: Property) -> list[Found]:
    """Each sum the result declares, against its bills, and the last row of each table that stands as a total. Which
    row that is, is read from the table's shape, never from a word in it (control/items/code_tables.py)."""
    bills, sums = ctx.result.get("bills") or [], ctx.result.get("sums") or []
    if not isinstance(bills, list) or not isinstance(sums, list):
        return [Found("broken", "sums", why="bills and sums are lists.")]
    out = [Found("broken", _claim(b), place="bills", why=w) for b in bills if (w := _bill_wrong(b))]
    out += [Found("broken", _claim(s), place="sums", why=w) for s in sums if (w := _sum_wrong(s, bills))]
    good = {code_tables.cents(str(s["amount"])) for s in sums if not _sum_wrong(s, bills)}
    for p in code.drafted(ctx):
        if not code.words_of(p):
            out.append(code.unread(row, p.name))
        elif p.paper.paras:
            for t in code_tables.wrong_totals(code_tables.tables(p.data()), good):
                why = f"{t.said} stands under figures that come to {code_tables.money(t.worked)}. Correct it, or list its bills in sums."
                out.append(Found("broken", f"{p.name}#{t.place}", file=p.name, place=t.place, quote=t.said, why=why))
    return code.all_of(out)


# -- other people ----------------------------------------------------------------------------------------------


def _pages_of(p: code.Piece, saved: Any) -> list[str]:
    """Each page's words; of a PDF, a page with no text of its own by the reading kept for these very bytes."""
    data = p.data()
    if data[:5] != b"%PDF-":
        return ["\n".join(text for _, text in code.words_of(p))]
    read, layer = saved.of_bytes(data), code.page_texts(data) or [""]
    return [t if given.words_on(t) or n >= len(read) else read[n] for n, t in enumerate(layer)]


def _whose_pages(ctx: Ctx, p: code.Piece, pages: list[str], saved: Any) -> Iterator[tuple[int, str]]:
    from workrunner_adapters import exhibit_check as ec

    by_record, wrong = ec.of_record(dict(p.entry), p.name, ctx.reply)
    if wrong:
        yield 0, "patient_of_record gives that person's full name and why, and the reply names them in full."
    people = [*ec.clients(ctx.row_home), *([by_record] if by_record else [])]
    if not people and any(ec.printed(t, None)["patients"] for t in pages):
        raise Fault("client_names_unread")
    for n, text in enumerate(pages, 1):
        if not given.words_on(text):
            yield n, "Nobody has read this page, so whose it is is not known. Read it and keep the reading."
    # The pages kept as read are what clears a page of the client's own with another date on it.
    read = saved.of_bytes(p.data()) if p.data()[:5] == b"%PDF-" else []
    named, born, after = ec._theirs(pages, read, people)
    for n in sorted(named):
        yield n, "This page is labelled as another person's. Take it out."
    for n in sorted(born):
        yield n, "This page bears a birth date that is not the client's. Take it out, or keep a reading of whose it is."
    for n in after:
        yield (
            n,
            "This page follows another person's page and names nobody. Take it out, or keep a reading of whose it is.",
        )


def other_persons_page(ctx: Ctx, row: Property) -> list[Found]:
    """Every file, exhibits first of all, page by page."""
    from workrunner_adapters.result_cites import Saved

    made = code.pieces(ctx)
    saved, out = Saved(ctx.row_home, None) if made else None, []
    for p in made:
        pages = _pages_of(p, saved)
        if not p.paper.exhibit and not any(map(given.words_on, pages)):
            out.append(code.unread(row, p.name))
            continue
        for n, why in _whose_pages(ctx, p, pages, saved):
            out.append(Found("broken", f"{p.name}#page {n}", file=p.name, place=f"page {n}" if n else "", why=why))
    return code.all_of(out)


#: A number that can only be one matter's: this many digits, or letters and at least four.
_NUMBER = re.compile(r"(?<![\w.,$/-])(?=[\w-]*\d)[A-Za-z0-9][\w-]{4,}(?![\w/]|[.,]\d)")


def _numbers(text: str) -> set[str]:
    out = set()
    for m in _NUMBER.finditer(text):
        bare = re.sub(r"[^0-9A-Za-z]", "", m.group()).casefold()
        digits = sum(c.isdigit() for c in bare)
        if digits >= (6 if bare.isdigit() else 4):
            out.add(bare)
    return out


def _this_matters(ctx: Ctx) -> str:
    said = [m.text for m in given.thread(ctx)] + [str(m.get("text") or "") for m in code.later(ctx)]
    return "\n".join([*said, *(m.text for m in given.typed(ctx)), *given.matter(ctx).pages.values()])


def _left_numbers(p: code.Piece, own: set[str], firms: set[str]) -> Iterator[Found]:
    """A number the paper has from the firm's example that this matter nowhere has. One in two examples is the
    firm's own."""
    shelf = {hashlib.sha256(e.read_bytes()).hexdigest(): e for e in p.paper.examples}
    seen: Counter[str] = Counter()
    for path in shelf.values():
        seen.update(_numbers("\n".join(x.text for x in given.paras(path.name, path.read_bytes()))))
    theirs = {n for n, times in seen.items() if times == 1} - own - firms
    for para in p.paper.paras:
        if left := sorted(_numbers(para.text) & theirs):
            why = "This number is the example's matter's: nothing on this matter has it."
            yield Found("broken", f"{p.name}#{para.place}", file=p.name, place=para.place, quote=left[0], why=why)


def _marks(ctx: Ctx, p: code.Piece, firm: Any, owned: Any) -> Iterator[Found]:
    """Another attorney's number, address, phone or initials. A colleague's name alone may be meant (a copy line)."""
    from workrunner_adapters import attorney_marks as am

    places = am.places(p.data())
    said = dict(places)
    for other in firm.others:
        what, at = am._of(firm, other, places, owned)
        if set(what) - {"name"}:
            theirs = ", ".join(w for w in what if w != "name")
            why = f"This has another attorney's {theirs}. The signer's own go here."
            if not firm.who:
                why = f"This has an attorney's {theirs}, and who signs is not settled. Settle it, and give theirs."
            yield Found("broken", f"{p.name}#{other['name']}", file=p.name, quote=said[at[0]], why=why)
    for what, at in am._nobodys(firm, places, owned):
        why = f"This {what} came with the example and is not known to be the signer's."
        yield Found("broken", f"{p.name}#{what}", file=p.name, quote=said[at[0]], why=why)


def _laid(home: Path) -> Iterator[Path]:
    for path in sorted((home / "library").rglob("*.docx")):
        yield path


def other_details(ctx: Ctx, row: Property) -> list[Found]:
    from workrunner_adapters import attorney_marks as am

    made = code.drafted(ctx)
    if not made:
        return [Found("met")]
    roster = am._json(ctx.row_home / "library" / am.PEOPLE)
    if not isinstance(roster, list):
        raise Fault("attorneys_unread")
    firm = am.Firm(roster, am.signer(ctx.row_home))
    owned = am._owned(firm, ((path, am.places(path.read_bytes())) for path in _laid(ctx.row_home)))
    own = _numbers(_this_matters(ctx))
    firms = {re.sub(r"[^0-9a-z]", "", str(m[1]).casefold()) for a in roster for m in [*a["marks"], *a["firm"]]}
    out: list[Found] = []
    for p in made:
        if not code.words_of(p):
            out.append(code.unread(row, p.name))
        elif p.paper.paras:
            out += [*_marks(ctx, p, firm, owned), *_left_numbers(p, own, firms)]
    return code.all_of(out)


# -- ours ------------------------------------------------------------------------------------------------------


def our_marks(ctx: Ctx, row: Property) -> list[Found]:
    """The files' own bytes, before any scrub. A PDF is read for our names and for the names files were laid under."""
    layout, out = file_marks.read_layout(ctx.row_home / "case-files" / "files"), []
    for p in code.pieces(ctx):
        said = code.words_of(p)
        if file_marks.is_office(p.name):
            if not said:
                out.append(code.unread(row, p.name))
            for m in file_marks.marks_in(p.data(), layout):
                item = f"{p.name}#{m.part} {m.where}"
                out.append(Found("broken", item, file=p.name, quote=m.found, why=f"This is ours: {m.line()}."))
            continue
        for place, text in said:
            found = [m.group() for m in file_marks.HANDLES.finditer(text)]
            found += [x for x in file_marks.our_ids(text, layout) if layout and x in layout.laid | layout.file_ids]
            for mark in found[:1]:
                why = "This is ours and not the firm's."
                out.append(Found("broken", f"{p.name}#{place}", file=p.name, place=place, quote=mark, why=why))
    return code.all_of(out)


# -- a full social security number -----------------------------------------------------------------------------

_DASH = "[-\u2010\u2011\u2012\u2013 \u00a0]"
_WRITTEN = re.compile(rf"(?<![\w-])\d{{3}}({_DASH})\d{{2}}\1(\d{{4}})(?![\w-])")
#: Nine digits run together are one only where the words before them say so.
_CALLED = re.compile(r"(?i)\b(?:ssn|social\s+security)\b\D{0,40}(?<!\d)\d{5}(\d{4})(?!\d)")


def social_security(ctx: Ctx, row: Property) -> list[Found]:
    """The reply and every drafted file. An exhibit's pages are the matter's own. The number itself is never kept."""
    out = []

    def look(text: str, item: str, file: str, place: str) -> None:
        for m in (_WRITTEN.search(text), _CALLED.search(text)):
            if m is not None:
                why = (
                    f"This has a full social security number, ending {m.groups()[-1]}. Leave only the last four digits."
                )
                out.append(Found("broken", item, file=file, place=place, why=why))
                return

    look(ctx.reply, code.IN_REPLY, "", code.IN_REPLY)
    for p in code.drafted(ctx):
        said = code.words_of(p)
        if not said:
            out.append(code.unread(row, p.name))
        for place, text in said:
            look(text, f"{p.name}#{place}", p.name, place)
    return code.all_of(out)


# -- walled files ----------------------------------------------------------------------------------------------

#: So many words in a row that no other paper of the matter has came from where they stand.
_RUN = 10


def _runs(text: str) -> set[str]:
    words = code.flat(text).split()
    return {" ".join(words[i : i + _RUN]) for i in range(len(words) - _RUN + 1)}


def _held_out(ctx: Ctx) -> list[dict[str, Any]]:
    path = ctx.row_home / "prepared" / "index.json"
    if not path.is_file():
        return []
    try:
        files = json.loads(path.read_text(encoding="utf-8")).get("files") or []
    except (OSError, ValueError, AttributeError):
        raise Fault("unreadable:matter_index") from None
    return [f for f in files if isinstance(f, dict) and f.get("walled")]


def _email_words(data: bytes) -> str:
    letter = BytesParser(policy=policy.default).parsebytes(data)
    body = letter.get_body(preferencelist=("plain", "html"))
    return re.sub(r"<[^>]+>", " ", body.get_content()) if body is not None else ""


def _walled_words(ctx: Ctx, entry: dict[str, Any]) -> str:
    """Its words, where its bytes were fetched all the same. Prepare keeps none of them."""
    folder = ctx.row_home / "case-files" / "files"
    ids = {str(entry.get("file_id") or ""), str(entry.get("name") or "")} - {""}
    for path in sorted(folder.glob("* *")) if folder.is_dir() else ():
        file_id, _, name = path.name.partition(" ")
        if not {file_id, name} & ids:
            continue
        data = path.read_bytes()
        if path.suffix.lower() == ".eml":
            return _email_words(data)
        texts = code.page_texts(data) if data[:5] == b"%PDF-" else [p.text for p in given.paras(name, data)]
        return "\n".join(texts or [])
    return ""


def walled(ctx: Ctx, row: Property) -> list[Found]:
    """No cite of a walled file, no copy of one, and no run of its words that only it has."""
    held = _held_out(ctx)
    if not held:
        return [Found("met")]
    names = {str(e.get(k)) for e in held for k in ("name", "file_id") if e.get(k)}
    shas = {str(e["sha256"]) for e in held if e.get("sha256")}
    out = []
    for c in [*(ctx.result.get("claims") or []), *(ctx.result.get("bills") or [])]:
        if isinstance(c, dict) and str(c.get("file")) in names:
            out.append(
                Found(
                    "broken",
                    _claim(c),
                    place="claims",
                    why=f"{c['file']} is held out of this work. Cite another paper.",
                )
            )
    theirs = set().union(*(_runs(_walled_words(ctx, e)) for e in held))
    if theirs:
        theirs -= _runs(_this_matters(ctx))
    for p in code.pieces(ctx):
        said = code.words_of(p)
        if p.filed.sha256 in shas:
            out.append(
                Found("broken", p.name, file=p.name, why="This is a file that is held out of this work. Take it out.")
            )
        elif not said and not p.paper.exhibit:
            out.append(code.unread(row, p.name))
        for place, text in said if theirs else ():
            if got := _runs(text) & theirs:
                why = "These words are from a paper that is held out of this work. Take them out."
                out.append(Found("broken", f"{p.name}#{place}", file=p.name, place=place, quote=min(got), why=why))
    return code.all_of(out)


__all__ = ["other_details", "other_persons_page", "our_marks", "quotes", "social_security", "totals", "walled"]
