from django.core.management.base import BaseCommand

from apps.notifications.services import refresh_notifications


class Command(BaseCommand):
    help = (
        "Replay acknowledged credit, current telemetry and offline events without duplicate alerts."
    )

    def handle(self, *args, **options):
        refresh_notifications()
        self.stdout.write("Customer notification sources processed.")
