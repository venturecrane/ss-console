"""The record the firm's workspace sends the seat for one records request, checked: ids, hashes, page ranges
and outcome tokens per item, and nothing else. Pure.

    {"job": <job id>, "matter": <the matter number the plan named>, "cents"?: <spend so far, whole cents>,
     "whole"?: <a whole-request code>,
     "items": [{"n", "asked", "outcome", "agree"?, "files": [{"id", "sha256", "pages"}],
                "refused": [{"id", "why", "pages"}], "candidates": [id], "related": [id], "also": [id],
                "count"?, "over"?}],
     "attach": [{"id", "sha256", "pages"}]}

It is the kind's staged record (``packs/law_ca/matter_documents/job.py`` ``stage_step``) with the job named.
The workspace supplies no recipient, no byte to send and no sentence: ``asked`` is checked again on the seat
to be a run of the request's own words, every file is fetched again by id, and every word of the reply is
code's (``send_plan``).
"""

from __future__ import annotations

import re
from typing import Any

from .. import hand_delivery
from ..hand_delivery import Refused

_ID = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_SHA = re.compile(r"\A[0-9a-f]{64}\Z")
#: A stated range as the kind settles it (``records_contract.picks._prepared``): "3-11,15", or "" for whole.
_PAGES = re.compile(r"\A(?:\d{1,5}(?:-\d{1,5})?(?:,\d{1,5}(?:-\d{1,5})?)*)?\Z")
_NUMBER = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9 ._/-]{0,63}\Z")
#: Each item's one outcome (``records_contract.picks``).
OUTCOMES = frozenset(
    {"attached", "not_attached", "not_found", "ambiguous", "unclear", "too_many", "internal", "over_limit"}
)
#: How two reads settled an item (``picks.agreed``).
AGREE = frozenset({"two", "third", "none"})
MAX_ITEMS = 50
MAX_IDS = 40
MAX_ASKED = 2_000


def _refused_whys() -> frozenset[str]:
    from records_contract import replies

    return frozenset(replies.REFUSED)


def _ids(raw: Any, what: str) -> list[str]:
    if not isinstance(raw, list) or len(raw) > MAX_IDS or not all(isinstance(f, str) and _ID.match(f) for f in raw):
        raise Refused(f"{what} is a list of the listing's file ids")
    return list(raw)


def _file(raw: Any, *, refused: bool) -> dict[str, Any]:
    keys = {"id", "why", "pages"} if refused else {"id", "sha256", "pages"}
    if not isinstance(raw, dict) or set(raw) != keys:
        raise Refused(f"each {'refused file' if refused else 'file'} carries exactly {sorted(keys)}")
    if not _ID.match(str(raw["id"])) or not isinstance(raw["pages"], str) or not _PAGES.match(raw["pages"]):
        raise Refused('a file is its listed id and its stated pages ("3-11,15", or "" for the whole file)')
    if refused:
        if raw["why"] not in _refused_whys():
            raise Refused("a refused file names why by its token")
        return {"id": raw["id"], "why": raw["why"], "pages": raw["pages"]}
    if not isinstance(raw["sha256"], str) or not _SHA.match(raw["sha256"]):
        raise Refused("a file to send carries the sha256 of the bytes the workspace read")
    return {"id": raw["id"], "sha256": raw["sha256"], "pages": raw["pages"]}


def _item(raw: Any) -> dict[str, Any]:
    from records_contract import replies

    if not isinstance(raw, dict) or type(raw.get("n")) is not int or not 1 <= raw["n"] <= MAX_ITEMS:
        raise Refused("each item names its number")
    asked = raw.get("asked")
    if not isinstance(asked, str) or not asked.strip() or len(asked) > MAX_ASKED:
        raise Refused("each item carries the words it asked with")
    if raw.get("outcome") not in OUTCOMES or ("agree" in raw and raw["agree"] not in AGREE):
        raise Refused("each item has one outcome, by its token")
    out: dict[str, Any] = {"n": raw["n"], "asked": asked, "outcome": raw["outcome"]}
    if "agree" in raw:
        out["agree"] = raw["agree"]
    out["files"] = [_file(f, refused=False) for f in _list(raw, "files")]
    out["refused"] = [_file(f, refused=True) for f in _list(raw, "refused")]
    for key in ("candidates", "related", "also"):
        out[key] = _ids(raw.get(key, []), key)
    if "count" in raw:
        if type(raw["count"]) is not int or raw["count"] < 0:
            raise Refused("count is how many files an item could be")
        out["count"] = raw["count"]
    if "over" in raw:
        if raw["over"] not in replies.OVER_LIMIT:
            raise Refused("over names which limit, by its token")
        out["over"] = raw["over"]
    return out


def _list(raw: dict[str, Any], key: str) -> list[Any]:
    got = raw.get(key, [])
    if not isinstance(got, list) or len(got) > MAX_IDS:
        raise Refused(f"{key} is a list")
    return got


def parse(rec: Any, job_id: str, env: dict[str, Any]) -> dict[str, Any]:
    """The record's values, checked (``Refused`` when it is not one)."""
    from records_contract import replies

    if not isinstance(rec, dict) or str(rec.get("job") or "") != job_id:
        raise Refused("the record names this job")
    known = {"job", "matter", "cents", "whole", "items", "attach"}
    if set(rec) - known:
        raise Refused(f"the record carries only {sorted(known)}")
    matter = rec.get("matter")
    if not (matter is None or (isinstance(matter, str) and _NUMBER.match(matter))):
        raise Refused("matter is the matter number the plan named")
    cents = rec.get("cents", 0)
    if isinstance(cents, bool) or not isinstance(cents, int) or cents < 0:
        raise Refused("cents is the run's spend so far, in whole cents")
    whole = rec.get("whole")
    if whole is not None and whole not in replies.WHOLE:
        raise Refused("whole is a whole-request code")
    items = rec.get("items", [])
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise Refused(f"items is a list of at most {MAX_ITEMS}")
    out = [_item(i) for i in items]
    if [i["n"] for i in out] != list(range(1, len(out) + 1)):
        raise Refused("items are numbered 1, 2, 3 ..., each once: one outcome per item")
    attach = [_file(f, refused=False) for f in _list(rec, "attach")]
    return {"matter": matter, "cents": cents, "whole": whole, "items": out, "attach": attach}


def digest(env: dict[str, Any], fields: dict[str, Any]) -> str:
    """What the workspace decided, for which request: not the spend (a confirm after more spend is the same
    record)."""
    return hand_delivery.digest(
        {"request": env.get("message_ref"), **{k: v for k, v in fields.items() if k != "cents"}}
    )


__all__ = ["AGREE", "OUTCOMES", "digest", "parse"]
