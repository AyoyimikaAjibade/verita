import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=5,
    default_retry_delay=30,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    soft_time_limit=60,
    time_limit=120,
)
def process_score_submission(
    self,
    expert_id,
    listing_id,
    accuracy,
    speed,
    consistency,
    tasks_completed,
    tasks_reviewed,
):
    """
    Processes a score submission from an AI lab client.
    Uses optimistic locking — retries on StaleScoreUpdate.
    """
    from apps.scoring.services import StaleScoreUpdate, upsert_expert_score

    try:
        upsert_expert_score(
            expert_id=expert_id,
            listing_id=listing_id,
            accuracy=accuracy,
            speed=speed,
            consistency=consistency,
            tasks_completed=tasks_completed,
            tasks_reviewed=tasks_reviewed,
        )
    except StaleScoreUpdate as exc:
        logger.warning("Stale score update for expert=%s, retrying: %s", expert_id, exc)
        raise self.retry(exc=exc, countdown=5)

    logger.info("Score processed: expert=%s listing=%s", expert_id, listing_id)


@shared_task(
    soft_time_limit=300,
    time_limit=600,
)
def recompute_leaderboard_snapshot():
    """Recomputes the full leaderboard. Called by Celery Beat every 15 minutes."""
    from apps.scoring.services import recompute_leaderboard

    count = recompute_leaderboard()
    logger.info("Leaderboard snapshot recomputed: %d entries", count)
    return count


@shared_task(
    soft_time_limit=600,
    time_limit=900,
)
def run_tier_promotions():
    """Evaluates tier promotions/demotions. Called by Celery Beat daily."""
    from apps.scoring.services import evaluate_tier_promotions

    result = evaluate_tier_promotions()
    logger.info("Tier promotions run: %s", result)
    return result
