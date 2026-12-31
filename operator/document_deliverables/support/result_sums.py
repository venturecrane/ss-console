"""The sums a demand's letter may state beyond single bills (result_check, CHECK): one file's admitted bills added
up, and the totals and balances a lead declares in result.json ``sums``, which code adds up itself."""

from __future__ import annotations

from typing import Any

from packs.law_ca.demand import bills as demand_bills
from document_deliverables.support import result_sweep as rs

#: result.json's declared sums of listed bills (``sum_findings``), and the finding on one that does not hold.
#: ``paid``: the bills a sum that holds takes off, payments rather than charges: never in code's total of the charges.
SUMS, SUM_NOT_ADMITTED, PAID = "sums", "sum_not_admitted", "paid"


def file_sums(bill_list: list[dict[str, Any]]) -> set[int]:
    """Each file's admitted bills added up, in cents, where the file holds more than one: a provider's ledger whose
    pages each print a charge has its total in the letter. By the file each bill was checked on, never the lead's
    own label, and never another subset."""
    by_file: dict[str, list[int]] = {}
    for b in bill_list:
        if c := rs.cents("$" + str(b["amount"]).lstrip("$")):
            by_file.setdefault(str(b["file"]), []).append(min(c))
    return {sum(v) for v in by_file.values() if len(v) > 1}


def sum_findings(
    result: dict[str, Any], passed: list[Any]
) -> tuple[list[dict[str, Any]], list[int], list[dict[str, Any]]]:
    """result.json ``sums``: ``[{"amount", "add": [bill places], "less": [bill places]}]``, each a sum the letter
    works out from listed bills (one provider's charges across files, charges less payments): (findings, the
    amounts admitted, in cents, the bills a sum that holds takes off). WHY (2026-12-17): only one file's bills or all
    of them added up were admitted, so a counter-demand's honest balance was refused run after run. Admitted only
    when every place names a bill that passed its cite check, none twice, and the amount is exactly the added less
    the taken off; else ``sum_not_admitted`` with what is wrong, never admitted."""
    sums = result.get(SUMS)
    if sums is None:
        return [], [], []
    if not isinstance(sums, list):
        return [{"code": "sums_malformed"}], [], []
    listed = result.get("bills")
    bill_list: list[Any] = listed if isinstance(listed, list) else []
    good = {i for i, b in enumerate(bill_list) if any(b is p for p in passed)}
    out, admitted, paid = [], [], []
    for n, s in enumerate(sums):
        say = _sum_wrong(s, bill_list, good)
        if say is None:
            admitted.append(min(rs.cents("$" + str(s["amount"]).lstrip("$"))))
            paid += [bill_list[i] for i in s.get("less", []) if not any(bill_list[i] is p for p in paid)]
        else:
            out.append({"code": SUM_NOT_ADMITTED, "sum": n, "say": say})
    return out, admitted, paid


def _sum_wrong(s: Any, bill_list: list[Any], good: set[int]) -> str | None:
    """What is wrong with one declared sum, or None when it holds."""
    if not isinstance(s, dict) or not isinstance(s.get("amount"), str):
        return 'A sum needs "amount" as text and "add" (and "less" if any) as lists of places in bills.'
    places = [s.get("add", []), s.get("less", [])]
    if not all(isinstance(p, list) and all(type(i) is int for i in p) for p in places) or not places[0]:
        return 'A sum\'s "add" must list at least one bill, by its place in bills (from 0), and "less" only places.'
    every = [*places[0], *places[1]]
    if len(set(every)) != len(every):
        return "A sum names a bill more than once."
    if bad := [i for i in every if i not in good]:
        return f"A sum names bills {bad}, which are not bills that passed their check."
    amount = rs.cents("$" + s["amount"].lstrip("$"))
    if len(amount) != 1:
        return f'A sum\'s amount "{s["amount"]}" is not one dollar amount.'
    cents = [[min(rs.cents("$" + str(bill_list[i]["amount"]).lstrip("$"))) for i in p] for p in places]
    worked = sum(cents[0]) - sum(cents[1])
    if min(amount) != worked:
        return f"A sum says {s['amount']} but its bills come to {demand_bills.money(worked)}."
    return None


__all__ = ["PAID", "SUMS", "SUM_NOT_ADMITTED", "file_sums", "sum_findings"]
