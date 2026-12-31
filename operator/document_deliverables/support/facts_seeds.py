"""The pages the facts checker seeds by a sentence's words (facts_words ``why``), placed across the whole row's
filed documents at once (facts_sections.py cuts the sections; this fills them).

BUDGET (:func:`allowed`). Seeds may cost, at the price a first call is held to (check_call ``project``), at most
:data:`SEED_USD_SHARE` of the limit the check's purse is given (check_spend ``limit_of``: the row's side ceiling and
the authored ``monitor.check_max_usd``) and never more than what the
limit leaves once every section has been read without seeds and check_spend ``round2_reserve`` is held for the
checker's own asks: the documents always read whole under the limit, and the seeds take only what is left. With no limit authored, or no price table read, :data:`SEED_DOC_SHARE` of the
documents' lead text, at least :data:`SEED_DOC_FLOOR` characters.

WHAT (:func:`candidates`). Only a sentence's rank-1 page, only when its words match is strong (facts_words ``why``)
and the page is as high as any, and only when no page its writer cited prints one of its values (an amount, date,
number or code): the writer cited nothing that could state it.

ORDER (:func:`place`). Best first across every document, never in document order, so an early section cannot spend
what a later one needs: strongest match first. A page is limited by its section's call room (the cut reserved room
for it).

WHY (``seed_why``). Each sentence's reason, for the dry run: facts_words ``why``'s (``no_fact_kind``, ``weak``,
``tie``, ``top_is_lead``), ``lead_has_value`` (a page its writer cited prints one of its values), ``not_top`` (its
first page is not as high as any), or what became of its page: ``seeded``, ``in_section`` (the section holds it
already), ``other`` (no text page), ``section_budget`` (no room in its call), ``doc_budget`` (the budget is spent).

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Ctx, Material

#: The share of the check's limit seeds may cost: small, because a words match alone rarely finds a matter's
#: true source (measured on a real matter); the checker's own asks in its second round are the route to the rest.
SEED_USD_SHARE = 0.03
#: The share of the limit kept spare beside the seeds, for a call's rounding to whole tokens.
SPARE = 0.005
#: A near second's text per section, as a share of its lead text, and at least about two pages.
SEED_SHARE, SEED_FLOOR = 0.25, 10_000
#: With no limit or price read: the documents' seeding as a share of their lead text, at least about three pages.
SEED_DOC_SHARE, SEED_DOC_FLOOR = 0.03, 12_000


def _price(ctx: Ctx) -> float | None:
    """USD per character of a call's input, as check_call ``project`` holds a first call to it; None unread."""
    try:
        from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner
        from packs.law_ca.documents import models as model_table
        from document_deliverables.support import direct_model
        from document_deliverables.support import facts_question as fq

        pricing = Pricing.load(direct_model.PRICING)
        rate = pricing.rate_for(model_table.of(fq.QUESTION.model_key))
        return rate.input_per_million_cents * pricing.cache_write_multiplier / direct_model.CHARS_PER_TOKEN / 1e8
    except Exception:  # noqa: BLE001 - the price table or model names unread: the char rule stands in
        return None


def _limit(ctx: Ctx) -> float | None:
    """The limit the check's purse is given at its most (check_spend ``limit_of``: the row's side ceiling and the
    authored ``monitor.check_max_usd``), None when neither can be read."""
    from document_deliverables.support import check_questions, check_spend

    try:
        return check_spend.limit_of(ctx.home)
    except Exception:  # noqa: BLE001 - the side ceiling unread (no conversation laid out): the authored limit alone
        return check_questions.check_max()


def allowed(ctx: Ctx, cuts: list[Any]) -> tuple[int, float | None]:
    """(the characters seeds may add across the row, the dollars that is or None) (module doc). ``cuts``: each
    file's sections as facts_sections ``_cut`` gives them, before seeding."""
    from document_deliverables.support import check_call, check_spend
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import facts_sections

    lead = sum(facts_sections.size(m)[0] for cut in cuts for s in cut for m in {m: None for ms in s.per for m in ms})
    fallback = max(SEED_DOC_FLOOR, int(SEED_DOC_SHARE * lead))
    top, price = _limit(ctx), _price(ctx)
    if top is None or not price:
        return fallback, None
    try:
        from packs.law_ca.documents import models as model_table

        model = model_table.of(fq.QUESTION.model_key)
        prefix = fq.QUESTION.prefix(ctx) if fq.QUESTION.prefix else ""
        whole = sum(check_call.project(u, fq.QUESTION, model, prefix) for u in facts_sections.unseeded(ctx, cuts))
    except Exception:  # noqa: BLE001 - a unit not priced: the char rule stands in
        return fallback, None
    usd = max(0.0, min(SEED_USD_SHARE * top, (1 - SPARE - check_spend.ROUND2_SHARE) * top - whole))
    ctx.memo["seed_whole_now"] = whole
    return int(usd / price), usd


def cost(m: Material) -> int:
    """A text page's characters in a call, as check_call ``project`` counts them (its label and framing)."""
    return len(m.text) + len(m.label) + 40


def place(ctx: Ctx, cuts: list[Any]) -> None:
    """Seed every file's sections (module doc), in place: each section's ``per`` gains its seeded pages."""
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import facts_sections

    budget, usd = allowed(ctx, cuts)
    whys = ctx.memo.setdefault("seed_why", {})
    wants = []
    for cut in cuts:
        for s in cut:
            for i, st in enumerate(s.lines):
                pages, why, best, score = s.cands[i]
                whys[facts_sections.key(st)] = why
                for page in pages:
                    wants.append((0 if page in best else 1, -score, len(wants), s, i, page, page == pages[0]))
    wants.sort(key=lambda w: w[:3])
    spent, fates = 0, {}
    for _tier, _score, _n, s, i, page, first in wants:
        st = s.lines[i]
        m = fq.material(ctx, *page)
        fate = ""
        if m is None or m.kind != "text":
            fate = "other"
        elif m.label in s.labels():
            fate = "in_section"
        elif len(m.text) > s.room(top=page in s.cands[i][2]):
            fate = "section_budget"
        elif spent + cost(m) > budget:
            fate = "doc_budget"
        else:
            s.per[i] = [*s.per[i], replace(m, seeded=True, sha="")]
            spent += cost(m)
            fate = "seeded"
        fates.setdefault(facts_sections.key(st), {})[first] = fate
    for k, got in fates.items():  # seeded if any page was; else what became of its first page
        whys[k] = "seeded" if "seeded" in got.values() else got.get(True, whys[k])
    price = _price(ctx)
    whole = ctx.memo.pop("seed_whole_now", None)
    ctx.memo["seed_budget"] = (spent * price if price else None, usd)  # the row's own figures, for the dry run
    ctx.memo["seed_whole"] = whole


def limits_line(ctx: Ctx) -> str:
    """``sections_first_call_usd W limit_for_full_seeds_usd L``: what every section costs at first-call prices
    before seeds (what the allowance is figured against), and the limit at which the allowance reaches its full
    :data:`SEED_USD_SHARE`; ``unknown`` when not priced."""
    whole = ctx.memo.get("seed_whole")
    if whole is None:
        return "sections_first_call_usd unknown limit_for_full_seeds_usd unknown"
    from document_deliverables.support import check_spend

    full = whole / (1 - SPARE - check_spend.ROUND2_SHARE - SEED_USD_SHARE)  # the hold and the share grow with it
    return f"sections_first_call_usd {whole:.2f} limit_for_full_seeds_usd {full:.2f}"


def usd_line(ctx: Ctx) -> str:
    """``used/allowed`` in USD at a first call's price, or ``unknown``."""
    used, usd = ctx.memo.get("seed_budget", (None, None))
    return f"{used:.2f}/{usd:.2f}" if used is not None and usd is not None else "unknown"


def candidates(ctx: Ctx, st: vs.Statement, ms: list[Material]) -> tuple[list[tuple[str, int]], str, set[Any], float]:
    """(the pages to seed for the sentence, why, its top pages, its top score) (facts_words ``why``)."""
    from document_deliverables.support import facts_sections, facts_words

    own = [a for m in ms if (a := facts_sections.at(m))]
    pages, why = facts_words.why(ctx, st, own, [])
    if not pages:
        return [], why, set(), 0.0
    facts = {k for k in vs.keys(st.text) if k[0] in vs.FACT_KINDS}
    if any(facts & vs.page_keys(m.text or m.layer) for m in ms):  # a page its writer cited prints one of its values
        return [], "lead_has_value", set(), 0.0
    got = facts_words.scored(ctx, st.text, own, st.before)
    best = facts_words.tops(ctx, st, own) if why == "seeded" else set()
    if pages[0] not in best:  # only the rank-1 page, and only as high as any (a strong match's top)
        return [], why if why != "seeded" else "not_top", set(), 0.0
    return pages[:1], why, best, got[0][0] if got else 0.0


__all__ = ["SEED_DOC_FLOOR", "SEED_DOC_SHARE", "SEED_FLOOR", "SEED_SHARE", "SEED_USD_SHARE", "SPARE", "allowed", "candidates", "cost", "limits_line",
           "place", "usd_line"]  # fmt: skip
