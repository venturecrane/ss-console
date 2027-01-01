"""The miss collector's fix reports: ONE file per signature in
``~/state/fixes/`` on smd-ops (``operator/bin/miss-collect.py``).

NAME. ``<YYYYMMDDTHHMM>-<slug>.txt``: the stamp of the first miss, then the
signature's slug, built by code (``miss_signature.Miss.slug``). Ops triage's
own files are ``<YYYYMMDDTHHMM>.txt``, so the two never collide, and this
module reads, rewrites and deletes only names of its own shape that also carry
the ``collector: miss-collect`` line. ``.claude/bin/ops-fixes`` accepts both.

RENDERED BY CODE, VALIDATED ON READ. Every line is a fixed key and a value of
a fixed shape (tokens, ids, counts, enums). :func:`parse` refuses a file with
any line outside that grammar, so a file someone edited by hand, or one that
somehow carries a sentence, is never re-rendered and never closed by code; the
run names it ``BADFILE``. ``.claude/bin/ops-fixes list`` applies the same line
grammar before it prints, because its output lands in a laptop transcript and
ops triage hands these files to a model.

HEADLINE (the first ``- `` line), from :data:`HEADS`:

* ``NEW CAUSE``: a signature the registry does not know (its code is listed
  for no kind of work, or the classifier said ``new``); it stays so until the
  registry names it.
* ``RECURRED``: a miss of this signature on a release that contains its fix.
* ``FIX PENDING``: a fix names this signature; it is not proven on the seat yet.
* ``OPEN``: more misses of a signature with no fix yet.

``count`` is only the sort order (most misses first in ``ops-fixes list``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from bin.lib.miss_signature import EMPTY, SIG_FIELDS, SLUG, TOKEN, Miss
from bin.lib.seat_names import heard_reason, kept_code

MARK = "collector: miss-collect"
TITLE = "FIXES (miss collector)"
NAME = re.compile(r"\A(\d{8}T\d{4})-([a-z0-9_.-]{1,200})\.txt\Z")
HEADS = {"new": "NEW CAUSE", "recurred": "RECURRED", "fix_pending": "FIX PENDING", "open": "OPEN"}
MAX_IDS = 40

_ID = r"[0-9A-Za-z_-]{1,80}"
_REL = r"(?:unknown|img:[0-9a-f]{7,40}(?:\+jobs:[0-9]{12}-[0-9a-f]{8})?|jobs:[0-9]{12}-[0-9a-f]{8})"
#: The whole grammar of a report line after the headline and MARK.
LINE = {
    "slug": re.compile(r"\A[a-z0-9_.-]{1,200}\Z"),
    "status": re.compile(r"\A(?:" + "|".join(HEADS) + r")\Z"),
    "count": re.compile(r"\A\d{1,9}\Z"),
    "seats": re.compile(r"\A(?:-|[a-z][a-z0-9-]{0,40}(?: [a-z][a-z0-9-]{0,40})*)\Z"),
    "jobs": re.compile(rf"\A(?:-|{_ID}(?: {_ID})*)\Z"),
    "release": re.compile(rf"\A{_REL}\Z"),
    "fixed_in": re.compile(r"\A(?:-|[0-9a-f]{7,40})\Z"),
    "replay": re.compile(rf"\A(?:none|ops-case-replay [a-z][a-z0-9_]{{0,31}} {_ID})\Z"),
    "queued": re.compile(rf"\A(?:-|(?:save|replay):{_ID}\(waiting-on-workspace\)(?: (?:save|replay):{_ID}\(waiting-on-workspace\))*)\Z"),
    "replayed": re.compile(rf"\A(?:-|{_ID}=\d{{1,3}}@{_REL}(?: {_ID}=\d{{1,3}}@{_REL})*)\Z"),
}  # fmt: skip
#: A field of the signature under the name a report's file says it by: files already on smd-ops say it, so it stays.
_WRITTEN = {"work_kind": "lane"}
_SIGNED = {_WRITTEN.get(f, f): f for f in SIG_FIELDS}
_HEAD = re.compile(r"\A- (" + "|".join(HEADS.values()) + r") ([a-z0-9_.-]{1,200}) \((\d{1,9}) misse?s?\)\Z")


@dataclass
class Report:
    slug: str
    sig: dict[str, str]
    status: str = "new"
    count: int = 0
    seats: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    release: str = "unknown"
    fixed_in: str = ""
    replay: str = "none"
    queued: list[str] = field(default_factory=list)
    replayed: dict[str, str] = field(default_factory=dict)  # task -> "<exit>@<release>"
    name: str = ""

    @classmethod
    def of(cls, m: Miss) -> "Report":
        return cls(m.slug, dict(zip(SIG_FIELDS, m.fields)))

    def headline(self) -> str:
        return f"- {HEADS[self.status]} {self.slug} ({self.count} miss{'es' if self.count != 1 else ''})"

    def render(self) -> str:
        signed = self.sig | {"code": kept_code(self.sig.get("code", EMPTY))}
        sig = [f"{said}: {signed.get(f, EMPTY)}" for said, f in _SIGNED.items()]
        lines = [TITLE, self.headline(), MARK, f"slug: {self.slug}", *sig,
                 f"status: {self.status}", f"count: {self.count}", f"seats: {' '.join(self.seats) or '-'}",
                 f"jobs: {' '.join(self.tasks[-MAX_IDS:]) or '-'}", f"release: {self.release}",
                 f"fixed_in: {self.fixed_in or '-'}", f"replay: {self.replay}",
                 f"queued: {' '.join(sorted(set(self.queued))) or '-'}",
                 f"replayed: {' '.join(f'{j}={r}' for j, r in sorted(self.replayed.items())) or '-'}"]  # fmt: skip
        text = "\n".join(lines) + "\n"
        if parse(text) is None:  # render only what read-back accepts
            raise ValueError(f"report {self.slug} would not validate")
        return text


def _sig_ok(key: str, value: str) -> bool:
    if value == EMPTY:
        return True
    if key == "event":
        return bool(re.fullmatch(r"[a-z_]{1,20}", value))
    return bool(TOKEN[key].match(value))


def parse(text: str, name: str = "") -> Optional[Report]:
    """A collector file back into a report, or None when ANY line is outside the grammar."""
    lines = text.splitlines()
    if len(lines) < 3 or lines[0] != TITLE or lines[2] != MARK or not _HEAD.match(lines[1]):
        return None
    kv: dict[str, str] = {}
    for line in lines[3:]:
        key, sep, value = line.partition(": ")
        ok = sep and (LINE[key].match(value) if key in LINE else key in _SIGNED and _sig_ok(_SIGNED[key], value))
        if not ok or key in kv:
            return None
        kv[key] = value
    if set(kv) != set(LINE) | set(_SIGNED) or not SLUG.match(kv["slug"]):
        return None
    ids = lambda v: [] if v == "-" else v.split()  # noqa: E731 - one-line local reader
    return Report(
        slug=kv["slug"], sig={f: kv[said] for said, f in _SIGNED.items()} | {"code": heard_reason(kv["code"])}, status=kv["status"], count=int(kv["count"]),
        seats=ids(kv["seats"]), tasks=ids(kv["jobs"]), release=kv["release"],
        fixed_in="" if kv["fixed_in"] == "-" else kv["fixed_in"], replay=kv["replay"], queued=ids(kv["queued"]),
        replayed=dict(p.split("=", 1) for p in ids(kv["replayed"])), name=name,
    )  # fmt: skip


def read_all(fixes: Path) -> tuple[dict[str, Report], list[str]]:
    """(the collector's reports by slug, names of collector-shaped files that did not validate)."""
    out: dict[str, Report] = {}
    bad: list[str] = []
    if not fixes.is_dir():
        return out, bad
    for path in sorted(fixes.iterdir()):
        if not NAME.match(path.name):
            continue
        rep = parse(path.read_text(encoding="utf-8", errors="replace"), path.name)
        if rep is None or NAME.match(path.name).group(2) != rep.slug:  # type: ignore[union-attr]
            bad.append(path.name)
        else:
            out.setdefault(rep.slug, rep)
    return out, bad


def write(fixes: Path, rep: Report, now: datetime) -> str:
    """Write one report atomically, under its existing name or a new one. Returns the name."""
    fixes.mkdir(parents=True, exist_ok=True)
    name = rep.name or f"{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M')}-{rep.slug}.txt"
    if not NAME.match(name):
        raise ValueError("a report name outside the collector's shape")
    tmp = fixes / f".{name}.tmp"
    tmp.write_text(rep.render(), encoding="utf-8")
    tmp.replace(fixes / name)
    rep.name = name
    return name


def remove(fixes: Path, rep: Report) -> None:
    """Delete a closed report, only when the file is still the collector's and still valid."""
    if not rep.name or not NAME.match(rep.name):
        return
    path = fixes / rep.name
    if path.is_file() and parse(path.read_text(encoding="utf-8", errors="replace")) is not None:
        path.unlink()


__all__ = ["HEADS", "LINE", "MARK", "NAME", "Report", "parse", "read_all", "remove", "write"]
