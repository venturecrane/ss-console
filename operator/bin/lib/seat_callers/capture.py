"""Run every site in its own child and assemble the caller table."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import inputs as inp
from .discover import CONCEPTS, SiteSpec, discover
from .loader import tree_of
from .modes import fails_open, modes
from .sites import OVERRIDES

CHILD = Path(__file__).resolve().parent / "child.py"
SITE_DEADLINE = 600
CENSUS_IDS = {
    "customer-yaml": "customer-yaml-hand-parsers",
    "broker-socket": "broker-socket-clients",
    "slug": "customer-slug-reads",
}


def _clean_env(tmp: Path) -> dict[str, str]:
    home = tmp / "home"
    (tmp / "t").mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "TMPDIR": str(tmp / "t"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONIOENCODING": "utf-8",
    }


def run_site(spec: SiteSpec, repo: Path, python: str, reals: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    """The site over every input; ``reals`` (id, text) stands in for the real customer.yaml files."""
    tmp = Path(tempfile.mkdtemp(prefix="seatcall-")).resolve()
    sockdir = Path(tempfile.mkdtemp(prefix="sc", dir="/tmp")).resolve()
    try:
        payload = {
            **asdict(spec),
            "name": spec.name,
            "repo": str(repo),
            "tmp": str(tmp),
            "sockdir": str(sockdir),
            "reals": reals,
        }
        spec_file = tmp / "spec.json"
        spec_file.write_text(json.dumps(payload), encoding="utf-8")
        proc = subprocess.run(  # noqa: S603 - argv is this interpreter plus the tracked child script and a spec file this run wrote
            [python, str(CHILD), str(spec_file)],
            env=_clean_env(tmp),
            cwd=str(tmp),
            stdin=subprocess.DEVNULL,  # a program that reads its input gets an empty one
            capture_output=True,
            timeout=SITE_DEADLINE,
        )
        if os.environ.get("SEAT_CALLERS_DEBUG"):
            sys.stderr.write(f"== {spec.name}\n{proc.stderr.decode('utf-8', 'replace')[-4000:]}\n")
        out = tmp / "result.json"
        if out.exists():
            return json.loads(out.read_text(encoding="utf-8"))
        return {"child_error": f"child exited {proc.returncode} with no result"}
    except subprocess.TimeoutExpired:
        return {"child_error": "site deadline exceeded"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(sockdir, ignore_errors=True)


def _connects(count: int) -> str:
    """One connect, or ``retried``. A site that retries a refused connect until a
    wall-clock deadline (the job ledger client: every 0.5 s for 10 s) connects as
    many times as the clock allows, so the count was the machine's load, not the
    site's behaviour: 21 on an idle laptop, 20 under a loaded test run. That it
    retried is the behaviour; how often is not recorded."""
    return str(count) if count <= 1 else "retried"


def _brief(run: dict[str, Any], keep_digest: bool) -> str:
    o = run.get("outcome")
    if o == "return":
        text = f"return {run.get('shape')}" + (f" {run.get('digest')}" if keep_digest else "")
    elif o == "raise":
        text = f"raise {run.get('type')}"
    elif o == "exit":
        text = f"exit {run.get('code')}"
    elif o == "blocked":
        text = f"blocked {run.get('kind')}"
    elif o in ("not-executable", "not-applicable"):
        text = f"{o}: {run.get('reason')}"
    else:
        text = str(o)
    extras = []
    if run.get("reads"):
        extras.append(f"reads={run['reads']}")
    if run.get("unix_connects"):
        extras.append(f"connects={_connects(run['unix_connects'])}")
    if run.get("blocked_attempts"):
        extras.append(f"attempted={','.join(run['blocked_attempts'])}")
    if run.get("stdout") and keep_digest:
        extras.append(f"stdout={run['stdout']}")
    return " ".join([text, *extras])


def _status(spec: SiteSpec, result: dict[str, Any]) -> tuple[str, str | None]:
    if "child_error" in result:
        return "not-executable", result["child_error"]
    if "import_error" in result:
        return "not-executable", result["import_error"]
    runs = [r for r in result.get("runs", []) if not str(r["input"]).startswith("$")]
    reasons = sorted({r.get("reason", "") for r in runs if r.get("outcome") == "not-executable"})
    if runs and all(r.get("outcome") in ("not-executable", "not-applicable") for r in runs):
        return "not-executable", "; ".join(reasons)
    kinds = sorted({r.get("kind", "") for r in runs if r.get("outcome") == "blocked"})
    if kinds and all(r.get("outcome") in ("blocked", "not-applicable") for r in runs):
        return "not-executable", f"attempts a side effect on every input: {', '.join(kinds)}"
    return ("inline" if spec.kind in ("module", "script") else "executable"), None


def _row(spec: SiteSpec, result: dict[str, Any], real_digests: bool) -> dict[str, Any]:
    status, reason = _status(spec, result)
    runs = result.get("runs", [])
    row: dict[str, Any] = {
        "tree": tree_of(spec.file),
        "kind": spec.kind,
        "status": status,
        "calls": spec.calls,
    }
    if spec.bind:
        row["bind"] = spec.bind
    if reason:
        row["reason"] = reason
    if status == "not-executable":
        return row
    row["behaviour"] = {
        r["input"]: _brief(r, real_digests or not r.get("real")) for r in runs if not r["input"].startswith("$")
    }
    for extra in (r for r in runs if r["input"] == "$observed-keys"):
        row["observed_keys"] = extra["keys"]
    if spec.concept == "broker-socket":
        row["wire"] = {r["input"]: r.get("wire", []) for r in runs if r.get("wire")}
    if spec.concept == "slug":
        row["slug_values"] = {r["input"]: r.get("value") for r in runs if "value" in r}
        for extra in (r for r in runs if r["input"] == "$slug-names"):
            row["slug_names_read"] = extra["names"]
    row["modes"] = modes(spec.concept, runs)
    return row


#: Inputs with no settings in them: a site that answers one of these as it answers a seat's file read nothing from it.
NO_SETTINGS = ("missing", "empty", "not-mapping", "block-missing")


def _failed(answer: str) -> bool:
    return answer.startswith(("raise ", "blocked ", "timeout", "crashed", "harness-error", "not-executable")) or (
        answer.startswith("exit ") and not re.match(r"exit (0|None)\b", answer)
    )


def _shows_nothing(concept: str, row: dict[str, Any]) -> str:
    """Why a row could not change if its reader did ("" when it could)."""
    if row["status"] == "not-executable":
        return f"not executable: {row.get('reason')}"
    ran = {i: a for i, a in row["behaviour"].items() if not a.startswith("not-applicable")}
    real = {i: a for i, a in ran.items() if i.startswith("real-")}
    same = set((real or ran).values())
    if len(same) == 1 and _failed(next(iter(same))):
        return f"the same failure on every {'real client file' if real else 'input'}: {same.pop()}"
    if concept != "customer-yaml":
        return ""
    # A real file's answer is recorded by kind alone, so only the good file can show what a setting's value does.
    answers = {i: re.sub(r" reads=\S+", "", a) for i, a in ran.items()}
    alike = [i for i in NO_SETTINGS if i in answers and answers[i] == answers.get("good")]
    return f"the good file is answered as {', '.join(alike)}: {answers['good']}" if alike else ""


def unproven(table: dict[str, Any]) -> list[str]:
    """Every row that proves nothing: no edit to its reader would change it, so it would pass whatever the reader did.
    A site that cannot run without a side effect says why in sites.py (``skip``)."""
    return [
        f"{concept} {name}: {why}"
        for concept, body in table.items()
        for name, row in body["rows"].items()
        if "skip" not in OVERRIDES.get(name, {}) and (why := _shows_nothing(concept, row))
    ]


def capture(
    repo: Path, python: str = sys.executable, jobs: int = 0, only: str = "", real_digests: bool = False
) -> dict[str, Any]:
    """Every row by its site's name. Nothing in the table counts or lists the rows, so one row's change is its own."""
    sites = [s for s in discover(repo) if only in s.file]
    workers = jobs or max(2, (os.cpu_count() or 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda s: run_site(s, repo, python), sites))
    table: dict[str, Any] = {c: {"census": CENSUS_IDS[c], "rows": {}} for c in CONCEPTS}
    for spec, result in zip(sites, results, strict=True):
        rows = table[spec.concept]["rows"]
        if spec.name in rows:
            raise ValueError(f"two {spec.concept} sites are named {spec.name}")
        rows[spec.name] = _row(spec, result, real_digests)
    return table


def summary(table: dict[str, Any]) -> dict[str, Any]:
    """What a run prints: counts, and which sites answer from a file or a broker they could not read."""
    out: dict[str, Any] = {}
    for concept, body in table.items():
        rows = body["rows"]
        out[concept] = {
            "files": len({name.split("::")[0] for name in rows}),
            "sites": len(rows),
            "by_tree": dict(sorted(Counter(r["tree"] for r in rows.values()).items())),
            "by_status": dict(sorted(Counter(r["status"] for r in rows.values()).items())),
            "fail_open": {n: found for n, r in rows.items() if (found := fails_open(r.get("modes", [])))},
        }
    return out


def document(table: dict[str, Any]) -> dict[str, Any]:
    return {
        "$comment": (
            "GENERATED by operator/bin/capture-seat-config-callers.py; do not hand-edit. Every customer.yaml "
            "parser, broker socket client and CUSTOMER_SLUG read, named by file and function and EXECUTED over fixed inputs; "
            "behaviour is what it returned (shape and a content-free digest) or raised. Modes are derived from behaviour by "
            "operator/bin/lib/seat_callers/modes.py. Real customer.yaml inputs are named by a hash of their folder "
            "and recorded by outcome class only, so a seat's config edit does not move this file; pass "
            "--with-real-digests for the digests. Regenerate: python3 operator/bin/capture-seat-config-callers.py "
            "--write. Gate: operator/bin/tests/test_seat_config_callers.py."
        ),
        "inputs": {
            "customer-yaml": [
                "good",
                *[i for i, _, _ in inp.FAILURE_INPUTS],
                *inp.BLOCK_INPUTS,
                "real-<sha256(folder)[:10]>",
                *[i for i, _, _ in inp.ADDED_INPUTS],
            ],
            "broker-socket": [
                f"{s}/{p}" for s in inp.SOCKET_SCENARIOS for p, _ in (inp.PAYLOADS if s == "ok" else inp.PAYLOADS[:1])
            ],
            "slug": [s for s, _ in inp.SLUG_STATES],
            "payloads": {pid: payload for pid, payload in inp.PAYLOADS},
        },
        "concepts": table,
    }
