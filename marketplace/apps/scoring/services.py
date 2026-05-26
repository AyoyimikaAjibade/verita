"""
Scoring service layer.

Key design decisions:
- Score updates use optimistic locking (version field), not pessimistic locks.
  Celery score workers are the main writers; there can be dozens running
  concurrently. Pessimistic locking would create a queue and slow throughput.
  Optimistic locking fails fast and retries only when there's actual contention.
- Leaderboard is recomputed in bulk via a single query, not per-expert.
  At 50k experts this is one fast aggregation query, not 50k individual updates.
"""
import logging
from decimal import Decimal
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Avg, Count, F, Window
from django.db.models.functions import Rank
from django.utils.timezone import now

from apps.accounts.models import Expert

from .models import ExpertScore, Leaderboard

logger = logging.getLogger(__name__)

SCORE_WEIGHTS = {
    "accuracy": Decimal(str(settings.SCORE_WEIGHTS["accuracy"])),
    "speed": Decimal(str(settings.SCORE_WEIGHTS["speed"])),
    "consistency": Decimal(str(settings.SCORE_WEIGHTS["consistency"])),
}

TIER_THRESHOLDS = settings.TIER_THRESHOLDS


class StaleScoreUpdate(Exception):
    pass


def upsert_expert_score(
    expert_id: UUID,
    listing_id: UUID,
    *,
    accuracy: float,
    speed: float,
    consistency: float,
    tasks_completed: int,
    tasks_reviewed: int,
) -> ExpertScore:
    """
    Creates or updates an ExpertScore using optimistic locking.

    On StaleScoreUpdate, the caller (Celery task) retries.
    """
    composite = _compute_composite(accuracy, speed, consistency)

    score, created = ExpertScore.objects.get_or_create(
        expert_id=expert_id,
        listing_id=listing_id,
        defaults={
            "accuracy_score": Decimal(str(accuracy)),
            "speed_score": Decimal(str(speed)),
            "consistency_score": Decimal(str(consistency)),
            "composite_score": composite,
            "tasks_completed": tasks_completed,
            "tasks_reviewed": tasks_reviewed,
        },
    )

    if created:
        logger.info("Score created: expert=%s listing=%s composite=%s", expert_id, listing_id, composite)
        return score

    # Existing record — use optimistic locking
    current_version = score.version
    updated_rows = ExpertScore.objects.filter(
        expert_id=expert_id,
        listing_id=listing_id,
        version=current_version,
    ).update(
        accuracy_score=Decimal(str(accuracy)),
        speed_score=Decimal(str(speed)),
        consistency_score=Decimal(str(consistency)),
        composite_score=composite,
        tasks_completed=tasks_completed,
        tasks_reviewed=tasks_reviewed,
        version=current_version + 1,
        updated_at=now(),
    )

    if updated_rows == 0:
        raise StaleScoreUpdate(
            f"Score for expert={expert_id} listing={listing_id} was updated concurrently."
        )

    logger.info("Score updated: expert=%s listing=%s composite=%s", expert_id, listing_id, composite)
    return ExpertScore.objects.get(expert_id=expert_id, listing_id=listing_id)


def recompute_leaderboard() -> int:
    """
    Recomputes the full leaderboard snapshot.
    Called by Celery Beat every 15 minutes.

    Strategy:
    1. Aggregate average composite score per (expert, domain) in one query.
    2. Rank using PostgreSQL RANK() window function.
    3. Bulk upsert into the Leaderboard table.
    4. Delete entries for experts who no longer have scores.

    Returns the number of entries written.
    """
    from django.db.models import Subquery, OuterRef

    # Step 1: Average composite score per expert across all their projects
    scores = (
        ExpertScore.objects.filter(composite_score__isnull=False)
        .values("expert_id", "expert__domain")
        .annotate(
            avg_composite=Avg("composite_score"),
            total_tasks=Count("tasks_completed"),
        )
        .filter(avg_composite__isnull=False)
    )

    if not scores:
        return 0

    # Step 2: Compute ranks in Python (simpler than nested window functions across
    # domains; at 50k experts this is still fast as it's in memory after one query)
    by_domain: dict[str, list] = {}
    all_scores = list(scores)

    for row in all_scores:
        domain = row["expert__domain"]
        if domain not in by_domain:
            by_domain[domain] = []
        by_domain[domain].append(row)

    # Sort each domain by avg_composite descending
    for domain in by_domain:
        by_domain[domain].sort(key=lambda r: r["avg_composite"], reverse=True)

    # Sort globally
    all_scores.sort(key=lambda r: r["avg_composite"], reverse=True)
    global_rank_map = {row["expert_id"]: idx + 1 for idx, row in enumerate(all_scores)}

    # Step 3: Bulk upsert
    total_in_domain = {domain: len(entries) for domain, entries in by_domain.items()}
    entries_to_write = []

    for domain, entries in by_domain.items():
        domain_total = total_in_domain[domain]
        for domain_rank, row in enumerate(entries, start=1):
            expert_id = row["expert_id"]
            avg_score = Decimal(str(row["avg_composite"]))
            percentile = Decimal(str(round((1 - (domain_rank - 1) / domain_total) * 100, 2)))

            entries_to_write.append(
                Leaderboard(
                    expert_id=expert_id,
                    domain=domain,
                    global_rank=global_rank_map[expert_id],
                    domain_rank=domain_rank,
                    composite_score=avg_score,
                    percentile=percentile,
                )
            )

    with transaction.atomic():
        # Wipe and rewrite: simpler than upsert for a full recompute.
        # Total rewrite at 50k experts is still fast (single DELETE + bulk INSERT).
        Leaderboard.objects.all().delete()
        Leaderboard.objects.bulk_create(entries_to_write, batch_size=1000)

    logger.info("Leaderboard recomputed: %d entries across %d domains", len(entries_to_write), len(by_domain))
    return len(entries_to_write)


def evaluate_tier_promotions() -> dict:
    """
    Promotes/demotes experts based on their 30-day average composite score.
    Called by Celery Beat daily.
    Returns a summary: {"promoted": N, "demoted": N, "unchanged": N}
    """
    from datetime import timedelta

    from apps.accounts.models import Expert

    cutoff = now() - timedelta(days=30)
    promoted = demoted = 0

    active_experts = Expert.objects.filter(status=Expert.STATUS_ACTIVE).iterator(chunk_size=500)

    for expert in active_experts:
        avg = (
            ExpertScore.objects.filter(expert_id=expert.id, updated_at__gte=cutoff)
            .aggregate(avg=Avg("composite_score"))["avg"]
        )

        if avg is None:
            continue

        new_tier = _score_to_tier(float(avg))

        if new_tier != expert.tier:
            old_tier = expert.tier
            Expert.objects.filter(id=expert.id).update(tier=new_tier)

            if _tier_rank(new_tier) > _tier_rank(old_tier):
                promoted += 1
            else:
                demoted += 1

            logger.info("Expert %s tier: %s → %s (avg=%.4f)", expert.id, old_tier, new_tier, avg)

    return {"promoted": promoted, "demoted": demoted}


def get_expert_leaderboard_position(expert_id: UUID) -> dict:
    try:
        entry = Leaderboard.objects.get(expert_id=expert_id)
        return {
            "global_rank": entry.global_rank,
            "domain_rank": entry.domain_rank,
            "domain": entry.domain,
            "composite_score": entry.composite_score,
            "percentile": entry.percentile,
            "created_at": entry.created_at,
        }
    except Leaderboard.DoesNotExist:
        pass  # Expert not on the leaderboard yet


def _compute_composite(accuracy: float, speed: float, consistency: float) -> Decimal:
    return (
        Decimal(str(accuracy)) * SCORE_WEIGHTS["accuracy"]
        + Decimal(str(speed)) * SCORE_WEIGHTS["speed"]
        + Decimal(str(consistency)) * SCORE_WEIGHTS["consistency"]
    ).quantize(Decimal("0.0001"))


def _score_to_tier(score: float) -> str:
    if score >= TIER_THRESHOLDS["elite"]:
        return Expert.TIER_ELITE
    elif score >= TIER_THRESHOLDS["verified"]:
        return Expert.TIER_VERIFIED
    return Expert.TIER_STANDARD


def _tier_rank(tier: str) -> int:
    return {Expert.TIER_STANDARD: 0, Expert.TIER_VERIFIED: 1, Expert.TIER_ELITE: 2}.get(tier, 0)
