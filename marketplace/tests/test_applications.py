"""
Tests for the application service layer.

Focus on the concurrency and transaction semantics the JD explicitly requires:
- Duplicate application prevention (IntegrityError absorption)
- Invalid status transition rejection
- Capacity enforcement
- API surface: correct HTTP status codes, partial-update semantics
"""
import pytest
from django.urls import reverse

from apps.marketplace.models import Application, Listing
from apps.marketplace.services import (
    AlreadyApplied,
    ApplicationError,
    InvalidTransition,
    ListingAtCapacity,
    apply_to_listing,
    advance_application,
    withdraw_application,
)


class TestApplyToListing:
    def test_apply_creates_application_with_match_score(self, db, expert_user, open_listing):
        app = apply_to_listing(expert_user.expert, open_listing.id)
        assert app.status == Application.STATUS_APPLIED
        assert app.match_score is not None
        assert app.match_score > 0

    def test_duplicate_application_raises_already_applied(self, db, expert_user, open_listing):
        apply_to_listing(expert_user.expert, open_listing.id)
        with pytest.raises(AlreadyApplied):
            apply_to_listing(expert_user.expert, open_listing.id)

    def test_closed_listing_raises_application_error(self, db, expert_user, client_user):
        closed = Listing.objects.create(
            client=client_user.client,
            title="Closed Listing",
            description="...",
            required_skills={},
            required_domain="engineering",
            pay_rate="100.00",
            pay_type=Listing.PAY_HOURLY,
            capacity=5,
            status=Listing.STATUS_CLOSED,
        )
        with pytest.raises(ApplicationError):
            apply_to_listing(expert_user.expert, closed.id)

    def test_listing_at_capacity_raises_error(self, db, expert_user, client_user):
        tiny_listing = Listing.objects.create(
            client=client_user.client,
            title="Tiny Listing",
            description="...",
            required_skills={},
            required_domain="engineering",
            pay_rate="100.00",
            pay_type=Listing.PAY_HOURLY,
            capacity=1,
            status=Listing.STATUS_OPEN,
        )
        # Fill the one capacity slot
        Application.objects.create(
            expert=expert_user.expert,
            listing=tiny_listing,
            status=Application.STATUS_ACCEPTED,
            match_score="0.5",
        )
        # Create a second expert to attempt to apply
        from apps.accounts.models import Expert, User
        user2 = User.objects.create_user(
            username="expert2@test.com",
            email="expert2@test.com",
            password="pass123",
            role=User.ROLE_EXPERT,
        )
        expert2 = Expert.objects.create(
            user=user2,
            domain="engineering",
            status=Expert.STATUS_ACTIVE,
            skill_vector={"python": 0.8},
        )
        with pytest.raises(ListingAtCapacity):
            apply_to_listing(expert2, tiny_listing.id)


class TestWithdrawApplication:
    def test_withdraw_applied_status(self, db, expert_user, open_listing):
        app = apply_to_listing(expert_user.expert, open_listing.id)
        result = withdraw_application(expert_user.expert, app.id)
        assert result.status == Application.STATUS_WITHDRAWN

    def test_cannot_withdraw_accepted_application(self, db, accepted_application, expert_user):
        with pytest.raises(InvalidTransition):
            withdraw_application(expert_user.expert, accepted_application.id)

    def test_expert_cannot_withdraw_others_application(self, db, open_listing, client_user):
        from apps.accounts.models import Expert, User
        other_user = User.objects.create_user(
            username="other@test.com",
            email="other@test.com",
            password="pass123",
            role=User.ROLE_EXPERT,
        )
        other_expert = Expert.objects.create(
            user=other_user,
            domain="engineering",
            status=Expert.STATUS_ACTIVE,
            skill_vector={"python": 0.7},
        )
        from apps.accounts.models import Expert as E
        requester_user = User.objects.create_user(
            username="requester@test.com",
            email="requester@test.com",
            password="pass123",
            role=User.ROLE_EXPERT,
        )
        requester_expert = Expert.objects.create(
            user=requester_user,
            domain="engineering",
            status=Expert.STATUS_ACTIVE,
            skill_vector={"python": 0.7},
        )
        app = apply_to_listing(other_expert, open_listing.id)

        with pytest.raises(ApplicationError):
            withdraw_application(requester_expert, app.id)


class TestStatusTransitions:
    def test_valid_transitions(self):
        for from_status, valid_nexts in Application.VALID_TRANSITIONS.items():
            app = Application(status=from_status)
            for valid_next in valid_nexts:
                assert app.can_transition_to(valid_next), (
                    f"Expected {from_status} → {valid_next} to be valid"
                )

    def test_terminal_statuses_have_no_transitions(self):
        terminal = [
            Application.STATUS_ACCEPTED,
            Application.STATUS_REJECTED,
            Application.STATUS_WITHDRAWN,
        ]
        for s in terminal:
            app = Application(status=s)
            assert app.VALID_TRANSITIONS[s] == [], f"{s} should be terminal"

    def test_cannot_skip_from_applied_to_accepted(self, db, expert_user, open_listing):
        from apps.marketplace.services import InvalidTransition, advance_application

        app = apply_to_listing(expert_user.expert, open_listing.id)
        with pytest.raises(InvalidTransition):
            advance_application(app.id, Application.STATUS_ACCEPTED)


class TestApplicationAPI:
    def test_expert_can_apply_via_api(self, expert_api_client, open_listing):
        url = f"/api/v1/marketplace/listings/{open_listing.id}/apply/"
        response = expert_api_client.post(url)
        assert response.status_code == 201
        assert response.data["status"] == "applied"
        assert response.data["match_score"] is not None

    def test_duplicate_application_returns_409(self, expert_api_client, open_listing):
        url = f"/api/v1/marketplace/listings/{open_listing.id}/apply/"
        expert_api_client.post(url)  # First application
        response = expert_api_client.post(url)  # Duplicate
        assert response.status_code == 409

    def test_unauthenticated_cannot_apply(self, api_client, open_listing):
        url = f"/api/v1/marketplace/listings/{open_listing.id}/apply/"
        response = api_client.post(url)
        assert response.status_code == 401

    def test_client_cannot_apply(self, ai_client, open_listing):
        url = f"/api/v1/marketplace/listings/{open_listing.id}/apply/"
        response = ai_client.post(url)
        # Client is not an active expert — should be forbidden
        assert response.status_code == 403

    def test_expert_can_view_own_applications(self, expert_api_client, expert_user, open_listing):
        apply_to_listing(expert_user.expert, open_listing.id)
        response = expert_api_client.get("/api/v1/marketplace/applications/")
        assert response.status_code == 200
        assert len(response.data["results"]) >= 1

    def test_expert_can_withdraw_via_api(self, expert_api_client, expert_user, open_listing):
        app = apply_to_listing(expert_user.expert, open_listing.id)
        url = f"/api/v1/marketplace/applications/{app.id}/withdraw/"
        response = expert_api_client.post(url)
        assert response.status_code == 200
        assert response.data["status"] == "withdrawn"

    def test_ops_can_advance_application(self, ops_client, expert_user, open_listing):
        app = apply_to_listing(expert_user.expert, open_listing.id)
        url = f"/api/v1/marketplace/ops/applications/{app.id}/"
        response = ops_client.patch(url, {"status": "screening"}, format="json")
        assert response.status_code == 200
        assert response.data["status"] == "screening"

    def test_listing_list_requires_auth(self, api_client):
        response = api_client.get("/api/v1/marketplace/listings/")
        assert response.status_code == 401

    def test_listing_list_returns_only_open(self, expert_api_client, open_listing, client_user):
        # Create a draft listing — should not appear
        Listing.objects.create(
            client=client_user.client,
            title="Draft Listing",
            description="...",
            required_skills={},
            required_domain="engineering",
            pay_rate="100.00",
            pay_type=Listing.PAY_HOURLY,
            capacity=5,
            status=Listing.STATUS_DRAFT,
        )
        response = expert_api_client.get("/api/v1/marketplace/listings/")
        assert response.status_code == 200
        statuses = [r["status"] for r in response.data["results"]]
        assert all(s == "open" for s in statuses)
