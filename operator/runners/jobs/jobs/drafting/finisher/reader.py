"""The hold-only reading: a model that did not make the edit reads each ask
against what the rows did, and the email's words no ask quoted.

WHY (2026-11-30). Code proves the mechanics (every row placed, made and
nothing else changed) and that nothing is fabricated (``facts.py``). Two
failures code cannot see: an ask only partly done (the top redo cause, 9 of
20), and a value moved from another part of the same document (a good
revision does that too, so code cannot refuse it: 1 of 22 good finals passed a
rule that tried). Both are made visible in the gate's report and read here.

THE SHAPE (Law 18, as ``revise/reading.py``). The model sees, per ask, the
attorney's quoted words and the before and after text of every block its rows
touched (or the declared reason it needs none), and the RESIDUE: the email's
own words no ask quoted. It answers JSON only; code parses it and maps:

* any ask ``met: false`` -> ``reader_not_met``;
* ``residue_instruction: true`` -> ``reader_residue_ask`` (the residue asks
  for a change no ask covers);
* a POSSIBLE NAME (a word in capitals or opening a sentence that is found
  nowhere in the document, the email or a source: ``facts.POSSIBLE``) read
  as a person, party or entity name -> ``reader_possible_name``. Round 6:
  code refused these, and 4 real good finals with it ("PASS" in a heading),
  so the word is now listed and asked about; a "no", or no answer about it,
  passes it;
* no answer, no parse, an ask missing from the answer or answered twice, or
  no model -> ``reader_unread``.

It can ONLY REFUSE: a ``met: true`` never turns a code refusal into a pass,
because it is called only on an ``Accepted``. Its ``why`` goes to the
refusal's detail for SMD, never into the attorney's notes or the reply.
The model call is injected (``ask``, the revise lane's ``Ask``): the finish
path builds it on the firm's review model through the job's doorway, which
records its cost; tests pass a fake.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from ..revise.edit import Ask
from ..verify.items import parse_json
from .edits import Reason

STAGE = "finisher-read"
MAX_TOKENS = 2_000
#: Text per block side and residue run the model is shown, at most.
MAX_BLOCK = 6_000
SYSTEM = (
    "You check a revision of a legal document against the attorney's emailed requests. You did not make the "
    "revision. For each numbered ask you get the attorney's own words and, for every paragraph the revision "
    "changed for it, the text BEFORE and AFTER (an empty BEFORE is a new paragraph, an empty AFTER a deleted "
    "one), or the reviser's reason that no change was needed. Decide whether the revision does ALL of what the "
    "ask says: every part of it, at the place it names, with the values it gives. A value copied from another "
    "part of the document into the wrong place is not met. Then read the RESIDUE: the email's words no ask "
    "quoted. residue_instruction is true only when the residue asks for a change to the document; greetings, "
    "thanks, signatures and context are not instructions. Return ONLY JSON: "
    '{"asks": [{"i": <number>, "met": true|false, "why": <one sentence>}], "residue_instruction": true|false, '
    '"residue_why": <one sentence>, "possible_names": [{"word": <the word>, "is_name": true|false}]}. '
    "POSSIBLE NAMES are words the revision brought in that appear nowhere in the document, the email or the "
    "sources. For each, is_name is true when, as used in its paragraph, it is a person's, a party's or an "
    "entity's name; false when it is an ordinary word. Answer [] when there are none."
)


def _cut(s: str) -> str:
    s = str(s or "")
    return s if len(s) <= MAX_BLOCK else s[:MAX_BLOCK] + " [...]"


def user(reading: Mapping[str, Any]) -> str:
    """The reader's prompt from the gate's ``report["reader"]``."""
    asks = []
    for a in reading.get("asks") or []:
        blocks = [
            {
                "where": f"after paragraph {b['after_block']}" if "after_block" in b else f"paragraph {b.get('block')}",
                "before": _cut(b.get("before", "")),
                "after": _cut(b.get("after", "")),
            }
            for b in a.get("blocks") or []
        ]
        entry: dict[str, Any] = {"i": a.get("i"), "attorney_said": a.get("quote"), "changes": blocks}
        if a.get("none"):
            entry["no_change_because"] = a["none"]
        asks.append(entry)
    residue = [_cut(r.get("text", "")) for r in reading.get("residue") or []]
    maybe = [
        {"word": m.get("word"), "paragraph": m.get("block")}
        for m in reading.get("possible_names") or []
        if isinstance(m, dict)
    ]
    return (
        "THE ASKS AND WHAT THE REVISION DID:\n"
        + json.dumps(asks, indent=1, ensure_ascii=False)
        + "\n\nRESIDUE (the email's words no ask quoted):\n"
        + json.dumps(residue, indent=1, ensure_ascii=False)
        + "\n\nPOSSIBLE NAMES (found nowhere in the file; is any of these a person, party or entity name?):\n"
        + json.dumps(maybe, indent=1, ensure_ascii=False)
    )


def decide(reading: Mapping[str, Any], answer: Any) -> list[Reason]:
    """The refusals the model's parsed ``answer`` maps to; [] only when every
    ask is read as met and the residue asks nothing."""
    want = [a.get("i") for a in reading.get("asks") or []]
    if not isinstance(answer, dict) or not isinstance(answer.get("residue_instruction"), bool):
        return [Reason("reader_unread", None, "the reading did not answer in the expected shape")]
    got: dict[Any, dict[str, Any]] = {}
    for v in answer.get("asks") or []:
        if isinstance(v, dict) and v.get("i") in got:
            return [Reason("reader_unread", None, f"the reading answered ask {v.get('i')!r} twice")]
        if isinstance(v, dict) and isinstance(v.get("met"), bool):
            got[v.get("i")] = v
    missing = [i for i in want if i not in got]
    if missing:
        return [Reason("reader_unread", None, f"the reading did not answer ask(s) {missing}")]
    why = [
        Reason("reader_not_met", None, f"ask {i}: {str(got[i].get('why') or '')[:300]}")
        for i in want
        if not got[i]["met"]
    ]
    if answer["residue_instruction"]:
        why.append(Reason("reader_residue_ask", None, str(answer.get("residue_why") or "")[:300]))
    asked_about = {str(m.get("word") or "").lower() for m in reading.get("possible_names") or [] if isinstance(m, dict)}
    named = [
        str(v.get("word") or "")
        for v in answer.get("possible_names") or []
        if isinstance(v, dict) and v.get("is_name") is True and str(v.get("word") or "").lower() in asked_about
    ]
    if named:
        why.append(Reason("reader_possible_name", None, f"read as a name found nowhere: {', '.join(named)[:280]}"))
    return why


def read(reading: Mapping[str, Any], ask: Ask | None) -> list[Reason]:
    """The reading run once and decided; any failure is ``reader_unread``."""
    if ask is None:
        return [Reason("reader_unread", None, "no model to read with")]
    if not reading.get("asks"):
        return [Reason("reader_unread", None, "no asks to read: the gate ran without them")]
    try:
        text = ask(STAGE, SYSTEM, user(reading), MAX_TOKENS)
    except Exception as exc:  # noqa: BLE001 - a failed reading holds; it never passes
        return [Reason("reader_unread", None, f"the reading failed: {type(exc).__name__}")]
    return decide(reading, parse_json(text))


def check(base: bytes, got: Any, request: str, sources: Mapping[str, str], *, ask: Ask | None = None) -> list[Reason]:
    """The finish path's call after code acceptance: the refusals of the
    reading of ``got.report["reader"]`` (built by ``accept``). ``base``,
    ``request`` and ``sources`` are the finish path's own arguments; the
    reading reads only what the gate put in its report. A report without a
    reading is ``reader_unread``: it never passes by default."""
    del base, request, sources
    report = getattr(got, "report", None)
    reading = report.get("reader") if isinstance(report, dict) else None
    if not isinstance(reading, dict):
        return [Reason("reader_unread", None, "the gate's report holds nothing to read")]
    return read(reading, ask)


__all__ = ["MAX_TOKENS", "STAGE", "SYSTEM", "check", "decide", "read", "user"]
