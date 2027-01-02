"""The documented maximum output of each model."""

from __future__ import annotations


#: The documented maximum output per call, streamed (the Models API's
#: ``max_tokens`` for each id). A model not listed keeps the firm's lever.
OUTPUT_MAX = {
    "claude-opus-5-6": 128_000,
    "claude-opus-5-5": 128_000,
    "claude-opus-5": 128_000,
    "claude-sonnet-5-6": 128_000,
    "claude-sonnet-5-5": 128_000,
    "claude-sonnet-5": 128_000,
    "claude-fable-5-1": 128_000,
    "claude-fable-5-2": 128_000,
}
