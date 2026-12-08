"""The old route's names for the page check, bound to the pack's copy in the page check's reading.

The ported tests (``test_chron_pagecheck_*.py``) keep the old tests' bodies: they call ``R.number_keys``,
``N.spans`` and ``V.check`` as the old route spelled them, whose default was the page check's reading. The
pack's default is the fact list's, so each name here passes ``page=True``.
"""

from __future__ import annotations

from functools import partial
from types import SimpleNamespace

from packs.law_ca.chronology.facts import negation as NEG, numbers as NUM
from packs.law_ca.chronology.pagecheck import check as CHK, entry as ENT, request as REQ, rules as RUL

R = SimpleNamespace(
    cites_of=NUM.cites_of,
    clinical_negations=RUL.clinical_negations,
    coverage=RUL.coverage,
    fabrication=RUL.fabrication,
    key_pool=NUM.key_pool,
    negated_in=partial(NEG.negated_in, page=True),
    negated_objects=NEG.objects,
    number_keys=partial(NUM.number_keys, page=True),
    sentences=NEG.sentences,
    unreadable=RUL.unreadable,
)
N = SimpleNamespace(CODE=NEG.CODE, negated_text=partial(NEG.negated_text, page=True),
                    spans=partial(NEG.spans, page=True))  # fmt: skip
V = SimpleNamespace(
    DEFAULT_HOLD=CHK.DEFAULT_HOLD,
    RESIDUAL=ENT.RESIDUAL,
    Entry=ENT.Entry,
    Result=ENT.Result,
    VisitPages=ENT.VisitPages,
    apply_repair=CHK.apply_repair,
    check=CHK.check,
    coverage=RUL.coverage,
    fabrication=RUL.fabrication,
    held=CHK.held,
    same_date=REQ.same_date,
)
request_pages = REQ.request_pages
