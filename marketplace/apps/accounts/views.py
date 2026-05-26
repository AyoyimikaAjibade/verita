import logging

from rest_framework import status
from rest_framework.generics import RetrieveAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Expert
from .permissions import IsExpert, IsOps
from .serializers import (
    ClientProfileSerializer,
    ExpertPatchSerializer,
    ExpertProfileSerializer,
    ExpertPublicSerializer,
    RegisterClientSerializer,
    RegisterExpertSerializer,
)
from .services import activate_expert, register_client, register_expert

logger = logging.getLogger(__name__)


class RegisterExpertView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterExpertSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expert = register_expert(**serializer.validated_data)
        return Response(
            ExpertProfileSerializer(expert).data,
            status=status.HTTP_201_CREATED,
        )


class RegisterClientView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterClientSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        client = register_client(**serializer.validated_data)
        return Response(
            ClientProfileSerializer(client).data,
            status=status.HTTP_201_CREATED,
        )


class MyExpertProfileView(RetrieveUpdateAPIView):
    """Expert reads/patches their own profile."""

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return ExpertPatchSerializer
        return ExpertProfileSerializer

    def get_object(self):
        return self.request.user.expert

    def patch(self, request, *args, **kwargs):
        # partial=True enforces that only provided fields are updated
        expert = self.get_object()
        serializer = ExpertPatchSerializer(expert, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(ExpertProfileSerializer(expert).data)


class ExpertPublicProfileView(RetrieveAPIView):
    """Anyone authenticated can view a public expert profile."""

    permission_classes = [IsAuthenticated]
    serializer_class = ExpertPublicSerializer
    queryset = Expert.objects.filter(status="active").select_related("user")
    lookup_field = "id"


class ActivateExpertView(APIView):
    """Ops-only: approve a pending expert."""

    permission_classes = [IsOps]

    def post(self, request, expert_id):
        try:
            expert = activate_expert(expert_id)
        except Expert.DoesNotExist:
            return Response(
                {"detail": "Expert not found or not in pending status."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ExpertProfileSerializer(expert).data)


class PendingExpertsView(APIView):
    """Ops-only: list all pending experts awaiting review."""

    permission_classes = [IsOps]

    def get(self, request):
        experts = (
            Expert.objects.filter(status=Expert.STATUS_PENDING)
            .select_related("user")
            .order_by("created_at")
        )
        return Response(ExpertProfileSerializer(experts, many=True).data)
