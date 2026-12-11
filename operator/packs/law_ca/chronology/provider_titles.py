"""An exhibit's title, chosen by code from the records alone (moved from provider_groups.py on 2026-12-11 so
that module stays under the 500-line ceiling; the code is unchanged).

``titles`` is the rule; ``_words`` and ``_printed`` are the printed-name test every check of the group step uses.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping

from records_contract import exhibits as EX
from records_contract import providers as PR


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").casefold()))


def _printed(text: str, evidence: str) -> bool:
    want = _words(evidence)
    return len(want) >= 4 and f" {want} " in f" {_words(text)} "


def _casing(name: str, texts: list[str]) -> str:
    """``name`` as its pages most often print it (its words in order, punctuation between them aside), then by
    spelling; the name itself where no page prints it."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    if not words:
        return name
    pattern = re.compile(
        r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9\n]+".join(map(re.escape, words)) + r"(?![A-Za-z0-9])", re.IGNORECASE
    )
    seen: dict[str, int] = {}
    for t in texts:
        for m in pattern.finditer(t):
            k = " ".join(m.group(0).split())
            seen[k] = seen.get(k, 0) + 1
    return min(seen, key=lambda k: (-seen[k], k)) if seen else name


def _norm_pages(texts: list[str]) -> list[str]:
    return [f" {_words(t)} " for t in texts]


def _on(name: str, pages: list[str]) -> int:
    """How many of ``pages`` (normalized, ``_norm_pages``) print ``name``: its words in order, whitespace, case and
    punctuation folded; a name under four letters never counts (``_printed``)."""
    want = _words(name)
    return sum(1 for t in pages if f" {want} " in t) if len(want) >= 4 else 0


def _ranked(
    files: list[str],
    first: dict[str, str],
    shut: set[str],
    pool: dict[str, int],
    page_count: dict[str, int],
    pages: dict[str, list[str]],
    clinical: Callable[[str], str],
) -> list[str]:
    """An exhibit's possible titles, best first (``titles``): names printed on every member file, by the pages
    printing them; then member code names by the pages they cover. Empty: nothing safe and printed."""
    # Every shut and refused name is compared folded (whitespace, case, punctuation): "Name." is "Name".
    closed = {_words(n) for n in shut}
    members: dict[str, list[str]] = {}
    for f in files:
        n = first[f]
        if _words(n) not in closed and n != EX.UNATTRIBUTED and not PR.PLACEHOLDER.search(n):
            members.setdefault(n, []).append(f)
    # A member's code name no clinical page of its own files prints was refused as not printed: it titles nothing.
    refused = {n for n, fs in members.items() if not any(_printed(clinical(f), n) for f in fs)}
    members = {n: fs for n, fs in members.items() if n not in refused}
    closed |= {_words(n) for n in refused}
    support = {_words(n): 0 for n in [*pool, *members]}
    for n, k in pool.items():
        support[_words(n)] += k
    # No member: the bundle's files are code's unattributed ones, and a name printed on every one may title it.
    mine = [f for fs in members.values() for f in fs] or list(files)
    norm = {f: _norm_pages(pages[f]) for f in mine}
    out: list[str] = []
    if len(members) != 1:
        on: dict[str, int] = {}
        for c in sorted(set(pool) | set(members)):
            if _words(c) in closed or c == EX.UNATTRIBUTED or PR.PLACEHOLDER.search(c):
                continue
            per = [_on(c, norm[f]) for f in mine]
            if all(per):
                on[c] = sum(per)
        # A shorter form inside a fuller one printed on every member file stands for it, never against it
        # (a system's short name inside its full name): it is printed wherever the fuller one is, so it would win by
        # count whenever some run's agent happened to propose it.
        whole = {c: f" {_words(c)} " for c in on}
        on = {c: k for c, k in on.items() if not any(w != whole[c] and whole[c] in w for w in whole.values())}
        # A tie in printed pages goes to the name more sources gave (code's first pass, the visits and labels it
        # read, the page heads, the agent): a fixed rule that a stray header read once can never win.
        for c in sorted(on, key=lambda c: (-on[c], -support[_words(c)], _words(c), c)):
            out.append(_casing(c, [t for f in mine for t in pages[f]]))
    by_pages = sorted(members, key=lambda n: (-sum(page_count.get(f, 0) for f in members[n]), n))
    return list(dict.fromkeys([*out, *by_pages]))


def titles(
    final: dict[str, str],
    first: dict[str, str],
    shut: set[str],
    pool: Iterable[str] | Mapping[str, int],
    page_count: dict[str, int],
    page_texts: Callable[[str], list[str]],
    clinical: Callable[[str], str] | None = None,
) -> dict[str, str]:
    """Every exhibit's title, decided by code from the records alone, so the same records always give the same
    titles whatever the agent proposed: the agent never sets a title (2026-12-10, rerun 9: 201146 exhibit 1 came
    out under the system's name in one run and the hospital's in another, and 202924's under a department's).

    ``pool``: every name the job saw that may title an exhibit (code's first-pass names, the providers and page
    labels code read, the names the agent proposed, never one refused as not printed or as a stamp), each a
    candidate for every exhibit, a mapping giving how many sources gave each; code takes one only where its own search finds it printed on every member file
    (``page_texts``: every page of the file read, its cover too; rerun 10: a therapist's name printed on all three
    of her files was in no visit row). An exhibit's members are its files' code names that may title one: never
    ``shut`` (the client's name, a form's title, a copy vendor's stamp), Unattributed or a placeholder, and never
    a name no clinical page (``clinical``) of its own files prints (201143: four unattributed files were titled
    with a name refused as not printed). Every comparison with a shut name is folded. Then:

    1. a merge of several members takes the candidate printed on every member file that is printed on the most
       of their pages, then the one more sources gave, in the casing the pages most often print it, then by name;
    2. failing that, or for one member, the member code name covering the most pages, then by name;
    3. an exhibit with no member (code's unattributed files) takes the candidate printed on every one of its
       files, as rule 1 picks; else "Unattributed Records".

    Two exhibits never share a title: the later (exhibits in order of size, then of their first file) takes its
    next title; one with none left joins the exhibit of its best title."""
    weights = dict(pool) if isinstance(pool, Mapping) else dict.fromkeys(pool, 1)
    names = {str(n): int(k) for n, k in weights.items() if str(n).strip()}
    seen = clinical or (lambda f: "\n".join(page_texts(f)))
    groups: dict[str, list[str]] = {}
    for f, name in final.items():
        groups.setdefault(name, []).append(f)
    pages = {f: page_texts(f) for f in final}
    out = dict(final)
    used: set[str] = set()
    for files in sorted(groups.values(), key=lambda fs: (-len(fs), min(fs))):
        ranked = _ranked(files, first, shut, names, page_count, pages, seen)
        if not ranked:
            out.update(dict.fromkeys(files, EX.UNATTRIBUTED))
            continue
        pick = next((n for n in ranked if n not in used), ranked[0])
        used.add(pick)
        out.update(dict.fromkeys(files, pick))
    return out


__all__ = ["titles"]
