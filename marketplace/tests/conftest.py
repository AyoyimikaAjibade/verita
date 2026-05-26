"""
Shared pytest fixtures.

Factories use a realistic but minimal data model. Expert skill vectors are
hand-crafted to make matching tests deterministic and readable.
"""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Client, Expert, User
from apps.marketplace.models import Application, Listing
from apps.scoring.models import ExpertScore


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def ops_user(db):
    user = User.objects.create_user(
        username="ops@test.com",
        email="ops@test.com",
        password="testpass123",
        role=User.ROLE_OPS,
        is_staff=True,
    )
    return user


@pytest.fixture
def ops_client(api_client, ops_user):
    api_client.force_authenticate(user=ops_user)
    return api_client


@pytest.fixture
def client_user(db):
    user = User.objects.create_user(
        username="lab@test.com",
        email="lab@test.com",
        password="testpass123",
        role=User.ROLE_CLIENT,
    )
    Client.objects.create(user=user, name="Test Lab", contract_tier=Client.CONTRACT_ENTERPRISE)
    return user


@pytest.fixture
def ai_client(api_client, client_user):
    api_client.force_authenticate(user=client_user)
    return api_client


@pytest.fixture
def expert_user(db):
    user = User.objects.create_user(
        username="expert@test.com",
        email="expert@test.com",
        password="testpass123",
        role=User.ROLE_EXPERT,
    )
    Expert.objects.create(
        user=user,
        domain=Expert.DOMAIN_ENGINEERING,
        status=Expert.STATUS_ACTIVE,
        tier=Expert.TIER_STANDARD,
        skill_vector={"python": 0.9, "machine_learning": 0.8, "sql": 0.7},
    )
    return user


@pytest.fixture
def expert_api_client(api_client, expert_user):
    api_client.force_authenticate(user=expert_user)
    return api_client


@pytest.fixture
def verified_expert_user(db):
    user = User.objects.create_user(
        username="expert_verified@test.com",
        email="expert_verified@test.com",
        password="testpass123",
        role=User.ROLE_EXPERT,
    )
    Expert.objects.create(
        user=user,
        domain=Expert.DOMAIN_ENGINEERING,
        status=Expert.STATUS_ACTIVE,
        tier=Expert.TIER_VERIFIED,
        skill_vector={"python": 0.95, "machine_learning": 0.92, "system_design": 0.88},
    )
    return user


@pytest.fixture
def open_listing(db, client_user):
    return Listing.objects.create(
        client=client_user.client,
        title="Python Code Review",
        description="Rate Python code quality for training.",
        required_skills={"python": 0.7, "machine_learning": 0.6},
        required_domain=Expert.DOMAIN_ENGINEERING,
        required_tier=Expert.TIER_STANDARD,
        pay_rate="120.00",
        pay_type=Listing.PAY_HOURLY,
        capacity=10,
        status=Listing.STATUS_OPEN,
    )


@pytest.fixture
def elite_listing(db, client_user):
    return Listing.objects.create(
        client=client_user.client,
        title="Advanced ML Evaluation",
        description="Elite-level ML task evaluation.",
        required_skills={"machine_learning": 0.9, "python": 0.8},
        required_domain=Expert.DOMAIN_ENGINEERING,
        required_tier=Expert.TIER_ELITE,
        pay_rate="200.00",
        pay_type=Listing.PAY_HOURLY,
        capacity=5,
        status=Listing.STATUS_OPEN,
    )


@pytest.fixture
def accepted_application(db, expert_user, open_listing):
    return Application.objects.create(
        expert=expert_user.expert,
        listing=open_listing,
        status=Application.STATUS_ACCEPTED,
        match_score="0.8500",
    )
