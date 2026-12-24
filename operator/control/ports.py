"""The four doors the control reaches the world through: the firm's practice system, mail, reasoning and the clock.

Each is handed in (:class:`Ports`); nothing in ``control/`` makes a seat, a mail client or a model client of its own.
Live, they are the seat, the mailbox, the walled reasoning calls and the system's time. On the Proof Bench
(bench/ports.py) they are a saved case, and nothing is filed or sent.

The file door's calls (``folders`` to ``read_back``) and ``Mail.send`` say plainly what they did or raise
:class:`PortFailed`. After one is raised the effect may have landed all the same: ``read_back`` or ``sent_lookup``
settles it before anything is tried again. The other practice-system calls keep the name, arguments and
``{"ok": bool, ...}`` answer of the seat call each stands for (workrunner_adapters/seat_calls.py and the ``seat_*``
modules beside it).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

if TYPE_CHECKING:
    from workrunner_adapters.check_questions import Material


class PortFailed(RuntimeError):
    """A call to the outside did not say it was done. ``code`` is safe to keep: never a client's words."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# -- the firm's practice system --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Folder:
    folder_id: str
    name: str
    parent_id: str  # empty at the top of the matter
    path: str  # its names from the top, joined by "/"


@dataclass(frozen=True)
class FileRow:
    file_id: str
    folder_id: str
    name: str
    size: int
    version: str  # the practice system's own mark of the version; opaque, and not a sha256
    created: str
    updated: str


class ReadBack(NamedTuple):
    sha256: str
    bytes: int  # how many
    folder_id: str


class PracticeSystem(Protocol):
    """What the control needs of the firm's matters, Library and rules."""

    # The file door's.

    def folders(self, matter: str) -> list[Folder]: ...

    def files(self, matter: str) -> list[FileRow]: ...

    def make_folder(self, matter: str, name: str, parent_id: str) -> str:
        """The new folder's id."""
        ...

    def add_file(self, matter: str, folder_id: str, name: str, path: Path, begun: Callable[[str], None]) -> str:
        """The new file's id; its bytes are streamed from ``path``. ``begun`` is given the id before any of them move,
        and when it raises none do: a try cut short is read back by that id, never sent again."""
        ...

    def add_version(self, file_id: str, base_version: str, path: Path) -> None:
        """A new version in place, streamed from ``path``; ``PortFailed("changed")`` when the file is no longer at ``base_version``."""
        ...

    def read_back(self, file_id: str) -> ReadBack: ...

    # The reads that lay out the work.

    def cases(self, words: str) -> dict[str, Any]: ...

    def pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> dict[str, Any]: ...

    def page_readings(self, sha256: str, pages: list[int]) -> dict[str, Any]: ...

    def client_names(self, matter_id: str) -> dict[str, Any]: ...

    def lead_attorney(
        self, matter_id: str, request: str, sender: str = "", signer: str = "", thread: str = ""
    ) -> dict[str, Any]: ...

    def library(
        self,
        kind: str,
        base_dir: str,
        examples_dir: str,
        whose: dict[str, Any] | None = None,
        forms_dir: str | None = None,
        others_dir: str | None = None,
    ) -> dict[str, Any]: ...

    def rules(
        self,
        kind: str,
        dest: str,
        requester: str | None = None,
        whose: dict[str, Any] | None = None,
        every: bool = False,
        unread: bool = False,
    ) -> dict[str, Any]: ...

    def voice(self, kind: str, whose: dict[str, Any], dest: str) -> dict[str, Any]: ...


class MatterFiles(Protocol):
    """What the control's acts on a matter's own files need besides (coordinator/acts.py, and the reply door's files).
    Apart from :class:`PracticeSystem`: only the seat does them, and a saved case never does."""

    def move_file(self, matter: str, file_id: str, folder_id: str) -> None:
        """Into another folder of the same matter. The file keeps its id, name and bytes."""
        ...

    def fetch(self, matter: str, file_id: str, path: Path) -> None:
        """The file's bytes as they are now, written to ``path``."""
        ...


# -- mail ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Attachment:
    attachment_id: str
    name: str
    content_type: str
    size: int
    inline: bool = False


@dataclass(frozen=True)
class Message:
    message_id: str  # the mailbox's own id
    internet_message_id: str
    conversation_id: str
    sender: str
    received_at: str  # ISO, UTC
    subject: str
    text: str
    ours: bool  # sent from the Operator's own mailbox
    recipients: tuple[str, ...] = ()
    attachments: tuple[Attachment, ...] = ()


class SentFile(NamedTuple):
    name: str
    path: Path  # the bytes, whole
    sha256: str


@dataclass(frozen=True)
class Reply:
    request_id: str  # the record it answers; what ``sent_lookup`` finds it by
    in_reply_to: str  # the message_id it answers
    to: tuple[str, ...]
    text: str
    #: Of the matter's own, attached. ``PortFailed(FILES_REFUSED)`` when they may not go: then nothing was sent.
    files: tuple[SentFile, ...] = ()
    #: The Operator's own answer to this email is known of, and this one goes all the same.
    also: bool = False


#: The mailbox will not carry these files to this person, and never will: no reply went.
FILES_REFUSED = "files_refused"
#: The Operator itself has already answered this very email, by its own path: no reply went.
OPERATOR_ANSWERED = "operator_answered"


class Mail(Protocol):
    def incoming(self, conversation_id: str | None = None) -> list[Message]:
        """Every message that has arrived, ours included, oldest first; None: of every conversation."""
        ...

    def headers(self, message_id: str) -> dict[str, str]:
        """The message's own headers, names in lower case; ``PortFailed`` when they cannot be read, which is not the
        same as having none."""
        ...

    def attachment(self, message_id: str, attachment_id: str, dest: str) -> dict[str, Any]: ...

    def send(self, reply: Reply) -> str:
        """The sent message's id."""
        ...

    def sent_lookup(self, request_id: str) -> str | None:
        """The id of the reply already sent for this request, or None: settles a send that did not say."""
        ...

    def start_operator_turn(self, email: Message) -> None:
        """Hand the email to the Operator to answer itself."""
        ...


# -- reasoning -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Limit:
    usd: float
    wall_s: float
    rounds: int


@dataclass(frozen=True)
class Item:
    """One thing that must be answered."""

    property: str
    item: str
    text: str


@dataclass(frozen=True)
class Ask:
    step: str  # which reasoning step asks; an open string
    ask_id: str  # stable: sha256 of (step, form version, items, material shas)
    items: list[Item]
    material: list[Material] | Path  # a folder laid out, for a step that reads a folder
    form: str  # the answer form's name and version, e.g. "items/1"
    limit: Limit
    model_key: str


#: What an ``Answered`` may say of itself. Anything but the first is the control's to retry or hold; the last is never
#: retried: a page it was to be shown cannot be drawn, now or later, nobody was asked, and ``answers`` is one
#: {"label": <the material's>} for each such page (control/asking.py ``NOT_SHOWN``).
STATUSES = ("answered", "unreached", "over_limit", "malformed", "not_shown")


@dataclass(frozen=True)
class Answered:
    ask_id: str
    status: str  # one of STATUSES
    answers: list[dict[str, Any]]  # the form asked for, or the labels of "not_shown"; else empty
    spent_usd: float


class Reasoner(Protocol):
    def start(self, ask: Ask) -> str:
        """Begin the ask and return its handle; never blocks past ``ask.limit.wall_s``."""
        ...

    def result(self, handle: str) -> Answered | None:
        """The answer, or None while it is running."""
        ...


# -- time ------------------------------------------------------------------------------------------------------


class Clock(Protocol):
    """``workrunner.standins.clock.ManualClock`` is one as it stands; a live clock's ``advance`` sleeps."""

    def now(self) -> float:
        """Seconds since the epoch."""
        ...

    def advance(self, seconds: float) -> None:
        """Let this much time pass."""
        ...


@dataclass(frozen=True)
class Ports:
    practice: PracticeSystem
    mail: Mail
    reasoner: Reasoner
    clock: Clock


__all__ = [
    "FILES_REFUSED",
    "OPERATOR_ANSWERED",
    "STATUSES",
    "Answered",
    "Ask",
    "Attachment",
    "Clock",
    "FileRow",
    "Folder",
    "Item",
    "Limit",
    "Mail",
    "MatterFiles",
    "Message",
    "PortFailed",
    "Ports",
    "PracticeSystem",
    "ReadBack",
    "Reasoner",
    "Reply",
    "SentFile",
]
