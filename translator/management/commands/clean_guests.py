from datetime import timedelta

from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from translator.guests import GUEST_PREFIX


class Command(BaseCommand):
    help = "Delete guest accounts (and their learned signs) that have not signed in for N days."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30)

    def handle(self, *args, days, **options):
        cutoff = timezone.now() - timedelta(days=days)
        stale = User.objects.filter(
            username__startswith=GUEST_PREFIX, password__startswith=UNUSABLE_PASSWORD_PREFIX, last_login__lt=cutoff
        )
        count = stale.count()
        stale.delete()
        self.stdout.write(f"Deleted {count} guest account(s) inactive for {days}+ days.")
