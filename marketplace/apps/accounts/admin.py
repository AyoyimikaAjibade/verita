from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Client, Expert, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ["email", "role", "first_name", "last_name", "is_active", "date_joined"]
    list_filter = ["role", "is_active"]
    search_fields = ["email", "first_name", "last_name"]
    ordering = ["-date_joined"]
    fieldsets = BaseUserAdmin.fieldsets + (("Role", {"fields": ("role",)}),)


@admin.register(Expert)
class ExpertAdmin(admin.ModelAdmin):
    list_display = ["__str__", "status", "domain", "tier", "tasks_completed", "total_earnings", "created_at"]
    list_filter = ["status", "domain", "tier"]
    search_fields = ["user__email", "user__first_name", "user__last_name"]
    readonly_fields = ["id", "referral_code", "total_earnings", "tasks_completed", "created_at", "updated_at"]
    raw_id_fields = ["user", "referred_by"]
    actions = ["activate_selected"]

    @admin.action(description="Activate selected experts")
    def activate_selected(self, request, queryset):
        queryset.filter(status="pending").update(status="active")


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ["name", "contract_tier", "created_at"]
    list_filter = ["contract_tier"]
    search_fields = ["name", "user__email"]
    raw_id_fields = ["user"]
