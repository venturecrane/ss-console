"""What every step of the chronology shares: its limits, its briefs, its words, and reading a run's file."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

#: The brief version a job is planned with; recorded in the ``pages`` result and used for the whole job,
#: so a release that adds read_v2.txt never changes a running job's requests (named risk 2).
BRIEFS = "v3"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"

#: One read batch's own ceiling (about 150 text pages or 40 image pages): it reserves this, never the
#: job's whole room. A walled agent's image read was measured at about 5 cents a page (2026-12-07), so
#: 40 image pages is about 2 dollars; the ceiling leaves room for writing the batch's entries.
READ_CEILING_MICROS = 8_000_000
#: One sort run: about 20 files, at most 40 first pages.
SORT_CEILING_MICROS = 4_000_000
SORT_TIMEOUT_S = 1800
#: One image-read run of about 20 cited pages (about 1 dollar measured), returning only the values each shows.
IMAGE_CEILING_MICROS = 3_000_000
WRITE_CEILING_MICROS = 60_000_000
CHECK_CEILING_MICROS = 40_000_000

READ_TIMEOUT_S = 3600
IMAGE_TIMEOUT_S = 1800
WRITE_TIMEOUT_S = 3600
CHECK_TIMEOUT_S = 3600


class BriefTooNew(ValueError):
    """The job was planned on brief versions newer than this code knows (it ran on a later release, which was
    then taken back). Its briefs are not here, and an older one would change every request it settled."""


#: The help stop a job planned on briefs newer than this code goes to (kind.toml [stops]).
BRIEF_TOO_NEW = "brief_version_unknown"


def _number(version: str) -> int:
    return int(version.lstrip("v"))


def brief(name: str, version: str, folder: Path | None = None, latest: str | None = None) -> str:
    """A brief's text as it stood at the version the job was planned with: the brief of that version, or
    of the latest version before it when that brief did not change (image_v2 came with v2; read_v1 did not).
    ``folder`` and ``latest``: another kind's briefs and its newest version (the negotiation watch's).

    A version newer than ``latest`` raises BriefTooNew, never a quiet older brief: the requests it settled
    were made with that version's words, and running another would change every one and pay for each again.
    """
    folder, latest = folder or BRIEF_DIR, latest or BRIEFS
    if _number(version) > _number(latest):
        raise BriefTooNew(f"planned on briefs {version}; this code has briefs up to {latest}")
    held = sorted(
        (_number(p.stem.rsplit("_", 1)[1]), p)
        for p in folder.glob(f"{name}_v*.txt")
        if p.stem.rsplit("_", 1)[1][1:].isdigit()
    )
    usable = [p for n, p in held if n <= _number(version)]
    if not usable:
        raise FileNotFoundError(f"no brief {name} at or before {version}")
    return usable[-1].read_text(encoding="utf-8")


def words(kind_dir: Path) -> dict[str, str]:
    """The kind's own words for everything code writes the firm (notes.toml's [words])."""
    raw = tomllib.loads((kind_dir / "notes.toml").read_text(encoding="utf-8"))
    return {k: str(v) for k, v in raw["words"].items()}


def json_out(ctx: Any, reply: dict[str, Any], name: str) -> Any:
    """The JSON file a run left under ``name``, or None when it left none or one that is not JSON."""
    if not reply.get("ok"):
        return None
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    if ref is None:
        return None
    try:
        return json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None


def ref(kept: dict[str, Any], name: str | None = None) -> dict[str, Any]:
    """A kept file as a work read: its reference only, under ``name`` when given."""
    return {"name": name or kept["name"], "sha256": kept["sha256"], "size": kept["size"]}


def keep_json(ctx: Any, name: str, value: Any) -> dict[str, Any]:
    data = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return dict(ctx.keep(name, data))


def usage(reply: dict[str, Any]) -> int:
    value = reply.get("usage_micros")
    return value if type(value) is int and value > 0 else 0
