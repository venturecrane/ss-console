"""The reading agent's four tools, all over ``ctx.read``, each returning a kept-file reference.

The transcript carries references, never pages (D26): every tool keeps what it
read and returns ``{"ref": ...}``. ``open_pages`` shows a page exactly as code
will search it for anchors (margins stripped and lines joined, margins.py), so
an anchor the reader copies from what it saw is one code can find.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from packs.law_ca.discovery import margins
from workrunner.api import Ctx, KeptRef, Tool, ToolError

# The neutral read targets a Doorway for a practice system answers (workrunner_adapters/case_folder.py).
MATTER, PARTIES, FILES, PAGE_TEXT, PAGE_IMAGE, SEARCH = (
    "matter",
    "parties",
    "files",
    "page_text",
    "page_image",
    "search",
)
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


def _open_pages(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    entry = _file_entry(ctx, args.get("file"))
    first = _int(args.get("first", 1), "first_must_be_a_page_number")
    last = _int(args.get("last", first), "last_must_be_a_page_number")
    if not 1 <= first <= last <= entry["pages"]:
        raise ToolError("no_such_page")
    if last - first + 1 > MAX_PAGES_PER_OPEN:
        raise ToolError("at_most_10_pages_per_call")
    shown = []
    for page in range(first, last + 1):
        got = ctx.read(PAGE_TEXT, {"matter": _survey(ctx)["matter"], "file": entry["id"], "page": page})
        if not isinstance(got, dict) or got.get("error") or not isinstance(got.get("text"), str | None):
            raise ToolError("page_unreadable")
        raw = got["text"]
        if raw is None:
            shown.append({"page": page, "text": None, "note": "no text layer: use page_image"})
        else:
            shown.append({"page": page, "text": margins.page_text(raw), "footer": margins.footer(raw)})
    return _keep_json(ctx, f"{entry['id']}-pages-{first}-{last}.json", {"file": entry["id"], "pages": shown})


def _page_image(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    entry = _file_entry(ctx, args.get("file"))
    page = _int(args.get("page"), "page_must_be_a_page_number")
    if not 1 <= page <= entry["pages"]:
        raise ToolError("no_such_page")
    image = ctx.read(PAGE_IMAGE, {"matter": _survey(ctx)["matter"], "file": entry["id"], "page": page})
    data = base64.b64decode(image["data_b64"], validate=True)
    return {"ref": ctx.keep(f"{entry['id']}-page-{page}.{image['extension']}", data)}


def _search(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text") or "").strip()
    if not text:
        raise ToolError("text_required")
    hits = ctx.read(SEARCH, {"matter": _survey(ctx)["matter"], "text": text})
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
        "Show pages first to last (at most 10) of one file as text, margins removed; a scan is marked.",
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
