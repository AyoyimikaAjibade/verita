from rest_framework import serializers

from apps.accounts.serializers import ExpertPublicSerializer

from .models import Application, Listing


class ListingSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.name", read_only=True)
    accepted_count = serializers.IntegerField(read_only=True)
    spots_remaining = serializers.SerializerMethodField()

    class Meta:
        model = Listing
        fields = [
            "id",
            "client_name",
            "title",
            "description",
            "required_skills",
            "required_domain",
            "required_tier",
            "pay_rate",
            "pay_type",
            "capacity",
            "accepted_count",
            "spots_remaining",
            "status",
            "closes_at",
            "created_at",
        ]
        read_only_fields = ["id", "accepted_count", "spots_remaining", "created_at"]

    def get_spots_remaining(self, obj) -> int:
        accepted = obj.applications.filter(status=Application.STATUS_ACCEPTED).count()
        return max(0, obj.capacity - accepted)


class ListingCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Listing
        fields = [
            "title",
            "description",
            "required_skills",
            "required_domain",
            "required_tier",
            "pay_rate",
            "pay_type",
            "capacity",
            "closes_at",
        ]

    def validate_required_skills(self, value):
        for skill, threshold in value.items():
            if not isinstance(threshold, (int, float)) or not (0 <= threshold <= 1):
                raise serializers.ValidationError(
                    f"Skill '{skill}' threshold must be a float between 0 and 1."
                )
        return value


class ListingPatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Listing
        fields = ["title", "description", "pay_rate", "capacity", "status", "closes_at"]

    def validate_status(self, value):
        allowed = {
            Listing.STATUS_DRAFT: [Listing.STATUS_OPEN],
            Listing.STATUS_OPEN: [Listing.STATUS_PAUSED, Listing.STATUS_CLOSED],
            Listing.STATUS_PAUSED: [Listing.STATUS_OPEN, Listing.STATUS_CLOSED],
        }
        current = self.instance.status if self.instance else None
        if current and value not in allowed.get(current, [value]):
            raise serializers.ValidationError(
                f"Cannot transition listing from '{current}' to '{value}'."
            )
        return value


class ApplicationSerializer(serializers.ModelSerializer):
    listing_title = serializers.CharField(source="listing.title", read_only=True)
    listing_pay_rate = serializers.DecimalField(
        source="listing.pay_rate", max_digits=10, decimal_places=2, read_only=True
    )
    expert_name = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = [
            "id",
            "expert_name",
            "listing_title",
            "listing_pay_rate",
            "listing",
            "status",
            "match_score",
            "calendly_event_uri",
            "rejection_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "match_score",
            "created_at",
            "updated_at",
            "listing_title",
            "listing_pay_rate",
        ]

    def get_expert_name(self, obj) -> str:
        return obj.expert.user.get_full_name()


class ApplicationStatusPatchSerializer(serializers.Serializer):
    """Ops-only: advance application status."""

    status = serializers.ChoiceField(choices=Application.STATUS_CHOICES)
    rejection_reason = serializers.CharField(required=False, allow_blank=True, default="")
    calendly_event_uri = serializers.CharField(required=False, allow_blank=True, default="")


class RecommendationSerializer(serializers.Serializer):
    """One recommended listing with its computed match score."""

    listing = ListingSerializer()
    match_score = serializers.DecimalField(max_digits=5, decimal_places=4)
