"""Same-fact rows a model judges in small groups; code finds and verifies. $0 here.

After ``facts_merge.merge`` some rows still state one fact in two places
(a vital in triage and in the nursing note, a discharge destination, a dose)
under wording no word rule can safely join. Asking a model to group a whole
list loses facts, and isolated yes/no pairs judge worst; so code finds a few
candidates, a model judges a SMALL group, and code checks every answer.

1. ``groups``: candidates by code. Two rows of the visit are candidates when
   they share a category group (GROUP), the same ``neg`` and the same side
   words, share a strong token (a number key, or a content word that is not a
   WEAK word), do not both carry numbers that differ, and do not both carry a
   when that differs. Connected rows form a group; a group over CAP rows is cut
   by token overlap into groups of CAP or fewer; a lone row is dropped.
2. ``question``: the group as short ids with each row's clause, value and when,
   asking for the sets of ids that state THE SAME FACT (SYSTEM).
3. ``apply``: the answer is never trusted. A set is applied only when every id
   is in the group, no row is in an earlier set, and every pair passes
   ``verify``; otherwise the whole set is refused and counted. Applying keeps
   the fullest row with every citation (``facts_merge.combine``).
4. ``same_pass(rows, ask)``: all of it, with ``ask(system, user) -> str`` the
   injected model call; no groups, no calls.
"""

from __future__ import annotations

import json
from itertools import combinations
from typing import Any, Callable

from .facts_merge import LATERAL, Row, combine, numbers, reading, tokens, weak

#: The most rows one question shows the model.
CAP = 9
#: Categories that can state one fact between them.
GROUP = {
    "history": "story",
    "complaint": "story",
    "exam": "exam",
    "vital": "exam",
    "result": "finding",
    "impression": "finding",
    "medication": "care",
    "treatment": "care",
    "plan": "care",
}

SYSTEM = """You compare rows of medical facts taken from one medical visit.
Each row has a short id, a category, the fact, and sometimes a value and a time.
Some rows are the same fact printed in two places of the record, for example a
vital sign in the triage note and in the nursing note, or a dose on the order
and on the medication list.

Return the sets of ids whose rows state THE SAME FACT: the same finding, the
same value, the same time, and nothing in one row that the other lacks except
wording or a section label. Rows that are related but different are NOT the
same fact and stay apart: an order and its result, a symptom and its
diagnosis, two different instructions, two different procedures, two readings
at different times, a finding present and the same finding absent.

When unsure, leave the rows apart: a repeat is harmless, a merged pair loses a
fact. Answer with JSON only: a list of lists of ids, for example
[["R1", "R4"], ["R2", "R6", "R7"]]. Every list has two ids or more and no id
appears twice. If no rows are the same fact, answer []."""

Ask = Callable[[str, str], str]


def group_of(row: Row) -> str:
    return GROUP.get(row.cat, row.cat)


def nums(row: Row) -> frozenset[str]:
    return numbers(row.fact) | numbers(row.value)


def strong(row: Row) -> frozenset[str]:
    """A row's number keys and its content words that are not WEAK."""
    return nums(row) | frozenset(t for t in tokens(row.fact) if not weak(t))


def _when_fits(a: Row, b: Row) -> bool:
    wa, wb = reading(a.when, units=False), reading(b.when, units=False)
    return wa == wb or not any(wa) or not any(wb)


def _alike(a: Row, b: Row) -> bool:
    """The conditions candidates and verified pairs share."""
    return (
        group_of(a) == group_of(b)
        and a.neg == b.neg
        and tokens(a.fact) & LATERAL == tokens(b.fact) & LATERAL
        and _when_fits(a, b)
    )


def candidate(a: Row, b: Row) -> bool:
    na, nb = nums(a), nums(b)
    if na and nb and na != nb:
        return False
    return _alike(a, b) and bool(strong(a) & strong(b))


def verify(a: Row, b: Row) -> bool:
    """A pair the model called one fact that code accepts as one fact."""
    if not _alike(a, b):
        return False
    na, nb = nums(a), nums(b)
    if na == nb:
        return True
    if na and nb:
        return False
    bare, other = (a, b) if not na else (b, a)
    return tokens(bare.fact) <= tokens(other.fact)


def _components(rows: list[Row]) -> list[list[int]]:
    parent = list(range(len(rows)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in combinations(range(len(rows)), 2):
        if candidate(rows[i], rows[j]):
            parent[root(i)] = root(j)
    comps: dict[int, list[int]] = {}
    for i in range(len(rows)):
        comps.setdefault(root(i), []).append(i)
    return [c for c in comps.values() if len(c) > 1]


def _cut(rows: list[Row], comp: list[int]) -> list[list[int]]:
    """A component in groups of CAP or fewer, each round seeded by the row with
    the most candidates and filled by its candidates of most shared tokens."""
    left: list[int] = list(comp)
    out: list[list[int]] = []
    while len(left) > 1:
        links = {i: [j for j in left if j != i and candidate(rows[i], rows[j])] for i in left}
        seed = max(left, key=lambda i: (len(links[i]), -i))
        near = strong(rows[seed])
        ranked: list[int] = sorted(links[seed], key=lambda j: (-len(near & strong(rows[j])), j))
        mates = ranked[: CAP - 1]
        if mates:
            out.append(sorted([seed, *mates]))
        left = [i for i in left if i != seed and i not in mates]
    return out


def groups(rows: list[Row]) -> list[list[Row]]:
    """The candidate groups of `rows`, each of 2 to CAP rows, in input order."""
    out: list[list[Row]] = []
    for comp in _components(rows):
        parts = [comp] if len(comp) <= CAP else _cut(rows, comp)
        out.extend([rows[i] for i in part] for part in parts)
    return out


def _id(i: int) -> str:
    return f"R{i + 1}"


def question(group: list[Row]) -> str:
    """The user text for one group."""
    lines = []
    for i, r in enumerate(group):
        bits = [_id(i), r.cat, ("ABSENT: " if r.neg else "") + r.fact.strip()]
        bits += [f"value: {r.value.strip()}"] * bool(r.value.strip()) + [f"time: {r.when.strip()}"] * bool(
            r.when.strip()
        )
        lines.append(" | ".join(bits))
    return "Rows:\n" + "\n".join(lines) + "\n\nWhich ids state the same fact? JSON only."


def _sets(answer: str) -> list[Any] | None:
    try:
        data = json.loads((answer or "").strip().removeprefix("```json").removeprefix("```").removesuffix("```"))
    except (ValueError, TypeError):
        return None
    if isinstance(data, dict):
        data = data.get("same")
    return data if isinstance(data, list) else None


def _accept(item: Any, ids: dict[str, int], used: set[int], group: list[Row]) -> list[int] | None:
    if not isinstance(item, list) or len(item) < 2 or not all(isinstance(x, str) for x in item):
        return None
    picks = [ids.get(x.strip().upper()) for x in item]
    if any(p is None for p in picks):
        return None
    idx = [p for p in picks if p is not None]
    if len(set(idx)) != len(idx) or used & set(idx):
        return None
    if not all(verify(group[i], group[j]) for i, j in combinations(idx, 2)):
        return None
    return sorted(idx)


def apply(rows: list[Row], group: list[Row], answer_json: str) -> tuple[list[Row], dict[str, int]]:
    """`rows` with each verified set of `answer_json` merged into its fullest row."""
    stats = {"sets_applied": 0, "sets_refused": 0, "rows_merged": 0, "answers_unreadable": 0}
    sets = _sets(answer_json)
    if sets is None:
        stats["answers_unreadable"] = 1
        return list(rows), stats
    ids = {_id(i): i for i in range(len(group))}
    used: set[int] = set()
    out = list(rows)
    for item in sets:
        idx = _accept(item, ids, used, group)
        if idx is None:
            stats["sets_refused"] += 1
            continue
        used |= set(idx)
        where = [next(n for n, r in enumerate(out) if r is group[i]) for i in idx]
        merged = group[idx[0]]
        for i in idx[1:]:
            merged = combine(merged, group[i])
        first = min(where)
        out[first] = merged
        out = [r for n, r in enumerate(out) if n == first or n not in where]
        stats["sets_applied"] += 1
        stats["rows_merged"] += len(idx) - 1
    return out, stats


def same_pass(rows: list[Row], ask: Ask) -> tuple[list[Row], dict[str, int]]:
    """Every candidate group asked once and its verified answer applied."""
    gs = groups(rows)
    stats = {"groups": len(gs), "rows_in_groups": sum(map(len, gs)), "asks": 0}
    out = list(rows)
    for g in gs:
        stats["asks"] += 1
        out, s = apply(out, g, ask(SYSTEM, question(g)))
        for k, v in s.items():
            stats[k] = stats.get(k, 0) + v
    return out, stats


__all__ = ["CAP", "GROUP", "SYSTEM", "apply", "candidate", "groups", "question", "same_pass", "strong", "verify"]
