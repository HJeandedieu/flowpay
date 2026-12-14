from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.devices.models import Device
from apps.telemetry.models import AccountingObservation, Telemetry


class Command(BaseCommand):
    help = "Archive compact accounting receipts and prune raw telemetry older than 30 days."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Default is a dry run.")
        parser.add_argument("--batch-size", type=int, default=1000)

    def handle(self, *args, **options):
        size = options["batch_size"]
        if not 1 <= size <= 10000:
            raise CommandError("Batch size must be between 1 and 10000.")
        cutoff = timezone.now() - timedelta(days=30)
        candidates = Telemetry.objects.filter(received_at__lt=cutoff)
        if not options["apply"]:
            self.stdout.write(f"Dry run: {candidates.count()} raw readings older than 30 days.")
            return
        count = 0
        fields = [field.attname for field in AccountingObservation._meta.concrete_fields]
        for device_id in candidates.order_by().values_list("device_id", flat=True).distinct():
            while True:
                with transaction.atomic():
                    # Same lock as ingest/ACK/handover: no partial archive or replay race.
                    Device.objects.select_for_update().get(pk=device_id)
                    rows = list(candidates.filter(device_id=device_id).order_by("id")[:size])
                    if not rows:
                        break
                    AccountingObservation.objects.bulk_create(
                        [
                            AccountingObservation(**{name: getattr(row, name) for name in fields})
                            for row in rows
                        ]
                    )
                    Telemetry.objects.filter(pk__in=[row.pk for row in rows]).delete()
                    count += len(rows)
        self.stdout.write(f"Archived accounting receipts and removed {count} raw readings.")
