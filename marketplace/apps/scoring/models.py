import uuid

from django.db import models

from apps.accounts.models import Expert
from apps.marketplace.models import Listing


class ExpertScore(models.Model):
    """
    Composite quality score for one expert on one project.
    Updated by Celery tasks as the AI lab reports task completion data.

    version field enables optimistic locking: a worker reads the record,
    computes new scores, then updates WHERE version = <what-it-read>.
    If another worker updated first, the UPDATE affects 0 rows → retry.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    expert = models.ForeignKey(Expert, on_delete=models.CASCADE, related_name="scores")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="scores")

    accuracy_score = models.DecimalField(max_digits=5, decimal_places=4, null=True)
    speed_score = models.DecimalField(max_digits=5, decimal_places=4, null=True)
    consistency_score = models.DecimalField(max_digits=5, decimal_places=4, null=True)
    composite_score = models.DecimalField(max_digits=5, decimal_places=4, null=True)

    tasks_completed = models.PositiveIntegerField(default=0)
    tasks_reviewed = models.PositiveIntegerField(default=0)

    # Optimistic lock version — incremented on every update
    version = models.PositiveIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "scoring_expertscore"
        constraints = [
            models.UniqueConstraint(
                fields=["expert", "listing"],
                name="uq_score_expert_listing",
            )
        ]
        indexes = [
            models.Index(fields=["expert", "composite_score"], name="idx_score_expert_composite"),
            models.Index(fields=["listing", "composite_score"], name="idx_score_listing_composite"),
        ]

    def __str__(self):
        return f"{self.expert} on {self.listing.title}: {self.composite_score}"


class Leaderboard(models.Model):
    """
    Materialized leaderboard snapshot, recomputed every 15 minutes by Celery.

    This is NOT a live view — it's a denormalized snapshot. Reads are O(1)
    (indexed by domain + rank). The staleness (≤15 min) is acceptable:
    no user expects real-time rank updates.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    expert = models.ForeignKey(Expert, on_delete=models.CASCADE, related_name="leaderboard_entries")
    domain = models.CharField(max_length=50)
    global_rank = models.PositiveIntegerField()
    domain_rank = models.PositiveIntegerField()
    composite_score = models.DecimalField(max_digits=5, decimal_places=4)
    percentile = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "scoring_leaderboard"
        constraints = [
            models.UniqueConstraint(
                fields=["expert", "domain"],
                name="uq_leaderboard_expert_domain",
            )
        ]
        indexes = [
            models.Index(fields=["domain", "domain_rank"], name="idx_leaderboard_domain_rank"),
            models.Index(fields=["global_rank"], name="idx_leaderboard_global_rank"),
        ]

    def __str__(self):
        return f"{self.expert} — rank #{self.domain_rank} in {self.domain}"
