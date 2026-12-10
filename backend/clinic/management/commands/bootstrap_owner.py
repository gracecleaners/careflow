import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create the initial Careflow software owner from environment variables, if absent."

    def handle(self, *args, **options):
        username = os.environ.get("CAREFLOW_OWNER_USERNAME", "").strip()
        password = os.environ.get("CAREFLOW_OWNER_PASSWORD", "")
        email = os.environ.get("CAREFLOW_OWNER_EMAIL", "").strip()
        if not username and not password:
            self.stdout.write("Owner bootstrap skipped; no owner credentials are configured.")
            return
        if not username or not password:
            raise CommandError("Set both CAREFLOW_OWNER_USERNAME and CAREFLOW_OWNER_PASSWORD.")
        User = get_user_model()
        user = User.objects.filter(username=username).first()
        if user:
            if not user.is_superuser:
                raise CommandError("The configured owner username is already used by a non-owner account.")
            self.stdout.write(f"Owner account {username} already exists.")
            return
        User.objects.create_superuser(username=username, email=email, password=password)
        self.stdout.write(f"Created software owner account {username}.")
