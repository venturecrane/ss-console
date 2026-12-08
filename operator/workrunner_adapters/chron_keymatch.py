"""A practice chronology's entries matched to an answer key's visits by their PAGES, for the key's scorer. $0.

    python -m workrunner_adapters.chron_keymatch --visits <run out>/visits.json --key-run <old run folder>
        --vids v001,v032 --out <dir>

The answer keys were cut on the old route's visits, so a key visit is named by the OLD route's id (v001), which
means nothing to a run of the kind: the kind's cut numbers its own visits. A key visit is found in a practice run
by its page set, never by its id:

* the key visit's pages: every ``[p.N]`` mark under each ``=== FILE: <name> ...`` header of the old run's
  packets of that visit (``<key-run>/visits.json``'s ``packets``, files under ``<key-run>/``), or, when the key
  lists them itself, ``--key-pages <json>`` as ``{"v001": [["file", page], ...]}``;
* the run's visits: ``<run out>/visits.json`` (``rehearse_job --method visit_facts``), each with its ``pages``
  and its ``entry`` as checked.

Every run visit holding a page of the key visit is its match, in date order. The key visit's entry for the
scorer is their entries, joined (a key visit the run cut in two is scored on both halves, as a reader of the
chronology would read it); a key visit no run visit holds a page of has no entry, and the scorer counts all of
its facts missing. A file is the same file when its name is, or when one name is the other with a pull's
"<id> " prefix. Writes ``<out>/entries/<key vid>.md`` and ``<out>/match.json`` (counts and ids only: how many
key pages each match holds, the key pages no run visit holds, the run pages the key visit lacks).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from packs.law_ca.chronology.facts import reading as RD

Page = tuple[str, int]
_PREFIX = re.compile(r"^[0-9A-Za-z_-]+ (?=.)")


def same_file(name: str) -> str:
    """A file name as both routes can compare it: lower case, with a pull's "<id> " prefix dropped."""
    return _PREFIX.sub("", name.strip()).lower()


def key_pages_from_run(run: Path, vids: list[str]) -> dict[str, set[Page]]:
    """Each key visit's pages, from the old run's packets of that visit."""
    doc = json.loads((run / "visits.json").read_text(encoding="utf-8"))
    out: dict[str, set[Page]] = {v: set() for v in vids}
    for packet in doc.get("packets") or []:
        vid = packet.get("vid")
        if packet.get("kind") == "visit" and vid in out:
            text = (run / packet["file"]).read_text(encoding="utf-8")
            out[vid] |= {(same_file(f), p) for f, ps in RD.pages(text).items() for p in ps}
    return out


def key_pages_given(path: Path, vids: list[str]) -> dict[str, set[Page]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {v: {(same_file(f), int(p)) for f, p in doc.get(v) or []} for v in vids}


def match(key: dict[str, set[Page]], visits: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, Any]]:
    """({key vid: the entry to score}, {key vid: how it matched}) for every key visit."""
    entries, report = {}, {}
    run = [(v, {(same_file(f), int(p)) for f, p in v["pages"]}) for v in visits]
    for vid, pages in key.items():
        hits = sorted((v for v, ps in run if ps & pages), key=lambda v: (v["date"] is None, v["date"] or "", v["vid"]))
        held = set().union(*({(same_file(f), int(p)) for f, p in v["pages"]} for v in hits)) if hits else set()
        entries[vid] = "\n\n".join(v["entry"] or "" for v in hits).strip()
        report[vid] = {
            "run_visits": [v["vid"] for v in hits],
            "key_pages": len(pages),
            "key_pages_held": len(pages & held),
            "key_pages_in_no_run_visit": sorted([f, p] for f, p in pages - held),
            "run_pages_not_in_key": len(held - pages),
            "entry_words": len(entries[vid].split()),
        }
    return entries, report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="A practice chronology's entries matched to an answer key's visits by page."
    )
    ap.add_argument("--visits", required=True, help="the practice run's visits.json")
    ap.add_argument("--key-run", default=None, help="the old route's run folder the key's visits were cut in")
    ap.add_argument("--key-pages", default=None, help="instead: the key visits' pages as JSON")
    ap.add_argument("--vids", required=True, help="the key's visit ids, comma separated")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    vids = [v.strip() for v in args.vids.split(",") if v.strip()]
    if bool(args.key_run) == bool(args.key_pages):
        ap.error("give exactly one of --key-run and --key-pages")
    key = (
        key_pages_given(Path(args.key_pages), vids) if args.key_pages else key_pages_from_run(Path(args.key_run), vids)
    )
    visits = json.loads(Path(args.visits).read_text(encoding="utf-8"))
    entries, report = match(key, visits)
    out = Path(args.out)
    (out / "entries").mkdir(parents=True, exist_ok=True)
    for vid, text in entries.items():
        (out / "entries" / f"{vid}.md").write_text(text + "\n", encoding="utf-8")
    (out / "match.json").write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8")
    print(json.dumps({v: {k: r[k] for k in ("run_visits", "key_pages", "key_pages_held")} for v, r in report.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
