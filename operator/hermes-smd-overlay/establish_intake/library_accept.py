"""Root-side writer of a firm's acceptance of a Word file for a kind of document.

WHAT IT DOES. Given an acceptance (the kind, the attorney or none, the library
file and version, the contract, the file's bytes, who said yes and when, and the
accepted file it says it replaces), it checks the acceptance, computes the bytes'
sha256, calls the pure :func:`shared.library_ledger.accept` for the new ledger,
and writes the vault so the spec applier installs both:

    vaults/<slug>/library/files/<sha256>.docx      the bytes, written FIRST
    vaults/<slug>/library/accepted.previous.json   the ledger before this write
    vaults/<slug>/library/accepted.json            the new ledger, written LAST

then waits for the applier's manifest to record the new ledger
(``library_source_digest``), the same honest ``installed`` versus
``accepted_pending_install`` answer the other intake scopes give.

REFUSED, AND NOTHING WRITTEN, when: the kind is not a slot of the document-kind
registry (:data:`DOCUMENT_CLASSES` and :data:`KIND_VARIANTS`, pinned to
``operator/contracts/document-kinds.yaml`` by ``tests/document-kinds-registry.test.ts``;
a kind with variants is accepted only as ``<kind>.<variant>``, checked by the
shared ``library_ledger.slot_problems``); the contract is not one the ledger
holds; the bytes are not a Word package; the bytes fail the no-client-text
check (``establish_intake/blank_form.py``), which judges a ``prototypes`` file
(a demand reference) strictly: its body may hold its declared ``PROTO:<kind>``
tags and nothing else, because the demand writer replaces every word of a
prototype, so a sample paragraph is refused (2026-11-25; until then every
prototypes file was refused); the slot's accepted file is not the
one the acceptance says it replaces; or the ledger cannot hold the entry.

AN EXAMPLE (contract ``example``, 2026-12-03) is one of the firm's own finished
documents, kept whole, whose wording and voice a first draft of the kind
follows. It is the one contract the no-client-text check does not judge: a
finished document holds its own case's words by design, and a draft never
copies them (the drafter is told an example gives FORMAT and VOICE, never
facts). It still must be a Word package. It may name the set type it is
(:data:`EXAMPLE_SET_TYPES`), and must for a discovery kind; it is refused for a
kind no draft reads an example for (:data:`EXAMPLE_KINDS`); several examples are
accepted for one slot, in order, and an example replaces nothing. Until the
seat's ``logic_in_code.library_examples`` switch is an exact ``enforce`` an
example is refused and nothing is written: a seat on an older image reads a
ledger holding one as unusable, so none goes in before every seat reads it.

HOW IT IS REACHED (design 2026-11-06, piece 3b). A firm administrator chooses one
of the documents a "set up our ..." job listed; the broker checks the choice in
code (``workspace_broker/library_setup_choose.py``); the drafting lane's job
makes and files the library file; the broker spools a run in the shape of
:data:`SUBMISSION_FIELDS` (``library_setup_accept_submit``, root only), and
``EstablishIntake._process`` dispatches the ``library_accept`` scope here
(``_install_library``), which :func:`read_run` reads. All of it is behind the
seat's ``logic_in_code.library_setup`` switch; off, no run is ever spooled.

SMD's stocking of an example (not behind that switch, only the examples switch)
reaches the same dispatch from the firm's ops
workspace: the root seat command ``jobs.library_stock_seat`` hands the pair to
the root-only broker verb ``library_stock_submit``
(``workspace_broker/library_stock_verbs.py``), which spools contract ``example``
only. It may name ``source_matter_id``; no ledger entry carries it yet (an
older image refuses a ledger holding a key it does not know).

No model call. Claimed ``accepted_by`` is provenance, not authorization, as
``instructed_by`` is for the other scopes.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from establish_intake import blank_form
from establish_intake.intake import (
    STATUS_ACCEPTED_PENDING,
    STATUS_ERROR,
    STATUS_INSTALLED,
    STATUS_REJECTED,
)
from shared import library_ledger as L
from shared import logic_in_code
from spec_applier import library as lib
from spec_applier.applier import SpecApplyError

SCOPE = "library_accept"
EXAMPLES_HELD = "this seat does not accept examples yet (logic_in_code.library_examples is off); nothing written"
#: The code of a file that still holds hidden data of the matter it came from (:func:`hidden_refusals`).
HIDDEN_DATA_LEFT = "hidden_data_left"
COURT_FORM_ELSEWHERE = "a served court form is kept by establish_intake.library_form, not as a Word file; nothing written"
SUBMISSION = "submission.json"
COPY_NAME = "file.docx"

#: The document-kind registry's keys, in its order (``operator/contracts/document-kinds.yaml``).
DOCUMENT_CLASSES = (
    "discovery_set",
    "discovery_response",
    "demand_letter",
    "mediation_brief",
    "memo",
    "depo_outline",
    "letter",
    "settlement_statement",
    "separate_statement",
    "motion_package",
    "minors_compromise",
    "trial_binder",
    "production_list",
    "medical_chronology",
    "pleadings_chart",
    "osc_response",
    "complaint",
    "cross_complaint",
    "answer",
)

#: The registry's variants, for the kinds that have them (the rest have none).
KIND_VARIANTS: dict[str, tuple[str, ...]] = {
    "demand_letter": ("pre_suit", "litigation"),
}
#: Every kind to its variants, the shape ``library_ledger.slot_problems`` reads.
REGISTRY: dict[str, tuple[str, ...]] = {k: KIND_VARIANTS.get(k, ()) for k in DOCUMENT_CLASSES}
#: The key of an example's kind the registry does not name (2026-12-22): a kind
#: the firm's own papers showed, named by the reader that read them (the keeper's
#: reader pass, or the lead's ``examples-keep``). The firm's papers decide which
#: kinds exist, never a list typed here: any such key is a slot an example may go
#: in. Lowercase letters, digits and underscores, so it is one path segment; never
#: a registry kind (those take the slots listed below, a kind with variants one of
#: its variants). Read by the broker (workspace_broker/library_stock_verbs.py) as
#: a constant, so it stays a plain string.
OPEN_EXAMPLE_KIND = r"[a-z][a-z0-9_]{1,47}"


def open_example_kind(kind: str) -> bool:
    """A kind no list names that an example may still be accepted for (:data:`OPEN_EXAMPLE_KIND`)."""
    return bool(re.fullmatch(OPEN_EXAMPLE_KIND, kind or "")) and kind not in REGISTRY


#: The examples one slot (kind, set type, attorney) holds at most, and the most
#: open kinds a firm's ledger holds: the workspace keeps under both
#: (workrunner_adapters/library_find.PER_ATTORNEY and MAX_KINDS, pinned by test),
#: and this writer, the last gate, refuses past them.
EXAMPLES_PER_SLOT = 3
MAX_OPEN_KINDS = 80


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 2:
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


def kind_form(name: str) -> str:
    """One comparison form of a kind's name (casefolded, each word's plural ending
    dropped, every other character gone): two names in one form are one kind. The
    workspace's ``library_find.form``, pinned to this by test."""
    return "".join(_singular(w) for w in re.findall(r"[a-z0-9]+", (name or "").casefold()))


def _registry_twin(kind: str) -> str:
    """The registry kind or slot an open kind is a spelling of, or ''."""
    if not open_example_kind(kind):
        return ""
    want = kind_form(kind)
    for slot in (*REGISTRY, *EXAMPLE_KINDS):
        if kind_form(slot) == want or kind_form(slot.split(".", 1)[0]) == want:
            return slot
    return ""


#: The set types an example of each discovery kind may name: the sets the
#: drafting job writes (``jobs/drafting/set_items.WORDS``) and, for a response,
#: the sets it answers (``jobs/drafting/set_types.SET_TYPES``). Pinned to both by
#: ``runners/jobs/tests/test_drafting_library_examples.py``.
EXAMPLE_SET_TYPES: dict[str, tuple[str, ...]] = {
    "discovery_set": (
        "special_interrogatories",
        "requests_for_admission",
        "requests_for_production",
    ),
    "discovery_response": (
        "special_interrogatories",
        "requests_for_production",
        "form_interrogatories",
        "requests_for_admission",
    ),
}
#: The kinds an example may be accepted for: every slot of the registry
#: (``contracts/document-kinds.yaml``; ``jobs/library_setup/stock.EXAMPLE_KINDS``,
#: both pinned to it by ``tests/document-kinds-registry.test.ts``), a kind with
#: variants one slot per variant. Every kind since 2026-12-22: the firm's ops
#: workspace's lead lays out any kind's slot, its finished papers included, so an
#: example of any kind is read (until then a complaint had no slot to go in).
EXAMPLE_KINDS = (
    "discovery_set",
    "discovery_response",
    # a demand's example is its variant's own (``jobs/demand/library_pick.pick_example``)
    "demand_letter.pre_suit",
    "demand_letter.litigation",
    "mediation_brief",
    "memo",
    "depo_outline",
    "letter",
    "settlement_statement",
    "separate_statement",
    "motion_package",
    "minors_compromise",
    "trial_binder",
    "production_list",
    "medical_chronology",
    "pleadings_chart",
    "osc_response",
    "complaint",
    "cross_complaint",
    "answer",
)
#: A demand prototype's tag, the only words its body may hold (``demand/house.py``).
PROTO_TAG = re.compile(r"\APROTO:\w+\Z")
#: Why a prototypes file with no declared tag is refused.
PROTOTYPES_UNTAGGED = (
    "a prototypes file (a demand reference) must declare its PROTO:<kind> tags; "
    "its body is judged to hold those and nothing else"
)

MAX_FIXED_STRINGS = 200
MAX_FIXED_CHARS = 300

#: The run's ``submission.json``, rebuilt broker-side from a bounded set. The
#: file's bytes travel beside it as ``file.docx``, both broker-written (uid-checked).
SUBMISSION_FIELDS: dict[str, str] = {
    "scope": f'"{SCOPE}"',
    "phase": '"install"',
    "run_id": "the run's id",
    "created_at": "ISO 8601 UTC",
    "acceptance.kind": "a slot of operator/contracts/document-kinds.yaml: <kind> or <kind>.<variant>",
    "acceptance.attorney": "the attorney key, or null for the firm's own file",
    "acceptance.file_id": "the file in the library",
    "acceptance.version": "the accepted saved version",
    "acceptance.contract": '"styles", "marked", "prototypes" (a demand reference: its body holds its tags only) '
    'or "example" (a finished document of the firm\'s, kept whole)',
    "acceptance.accepted_by": "who said yes",
    "acceptance.accepted_at": "when, ISO 8601 UTC",
    "acceptance.sha256": "the broker's sha256 of file.docx",
    "acceptance.fixed_strings": "the form's fixed text, a list of strings",
    "acceptance.replaces": "the slot's accepted file this replaces {file_id, version, sha256}, or null",
    "acceptance.chart_source": "a memo's tables' look from another file {from, file_id, sha256}, or null",
    "acceptance.set_type": "an example's set type (EXAMPLE_SET_TYPES), or null",
    "acceptance.source_matter_id": "the matter an example's filed paper came from, or null",
}

_ACCEPTANCE_KEYS = frozenset(
    k.split(".", 1)[1] for k in SUBMISSION_FIELDS if k.startswith("acceptance.")
)


@dataclass(frozen=True)
class Acceptance:
    kind: str
    attorney: str | None
    file_id: str
    version: str
    contract: str
    accepted_by: str
    accepted_at: str
    data: bytes = field(repr=False)
    fixed_strings: tuple[str, ...] = ()
    replaces: L.Replaced | None = None
    chart_source: dict[str, str] | None = None
    set_type: str | None = None
    source_matter_id: str | None = None


@dataclass(frozen=True)
class AcceptResult:
    status: str
    reasons: tuple[str, ...] = ()
    sha256: str = ""
    ledger_digest: str = ""
    unchanged: bool = False
    fixed_used: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "scope": SCOPE,
            "status": self.status,
            "reasons": list(self.reasons),
            "sha256": self.sha256,
            "ledger_digest": self.ledger_digest,
            "unchanged": self.unchanged,
            "fixed_used": list(self.fixed_used),
        }


# ---- the spool shape -----------------------------------------------------------------


def _replaced(raw: Any) -> tuple[L.Replaced | None, list[str]]:
    if raw is None:
        return None, []
    if not isinstance(raw, dict) or set(raw) != {"file_id", "version", "sha256"}:
        return None, ["acceptance.replaces must be null or {file_id, version, sha256}"]
    if not all(isinstance(raw[k], str) and raw[k] for k in raw):
        return None, ["acceptance.replaces has an empty field"]
    return L.Replaced(raw["file_id"], raw["version"], raw["sha256"]), []


def parse_submission(sub: Any, data: bytes) -> tuple[Acceptance | None, list[str]]:
    """The acceptance a submission and its file describe, or every reason not."""
    if not isinstance(sub, dict) or sub.get("scope") != SCOPE or sub.get("phase") != "install":
        return None, [f"not a {SCOPE} install submission"]
    raw = sub.get("acceptance")
    if isinstance(raw, dict) and "chart_source" not in raw:
        # Optional: a broker built before memos took another file's chart look sends none.
        raw = {**raw, "chart_source": None}
    for optional in ("set_type", "source_matter_id"):
        if isinstance(raw, dict) and optional not in raw:
            # Optional: only an example names one, and a broker built before it sends none.
            raw = {**raw, optional: None}
    if not isinstance(raw, dict) or set(raw) != _ACCEPTANCE_KEYS:
        return None, [f"acceptance must carry exactly {sorted(_ACCEPTANCE_KEYS)}"]
    problems = [
        f"acceptance.{k} must be a string"
        for k in sorted(
            _ACCEPTANCE_KEYS
            - {
                "attorney",
                "fixed_strings",
                "replaces",
                "chart_source",
                "set_type",
                "source_matter_id",
            }
        )
        if not isinstance(raw[k], str)
    ]
    if raw["attorney"] is not None and not isinstance(raw["attorney"], str):
        problems.append("acceptance.attorney must be a string or null")
    problems += [
        f"acceptance.{k} must be a string or null"
        for k in ("set_type", "source_matter_id")
        if raw[k] is not None and not isinstance(raw[k], str)
    ]
    fixed = raw["fixed_strings"]
    if not isinstance(fixed, list) or not all(isinstance(s, str) for s in fixed):
        problems.append("acceptance.fixed_strings must be a list of strings")
    replaces, rep_problems = _replaced(raw["replaces"])
    problems += rep_problems
    problems += L.chart_source_problems("acceptance", raw["chart_source"])
    if not problems and hashlib.sha256(data).hexdigest() != raw["sha256"]:
        problems.append("file.docx does not hash to the submission's sha256")
    if problems:
        return None, problems
    return (
        Acceptance(
            kind=raw["kind"],
            attorney=raw["attorney"],
            file_id=raw["file_id"],
            version=raw["version"],
            contract=raw["contract"],
            accepted_by=raw["accepted_by"],
            accepted_at=raw["accepted_at"],
            data=data,
            fixed_strings=tuple(fixed),
            replaces=replaces,
            chart_source=dict(raw["chart_source"])
            if isinstance(raw["chart_source"], dict)
            else None,
            set_type=raw["set_type"],
            source_matter_id=raw["source_matter_id"],
        ),
        [],
    )


def read_run(run_dir: Path, broker_uid: int | None) -> tuple[Acceptance | None, list[str]]:
    """Read a ``library_accept`` run directory; both files must be the broker's."""
    problems: list[str] = []
    paths = (run_dir / SUBMISSION, run_dir / COPY_NAME)
    for path in paths:
        try:
            uid = path.stat().st_uid
        except OSError as exc:
            problems.append(f"{path.name}: unreadable ({type(exc).__name__})")
            continue
        if broker_uid is not None and uid != broker_uid:
            problems.append(f"{path.name}: not written by the workspace broker")
    if problems:
        return None, problems
    try:
        sub = json.loads(paths[0].read_text("utf-8"))
        data = paths[1].read_bytes()
    except (OSError, ValueError) as exc:
        return None, [f"the run cannot be read ({type(exc).__name__})"]
    return parse_submission(sub, data)


# ---- the checks ------------------------------------------------------------------------


def refusals(acc: Acceptance) -> tuple[list[str], tuple[str, ...]]:
    """Every reason this acceptance is refused before anything is written, and
    the fixed strings the no-client-text check found in use."""
    out: list[str] = []
    if not (acc.contract == L.EXAMPLE and open_example_kind(acc.kind)):
        out += L.slot_problems(acc.kind, REGISTRY)
    if acc.contract == L.COURT_FORM:
        # A served court form is a PDF with its own description; its writer is
        # ``establish_intake.library_form``, never this Word-file acceptance.
        out.append(COURT_FORM_ELSEWHERE)
    elif acc.contract not in L.CONTRACTS:
        out.append(f"contract {acc.contract!r} is not one of {list(L.CONTRACTS)}")
    if len(acc.fixed_strings) > MAX_FIXED_STRINGS or any(
        len(s) > MAX_FIXED_CHARS for s in acc.fixed_strings
    ):
        out.append(
            f"at most {MAX_FIXED_STRINGS} fixed strings of at most {MAX_FIXED_CHARS} characters"
        )
    out += _set_type_refusals(acc) + _example_held(acc)
    if acc.contract == L.EXAMPLE and (twin := _registry_twin(acc.kind)):
        out.append(
            f"kind_is_a_registry_kind: {acc.kind!r} is a spelling of {twin!r}; nothing written"
        )
    if len(acc.data) > lib.MAX_COPY_BYTES:
        # The applier refuses a larger copy, and with it the whole new ledger.
        out.append(
            f"too_large: the file is over the {lib.MAX_COPY_BYTES}-byte ceiling on a library copy"
        )
    if not blank_form.is_word_package(acc.data):
        return [*out, "the file is not a Word document package (.docx)"], ()
    out += hidden_refusals(acc.data)
    if acc.contract == L.EXAMPLE:
        # A finished document of the firm's, kept whole: its case words are the
        # point of it, and a draft takes only its format and voice (module doc).
        return out, ()
    document_fixed = None
    if acc.contract == L.PROTOTYPES:
        # A prototypes file is judged strictly: its body may hold its PROTO:<kind>
        # tags and nothing else, since the demand writer never uses a
        # prototype's words; a sample paragraph is refused, never passed.
        document_fixed = [s for s in acc.fixed_strings if PROTO_TAG.match(s.strip())]
        if not document_fixed:
            out.append(PROTOTYPES_UNTAGGED)
    checked = blank_form.check(acc.data, acc.fixed_strings, document_fixed=document_fixed)
    out += [f"no-client-text check: {p}" for p in checked.problems]
    return out, checked.fixed_used


def hidden_refusals(data: bytes) -> list[str]:
    """The hidden data a Word file of any contract still holds from the matter it came from, by kind of data
    and never a value: the filing check's own reading (``records_contract.borrowed.left``), so a file this
    writer accepts is never refused at filing for what it came with. The makers clean it first
    (``jobs.firmbase.adopt.library_clean``); this is the last gate."""
    from records_contract import borrowed

    left = borrowed.left(data, own_file=False)
    return [f"{HIDDEN_DATA_LEFT}: {', '.join(left)}"] if left else []


def _example_held(acc: Acceptance) -> list[str]:
    """An example is refused until the seat's switch is an exact enforce (module doc)."""
    if acc.contract != L.EXAMPLE:
        return []
    switch = logic_in_code.load_switch(logic_in_code.LIBRARY_EXAMPLES)
    if switch.mode == logic_in_code.ENFORCE and switch.error is None:
        return []
    return [EXAMPLES_HELD]


def _set_type_refusals(acc: Acceptance) -> list[str]:
    if (
        acc.contract == L.EXAMPLE
        and acc.kind not in EXAMPLE_KINDS
        and not open_example_kind(acc.kind)
    ):
        return [
            f"no document of kind {acc.kind!r} is drafted from an example ({list(EXAMPLE_KINDS)})"
        ]
    allowed = EXAMPLE_SET_TYPES.get(acc.kind, ())
    if acc.contract == L.EXAMPLE and allowed and acc.set_type is None:
        return [f"a {acc.kind} example must say which kind of set it is ({list(allowed)})"]
    if acc.set_type is None:
        return []
    if acc.contract != L.EXAMPLE:
        return ["only an example names a set type"]
    if acc.set_type not in allowed:
        return [
            f"set type {acc.set_type!r} is not one a {acc.kind} example may name ({list(allowed)})"
        ]
    return []


def _example_ledger_problems(ledger: L.Ledger, acc: Acceptance, digest: str) -> list[str]:
    """An example's refusals the ledger decides: one file under two kinds, a
    second spelling of a kind it holds, a full slot, too many open kinds."""
    out: list[str] = []
    examples = [e for e in ledger.entries if e.is_example]
    if any(e.sha256 == digest and e.kind != acc.kind for e in examples):
        out.append(
            "sha_held_under_another_kind: this file is an example of another kind; nothing written"
        )
    open_kinds = {e.kind for e in examples if open_example_kind(e.kind)}
    twin = next(
        (k for k in open_kinds if k != acc.kind and kind_form(k) == kind_form(acc.kind)), ""
    )
    if twin:
        out.append(f"kind_is_a_held_kind: {acc.kind!r} is a spelling of {twin!r}; nothing written")
    same = ledger.examples_for(acc.kind, acc.set_type, acc.attorney)
    if len(same) >= EXAMPLES_PER_SLOT and all(e.sha256 != digest for e in same):
        out.append(f"slot_full: the slot holds {EXAMPLES_PER_SLOT} examples; nothing written")
    if (
        open_example_kind(acc.kind)
        and acc.kind not in open_kinds
        and len(open_kinds) >= MAX_OPEN_KINDS
    ):
        out.append(
            f"kinds_cap: the library holds {MAX_OPEN_KINDS} kinds no list names; nothing written"
        )
    return out


def _slot_problems(ledger: L.Ledger, acc: Acceptance, digest: str = "") -> list[str]:
    if acc.contract == L.EXAMPLE:
        # An example joins its slot's list; it replaces nothing.
        if acc.replaces is not None:
            return ["an example replaces nothing; nothing written"]
        return _example_ledger_problems(ledger, acc, digest)
    current = ledger.entry_for(acc.kind, acc.attorney)
    now = L.Replaced(current.file_id, current.version, current.sha256) if current else None
    if now == acc.replaces:
        return []
    return [
        "the slot's accepted file is not the one this acceptance says it replaces; nothing written"
    ]


# ---- the write ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Vault:
    """Where and how the writer reaches the vault and the seat's manifest."""

    s3_client: Any
    bucket: str
    slug: str
    spec_dir: Path
    sleep_fn: Callable[[float], None] = time.sleep
    now_fn: Callable[[], float] = time.time
    converge_timeout: float = 90.0
    converge_interval: float = 3.0


def _put(vault: Vault, key: str, body: bytes, content_type: str) -> None:
    """PUT then read back; raises SpecApplyError when the read-back differs."""
    vault.s3_client.put_object(Bucket=vault.bucket, Key=key, Body=body, ContentType=content_type)
    if lib.get_object(vault.s3_client, vault.bucket, key) != body:
        raise SpecApplyError(f"the read-back of {key} does not match what was written")


def _converged(vault: Vault, digest: str) -> bool:
    deadline = vault.now_fn() + vault.converge_timeout
    while True:
        try:
            manifest = lib.read_manifest(Path(vault.spec_dir))
        except SpecApplyError:
            manifest = None
        if manifest is not None and manifest.get(lib.SOURCE_KEY) == digest:
            return True
        if vault.now_fn() >= deadline:
            return False
        vault.sleep_fn(vault.converge_interval)


def _current_ledger(vault: Vault) -> tuple[bytes | None, L.Ledger | None, str]:
    try:
        current = lib.get_object(vault.s3_client, vault.bucket, lib.ledger_key(vault.slug))
    except SpecApplyError as exc:
        return None, None, f"the vault's ledger could not be read: {exc}"
    if current is None:
        return None, L.Ledger(), ""
    try:
        return current, L.parse_ledger(current), ""
    except L.LedgerInvalid as exc:
        return current, None, f"the vault's ledger is invalid, so nothing was written: {exc}"


def _entry(acc: Acceptance, digest: str) -> L.Entry:
    return L.Entry(
        kind=acc.kind,
        attorney=acc.attorney,
        file_id=acc.file_id,
        version=acc.version,
        sha256=digest,
        contract=acc.contract,
        accepted_by=acc.accepted_by,
        accepted_at=acc.accepted_at,
        chart_source=acc.chart_source,
        set_type=acc.set_type,
        # acc.source_matter_id is read and not written: an older image refuses a whole
        # ledger holding a key it does not know, so a rollback would lose the library.
    )


def _write(
    vault: Vault, acc: Acceptance, digest: str, current: bytes | None, new_raw: bytes
) -> str:
    """The copy, the previous generation, the ledger, in that order; '' or the fault."""
    try:
        _put(vault, lib.copy_key(vault.slug, digest), acc.data, "application/octet-stream")
        if current is not None:
            _put(vault, lib.previous_ledger_key(vault.slug), current, "application/json")
        _put(vault, lib.ledger_key(vault.slug), new_raw, "application/json")
    except Exception as exc:  # noqa: BLE001 (any vault fault answers, never raises)
        return f"the vault write failed: {exc}"
    return ""


def accept_file(acc: Acceptance, vault: Vault) -> AcceptResult:
    """Check ``acc``, write the copy and the new ledger to the vault, wait for the seat."""
    problems, fixed_used = refusals(acc)
    digest = hashlib.sha256(acc.data).hexdigest()
    if problems:
        return AcceptResult(STATUS_REJECTED, tuple(problems), digest)
    current, ledger, fault = _current_ledger(vault)
    if ledger is None:
        return AcceptResult(STATUS_ERROR, (fault,), digest)
    slot = _slot_problems(ledger, acc, digest)
    if slot:
        return AcceptResult(STATUS_REJECTED, tuple(slot), digest)
    try:
        new = L.accept(ledger, _entry(acc, digest))
    except L.AcceptanceInvalid as exc:
        return AcceptResult(STATUS_REJECTED, (str(exc),), digest)
    if new == ledger and current is not None:
        done = _converged(vault, hashlib.sha256(current).hexdigest())
        status = STATUS_INSTALLED if done else STATUS_ACCEPTED_PENDING
        return AcceptResult(
            status, ("this file was already accepted; nothing changed",), digest, unchanged=True
        )
    new_raw = L.dump_ledger(new)
    fault = _write(vault, acc, digest, current, new_raw)
    if fault:
        return AcceptResult(STATUS_ERROR, (fault,), digest)
    ledger_digest = hashlib.sha256(new_raw).hexdigest()
    done = _converged(vault, ledger_digest)
    reasons: Sequence[str] = (
        ()
        if done
        else ("the seat has not installed it yet; it applies on the applier's next poll",)
    )
    return AcceptResult(
        STATUS_INSTALLED if done else STATUS_ACCEPTED_PENDING,
        tuple(reasons),
        digest,
        ledger_digest,
        fixed_used=fixed_used,
    )


__all__ = [
    "COPY_NAME",
    "DOCUMENT_CLASSES",
    "EXAMPLE_KINDS",
    "EXAMPLE_SET_TYPES",
    "SCOPE",
    "SUBMISSION",
    "SUBMISSION_FIELDS",
    "Acceptance",
    "AcceptResult",
    "Vault",
    "accept_file",
    "parse_submission",
    "read_run",
    "refusals",
]
