from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from clinic.models import AirtimeTransaction, Clinic


class Command(BaseCommand):
    help = "Post the clinic's daily active-staff wallet charge once per local date."

    def handle(self, *args, **options):
        today = timezone.localdate()
        for clinic_row in Clinic.objects.filter(active=True, is_demo=False).order_by("id"):
            with transaction.atomic():
                clinic = Clinic.objects.select_for_update().get(pk=clinic_row.pk)
                if clinic.wallet_last_billed_on == today:
                    self.stdout.write(self.style.WARNING(f"The wallet charge for {clinic.name} is already posted for today."))
                    continue
                active_staff = get_user_model().objects.filter(is_active=True, is_superuser=False,
                    staff_profile__clinic=clinic).count()
                amount = clinic.daily_staff_rate * active_staff
                clinic.sms_airtime_balance -= amount
                clinic.wallet_last_billed_on = today
                clinic.save(update_fields=["sms_airtime_balance", "wallet_last_billed_on", "updated_at"])
                AirtimeTransaction.objects.create(
                    clinic=clinic,
                    kind="daily_staff_charge",
                    amount=-amount,
                    balance_after=clinic.sms_airtime_balance,
                    note=f"{active_staff} active staff × {clinic.daily_staff_rate} UGX",
                )
                self.stdout.write(self.style.SUCCESS(
                    f"Posted {amount} UGX for {clinic.name} ({active_staff} staff). Wallet balance: {clinic.sms_airtime_balance} UGX."
                ))
