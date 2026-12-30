"""The one dash fix: a comma for a plain spaced em dash, and nothing copied is touched."""

from __future__ import annotations

import pytest

from shared.report_render import normalize_dashes


@pytest.mark.parametrize(
    ("text", "fixed"),
    [
        ("The brief is filed — both exhibits too.", "The brief is filed, both exhibits too."),
        ("The judge — again — denied it.", "The judge, again, denied it."),
        ("It's in — don't refile.", "It's in, don't refile."),
        (
            "The order — which the clerk entered — is attached.",
            "The order, which the clerk entered, is attached.",
        ),
        (
            "- the lien letter — still open\n- the bills — in hand",
            "- the lien letter, still open\n- the bills, in hand",
        ),
        (
            "The bills are in — all of them.\n\nSaved as Demand v1.2 — signed copy.pdf.",
            "The bills are in, all of them.\n\nSaved as Demand v1.2 — signed copy.pdf.",
        ),
        (
            'All set — both are filed.\n\nHe wrote "yes — file it" today.',
            'All set, both are filed.\n\nHe wrote "yes — file it" today.',
        ),
    ],
)
def test_a_dash_in_our_own_prose_becomes_a_comma(text: str, fixed: str) -> None:
    assert normalize_dashes(text) == fixed
    assert normalize_dashes(fixed) == fixed


@pytest.mark.parametrize(
    "text",
    [
        # quotations
        'She said "it was red — not green" twice.',
        'The note reads "no pain —\nnone at all — since May" in full.',
        'He is 6\'1" tall. She said "it stopped — then rolled" that day.',
        "Her words were 'never — not once' on the call.",
        "Her words were ‘never — not once’ on the call.",
        "The order says “denied — in full” today.",
        "He wrote &quot;agreed — in full&quot; today.",
        "He wrote &#34;agreed — in full&#34; today.",
        "<blockquote>\n\nit was agreed — in full\n\n</blockquote>",
        "> it was agreed — in full\nNoted.",
        'The letter reads "first part.\n\nit was agreed — in full\n\nlast part." Noted.',
        "Run `sort — reverse` once.",
        # links and files
        "See https://x.example/list — page two of it.",
        "See portal.example.com — it is there.",
        "Write to desk@example.com — they answer.",
        "Saved as exhibit list v2.1 — final copy.docx on the matter.",
        "Saved under letters/drafts — signed ones.",
        "the file&nbsp;name — as filed",
        # names, ranges, compounds
        "The Reyes — Ortiz matter is open.",
        "Reyes–Ortiz, pages 3–11 and 14—16.",
        "Open Tuesday — Thursday.",
        "Offers of $40,000 — $60,000 came in.",
        "Open 9 am — noon.",
        "Open 9 a.m. — noon.",
        "A well—known clerk—the older one.",
        "the filing –– or none – at all",
        "Exhibits a — c are in, and plan b — signed.",
        # one dash that cannot be fixed keeps its partner
        "The brief — by Reyes — is filed.",
        "— call the clerk",
        "the call ended —\nthen nothing",
    ],
)
def test_anything_else_is_left_exactly_as_written(text: str) -> None:
    """FALSIFIER: replace every dash, as the first version did."""
    assert normalize_dashes(text) == text
