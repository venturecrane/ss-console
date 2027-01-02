"""One served special interrogatory set, page by page, as the served tests share it. Every name, number and date invented."""

from __future__ import annotations

CLIENT = "Gamma Example"
DEF = "DELTA EXAMPLE CORPORATION"
CAPTION = (
    "ALPHA EXAMPLE (SBN 000001)\nAttorneys for Defendant DELTA EXAMPLE CORPORATION\n"
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nGAMMA EXAMPLE, Plaintiff,\nv.\n"
    "DELTA EXAMPLE CORPORATION, Defendant.\nCase No. 30-0001\n"
)


def head(title: str, asking: str = "REQUESTING", set_word: str = "ONE") -> str:
    return (
        CAPTION + f"DEFENDANT DELTA EXAMPLE CORPORATION'S {title}, SET {set_word}\n"
        f"{asking} PARTY: Defendant {DEF}\nRESPONDING PARTY: Plaintiff GAMMA EXAMPLE\nSET NO.: {set_word}\n"
    )


def bare(heading: str, n: int) -> str:
    defs = "DEFINITIONS\n1. YOU means the responding party.\n2. INCIDENT means the collision.\n"
    items = "\n".join(f"{i}. State example fact {i}.\nRESPONSE:\n" for i in range(1, n + 1))
    return f"{defs}{heading}\n{items}"


END = "Dated: October 1, 2026\nBETA EXAMPLE\nPROOF OF SERVICE\nServed by mail on October 1, 2026.\n"


def srog(n: int = 22, asking: str = "REQUESTING") -> list[str]:
    return [head("SPECIAL INTERROGATORIES", asking), bare("SPECIAL INTERROGATORIES", n), END]
