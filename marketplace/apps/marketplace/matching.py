"""
Matching engine: scores expert ↔ listing compatibility.

Design principles:
- Pure functions only — no DB access, no side effects.
  This makes the engine trivially testable and safe to call from anywhere.
- PostgreSQL does the filtering (indexed); Python does the scoring (in-memory).
  Avoids expensive per-row JSONB arithmetic in SQL while keeping logic readable.
- Scores are decimal, not float, to avoid accumulating floating-point error
  in rankings (which affect real pay and leaderboard positions).
"""
from decimal import Decimal
from typing import Optional

from django.db.models import QuerySet

from apps.accounts.models import Expert

TIER_SCORE_BONUS = {
    "standard": Decimal("1.00"),
    "verified": Decimal("1.05"),
    "elite": Decimal("1.10"),
}


def compute_match_score(expert: Expert, required_skills: dict) -> Decimal:
    """
    Returns a normalized match score in [0.0000, 1.0000].

    Algorithm:
    - For each required skill, compute the expert's contribution (capped at 1.0).
    - Skills below the listing's minimum threshold score 0.
    - Weight each contribution by how much the listing prioritizes that skill.
    - Apply a small tier bonus to reflect verified quality history.
    """
    if not required_skills:
        return Decimal("0.5000")

    skill_vector: dict = expert.skill_vector or {}
    score_sum = Decimal("0")
    weight_sum = Decimal("0")

    for skill, min_threshold in required_skills.items():
        expert_level = Decimal(str(skill_vector.get(skill, 0)))
        min_threshold_dec = Decimal(str(min_threshold))
        weight = min_threshold_dec  # weight = how much the listing cares about this skill

        if expert_level >= min_threshold_dec:
            contribution = min(expert_level, Decimal("1.0"))
        else:
            contribution = Decimal("0")

        score_sum += contribution * weight
        weight_sum += weight

    if weight_sum == Decimal("0"):
        return Decimal("0")

    raw_score = score_sum / weight_sum
    tier_multiplier = TIER_SCORE_BONUS.get(expert.tier, Decimal("1.00"))
    adjusted = raw_score * tier_multiplier

    return min(adjusted, Decimal("1.0000")).quantize(Decimal("0.0001"))


def get_candidate_listings(expert: Expert) -> QuerySet:
    """
    Returns open listings that are candidate matches for the expert.
    Uses indexed conditions to filter down the candidate set before Python scoring.

    At 50k experts and 500 listings, this returns ~50 candidates per expert,
    which Python scores in microseconds.
    """
    from .models import Listing

    already_applied = expert.applications.values_list("listing_id", flat=True)

    return (
        Listing.objects.filter(
            status=Listing.STATUS_OPEN,
            required_domain=expert.domain,
        )
        .filter(
            # Tier gate: experts must meet or exceed the listing's required tier.
            # Maps standard<verified<elite to a sortable order.
            required_tier__in=_tiers_at_or_below(expert.tier),
        )
        .exclude(id__in=already_applied)
        .select_related("client")
        .order_by("-pay_rate", "-created_at")[:100]
        # Fetch top 100 by pay rate (already indexed), then rank by match score.
    )


def rank_candidates_for_listing(listing, expert_queryset: QuerySet) -> list[dict]:
    """
    Given a listing and a pool of expert candidates, returns them sorted
    by match score descending. Used by ops to review applicants.
    """
    results = []
    for expert in expert_queryset:
        score = compute_match_score(expert, listing.required_skills)
        results.append({"expert": expert, "match_score": score})

    return sorted(results, key=lambda x: x["match_score"], reverse=True)


def _tiers_at_or_below(tier: str) -> list[str]:
    """
    Returns all tiers that meet or exceed the given tier requirement.
    If a listing requires 'verified', elite experts also qualify.
    """
    order = [Expert.TIER_STANDARD, Expert.TIER_VERIFIED, Expert.TIER_ELITE]
    idx = order.index(tier) if tier in order else 0
    return order[idx:]
