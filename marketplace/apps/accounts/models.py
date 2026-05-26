import secrets
import string
import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLE_EXPERT = "expert"
    ROLE_CLIENT = "client"
    ROLE_OPS = "ops"
    ROLE_CHOICES = [
        (ROLE_EXPERT, "Expert"),
        (ROLE_CLIENT, "Client"),
        (ROLE_OPS, "Ops"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_EXPERT)

    class Meta:
        db_table = "auth_user"

    @property
    def is_expert(self):
        return self.role == self.ROLE_EXPERT

    @property
    def is_client(self):
        return self.role == self.ROLE_CLIENT

    @property
    def is_ops(self):
        return self.role == self.ROLE_OPS


def _generate_referral_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(10))


class Expert(models.Model):
    STATUS_PENDING = "pending"
    STATUS_ACTIVE = "active"
    STATUS_SUSPENDED = "suspended"
    STATUS_CHURNED = "churned"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending Review"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_SUSPENDED, "Suspended"),
        (STATUS_CHURNED, "Churned"),
    ]

    DOMAIN_ENGINEERING = "engineering"
    DOMAIN_FINANCE = "finance"
    DOMAIN_CREATIVE = "creative"
    DOMAIN_LEGAL = "legal"
    DOMAIN_SCIENCE = "science"
    DOMAIN_MEDICAL = "medical"
    DOMAIN_CHOICES = [
        (DOMAIN_ENGINEERING, "Engineering"),
        (DOMAIN_FINANCE, "Finance"),
        (DOMAIN_CREATIVE, "Creative"),
        (DOMAIN_LEGAL, "Legal"),
        (DOMAIN_SCIENCE, "Science"),
        (DOMAIN_MEDICAL, "Medical"),
    ]

    TIER_STANDARD = "standard"
    TIER_VERIFIED = "verified"
    TIER_ELITE = "elite"
    TIER_CHOICES = [
        (TIER_STANDARD, "Standard"),
        (TIER_VERIFIED, "Verified"),
        (TIER_ELITE, "Elite"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="expert")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    domain = models.CharField(max_length=50, choices=DOMAIN_CHOICES)

    # Populated by Anthropic resume parser via Celery task
    # {"python": 0.9, "machine_learning": 0.85, "sql": 0.7, ...}
    skill_vector = models.JSONField(default=dict)

    tier = models.CharField(max_length=20, choices=TIER_CHOICES, default=TIER_STANDARD)
    bio = models.TextField(blank=True)
    years_experience = models.PositiveSmallIntegerField(default=0)
    linkedin_url = models.URLField(blank=True)
    referral_code = models.CharField(max_length=16, unique=True, default=_generate_referral_code)
    referred_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="referrals_made",
    )
    resume_s3_key = models.TextField(blank=True)
    total_earnings = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tasks_completed = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accounts_expert"
        indexes = [
            # Partial index — only active experts are ever matched to listings.
            # Keeps the index small and fast as the platform scales to 50k experts.
            models.Index(
                fields=["domain", "tier"],
                condition=models.Q(status="active"),
                name="idx_expert_domain_tier_active",
            ),
            models.Index(fields=["referral_code"], name="idx_expert_referral_code"),
            models.Index(fields=["created_at"], name="idx_expert_created_at"),
        ]

    def __str__(self):
        return f"{self.user.get_full_name()} ({self.domain}/{self.tier})"


class Client(models.Model):
    CONTRACT_STARTER = "starter"
    CONTRACT_GROWTH = "growth"
    CONTRACT_ENTERPRISE = "enterprise"
    CONTRACT_CHOICES = [
        (CONTRACT_STARTER, "Starter"),
        (CONTRACT_GROWTH, "Growth"),
        (CONTRACT_ENTERPRISE, "Enterprise"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="client")
    name = models.CharField(max_length=255)
    contract_tier = models.CharField(
        max_length=20, choices=CONTRACT_CHOICES, default=CONTRACT_STARTER
    )
    website = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_client"

    def __str__(self):
        return self.name
