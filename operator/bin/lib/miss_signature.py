"""A miss, its signature, and whether the fix for that signature is on a seat.

WHY (2026-12-02). 75 real discovery requests: 73 finished by hand, 2
delivered and corrected, none clean. Each miss was found by a person reading a
day of ledger rows, and causes called fixed came back. The loop that catches
that by code is ``operator/bin/miss-collect.py``; this module is its unit.

THE CAUSE IS THE SIGNATURE: (kind of work, kind, event, stage, code, sub). There is no
mapping from a signature to a hand-named cause, and no model anywhere. Where
one code covers several different causes (``audit_unrepaired`` covers four
repair-guard refusals and three hold rules; ``stopped_by_smd`` covers every
reason a person stops a task), the stopping site emits a SUB-CODE from the
closed registry in ``operator/contracts/miss-signatures.yaml``. A sub the
registry does not hold for that code is dropped (the signature then reads
``x`` there), never kept: the registry is the whole vocabulary.

CODES ONLY. A miss holds tokens and ids; it has no reason sentence, so nothing
a stop said in words can reach a report, a file name or this repo.

A FIX names its signature: the commit carries the line ``Miss-fixed: <slug>``
(a squash merge keeps every commit message of the PR, not its body), and code
finds the newest such commit on main (:func:`fix_commit`). Nobody types a
``fixed_in``.

ON THE SEAT. A release id is ``img:<commit>`` and, when a tasks bundle is
mounted, ``+jobs:<yyyymmddHHMM>-<commit[:8]>`` (``scripts/ci-publish-bundle.sh``
line 49 builds the version from the bundle's own commit, so it resolves). A
fix is on the seat when it is an ancestor of the image commit, or when every
path it changed is a tasks bundle path (``.github/operator-bundle-paths.txt``)
and it is an ancestor of the bundle commit. ``unknown`` is never read as
"older" or "newer": :func:`contains` answers None.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from bin.lib.seat_names import kept_code

REGISTRY = Path(__file__).resolve().parents[2] / "contracts" / "miss-signatures.yaml"
BUNDLE_PATHS = Path(__file__).resolve().parents[3] / ".github" / "operator-bundle-paths.txt"
UNKNOWN_RELEASE = "unknown"
EMPTY = "x"
SIG_FIELDS = ("work_kind", "kind", "event", "stage", "code", "sub")
#: What a request's ending can be, besides delivered clean.
EVENTS = frozenset({"stop", "held", "refused", "helped", "added_dropped", "corrected", "unrecorded"})
FIX_TRAILER = "Miss-fixed:"
#: The sub the classifier gives when no registered sub fits: a NEW CAUSE.
NEW_SUB = "new"
#: The code of a reason that opens with no code (``run_record.code_of``).
UNCODED = "uncoded"
#: The ``codes`` key whose codes any kind of work may end with (the shared daemon,
#: limits, proof watch and verdict plumbing every kind of work runs on).
ANY_WORK_KIND = "any"

TOKEN = {
    "work_kind": re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z"),
    "kind": re.compile(r"\A[a-z][a-z0-9_.]{0,63}\Z"),
    "stage": re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z"),
    "code": re.compile(r"\A[a-z][a-z0-9_.-]{0,47}\Z"),
    "sub": re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z"),
}
SLUG = re.compile(r"\A[a-z0-9_.-]{1,200}\Z")
_IMG = re.compile(r"\Aimg:([0-9a-f]{7,40})(?:\+|\Z)")
_TASKS = re.compile(r"(?:\A|\+)jobs:[0-9]{12}-([0-9a-f]{8})\Z")
_SHA = re.compile(r"\A[0-9a-f]{7,40}\Z")

Ancestor = Callable[[str, str], Optional[bool]]


@dataclass
class Miss:
    work_kind: str
    kind: str
    event: str
    stage: str = ""
    code: str = ""
    sub: str = ""
    task: str = ""
    request: str = ""
    release: str = UNKNOWN_RELEASE
    at: str = ""
    by: str = ""

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(getattr(self, f) or EMPTY for f in SIG_FIELDS)

    @property
    def slug(self) -> str:
        """The signature as one token: the cause's id, its file name, its fix trailer. Reports and commits already say
        it, so its code is in the word they say (:func:`kept_code`)."""
        return "--".join(kept_code(said) if name == "code" else said for name, said in zip(SIG_FIELDS, self.fields))


def clean(field_name: str, value: Any) -> str:
    """A signature field as a miss may hold it, or "" when it is not a token."""
    if not isinstance(value, str):
        return ""
    v = value.strip()
    if field_name == "event":
        return v if v in EVENTS else ""
    pat = TOKEN.get(field_name)
    return v if pat is not None and pat.match(v) else ""


@dataclass
class Registry:
    sub_codes: dict[str, frozenset[str]]
    replays: list[dict[str, Any]]
    codes: dict[str, frozenset[str]] = field(default_factory=dict)
    means: dict[str, dict[str, str]] = field(default_factory=dict)
    #: code -> ((pattern, sub), ...): the reason's fixed words that name a sub.
    words: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = field(default_factory=dict)
    #: code -> a pattern whose match means the reason names several endings: no sub.
    words_none: dict[str, re.Pattern[str]] = field(default_factory=dict)

    def sub(self, code: str, value: Any) -> str:
        """``value`` when the registry holds it for ``code``, else "". :data:`NEW_SUB`
        is never read from a row: only the classifier gives it."""
        v = clean("sub", value)
        return v if v and v in self.sub_codes.get(code, frozenset()) else ""

    def known(self, work_kind: str, code: str, sub: str = "") -> bool:
        """A KNOWN cause: its code is listed for its kind of work or is a sub-coded code,
        and the classifier did not call it new. Anything else is a NEW CAUSE.
        ``uncoded`` is never known: a reason with no leading code is a plain
        sentence no site has named, which is exactly a new cause (review r30 M3)."""
        if sub == NEW_SUB or code == UNCODED:
            return False
        return (
            code in self.sub_codes
            or code in self.codes.get(work_kind, frozenset())
            or code in self.codes.get(ANY_WORK_KIND, frozenset())
        )

    def split(self, code: str, sub: str) -> bool:
        """One code covering several causes, with no sub to tell them apart."""
        return code in self.sub_codes and not sub

    def replay_for(self, miss: Miss) -> Optional[dict[str, Any]]:
        """The registered replay covering the miss's kind of work, kind and stage, or None."""
        for r in self.replays:
            if r.get("work_kind") != miss.work_kind or r.get("kind") not in ("*", miss.kind):
                continue
            stages = r.get("stages") or []
            if "*" in stages or (miss.stage and miss.stage in stages):
                return r
        return None


class RegistryError(ValueError):
    """The registry is malformed; the message names the entry."""


def load(path: Path = REGISTRY) -> Registry:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    subs: dict[str, frozenset[str]] = {}
    for code, entry in (doc.get("sub_codes") or {}).items():
        values = (entry or {}).get("subs") if isinstance(entry, dict) else None
        if not TOKEN["code"].match(str(code)) or not isinstance(values, list) or not values:
            raise RegistryError(f"sub_codes.{code}: needs a list of subs")
        bad = [v for v in values if not (isinstance(v, str) and TOKEN["sub"].match(v))]
        if bad:
            raise RegistryError(f"sub_codes.{code}: {bad[0]!r} is not a sub token")
        subs[str(code)] = frozenset(values)
    codes: dict[str, frozenset[str]] = {}
    for work_kind, values in (doc.get("codes") or {}).items():
        if not TOKEN["work_kind"].match(str(work_kind)) or not isinstance(values, list):
            raise RegistryError(f"codes.{work_kind}: needs a list of codes")
        bad = [v for v in values if not (isinstance(v, str) and TOKEN["code"].match(v))]
        if bad:
            raise RegistryError(f"codes.{work_kind}: {bad[0]!r} is not a code token")
        codes[str(work_kind)] = frozenset(values)
    means = {str(c): {str(k): str(v) for k, v in ((e or {}).get("means") or {}).items() if k in subs[str(c)]}
             for c, e in (doc.get("sub_codes") or {}).items()}  # fmt: skip
    words, words_none = _words(doc.get("sub_codes") or {}, subs)
    replays = []
    for r in doc.get("replays") or []:
        if not (
            isinstance(r, dict)
            and TOKEN["work_kind"].match(str(r.get("work_kind")))
            and isinstance(r.get("module"), str)
        ):
            raise RegistryError(f"replays: malformed entry {str(r)[:60]}")
        replays.append(r)
    return Registry(subs, replays, codes, {c: m for c, m in means.items() if m}, words, words_none)


def _words(entries: dict[str, Any], subs: dict[str, frozenset[str]]) -> tuple[dict, dict]:
    """Each sub-coded code's ``words`` (sub -> regex) and ``words_none`` (regex)."""
    words: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = {}
    none: dict[str, re.Pattern[str]] = {}
    for code, entry in entries.items():
        for sub, pattern in ((entry or {}).get("words") or {}).items():
            if sub not in subs[str(code)]:
                raise RegistryError(f"sub_codes.{code}.words: {sub!r} is not one of its subs")
            words[str(code)] = (*words.get(str(code), ()), (_regex(code, pattern), str(sub)))
        if (entry or {}).get("words_none"):
            none[str(code)] = _regex(code, entry["words_none"])
    return words, none


def _regex(code: Any, pattern: Any) -> re.Pattern[str]:
    try:
        return re.compile(str(pattern))
    except re.error as exc:
        raise RegistryError(f"sub_codes.{code}.words: {exc}") from None


# ---------------------------------------------------------------------------
# releases and fixes
# ---------------------------------------------------------------------------


def release_parts(release: str) -> tuple[Optional[str], Optional[str]]:
    """(image commit, tasks bundle commit prefix), each None when absent."""
    rel = release or ""
    img = _IMG.match(rel)
    tasks = _TASKS.search(rel)
    return (img.group(1) if img else None, tasks.group(1) if tasks else None)


def _bundle_globs(path: Path = BUNDLE_PATHS) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def in_bundle(paths: list[str], globs: list[str]) -> bool:
    """Every path is a tasks bundle path (``dir/**`` or an exact file)."""

    def one(p: str) -> bool:
        return any(p.startswith(g[:-2]) if g.endswith("/**") else p == g for g in globs)

    return bool(paths) and all(one(p) for p in paths)


class Git:
    """The few git questions the collector asks, against one checkout."""

    def __init__(self, repo: Path, ref: str = "") -> None:
        self.repo = repo
        self.ref = ref or ("origin/main" if self._ok("rev-parse", "-q", "--verify", "origin/main") else "HEAD")

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - fixed git argv; every value is a checked token or sha
            ["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=False
        )

    def _ok(self, *args: str) -> bool:
        return self._run(*args).returncode == 0

    def fix_commit(self, slug: str) -> Optional[str]:
        """The newest commit on main whose message carries ``Miss-fixed: <slug>``."""
        if not SLUG.match(slug):
            return None
        r = self._run("log", self.ref, "-n1", "--format=%H", "-F", f"--grep={FIX_TRAILER} {slug}")
        sha = r.stdout.strip()
        return sha if r.returncode == 0 and _SHA.match(sha) else None

    def is_ancestor(self, fix: str, rel: str) -> Optional[bool]:
        if not (_SHA.match(fix) and _SHA.match(rel)):
            return None
        return {0: True, 1: False}.get(self._run("merge-base", "--is-ancestor", fix, rel).returncode)

    def changed(self, sha: str) -> list[str]:
        r = self._run("diff-tree", "--no-commit-id", "--name-only", "-r", "-m", sha)
        return [ln for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []


def contains(git: Git, fix: str, release: str, globs: Optional[list[str]] = None) -> Optional[bool]:
    """Is ``fix`` running on a seat at ``release``? None when that cannot be told."""
    img, bundle = release_parts(release)
    if img is None and bundle is None:
        return None
    on_img = git.is_ancestor(fix, img) if img else None
    if on_img:
        return True
    if bundle and in_bundle(git.changed(fix), _bundle_globs() if globs is None else globs):
        on_bundle = git.is_ancestor(fix, bundle)
        if on_bundle is not None:
            return on_bundle
    return on_img


__all__ = [
    "EMPTY",
    "EVENTS",
    "FIX_TRAILER",
    "NEW_SUB",
    "REGISTRY",
    "SIG_FIELDS",
    "SLUG",
    "UNKNOWN_RELEASE",
    "Git",
    "Miss",
    "Registry",
    "RegistryError",
    "clean",
    "contains",
    "in_bundle",
    "load",
    "release_parts",
]
