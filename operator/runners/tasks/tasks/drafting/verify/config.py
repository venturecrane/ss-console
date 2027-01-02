"""The source check's knobs (``drafting-firm.yaml`` ``verify:``).

The section is OPTIONAL and every key in it is optional: absent, the check
runs on the classes in ``DEFAULT_CLASSES`` (the mediation brief, 2026-11-04:
the brief whose hand verification found 23 wrong items that every later stage
passed) with the defaults below. ``enabled: false`` turns it off for the firm.

    verify:
      enabled:     bool       default true
      classes:     [class]    default [mediation_brief]
      max_loops:   int 0..4   default 2   repair-and-recheck loops
      model:       str        default models.review, else models.audit
      parallelism: int 1..16  default 4   checker calls in flight
      authorities: path       default none: a directory under the inputs root
                              whose PINNED files are primary legal texts
                              (opinions, statutes, jury instructions), one
                              authority per file, named for it

An authority sentence is checked only against primary text: a file in the
matter, or an entry in ``authorities``. With neither, it is "could not verify",
never confirmed from what a model remembers.
"""

from __future__ import annotations

from typing import Any

KEY = "verify"
#: (key, kind, low, high) for the int keys; the closed key set.
KEYS = {
    "enabled": "bool",
    "classes": "list[str]",
    "max_loops": "int",
    "model": "str",
    "parallelism": "int",
    "authorities": "str",
}
RANGES = {"max_loops": (0, 4), "parallelism": (1, 16)}


def validate(body: Any, classes: tuple[str, ...], inputs: dict[str, Any] | None) -> list[str]:
    """Every problem in the ``verify`` section as ``verify.key: message``."""
    if not isinstance(body, dict):
        return [f"{KEY}: expected a map"]
    out = [f"{KEY}.{k}: unknown key (closed key set)" for k in body if k not in KEYS]
    for k, v in body.items():
        kind = KEYS.get(k)
        if kind == "bool" and not isinstance(v, bool):
            out.append(f"{KEY}.{k}: expected bool")
        elif kind == "int":
            lo, hi = RANGES[k]
            if not (isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi):
                out.append(f"{KEY}.{k}: expected an integer {lo}..{hi}")
        elif kind == "str" and not (isinstance(v, str) and v.strip()):
            out.append(f"{KEY}.{k}: expected str")
        elif kind == "list[str]":
            if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
                out.append(f"{KEY}.{k}: expected a list of class names")
            else:
                out += [f"{KEY}.classes: unknown class {x!r} (expected {list(classes)})" for x in v if x not in classes]
    auth = body.get("authorities")
    if isinstance(auth, str) and auth.strip():
        if auth.startswith("/") or ".." in auth.split("/"):
            out.append(f"{KEY}.authorities: must be a directory relative to the inputs directory")
        elif inputs is not None and not authority_paths(auth, inputs):
            out.append(f"{KEY}.authorities: no pinned file under {auth}/ in inputs")
    return out


def authority_paths(directory: str, inputs: dict[str, Any]) -> list[str]:
    """The pinned files of the authority store: inputs entries under it."""
    pre = directory.rstrip("/") + "/"
    return sorted(p for p in inputs if isinstance(p, str) and p.startswith(pre))
