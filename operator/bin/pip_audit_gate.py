#!/usr/bin/env python3
"""Audit the seat image's Python against known vulnerabilities.

Two sets are audited, because the image installs two kinds of Python:

1. Every hash-locked file under ``operator/requirements/`` (the exact bytes the
   Dockerfile installs into the broker, connector, runner and overlay venvs).
2. The Hermes gateway venv's EFFECTIVE set (``/opt/hermes/.venv``): Hermes'
   own ``uv.lock`` at the Dockerfile's ``HERMES_UPSTREAM_SHA``, exported with
   the extras the Dockerfile's ``uv sync --frozen`` installs, with the security
   overrides in ``operator/requirements/hermes-security.txt`` applied. Until
   2026-10-27 (code review DP-1) only set 1 was read, so a critical advisory in
   a Hermes-locked package (certifi's compromised emSign intermediates,
   PyJWT's key-confusion bypasses) passed this gate on every run.

Any advisory not in the time-boxed allowlist at
``.github/pip-audit-allowlist.json`` fails. The allowlist has the same shape
and the same rules as the npm one (``.github/audit-allowlist.json``): an entry
names a tracking issue and expires on a date, after which the gate re-fails so
the fix has to land. An empty ``allow`` map means no exceptions are in force.

pip-audit reports OSV / PyPA advisories without a severity field this gate can
trust, so the bar is "any known vulnerability", not "high or critical".

Exit codes: 0 clean (or every finding allowlisted and unexpired); 1 findings;
2 pip-audit, uv, or the Hermes lock fetch could not run (never silently green:
a scanner that cannot run is a HOLD, the send-reconciler lesson).

Run it on Python 3.14, the Hermes venv's interpreter: pip-audit drops every
requirement whose marker is false where it runs, and the gate exits 2 when the
Hermes set it can see is smaller than ``HERMES_MIN_AUDITED``.

Run locally (needs network, Python 3.14, pip-audit and uv on PATH)::

    uvx --python 3.14 --from pip-audit==2.10.1 --with uv python3 operator/bin/pip_audit_gate.py
    (or: pip install pip-audit==2.10.1 uv && python3 operator/bin/pip_audit_gate.py)
"""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REQUIREMENTS = REPO / "operator" / "requirements"
ALLOWLIST = REPO / ".github" / "pip-audit-allowlist.json"
DOCKERFILE = REPO / "operator" / "templates" / "Dockerfile"
HERMES_OVERRIDES = REQUIREMENTS / "hermes-security.txt"
HERMES_RAW = "https://raw.githubusercontent.com/NousResearch/hermes-agent/{sha}/{path}"
HERMES_GIT = "https://github.com/NousResearch/hermes-agent.git"
HERMES_FILES = ("pyproject.toml", "uv.lock")
HERMES_LABEL = "hermes-venv"

#: The fewest Hermes-venv packages an audit may cover and still count (Hermes
#: v0.22.5 promotion, ss-console#3564). v0.22.5's export names 130 lines and
#: pip-audit audits 117 of them on Linux/3.14 (the rest are Windows and
#: emscripten-only). Hermes v0.22 supports only Python 3.14, and pip-audit drops
#: every requirement whose environment marker is false on the interpreter it
#: runs on: an export carrying ``python_version >= '3.14'`` markers, audited from
#: 3.13, audits seven packages and reports "No known vulnerabilities found". A
#: count below this floor is that silent green, so the gate exits 2.
HERMES_MIN_AUDITED = 100

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\;]+)")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def load_allowlist() -> dict[str, str]:
    if not ALLOWLIST.is_file():
        return {}
    data = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    allow = data.get("allow") or {}
    expires = data.get("expires")
    if allow and expires:
        if dt.date.fromisoformat(expires) <= dt.date.today():
            print(f"pip-audit allowlist expired on {expires}; ignoring {len(allow)} entries")
            return {}
    return {str(k): str(v) for k, v in allow.items()}


def split(findings: list[dict], allow: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """``(blocking, tolerated)``: a finding whose id or alias is in ``allow`` is tolerated."""
    blocking: list[dict] = []
    tolerated: list[dict] = []
    for finding in findings:
        ids = {finding["id"], *finding["aliases"]}
        (tolerated if ids & set(allow) else blocking).append(finding)
    return blocking, tolerated


def hermes_pin(dockerfile: Path = DOCKERFILE) -> tuple[str, list[str]]:
    """(HERMES_UPSTREAM_SHA, the extras of the image's ``uv sync --frozen``), read from the Dockerfile."""
    text = dockerfile.read_text(encoding="utf-8")
    sha = re.search(r"^ARG HERMES_UPSTREAM_SHA=([0-9a-f]{40})$", text, re.M)
    sync = re.search(r"^RUN uv sync --frozen\b.*$", text, re.M)
    if sha is None or sync is None:
        raise ValueError(f"{dockerfile}: no ARG HERMES_UPSTREAM_SHA or no `uv sync --frozen` line")
    extras = re.findall(r"--extra\s+([A-Za-z0-9_-]+)", sync.group(0))
    return sha.group(1), extras


def pins(text: str) -> dict[str, str]:
    """``name -> version`` for every ``name==version`` line (hash continuations ignored)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _PIN.match(line)
        if m:
            out[_norm(m.group(1))] = m.group(2)
    return out


def apply_overrides(export: str, overrides: dict[str, str]) -> str:
    """The venv's effective set: Hermes' exported pins with each override's version substituted.

    An override for a package Hermes' set does not install is an error: it
    means the override file has gone stale against HERMES_UPSTREAM_SHA, and
    the image would be installing a package Hermes never asked for.
    """
    hermes = pins(export)
    stale = sorted(set(overrides) - set(hermes))
    if stale:
        raise ValueError(f"hermes-security.txt overrides {stale}, which Hermes' lock does not install")
    out: list[str] = []
    for line in export.splitlines():
        m = _PIN.match(line)
        if m and _norm(m.group(1)) in overrides:
            # Keep the line's environment marker; swap only the version.
            line = f"{m.group(1)}=={overrides[_norm(m.group(1))]}{line[m.end() :]}"
        out.append(line)
    return "\n".join(out) + "\n"


def live_pin_count(text: str, environment: dict[str, str] | None = None) -> int:
    """How many ``name==version`` lines in ``text`` apply on this interpreter (or ``environment``).

    A line with no marker applies; a line with one applies when the marker
    evaluates true. This is the set pip-audit will actually read.
    """
    from packaging.markers import Marker

    count = 0
    for line in text.splitlines():
        if not _PIN.match(line):
            continue
        _, sep, marker = line.partition(";")
        if not sep or Marker(marker.strip()).evaluate(environment):
            count += 1
    return count


def _over_git(sha: str, work: Path) -> bool:
    """Read Hermes' two files from its git repository at ``sha``.

    raw.githubusercontent.com answers CI's shared runners with 429s that outlast
    curl's retries (2026-12-15, twice on PRs that change no dependency), and this
    gate is required to merge. The ``overlay`` CI job takes Hermes over git for the
    same reason. ``git show <sha>:`` reads the pinned commit itself. False when git
    cannot supply it; the caller then downloads the two files."""
    git = shutil.which("git")
    if git is None:
        return False
    repo = work / "hermes.git"
    for argv in (
        [git, "init", "-q", "--bare", str(repo)],
        [git, "-C", str(repo), "fetch", "-q", "--depth", "1", HERMES_GIT, sha],
    ):
        got = subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603 - list argv from shutil.which, no shell; a fixed host and a 40-hex sha
        if got.returncode != 0:
            print(f"Hermes over git at {sha[:12]} failed, downloading instead: {got.stderr.strip()}", file=sys.stderr)
            return False
    texts: dict[str, str] = {}
    for path in HERMES_FILES:
        show = [git, "-C", str(repo), "show", f"{sha}:{path}"]
        got = subprocess.run(show, capture_output=True, text=True, check=False)  # noqa: S603 - fixed git argv on a local repo
        if got.returncode != 0 or not got.stdout:
            return False
        texts[path] = got.stdout
    for path, text in texts.items():
        (work / path).write_text(text, encoding="utf-8")
    return True


def fetch_hermes_export(sha: str, extras: list[str], work: Path) -> str:
    """``uv export`` of Hermes' lock at ``sha`` with ``extras``, exactly as compile.sh exports it."""
    uv, curl = shutil.which("uv"), shutil.which("curl")
    if uv is None or curl is None:
        print("uv and curl are needed to fetch and export Hermes' uv.lock", file=sys.stderr)
        raise SystemExit(2)
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError(f"not a 40-hex sha: {sha!r}")
    for path in () if _over_git(sha, work) else HERMES_FILES:
        # The same fetch compile.sh makes, with the same tool.
        url = HERMES_RAW.format(sha=sha, path=path)
        got = subprocess.run(  # noqa: S603 - list argv from shutil.which, no shell; the URL is a fixed host plus a 40-hex sha
            # --retry covers raw.githubusercontent.com's 429s (curl treats 429 as
            # transient and honours Retry-After): one rate-limited response failed
            # this required gate twice on 2026-10-27 (PR #3567).
            [curl, "-fsSL", "--max-time", "120", "--retry", "5", "--retry-delay", "10", "-o", str(work / path), url],
            capture_output=True,
            text=True,
            check=False,
        )
        if got.returncode != 0:
            print(f"could not fetch {url}: {got.stderr.strip()}", file=sys.stderr)
            raise SystemExit(2)
    argv = [uv, "export", "--frozen", "--no-hashes", "--no-emit-project", "--no-header", "--no-annotate"]
    for extra in extras:
        argv += ["--extra", extra]
    proc = subprocess.run(argv, cwd=work, capture_output=True, text=True, check=False)  # noqa: S603 - list argv from shutil.which, no shell, flags fixed
    if proc.returncode != 0 or not pins(proc.stdout):
        print(f"uv export of Hermes' lock at {sha} failed:", file=sys.stderr)
        print(proc.stderr.strip() or proc.stdout.strip(), file=sys.stderr)
        raise SystemExit(2)
    return proc.stdout


# pip-audit asks pypi.org once per pinned package (about 250 requests a run)
# with a 15 s read timeout and no retry of its own, so one slow answer failed
# the whole gate: 2026-11-17, the same run timed out twice on a PR that changes
# no dependency while other PRs' scans passed in the same minutes. A scan that
# could not run is retried; a scan that ran and found something never is.
SCAN_ATTEMPTS = 4
SCAN_BACKOFF_SECONDS = (5, 15, 30)
SCAN_TIMEOUT_SECONDS = "60"


def _scan(argv: list[str], name: str) -> dict:
    """pip-audit's JSON report, retried only when the scanner itself could not run."""
    argv = [argv[0], "--timeout", SCAN_TIMEOUT_SECONDS, *argv[1:]]
    for attempt in range(1, SCAN_ATTEMPTS + 1):
        proc = subprocess.run(  # noqa: S603 - list argv from shutil.which, no shell; the only variable is the requirements path
            argv,
            capture_output=True,
            text=True,
            check=False,
        )
        # pip-audit exits 1 when it found vulnerabilities; that is a result, not
        # a failure to run. Anything else with no JSON is the scanner breaking.
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            detail = proc.stderr.strip() or proc.stdout.strip()
            if attempt == SCAN_ATTEMPTS:
                print(f"pip-audit could not scan {name} after {attempt} attempts:", file=sys.stderr)
                print(detail, file=sys.stderr)
                raise SystemExit(2) from None
            wait = SCAN_BACKOFF_SECONDS[attempt - 1]
            last = detail.splitlines()[-1] if detail else "no output"
            print(
                f"pip-audit could not scan {name} (attempt {attempt}/{SCAN_ATTEMPTS}): {last}; retrying in {wait}s",
                file=sys.stderr,
            )
            time.sleep(wait)
    raise SystemExit(2)  # unreachable; keeps the return type total


def audit(requirements: Path, *, label: str | None = None, hashed: bool = True, min_audited: int = 0) -> list[dict]:
    exe = shutil.which("pip-audit")
    if exe is None:
        print("pip-audit is not installed", file=sys.stderr)
        raise SystemExit(2)
    argv = [
        exe,
        "--strict",
        # The files are fully pinned, so pip-audit needs no resolver and no
        # temporary venv: --disable-pip reads the pins as written, which is
        # also the only mode that cannot drift from what the image installs.
        "--disable-pip",
        "--no-deps",
        "--format",
        "json",
        "--progress-spinner",
        "off",
        "-r",
        str(requirements),
    ]
    if hashed:
        argv.insert(4, "--require-hashes")
    report = _scan(argv, label or requirements.name)
    audited = len(report.get("dependencies", []))
    if audited < min_audited:
        print(
            f"pip-audit audited {audited} package(s) in {label or requirements.name}, fewer than the "
            f"{min_audited} the gate requires: it is running on an interpreter the set's markers "
            "exclude, or the export is empty. That is not a clean result.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    findings: list[dict] = []
    for dep in report.get("dependencies", []):
        for vuln in dep.get("vulns", []) or []:
            findings.append(
                {
                    "file": label or requirements.name,
                    "package": dep.get("name"),
                    "version": dep.get("version"),
                    "id": vuln.get("id"),
                    "aliases": vuln.get("aliases") or [],
                    "fix_versions": vuln.get("fix_versions") or [],
                }
            )
    return findings


def audit_hermes_venv(work: Path) -> list[dict]:
    """Audit Hermes' locked set at the image's pin, with hermes-security.txt applied."""
    sha, extras = hermes_pin()
    export = fetch_hermes_export(sha, extras, work)
    overrides = pins(HERMES_OVERRIDES.read_text(encoding="utf-8")) if HERMES_OVERRIDES.is_file() else {}
    effective = work / "hermes-effective.txt"
    effective_text = apply_overrides(export, overrides)
    effective.write_text(effective_text, encoding="utf-8")
    live = live_pin_count(effective_text)
    print(
        f"pip-audit: Hermes venv = uv.lock @ {sha[:12]} (extras {', '.join(extras)}), "
        f"{len(pins(export))} packages, {live} apply on Python "
        f"{sys.version_info.major}.{sys.version_info.minor}, "
        f"{len(overrides)} override(s) from hermes-security.txt"
    )
    if live < HERMES_MIN_AUDITED:
        print(
            f"only {live} of the Hermes venv's pins apply on this interpreter "
            f"(Python {sys.version_info.major}.{sys.version_info.minor}); the gate needs "
            f"{HERMES_MIN_AUDITED}. Run it on the Hermes venv's Python (3.14).",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return audit(effective, label=f"{HERMES_LABEL}@{sha[:12]}", hashed=False, min_audited=HERMES_MIN_AUDITED)


def main() -> int:
    files = sorted(REQUIREMENTS.glob("*.txt"))
    if not files:
        print(f"no requirement files under {REQUIREMENTS}", file=sys.stderr)
        return 2
    allow = load_allowlist()
    findings: list[dict] = []
    for req in files:
        findings += audit(req)
    with tempfile.TemporaryDirectory() as tmp:
        findings += audit_hermes_venv(Path(tmp))
    blocking, tolerated = split(findings, allow)
    print(f"pip-audit: scanned {len(files)} requirement file(s) and the Hermes venv")
    for f in tolerated:
        print(f"  tolerated {f['id']} in {f['package']}=={f['version']} ({f['file']}) until the allowlist expires")
    if blocking:
        print(f"  {len(blocking)} blocking advisory(ies):")
        for f in blocking:
            fix = ", ".join(f["fix_versions"]) or "no fix published"
            print(f"    {f['id']}  {f['package']}=={f['version']}  ({f['file']})  fix: {fix}")
        print("  Bump the pin with operator/requirements/compile.sh (a Hermes-locked package:")
        print("  add it to hermes-security.in, or promote HERMES_UPSTREAM_SHA), or add a")
        print("  time-boxed, tracked, triaged entry to .github/pip-audit-allowlist.json.")
        return 1
    print("  no untolerated vulnerabilities in the pinned set or the Hermes venv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
