"""The fact list's three briefs, as a run is given them. $0, no I/O beyond reading the brief files.

The words are the old route's prompts (``runners/tasks/tasks/medchron/prompts/visit-extract-system.md``,
``visit-gap-system.md``, ``visit-write-system.md``), changed only where the run model differs: a run reads
its input from a file under ``inputs/`` and writes one JSON file with the Write tool at ``{out_dir}/<name>``.

* ``facts``: one chunk's pages (``inputs/pages.txt``, ``reading.chunks``) to ``{out_dir}/rows.json``.
* ``gap``: the gap run's own task, then the facts brief's rules, as the old route joined them; its pages
  and listed rows are ``inputs/pages.txt`` (``visit.gap_input``), its answer ``{out_dir}/rows.json``.
* ``write_visit``: one write, repair or shorten run (``inputs/request.json``, ``write.request``) to
  ``{out_dir}/write.json``, with the firm's heading menu and its word for the incident filled in.
* ``repair``: the page check's one repair run (``inputs/request.json``, ``pagecheck.request.repair_request``)
  to ``{out_dir}/repair.json`` (the old route's ``visit-check-repair-system.md``).
"""

from __future__ import annotations

from packs.law_ca.chronology import common
from packs.law_ca.chronology.facts.write import Headings

#: The answer file each brief names.
ROWS, WRITE, REPAIR = "rows.json", "write.json", "repair.json"
#: The inputs each brief reads.
PAGES, REQUEST = "pages.txt", "request.json"
MENU = "{{HEADING_MENU}}"
INCIDENT = "{{WORDING:SUBJECT_INCIDENT}}"


def facts(version: str) -> str:
    return common.brief("facts", version)


def gap(version: str) -> str:
    """The gap run's own task, then the facts brief's rules (the old route's ``compose_facts.context``)."""
    return f"{common.brief('gap', version).rstrip()}\n\n{facts(version)}"


def write_visit(version: str, hd: Headings, incident: str) -> str:
    """The write brief with the firm's heading menu (in its order) and its word for the incident."""
    if not hd.canon or not incident.strip():
        raise ValueError("the write brief needs the firm's heading menu and its word for the incident")
    return common.brief("write_visit", version).replace(MENU, hd.menu()).replace(INCIDENT, incident.strip())


def repair(version: str) -> str:
    """The page check's repair brief."""
    return common.brief("repair", version)


__all__ = ["INCIDENT", "MENU", "PAGES", "REPAIR", "REQUEST", "ROWS", "WRITE", "facts", "gap", "repair", "write_visit"]
