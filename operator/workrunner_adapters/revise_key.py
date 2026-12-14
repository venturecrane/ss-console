"""A revision finished by hand, replayed through today's revision code at $0: could the job have filed it?

    python -m workrunner_adapters.revise_key --delivered <folder> --revised <folder> --ask-file <request text>

``--delivered`` holds the Word files as the firm had them, ``--revised`` the same files as the hand revision
left them (same names), ``--ask-file`` the request's words. No model is called. Code reads whether today's pin
sends the request to the locate read (revise/located.py ``wanted``); takes every unit whose words the hand
revision changed, and in it the words it changed, as the places a locate read would give (a paragraph it took
out whole is located whole and removed: ``pair_units`` lines the paragraphs up by their words); and puts the hand
revision's own text through the revision's admission (``located.admit``: inside the located words only,
everything else the same) and its writing and proof (flow.write_proven: nothing outside the changed units moved).
So a revision held only because nothing pinned it is shown to be one the job now files, given the places;
whether the locate read finds those places is the model's part, judged by the next real request's check.

Prints ONE JSON line of codes and counts, never document text: ``located`` (the request goes to the locate
read), ``pin_stop`` (the stop code's pin gave, or null), ``files``, ``units_changed``, ``spans`` (passages the
hand revision changed), ``filed`` (every file admitted, written and proven), and ``held`` (the first refusal's
code and file, or null). Exit 0 filed, 1 held, 2 could not run.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

from packs.law_ca.documents.revise import apply as apply_mod
from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import flow, located, prove
from packs.law_ca.documents.revise import units as units_mod

_WORD = re.compile(r"\w+")


def changed_words(before: str, after: str) -> list[str]:
    """The words of ``before`` each change from it to ``after`` is about: the words it replaces or removes,
    whole words, or for an addition the word right before it (the first word when it opens the text)."""
    words = [(m.start(), m.end()) for m in _WORD.finditer(before)]
    out: list[str] = []
    for op, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op == "equal" or not words:
            continue
        hit = [w for w in words if w[0] < i2 and i1 < w[1]] if i2 > i1 else []
        if not hit:  # an addition, or a change of punctuation between words: the word before it
            before_it = [w for w in words if w[1] <= i1]
            hit = [before_it[-1] if before_it else words[0]]
        out.append(before[hit[0][0] : hit[-1][1]])
    return list(dict.fromkeys(out))


def pair_units(before: list[Any], after: list[Any]) -> list[tuple[Any, Any | None]] | None:
    """Each delivered unit with its unit in the hand revision, or None for a paragraph it took out whole; None
    when the two do not line up so (a unit added, a heading or item gone). Paragraphs are matched by their
    words (their ids move when one above goes), every other unit by its id."""

    def sig(u: Any) -> tuple[str, str]:
        return (u.kind, str(u.parts.get("whole", "")) if u.kind == "paragraph" else u.id)

    out: list[tuple[Any, Any | None]] = []
    ops = difflib.SequenceMatcher(None, [sig(u) for u in before], [sig(u) for u in after], autojunk=False)
    for op, i1, i2, j1, j2 in ops.get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            if any(b.kind != a.kind for b, a in zip(before[i1:i2], after[j1:j2])):
                return None
            out += list(zip(before[i1:i2], after[j1:j2]))
        elif all(u.kind == "paragraph" for u in before[i1:i2] + after[j1:j2]) and i2 - i1 > j2 - j1:
            out += _keep_closest(before[i1:i2], after[j1:j2])  # some changed, some taken out (or only taken out)
        else:
            return None
    return out


def _keep_closest(before: list[Any], after: list[Any]) -> list[tuple[Any, Any | None]]:
    """Paragraphs ``before`` against fewer ``after``, in order: the ones kept are those whose words come closest
    to the paragraphs that stayed (the best order-keeping match), the rest taken out."""

    def near(b: Any, a: Any) -> float:
        return difflib.SequenceMatcher(None, str(b.parts.get("whole", "")), str(a.parts.get("whole", ""))).ratio()

    n, m = len(before), len(after)
    best = [[0.0] * (m + 1) for _ in range(n + 1)]  # best[i][j]: before[i:] matched to after[j:]
    best[n] = [float("-inf")] * m + [0.0]  # every paragraph that stayed is matched to one
    for i in range(n - 1, -1, -1):
        for j in range(m, -1, -1):
            drop = best[i + 1][j] if n - i - 1 >= m - j else float("-inf")
            keep = near(before[i], after[j]) + best[i + 1][j + 1] if j < m else float("-inf")
            best[i][j] = max(drop, keep)
    out: list[tuple[Any, Any | None]] = []
    j = 0
    for i in range(n):
        drop = best[i + 1][j] if n - i - 1 >= m - j else float("-inf")
        if j < m and near(before[i], after[j]) + best[i + 1][j + 1] >= drop:
            out.append((before[i], after[j]))
            j += 1
        else:
            out.append((before[i], None))
    return out


def key(delivered: Path, revised: Path, ask: str) -> dict[str, Any]:
    """The replay's line (module docstring)."""
    documents = flow.delivered_documents(delivered)
    docs = flow.read_units(documents)
    locate, _pinned, stop = located.wanted(ask, docs)
    line: dict[str, Any] = {
        "located": locate,
        "pin_stop": stop.code if stop is not None else None,
        "files": 0,
        "units_changed": 0,
        "spans": 0,
        "filed": False,
        "held": None,
    }
    for name, data in documents.items():
        path = revised / name
        if not path.is_file():
            continue
        line["files"] += 1
        paired = pair_units(list(docs[name].units), list(units_mod.read(path.read_bytes()).units))
        if paired is None:
            line["held"] = {"code": "units_differ", "file": name}  # a unit added or renumbered by hand
            return line
        places, proposed = [], []
        for unit, same in paired:
            if same is None:  # a paragraph the hand revision took out whole: every word of it located
                was = str(unit.parts.get("whole", ""))
                line["units_changed"] += 1
                line["spans"] += 1
                places.append(located.Place(name, unit.id, was))
                proposed.append(ch.Proposed(len(proposed) + 1, ask, name, unit.id, "whole", "remove_unit"))
                continue
            if unit.label != same.label:  # a heading reworded: no located change rewrites one
                line["held"] = {"code": "changed_heading", "file": name}
                return line
            was, is_now = str(unit.parts.get("whole", "")), str(same.parts.get("whole", ""))
            if was == is_now:
                continue
            if unit.kind not in located.KINDS:
                line["held"] = {"code": f"changed_{unit.kind}", "file": name}
                return line
            words = changed_words(was, is_now)
            line["units_changed"] += 1
            line["spans"] += len(words)
            places += [located.Place(name, unit.id, w) for w in words]
            proposed.append(ch.Proposed(len(proposed) + 1, ask, name, unit.id, "whole", "replace", is_now))
        if not proposed:
            continue
        asks = [located.Ask(ask, tuple(places))]
        try:
            admitted = located.admit(proposed, ask, docs, asks)
            flow.write_proven(data, [ch.compose(p, docs[name]) for p in admitted], [])
        except ch.Refused as exc:
            line["held"] = {"code": exc.code, "file": name}
            return line
        except (apply_mod.ApplyError, prove.Unproven) as exc:
            line["held"] = {"code": f"{ch.UNPROVEN}:{exc.code}", "file": name}
            return line
    line["filed"] = line["files"] > 0 and line["units_changed"] > 0
    return line


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.revise_key")
    ap.add_argument("--delivered", required=True, help="the Word files as the firm had them")
    ap.add_argument("--revised", required=True, help="the same files as the hand revision left them")
    ap.add_argument("--ask-file", required=True, help="the request's words")
    a = ap.parse_args(argv)
    try:
        line = key(Path(a.delivered), Path(a.revised), Path(a.ask_file).read_text(encoding="utf-8"))
    except (OSError, units_mod.UnitsError) as exc:
        print(json.dumps({"error": type(exc).__name__}))
        return 2
    print(json.dumps(line, sort_keys=True))
    return 0 if line["filed"] else 1


if __name__ == "__main__":
    sys.exit(main())
