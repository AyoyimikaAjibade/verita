from rest_framework import serializers

from .models import Client, Expert, User


class RegisterExpertSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    domain = serializers.ChoiceField(choices=Expert.DOMAIN_CHOICES)
    bio = serializers.CharField(required=False, allow_blank=True, default="")
    years_experience = serializers.IntegerField(required=False, min_value=0, default=0)
    linkedin_url = serializers.URLField(required=False, allow_blank=True, default="")
    referral_code = serializers.CharField(required=False, allow_blank=True, default=None)

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value.lower()


class ExpertProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    first_name = serializers.CharField(source="user.first_name", read_only=True)
    last_name = serializers.CharField(source="user.last_name", read_only=True)
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = Expert
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "status",
            "domain",
            "tier",
            "skill_vector",
            "bio",
            "years_experience",
            "linkedin_url",
            "referral_code",
            "total_earnings",
            "tasks_completed",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "email",
            "status",
            "tier",
            "skill_vector",
            "referral_code",
            "total_earnings",
            "tasks_completed",
            "created_at",
        ]

    def get_full_name(self, obj) -> str:
        return obj.user.get_full_name()


class ExpertPatchSerializer(serializers.ModelSerializer):
    """Experts can only self-edit a limited set of fields."""

    class Meta:
        model = Expert
        fields = ["bio", "years_experience", "linkedin_url"]


class ExpertPublicSerializer(serializers.ModelSerializer):
    """Public-facing profile — no PII."""

    full_name = serializers.SerializerMethodField()

    class Meta:
        model = Expert
        fields = ["id", "full_name", "domain", "tier", "skill_vector", "tasks_completed"]

    def get_full_name(self, obj) -> str:
        return obj.user.get_full_name()


class ClientProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = Client
        fields = ["id", "name", "email", "contract_tier", "website", "created_at"]
        read_only_fields = ["id", "email", "created_at"]


class RegisterClientSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)
    company_name = serializers.CharField(max_length=255)
    website = serializers.URLField(required=False, allow_blank=True, default="")
    contract_tier = serializers.ChoiceField(
        choices=Client.CONTRACT_CHOICES, default=Client.CONTRACT_STARTER
    )

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value.lower()
