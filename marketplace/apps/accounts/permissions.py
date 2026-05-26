from rest_framework.permissions import BasePermission, SAFE_METHODS


class IsExpert(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.is_expert
            and hasattr(request.user, "expert")
            and request.user.expert.status == "active"
        )


class IsClient(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.is_client
            and hasattr(request.user, "client")
        )


class IsOps(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.is_ops


class IsExpertOrOps(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and (
            request.user.is_expert or request.user.is_ops
        )


class IsOwnerOrOps(BasePermission):
    """Object-level: expert may only touch their own records."""

    def has_object_permission(self, request, view, obj):
        if request.user.is_ops:
            return True
        expert_id = getattr(obj, "expert_id", None) or getattr(
            getattr(obj, "expert", None), "id", None
        )
        return expert_id == request.user.expert.id


class IsClientOrOps(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and (
            request.user.is_client or request.user.is_ops
        )


class ReadOnlyOrOps(BasePermission):
    """Reads are open to authenticated users; writes require ops."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return request.user.is_authenticated
        return request.user.is_authenticated and request.user.is_ops
