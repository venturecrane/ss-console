"""The one door from the control to what it knows of a trade: the pack the request's own row names (``pack``).

A pack answers with ``packs/<name>/control_pack.py``, a module with every function of :class:`Pack`. Nothing else in the
control may import a pack, or a helper that imports one (tests/test_pack.py starts a process for it): a helper that
belongs to no trade but still imports a pack is reached here too, until it has a home of its own.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from control.checklist_run import Ctx, Fault, Found


@dataclass(frozen=True)
class PackRule:
    id: str
    mendable: bool  # whether the lead can put it right
    run: Callable[[Ctx], list[Found]]  # "met" or "broken", at least one


class Paragraph(Protocol):
    @property
    def part(self) -> str: ...  # "body", or the header, footer or notes it is in
    @property
    def n(self) -> int: ...
    @property
    def text(self) -> str: ...


class TableRow(Protocol):
    @property
    def paragraphs(self) -> Sequence[int]: ...
    @property
    def table(self) -> int: ...
    @property
    def row(self) -> int: ...
    @property
    def text(self) -> str: ...  # said with its headings


class LostRow(Protocol):
    @property
    def table(self) -> int: ...


class Signers(Protocol):
    """The people who may sign, the one who does, and what each one's papers bear."""

    @property
    def numbers(self) -> frozenset[str]: ...  # the business's own and its people's, letters and digits only

    def wrong(self, data: bytes) -> list[tuple[str, str, str]]:
        """(which, the words, why) for each mark on the paper that is another's than the signer's."""
        ...


class Pack(Protocol):
    # -- its own rules, and what its work runs on --
    def rules(self, ctx: Ctx) -> list[PackRule]:
        """Those that apply to this work; [] when none does."""
        ...

    def models(self) -> Mapping[str, str]:
        """Each model's name, by the key a read names it by."""
        ...

    # -- whose --
    def signers(self, home: Path) -> Signers | None:
        """None when who may sign cannot be read."""
        ...

    def same_person(self, one: str, other: str) -> bool: ...

    def others_pages(
        self, home: Path, entry: Mapping[str, Any], name: str, reply: str, pages: Sequence[str], read: Sequence[str]
    ) -> list[tuple[int, str]] | None:
        """(page, why) for each page of a file that is about somebody the matter is not; None when who the matter is
        about cannot be read. ``read``: the reading kept for these very bytes, by page."""
        ...

    # -- papers --
    def exhibit(self, built: Mapping[str, Any], sha256: str) -> bool:
        """Whether a file with these bytes is, by its entry in the build record, somebody else's paper attached."""
        ...

    def companion(self, name: str) -> bool:
        """Whether a file goes beside a document and is none itself, so it is compared with no example."""
        ...

    def outline(self, data: bytes, mark: str) -> str:
        """A paper's headings and tables, a line each, ``[<mark><n>] heading: ...``. Raises when it cannot be read."""
        ...

    def reference(self, home: Path, url: str) -> str:
        """The page of an authority as it was kept for this request; "" when none is. Nothing is fetched."""
        ...

    # -- helpers of no trade, here until they have a home of their own --
    def paragraphs(self, data: bytes) -> Sequence[Paragraph] | None:
        """Of a Word file; None for any other."""
        ...

    def table_rows(self, data: bytes) -> Sequence[TableRow]: ...

    def page_texts(self, data: bytes) -> list[str] | None:
        """Of a PDF; None when it does not open."""
        ...

    def readings(self, home: Path) -> Callable[[bytes], list[str]]:
        """The reading of each page that was kept for a file, by the file's bytes."""
        ...

    def pdf(self, data: bytes) -> bytes | None:
        """What a document prints to; None when this machine could not print it, which the next call tries again."""
        ...

    def lost_rows(self, data: bytes, pages: list[str]) -> Sequence[LostRow] | None:
        """The table rows on no page; None when the pages are not this document's."""
        ...

    def values(self, text: str) -> frozenset[tuple[str, str]]:
        """Every amount ("c"), date ("d"), number ("n"), code ("t") and name ("w") a text gives."""
        ...

    def cited(self, said: str, claims: Sequence[Mapping[str, Any]]) -> list[tuple[str, int]]:
        """The pages the claims whose value is in these words give for it."""
        ...

    def misstated(self, said: str, everywhere: str, seed: float) -> list[str]:
        """These words with one amount or date changed to one that ``everywhere`` does not give, each once."""
        ...


_PARTS = tuple(n for n in vars(Pack) if not n.startswith("_"))


def load(name: Any) -> Pack:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise Fault("no_pack")
    package = f"packs.{name}"
    try:
        module = importlib.import_module(f"{package}.control_pack")
    except ModuleNotFoundError as err:
        if err.name in (package, f"{package}.control_pack"):
            raise Fault("unknown_pack") from None
        raise
    if missing := [n for n in _PARTS if not callable(getattr(module, n, None))]:
        raise Fault(f"pack_without:{missing[0]}")
    return cast("Pack", module)


__all__ = ["Pack", "PackRule", "Signers", "load"]
