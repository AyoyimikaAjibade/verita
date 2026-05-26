from django.urls import path

from .views import (
    ActivateExpertView,
    ExpertPublicProfileView,
    MyExpertProfileView,
    PendingExpertsView,
    RegisterClientView,
    RegisterExpertView,
)

urlpatterns = [
    path("experts/register/", RegisterExpertView.as_view(), name="expert-register"),
    path("clients/register/", RegisterClientView.as_view(), name="client-register"),
    path("me/", MyExpertProfileView.as_view(), name="expert-me"),
    path("experts/<uuid:id>/", ExpertPublicProfileView.as_view(), name="expert-public"),
    # Ops endpoints
    path("ops/experts/pending/", PendingExpertsView.as_view(), name="ops-pending-experts"),
    path("ops/experts/<uuid:expert_id>/activate/", ActivateExpertView.as_view(), name="ops-activate-expert"),
]
