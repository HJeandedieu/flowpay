from django import forms
from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from rest_framework.exceptions import Throttled

from apps.portal.audit import actor_context

from .models import User
from .phone import normalize_phone
from .services import enforce_phone_limit, update_account


class PhoneAdminAuthenticationForm(AdminAuthenticationForm):
    username = forms.CharField(label="Phone number", max_length=32)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].max_length = 32
        self.fields["username"].widget.attrs["maxlength"] = 32

    def clean_username(self):
        return normalize_phone(self.cleaned_data["username"])

    def clean(self):
        phone = self.cleaned_data.get("username")
        if phone:
            try:
                enforce_phone_limit(phone, "login", 10)
            except Throttled as exc:
                raise forms.ValidationError("Too many sign-in attempts. Try again later.") from exc
        return super().clean()


class StaffAdminSite(AdminSite):
    site_header = "CashWater account administration"
    login_form = PhoneAdminAuthenticationForm

    def has_permission(self, request):
        user = request.user
        return bool(
            user.is_authenticated
            and user.is_active
            and user.is_staff
            and user.is_phone_verified
            and user.role == User.Role.ADMINISTRATOR
        )


class AccountCreationForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("phone", "display_name", "role", "is_active", "is_phone_verified")

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role == User.Role.CUSTOMER:
            raise forms.ValidationError("Customers must use public registration.")
        return role


class AccountChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = ("phone", "password", "display_name", "role", "is_active", "is_phone_verified")


class AccountAdmin(UserAdmin):
    form = AccountChangeForm
    add_form = AccountCreationForm
    list_display = ("phone", "display_name", "role", "is_phone_verified", "is_active")
    list_filter = ("role", "is_phone_verified", "is_active")
    search_fields = ("phone", "display_name")
    ordering = ("phone",)
    filter_horizontal = ()
    readonly_fields = ("last_login", "date_joined")
    fieldsets = (
        (None, {"fields": ("phone", "display_name", "password")}),
        ("Access", {"fields": ("role", "is_active", "is_phone_verified")}),
        ("History", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "phone",
                    "display_name",
                    "role",
                    "password1",
                    "password2",
                    "is_active",
                    "is_phone_verified",
                ),
            },
        ),
    )

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (("phone",) if obj else ())

    def has_module_permission(self, request):
        return self.admin_site.has_permission(request)

    def has_view_permission(self, request, obj=None):
        return self.admin_site.has_permission(request)

    def has_add_permission(self, request):
        return self.admin_site.has_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.admin_site.has_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False  # Suspend accounts; preserve their history.

    def save_model(self, request, obj, form, change):
        with actor_context(request.user, "Administrator account management."):
            return self.save_account(request, obj, form, change)

    def save_account(self, request, obj, form, change):
        if change:
            allowed = {"display_name", "role", "is_active", "is_phone_verified"}
            changes = {
                name: form.cleaned_data[name] for name in form.changed_data if name in allowed
            }
            updated = update_account(obj.pk, changes)
            obj.__dict__.update(updated.__dict__)
        else:
            obj.is_staff = obj.role == User.Role.ADMINISTRATOR
            obj.is_superuser = False
            obj.save()


staff_admin_site = StaffAdminSite(name="staff_admin")
staff_admin_site.register(User, AccountAdmin)
