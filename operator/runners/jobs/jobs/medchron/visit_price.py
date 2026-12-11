"""What the visit-first writer (``map``) and its check (``visit_check``) are
projected to cost, from the unit's own packets (plan chron-visit-first, "6.
Config and interplay"). $0: reads files, calls nothing.

``map``: one request per visit packet not yet written (``compose.produced``),
each the writer's system prompt plus the packet in, and the packet's share of
output out (``OUT_PER_IN``), at the composition tier's rate. Once ten packets
are written, the figure is re-priced from what they cost (``usage.jsonl``,
every row of every written packet, retries included), and again
at every tenth packet after (``REPRICE_EVERY``), so an assumption about
reasoning tokens stands only until the job's own spend replaces it.

``visit_check``: one repair request per failing visit, priced as a share of
the writer's spend (``CHECK_SHARE``), the written packets at what they cost
and the rest as projected.

The fact-list writer (``chronology.visit_writer: fact_list``,
``stages/compose_facts``) is priced as its two requests: each packet's
extract, read in chunks (``fact_chunks.count``), each chunk with the extract
prompt, the packet in and ``FACT_OUT_PER_IN`` of it out; the gap pass when on,
each chunk again with its rows listed and ``GAP_OUT_PER_IN`` out; and the
visit's write requests at ``WRITE_SHARE`` of the extract. Both
are assumptions until ten packets re-price them from ``usage.jsonl``, where
the write rows count toward the visit's first packet (``NN.write``).

Both are None outside the visit-first form (``map`` then writes windows, which
carry no projection, as before; ``visit_check`` spends nothing).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: Characters per token for a projection (``update/review_pages.CHARS_PER_TOKEN``).
CHARS_PER_TOKEN = 4
#: Output tokens per input token of a packet: the plan's bill for a job the
#: size of 01M8TBR8 (writer input $2.53 and output $6.78 at $4 and $20 per
#: million, 632,500 tokens in and 339,000 out), reasoning included.
OUT_PER_IN = 0.54
#: ``visit_check``'s repair requests against the writer's spend: the plan's
#: bill, $3.05 of repair against $9.31 of writer input and output.
CHECK_SHARE = 0.33
#: The writer's figure is re-priced from its own spend every this many packets.
REPRICE_EVERY = 10
#: The fact-list writer: the extract's rows out per packet token in, reasoning
#: included, and its write requests against the extract's cost.
FACT_OUT_PER_IN = 0.4
WRITE_SHARE = 0.5
#: The gap pass's new rows out per packet token in (most chunks miss little).
GAP_OUT_PER_IN = 0.05


def _rec(run_dir: Path, slug_dir: Path, unit: str) -> dict[str, Any] | None:
    from .visits import record as R

    return R.read(run_dir) if R.is_visit_first(slug_dir, unit) else None


def _system_chars(cfg: Any, writer: str = "prose") -> int:
    from . import prompts
    from .config import WRITER_FACTS

    if writer == WRITER_FACTS:
        return len(prompts.raw("visit-extract-system"))
    base = prompts.load("map-system", cfg, admin_pages=cfg.admin_pages)
    return len(base) + len(prompts.raw("map-visit-system"))


def writer_of(run_dir: Path | None, cfg: Any) -> str:
    """The unit's recorded visit-first writer, else the firm's setting (``medchron/form.visit_writer``)."""
    from . import form as FORM
    from .config import WRITER_FACTS

    got = FORM._record(run_dir.parent.parent, run_dir.name).get("visit_writer") if run_dir is not None else None
    return str(got or getattr(cfg, "visit_writer", WRITER_FACTS))


def _usd(tokens_in: float, tokens_out: float, model: str, pricing: Any) -> float:
    return float(pricing.price_row({"model": model, "in": int(tokens_in), "out": int(tokens_out)}))


def _spent_by_packet(run_dir: Path, model: str, pricing: Any) -> dict[int, float]:
    """Dollars each packet's calls cost, from ``usage.jsonl`` (a part or page
    half, ``3.1``, counts toward its packet, ``3``)."""
    from ..stages.compose import read_usage

    out: dict[int, float] = {}
    for row in read_usage(run_dir):
        label = str(row.get("chunk") or "").split(".", 1)[0]
        if not label.isdigit() or row.get("refused"):
            continue
        out[int(label)] = out.get(int(label), 0.0) + _usd(row.get("in") or 0, row.get("out") or 0, model, pricing)
    return out


def _split(run_dir: Path, rec: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(written packets, packets still to write), in request order."""
    from ..stages.compose import produced

    rows = [r for r in rec.get("packets") or [] if isinstance(r, dict)]
    done = [r for r in rows if produced(run_dir, int(r["i"]))]
    return done, [r for r in rows if r not in done]


def _each_usd(chars: int, system_chars: int, model: str, pricing: Any, writer: str = "prose",
              cfg: Any = None) -> float:  # fmt: skip
    from .config import WRITER_FACTS

    packet = chars / CHARS_PER_TOKEN
    if writer == WRITER_FACTS:
        return _facts_usd(packet, system_chars / CHARS_PER_TOKEN, model, pricing, cfg)
    return _usd(packet + system_chars / CHARS_PER_TOKEN, packet * OUT_PER_IN, model, pricing)


def _facts_usd(packet: float, system: float, model: str, pricing: Any, cfg: Any) -> float:
    """A packet of `packet` tokens under the fact-list writer: its chunks' extracts, their gap pass, the write."""
    from .prompts import raw
    from .visits import fact_chunks as FK

    n = FK.count(int(packet * CHARS_PER_TOKEN), FK.pages_lever(cfg))
    rows = packet * FACT_OUT_PER_IN
    extract = _usd(packet + n * system, rows, model, pricing)
    gap = 0.0
    if FK.gap_on(cfg):
        gap_system = system + len(raw("visit-gap-system")) / CHARS_PER_TOKEN
        gap = _usd(packet + n * gap_system + rows, packet * GAP_OUT_PER_IN, model, pricing)
    return (1 + WRITE_SHARE) * extract + gap


def _measured(done: list[dict[str, Any]], spent: dict[int, float]) -> float | None:
    """The mean cost of a written packet over the first ``REPRICE_EVERY * k``
    written, or None before ten are."""
    n = len(done) // REPRICE_EVERY * REPRICE_EVERY
    if not n:
        return None
    return sum(spent.get(int(r["i"]), 0.0) for r in done[:n]) / n


def writer_usd(run_dir: Path, rec: dict[str, Any], cfg: Any, pricing: Any) -> tuple[float, float]:
    """(dollars the written packets cost, dollars the rest are projected to cost)."""
    from .. import llm

    model = llm.model_for(cfg, "composition")
    done, todo = _split(run_dir, rec)
    spent = _spent_by_packet(run_dir, model, pricing)
    per = _measured(done, spent)
    if per is not None:
        rest = per * len(todo)
    else:
        writer = writer_of(Path(run_dir), cfg)
        sys_chars = _system_chars(cfg, writer)
        rest = sum(_each_usd(int(r.get("chars") or 0), sys_chars, model, pricing, writer, cfg) for r in todo)
    return sum(spent.get(int(r["i"]), 0.0) for r in done), rest


def packets_usd(chars: list[int], cfg: Any, pricing: Any, run_dir: Path | None = None) -> float:
    """The writer's projection for packets of `chars` characters, none written
    (``redo_plan``: a redo before it starts, with the firm's writer; the
    sample, with its scratch unit's)."""
    from .. import llm

    writer = writer_of(run_dir, cfg)
    model, sys_chars = llm.model_for(cfg, "composition"), _system_chars(cfg, writer)
    return sum(_each_usd(c, sys_chars, model, pricing, writer, cfg) for c in chars)


def map_usd(slug_dir: Path, unit: str, cfg: Any, pricing: Any) -> float | None:
    """The packets not yet written, or None outside the visit-first form."""
    run_dir = Path(slug_dir) / "runs" / unit
    rec = _rec(run_dir, Path(slug_dir), unit)
    return None if rec is None else writer_usd(run_dir, rec, cfg, pricing)[1]


def check_usd(slug_dir: Path, unit: str, cfg: Any, pricing: Any) -> float | None:
    """``visit_check``'s repair requests, or None outside the visit-first form."""
    run_dir = Path(slug_dir) / "runs" / unit
    rec = _rec(run_dir, Path(slug_dir), unit)
    if rec is None:
        return None
    spent, rest = writer_usd(run_dir, rec, cfg, pricing)
    return CHECK_SHARE * (spent + rest)


__all__ = [
    "CHECK_SHARE",
    "FACT_OUT_PER_IN",
    "GAP_OUT_PER_IN",
    "OUT_PER_IN",
    "WRITE_SHARE",
    "writer_of",
    "REPRICE_EVERY",
    "check_usd",
    "map_usd",
    "packets_usd",
    "writer_usd",
]
