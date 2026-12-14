from django.core.management.base import BaseCommand

from apps.billing.services import expire_payments


class Command(BaseCommand):
    help = "Persist expired pending mock payments; callback deadlines are enforced independently."

    def handle(self, *args, **options):
        self.stdout.write(f"Expired {expire_payments()} pending payment(s).")
