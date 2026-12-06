"""The reading agent's four tools, all over ``ctx.read``, each returning a kept-file reference.

The transcript carries references, never pages (D26): every tool keeps what it
read and returns ``{"ref": ...}``. ``open_pages`` shows each page as its own
slice of the file's joined text, exactly what code searches for anchors
(pages.py), and a page with no usable text layer as a scan to look at with
``page_image``. A Doorway that cannot open a page answers the tool with an
error code the agent sees, never a crash of the step.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from packs.law_ca.discovery import pages as paging
from packs.law_ca.discovery.pages import PAGE_IMAGE, SEARCH
from workrunner.api import Ctx, KeptRef, Tool, ToolError

MAX_PAGES_PER_OPEN = 10


def _keep_json(ctx: Ctx, name: str, value: Any) -> dict[str, KeptRef]:
    return {"ref": ctx.keep(name, json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))}


def _survey(ctx: Ctx) -> dict[str, Any]:
    return ctx.result_of("survey")


def _file_entry(ctx: Ctx, file_id: Any) -> dict[str, Any]:
    for entry in _survey(ctx)["files"]:
        if entry["id"] == file_id:
            return entry
    raise ToolError("no_such_file")


def _int(value: Any, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(code)
    return value


def _list_files(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    contains = str(args.get("contains") or "").casefold()
    listing = [f for f in _survey(ctx)["files"] if contains in f["name"].casefold()]
    return _keep_json(ctx, "files.json", listing)


NO_TEXT = "no usable text layer: look at it with page_image"


def _open_pages(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    entry = _file_entry(ctx, args.get("file"))
    first = _int(args.get("first", 1), "first_must_be_a_page_number")
    last = _int(args.get("last", first), "last_must_be_a_page_number")
    if not 1 <= first <= last <= entry["pages"]:
        raise ToolError("no_such_page")
    if last - first + 1 > MAX_PAGES_PER_OPEN:
        raise ToolError("at_most_10_pages_per_call")
    try:
        # The whole file, so each page is shown as its slice of the joined text code will search.
        read = paging.read_file_pages(ctx, _survey(ctx)["matter"], entry["id"], int(entry["pages"]))
    except paging.Unreadable as exc:
        raise ToolError("page_unreadable") from exc
    every = paging.shown(read)
    out = []
    for page in range(first, last + 1):
        text = every[page]
        out.append({"page": page, "text": text} if text is not None else {"page": page, "text": None, "note": NO_TEXT})
    return _keep_json(ctx, f"{entry['id']}-pages-{first}-{last}.json", {"file": entry["id"], "pages": out})


def _page_image(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    entry = _file_entry(ctx, args.get("file"))
    page = _int(args.get("page"), "page_must_be_a_page_number")
    if not 1 <= page <= entry["pages"]:
        raise ToolError("no_such_page")
    try:
        image = ctx.read(PAGE_IMAGE, {"matter": _survey(ctx)["matter"], "file": entry["id"], "page": page})
        data = base64.b64decode(image["data_b64"], validate=True)
        name = f"{entry['id']}-page-{page}.{image['extension']}"
    except Exception as exc:  # a Doorway that cannot give the image answers the agent, never crashes the step
        raise ToolError("page_unreadable") from exc
    return {"ref": ctx.keep(name, data)}


def _search(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text") or "").strip()
    if not text:
        raise ToolError("text_required")
    try:
        hits = ctx.read(SEARCH, {"matter": _survey(ctx)["matter"], "text": text})
    except Exception as exc:  # a Doorway with no search answers the agent with a code, never crashes the step
        raise ToolError("search_unavailable") from exc
    return _keep_json(ctx, "search.json", {"text": text, "hits": hits})


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


_FILE = {"type": "string", "description": "a file id from list_files"}
_PAGE = {"type": "integer", "minimum": 1}

TOOLS = (
    Tool(
        "list_files",
        "List every file on the matter: id, name, folder, date and page count. 'contains' filters by name.",
        _schema({"contains": {"type": "string"}}, []),
        _list_files,
    ),
    Tool(
        "open_pages",
        "Show pages first to last (at most 10) of one file as text, margins removed; a page with no usable text is marked.",
        _schema({"file": _FILE, "first": _PAGE, "last": _PAGE}, ["file", "first", "last"]),
        _open_pages,
    ),
    Tool(
        "page_image",
        "Show one page of one file as an image, for a page with no text layer.",
        _schema({"file": _FILE, "page": _PAGE}, ["file", "page"]),
        _page_image,
    ),
    Tool(
        "search",
        "Find words in every page with a text layer; returns file, page and a short snippet per hit.",
        _schema({"text": {"type": "string"}}, ["text"]),
        _search,
    ),
)
