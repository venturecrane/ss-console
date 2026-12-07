"""Whose each page is, decided by code from the name and birth date printed on it, and what that keeps.

The reader reports, for every page, the patient's name and birth date as printed (or none). Code compares
them with the matter's client (the job's inputs; the comparisons are person.py's):

- a printed birth date that is not the client's leaves the page out (``other_patient``), whatever the name;
- a matching birth date makes it the client's when the name printed beside it is the client's or shares the
  client's surname (a nickname is still the client), or when no name is printed;
- with no birth date to settle it, the client's full name (first and last) makes it the client's; a name of
  another surname is another patient's; a name that only shares the surname ("Ann Smith" for Mary Ann
  Smith), a name field holding more than one person, or a matching birth date beside another surname, is
  unclear (``name_unclear``);
- a page that prints no name at all (a continuation page) is the client's when its file names the client
  and no other patient; in a file that names both, it takes the verdict of the nearest named page before
  it (the page it continues), and is left out (``unnamed_page``) when that is another patient's or there
  is none; a file in which no page names anyone is the client's (it was sorted as this matter's record)
  and is listed in the notes as printing no patient name;
- a page that names someone unclearly (``name_unclear``) is the client's only when the nearest settled
  page on each side of it is; otherwise it is left out and listed for the attorney;
- a page whose name the reader did not report is settled by its file as a page that prints no name is
  (``not_reported`` when that leaves it out), and listed in the notes when it is kept;
- on a joint matter, a page that is not the client's but is a co-client's by the same rules is
  ``co_client``: left out of this chronology (it is in that client's own) and counted in one line of the
  notes, never counted as another patient's.

An entry citing any page that is left out never reaches the writer: a visit that mixes two patients' pages
is not split by guess. A proposed merge stands only between kept entries of the same date and the same
provider; any other is refused with ``different_dates`` or ``different_providers``. Billing lines are kept
only from the client's pages.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from packs.law_ca.chronology import person, values
from packs.law_ca.chronology.pages import key

CLIENT = "client"


def verdict(reported: dict[str, Any] | None, names: list[person.Name], born: str | None, today: date) -> str:
    """One page's verdict from what is printed on it, before any page inherits its neighbours."""
    if reported is None:
        return "not_reported"
    name = person.name_match(reported.get("patient"), names)
    birth = person.born_match(reported.get("birth_date"), born, today)
    if birth is False:
        return "other_patient"
    if birth is True:
        return CLIENT if name in (None, "full", "surname") else "name_unclear"
    if name == "full":
        return CLIENT
    if name == "other":
        return "other_patient"
    if name in ("surname", "several"):
        return "name_unclear"
    if reported.get("birth_date") is not None and born is None:
        return "name_unclear"  # a birth date alone, and no client birth date to hold it against
    return "unnamed"


#: A page that prints no name, or whose name the reader did not report: settled by its file.
NO_NAME = ("unnamed", "not_reported")
#: A co-client's page, as ``co_client:<n>`` (n: the co-client's place in the job's input) until decide()
#: names it.
CO = "co_client:"


@dataclass(frozen=True)
class Person:
    names: list[person.Name]
    born: str | None
    name: str


def person_of(record: dict[str, Any]) -> Person:
    """A client or co-client as the matter records them: name, birth date, other names."""
    return Person(client_names(record), values.date_of(record.get("birth_date")), str(record.get("name") or ""))


def _first(reported: dict[str, Any] | None, people: list[Person], today: date) -> str:
    """The client's verdict for a page; a page that is not hers but is a co-client's by the same rules is
    ``co_client:<n>``."""
    mine = verdict(reported, people[0].names, people[0].born, today)
    if mine in (CLIENT, *NO_NAME):
        return mine
    for n, other in enumerate(people[1:]):
        if verdict(reported, other.names, other.born, today) == CLIENT:
            return f"{CO}{n}"
    return mine


def _named_by(value: str) -> bool:
    return value == CLIENT or value.startswith(CO)


def _unnamed(order: list[str], found: dict[str, str]) -> dict[str, str]:
    """Each page of one file that prints no name (or whose name was not reported): by what its file names."""
    printed = [found[k] for k in order if found[k] not in NO_NAME]
    out = {}
    for i, k in enumerate(order):
        if found[k] not in NO_NAME:
            continue
        if not printed:
            out[k] = CLIENT  # no page names anyone: a record of this matter, listed as printing no name
        elif all(v in (CLIENT, "name_unclear") for v in printed):
            out[k] = CLIENT if CLIENT in printed else "unnamed_page"
        else:
            before = [found[j] for j in order[:i] if found[j] not in NO_NAME]
            out[k] = before[-1] if before and _named_by(before[-1]) else "unnamed_page"
        if found[k] == "not_reported" and out[k] == "unnamed_page":
            out[k] = "not_reported"
    return out


def _unclear(order: list[str], found: dict[str, str]) -> dict[str, str]:
    """Each page of one file whose printed name is unclear: the client's only between two client pages."""
    settled = [i for i, k in enumerate(order) if found[k] == "other_patient" or _named_by(found[k])]
    out = {}
    for i, k in enumerate(order):
        if found[k] != "name_unclear":
            continue
        before = [j for j in settled if j < i]
        after = [j for j in settled if j > i]
        both = before and after and found[order[before[-1]]] == CLIENT and found[order[after[0]]] == CLIENT
        out[k] = CLIENT if both else "name_unclear"
    return out


def _inherit(order: list[str], found: dict[str, str]) -> dict[str, str]:
    return {**found, **_unnamed(order, found), **_unclear(order, found)}


def client_names(client: dict[str, Any]) -> list[person.Name]:
    """The client's name and every other name the matter records for them."""
    given = [client.get("name"), *(client.get("other_names") or [])]
    return [n for n in (person.name_of(str(g)) for g in given if isinstance(g, str)) if n is not None]


def _row(seen: dict[str, Any], first: str, final: str, people: list[Person]) -> dict[str, Any]:
    row: dict[str, Any] = {"verdict": final, "patient": seen.get("patient"), "birth_date": seen.get("birth_date")}
    if final.startswith(CO):
        row |= {"verdict": "co_client", "co_client": people[1 + int(final[len(CO) :])].name}
    if first != CLIENT and final == CLIENT:
        row["inherited"] = True
        if first == "not_reported":
            row["not_reported"] = True  # kept as the client's like its file; the notes say so
    return row


def decide(
    files: list[dict[str, Any]],
    reported: dict[str, dict[str, Any]],
    client: dict[str, Any],
    today: date,
    co_clients: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Every read page's verdict: ``{file#page: {"verdict", "patient", "birth_date", ...}}``."""
    people = [person_of(client), *(person_of(c) for c in co_clients or [])]
    out: dict[str, dict[str, Any]] = {}
    for f in files:
        order = [key(f["file"], p["page"]) for p in f["pages"]]
        first = {k: _first(reported.get(k), people, today) for k in order}
        final = _inherit(order, first)
        no_name = all(first[o] in NO_NAME for o in order) and any(first[o] == "unnamed" for o in order)
        for k in order:
            out[k] = _row(reported.get(k) or {}, first[k], final[k], people)
            if no_name:
                out[k]["no_name_in_file"] = True
    return out


def unnamed_files(verdicts: dict[str, dict[str, Any]]) -> list[str]:
    """The files no page of which prints a patient name, for the review notes."""
    return sorted({k.rpartition("#")[0] for k, v in verdicts.items() if v.get("no_name_in_file")})


def unreported_kept(verdicts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Pages whose name the reader did not report, kept as the client's like their file, for the notes."""
    return [
        {"file": k.rpartition("#")[0], "page": int(k.rpartition("#")[2])}
        for k, v in verdicts.items()
        if v.get("not_reported")
    ]


def co_client_pages(verdicts: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each co-client's pages, by file: left out of this chronology, in that client's own."""
    out: dict[str, dict[str, list[int]]] = {}
    for k, v in verdicts.items():
        if v["verdict"] == "co_client":
            file, _, page = k.rpartition("#")
            out.setdefault(v["co_client"], {}).setdefault(file, []).append(int(page))
    return {name: [{"file": f, "pages": p} for f, p in files.items()] for name, files in out.items()}


def by_verdict(verdicts: dict[str, dict[str, Any]]) -> dict[str, int]:
    """How many read pages got each verdict."""
    out: dict[str, int] = {}
    for v in verdicts.values():
        out[v["verdict"]] = out.get(v["verdict"], 0) + 1
    return dict(sorted(out.items()))


def mostly_others(verdicts: dict[str, dict[str, Any]]) -> bool:
    """The pages naming another patient (not the client, not a co-client) are more than half of the read
    pages that are not a co-client's: the client's identity is not what the pages show."""
    others = sum(1 for v in verdicts.values() if v["verdict"] == "other_patient")
    mine = sum(1 for v in verdicts.values() if v["verdict"] != "co_client")
    return others * 2 > mine


def _groups(
    entries: dict[str, dict[str, Any]], merges: list[list[str]]
) -> tuple[list[list[str]], list[dict[str, Any]]]:
    """The merges that stand, as groups of entry ids, and the ones refused with their code."""
    parent = {e: e for e in entries}

    def root(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x

    refused = []
    for a, b in merges:
        if a not in entries or b not in entries or a == b:
            continue
        ea, eb = entries[a], entries[b]
        if ea["date"] != eb["date"]:
            refused.append({"a": a, "b": b, "code": "different_dates"})
        elif values.provider_key(ea["provider"]) != values.provider_key(eb["provider"]):
            refused.append({"a": a, "b": b, "code": "different_providers"})
        else:
            parent[root(b)] = root(a)
    grouped: dict[str, list[str]] = {}
    for e in entries:
        grouped.setdefault(root(e), []).append(e)
    return [g for g in grouped.values() if len(g) > 1], refused


def keep(batches: list[dict[str, Any]], verdicts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """What reaches the writer: entries and billing lines on the client's pages only, and the merges that stand."""
    kept: dict[str, dict[str, Any]] = {}
    dropped: list[dict[str, Any]] = [d for b in batches for d in b["dropped"]]
    for entry in (e for b in batches for e in b["entries"]):
        off = [c for c in entry["cites"] if verdicts.get(key(c["file"], c["page"]), {}).get("verdict") != CLIENT]
        if off:
            dropped.append({"entry": entry["id"], "code": "cites_left_out_page", "pages": off})
            continue
        facts = [f for f in entry["facts"] if {"file": f["file"], "page": f["page"]} in entry["cites"]]
        kept[entry["id"]] = {**entry, "facts": facts}
    groups, refused = _groups(kept, [m for b in batches for m in b["merges"]])
    billing = [
        {**line, "entry": line["entry"] if line["entry"] in kept else None}
        for line in (x for b in batches for x in b["billing"])
        if verdicts.get(key(line["file"], line["page"]), {}).get("verdict") == CLIENT
    ]
    return {
        "entries": list(kept.values()),
        "groups": groups,
        "refused": refused,
        "billing": billing,
        "dropped": dropped,
    }


def left_out(verdicts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every page left out, with its code and what was printed on it, for the review notes."""
    out = []
    for k, v in verdicts.items():
        if v["verdict"] in (CLIENT, "co_client"):
            continue
        file, _, page = k.rpartition("#")
        printed = v.get("birth_date")
        four = isinstance(printed, str) and any(len(w) == 4 for w in printed.replace("-", "/").split("/"))
        born = values.date_of(printed) if four else None
        printed = {"patient": v.get("patient"), "birth_date": born or v.get("birth_date")}
        out.append({"file": file, "page": int(page), "code": v["verdict"], **printed})
    return out
