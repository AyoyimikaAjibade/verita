from django.urls import path

from .views import (
    LeaderboardView,
    MyLeaderboardPositionView,
    MyScoresView,
    OpsScoreDetailView,
    SubmitScoreView,
)

urlpatterns = [
    path("submit/", SubmitScoreView.as_view(), name="score-submit"),
    path("me/", MyScoresView.as_view(), name="my-scores"),
    path("leaderboard/", LeaderboardView.as_view(), name="leaderboard"),
    path("leaderboard/me/", MyLeaderboardPositionView.as_view(), name="my-rank"),
    path("ops/experts/<uuid:expert_id>/", OpsScoreDetailView.as_view(), name="ops-expert-scores"),
]
