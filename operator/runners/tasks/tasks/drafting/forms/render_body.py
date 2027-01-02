"""How a form interrogatory response labels each request and response, and the
firm's own sentences for a fixed answer (``FormPolicy``). No sentence is supplied
here, so an unconfigured firm gets an error, not a default."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


LABEL = "FORM INTERROGATORY NO. {n}:"
RESPONSE_LABEL = "RESPONSE TO FORM INTERROGATORY NO. {n}:"
FIXED_KINDS = ("none", "no_information", "not_applicable")


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class FormPolicy:
    """The firm's fixed sentences and labels (its form-responses policy)."""

    sentences: Mapping[str, str]  # kind -> sentence, for every FIXED_KINDS kind
    per_number: Mapping[str, Mapping[str, str]] = field(default_factory=dict)  # number -> kind -> sentence
    label: str = LABEL
    response_label: str = RESPONSE_LABEL

    def sentence(self, number: str, kind: str) -> str:
        return self.per_number.get(number, {}).get(kind) or self.sentences[kind]


def _sentence(raw: Any, where: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or "\n" in raw:
        raise PolicyError(f"{where}: must be one line of text")
    return " ".join(raw.split())


def _template(raw: Any, default: str, where: str) -> str:
    if raw is None:
        return default
    t = _sentence(raw, where)
    if t.count("{n}") != 1 or "{" in t.replace("{n}", ""):
        raise PolicyError(f"{where}: must contain {{n}} once and no other braces")
    return t


def policy_from_mapping(raw: Mapping[str, Any]) -> FormPolicy:
    """Parse the firm's mapping: ``sentences`` (one per kind, all required),
    optional ``per_number`` overrides, optional ``label`` / ``response_label``."""
    if not isinstance(raw, Mapping):
        raise PolicyError("the form-responses policy must be a mapping")
    extra = sorted(set(raw) - {"sentences", "per_number", "label", "response_label"})
    if extra:
        raise PolicyError(f"keys not in the policy: {extra}")
    s = raw.get("sentences")
    if not isinstance(s, Mapping) or sorted(s) != sorted(FIXED_KINDS):
        raise PolicyError(f"sentences must give exactly {list(FIXED_KINDS)}")
    sentences = {k: _sentence(s[k], f"sentences.{k}") for k in FIXED_KINDS}
    per: dict[str, dict[str, str]] = {}
    for n, kinds in (raw.get("per_number") or {}).items():
        if not isinstance(kinds, Mapping) or any(k not in FIXED_KINDS for k in kinds):
            raise PolicyError(f"per_number.{n}: must map some of {list(FIXED_KINDS)} to sentences")
        per[str(n)] = {k: _sentence(v, f"per_number.{n}.{k}") for k, v in kinds.items()}
    return FormPolicy(
        sentences,
        per,
        _template(raw.get("label"), LABEL, "label"),
        _template(raw.get("response_label"), RESPONSE_LABEL, "response_label"),
    )
