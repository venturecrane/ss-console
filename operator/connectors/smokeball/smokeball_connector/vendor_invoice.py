"""Vendor invoice intake: read an emailed invoice, stage it as an UNFINALIZED expense.

A firm's office manager forwards the vendor bills that arrive by email (records
copying, court reporters, filing services) and somebody keys each one into the
matter's expenses by hand. This module is the connector half of doing that for
her: ``read_attachment`` turns the emailed PDF into text the skill can extract
from, and ``stage_vendor_invoice`` writes one unfinalized expense and files the
PDF beside it. This module decides nothing about money it was not handed and
never finalizes anything.

WHICH MATTER IS NOT A JUDGEMENT EITHER, SINCE 2026-09-18. An invoice naming only
the client, on a tenant carrying two open matters for that client, was staged on
one of them, because the skill's correct prose ("resolve from two facts, flag
what you cannot place") left the question inside the model's head. The matter now
arrives as a RESOLUTION: ``matter_resolution.resolve_matter`` searches the tenant
and mints a token only on a ``unique`` verdict, and the write below refuses
without one, refuses a token issued for a different matter, and spends the token
at the POST so one resolution can never write two entries. There is no argument
by which a matter can be asserted.

THE MONEY INVARIANT IS STRUCTURAL, NOT A RULE THE MODEL FOLLOWS.

* ``finalized`` is always ``False``. No tool argument, no config key, and no
  environment variable reaches it. Finalizing an entry is the firm's act,
  never the Operator's.
* ``costType``, ``isBillable``, ``activityCode`` and ``staffId`` come ONLY from
  the seat's authored ``vendor_invoice_intake`` block in its live customer.yaml
  (the same config-as-data read ``library.py`` does for the document library).
  The tool has no parameter for any of them, so the model cannot set them.
  Unauthored, each is OMITTED and Smokeball applies its own default; the result
  names every field left to the default (``defaulted``) so the reply says so.
  An authored value that does not parse REFUSES the write: a typo in how the
  firm bills is not the same fact as the firm never saying.
* The subject and description are composed HERE from the four extracted facts
  and the file name. No free-text argument exists for either.

EVERY WAY TO BE UNSURE CREATES NOTHING. A duplicate, a near duplicate, a ledger
that could not be read to its end, an attachment whose bytes changed between
the read and the write, and text naming another matter's number all return a
status and write nothing. After the write, the entry is read back and checked
(finalized false, amount equal); a check that fails is reported plainly and the
entry is never deleted on the connector's own motion. If filing the PDF fails
after the expense exists, the result says so with the expense id.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from . import letter_pages, logic_gate, logic_in_code, outcome_ledger, paper_on_file
from .attachment_source import fetch_bytes
from .client import SmokeballApiError, SmokeballWriteError
from .extract import MECHANICAL_METHODS, METHOD_XLSX_OPERATOR
from .expense_ledger import classify_against_ledger, read_whole_ledger, row_amount
from .cited_facts import AMOUNT_LABELS, NOT_PRINTED, PRINTED, confirm_in_text
from .letter_pages import FILED_PAGES, SCANNED_PAGES, PageReadError
from .printed_dates import date_from_printed
from .printed_money import positive_money
from .library import CUSTOMER_YAML_ENV, DEFAULT_CUSTOMER_YAML, find_folder_id
from .readback import MISMATCH, confirmed, prove_file, shortfall
from .resolution_token import ResolutionRefused
from .resolution_token import consume as consume_resolution
from .resolution_token import verify as verify_resolution
from .task_update import MatterReferenceMismatch
from .xlsx_io import is_xlsx
from . import seat_config

# ---- Reading the attachment -----------------------------------------------

#: The extraction roads whose text is returned as readable: the file's own text
#: layer. A machine transcription of a scan (``vision``/``vision_cached``) is
#: never one of them, however it got into the cache. A spreadsheet is readable
#: but can never feed a money write: ``stage_vendor_invoice`` refuses one below.
#: ``mixed`` (typed pages plus scanned pages nobody read) is not one either: an
#: invoice whose figures may sit on an unread page is flagged ``scanned``, the
#: way a wholly scanned one is, and never keyed from its typed pages alone. Its
#: pages once read come back ``vision_cached``, which is not readable here.
_READABLE_METHODS = frozenset({*MECHANICAL_METHODS, METHOD_XLSX_OPERATOR})

#: Why an attachment is unreadable. Closed set; the skill turns each into a
#: flag line, never into a guess at the content.
REASON_IMAGE = "image"
REASON_EMAIL_MESSAGE = "email_message"
REASON_SCANNED = "scanned"
REASON_UNSUPPORTED = "unsupported"
REASON_EMPTY = "empty"

_IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "heic", "heif", "webp"})
_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", b"II*\x00", b"MM\x00*")
_EMAIL_EXTENSIONS = frozenset({"eml", "msg"})
_EMAIL_HEADER = re.compile(
    rb"^(?:Received|Return-Path|Delivered-To|MIME-Version|Message-ID|From|To|Subject|Date|X-[A-Za-z0-9-]+):",
    re.IGNORECASE,
)

#: An invoice is a page or two. Anything longer is truncated, and says so.
MAX_TEXT_CHARS = 100_000


def _extension(file_name: str) -> str:
    return file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""


def _refused_type(blob: bytes, file_name: str) -> str | None:
    """An image or an email message is refused BEFORE extraction runs, because
    the generic plain-text fallback would otherwise hand back an .eml's raw
    headers as if they were an invoice."""
    ext = _extension(file_name)
    if ext in _IMAGE_EXTENSIONS or blob.startswith(_IMAGE_MAGIC):
        return REASON_IMAGE
    if ext in _EMAIL_EXTENSIONS or (not blob.startswith(b"%PDF") and _EMAIL_HEADER.match(blob[:200])):
        return REASON_EMAIL_MESSAGE
    return None


def read_attachment(client: Any, download_url: str, file_name: str) -> dict[str, Any]:
    """Read an emailed attachment's TEXT from either form of attachment
    reference (``attachment_source.fetch_bytes``: a ``spool:<token>`` the mail
    tool wrote on this machine, or an allowlisted vendor URL), or return an
    explicit unreadable marker. Never initiates a vision read, and never returns
    a machine transcription as text.

    ``sha256`` is over the bytes read; ``stage_vendor_invoice`` reads the same
    reference again and refuses if the bytes differ, so what was read is what
    gets filed."""
    from .extract import UnsupportedDocumentError, extract_text_ex

    blob = fetch_bytes(client, download_url)
    out: dict[str, Any] = {
        "fileName": file_name,
        "sha256": hashlib.sha256(blob).hexdigest(),
        "byteLength": len(blob),
        "readable": False,
        "method": None,
        "text": "",
        "pages": None,
        "reason": None,
        "truncated": False,
    }
    refused = _refused_type(blob, file_name)
    if refused is not None:
        out["reason"] = refused
        return out
    try:
        result = extract_text_ex(blob, file_name=file_name, file_extension=_extension(file_name), allow_vision=False)
    except UnsupportedDocumentError:
        out["reason"] = REASON_UNSUPPORTED
        return out
    out["method"], out["pages"] = result.method, result.pages
    if result.method not in _READABLE_METHODS:
        out["reason"] = REASON_SCANNED
        return out
    if not result.text.strip():
        out["reason"] = REASON_EMPTY
        return out
    out["readable"] = True
    out["text"] = result.text[:MAX_TEXT_CHARS]
    out["truncated"] = len(result.text) > MAX_TEXT_CHARS
    return out


# ---- The seat's authored expense settings --------------------------------

CONFIG_BLOCK = "vendor_invoice_intake"

#: customer.yaml key -> Smokeball body field. The ONLY path by which any of
#: these four reaches a request body.
_CONFIG_FIELDS = {
    "cost_type": "costType",
    "is_billable": "isBillable",
    "activity_code": "activityCode",
    "staff_id": "staffId",
}
_CONFIG_KEYS = frozenset({*_CONFIG_FIELDS, "folder_name"})
_COST_TYPES = {"hard": "Hard", "soft": "Soft"}


@dataclass(frozen=True)
class ExpenseConfig:
    """What the firm authored. ``fields`` holds only authored body fields."""

    fields: dict[str, Any] = field(default_factory=dict)
    folder_name: str | None = None
    error: str | None = None
    ignored_keys: tuple[str, ...] = ()

    @property
    def defaulted(self) -> list[str]:
        return [wire for wire in _CONFIG_FIELDS.values() if wire not in self.fields]


def _parse_setting(key: str, value: Any) -> tuple[Any, str | None]:
    """One authored value, parsed (never cast). Returns ``(value, problem)``."""
    if key == "cost_type":
        norm = _COST_TYPES.get(value.strip().lower()) if isinstance(value, str) else None
        return (norm, None) if norm else (None, "cost_type must be Hard or Soft")
    if key == "is_billable":
        return (value, None) if isinstance(value, bool) else (None, "is_billable must be true or false")
    if isinstance(value, str) and value.strip():
        return value.strip(), None
    return None, f"{key} must be a non-empty string"


def parse_expense_config(block: Any) -> ExpenseConfig:
    """Parse the authored block. Absent is unauthored; malformed is an error."""
    if block is None:
        return ExpenseConfig()
    if not isinstance(block, dict):
        return ExpenseConfig(error=f"{CONFIG_BLOCK} must be a mapping")
    fields: dict[str, Any] = {}
    folder_name: str | None = None
    for key in sorted(_CONFIG_KEYS & set(block)):
        value, problem = _parse_setting(key, block[key])
        if problem:
            return ExpenseConfig(error=f"{CONFIG_BLOCK}.{problem}")
        if key == "folder_name":
            folder_name = value
        else:
            fields[_CONFIG_FIELDS[key]] = value
    ignored = tuple(sorted(str(k) for k in block if k not in _CONFIG_KEYS))
    return ExpenseConfig(fields=fields, folder_name=folder_name, ignored_keys=ignored)


def load_expense_config(path: str | None = None) -> ExpenseConfig:
    """Read the block off the seat's live customer.yaml. A file that is not
    there is unauthored (a local run has none); a file that will not parse is
    an error, because then nobody can say what the firm authored."""
    path = path or os.environ.get(CUSTOMER_YAML_ENV) or DEFAULT_CUSTOMER_YAML
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return ExpenseConfig()
    try:
        data = seat_config.parse(raw) or {}
    except Exception as exc:  # noqa: BLE001 - an unparseable config refuses the write, reported
        return ExpenseConfig(error=f"customer.yaml not parseable: {exc.__class__.__name__}")
    return parse_expense_config(data.get(CONFIG_BLOCK) if isinstance(data, dict) else None)


# ---- The invoice facts the skill extracted -------------------------------

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_NAME = 120


@dataclass(frozen=True)
class InvoiceFacts:
    vendor: str
    invoice_number: str
    invoice_date: str
    amount: Decimal


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def parse_amount(raw: Any) -> Decimal | None:
    """A positive dollar amount exactly as the invoice prints it ("$1,250.00",
    "1250.50", a split cents box "1250 00"), read by ``printed_money``, the one
    money reader every connector tool shares. None for anything that is not
    one positive figure, and for a float: "1250.0" is not a figure a page
    prints."""
    return positive_money(raw)


def parse_invoice(
    *, vendor: Any, invoice_number: Any, invoice_date: Any, amount: Any, sha256: Any
) -> tuple[InvoiceFacts | None, str | None]:
    """Validate the extracted facts. Returns ``(facts, None)`` or ``(None, why)``."""
    vendor_s, number_s = _clean(vendor), _clean(invoice_number)
    printed_date = date_from_printed(_clean(invoice_date))
    date_s = printed_date.isoformat() if printed_date else ""
    parsed_amount = parse_amount(amount)
    problems = [
        "vendor is empty" if not vendor_s else "",
        "invoice_number is empty or has no letters or digits" if not re.search(r"[A-Za-z0-9]", number_s) else "",
        "vendor or invoice_number is too long" if max(len(vendor_s), len(number_s)) > _MAX_NAME else "",
        "invoice_date must be an ISO date (YYYY-MM-DD)" if not date_s else "",
        "amount must be a positive figure with at most two decimals, e.g. 1250.00" if parsed_amount is None else "",
        "sha256 must be the 64-character hash read_attachment_text returned"
        if not _SHA_RE.match(_clean(sha256))
        else "",
    ]
    problems = [p for p in problems if p]
    if problems or parsed_amount is None:
        return None, "; ".join(problems)
    return InvoiceFacts(vendor_s, number_s, date_s, parsed_amount), None


# ---- Staging ----------------------------------------------------------------

#: The entry may take a moment to become readable after the 202; a 404 inside
#: this window is "not yet", anything else is an answer.
READBACK_ATTEMPTS = 5
READBACK_SECONDS = 1.0


def _refused(reason: str, **extra: Any) -> dict[str, Any]:
    return {"status": "refused", "reason": reason, "created": False, **extra}


def compose_entry(
    facts: InvoiceFacts,
    file_name: str,
    stamp: Callable[[str], str | None],
    source_note: str | None = None,
) -> tuple[str, str]:
    """The subject and description, composed in code from the extracted facts.
    The description carries the machine-provenance mark so a person reading the
    ledger can tell the Operator's entry from a colleague's. ``source_note``
    is composed by the caller from the LEDGER's record of where the invoice
    came from (a page range of a scanned bundle, read from paper), never from
    a tool argument."""
    subject = f"{facts.vendor} invoice {facts.invoice_number}"
    where = f" {source_note}" if source_note else ""
    description = stamp(
        f"Vendor invoice dated {facts.invoice_date}, source file {file_name}.{where} Staged unfinalized for review."
    )
    return subject, description or ""


def _page_bounds(first_page: Any, last_page: Any) -> tuple[tuple[int, int] | None, str | None]:
    """``((first, last), None)`` for a page range, ``(None, None)`` when neither
    was given, ``(None, problem)`` for anything else."""
    if first_page is None and last_page is None:
        return None, None
    try:
        first, last = int(first_page), int(last_page)
    except (TypeError, ValueError):
        return None, "first_page and last_page must both be whole page numbers, or both be omitted"
    if first < 1 or last < first:
        return None, f"pages {first_page}-{last_page} are not a page range"
    return (first, last), None


def build_expense_body(facts: InvoiceFacts, subject: str, description: str, cfg: ExpenseConfig) -> dict[str, Any]:
    """The POST body. ``finalized`` is the literal False, and it is written LAST
    so no merge of authored fields can overwrite it."""
    price = float(facts.amount)
    if Decimal(repr(price)) != facts.amount:  # the wire number must be the exact figure
        raise ValueError(f"amount {facts.amount} does not survive JSON encoding exactly")
    body: dict[str, Any] = {
        "expenseDate": facts.invoice_date,
        "subject": subject,
        "description": description,
        "quantity": 1,
        "price": price,
    }
    body.update({k: v for k, v in cfg.fields.items() if k in ("costType", "isBillable", "activityCode", "staffId")})
    body["finalized"] = False
    return body


def _read_back(client: Any, matter_id: str, expense_id: str, facts: InvoiceFacts) -> dict[str, Any]:
    record: Any = None
    for attempt in range(READBACK_ATTEMPTS):
        try:
            record = client.get(f"/matters/{matter_id}/expenses/{expense_id}")
            break
        except SmokeballApiError as exc:
            if exc.status != 404:
                return {"verified": False, "problems": [f"the read-back failed: HTTP {exc.status}"]}
        if attempt < READBACK_ATTEMPTS - 1:
            time.sleep(READBACK_SECONDS)
    if not isinstance(record, dict):
        return {"verified": False, "problems": ["the entry could not be read back"]}
    problems = []
    if record.get("finalized") is not False:
        problems.append(f"the entry reads back finalized={record.get('finalized')!r}, expected false")
    amount = row_amount(record)
    if amount != facts.amount:
        problems.append(f"the entry reads back amount {amount}, expected {facts.amount}")
    return {"verified": not problems, "problems": problems, "finalized": record.get("finalized")}


def _file_invoice(client: Any, matter_id: str, file_name: str, blob: bytes, cfg: ExpenseConfig) -> dict[str, Any]:
    folder_id = find_folder_id(client, matter_id, cfg.folder_name) if cfg.folder_name else None
    note = None
    if cfg.folder_name and folder_id is None:
        note = f"folder {cfg.folder_name!r} was not found on this matter, so the file went to the matter root"
    looked = paper_on_file.look(client, matter_id, blob, file_name, folder_id)
    if looked.found:
        there = paper_on_file.answer(client, matter_id, looked.found, folder_id, firm_folder=True)
        where = (there["folder"] or {}).get("id")
        proof = {"ok": True, "detail": there["message"]}
        return {"filed": True, "fileId": there["fileId"], "folderId": where, "note": there["message"], "proof": proof}
    try:
        result = client.add_file(matter_id, file_name, blob, folder_id=folder_id)
    except Exception as exc:  # noqa: BLE001 - the expense already exists; the failure is reported, never raised
        return {"filed": False, "error": f"{exc.__class__.__name__}: {str(exc)[:300]}"}
    file_id = result.get("fileId") if isinstance(result, dict) else None
    proof = prove_file(client, matter_id, file_id, blob, file_name=file_name, folder_id=folder_id)
    return {"filed": True, "fileId": file_id, "folderId": folder_id, "note": note, "proof": proof}


def _verdict(out: dict[str, Any], readback: dict[str, Any], filed: dict[str, Any]) -> dict[str, Any]:
    """The shared read-back verdict (readback.py, 2026-10-13). ``staged_unverified``
    and ``staged_file_failed`` used to score ok; both are now
    ``status: readback_mismatch`` (SMD paged), and so is a PDF that filed but
    did not read back at its bytes. The stage's own word stays in
    ``stage_status``. ``readback`` already holds the expense read-back, so the
    verdict is ``readback_verdict``."""
    out["stage_status"] = out["status"]
    if not readback["verified"]:
        detail = "the expense entry: " + "; ".join(readback.get("problems") or ["not confirmed"])
        return shortfall(out, MISMATCH, detail, key="readback_verdict")
    if not filed["filed"]:
        detail = f"the expense is written but the invoice PDF did not file ({filed.get('error')})"
        return shortfall(out, MISMATCH, detail, key="readback_verdict")
    proof = filed.get("proof") or {}
    if not proof.get("ok"):
        return shortfall(out, proof["status"], "the invoice PDF: " + proof["detail"], key="readback_verdict")
    return confirmed(out, "the expense and its invoice PDF read back", key="readback_verdict")


def _source_note(sha: str, bounds: tuple[int, int] | None) -> tuple[str | None, bool]:
    """The description's note for a bill cut from a scanned bundle, and whether
    any of its pages was transcribed from paper. ``(None, False)`` for an
    emailed invoice PDF."""
    if bounds is None:
        return None, False
    from_scan = SCANNED_PAGES.any_in(sha, *bounds)
    read = "read from a scan" if from_scan else "read from the document's text"
    return f"Pages {bounds[0]}-{bounds[1]} of the scanned mail, {read}; check the figure against the paper.", from_scan


def _source_text(blob: bytes, file_name: str, bounds: tuple[int, int] | None) -> str | None:
    """The invoice's own text, read again from the bytes being filed, for
    nothing: the bill's pages of a bundle as its page read saw them, or an
    emailed PDF's text layer (the same road ``read_attachment`` reads; never a
    transcription). None when it cannot be read that way."""
    try:
        if bounds is not None:
            return letter_pages.span_text(blob, *bounds)
        from .extract import extract_text_ex

        result = extract_text_ex(blob, file_name=file_name, file_extension=_extension(file_name), allow_vision=False)
    except Exception:  # noqa: BLE001 - a source that cannot be read is its own status, never a failed stage
        return None
    return result.text if result.method in _READABLE_METHODS else None


def _amount_problem(text: str | None, amount: Decimal) -> tuple[str, str] | None:
    """(observation status, refusal) when the invoice's own pages do not print
    ``amount`` beside a total, amount, balance or due label; None when they do."""
    found = confirm_in_text(text, amount, AMOUNT_LABELS)
    if found == PRINTED:
        return None
    if found == NOT_PRINTED:
        return outcome_ledger.WOULD_REFUSE, (
            f"the amount {amount} is not printed beside a total, amount, balance or due label on the invoice's "
            "own pages; pass this invoice's total exactly as the bill prints it"
        )
    return (
        outcome_ledger.SOURCE_UNREADABLE,
        "the invoice's pages could not be read again to confirm the amount; read the attachment again",
    )


def _amount_gate(
    blob: bytes, file_name: str, sha: str, bounds: tuple[int, int] | None, amount: Decimal, where: tuple[str, str]
) -> str | None:
    """The refusal when the amount check fails and the seat enforces it. In
    ``observe`` the failure is recorded and the stage goes on as it always did."""
    problem = _amount_problem(_source_text(blob, file_name, bounds), amount)
    if problem is None:
        return None
    status, reason = problem
    matter_id, message_id = where
    return logic_gate.refusal(
        logic_in_code.PRINTED_SOURCE_CHECK,
        reason,
        tool=outcome_ledger.STAGE,
        status=status,
        sha256=sha,
        message_id=message_id,
        first_page=bounds[0] if bounds else None,
        last_page=bounds[1] if bounds else None,
        matter_id=matter_id,
    )


def _fetch_for_staging(
    client: Any,
    download_url: str,
    sha: str,
    bounds: tuple[int, int] | None,
    file_name: str,
    amount: Decimal,
    where: tuple[str, str],
) -> tuple[bytes, str] | dict[str, Any]:
    """The bytes to file beside the expense and their file name, or a refusal.
    Re-fetches and re-verifies the attachment, confirms the amount is printed
    on the invoice's own pages, and for a page range claims the pages in the
    filed-pages ledger and cuts them out. Keyed on the BYTES, like the letter
    filing, so a bill's pages cannot also be filed as a letter and a letter's
    pages cannot also be staged as a bill. A refusal after the claim releases
    it."""
    try:
        blob = fetch_bytes(client, download_url)
    except SmokeballWriteError as exc:
        return _refused(f"the attachment could not be fetched again: {exc}")
    if hashlib.sha256(blob).hexdigest() != sha:
        return _refused("the attachment's bytes changed since it was read; read it again before staging")
    if is_xlsx(blob):
        return _refused("a spreadsheet is never staged as an invoice; route it to a person")
    refusal = _amount_gate(blob, file_name, sha, bounds, amount, where)
    if refusal:
        return _refused(refusal)
    if bounds is None:
        return blob, file_name
    clash = FILED_PAGES.claim(sha, *bounds)
    if clash is not None:
        return _refused(f"page {clash} of this bundle was already filed in this session; nothing was created")
    try:
        cut = letter_pages.split_range(blob, *bounds)
    except PageReadError as exc:
        FILED_PAGES.release(sha, *bounds)
        return _refused(str(exc))
    return cut, letter_pages.safe_file_name(file_name, *bounds)


def _write_expense(
    client: Any,
    matter_id: str,
    facts: InvoiceFacts,
    subject: str,
    description: str,
    cfg: ExpenseConfig,
    file_name: str,
    blob: bytes,
) -> dict[str, Any]:
    """The one write: POST the unfinalized entry, read it back, file the PDF.
    Called only after the resolution is spent; nothing here refuses."""
    accepted = client.request(
        "POST", f"/matters/{matter_id}/expenses", json=build_expense_body(facts, subject, description, cfg)
    )
    expense_id = str(accepted.get("id") or "") if isinstance(accepted, dict) else ""
    readback = (
        _read_back(client, matter_id, expense_id, facts)
        if expense_id
        else {"verified": False, "problems": ["Smokeball accepted the entry but returned no id to read back"]}
    )
    filed = _file_invoice(client, matter_id, file_name, blob, cfg)
    status = "staged" if readback["verified"] else "staged_unverified"
    if status == "staged" and not filed["filed"]:
        status = "staged_file_failed"
    out = {
        "status": status,
        "created": True,
        "expense_id": expense_id or None,
        "matter_id": matter_id,
        "amount": str(facts.amount),
        "subject": subject,
        "file_id": filed.get("fileId"),
        "file": filed,
        "readback": readback,
        "defaulted": cfg.defaulted,
        "ignored_config_keys": list(cfg.ignored_keys),
    }
    return _verdict(out, readback, filed)


def _preflight(
    client: Any, matter_id: str, facts: InvoiceFacts, subject: str, description: str, verify_reference: Callable
) -> dict[str, Any] | None:
    """Every check that must pass before anything is written. None means go."""
    try:
        verify_reference(client, matter_id, subject, description)
    except MatterReferenceMismatch as exc:
        return _refused(str(exc))
    try:
        rows = read_whole_ledger(client, matter_id)
    except Exception as exc:  # noqa: BLE001 - "could not check" refuses; it never reads as "no duplicate"
        return _refused(f"the matter's expenses could not be read to the end ({exc.__class__.__name__}: {exc})")
    verdict, matches = classify_against_ledger(
        rows,
        vendor=facts.vendor,
        invoice_number=facts.invoice_number,
        invoice_date=facts.invoice_date,
        amount=facts.amount,
    )
    if verdict:
        return {"status": verdict, "created": False, "matter_id": matter_id, "existing": matches}
    return None


def stage_vendor_invoice(
    client: Any,
    *,
    matter_id: str,
    matter_resolution: str,
    download_url: str,
    file_name: str,
    sha256: str,
    vendor: str,
    invoice_number: str,
    invoice_date: str,
    amount: str,
    verify_reference: Callable,
    stamp: Callable[[str], str | None],
    config: ExpenseConfig | None = None,
    first_page: int | None = None,
    last_page: int | None = None,
    on_resolved: Callable[[str | None], None] | None = None,
    message_id: str = "",
) -> dict[str, Any]:
    """Validate, check the resolution, de-duplicate, re-verify the bytes, write
    one unfinalized expense, read it back, and file the PDF. See the module
    docstring.

    With ``first_page`` and ``last_page`` the attachment is a scanned BUNDLE
    (the day's post, read by ``read_attachment_pages``) and the invoice is the
    page range named: the range is claimed in the filed-pages ledger so no
    other letter can file those pages, cut out of the bundle, and filed as its
    own document beside the expense. The description then says the entry came
    from those pages, and from a scan when they were transcribed from paper,
    so the person who finalizes it checks the figure against the paper.

    The amount is taken as printed and checked against the invoice's own pages
    beside a total, amount, balance or due label, read again from the bytes
    being filed; a figure it does not find is refused where the seat's
    ``printed_source_check`` enforces, and recorded where it observes.
    ``on_resolved`` hears the matter number the resolution named, for the
    caller's outcome row."""
    facts, problem = parse_invoice(
        vendor=vendor, invoice_number=invoice_number, invoice_date=invoice_date, amount=amount, sha256=sha256
    )
    if facts is None:
        return _refused(problem or "invalid invoice facts")
    if not _clean(matter_id) or not _clean(file_name):
        return _refused("matter_id and file_name are required")
    bounds, problem = _page_bounds(first_page, last_page)
    if problem:
        return _refused(problem)
    # The gate, before anything is read or written: a live resolution, for THIS
    # matter. Checked here and SPENT at the POST, so a refusal below (a
    # duplicate, an unreadable ledger) leaves the resolution usable for the
    # corrected call while a written entry consumes it for good.
    try:
        resolution = verify_resolution(matter_resolution, matter_id)
    except ResolutionRefused as exc:
        return _refused(str(exc))
    if on_resolved is not None:
        on_resolved(resolution.matter_number)
    cfg = config if config is not None else load_expense_config()
    if cfg.error:
        return _refused(f"the seat's expense settings are malformed: {cfg.error}")
    source_note, from_scan = _source_note(_clean(sha256), bounds)
    subject, description = compose_entry(facts, file_name, stamp, source_note)
    blocked = _preflight(client, matter_id, facts, subject, description, verify_reference)
    if blocked is not None:
        return blocked
    got = _fetch_for_staging(
        client, download_url, _clean(sha256), bounds, file_name, facts.amount, (_clean(matter_id), message_id)
    )
    if isinstance(got, dict):
        return got
    blob, file_name = got
    try:
        consume_resolution(matter_resolution, matter_id)
    except ResolutionRefused as exc:  # a concurrent turn spent it between the two checks
        if bounds is not None:
            FILED_PAGES.release(_clean(sha256), *bounds)
        return _refused(str(exc))
    out = _write_expense(client, matter_id, facts, subject, description, cfg, file_name, blob)
    out["matched_on"] = list(resolution.matched_on)
    if bounds is not None:
        out.update(pages={"first": bounds[0], "last": bounds[1]}, fromScan=from_scan, fileName=file_name)
    return out
