"""A part of a Word file or workbook read as XML with a parser that cannot expand or fetch anything.

The no-marks check (``file_marks``) reads files that came out of a firm's case system. The contract has no
dependencies by rule (``tests/test_no_dependencies.py``), so neither ``defusedxml`` nor ``lxml`` is here;
no library tree builder is handed the bytes either. This drives expat itself: a DOCTYPE, any entity, element,
attribute-list or notation declaration, and any external entity reference REFUSES the part, and parameter
entities are off. No Office part declares any of these, so a part that does is refused, never parsed around
(the overlay's ``establish_intake/safe_package.py`` is the same design for the root intake).
"""

from __future__ import annotations

import pyexpat
from collections.abc import Iterator


class Refused(ValueError):
    """The part is refused: it is not well-formed XML, or (:class:`Declares`) it declares or fetches."""


class Declares(Refused):
    """The part declares a DTD or an entity, or references an external one: never parsed around."""


class Element:
    """One element: ``tag`` as ``{namespace}local``, its ``attrib`` (keys the same way), the ``text`` before its
    first child, and its children in order."""

    __slots__ = ("attrib", "children", "tag", "text")

    def __init__(self, tag: str, attrib: dict[str, str]) -> None:
        self.tag, self.attrib = tag, attrib
        self.text: str | None = None
        self.children: list[Element] = []

    def __iter__(self) -> Iterator[Element]:
        return iter(self.children)

    def iter(self) -> Iterator[Element]:
        """This element and every element under it, in document order."""
        stack: list[Element] = [self]
        while stack:
            el = stack.pop()
            yield el
            stack.extend(reversed(el.children))


def _clark(name: str) -> str:
    return "{" + name if "}" in name else name


def _declares(*_args: object) -> None:
    raise Declares("the part declares a DTD or an entity, which no Office part does")


def _fetches(*_args: object) -> int:
    raise Declares("the part references an external entity")


_DECLARATIONS = (
    "StartDoctypeDeclHandler",
    "EntityDeclHandler",
    "UnparsedEntityDeclHandler",
    "NotationDeclHandler",
    "ElementDeclHandler",
    "AttlistDeclHandler",
)


def parse(data: bytes) -> Element:
    """The part's root element; :class:`Refused` for a declaration, an external entity, or bad XML."""
    parser = pyexpat.ParserCreate(namespace_separator="}")
    parser.SetParamEntityParsing(pyexpat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.buffer_size = 1 << 20  # a long text comes in few pieces: each is added to the ones before it
    parser.buffer_text = True
    for handler in _DECLARATIONS:
        setattr(parser, handler, _declares)
    parser.ExternalEntityRefHandler = _fetches
    open_: list[Element] = []
    top: list[Element] = []

    def start(name: str, attrs: dict[str, str]) -> None:
        el = Element(_clark(name), {_clark(k): v for k, v in attrs.items()})
        (open_[-1].children if open_ else top).append(el)
        open_.append(el)

    def end(_name: str) -> None:
        open_.pop()

    def text(chars: str) -> None:
        if open_ and not open_[-1].children:
            open_[-1].text = (open_[-1].text or "") + chars

    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, text
    try:
        parser.Parse(data, True)
    except pyexpat.ExpatError as exc:
        raise Refused(f"the part is not well-formed XML (line {exc.lineno})") from exc
    if len(top) != 1:
        raise Refused("the part has no single root element")
    return top[0]


__all__ = ["Declares", "Element", "Refused", "parse"]
