from django.urls import path

from .views import (
    ApplyToListingView,
    ListingDetailView,
    ListingListCreateView,
    MyApplicationsView,
    OpsAdvanceApplicationView,
    OpsApplicationListView,
    RecommendationsView,
    WithdrawApplicationView,
)

urlpatterns = [
    # Expert-facing
    path("listings/", ListingListCreateView.as_view(), name="listing-list-create"),
    path("listings/<uuid:id>/", ListingDetailView.as_view(), name="listing-detail"),
    path("listings/<uuid:listing_id>/apply/", ApplyToListingView.as_view(), name="listing-apply"),
    path("applications/", MyApplicationsView.as_view(), name="my-applications"),
    path("applications/<uuid:application_id>/withdraw/", WithdrawApplicationView.as_view(), name="application-withdraw"),
    path("recommendations/", RecommendationsView.as_view(), name="recommendations"),
    # Ops-facing
    path("ops/listings/<uuid:listing_id>/applications/", OpsApplicationListView.as_view(), name="ops-application-list"),
    path("ops/applications/<uuid:application_id>/", OpsAdvanceApplicationView.as_view(), name="ops-advance-application"),
]
