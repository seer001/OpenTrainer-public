"""Residual training effects (AHP layer L2, Issurin 2010).

residual_remaining models how much of an ability persists `days` after its block
ends (exponential, e-folding at the ability's residual duration). realization_order
sequences abilities so the shortest-residual one trains LAST (nearest the race).
"""

from __future__ import annotations

import math

from opentrainer.analysis import constants as C


def residual_remaining(ability: str, days_since_block_end: float) -> float:
    """Fraction (0..1] of the adaptation still present `days` after the block ends."""
    tau = C.RESIDUAL_DAYS[ability]  # KeyError on unknown ability is intentional
    return math.exp(-max(0.0, days_since_block_end) / tau)


def realization_order(abilities: list[str]) -> list[str]:
    """Order abilities longest-residual-first → shortest-residual-last.

    The last-trained ability should be the one that fades fastest, so it is still
    'alive' on race day. Ties keep input order (stable sort).
    """
    return sorted(abilities, key=lambda a: C.RESIDUAL_DAYS[a], reverse=True)
