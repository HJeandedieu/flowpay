from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.accounts.phone import normalize_phone
from apps.billing.services import create_tariff


class Command(BaseCommand):
    help = "Create an immutable immediate demo tariff attributed to an existing administrator."

    def add_arguments(self, parser):
        parser.add_argument("--admin-phone", required=True)
        parser.add_argument("--price", type=int, default=100)

    def handle(self, *args, **options):
        if not 1 <= options["price"] <= 1_000_000:
            raise CommandError("Price must be between 1 and 1000000 RWF/L.")
        actor = User.objects.filter(
            phone=normalize_phone(options["admin_phone"]),
            role="administrator",
            is_active=True,
            is_phone_verified=True,
        ).first()
        if actor is None:
            raise CommandError("An active verified administrator is required.")
        tariff = create_tariff(actor, options["price"], "Supervised prototype demo tariff.")
        self.stdout.write(
            f"Created tariff version {tariff.pk} at {tariff.price_rwf_per_liter} RWF/L."
        )
