from datetime import datetime, time, timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone
from clinic.models import Appointment, Clinic, InventoryItem, Invoice, Patient, Payment, Visit


class Command(BaseCommand):
    help = "Create fictional sample data for a local Careflow demo."

    def handle(self, *args, **options):
        clinic, _ = Clinic.objects.get_or_create(pk=1, defaults={"name": "CLEDD", "facility_code": "12345", "address": "Kampala, Uganda"})
        clinic.name = "CLEDD"
        clinic.facility_code = "12345"
        clinic.slug = "cledd"
        clinic.address = "Kampala, Uganda"
        clinic.save()
        if Patient.objects.filter(clinic=clinic).exists():
            self.stdout.write(self.style.WARNING("Sample data was not added because this clinic already has patient records."))
            return
        today = timezone.localdate()
        people = [
            ("Joyce", "Nakato", "female", 34, "+256 700 000 101"),
            ("Peter", "Kato", "male", 52, "+256 700 000 102"),
            ("Grace", "Mugisha", "female", 27, "+256 700 000 103"),
            ("David", "Muwonge", "male", 8, "+256 700 000 104"),
            ("Ruth", "Mbabazi", "female", 41, "+256 700 000 105"),
            ("Sarah", "Atim", "female", 29, "+256 700 000 106"),
            ("Samuel", "Okello", "male", 63, "+256 700 000 107"),
            ("Maria", "Kintu", "female", 19, "+256 700 000 108"),
        ]
        patients = []
        for first, last, gender, age, phone in people:
            patients.append(Patient.objects.create(clinic=clinic, first_name=first, last_name=last, gender=gender,
                date_of_birth=today.replace(year=today.year - age), phone=phone))
        reasons = ["Antenatal follow-up", "General consultation", "Malaria symptoms", "Fever · Pediatrics", "Blood pressure review"]
        statuses = ["in_consultation", "waiting", "waiting", "in_consultation", "waiting"]
        visits = []
        for index, patient in enumerate(patients[:5]):
            arrived = timezone.make_aware(datetime.combine(today, time(8, 42)) + timedelta(minutes=index * 8))
            visits.append(Visit.objects.create(clinic=clinic, patient=patient, reason=reasons[index], status=statuses[index],
                clinician="Dr. K. Waiswa" if index % 2 else "Dr. A. Nsubuga", arrived_at=arrived))
        visits[0].diagnosis = "Routine antenatal follow-up"
        visits[0].save()
        for index, patient in enumerate(patients[1:7]):
            starts = timezone.make_aware(datetime.combine(today, time(9, 45)) + timedelta(minutes=index * 45))
            Appointment.objects.create(clinic=clinic, patient=patient, starts_at=starts, reason=reasons[(index + 1) % len(reasons)],
                clinician="Dr. K. Waiswa" if index % 2 else "Dr. A. Nsubuga", status="scheduled")
        items = [
            ("Artemether / Lumefantrine", "Antimalarial", "20/120mg", "packs", 12, 50, 8500),
            ("Amoxicillin", "Antibiotic", "250mg capsules", "packs", 18, 45, 7000),
            ("Paracetamol syrup", "Analgesic", "120mg / 5ml", "bottles", 46, 20, 4500),
            ("Oral rehydration salts", "Rehydration", "ORS sachet", "sachets", 90, 25, 1200),
            ("Rapid malaria test", "Diagnostics", "RDT", "tests", 32, 20, 3500),
        ]
        for name, category, strength, unit, quantity, reorder, cost in items:
            InventoryItem.objects.create(clinic=clinic, name=name, category=category, strength=strength, unit=unit,
                quantity=Decimal(quantity), reorder_level=Decimal(reorder), unit_cost=Decimal(cost))
        invoice = Invoice.objects.create(clinic=clinic, patient=patients[0], visit=visits[0], description="Consultation + ANC review",
            amount_due=Decimal("45000"), amount_paid=Decimal("45000"))
        Payment.objects.create(clinic=clinic, invoice=invoice, amount=Decimal("45000"), method="mobile_money", reference="DEMO-001")
        invoice = Invoice.objects.create(clinic=clinic, patient=patients[1], description="Consultation fee", amount_due=Decimal("30000"))
        self.stdout.write(self.style.SUCCESS(f"Created fictional sample data for {clinic.name}: {len(patients)} patients, {len(visits)} visits, {len(items)} stock items."))
