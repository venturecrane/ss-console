"""Which provider each exhibited file is: code's cheap first pass, then the reading agent's groups, each
checked against the pages by code before it is used (the ``group`` step).

Grouping providers is judgment (2026-12-10: on three real matters a code-only merge left seven splits of six
kinds, initials against a spelled-out name, an image-only sub-brand, system against facility level, a subset
name, a form title taken for the provider, an OCR-garbled name, and made one wrong join on a system-wide
phone line). Code keeps the cases it can decide alone (``code_providers``: the old route's naming,
records_contract.providers, and the exact and same-name merges of provider_merge.py), and one agent run,
inside the step's own ceiling, proposes the groups: for each group its canonical name, and for each member
file the provider as printed and the evidence it saw, each a page number and the exact string printed there
(letterhead, address, NPI, a treating physician, the name spelled out against its initials). It is shown the
firm's own exhibit lists (its Library examples, and on an update the delivered chronology's) and groups at the
level they use, system or facility; never at a level of our own.

Code then checks every group (``checked``):

* every evidence string must be printed on the cited page of that file (its text layer, or the transcription
  the labels step made of an image-only page);
* a group whose members share nothing but a phone number that is printed on another provider's pages too is a
  system line, refused;
* a group of files code's first pass already holds together needs no more evidence;
* a refused group splits back into its members as code's first pass had them.

And it holds the job (``provider_name_unsafe``) before any exhibit is named when a provider name the job would
use contains the client's name, or is a form's title (an authorization, a release of information, a request
for records, a subpoena, a HIPAA form): an exhibit title is read by people outside the firm.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, pages
from packs.law_ca.chronology import compose_check as CC
from packs.law_ca.chronology import provider_merge as PM
from packs.law_ca.chronology import letterhead as LH
from records_contract import exhibits as EX
from records_contract import providers as PR
from workrunner.api import Ctx, Done, NeedHelp, Outcome

#: The step's one agent run: the provider groups of the job's exhibited files, with their printed evidence.
GROUP_CEILING_MICROS = 3_000_000
GROUP_TIMEOUT_S = 1800
#: What the run is shown of each file: this many of its cited pages, each cut to this many characters.
SHOWN_PAGES, SHOWN_CHARS = 2, 1200
#: The hold of a provider name that holds the client's name or a form's title (kind.toml [stops]).
UNSAFE = "provider_name_unsafe"
#: The hold of a provider name printed only on a file's cover or certification pages (kind.toml [stops]).
NOT_CLINICAL = "provider_name_not_clinical"
#: The hold of an exhibit title that is a records custodian's or copy vendor's name (kind.toml [stops]).
VENDOR = "provider_name_vendor"
#: A name is a stamp, not a provider, when it is printed on at least this share of the pages of files code's
#: first pass puts under at least VENDOR_GROUPS different providers other than its own.
STAMP_SHARE, VENDOR_GROUPS = 0.25, 2
#: Form titles that are never a provider (a request's or a release's own paper).
FORM_TITLE = re.compile(
    r"(?i)\b(authori[sz]ation|release of (?:medical )?information|request for (?:medical )?records|"
    r"records? request|subpoena|hipaa|custodian of records|consent (?:form|to release)|declaration of custodian)\b"
)
_PHONE_ONLY = re.compile(r"^\D*(\d{3})\D*(\d{3})\D*(\d{4})\D*$")


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").casefold()))


def _by_file_name(file: str, known: list[str], canon: PR.Canon) -> str | None:
    """A file no visit names a provider for, by its own name: a brand of an alias table in it (the old route's
    rule for a file with no index row), else the one known provider all of whose words it carries."""
    hit = canon.brand(file)
    if hit:
        return hit
    have = set(_words(file).split())
    fits = [
        (len(set(_words(k).split())), k) for k in known if set(_words(k).split()) and set(_words(k).split()) <= have
    ]
    return max(fits)[1] if fits else None


def code_providers(
    rows: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    canon: PR.Canon | None = None,
    text_of: Callable[[str], str] | None = None,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Code's first pass: each cited file's provider, and the merges it made. A file's provider is voted from
    the visits that cite it by the old route's rules (records_contract.providers); names equal but for case
    are one; names of one provider merge on the pages' evidence (provider_merge.py); a file no visit names goes
    by its own name, else to ``Unattributed Records``."""
    canon = canon or PR.Canon()
    by_id = {e["id"]: e for e in entries if e.get("id")}
    cited = list(dict.fromkeys(str(c["file"]) for row in rows for c in row["cites"]))
    voters: dict[str, list[str]] = {}
    for e in entries:
        for f in dict.fromkeys(str(c["file"]) for c in e.get("cites") or []):
            voters.setdefault(f, []).append(e["id"])
    for row in rows:
        for f in dict.fromkeys(str(c["file"]) for c in row["cites"]):
            voters.setdefault(f, []).extend(i for i in row.get("entries") or [] if i not in voters[f])
    provider: dict[str, str | None] = {}
    for f in cited:
        votes = [str((by_id.get(i) or {}).get("provider") or "").strip() for i in voters.get(f, [])]
        votes = [v for v in votes if v and not PR.PLACEHOLDER.search(v)]
        provider[f] = canon(PR.lane_name(votes, canon)) if votes else None
    spelled: dict[str, str] = {}
    for f, p in provider.items():
        if p:
            provider[f] = spelled.setdefault(p.casefold(), p)
    files_of: dict[str, list[str]] = {}
    for f, p in provider.items():
        if p:
            files_of.setdefault(p, []).append(f)
    into, merged = PM.merges(list(files_of), files_of, text_of)
    out: dict[str, str] = {f: into[p] for f, p in provider.items() if p}
    known = sorted(set(out.values()))
    for f, p in provider.items():
        if p is None:
            out[f] = _by_file_name(f, known, canon) or EX.UNATTRIBUTED
    return out, merged


def unsafe_names(names: list[str], client: list[str]) -> list[str]:
    """The provider names a job may not use: one holding a client's first or last name, or a form's title."""
    parts = {w for n in client for w in re.findall(r"[a-z]+", n.casefold()) if len(w) >= 2}
    out = []
    for name in dict.fromkeys(names):
        said = set(re.findall(r"[a-z]+", name.casefold()))
        if said & parts or FORM_TITLE.search(name):
            out.append(name)
    return out


def _printed(text: str, evidence: str) -> bool:
    want = _words(evidence)
    return len(want) >= 4 and f" {want} " in f" {_words(text)} "


def _phone(evidence: str) -> str | None:
    m = _PHONE_ONLY.match(evidence or "")
    return "".join(m.groups()) if m else None


def _evidence(member: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in member.get("evidence") or [] if isinstance(e, dict)]


def _verified(member: dict[str, Any], page_text: Callable[[str, int], str]) -> bool:
    """Every evidence string the agent gave for a file is printed on the page it names; at least one."""
    ev = _evidence(member)
    file = str(member.get("file") or "")
    return bool(ev) and all(
        type(e.get("page")) is int and _printed(page_text(file, e["page"]), str(e.get("text"))) for e in ev
    )


def _system_line(members: list[dict[str, Any]], text_of: Callable[[str], str], others: list[str]) -> bool:
    """A group whose members share nothing but phone numbers, one of them printed on another provider's pages."""
    counts = Counter(t for m in members for t in {_words(str(e.get("text"))) for e in _evidence(m)})
    shared = [t for t, n in counts.items() if n >= 2]
    if not shared or any(_phone(t) is None for t in shared):
        return False
    return any(_printed(text_of(f), t) for t in shared for f in others)


def printed_name(name: str, files: list[str], text_of: Callable[[str], str]) -> bool:
    """Whether ``name`` is printed on the cited pages of one of ``files``, as the provider (its words in order,
    capitals and punctuation aside): never a name that is only in a file's name (a scanner's id, a study and a
    date, 2026-12-10)."""
    return any(_printed(text_of(f), name) for f in files)


#: Words either side of a name a printed address or phone must sit within to be that name's own.
BESIDE_WORDS = 30


def contacts_beside(name: str, text: str) -> set[str]:
    """The addresses and phone numbers ``text`` prints beside ``name`` (within BESIDE_WORDS words of it): a
    provider's own letterhead, never a banner standing alone."""
    words, want = _words(text).split(), _words(name).split()
    found: set[str] = set()
    for i in range(len(words) - len(want) + 1) if want else ():
        if words[i : i + len(want)] == want:
            found |= PM.contacts(" ".join(words[max(0, i - BESIDE_WORDS) : i + len(want) + BESIDE_WORDS]))
    return found


def _contact_beside(name: str, text: str) -> bool:
    return bool(contacts_beside(name, text))


def _retitle_refused(
    name: str,
    files: list[str],
    first: dict[str, str],
    text_of: Callable[[str], str],
    unsafe: frozenset[str] | set[str] = frozenset(),
) -> str:
    """Why the agent may not retitle these files away from code's first-pass name; '' when it may.

    The name that overrides carries the burden (2026-12-10: a copy vendor's banner, on 14 of its file's 25 pages
    with no address of its own, displaced the clinic printed on the care pages). A new name stands only where
    code's name fails its own check (no clinical page of its files prints it), or where the new name has an
    address or phone printed beside it on those pages and code's name has none. A group named for one of its
    members' code names, or that joins several of code's providers, is a merge, not a retitle: the merge's own
    evidence checks decide it."""
    if _words(name) in {_words(first[f]) for f in files}:
        return ""  # the same name as a member's, but for capitals and punctuation
    if len({first[f] for f in files} - {EX.UNATTRIBUTED}) > 1:
        return ""  # a merge of several of code's providers: its own evidence checks decide it (``checked``)
    for code_name in sorted({first[f] for f in files}):
        mine = [f for f in files if first[f] == code_name]
        if code_name == EX.UNATTRIBUTED or code_name in unsafe or not printed_name(code_name, mine, text_of):
            continue  # (a) code's name fails its own check (a client's name or a form's title fails it too)
        if any(_contact_beside(name, text_of(f)) for f in mine) and not any(
            _contact_beside(code_name, text_of(f)) for f in mine
        ):
            continue  # (b) the new name carries printed provider evidence code's name lacks
        return f"retitles {code_name} with no printed address or phone of its own that {code_name} lacks"
    return ""


def _split_justified(parts: dict[str, set[str]], text_of: Callable[[str], str]) -> bool:
    """Whether a group code's first pass made may be split as ``parts`` (each part's name and files): the split
    carries the burden, as a rename does. Each part's name has an address or phone printed beside it on its own
    files' clinical pages, and no two parts share one: two different providers printed. Two spellings of one
    provider at one address are no split (201143, 2026-12-10: 33 files merged on name, address and phone, split
    28 + 5 by the agent)."""
    seen: list[set[str]] = []
    for name, files in parts.items():
        mine = set().union(*(contacts_beside(name, text_of(f)) for f in files))
        if not mine or any(mine & other for other in seen):
            return False
        seen.append(mine)
    return True


def checked(
    proposed: Any,
    first: dict[str, str],
    page_text: Callable[[str, int], str],
    text_of: Callable[[str], str],
    unsafe: frozenset[str] | set[str] = frozenset(),
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Each exhibited file's provider after the agent's groups are checked, and every group with its verdict.

    ``first``: code's first pass, each file's provider; ``page_text``: a page's printed text (its text layer
    or the labels step's transcription); ``text_of``: a file's cited pages' text.

    * A group's name must be printed on one of its files' pages (``printed_name``).
    * A group of files code's first pass already holds together needs no further evidence; any other group of
      two or more files needs, for each file, evidence printed on the page it names, and is refused when it is
      joined only by a system line.
    * Code's merges are a floor: a group code made stays whole unless the agent split it on printed evidence of
      two different providers (``_split_justified``).
    * A refused group's files keep code's first pass."""
    groups = proposed.get("groups") if isinstance(proposed, dict) else None
    # Unattributed Records is the absence of a merge: never a group code made, never a floor.
    together = [{f for f, p in first.items() if p == q} for q in set(first.values()) if q != EX.UNATTRIBUTED]
    out = dict(first)
    verdicts: list[dict[str, Any]] = []
    taken: set[str] = set()
    for g in groups if isinstance(groups, list) else []:
        g = g if isinstance(g, dict) else {}
        name = str(g.get("name") or "").strip()
        members = [m for m in g.get("files") or [] if isinstance(m, dict)]
        files = [str(m.get("file") or "") for m in members]
        why = ""
        if not name or not files or len(set(files)) != len(files) or any(f not in first or f in taken for f in files):
            why = "names a file that is not exhibited, or one twice"
        elif not printed_name(name, files, text_of):
            why = "its name is not printed on its files' pages"
        elif len(files) > 1 and not any(set(files) <= t for t in together):
            # A file whose evidence is not printed on the page it names is refused alone; the rest stay, each
            # on its own evidence (one unverifiable string sent a whole group back, 2026-12-10).
            # A member code's first pass already put with another member is vouched for by that merge.
            def vouched(f: str) -> bool:
                return first[f] != EX.UNATTRIBUTED and any(o != f and first[o] == first[f] for o in files)

            dropped = [str(m["file"]) for m in members if not vouched(str(m["file"])) and not _verified(m, page_text)]
            if dropped:
                verdicts.append({"name": name, "files": dropped, "accepted": False,
                                 "why": "evidence not printed on the page it names"})  # fmt: skip
                members = [m for m in members if str(m["file"]) not in dropped]
                files = [f for f in files if f not in dropped]
            if not files:
                why = "no member's evidence is printed on the page it names"
            elif not printed_name(name, files, text_of):
                why = "its name is not printed on its files' pages"
            elif len(files) > 1 and _system_line(members, text_of, [f for f in first if f not in files]):
                why = "joined only by a phone printed on another provider's pages"
        if not why:
            why = _retitle_refused(name, files, first, text_of, unsafe)
        if not why:
            taken.update(files)
            out.update({f: name for f in files})
        verdicts.append({"name": name, "files": files, "accepted": not why, "why": why})
    for group in together:
        if len(group) < 2 or len({out[f] for f in group}) < 2:
            continue
        parts = {q: {f for f in group if out[f] == q} for q in dict.fromkeys(out[f] for f in sorted(group))}
        if not _split_justified(parts, text_of):
            keep = out[min(group, key=lambda f: list(first).index(f))]  # the code group stays whole, together
            out.update({f: keep for f in group})
            verdicts.append({"name": keep, "files": sorted(group), "accepted": True,
                             "why": "code's merge kept: no address or phone printed beside each part's name that "
                                    "the other lacks"})  # fmt: skip
    return out, verdicts


def not_clinical(first: dict[str, str], text_of: Callable[[str], str], any_text_of: Callable[[str], str]) -> list[str]:
    """The names code's first pass titles a file with that are printed on that file's pages, but on none of its
    clinical pages (``text_of``): a records custodian's or a copy vendor's banner, never the provider."""
    return sorted({p for f, p in first.items() if p != EX.UNATTRIBUTED and not printed_name(p, [f], text_of)
                   and printed_name(p, [f], any_text_of)})  # fmt: skip


def vendors(
    names: list[str], first: dict[str, str], pages_of: dict[str, list[int]], page_text: Callable[[str, int], str]
) -> dict[str, dict[str, int]]:
    """The names that are a records custodian's or copy vendor's stamp, never a provider: each printed on at least
    STAMP_SHARE of the pages of files that code's first pass puts under VENDOR_GROUPS or more different providers,
    not counting the provider the name itself titles (a clinic's own name across its own files is no stamp).

    Returns every name found stamped on any other provider's files, with how many providers' files and how many
    files carry it, so the job's record shows the measure for each title; ``stamps`` keeps the ones that pass."""
    out: dict[str, dict[str, int]] = {}
    for name in names:
        if name == EX.UNATTRIBUTED:
            continue
        own = _words(name)
        groups, files = set(), 0
        for f, pgs in pages_of.items():
            if not pgs or _words(first[f]) == own:
                continue
            hit = sum(1 for pg in pgs if _printed(page_text(f, pg), name))
            if hit and hit >= STAMP_SHARE * len(pgs):
                groups.add(first[f])
                files += 1
        if groups:
            out[name] = {"providers": len(groups), "files": files}
    return out


def stamps(measured: dict[str, dict[str, int]]) -> set[str]:
    """The measured names that are a stamp: on the files of VENDOR_GROUPS or more other providers."""
    return {n for n, c in measured.items() if c["providers"] >= VENDOR_GROUPS}


def merge_unsafe(
    final: dict[str, str],
    first: dict[str, str],
    unsafe: set[str],
    text_of: Callable[[str], str],
    candidates: dict[str, set[str]] | None = None,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Files whose code name is unsafe (the client's name, a form's title) joined to a sibling group on the merge
    rules' printed evidence (provider_merge.py): 202924's release form, printing "Kaiser", joins the Kaiser
    Permanente group. The sibling's name stands: a group of only unsafe-named files never names the merge.

    Such a group is tried under its own name, then under each safe provider name code read on its pages
    (``candidates``) that is printed there, so the join never rests on what the agent called it (a run whose
    agent proposal was refused leaves the form Unattributed, and it joins the same)."""
    files_of: dict[str, list[str]] = {}
    for f, name in final.items():
        files_of.setdefault(name, []).append(f)
    lone = {n for n, fs in files_of.items() if all(first[f] in unsafe for f in fs)}
    if not lone or len(files_of) < 2:
        return final, []
    out, made = dict(final), []
    for name in sorted(lone):
        siblings, joined = _siblings(name, files_of, lone, unsafe, text_of, candidates or {})
        if not siblings:
            continue
        target = max(siblings, key=lambda n: (len(files_of[n]), -list(files_of).index(n)))
        out.update({f: target for f in files_of[name]})
        why = joined
        made.append({"names": [name, target], "into": target, "rule": why.get("rule"), "evidence": why.get("evidence")})
    return out, made


def _siblings(
    name: str,
    files_of: dict[str, list[str]],
    lone: set[str],
    unsafe: set[str],
    text_of: Callable[[str], str],
    candidates: dict[str, set[str]],
) -> tuple[list[str], dict[str, Any]]:
    """The safe groups a lone unsafe group joins, and the merge that joined them, trying its name first."""
    mine = files_of[name]
    tries = [name] + sorted(
        {
            c
            for f in mine
            for c in candidates.get(f, set())
            if c not in unsafe and c != EX.UNATTRIBUTED and printed_name(c, mine, text_of)
        }  # fmt: skip
    )
    for alias in tries:
        if alias != name and alias in files_of and alias not in lone:
            return [alias], {"rule": "printed", "evidence": alias}
        trial = {(alias if n == name else n): fs for n, fs in files_of.items()}
        into, joined = PM.merges(list(trial), trial, text_of)
        siblings = [n for n in trial if into[n] == into[alias] and n not in lone and n != alias]
        if siblings:
            return siblings, next((m for m in joined if alias in m["names"]), {})
    return [], {}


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
    pool: set[str],
    page_count: dict[str, int],
    pages: dict[str, list[str]],
    clinical: Callable[[str], str],
) -> list[str]:
    """An exhibit's possible titles, best first (``titles``): names printed on every member file, by the pages
    printing them; then member code names by the pages they cover. Empty: nothing safe and printed."""
    members: dict[str, list[str]] = {}
    for f in files:
        n = first[f]
        if n not in shut and n != EX.UNATTRIBUTED and not PR.PLACEHOLDER.search(n):
            members.setdefault(n, []).append(f)
    # A member's code name no clinical page of its own files prints was refused as not printed: it titles nothing.
    refused = {n for n, fs in members.items() if not any(_printed(clinical(f), n) for f in fs)}
    members = {n: fs for n, fs in members.items() if n not in refused}
    # No member: the bundle's files are code's unattributed ones, and a name printed on every one may title it.
    mine = [f for fs in members.values() for f in fs] or list(files)
    norm = {f: _norm_pages(pages[f]) for f in mine}
    out: list[str] = []
    if len(members) != 1:
        on: dict[str, int] = {}
        for c in sorted(pool | set(members)):
            if c in shut or c in refused or c == EX.UNATTRIBUTED or PR.PLACEHOLDER.search(c):
                continue
            per = [_on(c, norm[f]) for f in mine]
            if all(per):
                on[c] = sum(per)
        # A shorter form inside a fuller one printed on every member file stands for it, never against it
        # ("Kaiser" inside "Kaiser Permanente"): it is printed wherever the fuller one is, so it would win by
        # count whenever some run's agent happened to propose it.
        whole = {c: f" {_words(c)} " for c in on}
        on = {c: k for c, k in on.items() if not any(w != whole[c] and whole[c] in w for w in whole.values())}
        for c in sorted(on, key=lambda c: (-on[c], _words(c), c)):
            out.append(_casing(c, [t for f in mine for t in pages[f]]))
    by_pages = sorted(members, key=lambda n: (-sum(page_count.get(f, 0) for f in members[n]), n))
    return list(dict.fromkeys([*out, *by_pages]))


def titles(
    final: dict[str, str],
    first: dict[str, str],
    shut: set[str],
    pool: Iterable[str],
    page_count: dict[str, int],
    page_texts: Callable[[str], list[str]],
    clinical: Callable[[str], str] | None = None,
) -> dict[str, str]:
    """Every exhibit's title, decided by code from the records alone, so the same records always give the same
    titles whatever the agent proposed: the agent never sets a title (2026-12-10, rerun 9: 201146 exhibit 1 came
    out "MARSHALL MEDICAL CENTER" in one run and "MMC Hospital" in another; Kaiser as "KP Roseville ED").

    ``pool``: every name the job saw that may title an exhibit (code's first-pass names, the providers and page
    labels code read, the names the agent proposed, never one refused as not printed or as a stamp), each a
    candidate for every exhibit; code takes one only where its own search finds it printed on every member file
    (``page_texts``: every page of the file read, its cover too; rerun 10: a therapist's name printed on all three
    of her files was in no visit row). An exhibit's members are its files' code names that may title one: never
    ``shut`` (the client's name, a form's title, a copy vendor's stamp), Unattributed or a placeholder, and never
    a name no clinical page (``clinical``) of its own files prints (201143: four unattributed files titled
    "Advantage MRI - Roseville", a name refused as not printed). Then:

    1. a merge of several members takes the candidate printed on every member file that is printed on the most
       of their pages, in the casing they most often print it, then by name;
    2. failing that, or for one member, the member code name covering the most pages, then by name;
    3. an exhibit with no member (code's unattributed files) takes the candidate printed on every one of its
       files, as rule 1 picks; else "Unattributed Records".

    Two exhibits never share a title: the later (exhibits in order of size, then of their first file) takes its
    next title; one with none left joins the exhibit of its best title."""
    names = {str(n) for n in pool if str(n).strip()}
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


def settled_names(out: dict[str, str], first: dict[str, str], text_of: Callable[[str], str]) -> dict[str, str]:
    """Every provider name a printed one: a group whose name no page of its files prints takes code's name for
    each file where that is printed, else ``Unattributed Records`` (never a name made from a file's name)."""
    by: dict[str, list[str]] = {}
    for f, p in out.items():
        by.setdefault(p, []).append(f)
    settled = dict(out)
    for name, files in by.items():
        if name == EX.UNATTRIBUTED or printed_name(name, files, text_of):
            continue
        for f in files:
            settled[f] = first[f] if printed_name(first[f], [f], text_of) else EX.UNATTRIBUTED
    return settled


#: Words that make an exhibit list's provider a health system rather than one facility.
SYSTEM_WORDS = re.compile(
    r"(?i)\b(health ?systems?|healthcare|health care|health|medical group|network|physicians group)\b"
)
#: A firm groups at facility level only on this many of its own rows, this share of them facility rows.
LEVEL_ROWS, FACILITY_SHARE = 6, 0.8


def level_of(lists: list[list[str]]) -> dict[str, Any]:
    """The level the firm groups exhibits at, counted from every exhibit list it has: each row's provider (its
    description before the dates) a system's name or one facility's. Facility only when there are at least
    LEVEL_ROWS rows and FACILITY_SHARE of them are facilities; otherwise system, as was delivered on the matters
    of 2026-12-10. The counts go on the job's record."""
    providers = [re.split(r" - \d{2}-\d{2}-\d{4}", row, maxsplit=1)[0] for rows in lists for row in rows]
    system = sum(1 for p in providers if SYSTEM_WORDS.search(p))
    facility = len(providers) - system
    level = "facility" if len(providers) >= LEVEL_ROWS and facility >= FACILITY_SHARE * len(providers) else "system"
    return {"level": level, "lists": len(lists), "system_rows": system, "facility_rows": facility}


def _client(ctx: Ctx) -> list[str]:
    inputs = ctx.inputs()
    names = [str(inputs.get("client_name") or ""), *[str(n) for n in inputs.get("client_other_names") or []]]
    names += [str(c.get("name") or "") for c in inputs.get("co_clients") or [] if isinstance(c, dict)]
    return [n for n in names if n.strip()]


def firm_lists(ctx: Ctx) -> list[list[str]]:
    """The firm's own exhibit lists: each Library example's Exhibit List, and on an update the delivered
    chronology's: the level the firm groups at, shown to the agent."""
    out: list[list[str]] = []
    matter = {"matter": str(ctx.inputs()["matter"])}
    for source in ("examples", "delivered"):
        try:
            folder = Path(str(ctx.read(source, matter)["path"]))
        except Exception:  # noqa: BLE001 - a folder the seat cannot give is a list the agent is not shown
            continue
        for doc in sorted(folder.glob("*.docx")) if folder.is_dir() else []:
            rows = [d for _n, d in CC.listed_exhibits(doc.read_bytes())]
            if rows:
                out.append(rows)
    return out


class _Read:
    """A job's pages as the labels step read them, for the group step's checks: ``page_text``, ``text_of`` (a
    file's clinical pages: those of its visits and its cited pages) and ``any_text_of`` (every page read)."""

    def __init__(self, ctx: Ctx, rows: list[dict[str, Any]]) -> None:
        self.texts: dict[str, str] = json.loads(ctx.kept(ctx.result_of("labels")["texts"]))
        self.labels = ctx.result_of("labels")["labels"]
        self.folder = Path(str(ctx.read("records", {"matter": str(ctx.inputs()["matter"])})["path"]))
        inventory = ctx.result_of("pages")["inventory"]
        self.by_page = {p["file"] + "#" + str(p["page"]): p for f in inventory for p in f["pages"]}
        self.inventory_pages: dict[str, set[int]] = {}
        self._all_texts: dict[str, list[str]] = {}
        for k in self.by_page:
            f, _, pg = k.rpartition("#")
            self.inventory_pages.setdefault(f, set()).add(int(pg))
        self.cited: dict[str, list[int]] = {}
        for r in rows:
            for c in r["cites"]:
                self.cited.setdefault(str(c["file"]), [])
                self.cited[str(c["file"])] = sorted({*self.cited[str(c["file"])], int(c["page"])})
        self.every: dict[str, set[int]] = {}
        for k in [*self.texts, *self.labels]:
            f, _, pg = k.rpartition("#")
            self.every.setdefault(f, set()).add(int(pg))
        self.clinical: dict[str, set[int]] = {}  # a visit's pages: the record's own care pages, never its cover
        for v in ctx.result_of("visits")["visits"]:
            for f, pg in v.get("pages") or []:
                self.clinical.setdefault(str(f), set()).add(int(pg))
        for f, pgs in self.cited.items():
            self.clinical.setdefault(f, set()).update(pgs)

    @property
    def page_count(self) -> dict[str, int]:
        """Each records file's pages."""
        out: dict[str, int] = {}
        for k in self.by_page:
            f = k.rpartition("#")[0]
            out[f] = out.get(f, 0) + 1
        return out

    def candidates(self, entries: list[dict[str, Any]], canon: PR.Canon) -> dict[str, set[str]]:
        """Each file's provider names code reads: its visits' providers and its pages' label facilities."""
        out: dict[str, set[str]] = {}
        for e in entries:
            name = str(e.get("provider") or "").strip()
            for c in e.get("cites") or [] if name and not PR.PLACEHOLDER.search(name) else []:
                out.setdefault(str(c["file"]), set()).add(canon(name))
        for k, label in self.labels.items():
            name = str((label or {}).get("facility") or "").strip()
            if name and not PR.PLACEHOLDER.search(name):
                out.setdefault(k.rpartition("#")[0], set()).add(canon(name))
        return out

    def page_text(self, file: str, page: int) -> str:
        """A page as the labels step read it: its text (a transcription for an image-only page) and the facility
        its label names; a page the labels step did not read, its text layer."""
        k = pages.key(file, page)
        label = str((self.labels.get(k) or {}).get("facility") or "")
        if k in self.texts:
            return f"{self.texts[k]}\n{label}"
        raw = self.by_page.get(k)
        page_obj = pages.from_json(raw) if raw else None
        return (pages.text(self.folder, page_obj) if page_obj and page_obj.has_text else "") + f"\n{label}"

    def page_texts(self, file: str) -> list[str]:
        """Each clinical page of a file as the labels step read it."""
        return [self.page_text(file, pg) for pg in sorted(self.clinical.get(file, set()))]

    def text_of(self, file: str) -> str:
        """A file's clinical pages as the labels step read them (their text or transcription and their labels)."""
        return "\n".join(self.page_text(file, pg) for pg in sorted(self.clinical.get(file, set())))

    def any_pages(self, file: str) -> list[int]:
        return sorted(self.every.get(file, set()) | self.clinical.get(file, set()))

    def all_page_texts(self, file: str) -> list[str]:
        """Every page of a file: those the labels step read and every other with a text layer (its cover, its
        certification, a page no visit or citation reached)."""
        if file not in self._all_texts:
            pgs = self.inventory_pages.get(file, set())
            self._all_texts[file] = [self.page_text(file, pg) for pg in sorted(pgs | set(self.any_pages(file)))]
        return self._all_texts[file]

    def any_text_of(self, file: str) -> str:
        """Every page of a file the labels step read, its cover and certification pages included."""
        return "\n".join(self.page_text(file, pg) for pg in self.any_pages(file))


def _titled(
    final: dict[str, str],
    first: dict[str, str],
    shut: set[str],
    pool: set[str],
    read: _Read,
    text_of: Callable[[str], str],
    page_text: Callable[[str, int], str],
) -> dict[str, str]:
    """``titles``, with the stamp rule applied to a title only code's page reading brought in: one stamped across
    several providers' files is shut and the titles chosen again (the rule and its measure unchanged)."""
    measured: set[str] = set(first.values())
    pages_of = {f: read.any_pages(f) for f in first}
    for _ in range(4):
        got = titles(final, first, shut, pool, read.page_count, read.all_page_texts, text_of)
        new = sorted(set(got.values()) - measured - {EX.UNATTRIBUTED})
        measured |= set(new)
        stamped = stamps(vendors(new, first, pages_of, page_text)) if new else set()
        if not stamped:
            return got
        shut = shut | stamped
    return titles(final, first, shut, pool, read.page_count, read.all_page_texts, text_of)


def group_step(ctx: Ctx) -> Outcome:
    """Code's first pass; the agent's groups when there is more than one provider; code's checks; the hold."""
    rows = ctx.result_of("cite")["rows"]
    entries = ctx.result_of("measure")["entries"]
    read = _Read(ctx, rows)
    page_text, text_of, any_text_of, cited = read.page_text, read.text_of, read.any_text_of, read.cited
    aliases = ctx.inputs().get("provider_aliases") or []
    canon = PR.Canon(aliases, "", str(ctx.inputs().get("provider_suffix") or ""))
    first, merged = code_providers(rows, entries, canon, text_of)
    final, verdicts, spent, ran, level = dict(first), [], 0, False, None
    # A code name holding the client's name or a form's title fails its own check: never the name that stands.
    unsafe = set(unsafe_names(sorted(set(first.values())), _client(ctx)))
    if len(set(first.values())) > 1:
        shown = [{"file": f, "provider_now": p, "pages": [{"page": pg, "text": page_text(f, pg)[:SHOWN_CHARS]}
                  for pg in cited.get(f, [])[:SHOWN_PAGES]]} for f, p in first.items()]  # fmt: skip
        lists = firm_lists(ctx)
        level = level_of(lists)
        listed = {"files": shown, "firm_exhibit_lists": lists, "group_level": level["level"], "client": _client(ctx)}
        kept = common.keep_json(ctx, "groups_in.json", listed)
        reply = ctx.work("group", common.brief("group", ctx.result_of("pages")["briefs"]),
                         reads=[common.ref(kept, "groups_in.json")], timeout_s=GROUP_TIMEOUT_S,
                         max_cost_micros=GROUP_CEILING_MICROS)  # fmt: skip
        spent, ran = common.usage(reply), True
        final, verdicts = checked(common.json_out(ctx, reply, "groups.json"), first, page_text, text_of, unsafe)
    # A name code's own first pass titles a file with, printed only on that file's non-clinical pages (a records
    # custodian's or a copy vendor's banner): the vendor is not the provider. Held, never a quiet title.
    vendor = not_clinical(first, text_of, any_text_of)
    if vendor:
        ctx.save({"not_clinical": len(vendor)})
        return NeedHelp(NOT_CLINICAL, tried=f"{len(vendor)} provider names are printed only on cover or "
                                            "certification pages, not on any visit page")  # fmt: skip
    final = settled_names(final, first, text_of)
    # Every exhibit's final title, whoever proposed it: a records custodian's or copy vendor's name, stamped across
    # files of several providers, never titles one (201146 exhibit 3, 2026-12-10). Code's first pass stands in;
    # when it is a vendor's too, the job holds.
    pages_of = {f: read.any_pages(f) for f in first}
    proposed = {str(v["name"]) for v in verdicts if v.get("name")}
    measured = vendors(sorted(set(final.values()) | set(first.values()) | proposed), first, pages_of, page_text)
    stamped = stamps(measured)
    for f, name in list(final.items()):
        if name in stamped and first[f] not in stamped:
            final[f] = first[f]
            verdicts.append({"name": name, "files": [f], "accepted": False,
                             "why": "a records custodian's name, stamped across several providers' files"})  # fmt: skip
    if any(n in stamped for n in final.values()):
        ctx.save({"vendors": len(stamped)})
        return NeedHelp(VENDOR, tried=f"{len(stamped)} names are stamped across several providers' files "
                                      "(a records custodian or copy service) and no provider's name stands in")  # fmt: skip
    # A file still under an unsafe code name joins a sibling its pages name, on the merge rules' evidence.
    cands = read.candidates(entries, canon)
    final, unsafe_merges = merge_unsafe(final, first, unsafe, text_of, cands)
    merged = [*merged, *unsafe_merges]
    # Code titles every exhibit from the records, merge or not: the same records give the same titles.
    shut = unsafe | stamped
    # Names the agent proposed that were refused as not printed or as a stamp title nothing; a name it proposed
    # that passed, or one code read, is a candidate code still checks against every member file's pages.
    accepted = {str(v["name"]) for v in verdicts if v.get("name") and v.get("accepted")}
    barred = {str(v["name"]) for v in verdicts if v.get("name") and not v.get("accepted")
              and ("not printed" in str(v.get("why")) or "stamped" in str(v.get("why")))} - accepted  # fmt: skip
    # And the names the records print at the head of their pages, read by code: no title needs the agent's
    # proposal (letterhead.py). One holding the client's name or a form's title is never a candidate.
    printed = set().union(*(LH.names(read.all_page_texts(f)) for f in first)) if first else set()
    printed -= set(unsafe_names(sorted(printed), _client(ctx)))
    pool = (set(first.values()) | proposed | {c for cs in cands.values() for c in cs} | printed) - barred
    final = _titled(final, first, shut, pool, read, text_of, page_text)
    # Every name the job saw, the agent's refused ones too: a form's title or the client's name in any of them
    # holds the job (a confidentiality check, never a quiet fallback). A code name no file is left under has been
    # replaced and titles nothing.
    asked = {str(v["name"]) for v in verdicts if v.get("name")}
    bad = unsafe_names(sorted(set(final.values()) | asked), _client(ctx))
    # An unsafe code name no provider's name replaced (its files left unattributed) holds too: nothing printed
    # stands for those records.
    bad += sorted({first[f] for f in final if first[f] in unsafe and final[f] == EX.UNATTRIBUTED})
    if bad:
        ctx.save({"unsafe": len(bad)})  # a count only: the names themselves may be the client's
        return NeedHelp(UNSAFE, tried=f"{len(bad)} provider names hold the client's name or a form's title")
    # The unsafe strings the job saw (each flagged name): the file step searches the whole written chronology for
    # them before anything is filed (filing.py).
    flagged = sorted(set(unsafe_names(sorted(set(first.values()) | asked), _client(ctx))))
    return Done({"file_provider": final, "file_first": first, "code_merges": merged, "groups": verdicts,
                 "agent_ran": ran, "level": level, "vendors": measured, "flagged": flagged,
                 "usage_micros": spent})  # fmt: skip


__all__ = ["FORM_TITLE", "GROUP_CEILING_MICROS", "NOT_CLINICAL", "UNSAFE", "VENDOR", "stamps", "vendors", "checked", "code_providers", "firm_lists",
           "group_step", "level_of", "merge_unsafe", "not_clinical", "titles", "printed_name", "settled_names", "unsafe_names"]  # fmt: skip
