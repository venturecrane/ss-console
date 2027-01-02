"""What a medical chronology's runner task is given: the kind's inputs, from the seat as it reads now.

``matter``, ``ask`` (the request's own words from the seat's request index, else what the envelope says was
asked), ``client_name`` and ``client_birth_date`` (the envelope's client, its date as YYYY-MM-DD),
``client_other_names`` (the other names the matter's client record holds for that client: a maiden, married
or also-known-as name; an empty list when it holds none), ``co_clients`` on a joint matter (the matter's
other clients, each with their birth date and other names: their pages are theirs, not another patient's), ``pages_left`` (the cycle's pages left as the seat
counts them, 0 or below once the cycle is past it), ``allowance_approved_pages`` (the overage pages SMD
approved for this task, when any), ``treatment_gap_days`` (the seat's own threshold for a treatment gap, when
set), ``provider_aliases`` and ``provider_suffix`` (the firm's provider alias table and status suffix, when
set: the exhibits group a provider's names by them), ``incident_date`` (the envelope's incident date, YYYY-MM-DD, when it has one) and ``revise`` (an update).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from document_deliverables.seat.calls.seat_chron_task import Sitting


def iso_date(dob: str) -> str:
    """MM/DD/YYYY (the broker's form) as YYYY-MM-DD; "" for anything else."""
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", dob.strip())
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else ""


def ask_words(env: dict[str, Any], request_text: str) -> str:
    """The request's own words when the seat's index still holds them; else what the envelope says was asked."""
    if request_text.strip():
        return request_text.strip()
    what = "Add the new records to the delivered medical chronology" if env.get("update") else "A medical chronology"
    words = [f"{what} for matter {env['matter']['number']}."]
    incident = env.get("incident") or {}
    if incident.get("date"):
        words.append(f"Date of incident: {incident['date']}.")
    if env.get("injuries"):
        words.append(f"Injuries: {env['injuries']}")
    return " ".join(words)


def unit_inputs(s: Sitting, unit: dict[str, Any], ask: str) -> dict[str, Any]:
    limits = s.facts["limits"]
    inputs: dict[str, Any] = {
        "matter": s.matter,
        "ask": ask,
        "client_name": str(unit["client_name"]),
        # The cycle's pages left, 0 or below once the cycle is past it; an approval rides beside it.
        "pages_left": int(limits["pages_left"]),
    }
    gap = limits.get("treatment_gap_days")
    if isinstance(gap, int) and not isinstance(gap, bool):
        inputs["treatment_gap_days"] = gap  # unset: the chronology states no treatment gap
    got = s.facts.get("providers")
    named: dict[str, Any] = got if isinstance(got, dict) else {}
    if named.get("aliases"):  # the firm's alias table: the exhibits group a provider's names by it
        inputs["provider_aliases"] = list(named["aliases"])
    if named.get("status_suffix_regex"):
        inputs["provider_suffix"] = str(named["status_suffix_regex"])
    incident = str((s.env.get("incident") or {}).get("date") or "").strip()
    incident = incident if re.fullmatch(r"\d{4}-\d{2}-\d{2}", incident) else iso_date(incident)
    if incident:
        inputs["incident_date"] = incident
    if int(s.facts.get("approved_pages") or 0) > 0:
        inputs["allowance_approved_pages"] = int(s.facts["approved_pages"])
    # The client's other names on the matter's client record (a maiden or married name): pages printed under
    # one are the client's. An empty list when the record holds none.
    inputs["client_other_names"] = other_names(s, str(unit["client_name"]))
    dob = iso_date(str(unit.get("dob") or ""))
    if dob:
        inputs["client_birth_date"] = dob
    co = co_clients(s, unit)
    if co:  # a joint matter: the other clients' pages are theirs, never another patient's
        inputs["co_clients"] = co
    if s.update:
        inputs["revise"] = True
    return inputs


def other_names(s: Sitting, client_name: str) -> list[str]:
    """The other names the matter's client record holds for this client: the contact whose name is the
    envelope's, or, on a matter with one client, that one. [] when none is found or none is held."""
    clients = [c for c in s.facts.get("clients") or [] if isinstance(c, dict)]
    want = " ".join(client_name.split()).casefold()
    match = [c for c in clients if " ".join(str(c.get("name") or "").split()).casefold() == want]
    if not match and len(clients) == 1 and len(s.units) == 1:
        match = clients
    names = [str(n) for c in match[:1] for n in c.get("other_names") or [] if str(n).strip()]
    return [n for n in dict.fromkeys(names) if n.casefold() != want]


def _key(name: object) -> str:
    return " ".join(str(name or "").split()).casefold()


def co_clients(s: Sitting, unit: dict[str, Any]) -> list[dict[str, Any]]:
    """The matter's OTHER clients for this client's task, each ``{name, birth_date, other_names}``.

    The envelope's other clients always (their birth dates as the envelope gives them, or the contact's);
    and the matter's other client contacts, read through the client record, only when this client's own
    contact was found by name, so the client is never listed as their own co-client."""
    clients = [c for c in s.facts.get("clients") or [] if isinstance(c, dict)]
    by_name = {_key(c.get("name")): c for c in clients}
    me = _key(unit["client_name"])
    out: dict[str, dict[str, Any]] = {}
    for other in s.units:
        if _key(other["client_name"]) == me:
            continue
        found = by_name.get(_key(other["client_name"]), {})
        born = iso_date(str(other.get("dob") or "")) or str(found.get("birth_date") or "")
        out[_key(other["client_name"])] = {"name": " ".join(str(other["client_name"]).split()), "birth_date": born,
                                           "other_names": list(found.get("other_names") or [])}  # fmt: skip
    if me in by_name:
        for key, c in by_name.items():
            if key != me and key not in out and key:
                out[key] = {"name": " ".join(str(c["name"]).split()), "birth_date": str(c.get("birth_date") or ""),
                            "other_names": list(c.get("other_names") or [])}  # fmt: skip
    return list(out.values())
