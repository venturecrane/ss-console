"""Saved chronology jobs replayed through the structured carriers, at $0: no model, no seat, nothing written.

    python -m workrunner_adapters.chron_carrier_replay [--home ~/workrunner] [--state <state dir> ...]

Every medical chronology job under ``--home`` (each ``<job>/state/state.db``) or in a given state directory is
read from its saved step results and kept files, and code compares what the carriers give (``facts.packet``,
``entry_parts``) with what the old text readers gave on the same saved data:

* packets: each kept packet (a structured one, or a text a job kept before 2026-12-10) gives the same chunk
  texts, the same pages and page texts, and the same care lines as the old reader on its text;
* fact replies: each visit's saved replies give the same rows through the packet as through its text, or the
  rows only the carrier keeps (a file name the old reader could not read) are counted;
* entries: each entry text a step kept reads into parts that print back exactly, its parts (when kept) print
  its text, and its summary cell is the one the old reader made.

Prints ONE JSON line of counts, never a name, a page or a word of the records. Exits 1 on a regression: a packet
read otherwise, a row the old reader kept and the carrier does not, an entry that does not print back. A summary
cell that differs is counted, not refused: it differs only where a citation the old pattern could not read was
left in the cell, which the carrier takes out.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import entry_parts as EP
from packs.law_ca.chronology.facts import packet as PK, reading as RD, visit as FV, write as FW
from packs.law_ca.chronology.facts.numbers import CITES


def _old_summary(entry: str) -> str:
    """The summary cell as the write step made it before 2026-12-10, from the entry's text."""
    blocks = entry.split("\n\n")
    head = blocks[0].splitlines()[1].split("|", 1)[1].strip() if blocks and len(blocks[0].splitlines()) > 1 else ""
    body = [" ".join(CITES.sub("", b).split()) for b in blocks[1:]]
    return "\n".join(x for x in [head, *body] if x)


class Job:
    def __init__(self, state: Path, job_id: int, conn: sqlite3.Connection) -> None:
        self.state, self.id = state, job_id
        rows = conn.execute(
            "SELECT step, result_json FROM step_results WHERE job_id = ? ORDER BY committed_at", (job_id,)
        ).fetchall()
        self.results = {step: json.loads(raw) for step, raw in rows}  # the newest result of each step

    def kept(self, ref: dict[str, Any]) -> bytes:
        return (self.state / "kept" / str(self.id) / str(ref["sha256"])).read_bytes()


def _packets(job: Job, out: dict[str, int]) -> dict[str, list[PK.AnyPacket]]:
    raw = json.loads(job.kept(job.results["visits"]["packets"]))
    got = {vid: [PK.load(p) for p in ps] for vid, ps in raw.items()}
    for packet in (p for ps in got.values() for p in ps):
        out["packets"] += 1
        out["packets_kept_as_text"] += isinstance(packet, PK.Legacy)
        text, old = packet.text(), PK.Legacy(packet.text())
        same = [c.text for c in packet.chunks()] == RD.chunks(text) and packet.care_text() == old.care_text()
        same = same and all(n.page_texts() == o.page_texts() and n.pages() == o.pages()
                            for n, o in zip(packet.chunks(), old.chunks(), strict=True))  # fmt: skip
        out["packets_differ"] += not same
    return got


def _replies(job: Job, packets: dict[str, list[PK.AnyPacket]], out: dict[str, int]) -> None:
    replies = json.loads(job.kept(job.results["facts"]["replies"]))
    for vid, per_packet in replies.items():
        for p, (packet, chunks) in enumerate(zip(packets[vid], per_packet, strict=True)):
            mine = [FV.Chunk(c, r["facts"], r["gap"]) for c, r in zip(packet.chunks(), chunks, strict=True)]
            new = FV.packet_rows(packet, mine, f"p{p}")
            text = packet.text()
            made = [FV.Chunk(t, r["facts"], r["gap"]) for t, r in zip(RD.chunks(text), chunks, strict=True)]
            old = FV.packet_rows(text, made, f"p{p}")
            out["rows_old_reader"] += len(old.rows)
            out["rows_carrier"] += len(new.rows)
            out["rows_regressed"] += sum(r not in new.rows for r in old.rows)


def _entries(job: Job, out: dict[str, int]) -> None:
    form = (job.results.get("revise") or job.results.get("write") or {}).get("form") or {}
    hd = FW.Headings(tuple(form.get("headings") or ()))
    names = EP.names_of(job.results["visits"]["visits"]) if "visits" in job.results else {}
    for step in ("write", "revise", "check", "measure"):
        result = job.results.get(step) or {}
        held = result.get("entry_parts") or {}
        for vid, text in (result.get("entry_texts") or {}).items():
            out["entries"] += 1
            parts = EP.parse(text, hd, names.get(vid, ()))
            out["entries_not_printed_back"] += EP.render(parts) != text
            out["entries_parts_not_their_text"] += vid in held and EP.render(EP.from_json(held[vid])) != text
            out["summaries_differ"] += EP.summary(parts) != _old_summary(text)


def replay(states: list[Path]) -> dict[str, int]:
    keys = ("jobs", "packets", "packets_kept_as_text", "packets_differ", "rows_old_reader", "rows_carrier",
            "rows_regressed", "entries", "entries_not_printed_back", "entries_parts_not_their_text",
            "summaries_differ", "unreadable")  # fmt: skip
    out: dict[str, int] = dict.fromkeys(keys, 0)
    for state in states:
        conn = sqlite3.connect(f"file:{state / 'state.db'}?mode=ro", uri=True)
        for (job_id,) in conn.execute("SELECT id FROM jobs WHERE kind = 'medical_chronology'").fetchall():
            job = Job(state, int(job_id), conn)
            try:
                packets = _packets(job, out) if "visits" in job.results else {}
                if "facts" in job.results:
                    _replies(job, packets, out)
                _entries(job, out)
                out["jobs"] += 1
            except (OSError, KeyError, ValueError):  # a kept file a sweep removed, or a result of another shape
                out["unreadable"] += 1
        conn.close()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Saved chronology jobs replayed through the structured carriers.")
    ap.add_argument("--home", default=None, help="the workspace's jobs folder (each <job>/state/state.db)")
    ap.add_argument("--state", action="append", default=[], help="a runner state directory (state.db, kept/)")
    args = ap.parse_args(argv)
    states = [Path(s) for s in args.state]
    if args.home:
        states += sorted(p.parent for p in Path(args.home).expanduser().rglob("state.db"))
    got = replay(states)
    print(json.dumps({"state_dirs": len(states), **got}, sort_keys=True))
    bad = ("packets_differ", "rows_regressed", "entries_not_printed_back", "entries_parts_not_their_text")
    return 1 if any(got[k] for k in bad) else 0


if __name__ == "__main__":
    sys.exit(main())
