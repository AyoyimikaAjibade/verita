"""
Tests for the matching engine.

The matching engine is pure Python (no DB) so these are fast unit tests.
Deterministic inputs → deterministic outputs. No mocking needed.
"""
from decimal import Decimal

import pytest

from apps.accounts.models import Expert
from apps.marketplace.matching import (
    _tiers_at_or_below,
    compute_match_score,
    rank_candidates_for_listing,
)


class TestComputeMatchScore:
    def test_perfect_match_scores_near_one(self, expert_user):
        expert = expert_user.expert
        # Expert has python=0.9, ml=0.8 — listing requires python≥0.7, ml≥0.6
        required = {"python": 0.7, "machine_learning": 0.6}
        score = compute_match_score(expert, required)
        assert score > Decimal("0.85")

    def test_missing_required_skill_scores_zero_contribution(self, expert_user):
        expert = expert_user.expert
        # Expert has no "rust" skill — listing requires rust≥0.8
        required = {"rust": 0.8}
        score = compute_match_score(expert, required)
        assert score == Decimal("0.0000")

    def test_partial_skill_match(self, expert_user):
        expert = expert_user.expert
        # Expert has python=0.9 (above threshold) but no kubernetes
        required = {"python": 0.5, "kubernetes": 0.8}
        score = compute_match_score(expert, required)
        # Only python contributes; kubernetes gets 0
        assert Decimal("0") < score < Decimal("1")

    def test_empty_required_skills_returns_neutral(self, expert_user):
        expert = expert_user.expert
        score = compute_match_score(expert, {})
        assert score == Decimal("0.5000")

    def test_verified_tier_gets_bonus(self, db, expert_user, verified_expert_user):
        standard_expert = expert_user.expert
        verified_expert = verified_expert_user.expert
        required = {"python": 0.7}

        standard_score = compute_match_score(standard_expert, required)
        verified_score = compute_match_score(verified_expert, required)

        assert verified_score > standard_score

    def test_score_capped_at_one(self, expert_user):
        expert = expert_user.expert
        # Even with elite tier bonus, score should not exceed 1.0
        required = {"python": 0.1}  # Very low threshold → near-perfect match
        expert.tier = Expert.TIER_ELITE
        score = compute_match_score(expert, required)
        assert score <= Decimal("1.0000")

    def test_score_has_four_decimal_precision(self, expert_user):
        expert = expert_user.expert
        required = {"python": 0.7}
        score = compute_match_score(expert, required)
        assert score == score.quantize(Decimal("0.0001"))

    def test_skill_below_threshold_scores_zero(self, expert_user):
        expert = expert_user.expert
        # Expert python=0.9 — what if threshold is higher?
        expert.skill_vector = {"python": 0.3}
        required = {"python": 0.7}  # Expert is below the minimum
        score = compute_match_score(expert, required)
        assert score == Decimal("0.0000")


class TestTiersAtOrBelow:
    def test_standard_returns_all_tiers(self):
        result = _tiers_at_or_below("standard")
        assert result == ["standard", "verified", "elite"]

    def test_verified_excludes_standard(self):
        result = _tiers_at_or_below("verified")
        assert "standard" not in result
        assert "verified" in result
        assert "elite" in result

    def test_elite_only(self):
        result = _tiers_at_or_below("elite")
        assert result == ["elite"]


class TestRankCandidates:
    def test_higher_match_score_ranked_first(self, db, open_listing, expert_user, verified_expert_user):
        standard = expert_user.expert
        verified = verified_expert_user.expert

        from django.db.models import QuerySet

        experts_qs = Expert.objects.filter(id__in=[standard.id, verified.id])
        results = rank_candidates_for_listing(open_listing, experts_qs)

        # Verified expert should rank higher (better skills + tier bonus)
        assert results[0]["expert"].id == verified.id
        assert results[0]["match_score"] >= results[1]["match_score"]

    def test_returns_empty_for_no_candidates(self, db, open_listing):
        experts_qs = Expert.objects.none()
        results = rank_candidates_for_listing(open_listing, experts_qs)
        assert results == []
