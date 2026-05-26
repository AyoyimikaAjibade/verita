"""
Service layer for the marketplace domain.

Rules enforced here:
- All status transitions go through can_transition_to() before any DB write.
- All writes that may race use select_for_update(nowait=True).
- External side effects (Celery tasks) are dispatched via transaction.on_commit
  so they only fire after the DB write commits — never inside the transaction.
"""
import logging
from uuid import UUID

from django.db import IntegrityError, OperationalError, transaction

from apps.accounts.models import Expert

from .matching import compute_match_score
from .models import Application, Listing

logger = logging.getLogger(__name__)


class ApplicationError(Exception):
    pass


class AlreadyApplied(ApplicationError):
    pass


class InvalidTransition(ApplicationError):
    pass


class ListingAtCapacity(ApplicationError):
    pass


class ConcurrentModification(ApplicationError):
    pass


def apply_to_listing(expert: Expert, listing_id: UUID) -> Application:
    """
    Expert applies to a listing. Computes match score atomically.
    Raises AlreadyApplied if a duplicate application is detected.
    """
    try:
        listing = Listing.objects.get(id=listing_id, status=Listing.STATUS_OPEN)
    except Listing.DoesNotExist:
        raise ApplicationError("Listing not found or not open.")

    if listing.is_at_capacity:
        raise ListingAtCapacity("This listing has reached its expert capacity.")

    score = compute_match_score(expert, listing.required_skills)

    try:
        with transaction.atomic():
            application = Application.objects.create(
                expert=expert,
                listing=listing,
                status=Application.STATUS_APPLIED,
                match_score=score,
            )
    except IntegrityError:
        # Unique constraint on (expert, listing) — duplicate application.
        raise AlreadyApplied(f"Expert {expert.id} already applied to listing {listing_id}.")

    logger.info(
        "Application created: expert=%s listing=%s score=%s",
        expert.id, listing_id, score,
    )
    return application


def advance_application(
    application_id: UUID,
    new_status: str,
    *,
    rejection_reason: str = "",
    calendly_event_uri: str = "",
    performed_by_ops: bool = False,
) -> Application:
    """
    Transitions an application to a new status.

    Uses SELECT FOR UPDATE NOWAIT to prevent two concurrent workers from
    advancing the same application simultaneously. The caller (Celery task or
    view) should catch ConcurrentModification and retry.
    """
    with transaction.atomic():
        try:
            app = Application.objects.select_for_update(nowait=True).get(
                id=application_id
            )
        except Application.DoesNotExist:
            raise ApplicationError(f"Application {application_id} not found.")
        except OperationalError:
            raise ConcurrentModification(f"Application {application_id} is locked.")

        if not performed_by_ops and not app.can_transition_to(new_status):
            raise InvalidTransition(
                f"Cannot move application from '{app.status}' to '{new_status}'."
            )

        app.status = new_status
        if rejection_reason:
            app.rejection_reason = rejection_reason
        if calendly_event_uri:
            app.calendly_event_uri = calendly_event_uri
        app.save(update_fields=["status", "rejection_reason", "calendly_event_uri", "updated_at"])

        # Schedule notifications AFTER commit — never inside the transaction.
        # If the transaction rolls back, the task would fire against a
        # non-existent state change.
        transaction.on_commit(
            lambda: _dispatch_status_notification(str(application_id), new_status)
        )

    logger.info("Application %s → %s", application_id, new_status)
    return app


def withdraw_application(expert: Expert, application_id: UUID) -> Application:
    """Expert withdraws their own application."""
    with transaction.atomic():
        try:
            app = Application.objects.select_for_update(nowait=True).get(
                id=application_id, expert=expert
            )
        except Application.DoesNotExist:
            raise ApplicationError("Application not found.")
        except OperationalError:
            raise ConcurrentModification("Application is being updated. Try again.")

        if not app.can_transition_to(Application.STATUS_WITHDRAWN):
            raise InvalidTransition(
                f"Cannot withdraw an application in '{app.status}' status."
            )

        app.status = Application.STATUS_WITHDRAWN
        app.save(update_fields=["status", "updated_at"])

    return app


def get_recommendations_for_expert(expert: Expert) -> list[dict]:
    """
    Returns ranked listing recommendations for an expert.
    Result is a list of dicts with listing + match_score, sorted descending.
    """
    from .matching import get_candidate_listings

    listings = get_candidate_listings(expert)
    ranked = []
    for listing in listings:
        score = compute_match_score(expert, listing.required_skills)
        ranked.append({"listing": listing, "match_score": score})

    return sorted(ranked, key=lambda x: x["match_score"], reverse=True)[:20]


def bulk_import_applications(expert_listing_pairs: list[tuple]) -> tuple[int, list]:
    """
    Bulk import without aborting on duplicates.
    Uses savepoints so IntegrityErrors on individual rows don't poison
    the outer transaction.
    """
    created = 0
    skipped = []

    with transaction.atomic():
        for expert, listing in expert_listing_pairs:
            score = compute_match_score(expert, listing.required_skills)
            sid = transaction.savepoint()
            try:
                Application.objects.create(
                    expert=expert,
                    listing=listing,
                    match_score=score,
                )
                transaction.savepoint_commit(sid)
                created += 1
            except IntegrityError:
                transaction.savepoint_rollback(sid)
                skipped.append((expert.id, listing.id))

    return created, skipped


def _dispatch_status_notification(application_id: str, new_status: str) -> None:
    """Fires a Celery notification task. Called via on_commit — never in-transaction."""
    try:
        from tasks.marketplace import notify_application_status_change
        notify_application_status_change.delay(application_id, new_status)
    except Exception:
        logger.exception("Failed to dispatch notification for application %s", application_id)
