"""What hidden data each Word file a firm's Document Library already holds still carries, read only (2026-12-23).

    python -m workrunner_adapters.stock_hidden ~/workrunner --seat-app hermes-<slug> [--contract-ref REF]

WHY. Since 2026-12-23 a file is cleaned of the hidden data of the matter it came from before the library accepts it
(``jobs.firmbase.adopt.library_clean``), and the filing check refuses or resets a filed file that still holds any
(``records_contract.borrowed``). Files accepted before then were not cleaned. This reads each one, so how many
carry hidden data is a count, not a guess, before any is re-cleaned.

HOW. One root seat call: a script run by the seat's jobs python (``-I``) reads the installed ledger and each Word
copy it names (every base and example in use; a court form is a PDF), from the seat's own spec folder. The
definition of hidden data is the filing check's own (``records_contract`` ``safe_xml``, ``word_parts``,
``word_elements``, ``borrowed`` and ``shown_data``, loaded as a package of their own, never the seat's installed
copy), read here from the package this python imports, or with ``--contract-ref`` from that git ref of the
checkout (``git show``), and sent to the seat on standard input, so it runs on a seat whose image predates the
definition and never on a second copy of it. Nothing is written anywhere; no file's bytes or words leave the seat.

Prints a ``STOCKHIDDEN <kind> <file id> <codes> changes=<n> comments=<n>`` per held Word file that still carries
hidden data (codes joined by commas: each kind of data the filing check names, its words joined by ``_``), then
a ``STOCKHIDDENPROPS <field> <files>`` per core or application property field (its element name, as
``title`` or ``Company``) non-empty in that many held files, ``STOCKHIDDENPROPS_IN_BODY <n> NOT_IN_BODY <m>``: of
the held files with any such value, how many hold one (four characters or more, folded for case and white space)
that the document's own words also hold in their first 20,000 characters, and how many hold only values its words
do not; a ``STOCKHIDDENSHOWS <base|example> field_text <n> shows_removed_data <m>`` per group: how many held files
have a reading field or bound content control showing words, and how many show a case-system id or words their
custom properties, custom XML data or document variables hold (``records_contract.shown_data``, the rule the base
makers and the re-clean use);
then ``STOCKHIDDENCHECKED <held> <with hidden data> <missing copies>``; ``STOCKHIDDEN unread <code>`` when it could not
read. Codes, ids and counts only; never a name, a value or a word.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

#: The definition's modules, in the order they import one another.
MODULES = ("safe_xml", "word_parts", "word_elements", "borrowed", "shown_data")
CONTRACT_REL = "operator/connectors/_contract/records_contract"
_TOKEN = re.compile(r"^[a-z0-9_.]{1,80}$")
_FIELD = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
_FILE_ID = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")
MARK = "@@HIDDEN@@"

#: Run on the seat as root by the jobs python, the definition's sources on standard input (module doc).
SCRIPT = r"""
import base64, hashlib, json, sys, types
q = json.loads(sys.stdin.buffer.read().decode())
pkg = types.ModuleType("records_contract"); pkg.__path__ = []; sys.modules["records_contract"] = pkg
for name, src in q["sources"]:
    mod = types.ModuleType("records_contract." + name)
    mod.__package__ = "records_contract"
    sys.modules[mod.__name__] = mod
    setattr(pkg, name, mod)
    exec(compile(base64.b64decode(src).decode(), "records_contract/" + name + ".py", "exec"), mod.__dict__)
B = sys.modules["records_contract.borrowed"]
SD = sys.modules["records_contract.shown_data"]
from operator_connector_sdk.library import copies, ledger as L
read = L.read_installed(q["specs"])
import html, re
TEXT = re.compile(rb"<(?:[A-Za-z_][\w.-]*:)?t(?:\s[^>]*)?>([^<]*)<")
fold = lambda t: " ".join(t.casefold().split())
def props(data):
    read = B._parts(data)
    if read is None:
        return {}, False
    pairs = [(k, v) for p, k, v in B._pairs(read[1]) if p in (B.CORE, B.APP) and fold(v)]
    body = fold(html.unescape(b" ".join(TEXT.findall(read[1]["word/document.xml"])).decode("utf-8", "replace")))[:20000]
    return {k for k, _v in pairs}, any(len(fold(v)) >= 4 and fold(v) in body for _k, v in pairs)
out = {"ok": read.ledger is not None or read.status == "empty", "error": "" if read.ledger is not None
       or read.status == "empty" else "ledger_unreadable", "held": 0, "missing": 0, "files": [], "props": {}, "in_body": 0, "not_in_body": 0,
       "shows": {"base": [0, 0], "example": [0, 0]}}
files = __import__("pathlib").Path(q["specs"]) / copies.COPIES_REL
for e in (read.ledger.entries if read.ledger is not None else ()):
    if e.is_court_form:
        continue
    got = copies.read_copy(files, e.sha256)
    if got.status != copies.PRESENT or got.data is None:
        out["missing"] += 1
        continue
    out["held"] += 1
    left = B.left(got.data, own_file=False)
    fields, in_body = props(got.data)
    text, removed = SD.shows_text(got.data), SD.shows_removed(got.data)
    tally = out["shows"]["example" if e.contract == "example" else "base"]
    tally[0] += text
    tally[1] += removed
    for k in fields:
        out["props"][k] = out["props"].get(k, 0) + 1
    if fields:
        out["in_body" if in_body else "not_in_body"] += 1
    if left:
        changes, comments = B.removed(got.data)
        out["files"].append({"kind": e.kind, "file_id": e.file_id, "contract": e.contract, "labels": left,
                             "changes": changes, "comments": comments})
print("@@HIDDEN@@" + json.dumps(out))
"""


def code_of(label: str) -> str:
    """A kind of hidden data, as the filing check names it, as one token (``custom_properties_or_custom_xml_data``)."""
    return "_".join("".join(c if c.isalnum() else " " for c in label.casefold()).split())


def sources(contract_ref: str = "", repo: Path | None = None) -> list[tuple[str, str]]:
    """The definition's modules, base64, from the imported package or from ``contract_ref`` of ``repo``."""
    out: list[tuple[str, str]] = []
    for name in MODULES:
        if contract_ref:
            data = subprocess.run(  # noqa: S603 - git with a ref and fixed paths; no shell
                ["git", "-C", str(repo or Path.cwd()), "show", f"{contract_ref}:{CONTRACT_REL}/{name}.py"],
                check=True, capture_output=True,
            ).stdout  # fmt: skip
        else:
            import records_contract

            data = (Path(records_contract.__file__).parent / f"{name}.py").read_bytes()
        out.append((name, base64.b64encode(data).decode("ascii")))
    return out


def _safe(value: object, pattern: re.Pattern[str]) -> str:
    text = str(value or "")
    return text if pattern.match(text) else "unknown"


def lines(got: dict[str, Any]) -> list[str]:
    """The report's lines from the seat's answer (module doc)."""
    if not got.get("ok"):
        return [f"STOCKHIDDEN unread {_safe(got.get('error'), _TOKEN)}"]
    files = [f for f in got.get("files") or [] if isinstance(f, dict)]
    out = [
        f"STOCKHIDDEN {_safe(f.get('kind'), _TOKEN)} {_safe(f.get('file_id'), _FILE_ID)} "
        f"{','.join(_safe(code_of(str(x)), _TOKEN) for x in f.get('labels') or []) or 'unknown'} "
        f"changes={int(f.get('changes') or 0)} comments={int(f.get('comments') or 0)}"
        for f in files
    ]
    raw = got.get("props")
    props: dict[str, Any] = raw if isinstance(raw, dict) else {}
    out += [f"STOCKHIDDENPROPS {_safe(k, _FIELD)} {int(n)}" for k, n in sorted(props.items())]
    out.append(
        f"STOCKHIDDENPROPS_IN_BODY {int(got.get('in_body') or 0)} NOT_IN_BODY {int(got.get('not_in_body') or 0)}"
    )
    seen = got.get("shows") if isinstance(got.get("shows"), dict) else {}
    for group in ("base", "example"):
        pair = seen.get(group) if isinstance(seen.get(group), list) and len(seen.get(group)) == 2 else [0, 0]
        out.append(f"STOCKHIDDENSHOWS {group} field_text {int(pair[0])} shows_removed_data {int(pair[1])}")
    return [*out, f"STOCKHIDDENCHECKED {int(got.get('held') or 0)} {len(files)} {int(got.get('missing') or 0)}"]


def answer(stdout: bytes) -> dict[str, Any]:
    text = stdout.decode("utf-8", "replace")
    if MARK not in text:
        return {"ok": False, "error": "no_payload"}
    got = json.loads(text.split(MARK, 1)[1].strip().splitlines()[0])
    return got if isinstance(got, dict) else {"ok": False, "error": "no_payload"}


def read(seat: Any, src: list[tuple[str, str]]) -> dict[str, Any]:
    """The seat's answer: one root call of :data:`SCRIPT` (``seat`` a ``seat_calls.RealSeat``)."""
    payload = json.dumps({"sources": src, "specs": seat.layout["SPECS"]}).encode()
    try:
        done = seat._root([seat.layout["JOBS_PYTHON"], "-I", "-c", SCRIPT], stdin=payload)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": "seat_unreachable" if "nreach" in type(exc).__name__ else "seat_failed"}
    return answer(done.stdout)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.stock_hidden")
    ap.add_argument("workrunner", type=Path, help="the workspace's work runner home (unused: nothing is kept)")
    ap.add_argument("--seat-app", default="", help="hermes-<slug>, the workspace's seat")
    ap.add_argument("--contract-ref", default="", help="read the definition from this git ref of the checkout")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if not args.seat_app.startswith("hermes-"):
        ap.error("--seat-app hermes-<slug> is required")
    from workrunner_adapters.seat_calls import RealSeat

    repo = Path(os.environ.get("OPS_REPO") or Path(__file__).resolve().parents[2])
    try:
        src = sources(args.contract_ref, repo)
    except (OSError, subprocess.CalledProcessError, ImportError):
        print("STOCKHIDDEN unread definition_missing")
        return 1
    with tempfile.TemporaryDirectory(prefix="stock-hidden-") as scratch:
        got = read(RealSeat(args.seat_app, repo, log=lambda _m: None, scratch=Path(scratch)), src)
    print("\n".join(lines(got)))
    return 0 if got.get("ok") else 1


__all__ = ["MODULES", "SCRIPT", "answer", "code_of", "lines", "main", "read", "sources"]

if __name__ == "__main__":
    raise SystemExit(main())
