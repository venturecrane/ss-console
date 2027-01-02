"""SMD's stocking of one example into a firm's Document Library, handed to the
root writer (2026-12-21).

WHY. An example is one of a firm attorney's own finished papers, kept whole,
whose format and voice a first draft of its kind follows. Until this verb the
only way one went into the library's ledger was the hand tool
``establish_intake/library_stock.py`` run as root with the intake's R2 keys: a
root command sent from the firm's ops workspace runs from an empty environment
(``document_deliverables/seat/wire/seat_bound.py``), so it holds no keys and could not stock
anything. This is the sanctioned path: the seat command
``runners/tasks/tasks/library_stock_seat.py`` (root, on the seat) sends the pair
``tasks/library_setup/stock.py`` wrote, and the broker spools it as a
``library_accept`` run beside every other (``library_setup_choose.spool``,
broker-written, so the intake's uid check passes). The intake's root writer
(``library_accept.accept_file``) then runs every check it runs for a firm's own
acceptance and writes the vault.

TWO VERBS, ROOT ONLY (the verb table's gate, ``verbs._only(ROOT)``: the peer's
socket uid is 0):

* ``library_stock_submit``: ``{kind, attorney, set_type, source_file_id,
  source_version, source_matter_id?, sha256, fixed_strings?, data_b64}``.
  Answers ``{"ok": true, "spooled": true, "run_id"}``, or ``{"ok": true,
  "spooled": false, "code", "reason"}`` with nothing spooled.
* ``library_stock_status``: ``{run_id}``. Answers ``{"ok": true, "run_id",
  "state": "pending"}`` or ``{"ok": true, "run_id", "state": "complete",
  "status": "installed" | "accepted_pending_install" | "rejected" | "error",
  "reasons": [...]}``: the intake's one-shot answer, read once; ``"state":
  "unknown_run"`` for a run never spooled or whose answer was already read.

``source_matter_id`` is checked and NOT written: an image older than this one
refuses a whole ledger holding a key it does not know, so a rollback would make
the firm's library unusable. Every reader takes the key; no writer puts it in yet.

WHAT IS CHECKED HERE, each a refusal with nothing spooled: only contract
``example`` is ever spooled (a base or a form cannot be replaced this way: the
request names no contract, the broker writes ``example``); the fields are
present and of their type; the bytes are base64, within the frame's size and the applier's copy ceiling
(``too_large``), and
hash to ``sha256``; the kind is one a draft reads examples for, and a
discovery kind names a set type that kind may name, read from the root writer's
own registry (``establish_intake/library_accept.EXAMPLE_KINDS`` and
``EXAMPLE_SET_TYPES``: the broker cannot import the overlay, so the constants are
read from its source, the seat's installed copy first, as
``rule_store_read.adjustment_cap`` reads the applier's ceiling; when neither
copy can be read the writer's own identical refusal stands); and the seat's
installed ledger does not already hold the file id or the bytes, nor has
retired them (read as JSON from the spec store, root-owned 0644; absent is an
empty library, unreadable refuses). ``accepted_by`` is built here,
``smd:from-firm-filing:<source file id>`` (``library_stock.SMD_STOCKED``), never
taken from the caller.

Ids and codes only; no client text is read or answered.
"""

from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import seat_layout
from core.recorder.ids import iso_utc as _iso_utc, ulid as _ulid
from .broker_context import BrokerContext
from .library_setup_choose import SCOPE, spool

VERBS = ("library_stock_submit", "library_stock_status")
EXAMPLE = "example"
#: ``establish_intake/library_stock.SMD_STOCKED`` (the resolver reads a file stocked so from the seat's copy).
SMD_STOCKED = "smd:from-firm-filing"
#: The root writer's registry, by module and constant names (module doc).
REGISTRY_MODULE = ("establish_intake", "library_accept.py")
KINDS_NAME, SET_TYPES_NAME = "EXAMPLE_KINDS", "EXAMPLE_SET_TYPES"
#: The writer's pattern for a kind the registry does not name (``library_accept.OPEN_EXAMPLE_KIND``): an example
#: of such a kind is taken. A writer without it (an image before 2026-12-22) takes none.
OPEN_NAME = "OPEN_EXAMPLE_KIND"
LEDGER_REL = "library/accepted.json"
#: The bytes' base64 must fit the broker's request frame (``server.MAX_REQUEST_BYTES``)
#: with room for the other fields: base64 grows bytes by a third.
FRAME_SLACK = 65_536
#: The spec applier's ceiling on one installed copy (``spec_applier/library.MAX_COPY_BYTES``):
#: a larger copy fails the applier and with it the whole new ledger. The broker cannot import
#: the overlay; ``tests/test_library_stock_verbs.py`` pins this to the applier's value.
MAX_COPY_BYTES = 4 * 1024 * 1024
#: An attorney key is the name with case and spacing folded (``operator_connector_sdk.library.
#: caller.attorney_key``): the ledger's own rule is a non-empty string (``library_ledger._text``);
#: here also bounded, printable, and no path separator.
MAX_ATTORNEY_CHARS = 128
_WORD = re.compile(r"^[a-z][a-z0-9_.]*$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_RUN_ID = re.compile(r"^[0-9a-z]{26}$")
UNKNOWN_RUN = "unknown_run"


def max_bytes() -> int:
    """The largest file the frame carries (module doc)."""
    from .server import MAX_REQUEST_BYTES  # lazy: server imports the verb table

    return min((MAX_REQUEST_BYTES - FRAME_SLACK) * 3 // 4, MAX_COPY_BYTES)


def attorney_ok(value: Any) -> bool:
    """An attorney key (module constants), or None for the firm's own file."""
    if value is None:
        return True
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= MAX_ATTORNEY_CHARS
        and value.isprintable()
        and not any(sep in value for sep in ("/", "\\"))
    )


def _refused(code: str, reason: str) -> dict[str, Any]:
    return {"ok": True, "spooled": False, "code": code, "reason": reason}


# ---- the writer's registry, read from its source -----------------------------------


def registry_sources() -> list[Path]:
    module, name = REGISTRY_MODULE
    seat = sorted(Path(seat_layout.HERMES_VENV).glob(f"lib/python*/site-packages/{module}/{name}"))
    repo = Path(__file__).resolve().parents[1] / "hermes-smd-overlay" / module / name
    return [*seat, repo]


def _constants(tree: ast.Module) -> dict[str, Any]:
    """Every top-level literal assignment of the module, by name (a ``*NAME`` spread is not one)."""
    out: dict[str, Any] = {}
    for node in tree.body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        value = getattr(node, "value", None)
        for target in targets:
            if isinstance(target, ast.Name) and value is not None:
                try:
                    out[target.id] = ast.literal_eval(value)
                except ValueError:
                    continue
    return out


def _registry_constants() -> dict[str, Any] | None:
    for path in registry_sources():
        try:
            found = _constants(ast.parse(path.read_text("utf-8")))
        except (OSError, SyntaxError, ValueError):
            continue
        if isinstance(found.get(KINDS_NAME), tuple) and isinstance(found.get(SET_TYPES_NAME), dict):
            return found
    return None


def example_registry() -> tuple[tuple[str, ...], dict[str, tuple[str, ...]]] | None:
    """(the kinds a draft reads examples for, each discovery kind's set types), or None."""
    found = _registry_constants()
    if found is None:
        return None
    kinds, types = found[KINDS_NAME], found[SET_TYPES_NAME]
    return tuple(str(k) for k in kinds), {str(k): tuple(v) for k, v in types.items()}


def open_kind(kind: str) -> bool:
    """The writer takes an example of ``kind`` though no list names it: it fits the writer's own pattern and is no
    registry kind's base name (a demand's bare kind stays refused: its slots are its variants)."""
    found = _registry_constants() or {}
    pattern = found.get(OPEN_NAME)
    bases = {str(k).split(".", 1)[0] for k in found.get(KINDS_NAME) or ()}
    return isinstance(pattern, str) and bool(re.fullmatch(pattern, kind or "")) and kind not in bases


def kind_refusal(kind: str, set_type: str | None) -> tuple[str, str] | None:
    """(code, reason) when the writer's registry refuses this kind and set type."""
    registry = example_registry()
    if registry is None:
        return None  # the writer's own identical check stands (module doc)
    kinds, types = registry
    if kind not in kinds and not open_kind(kind):
        return "kind_has_no_examples", f"no document of kind {kind!r} is drafted from an example"
    allowed = types.get(kind, ())
    if allowed and set_type is None:
        return "set_type_required", f"a {kind} example must say which kind of set it is"
    if set_type is not None and set_type not in allowed:
        return "set_type_not_for_kind", f"set type {set_type!r} is not one a {kind} example may name"
    return None


# ---- the seat's installed ledger ------------------------------------------------------


def ledger_path() -> Path:
    return Path(seat_layout.SPECS) / LEDGER_REL


def held(path: Path) -> tuple[set[str], set[str], set[str]] | None:
    """(file ids held, shas held, file ids and shas retired) in the installed ledger, or None unreadable."""
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return set(), set(), set()
    except (OSError, ValueError):
        return None
    if (
        not isinstance(doc, dict)
        or not isinstance(doc.get("entries"), list)
        or not isinstance(doc.get("superseded"), list)
    ):
        return None
    entries = [e for e in doc["entries"] if isinstance(e, dict)]
    retired = [e for e in doc["superseded"] if isinstance(e, dict) and e.get("retired")]
    ids = {str(e.get("file_id")) for e in entries}
    shas = {str(e.get("sha256")) for e in entries}
    gone = {str(e.get(k)) for e in retired for k in ("file_id", "sha256")}
    return ids, shas, gone


def ledger_refusal(file_id: str, digest: str) -> tuple[str, str] | None:
    now = held(ledger_path())
    if now is None:
        return "ledger_unreadable", "the seat's installed library ledger cannot be read; nothing spooled"
    ids, shas, gone = now
    if file_id in gone or digest in gone:
        return "retired", "the library retired this file; it is not stocked again"
    if file_id in ids or digest in shas:
        return "already_held", "the library already holds this file"
    return None


# ---- the verbs -----------------------------------------------------------------------


def _fields(request: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """The request's fields, normalised, or (None, why)."""
    kind, set_type = request.get("kind"), request.get("set_type")
    attorney, matter = request.get("attorney"), request.get("source_matter_id")
    fixed = request.get("fixed_strings", [])
    if request.get("contract", EXAMPLE) != EXAMPLE:
        return None, "only an example is stocked this way"
    if not (isinstance(kind, str) and _WORD.match(kind)):
        return None, "kind must be a document kind"
    if set_type is not None and not (isinstance(set_type, str) and _WORD.match(set_type)):
        return None, "set_type must be a set type word or null"
    for name in ("source_file_id", "source_version"):
        if not (isinstance(request.get(name), str) and _ID.match(request[name])):
            return None, f"{name} must be an id"
    if not attorney_ok(attorney):
        return None, "attorney must be an attorney key or null"
    if matter is not None and not (isinstance(matter, str) and _ID.match(matter)):
        return None, "source_matter_id must be an id or null"
    if not (isinstance(request.get("sha256"), str) and _SHA.match(request["sha256"])):
        return None, "sha256 must be a lowercase sha256"
    if not (isinstance(fixed, list) and all(isinstance(s, str) for s in fixed)):
        return None, "fixed_strings must be a list of strings"
    out = {k: request[k] for k in ("source_file_id", "source_version", "sha256")}
    return {**out, "kind": kind, "set_type": set_type, "attorney": attorney, "source_matter_id": matter,
            "fixed_strings": list(fixed)}, ""  # fmt: skip


def _bytes(request: dict[str, Any], digest: str) -> tuple[bytes | None, tuple[str, str] | None]:
    raw = request.get("data_b64")
    if not isinstance(raw, str) or not raw:
        return None, ("not_base64", "data_b64 must carry the file's bytes")
    if len(raw) > (max_bytes() * 4) // 3 + 4:
        return None, ("too_large", "the file is larger than one request carries")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None, ("not_base64", "data_b64 is not base64")
    if len(data) > max_bytes():
        return None, ("too_large", "the file is larger than one request carries")
    if hashlib.sha256(data).hexdigest() != digest:
        return None, ("sha_mismatch", "the bytes do not hash to sha256")
    return data, None


def submission(fields: dict[str, Any], run_id: str, now: str) -> dict[str, Any]:
    """The run's ``submission.json``, in the root writer's shape (``library_accept.SUBMISSION_FIELDS``)."""
    return {
        "scope": SCOPE,
        "phase": "install",
        "run_id": run_id,
        "created_at": now,
        "acceptance": {
            "kind": fields["kind"],
            "attorney": fields["attorney"],
            "file_id": fields["source_file_id"],
            "version": fields["source_version"],
            "contract": EXAMPLE,
            "accepted_by": f"{SMD_STOCKED}:{fields['source_file_id']}",
            "accepted_at": now,
            "sha256": fields["sha256"],
            "fixed_strings": fields["fixed_strings"],
            "replaces": None,
            "chart_source": None,
            "set_type": fields["set_type"],
        },
    }


def _accepted_at() -> str:
    """Now, to the second: the ledger's ``accepted_at`` form (``YYYY-MM-DDTHH:MM:SSZ``)."""
    return _iso_utc()[:19] + "Z"


def submit(store: Any, request: dict[str, Any]) -> dict[str, Any]:
    if store is None:
        return _refused("no_spool", "the establishment spool is not configured on this broker")
    fields, why = _fields(request)
    if fields is None:
        return _refused("bad_request", why)
    data, refusal = _bytes(request, fields["sha256"])
    refusal = refusal or kind_refusal(fields["kind"], fields["set_type"])
    refusal = refusal or ledger_refusal(fields["source_file_id"], fields["sha256"])
    if refusal is not None or data is None:
        return _refused(*(refusal or ("bad_request", "no bytes")))
    run_id = _ulid().lower()
    spool(store.runs_dir, run_id, submission(fields, run_id, _accepted_at()), data)
    return {"ok": True, "spooled": True, "run_id": run_id}


def status(store: Any, request: dict[str, Any]) -> dict[str, Any]:
    run_id = str(request.get("run_id") or "")
    if store is None or not run_id:
        raise ValueError("library_stock_status names no spooled run")
    known = _RUN_ID.match(run_id) and (
        (Path(store.results_dir) / f"{run_id}.json").is_file() or (Path(store.runs_dir) / run_id).is_dir()
    )
    if not known:
        # Never spooled, or its one-shot answer already read: a definite answer, never a wait.
        return {"ok": True, "run_id": run_id, "state": UNKNOWN_RUN}
    try:
        got = store.status({"run_id": run_id})
    except (ValueError, OSError, sqlite3.Error) as exc:
        raise ValueError(f"the run's result could not be read: {exc}") from exc
    if got.get("status") != "complete":
        return {"ok": True, "run_id": run_id, "state": "pending"}
    result = got.get("result") if isinstance(got.get("result"), dict) else {}
    reasons = [str(r) for r in result.get("reasons") or [] if isinstance(r, str)]
    return {
        "ok": True,
        "run_id": run_id,
        "state": "complete",
        "status": str(result.get("status") or ""),
        "reasons": reasons,
    }


def dispatch(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Root only (the verb table's gate)."""
    store = getattr(broker, "establishment", None)
    if action == "library_stock_submit":
        return submit(store, request)
    if action == "library_stock_status":
        return status(store, request)
    raise ValueError(f"unsupported library stock action: {action}")


__all__ = [
    "SMD_STOCKED",
    "VERBS",
    "dispatch",
    "example_registry",
    "held",
    "kind_refusal",
    "status",
    "submission",
    "submit",
]
