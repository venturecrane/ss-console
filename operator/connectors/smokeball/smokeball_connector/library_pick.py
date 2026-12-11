"""Which Word file a chat turn's document starts from: the chat tool's one
caller of the library resolver (design 2026-11-06, piece 2).

``render_docx_draft`` and ``render_docx_template`` with a ``document_class``
ask :func:`chat_base` first, before today's newest-by-name lookup
(``library.resolve_template``). What the tool then does, by the resolver's answer:

* ``none_accepted``: the tool runs today's lookup (``_by_name``), the newest
  file of the kind's name in the firm's Document Library, and the record says
  so. With no such file the tool refuses (``no_document``) and files nothing:
  a document is never made on SMD's starter (the Captain's rule, 2026-12-03),
  and nothing is offered in its place: the refusal says only
  :data:`NOT_MADE` and its ``refused`` status pages SMD. A file that is the
  starter or was made on it (``is_starter``: the starter's own marks), such as
  a letter template the Operator once filed, is SMD's and not the firm's: it is
  refused the same way, by name or accepted. A kind in :data:`PLAIN_KINDS` (the
  production list, SMD's own working document) is the one exception: with no
  firm file it is a plain list on a blank Word document (:func:`plain_base`).
* ``resolved``: the accepted file's bytes are the base, in place of the lookup.
  The chat tool writes a document by clearing its base's body and keeping its
  page setup, header, footer and styles, which is the "styles" contract. An
  accepted file of another contract ("marked", "prototypes") holds its look in
  its body, which this tool would throw away, so it is refused, never used
  as though it were a styles file.
* ``cannot_look``, ``integrity_failure``, ``version_unavailable``, ``copy_missing``, ``refused``:
  the tool refuses in plain words and files nothing. It never falls back to the
  lookup, because that would file a document in a file the firm did not accept
  while the firm has one.

The matter's attorney is looked up only when the ledger accepts an attorney's
own file of the kind (``caller.needs_matter_attorney``): with nothing accepted,
the tool makes no call it does not make today. A looked-up attorney is checked
against the firm's attorney roster when one is installed
(``caller.matter_attorney``): someone it does not list as an attorney is refused. The tool has no parameter naming
an attorney, so no requester-named attorney is passed.

The accepted bytes come from the seat's own kept copy (``copies_dir``); the
library is asked only whether a newer version exists.

The record (``caller.build_record``) goes in the tool's result as
``libraryResolution``.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from operator_connector_sdk.library import (
    CANNOT_LOOK,
    COPY_MISSING,
    NONE_ACCEPTED,
    REFUSED,
    RESOLVED,
    STYLES,
    Attorney,
    LibraryStore,
    Resolution,
    copies_dir,
    read_installed,
    resolve,
)
from operator_connector_sdk.library.caller import (
    ACCEPTED,
    BY_NAME,
    CHAT_TOOL,
    NOT_STARTED,
    PLAIN,
    BaseUsed,
    ROSTER_UNREADABLE,
    LazyStore,
    attorney_key,
    build_record,
    needs_matter_attorney,
)
from operator_connector_sdk.library.caller import matter_attorney as check_attorney
from operator_connector_sdk.library import readers, roster as roster_mod
from operator_connector_sdk.library.resolver import replace_status

from .docx_base import plain_base
from .docx_format_types import (
    LEGACY_STARTER_COMMENT_PREFIX,
    LEGACY_STARTER_MARKER,
    STARTER_COMMENT_PREFIX,
    STARTER_MARKER,
)
from .library import LibraryConfig

#: Where the seat's spec store is installed (``spec_applier``), and the env that moves it.
SPEC_DIR_ENV = "SMD_SPEC_DIR"
DEFAULT_SPEC_DIR = "/var/lib/smd-config/specs"
#: The contracts this tool can write into.
CHAT_CONTRACTS = (STYLES,)

_WORDS = {
    CANNOT_LOOK: "the firm's document library could not be checked just now",
    "integrity_failure": "the firm's accepted file is not the file that was accepted",
    COPY_MISSING: "the seat holds no copy of the firm's accepted file",
    "version_unavailable": "the firm's accepted file was saved again and the accepted version cannot be opened",
    REFUSED: "the firm's accepted file cannot be used for this document",
}


@dataclass(frozen=True)
class ChatPick:
    resolution: Resolution
    refusal: str = ""

    @property
    def data(self) -> bytes | None:
        return self.resolution.data if self.resolution.status == RESOLVED else None

    def template_used(self) -> dict[str, Any]:
        f = self.resolution.file
        assert f is not None
        return {
            "name": "",
            "fileId": f.file_id,
            "sha256": f.sha256,
            "version": f.version,
            "source": "accepted_library_file",
            "scope": f.scope,
            "acceptedBy": f.accepted_by,
        }


def spec_dir() -> Path:
    return Path(os.environ.get(SPEC_DIR_ENV) or DEFAULT_SPEC_DIR)


def open_store(client_factory: Callable[[], Any], cfg: LibraryConfig) -> LibraryStore:
    """The firm's library in its case system. Opened only when the ledger names a file."""
    from .library_store import SmokeballLibrary

    return SmokeballLibrary(client_factory(), cfg)


def matter_attorney(client: Any, matter_id: str) -> Attorney | None:
    """The matter's responsible attorney, by name, from the matter record.
    Raises on a read that did not complete: "could not look" is never "nobody"."""
    matter = client.get(f"/matters/{matter_id}")
    staff_id = matter.get("personResponsibleStaffId") if isinstance(matter, dict) else None
    if not staff_id:
        return None
    staff = client.get(f"/staff/{staff_id}")
    staff = staff if isinstance(staff, dict) else {}
    name = " ".join(p for p in (staff.get("firstName"), staff.get("lastName")) if isinstance(p, str) and p)
    return Attorney(attorney_key(name), name) if name else None


#: The refusal when nothing is accepted and no file of the kind's name can be
#: used, whatever the cause (none there, one made by SMD, a library not set up
#: or not readable just now). It says nothing of the firm or its library: the
#: cause is SMD's to look at, in the record's reason, and the tool's ``refused``
#: status pages SMD.
NOT_MADE = "Not made here: SMD will prepare this one."


def _refusal(res: Resolution) -> str:
    what = _WORDS.get(res.status, res.status)
    return (
        f"Not made and nothing filed: {what} ({res.reason}). The document is not made on another file "
        "while the firm has an accepted one; SMD needs to look at the library."
    )


def chat_base(
    client_factory: Callable[[], Any],
    cfg: LibraryConfig,
    kind: str,
    matter_id: str | None,
    *,
    spec_dir_path: str | Path | None = None,
) -> ChatPick:
    """The resolver's answer for a chat document of ``kind``, and the refusal, if any."""
    spec = Path(spec_dir_path or spec_dir())
    ledger_read = read_installed(spec)
    matter: Attorney | None = None
    if matter_id and needs_matter_attorney(ledger_read, kind):
        try:
            matter = matter_attorney(client_factory(), matter_id)
        except Exception as exc:  # noqa: BLE001 - an attorney we could not read is "could not look"
            res = Resolution(
                CANNOT_LOOK, kind, reason=f"the matter's attorney could not be read ({type(exc).__name__})"
            )
            return ChatPick(res, _refusal(res))
        # The firm's attorney roster, when one is installed, says whether that
        # person is an attorney at all (caller.matter_attorney): an attorney not
        # on the roster cannot be signed for; an unreadable roster cannot look.
        checked = check_attorney(matter.name, matter.name, roster_mod.load()) if matter is not None else None
        if checked is not None and checked.hold:
            code = CANNOT_LOOK if checked.hold == ROSTER_UNREADABLE else REFUSED
            res = Resolution(code, kind, reason=checked.reason)
            return ChatPick(res, _refusal(res))
    store = LazyStore(lambda: open_store(client_factory, cfg))
    res = resolve(store, ledger_read, kind, matter_attorney=matter, copies_dir=copies_dir(spec))
    if res.status == RESOLVED and res.file is not None and res.file.contract not in CHAT_CONTRACTS:
        res = replace_status(
            res,
            REFUSED,
            f"the accepted file is a {res.file.contract} file, and this tool writes only into a styles file",
        )
    if res.status in (RESOLVED, NONE_ACCEPTED):
        return ChatPick(res)
    return ChatPick(res, _refusal(res))


def _by_name(client_factory: Callable[[], Any], cfg: LibraryConfig, kind: str, report: Any) -> bytes | Any:
    """Today's lookup: the newest file of the kind's name in the library, said
    in the report, else the lookup's ``NotResolved`` (never the starter)."""
    from . import library

    try:
        resolved = library.resolve_template(client_factory(), cfg, kind)
    except Exception as exc:  # noqa: BLE001 - a found template that would not download: say so, make nothing
        resolved = library.NotResolved(
            f"template found but could not be downloaded: {exc.__class__.__name__}", transient=True
        )
    if isinstance(resolved, library.NotResolved):
        report.notes.append(f"firm template not used: {resolved.reason}")
        return resolved
    report.template_used = {
        "name": resolved.name,
        "fileId": resolved.file_id,
        "sha256": hashlib.sha256(resolved.bytes).hexdigest(),
    }
    return resolved.bytes


def base_for(
    pick: ChatPick, client_factory: Callable[[], Any], cfg: LibraryConfig, kind: str, report: Any
) -> bytes | ChatPick:
    """The base to render on, given an answer that did not refuse: the
    accepted file, or with nothing accepted, the firm's file by the kind's name.
    With neither, the refusal (``no_document``): a document is never made on
    SMD's starter (the Captain's rule, 2026-12-03)."""
    if pick.data is not None:
        if is_starter(pick.data):
            return no_document(pick, kind, STARTER_FILE)
        report.template_used = pick.template_used()
        return pick.data
    got = _by_name(client_factory, cfg, kind, report)
    if isinstance(got, bytes) and is_starter(got):
        report.notes.append(f"firm template not used: {STARTER_FILE}")
        report.template_used = None
        got = _NotFirm(STARTER_FILE)
    if isinstance(got, bytes):
        return got
    if kind in PLAIN_KINDS and not got.transient and got.matter_id is not None:
        report.notes.append(f"no firm file for {kind}: {PLAIN_NOTE}")
        return plain_base()
    return no_document(pick, kind, got.reason, transient=got.transient)


#: The kinds that are SMD's own working documents, not firm forms: when the
#: firm's library matter was found and listed and holds no file of the kind,
#: the document is a plain list on a blank Word document, no letterhead and
#: nothing of the starter. A library not set up, not found, or not readable
#: refuses, as for every other kind.
PLAIN_KINDS = ("production_list",)
PLAIN_NOTE = "a plain list on a blank Word document (SMD's working document, not a firm form)"


@dataclass(frozen=True)
class _NotFirm:
    reason: str
    transient: bool = False
    matter_id: str | None = None


#: Why a library file that came from SMD's starter is not the firm's own document.
STARTER_FILE = "the file of that name was made from SMD's starter, not the firm's own document"


def is_starter(blob: bytes) -> bool:
    """Is this file SMD's starter or a document made on it? Read only from the
    marks the starter writes into its own properties (``STARTER_MARKER`` in the
    keywords, the ``STARTER_COMMENT_PREFIX`` comment), never from SMD's eight
    role styles: every render adds those to the firm's own file, so a document
    delivered on the firm's file would read as the starter. A file that will not
    open is not called the starter here; the render says why it cannot open."""
    import io

    import docx

    try:
        cp = docx.Document(io.BytesIO(blob)).core_properties
    except Exception:  # noqa: BLE001 - an unopenable file is the render's refusal, not this check's
        return False
    marked = any(m in (cp.keywords or "") for m in (STARTER_MARKER, LEGACY_STARTER_MARKER))
    return marked or (cp.comments or "").startswith((STARTER_COMMENT_PREFIX, LEGACY_STARTER_COMMENT_PREFIX))


def no_document(pick: ChatPick, kind: str, reason: str, *, transient: bool = False) -> ChatPick:
    """The refusal when nothing is accepted and no file of the kind's name can
    be used: nothing is made and nothing else is offered. The cause stays in
    the record's reason, for SMD (``transient``: the lookup failed and may pass
    on a later try); the words are :data:`NOT_MADE` either way."""
    why = f"{reason} (a lookup failure; a later try may find it)" if transient else reason
    res = replace_status(pick.resolution, REFUSED, f"nothing is accepted for {kind}; by name: {why}")
    return ChatPick(res, NOT_MADE)


def chat_record(pick: ChatPick, base: bytes | None, name: str = "") -> dict[str, Any]:
    """The record for the tool's result: the answer, and the base the render used."""
    res = pick.resolution
    if pick.refusal:
        used = BaseUsed(NOT_STARTED)
    elif res.status == RESOLVED:
        used = BaseUsed.of(ACCEPTED, base, contract=res.file.contract if res.file else "")
    elif base is not None:
        used = BaseUsed.of(BY_NAME, base, name=name) if name else BaseUsed.of(PLAIN, base)
    else:
        raise ValueError("a chat document has no file of the firm's: refuse it (no_document), never render it")
    # Who it is written for: the registry's reader; a letter's addressee is not
    # named to this tool, so a letter is carried by the firm's base (readers.record).
    return build_record(CHAT_TOOL, res, used, reader=readers.record(readers.CHAT_TOOL, res.kind))


__all__ = [
    "CHAT_CONTRACTS",
    "PLAIN_KINDS",
    "ChatPick",
    "chat_base",
    "chat_record",
    "base_for",
    "no_document",
    "matter_attorney",
    "open_store",
    "spec_dir",
]
