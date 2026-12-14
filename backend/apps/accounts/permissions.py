from rest_framework.permissions import BasePermission


class IsVerifiedActive(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.is_phone_verified)


class HasRole(IsVerifiedActive):
    roles = ()

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role in self.roles


class IsAdministrator(HasRole):
    roles = ("administrator",)


class IsUtilityStaff(HasRole):
    roles = ("administrator", "operator")


class IsTechnician(HasRole):
    roles = ("technician",)


class IsCustomer(HasRole):
    roles = ("customer",)
