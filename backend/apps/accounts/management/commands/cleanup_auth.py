from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import AuthRateLimit, AuthSession, OTPChallenge


class Command(BaseCommand):
    help = "Delete expired auth metadata older than one day; run flushexpiredtokens separately."

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=1)
        OTPChallenge.objects.filter(expires_at__lt=cutoff).delete()
        AuthRateLimit.objects.filter(window_started_at__lt=cutoff).delete()
        AuthSession.objects.filter(expires_at__lt=cutoff).delete()
        self.stdout.write("Expired authentication metadata cleaned.")
