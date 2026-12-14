import time

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections, connection


class Command(BaseCommand):
    help = (
        "Maintain faults/offline state every tick; replay notifications and retain telemetry daily."
    )

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=5)

    def handle(self, *args, **options):
        if not 1 <= options["interval"] <= 60:
            raise CommandError("Use an interval from 1 to 60 seconds.")
        next_daily = 0
        try:
            while True:
                if not connection.in_atomic_block:
                    close_old_connections()
                try:
                    call_command("detect_faults", stdout=self.stdout)
                    if time.monotonic() >= next_daily:
                        call_command("process_notifications", stdout=self.stdout)
                        call_command("retain_telemetry", apply=True, stdout=self.stdout)
                        next_daily = time.monotonic() + 86400
                except (DatabaseError, CommandError):
                    if not options["watch"]:
                        raise CommandError(
                            "Maintenance did not complete; retry after checking the database."
                        ) from None
                    self.stderr.write("Maintenance unavailable; retrying on the next tick.")
                if not options["watch"]:
                    return
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Backend maintenance stopped.")
