import uuid

from django.db import models

from apps.accounts.models import Client, Expert


class Listing(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_OPEN = "open"
    STATUS_PAUSED = "paused"
    STATUS_CLOSED = "closed"
    STATUS_ARCHIVED = "archived"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_OPEN, "Open"),
        (STATUS_PAUSED, "Paused"),
        (STATUS_CLOSED, "Closed"),
        (STATUS_ARCHIVED, "Archived"),
    ]

    PAY_HOURLY = "hourly"
    PAY_PER_TASK = "per_task"
    PAY_FIXED = "fixed"
    PAY_CHOICES = [
        (PAY_HOURLY, "Hourly"),
        (PAY_PER_TASK, "Per Task"),
        (PAY_FIXED, "Fixed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="listings")
    title = models.CharField(max_length=255)
    description = models.TextField()

    # Minimum skill thresholds for matching: {"python": 0.7, "machine_learning": 0.6}
    required_skills = models.JSONField(default=dict)
    required_domain = models.CharField(max_length=50)
    required_tier = models.CharField(max_length=20, default=Expert.TIER_STANDARD)

    pay_rate = models.DecimalField(max_digits=10, decimal_places=2)
    pay_type = models.CharField(max_length=20, choices=PAY_CHOICES, default=PAY_HOURLY)
    capacity = models.PositiveIntegerField(default=10)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    closes_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "marketplace_listing"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["required_domain", "required_tier"],
                condition=models.Q(status="open"),
                name="idx_listing_open_domain_tier",
            ),
            models.Index(fields=["status", "created_at"], name="idx_listing_status_created"),
            models.Index(fields=["client", "status"], name="idx_listing_client_status"),
        ]

    def __str__(self):
        return f"{self.title} ({self.status})"

    @property
    def accepted_count(self):
        return self.applications.filter(status=Application.STATUS_ACCEPTED).count()

    @property
    def is_at_capacity(self):
        return self.accepted_count >= self.capacity


class Application(models.Model):
    STATUS_APPLIED = "applied"
    STATUS_SCREENING = "screening"
    STATUS_INTERVIEW_SCHEDULED = "interview_scheduled"
    STATUS_ACCEPTED = "accepted"
    STATUS_REJECTED = "rejected"
    STATUS_WITHDRAWN = "withdrawn"
    STATUS_NO_SHOW = "no_show"
    STATUS_CHOICES = [
        (STATUS_APPLIED, "Applied"),
        (STATUS_SCREENING, "Screening"),
        (STATUS_INTERVIEW_SCHEDULED, "Interview Scheduled"),
        (STATUS_ACCEPTED, "Accepted"),
        (STATUS_REJECTED, "Rejected"),
        (STATUS_WITHDRAWN, "Withdrawn"),
        (STATUS_NO_SHOW, "No Show"),
    ]

    # Valid forward transitions. Any transition not in this map is rejected.
    VALID_TRANSITIONS = {
        STATUS_APPLIED: [STATUS_SCREENING, STATUS_REJECTED, STATUS_WITHDRAWN],
        STATUS_SCREENING: [STATUS_INTERVIEW_SCHEDULED, STATUS_REJECTED],
        STATUS_INTERVIEW_SCHEDULED: [STATUS_ACCEPTED, STATUS_REJECTED, STATUS_NO_SHOW],
        STATUS_ACCEPTED: [],  # Terminal — only ops can revert
        STATUS_REJECTED: [],  # Terminal
        STATUS_WITHDRAWN: [],  # Terminal
        STATUS_NO_SHOW: [STATUS_SCREENING],  # Ops can give second chance
    }

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    expert = models.ForeignKey(Expert, on_delete=models.CASCADE, related_name="applications")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="applications")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_APPLIED)

    # Computed by the matching engine at application time
    match_score = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)

    calendly_event_uri = models.TextField(blank=True)
    rejection_reason = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "marketplace_application"
        # Database-level uniqueness: one application per expert per listing.
        # This constraint catches race conditions that Python-level checks miss.
        constraints = [
            models.UniqueConstraint(
                fields=["expert", "listing"],
                name="uq_application_expert_listing",
            )
        ]
        indexes = [
            models.Index(fields=["listing", "status"], name="idx_application_listing_status"),
            models.Index(fields=["expert", "status"], name="idx_application_expert_status"),
            models.Index(fields=["status", "created_at"], name="idx_application_status_time"),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.expert} → {self.listing.title} ({self.status})"

    def can_transition_to(self, new_status: str) -> bool:
        return new_status in self.VALID_TRANSITIONS.get(self.status, [])
