import os

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.accounts.models import User
from apps.billing.models import Tariff
from apps.billing.services import create_tariff


class Command(BaseCommand):
    help = "Create four demo roles and a 100 RWF/L tariff in an empty named demo database."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG or not connection.settings_dict["NAME"].startswith("cashwater_demo_"):
            raise CommandError("Seed data is restricted to DEBUG cashwater_demo_ databases.")
        if User.objects.exists() or Tariff.objects.exists():
            raise CommandError("Demo already contains accounts/tariffs; refusing to overwrite.")
        password = os.environ.get("DEMO_PASSWORD", "")
        try:
            validate_password(password)
        except ValidationError:
            raise CommandError("Set a strong DEMO_PASSWORD environment variable.") from None
        roles = ["administrator", "operator", "customer", "technician"]
        users = [
            User.objects.create_user(
                phone=f"+25078123456{i}",
                password=password,
                role=role,
                is_staff=role == "administrator",
                is_phone_verified=True,
            )
            for i, role in enumerate(roles)
        ]
        create_tariff(users[0], 100, "Initial isolated school prototype demo tariff.")
        self.stdout.write(
            "Created demo roles at +250781234560 through +250781234563; no password printed."
        )
