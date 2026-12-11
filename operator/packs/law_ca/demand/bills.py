"""The bills a demand totals: two independent reads of each batch, and code admits an amount only where both
agree.

Each read writes bills.json for its batch of the matter's documents: every charge a bill shows (provider,
dates of service, amount, the file and page it is on) and every provider any document names. Neither read
sees the other. Code matches a charge by its file, its provider (case and punctuation aside) and its first
date of service; an amount both reads give for that charge is admitted, cited at the page those two agreeing
rows name and never another row's, and the total is code's sum of admitted amounts. One provider's bill in one
file that one read gives as line items and the other as fewer charges is agreed when the sums are equal, and
admitted with the line detail: two reads at different granularity are not a dispute. A charge only one read found, or one the reads give different amounts for, is kept as a
row with no amount: the letter shows it as a highlighted blank and the attorney's note says so. A read that
names a file it was not given is held to nothing it says about that file.

The documents are read in batches, grouped by folder (a provider's records share one) and packed in order to
at most :data:`BATCH_DOCS` documents, as the old lane's gap audit batched them (jobs/demand/gapaudit.py).
"""

from __future__ import annotations

import re
from typing import Any

#: Documents per read, as the old lane's gap audit (jobs/demand/gapaudit.py BATCH_DOCS).
BATCH_DOCS = 30
#: The file each read writes.
FILE = "bills.json"
_AMOUNT = re.compile(r"^\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$")


class Unusable(ValueError):
    """A read's bills.json that is not the shape asked for."""


def batches(docs: list[dict[str, Any]], size: int = BATCH_DOCS) -> list[list[dict[str, Any]]]:
    """Folders whole, in order, packed to at most ``size`` documents; a folder larger than ``size`` is cut
    into pieces of ``size``."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for d in docs:
        groups.setdefault(str(d.get("folder") or ""), []).append(d)
    out: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for group in groups.values():
        pieces = [group[i : i + size] for i in range(0, len(group), size)]
        for piece in pieces:
            if cur and len(cur) + len(piece) > size:
                out.append(cur)
                cur = []
            cur = cur + piece
    if cur:
        out.append(cur)
    return out


def cents(raw: Any) -> int | None:
    """An amount in cents: "$1,234.56", "1234.5", or a number of dollars; None for anything else."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return round(raw * 100) if raw >= 0 else None
    found = _AMOUNT.match(str(raw or "").strip())
    if not found:
        return None
    dollars = int(found.group(1).replace(",", ""))
    part = (found.group(2) or "").ljust(2, "0")
    return dollars * 100 + int(part or 0)


def money(amount: int) -> str:
    """``$1,234.56``: dollars with the cents always written, as a demand's table writes a charge."""
    dollars, rest = divmod(int(amount), 100)
    return f"${dollars:,}.{rest:02d}"


def fold(name: Any) -> str:
    """A name compared case and punctuation aside."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).split())


def _text(value: Any) -> str:
    return " ".join(str(value).split()) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def parse(raw: Any, files: set[str]) -> dict[str, Any]:
    """One read's bills.json held to its shape; a row for a file the read was not given is dropped."""
    if not isinstance(raw, dict) or not isinstance(raw.get("bills"), list):
        raise Unusable("bills.json has no list of bills")
    rows = []
    for r in raw["bills"]:
        if not isinstance(r, dict):
            raise Unusable("a bill is not an object")
        provider, file = _text(r.get("provider")), _text(r.get("file"))
        if not provider or file not in files:
            continue
        page = r.get("page") if type(r.get("page")) is int else None
        rows.append(
            {"provider": provider, "from": _text(r.get("from")), "to": _text(r.get("to")),
             "file": file, "page": page, "amount": cents(r.get("amount"))}
        )  # fmt: skip
    given = raw.get("providers")
    named: list[Any] = given if isinstance(given, list) else []
    providers = [
        {"name": _text(p.get("name")), "file": _text(p.get("file"))}
        for p in named
        if isinstance(p, dict) and _text(p.get("name")) and _text(p.get("file")) in files
    ]
    return {"bills": rows, "providers": providers}


def _key(row: dict[str, Any]) -> tuple[str, str, str]:
    return (row["file"], fold(row["provider"]), fold(row["from"]))


def _bill(row: dict[str, Any]) -> tuple[str, str]:
    """One provider's bill in one file: what a read's line items and another read's total are compared over."""
    return (row["file"], fold(row["provider"]))


def _page(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> int | None:
    """The page an agreed charge is cited at: one both agreeing rows name, else the first read's agreeing row's.
    Never another row's page (a summary page of the same charge at another amount is not where it was read)."""
    common = [p for p in (r["page"] for r in a) if p is not None and p in {r["page"] for r in b}]
    return common[0] if common else next((r["page"] for r in a if r["page"] is not None), None)


def _matched(
    k_rows: tuple[list[dict[str, Any]], list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[list[dict[str, Any]]]]:
    """One charge's rows from each read: each amount both give, as many times as both give it, at the page those
    agreeing rows name; and what each read has left over (``[first's, second's]``)."""
    a_rows, b_rows = k_rows
    a_left, b_left, out = list(a_rows), list(b_rows), []
    for value in sorted(
        {r["amount"] for r in a_rows} & {r["amount"] for r in b_rows}, key=lambda v: (v is None, v or 0)
    ):
        a_v = [r for r in a_left if r["amount"] == value]
        b_v = [r for r in b_left if r["amount"] == value]
        for i in range(min(len(a_v), len(b_v))):
            base = {key: a_v[i][key] for key in ("provider", "from", "to", "file")}
            out.append({**base, "page": _page([a_v[i]], [b_v[i]]), "amount": value, "agreed": value is not None})
            a_left.remove(a_v[i])
            b_left.remove(b_v[i])
    return out, [a_left, b_left]


def _reconciled(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """One bill's charges the reads gave at different detail: one read's line items whose amounts sum to the
    other read's (fewer) charges. Equal sums are agreement, and the bill is admitted with the line detail, each
    line at the page its own read gave. None when they do not reconcile."""
    if not a or not b or len(a) == len(b) or any(r["amount"] is None for r in (*a, *b)):
        return None
    if sum(r["amount"] for r in a) != sum(r["amount"] for r in b):
        return None
    detail = a if len(a) > len(b) else b
    return [{**{key: r[key] for key in ("provider", "from", "to", "file", "page")}, "amount": r["amount"],
             "agreed": True, "reconciled": True} for r in detail]  # fmt: skip


def agree(first: list[dict[str, Any]], second: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every charge either read found, in the first read's order then the second's: its amount where both reads
    give the same amount for it, cited at the page those agreeing rows name; else None with what each read said
    (``said``). A bill one read gives as line items and the other as fewer charges with the same sum is agreed,
    with the line detail (``_reconciled``)."""
    order: list[tuple[str, str, str]] = []
    by_key: dict[tuple[str, str, str], tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}
    for side, read in enumerate((first, second)):
        for r in read:
            k = _key(r)
            if k not in by_key:
                order.append(k)
                by_key[k] = ([], [])
            by_key[k][side].append(r)
    agreed: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    left: dict[tuple[str, str], list[list[dict[str, Any]]]] = {}
    for k in order:
        agreed[k], rest = _matched(by_key[k])
        pool = left.setdefault(k[:2], [[], []])
        pool[0] += rest[0]
        pool[1] += rest[1]
    whole = {bill: _reconciled(*pool) for bill, pool in left.items()}
    out: list[dict[str, Any]] = []
    placed: set[tuple[str, str]] = set()
    for k in order:
        out += agreed[k]
        bill = k[:2]
        lines = whole[bill]
        if lines is not None:
            if bill not in placed:
                out += lines
                placed.add(bill)
            continue
        a_rest = [r for r in left[bill][0] if _key(r) == k]
        b_rest = [r for r in left[bill][1] if _key(r) == k]
        if a_rest or b_rest:
            base = {key: (a_rest or b_rest)[0][key] for key in ("provider", "from", "to", "file", "page")}
            said = sorted({money(r["amount"]) for r in (*a_rest, *b_rest) if r["amount"] is not None})
            out.append({**base, "amount": None, "agreed": False, "said": said})
    return out


def admitted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["agreed"]]


def total(rows: list[dict[str, Any]]) -> int:
    """Code's total: the sum of the admitted amounts, nothing else."""
    return sum(int(r["amount"]) for r in admitted(rows))


def disputed_amounts(rows: list[dict[str, Any]]) -> set[int]:
    """Every amount a read gave for a charge that was not admitted at that amount."""
    out = set()
    for r in rows:
        for said in r.get("said") or []:
            value = cents(said)
            if value is not None:
                out.add(value)
    return out


def table(rows: list[dict[str, Any]]) -> list[str]:
    """The bills as the drafter is handed them: one line a charge, the admitted total last. A charge with no
    admitted amount says so, for a highlighted blank in the letter."""
    lines = ["Provider | Dates of service | Billed | Source"]
    for r in rows:
        dates = r["from"] + (f" to {r['to']}" if r["to"] and r["to"] != r["from"] else "")
        amount = money(r["amount"]) if r["agreed"] else "(no admitted amount: leave a highlighted blank)"
        where = r["file"] + (f", page {r['page']}" if r["page"] else "")
        lines.append(f"{r['provider']} | {dates} | {amount} | {where}")
    lines.append(f"TOTAL | | {money(total(rows))} |")
    return lines
