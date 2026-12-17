"""Citations and values, checked by code against the pages themselves.

Every row of the chronology names the kept entries it is written from; its citations are those entries'
pages, and its Source cell is written by code from them, so a row cannot cite a page no entry read. A row
with no entry, an entry code does not hold, entries that are not one allowed merge, or a page that is not
in the records or not the client's, is a missing or impossible citation: the only finding that holds the
job.

The two values a lawyer relies on most, every row's visit date and every billing amount, are confirmed
against the page IMAGE, whether or not the page has a text layer: the image is the page itself, and a text
layer can misprint (a real chronology waited four hours on one, 2026-12-07). The value stands only when the
image read shows it. Written and text agreeing against the image (a reader that copied a misprint), text
and image agreeing against the writer, or all three differing: the row is marked in the chronology itself
as not confirmed against its page, the value as written kept and listed in the review notes. A value is
never replaced by code: a page holds many dates (a birth date, a statement date), so code cannot tell
which one the row meant.

Any other number the summary states (a dose, an age, a range of motion) is checked against the text
layer only; on a page with no text layer it was read from the image the first time, so the image read
here is the second, independent one. Either way, not found is marked the same.

Any other date the summary states (``stated_date``: an MRI's date in a follow-up note, a date of injury) is
not the row's visit date, so it is never held to the page's date of service: it stands when its page prints it,
on the text layer or among the dates of any kind the image read saw (a real chronology marked 89 such dates not
confirmed, 2026-12-16).
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology import values
from packs.law_ca.chronology.pages import key


def source_text(cites: list[dict[str, Any]]) -> str:
    """The Source cell: each file once, in citation order, with its pages (p. 3; pp. 1-2; pp. 1, 3, 5-6)."""
    order: dict[str, set[int]] = {}
    for c in cites:
        order.setdefault(c["file"], set()).add(int(c["page"]))
    parts = []
    for file, pages in order.items():
        runs: list[list[int]] = []
        for p in sorted(pages):
            if runs and p == runs[-1][-1] + 1:
                runs[-1].append(p)
            else:
                runs.append([p])
        said = ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)
        parts.append(f"{file} {'p.' if len(pages) == 1 else 'pp.'} {said}")
    return "; ".join(parts)


def _union(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for e in entries:
        out += [c for c in e["cites"] if c not in out]
    return out


def row_cites(
    row: dict[str, Any], held: dict[str, dict[str, Any]], groups: list[list[str]], client_pages: set[str]
) -> tuple[list[dict[str, Any]], str | None]:
    """A row's citations, or the code of why it has none it can stand on."""
    ids = row.get("entries")
    if not isinstance(ids, list) or not ids:
        return [], "citation_missing"
    if any(not isinstance(i, str) or i not in held for i in ids):
        return [], "citation_impossible"
    if len(set(ids)) > 1 and not any(set(ids) <= set(g) for g in groups):
        return [], "citation_impossible"  # entries the merge rule did not join
    cites = _union([held[i] for i in ids])
    if not cites:
        return [], "citation_missing"
    if any(key(c["file"], c["page"]) not in client_pages for c in cites):
        return [], "citation_impossible"
    return cites, None


#: The values confirmed against the page image on every page, text layer or not.
ON_THE_IMAGE = ("date", "amount")


#: A date the summary states that is not the row's visit date: confirmed by the page printing it, whatever kind.
STATED_DATE = "stated_date"


def needs_image(field: str, has_text: bool) -> bool:
    """Whether a value is confirmed on the page image: a visit date or an amount, or any value of a page
    with no text layer."""
    return field in ON_THE_IMAGE or not has_text


def judge(field: str, written: Any, has_text: bool, text_values: set[Any], image: set[Any] | None) -> dict[str, Any]:
    """One value's outcome: ``{"outcome": "stands"|"unconfirmed", "value", "image_reads"}``.

    ``image`` is what the image read saw, given exactly when ``needs_image`` says; None (no read) or an
    empty read never confirms an image-checked value.
    """
    reads = 0 if image is None else 1
    if needs_image(field, has_text):
        ok = written is not None and image is not None and written in image
    else:
        ok = written is not None and written in text_values
    return {"outcome": "stands" if ok else "unconfirmed", "value": written, "image_reads": reads}


def date_page(cites: list[dict[str, Any]], written: str | None, texts: dict[str, str | None]) -> dict[str, Any]:
    """The page a row's date is checked on: the first cited page whose text holds it, else the first cite."""
    for c in cites:
        words = texts.get(key(c["file"], c["page"]))
        if written is not None and words is not None and written in values.dates_in(words):
            return c
    return cites[0]


def on_text(field: str, words: str | None) -> set[Any]:
    """A field's values on a page's text layer: dates as ISO, numbers as number_of, amounts in cents."""
    if words is None:
        return set()
    reader = {"date": values.dates_in, STATED_DATE: values.dates_in, "number": values.numbers_in,
              "amount": values.amounts_in}[field]  # fmt: skip
    return set(reader(words))


#: The kinds of date and amount an image read labels that are NOT what a row or a billing line states:
#: a row's date matching one of these is marked, with code's sentence naming the kind.
OTHER_DATE_KINDS = ("birth", "injury", "next_appointment", "printed", "statement", "other")
OTHER_AMOUNT_KINDS = ("payment", "adjustment", "balance", "other")


def _cents(raw: Any) -> int | None:
    text = str(raw) if isinstance(raw, (str, int)) and not isinstance(raw, bool) else ""
    return values.cents_of(text if "." in text else text + ".00") if text else None


def _labelled(seen: dict[str, Any], key: str) -> list[dict[str, Any]]:
    got = seen.get(key)
    return [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []


def service_dates(seen: dict[str, Any]) -> set[str]:
    """The dates an image read labels as the page's date of service (visit, encounter, admission, exam...)."""
    return {d for x in _labelled(seen, "service_dates") if (d := values.date_of(x.get("date")))}


def other_dates(seen: dict[str, Any]) -> dict[str, str]:
    """Every other date the read saw, ISO date -> its kind (birth, injury, next appointment...)."""
    out: dict[str, str] = {}
    for x in _labelled(seen, "other_dates"):
        when = values.date_of(x.get("date"))
        if when is not None:
            out.setdefault(when, x["kind"] if x.get("kind") in OTHER_DATE_KINDS else "other")
    return out


def charges(seen: dict[str, Any]) -> list[tuple[int, str | None]]:
    """The amounts the read labels as a charge (billed for a line), each with that line's date if printed."""
    out = []
    for x in _labelled(seen, "charges"):
        cents = _cents(x.get("amount"))
        if cents is not None:
            out.append((cents, values.date_of(x.get("date"))))
    return out


def other_amounts(seen: dict[str, Any]) -> dict[int, str]:
    """Every other amount the read saw, cents -> its kind (payment, adjustment, balance)."""
    out: dict[int, str] = {}
    for x in _labelled(seen, "other_amounts"):
        cents = _cents(x.get("amount"))
        if cents is not None:
            out.setdefault(cents, x["kind"] if x.get("kind") in OTHER_AMOUNT_KINDS else "other")
    return out


def judge_seen(
    field: str, written: Any, has_text: bool, text_values: set[Any], seen: dict[str, Any] | None, line_date: Any = None
) -> dict[str, Any]:
    """One value's outcome against the page: a date only against the dates of service the image shows, an
    amount only against a charge (of the line's own date when both are printed); any other number as
    judge() does; a date the summary states (``STATED_DATE``) against every date the page prints, its text layer's
    or any the image read saw. ``matched`` names the other kind of date or amount it equals, when it equals one."""
    if field == STATED_DATE:
        printed = text_values | (service_dates(seen) | set(other_dates(seen)) if seen else set())
        ok = written is not None and written in printed
        return {"outcome": "stands" if ok else "unconfirmed", "value": written, "image_reads": 0 if seen is None else 1}
    if seen is None or field not in ("date", "amount"):
        numbers = {n for raw in _strs((seen or {}).get("numbers")) if (n := values.number_of(raw))}
        return judge(field, written, has_text, text_values, None if seen is None else numbers)
    if field == "date":
        ok = written is not None and written in service_dates(seen)
        matched = None if ok or written is None else other_dates(seen).get(written)
    else:
        listed = charges(seen)
        ok = any(c == written and (d is None or line_date is None or d == line_date) for c, d in listed)
        matched = None if ok else other_amounts(seen).get(written)
        # The page lists this amount as a charge at some date: a balance or payment of the same amount does not
        # make it one; it stays a charge (the worksheet totals it), marked unconfirmed.
        charged = any(c == written for c, _ in listed)
    out = {"outcome": "stands" if ok else "unconfirmed", "value": written, "image_reads": 1}
    if field == "amount" and matched and charged:
        out["charged"] = True
    return {**out, "matched": matched} if matched else out


def _strs(value: Any) -> list[str]:
    return (
        [str(x) for x in value if isinstance(x, (str, int)) and not isinstance(x, bool)]
        if isinstance(value, list)
        else []
    )
