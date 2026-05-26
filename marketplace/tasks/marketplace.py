import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=3,
    retry_backoff=True,
    soft_time_limit=30,
    time_limit=60,
)
def notify_application_status_change(self, application_id: str, new_status: str):
    """
    Sends an email notification when an application status changes.
    Dispatched via transaction.on_commit — guaranteed the DB write has committed.
    """
    from apps.marketplace.models import Application

    try:
        app = Application.objects.select_related(
            "expert__user", "listing"
        ).get(id=application_id)
    except Application.DoesNotExist:
        logger.warning("Application %s not found for notification", application_id)
        return

    templates = {
        "screening": "application-screening",
        "interview_scheduled": "application-interview-scheduled",
        "accepted": "application-accepted",
        "rejected": "application-rejected",
        "withdrawn": "application-withdrawn",
        "no_show": "application-no-show",
    }

    template = templates.get(new_status)
    if not template:
        return

    _send_email(
        to=app.expert.user.email,
        template=template,
        context={
            "expert_name": app.expert.user.get_full_name(),
            "listing_title": app.listing.title,
            "application_id": str(app.id),
        },
    )


@shared_task(
    soft_time_limit=120,
    time_limit=180,
)
def refetch_no_shows():
    """
    Polls for experts who accepted an interview but haven't had their status
    updated within 60 minutes. Flags them for ops review.

    This is a safety net — real no-show detection would integrate with Calendly
    webhooks, but this catches anything that falls through.
    """
    from datetime import timedelta

    from django.utils.timezone import now

    from apps.marketplace.models import Application

    cutoff = now() - timedelta(minutes=60)
    candidates = Application.objects.filter(
        status=Application.STATUS_INTERVIEW_SCHEDULED,
        calendly_event_uri__gt="",
        updated_at__lt=cutoff,
    ).values_list("id", flat=True)

    for app_id in candidates:
        logger.warning("Potential no-show: application=%s", app_id)

    if candidates:
        logger.info("No-show check: %d candidates flagged for ops review", len(candidates))


def _send_email(to: str, template: str, context: dict) -> None:
    """
    Placeholder for Postmark integration.
    In production: use the Postmark API with idempotency key.
    """
    logger.info("Email queued: to=%s template=%s", to, template)
