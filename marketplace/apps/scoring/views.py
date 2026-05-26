import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsClient, IsExpert, IsOps
from apps.marketplace.pagination import StandardCursorPagination

from .models import ExpertScore, Leaderboard
from .serializers import (
    ExpertScoreSerializer,
    LeaderboardSerializer,
    MyLeaderboardPositionSerializer,
    ScoreSubmitSerializer,
)
from .services import StaleScoreUpdate, get_expert_leaderboard_position, upsert_expert_score

logger = logging.getLogger(__name__)


class SubmitScoreView(APIView):
    """
    Clients (AI labs) submit quality scores for expert work.
    This is the intake point — a Celery task handles the actual DB write
    so clients get a fast 202 Accepted response.
    """

    permission_classes = [IsClient]

    def post(self, request):
        serializer = ScoreSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        from tasks.scoring import process_score_submission
        process_score_submission.delay(**serializer.validated_data)

        return Response(
            {"detail": "Score submission accepted for processing."},
            status=status.HTTP_202_ACCEPTED,
        )


class MyScoresView(APIView):
    """Expert views their own quality scores across all projects."""

    permission_classes = [IsExpert]

    def get(self, request):
        scores = (
            ExpertScore.objects.filter(expert=request.user.expert)
            .select_related("listing")
            .order_by("-updated_at")
        )
        paginator = StandardCursorPagination()
        page = paginator.paginate_queryset(scores, request)
        return paginator.get_paginated_response(ExpertScoreSerializer(page, many=True).data)


class LeaderboardView(APIView):
    """
    Public leaderboard — served from the materialized snapshot.
    Filterable by domain. Fast: single indexed scan on scoring_leaderboard.
    """

    permission_classes = [IsExpert]

    def get(self, request):
        domain = request.query_params.get("domain")
        qs = (
            Leaderboard.objects.select_related("expert", "expert__user")
            .order_by("domain_rank" if domain else "global_rank")
        )
        if domain:
            qs = qs.filter(domain=domain)

        paginator = StandardCursorPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(LeaderboardSerializer(page, many=True).data)


class MyLeaderboardPositionView(APIView):
    """Expert sees their own rank without browsing the full leaderboard."""

    permission_classes = [IsExpert]

    def get(self, request):
        position = get_expert_leaderboard_position(request.user.expert.id)
        if not position:
            return Response(
                {"detail": "No leaderboard position yet. Complete tasks to earn a rank."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(MyLeaderboardPositionSerializer(position).data)


class OpsScoreDetailView(APIView):
    """Ops: view all scores for a specific expert."""

    permission_classes = [IsOps]

    def get(self, request, expert_id):
        scores = (
            ExpertScore.objects.filter(expert_id=expert_id)
            .select_related("listing")
            .order_by("-composite_score")
        )
        return Response(ExpertScoreSerializer(scores, many=True).data)
