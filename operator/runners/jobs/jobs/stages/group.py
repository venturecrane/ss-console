"""`group`: a unit's source files into provider record-sets, one per exhibit.
$0.

Provider attribution comes from the MAP INDEX, what the record itself states,
not from the file name or the folder it sits in (a file named for one clinic
was another's per the record's own clinic block). Folder is the fallback for
files that produced no index rows (billing-only sources), walking up past
filing-convention names to the nearest ancestor that names someone; a
matter-root file with no brand in its name goes to ONE sentinel lane that
must be resolved before exhibits, never to a lane of its own.

The facility alias table lives in the firm config (`providers.aliases`): it
grew by hand on every delivered matter when it lived in source, and an alias
is a fact about how one firm's records name its providers. Brands decide
first, against the original string, because a department-first record name
("Internal Medicine, Example Health System Fairfield") otherwise loses its brand
to the trailing-bare-name rule and draws a lane per department.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

from records_contract import providers as _P
from records_contract.providers import (  # noqa: F401 - re-exported: the stages and the update read them here
    BARE_NAME,
    BRAND_FLOOR,
    CLINICIAN,
    CORP,
    CRED,
    CRED_SEG,
    FACILITY_WORD,
    NAME,
    NAME_CRED,
    PLACEHOLDER,
    facility_stem,
    lane_name,
)

from . import fileref
from .base import StageRun, read_json

# The naming rules (credentials, clinicians, facility words, the alias table, the vote) are the shared copy
# the firm's workspace groups by too (records_contract/providers.py), re-exported above.

# Generic filing-convention folder names: a document kind, never a provider.
# An open set; the undated-lane presumption below is the structural backstop.
KIND_FOLDERS = {
    "MEDICAL",
    "RECORDS",
    "BILLS",
    "INVOICES",
    "REFERRALS",
    "REPORTS",
    "BILLING",
    "AUTHS",
    "CORRESPONDENCE",
    "MISC",
    "OTHER",
    "(EMAIL ATTACHMENT)",
    "EMAILS",
    "EMAILS ALL",
    "PHOTOS",
    "MEDIA",
    "PLEADINGS",
    "DISCOVERY",
}
INDEX_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAP_FILE = re.compile(r"map-\d+(-\d+)?\.md$")


class Canon(_P.Canon):
    """The shared Canon from the firm config (``providers.aliases``, ``providers.unresolved_label``,
    ``folders.status_suffix_regex``)."""

    def __init__(self, cfg: Any) -> None:
        super().__init__(
            cfg.get("providers", "aliases") or [],
            str(cfg.get("providers", "unresolved_label") or ""),
            str(cfg.get("folders", "status_suffix_regex") or ""),
        )


def index_rows(run_dir, id_to_name: dict[str, str] | None = None) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Per file name: the dates and providers the map attributes to it.

    The INDEX is the source: one row per entry, and a row's file cell may name
    several files (`a.pdf; b.jpg (msgatt-…)`), each of which the row attributes.
    A file the INDEX never names but an entry CITES takes the citing entry's
    provider and date: the model wrote "a further copy of the same MRI report
    appears in the client's letter" under the imaging facility's entry, and
    that entry is the record's own statement of who produced it. Citation
    attribution is the fallback only; it never outvotes an INDEX row.
    """
    from . import assemble  # the entry and citation grammar lives there; one definition

    ids = id_to_name or {}
    known = set(ids)

    def key(ref: str) -> str:
        name, fid = fileref.parse(ref, known)
        return ids[fid] if fid else name

    idx_dates: dict[str, list[str]] = defaultdict(list)
    idx_prov: dict[str, list[str]] = defaultdict(list)
    cite_dates: dict[str, list[str]] = defaultdict(list)
    cite_prov: dict[str, list[str]] = defaultdict(list)
    for p in sorted(run_dir.iterdir()):
        if not MAP_FILE.match(p.name):
            continue
        txt = p.read_text(encoding="utf-8")
        m = re.search(r"##\s*INDEX\s*\n(.*?)(?=\n##\s|\Z)", txt, re.S)
        for line in m.group(1).splitlines() if m else []:
            parts = [x.strip() for x in line.split("|")]
            if len(parts) >= 4 and INDEX_DATE.match(parts[0]):
                for name, fid in fileref.split_cell(parts[3], known):
                    k = ids[fid] if fid else name
                    idx_dates[k].append(parts[0])
                    idx_prov[k].append(parts[1])
        body = assemble.section(txt, "ENTRIES")
        for chunk in assemble.ENTRY_SPLIT.split(body):
            dm = assemble.DATE_HEAD.match(chunk.strip())
            if dm is None:
                continue
            lines = chunk.strip().splitlines()
            head = lines[1] if len(lines) > 1 else ""
            prov = head.split("|")[0].strip() if "|" in head else ""
            if not prov:
                continue
            date = f"{dm.group(3)}-{dm.group(1)}-{dm.group(2)}"
            cited = [fname for fname, _ in assemble.CITE.findall(chunk)]
            cited += [f for f in assemble.CITE_NOPAGE.findall(chunk) if ", p." not in f]
            for k in {key(c) for c in cited}:
                cite_dates[k].append(date)
                cite_prov[k].append(prov)
    for k in cite_prov:
        if k not in idx_prov:
            idx_prov[k] = cite_prov[k]
            idx_dates[k] = cite_dates[k]
    return idx_dates, idx_prov


def _folder_provider(f: dict[str, Any], canon: Canon, unit_prefixes: list[str]) -> str:
    segs = [s for s in (f.get("folder") or "").split("/") if s and s != "(root)"]
    for s in reversed(segs):
        if s.upper() in KIND_FOLDERS or any(s.startswith(p.strip("/")) for p in unit_prefixes if p):
            continue
        if re.fullmatch(r"[\d\s.,/-]+", s):  # a policy-limit notation, never a provider
            continue
        return canon(s)
    # A matter-root file has no folder to speak for it: a brand in the NAME is
    # real attribution; otherwise a filename is not an organisation.
    return canon.brand(f.get("name") or "") or canon.unresolved


def _unit_folders(sr: StageRun) -> list[str]:
    """Every client folder on the matter, as decide_units resolved it into
    ``units.json`` (a renamed folder is matched there, decisions.resolve_prefix),
    plus the job's own prefixes. Comparing only the job's prefixes named a lane
    after the client's folder once the firm had renamed it (2026-10-24)."""
    spec = read_json(sr.slug_dir / "units.json", {}) or {}
    resolved = [str(v["folder_prefix"]) for v in spec.values() if isinstance(v, dict) and v.get("folder_prefix")]
    asked = [u.folder_prefix for u in sr.job.units if getattr(u, "folder_prefix", None)]
    return list(dict.fromkeys(resolved + asked))


def run(sr: StageRun) -> int:
    d = sr.slug_dir
    (d / "groups").mkdir(parents=True, exist_ok=True)
    files = read_json(d / "units" / f"{sr.unit.unit}.json", [])
    canon = Canon(sr.cfg)
    idx_dates, idx_prov = index_rows(
        d / "runs" / sr.unit.unit, {f["id"]: f["name"] + (f.get("ext") or "") for f in files}
    )
    unit_prefixes = _unit_folders(sr)
    groups: dict[str, dict[str, list]] = defaultdict(lambda: {"file_ids": [], "dates": []})
    unattributed: list[str] = []
    for f in files:
        fname = f["name"] + (f.get("ext") or "")
        provs = idx_prov.get(fname) or []
        if provs:
            # Facility identity beats individual clinician: the exhibit belongs
            # to the facility that produced the record set.
            prov = canon(lane_name(provs, canon))
        else:
            prov = _folder_provider(f, canon, unit_prefixes) or canon.unresolved
            unattributed.append(f["name"])
        groups[prov]["file_ids"].append(f["id"])
        groups[prov]["dates"] += idx_dates.get(fname, [])
    out = []
    for prov, g in groups.items():
        ds = sorted(set(g["dates"]))
        out.append(
            {
                "provider": prov,
                "file_ids": g["file_ids"],
                "first": ds[0] if ds else "9999-99-99",
                "last": ds[-1] if ds else "",
                "dated_files": len(ds),
            }
        )
    out.sort(key=lambda x: x["first"])
    # An undated lane is PRESUMED not to be an exhibit (lien paperwork, vendor
    # invoices, transport folders). Presumed, not proven: build_exhibits
    # overrides it for any lane the text actually cites and hard-refuses only
    # a cited sentinel. Marked, never deleted, so coverage still sees every file.
    for g in out:
        g["exhibit"] = g["dated_files"] > 0 and g["provider"] != canon.unresolved
    (d / "groups" / f"{sr.unit.unit}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for g in out:
        span = g["first"] if g["first"] != "9999-99-99" else "(no dated entries)"
        sr.log(
            f"{g['provider'][:44]:44s} {len(g['file_ids']):3d} files  {span} .. {g['last']}"
            + ("" if g["exhibit"] else "  [NOT AN EXHIBIT]")
        )
    sentinel = sum(len(g["file_ids"]) for g in out if g["provider"] == canon.unresolved)
    if sentinel:
        sr.log(f"{sentinel} file(s) in the sentinel lane: a filename is not a provider; resolve before exhibits")
    if unattributed:
        sr.log(f"{len(unattributed)} file(s) with no index attribution (grouped by folder)")
    return 0
