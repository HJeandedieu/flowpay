from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import OTPChallenge
from apps.accounts.services import simulated_code


class Command(BaseCommand):
    help = "Display a simulated OTP locally; requires explicit local DEBUG or LAN prototype mode."

    def add_arguments(self, parser):
        parser.add_argument("challenge_id", type=str)

    def handle(self, *args, **options):
        if not (settings.DEBUG or settings.LAN_HTTPS_MODE) or not settings.SIMULATED_OTP_ENABLED:
            raise CommandError("Local simulated OTP display is disabled.")
        from uuid import UUID

        try:
            challenge_id = UUID(options["challenge_id"])
        except ValueError as exc:
            raise CommandError("Invalid challenge ID.") from exc
        challenge = OTPChallenge.objects.filter(
            pk=challenge_id,
            consumed_at__isnull=True,
            expires_at__gt=timezone.now(),
            attempts__lt=5,
            user__is_active=True,
        ).first()
        if challenge is None:
            raise CommandError("No deliverable challenge.")
        self.stdout.write(simulated_code(challenge.id))
