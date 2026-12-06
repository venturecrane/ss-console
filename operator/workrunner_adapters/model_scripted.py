"""A model stand-in for the tests: each turn answered from the case's key.json as a careful reader would.

It lists the files, opens every page of each discovery paper and of the court
filing the key names, looks at every scanned page as an image, and finishes
with the candidates, anchors and caption the key implies. It is dumb about the
key in one deliberate way: for a page with a text layer it returns ANCHORS,
never the request's text, chosen from the page as ``open_pages`` showed it,
so the code that copies the words between them is really tested. For a
scanned page it transcribes from the image it was shown (the ``.scan.txt``
bytes of a fictional case), as a real reader must.

``fault`` makes the falsifiers (packs/law_ca/tests/test_read_served.py):
``wrong_anchor`` names a start anchor that is not on the page on every attempt;
``wrong_anchor_once`` only until the brief names it as failed; ``hands_text``
also returns made-up request text for text-layer pages; ``drop_ours`` leaves
out the sets our client propounded; ``include_ours`` reports them and reads
their requests as if they were owed; ``skip_first`` leaves out the first request
and numbers the rest from 1; ``drop_last`` leaves out the last request;
``early_end`` ends a request with subparts at the end of its subpart (a);
``role_in_party`` prints the responding party as "Plaintiff <name>.";
``stranger_party`` names a responding party that is in no record.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from workrunner.ports.model import ModelReply
from workrunner_adapters.kept import KeptReader

FAULTS = (
    "none",
    "wrong_anchor",
    "wrong_anchor_once",
    "hands_text",
    "drop_ours",
    "include_ours",
    "skip_first",
    "drop_last",
    "early_end",
    "role_in_party",
    "stranger_party",
)
PAGES_PER_OPEN = 10
_CHECKED = re.compile(r"\[X\]\s+(\d+\.\d+)")
NOT_ON_PAGE = "words that appear on no page of this paper"
MADE_UP_TEXT = "Text the model wrote that is not on the page."


def _flat(text: str) -> str:
    return " ".join(text.split())


def _unique_prefix(text: str, page: str, *, least: int = 5) -> str:
    """The fewest leading words (at least ``least``) that occur once on the page as shown."""
    words = text.split()
    for n in range(min(least, len(words)), len(words) + 1):
        candidate = " ".join(words[:n])
        if page.count(candidate) == 1:
            return candidate
    return " ".join(words[: min(6, len(words))])


def _unique_suffix(text: str, *, least: int = 4) -> str:
    """The fewest trailing words (at least ``least``) that occur once in the request itself."""
    words = text.split()
    for n in range(min(least, len(words)), len(words) + 1):
        candidate = " ".join(words[-n:])
        if text.count(candidate) == 1:
            return candidate
    return text


def _scan_flat(raws: list[str]) -> str:
    """Scans' transcriptions as one run of text: each footer dropped, line-end hyphens joined."""
    lines = [line for raw in raws for line in [x.strip() for x in raw.splitlines() if x.strip()][:-1]]
    text = ""
    for line in lines:
        if len(text) > 1 and text.endswith("-") and text[-2].isalpha():
            text = text[:-1] + line
        else:
            text = f"{text} {line}" if text else line
    return _flat(text)


class ScriptedModel:
    def __init__(self, case_dir: Path | str, *, ask: str, kept: KeptReader, fault: str = "none") -> None:
        if fault not in FAULTS:
            raise ValueError(fault)
        self.case_dir = Path(case_dir)
        self.key = json.loads((self.case_dir / "key.json").read_text(encoding="utf-8"))
        self.ask = ask
        self.kept = kept
        self.fault = fault
        self.calls = 0

    def price(self, request: dict[str, Any]) -> int:
        return 0

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        self.calls += 1
        seen = self._seen(idem_key, request["messages"])
        action = self._next_action(seen)
        content = action if action is not None else {"finish": self._finish(seen, str(request["brief"]))}
        return ModelReply(content=content, cost_micros=0, usage={})

    # -- what the earlier turns showed -----------------------------------------------------------

    def _seen(self, idem_key: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
        calls = {m["tool_call"]["id"]: m["tool_call"] for m in messages if "tool_call" in m}
        seen: dict[str, Any] = {"listing": None, "pages": {}, "images": {}}
        for m in messages:
            if m.get("role") != "tool" or "ref" not in m.get("result", {}):
                continue
            call = calls[m["tool_call_id"]]
            data = self.kept(idem_key, m["result"]["ref"])
            if call["name"] == "list_files":
                seen["listing"] = json.loads(data)
            elif call["name"] == "open_pages":
                shown = json.loads(data)
                for page in shown["pages"]:
                    seen["pages"][(shown["file"], page["page"])] = page["text"]
            elif call["name"] == "page_image":
                seen["images"][(call["input"]["file"], call["input"]["page"])] = data.decode("utf-8")
        return seen

    def _wanted_files(self) -> list[str]:
        files = [c["file"] for c in self.key["candidates"]]
        caption = self.key.get("caption")
        return files + ([caption["file"]] if caption and caption["file"] not in files else [])

    def _next_action(self, seen: dict[str, Any]) -> dict[str, Any] | None:
        if seen["listing"] is None:
            return {"tool_call": {"name": "list_files", "input": {}}}
        sizes = {f["id"]: f["pages"] for f in seen["listing"]}
        for file_id in self._wanted_files():
            unopened = [p for p in range(1, sizes[file_id] + 1) if (file_id, p) not in seen["pages"]]
            if unopened:
                last = min(unopened[0] + PAGES_PER_OPEN - 1, sizes[file_id])
                return {
                    "tool_call": {"name": "open_pages", "input": {"file": file_id, "first": unopened[0], "last": last}}
                }
        for (file_id, page), text in sorted(seen["pages"].items()):
            # A scan has only its image; a form's checked boxes show only on the image (ruling R2).
            if (text is None or file_id in self._form_files()) and (file_id, page) not in seen["images"]:
                return {"tool_call": {"name": "page_image", "input": {"file": file_id, "page": page}}}
        return None

    # -- the finish ------------------------------------------------------------------------------

    def _finish(self, seen: dict[str, Any], brief: str) -> dict[str, Any]:
        variants = [v for v in self.key.get("variants", []) if v["ask"] == self.ask]
        candidates, sets = [], []
        for c in self.key["candidates"]:
            ours = c.get("not_owed_because") == "propounded_by_our_client"
            if ours and self.fault == "drop_ours":
                continue
            candidates.append(
                {
                    "file": c["file"],
                    "title": c.get("title_on_paper", ""),
                    "propounded_by": c["propounded_by"],
                    "propounded_to": c["propounded_to"],
                    "set_type": c["set_type"] or "other",
                    "kind": c.get("kind", "other") if c["set_type"] is None else None,
                    "set_number": c["set_number"],
                    "date_served": c["date_served"],
                    "is_response": c.get("not_owed_because") == "is_a_response",
                    "response_file": self._response_file(c),
                }
            )
            candidates[-1]["propounded_to"] = self._responding_as_printed(c["propounded_to"])
            if ours and self.fault == "include_ours":
                sets.append(self._made_up_set(c["file"]))
        for owed in self.key["owed_sets"]:
            sets.append(self._read_set(owed, seen, brief))
        return {
            "ask_refers": [[f] for f in variants[0]["answers"]] if variants else [],
            "candidates": candidates,
            "sets": sets,
            "caption": {k: v for k, v in (self.key.get("caption") or {}).items()} or None,
        }

    def _response_file(self, served: dict[str, Any]) -> str | None:
        """The response on the matter that answers this paper, as a careful reader would name it."""
        if not served["response_on_matter"]:
            return None
        for c in self.key["candidates"]:
            swapped = (_flat(c["propounded_by"]).casefold(), _flat(c["propounded_to"]).casefold()) == (
                _flat(served["propounded_to"]).casefold(),
                _flat(served["propounded_by"]).casefold(),
            )
            same = (c["set_type"], c["set_number"]) == (served["set_type"], served["set_number"])
            if c.get("not_owed_because") == "is_a_response" and swapped and same:
                return c["file"]
        return None

    def _responding_as_printed(self, name: str) -> str:
        if self.fault == "role_in_party":
            return f"Plaintiff {name}."
        return "SOMEONE NAMED IN NO RECORD" if self.fault == "stranger_party" else name

    def _made_up_set(self, file_id: str) -> dict[str, Any]:
        """A set our client propounded, read as if owed: code must drop it whatever it holds."""
        return {"file": file_id, "requests": [{"number": 1, "page": 1, "start": NOT_ON_PAGE, "end": NOT_ON_PAGE}]}

    def _read_set(self, owed: dict[str, Any], seen: dict[str, Any], brief: str) -> dict[str, Any]:
        file_id = owed["file"]
        out: dict[str, Any] = {"file": file_id, "stated_count": None, "requests": []}
        if owed.get("runs"):
            out["runs"] = [{"heading": r["heading"], "first": r["first"], "last": r["last"]} for r in owed["runs"]]
        if owed["set_type"] == "form_interrogatories":
            out["requests"] = self._form_items(file_id, seen)
            return out
        for i, r in enumerate(self._requests_as_read(owed["requests"])):
            item: dict[str, Any] = {"number": r["number"], "page": r["page"]}
            if "run" in r:
                item["run"] = r["run"]
            page = seen["pages"].get((file_id, r["page"]))
            if page is None:
                # A request can run onto the next page, so the reader looks at both images.
                shown = [seen["images"].get((file_id, p)) for p in (r["page"], r["page"] + 1)]
                item["text"] = self._transcribe([s for s in shown if s is not None], r["number"], r["text"])
            else:
                item["start"] = _unique_prefix(r["text"], page)
                item["end"] = self._end_anchor(r["text"])
                if i == 0 and self._anchor_wrong(brief):
                    item["start"] = NOT_ON_PAGE
                if self.fault == "hands_text":
                    item["text"] = MADE_UP_TEXT
            out["requests"].append(item)
        return out

    def _requests_as_read(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The key's requests, or the faulty reading a falsifier asks for."""
        if self.fault == "skip_first":
            return [{**r, "number": i + 1} for i, r in enumerate(requests[1:])]
        if self.fault == "drop_last":
            return requests[:-1]
        return requests

    def _end_anchor(self, text: str) -> str:
        if self.fault == "early_end" and "(b)" in text:
            return " ".join(text.split("(b)")[0].split()[-4:])  # the end of subpart (a), inside the request
        return _unique_suffix(text)

    def _anchor_wrong(self, brief: str) -> bool:
        if self.fault == "wrong_anchor":
            return True
        return self.fault == "wrong_anchor_once" and "An earlier reading" not in brief

    def _form_files(self) -> set[str]:
        return {o["file"] for o in self.key["owed_sets"] if o["set_type"] == "form_interrogatories"}

    def _form_items(self, file_id: str, seen: dict[str, Any]) -> list[dict[str, Any]]:
        """The checked boxes, read off each page as shown: text or image."""
        items = []
        for (fid, page), shown in sorted(seen["pages"].items()):
            if fid != file_id:
                continue
            text = seen["images"].get((fid, page)) or shown or ""
            items += [{"number": n, "page": page} for n in _CHECKED.findall(text)]
        return items

    def _transcribe(self, images: list[str], number: Any, key_text: str) -> str:
        """What the images show for this request: its words read off the pages, not taken from the key.

        The reader finds the request's heading ("NO. 3:") and reads from there, so two requests that
        begin with the same words are not confused.
        """
        flat = _scan_flat(images)
        words = key_text.split()
        head, tail = " ".join(words[:4]), " ".join(words[-3:])
        heading = flat.find(f"NO. {number}:")
        start = flat.find(head, max(heading, 0))
        end = flat.find(tail, start)
        if start < 0 or end < 0:
            return ""  # not on this page as shown: a careful reader returns nothing rather than guess
        return flat[start : end + len(tail)]
