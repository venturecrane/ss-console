"""What one tool call says about itself: how it ended, what it touched, which pages and whose procedure it was.

Every function here reads a call's arguments and its answer and returns what the Record keeps. The seat's heartbeat
ships most of it off the machine, so a value is a word from a closed list, a hash, an id or an integer: never a name, an
address or a word of a document. An answer nobody recognizes is ``ok``: a failure is never made up.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from shared import check_stalled, submit_codes
from shared.result_unwrap import parse_tool_result, read_tool_result

#: Which reading of an answer a row's ``outcome`` came from, so old rows are not read by today's rule.
#: 1: always ``ok``. 2: sees errors. 3: reads through the quarantine fence and the dispatcher's envelope, and calls an
#: answer that did not give the person what they asked for a ``shortfall``.
OUTCOME_VERSION = 3

#: A tool's ``status`` where it answered and did not do the thing (the Smokeball connector's words).
_SHORTFALL_STATUSES = frozenset({"refused", "needs_contact", "readback_mismatch", "link_not_visible"})
#: A word, never a sentence: a sentence can quote a client, so the status beside it is kept instead.
_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}")
#: The Broker's refusals of a new task that are limits and not faults, by the phrase each is worded with.
_LIMITS: tuple[tuple[str, str], ...] = (
    ("allowance is spent", "allowance_spent"),
    ("no page allowance is authored", "allowance_unauthored"),
    ("document_class must be one of", "class_unlisted"),  # the tasks plugin's UNLISTED_REFUSAL
)

_SHA256 = re.compile(r"[0-9a-f]{64}")
#: The tool that reads a day's post, one scanned bundle, and the tools that file a page range out of it.
_BUNDLE_READ = "read_attachment_pages"
_BUNDLE_FILE = ("file_attachment_pages_to_matter", "stage_vendor_invoice")
#: ``already_on_file`` counts: the matter holds exactly these pages, so a bundle sent twice has lost nothing.
_FILED = frozenset({"filed", "already_on_file", "staged"})

#: The arguments that name what a call acted on. ``download_url`` stands in only where there is no ``sha256``: a
#: fresh link to the same bytes is the same object.
_OBJECT_ARGS = (
    "sha256",
    "file_id",
    "fileId",
    "document_id",
    "attachment_id",
    "message_id",
    "job_id",
    "task_id",
    "matter_id",
    "first_page",
    "last_page",
)

_SKILL = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_SKILL_FILE = re.compile(r"(?:^|/)skills/([a-z0-9][a-z0-9-]{0,63})/SKILL\.md$")

_HOOK_STATUSES = frozenset({"ok", "error", "blocked"})
_HOOK_ERROR_TYPES = frozenset({"tool_error", "plugin_block"})


def _code(value: Any) -> str | None:
    word = value.strip() if isinstance(value, str) else ""
    return word if _CODE.fullmatch(word) else None


def _shortfall_code(answer: dict) -> str | None:
    """Why the answer is a shortfall, in one word, or None where it is not one.

    Being told how to ask again is not one: ``read_attachment_pages`` refuses a bad page window with a ``window_*``
    reason, and the next call is the model asking properly.
    """
    status = answer.get("status")
    word = status.strip().lower() if isinstance(status, str) else ""
    reason = answer.get("reason")
    if word in _SHORTFALL_STATUSES:
        return (_code(reason) if word == "refused" else None) or word
    if answer.get("readable") is False:
        if isinstance(reason, str) and reason.startswith("window_"):
            return None
        return _code(reason) or "unreadable"
    if answer.get("accepted") is False:
        text = reason.lower() if isinstance(reason, str) else ""
        return next((code for phrase, code in _LIMITS if phrase in text), None) or submit_codes.recorded(answer)
    if answer.get("needsHumanRead") is True:
        return _code(answer.get("extractionReason")) or "needs_human_read"
    return None


def outcome_of(result: Any) -> tuple[str, str | None]:
    """``("error", its type)``, ``("shortfall", its code)`` or ``("ok", None)``."""
    answer, error = read_tool_result(result)
    if error is not None:
        return error
    code = _shortfall_code(answer)
    return ("ok", None) if code is None else ("shortfall", code)


def scope(args: dict | None) -> dict[str, str]:
    """The matter, and the customer segment, the arguments name."""
    return {key: str(args[key]) for key in ("matter_id", "customer_segment") if args and args.get(key) is not None}


def _is_tool(tool_name: str, name: str) -> bool:
    """Whether ``tool_name`` is ``name``, with or without the ``mcp_<server>_`` before it."""
    return tool_name == name or tool_name.endswith("_" + name)


def _sha256(value: Any) -> str | None:
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if _SHA256.fullmatch(text) else None


def _page_range(args: dict) -> list[int] | None:
    try:
        first, last = int(args["first_page"]), int(args["last_page"])
    except (KeyError, TypeError, ValueError):
        return None
    return [first, last] if 1 <= first <= last else None


def _bundle_read(result: Any) -> dict[str, Any]:
    answer = parse_tool_result(result)
    if not isinstance(answer, dict):
        return {}
    bundle, pages = _sha256(answer.get("sha256")), answer.get("pageCount")
    if bundle is None or not isinstance(pages, int) or isinstance(pages, bool) or pages < 1:
        return {}
    return {"bundle_sha256": bundle, "bundle_page_count": pages}


def bundle_stamps(
    tool_name: str, args: dict | None, result: Any, *, outcome: str, trust_decision: str | None
) -> dict[str, Any]:
    """Which bundle the call read or filed from, and which of its pages, so that pages read and never filed are counted.

    A read says how many pages there are, by the connector's count. A filing says the range it put on the matter, or
    the range that waits for a person's approval. One that was refused filed nothing and says nothing.
    """
    if _is_tool(tool_name, _BUNDLE_READ):
        return _bundle_read(result)
    if not isinstance(args, dict) or not any(_is_tool(tool_name, name) for name in _BUNDLE_FILE):
        return {}
    bundle, pages = _sha256(args.get("sha256")), _page_range(args)
    if bundle is None or pages is None:
        return {}
    if trust_decision == "await_approval":
        return {"bundle_sha256": bundle, "bundle_pages_pending": [pages]}
    answer = parse_tool_result(result)
    status = answer.get("status") if isinstance(answer, dict) else None
    if outcome == "ok" and isinstance(status, str) and status.strip().lower() in _FILED:
        return {"bundle_sha256": bundle, "bundle_pages_filed": [pages]}
    return {}


def object_digest(args: dict | None) -> str | None:
    """A digest of the arguments that name the call's object, or None where none does. A refused call and a later one on
    the same thing share it, and it carries no link and no id."""
    if not isinstance(args, dict):
        return None
    parts = [f"{key}={str(args[key]).strip().lower()}" for key in _OBJECT_ARGS if args.get(key) not in (None, "")]
    url = args.get("download_url")
    if not args.get("sha256") and isinstance(url, str) and url.strip():
        parts.append(f"download_url={url.strip()}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:32] if parts else None


def skill_procedure(tool_name: str, args: dict | None) -> str | None:
    """The skill whose procedure the call read, or None. An email's turn has no routine, so this read is the only record
    of which procedure it followed."""
    if not isinstance(args, dict):
        return None
    if tool_name == "skill_view":
        named = (args.get(key) for key in ("name", "skill", "slug"))
        return next((v.strip() for v in named if isinstance(v, str) and _SKILL.fullmatch(v.strip())), None)
    if tool_name == "read_file":
        paths = (args.get(key) for key in ("path", "file_path", "filename"))
        found = (_SKILL_FILE.search(path.strip()) for path in paths if isinstance(path, str))
        return next((match.group(1) for match in found if match), None)
    return None


def hook_stamps(status: Any, error_type: Any, result: Any, trust: Any = None) -> dict[str, Any]:
    """What Hermes said of the call. A plugin's block is a no; a check that never finished is not one, and is marked as
    a timeout whether Hermes gave up on the hook or the trust hook gave up waiting."""
    out: dict[str, Any] = {}
    if status in _HOOK_STATUSES:
        out["hook_status"] = status
    if error_type in _HOOK_ERROR_TYPES:
        out["hook_error_type"] = error_type
    if status == "blocked" and error_type == "plugin_block":
        out["callback_timeout" if check_stalled.stalled(result, trust) else "plugin_block"] = True
    return out


def created_skill(
    *, tool_name: str, args: dict | None, result: Any = None, status: Any = None, error_type: Any = None
) -> str | None:
    """The skill a ``skill_manage`` call made, or None. One that was blocked or failed made nothing. Hermes owns the
    tool's arguments, so the action and the name are read under each word it may use."""
    if tool_name != "skill_manage" or not isinstance(args, dict):
        return None
    action = args.get("action") or args.get("mode") or args.get("op")
    if isinstance(action, str) and action and action.lower() not in {"create", "add", "new"}:
        return None
    name = args.get("slug") or args.get("name") or args.get("skill_slug")
    if not isinstance(name, str) or not name.strip():
        return None
    if isinstance(status, str) and status.strip().lower() in {"error", "blocked"}:
        return None
    if isinstance(error_type, str) and error_type.strip().lower() not in {"", "none", "null"}:
        return None
    return name.strip() if outcome_of(result)[0] == "ok" else None
