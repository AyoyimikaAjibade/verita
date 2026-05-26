from rest_framework import serializers

from .models import ExpertScore, Leaderboard


class ExpertScoreSerializer(serializers.ModelSerializer):
    listing_title = serializers.CharField(source="listing.title", read_only=True)

    class Meta:
        model = ExpertScore
        fields = [
            "id",
            "listing",
            "listing_title",
            "accuracy_score",
            "speed_score",
            "consistency_score",
            "composite_score",
            "tasks_completed",
            "tasks_reviewed",
            "updated_at",
        ]
        read_only_fields = fields


class ScoreSubmitSerializer(serializers.Serializer):
    """Payload from an AI lab client submitting quality scores for an expert."""

    expert_id = serializers.UUIDField()
    listing_id = serializers.UUIDField()
    accuracy = serializers.FloatField(min_value=0.0, max_value=1.0)
    speed = serializers.FloatField(min_value=0.0, max_value=1.0)
    consistency = serializers.FloatField(min_value=0.0, max_value=1.0)
    tasks_completed = serializers.IntegerField(min_value=0)
    tasks_reviewed = serializers.IntegerField(min_value=0)


class LeaderboardSerializer(serializers.ModelSerializer):
    expert_name = serializers.SerializerMethodField()
    expert_domain = serializers.CharField(source="expert.domain", read_only=True)
    expert_tier = serializers.CharField(source="expert.tier", read_only=True)

    class Meta:
        model = Leaderboard
        fields = [
            "expert",
            "expert_name",
            "expert_domain",
            "expert_tier",
            "domain",
            "global_rank",
            "domain_rank",
            "composite_score",
            "percentile",
            "created_at",
        ]

    def get_expert_name(self, obj) -> str:
        return obj.expert.user.get_full_name()


class MyLeaderboardPositionSerializer(serializers.Serializer):
    global_rank = serializers.IntegerField()
    domain_rank = serializers.IntegerField()
    domain = serializers.CharField()
    composite_score = serializers.DecimalField(max_digits=5, decimal_places=4)
    percentile = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)
    created_at = serializers.DateTimeField()
