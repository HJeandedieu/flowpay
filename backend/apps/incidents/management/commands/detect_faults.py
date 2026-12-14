import time

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections, connection, transaction

from apps.devices.models import Device
from apps.incidents.detection import detect_snapshot, invalid_reading, offline
from apps.telemetry.models import ConnectionEvent, ReconciliationIssue
from apps.telemetry.services import mark_offline_devices


def scan():
    mark_offline_devices()
    for meter_id in (
        Device.objects.exclude(activation="retired").values_list("pk", flat=True).iterator()
    ):
        with transaction.atomic():
            device = Device.objects.select_for_update().get(pk=meter_id)
            detect_snapshot(device)
            for issue in ReconciliationIssue.objects.filter(
                device=device, resolved_at__isnull=True
            ):
                invalid_reading(device, issue)
            if device.offline_since:
                outage = ConnectionEvent.objects.filter(
                    device=device, kind="offline", outage_started_at=device.offline_since
                ).first()
                if outage:
                    offline(device, outage)


class Command(BaseCommand):
    help = "Replay current fault evidence and maintain offline incidents without duplicate tickets."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=5)

    def handle(self, *args, **options):
        if options["interval"] < 1:
            raise CommandError("Interval must be positive.")
        try:
            while True:
                if not connection.in_atomic_block:
                    close_old_connections()
                try:
                    scan()
                except DatabaseError:
                    if not options["watch"]:
                        raise CommandError(
                            "Database unavailable; fault scan was not completed."
                        ) from None
                    self.stderr.write("Database unavailable; retrying fault scan.")
                if not options["watch"]:
                    self.stdout.write("Current fault sources processed.")
                    return
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Fault maintenance stopped.")
