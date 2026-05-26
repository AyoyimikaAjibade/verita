import logging
from typing import Optional

from django.contrib.auth.hashers import make_password
from django.db import transaction

from .models import Client, Expert, User

logger = logging.getLogger(__name__)


def register_expert(
    *,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    domain: str,
    bio: str = "",
    years_experience: int = 0,
    linkedin_url: str = "",
    referral_code: Optional[str] = None,
) -> Expert:
    """
    Creates a User + Expert in a single atomic transaction.
    Expert starts in 'pending' status — ops team reviews before activation.
    """
    with transaction.atomic():
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            role=User.ROLE_EXPERT,
        )

        referred_by = None
        if referral_code:
            try:
                referred_by = Expert.objects.get(referral_code=referral_code)
            except Expert.DoesNotExist:
                logger.warning("Invalid referral code used during registration: %s", referral_code)

        expert = Expert.objects.create(
            user=user,
            domain=domain,
            bio=bio,
            years_experience=years_experience,
            linkedin_url=linkedin_url,
            referred_by=referred_by,
            status=Expert.STATUS_PENDING,
        )

    logger.info("Expert registered: %s (domain=%s)", expert.id, domain)
    return expert


def activate_expert(expert_id: str) -> Expert:
    """Ops-only action: moves expert from pending → active."""
    with transaction.atomic():
        expert = Expert.objects.select_for_update().get(
            id=expert_id, status=Expert.STATUS_PENDING
        )
        expert.status = Expert.STATUS_ACTIVE
        expert.save(update_fields=["status", "updated_at"])

    logger.info("Expert activated: %s", expert_id)
    return expert


def register_client(
    *,
    email: str,
    password: str,
    company_name: str,
    website: str = "",
    contract_tier: str = Client.CONTRACT_STARTER,
) -> Client:
    with transaction.atomic():
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            role=User.ROLE_CLIENT,
        )
        client = Client.objects.create(
            user=user,
            name=company_name,
            website=website,
            contract_tier=contract_tier,
        )

    logger.info("Client registered: %s (%s)", client.id, company_name)
    return client


def update_expert_skill_vector(expert_id: str, skill_vector: dict) -> Expert:
    """
    Called by the Celery resume-parse task after Anthropic API returns results.
    Uses update() to avoid a full model save (safer under concurrent updates).
    """
    from django.utils.timezone import now

    updated = Expert.objects.filter(id=expert_id).update(
        skill_vector=skill_vector,
        updated_at=now(),
    )
    if not updated:
        raise Expert.DoesNotExist(f"Expert {expert_id} not found")

    logger.info("Skill vector updated for expert: %s (%d skills)", expert_id, len(skill_vector))
    return Expert.objects.get(id=expert_id)
