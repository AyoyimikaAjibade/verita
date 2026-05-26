import logging

from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsClient, IsClientOrOps, IsExpert, IsOps, IsOwnerOrOps

from .models import Application, Listing
from .pagination import LargeResultSetPagination, StandardCursorPagination
from .serializers import (
    ApplicationSerializer,
    ApplicationStatusPatchSerializer,
    ListingCreateSerializer,
    ListingPatchSerializer,
    ListingSerializer,
    RecommendationSerializer,
)
from .services import (
    AlreadyApplied,
    ApplicationError,
    ConcurrentModification,
    InvalidTransition,
    ListingAtCapacity,
    advance_application,
    apply_to_listing,
    get_recommendations_for_expert,
    withdraw_application,
)

logger = logging.getLogger(__name__)


class ListingListCreateView(APIView):
    """
    GET: open listings, filterable by domain (experts browse the marketplace)
    POST: create a listing (clients only)
    """

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsClientOrOps()]
        return [IsAuthenticated()]

    def get(self, request):
        qs = Listing.objects.filter(status=Listing.STATUS_OPEN).select_related("client")

        domain = request.query_params.get("domain")
        if domain:
            qs = qs.filter(required_domain=domain)

        tier = request.query_params.get("tier")
        if tier:
            qs = qs.filter(required_tier=tier)

        paginator = StandardCursorPagination()
        page = paginator.paginate_queryset(qs, request)
        serializer = ListingSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        serializer = ListingCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = serializer.save(client=request.user.client)
        return Response(ListingSerializer(listing).data, status=status.HTTP_201_CREATED)


class ListingDetailView(RetrieveUpdateAPIView):
    """GET / PATCH a single listing."""

    queryset = Listing.objects.select_related("client")
    lookup_field = "id"

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsClientOrOps()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.request.method in ("PUT", "PATCH"):
            return ListingPatchSerializer
        return ListingSerializer

    def patch(self, request, *args, **kwargs):
        listing = self.get_object()
        # Clients can only edit their own listings
        if request.user.is_client and listing.client_id != request.user.client.id:
            raise PermissionDenied("You can only edit your own listings.")
        serializer = ListingPatchSerializer(listing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(ListingSerializer(listing).data)


class ApplyToListingView(APIView):
    """Expert applies to a listing."""

    permission_classes = [IsExpert]

    def post(self, request, listing_id):
        try:
            application = apply_to_listing(request.user.expert, listing_id)
        except AlreadyApplied:
            return Response(
                {"detail": "You have already applied to this listing."},
                status=status.HTTP_409_CONFLICT,
            )
        except ListingAtCapacity:
            return Response(
                {"detail": "This listing is currently at capacity."},
                status=status.HTTP_409_CONFLICT,
            )
        except ApplicationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            ApplicationSerializer(application).data,
            status=status.HTTP_201_CREATED,
        )


class MyApplicationsView(APIView):
    """Expert views their own applications."""

    permission_classes = [IsExpert]

    def get(self, request):
        qs = (
            request.user.expert.applications
            .select_related("listing", "listing__client")
            .order_by("-created_at")
        )
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)

        paginator = StandardCursorPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ApplicationSerializer(page, many=True).data)


class WithdrawApplicationView(APIView):
    """Expert withdraws a specific application."""

    permission_classes = [IsExpert]

    def post(self, request, application_id):
        try:
            application = withdraw_application(request.user.expert, application_id)
        except (ApplicationError, InvalidTransition) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ConcurrentModification:
            return Response(
                {"detail": "Application is being updated. Please try again."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(ApplicationSerializer(application).data)


class RecommendationsView(APIView):
    """Returns ranked listing recommendations for the authenticated expert."""

    permission_classes = [IsExpert]

    def get(self, request):
        recommendations = get_recommendations_for_expert(request.user.expert)
        serializer = RecommendationSerializer(recommendations, many=True)
        return Response({"results": serializer.data, "count": len(recommendations)})


class OpsApplicationListView(APIView):
    """Ops: list all applications for a listing, ranked by match score."""

    permission_classes = [IsOps]

    def get(self, request, listing_id):
        qs = (
            Application.objects.filter(listing_id=listing_id)
            .select_related("expert", "expert__user", "listing")
            .order_by("-match_score", "-created_at")
        )
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)

        paginator = LargeResultSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ApplicationSerializer(page, many=True).data)


class OpsAdvanceApplicationView(APIView):
    """Ops: advance or reject an application."""

    permission_classes = [IsOps]

    def patch(self, request, application_id):
        serializer = ApplicationStatusPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            application = advance_application(
                application_id,
                serializer.validated_data["status"],
                rejection_reason=serializer.validated_data.get("rejection_reason", ""),
                calendly_event_uri=serializer.validated_data.get("calendly_event_uri", ""),
                performed_by_ops=True,
            )
        except ApplicationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ConcurrentModification:
            return Response(
                {"detail": "Application is locked. Please retry."},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(ApplicationSerializer(application).data)
