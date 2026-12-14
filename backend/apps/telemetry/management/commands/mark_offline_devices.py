import time

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections, connection

from apps.telemetry.services import mark_offline_devices


class Command(BaseCommand):
    help = "Record offline transitions once per outage. Run every five seconds locally."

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
                    changed = mark_offline_devices()
                    if changed or not options["watch"]:
                        self.stdout.write(f"Recorded {changed} offline transition(s).")
                except DatabaseError:
                    if not options["watch"]:
                        raise CommandError(
                            "Database unavailable; no transitions recorded."
                        ) from None
                    self.stderr.write("Database unavailable; retrying status maintenance.")
                if not options["watch"]:
                    return
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Status maintenance stopped.")
