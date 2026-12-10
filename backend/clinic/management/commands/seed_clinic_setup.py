from decimal import Decimal
from django.core.management.base import BaseCommand
from clinic.models import Bed, CatalogItem, Clinic, Ward


class Command(BaseCommand):
    help = "Create fictional sample clinic catalogues and ward capacity."

    def handle(self, *args, **options):
        clinic, _ = Clinic.objects.get_or_create(pk=1, defaults={"name": "My clinic"})
        entries = [
            ("drug", "Paracetamol 500mg", "Analgesic", "Tablet", 300),
            ("drug", "Amoxicillin 250mg", "Antibiotic", "Capsule", 700),
            ("drug", "Oral rehydration salts", "Rehydration", "Sachet", 1200),
            ("lab_test", "Malaria rapid diagnostic test", "Parasitology", "Test", 5000),
            ("lab_test", "Full blood count", "Haematology", "Test", 15000),
            ("lab_test", "Urinalysis", "Clinical pathology", "Test", 6000),
            ("radiology", "Obstetric ultrasound", "Ultrasound", "Scan", 50000),
            ("radiology", "Chest X-ray", "X-ray", "Image", 35000),
            ("service", "General consultation", "Consultation", "Visit", 20000),
            ("service", "Antenatal review", "Maternal health", "Visit", 15000),
            ("procedure", "Wound dressing", "Minor procedure", "Procedure", 12000),
            ("category", "Outpatient", "Patient category", "Category", 0),
            ("category", "Antenatal", "Patient category", "Category", 0),
            ("family_planning", "Family planning counselling", "Counselling", "Visit", 10000),
        ]
        for kind, name, category, unit, price in entries:
            CatalogItem.objects.get_or_create(clinic=clinic, kind=kind, name=name, defaults={
                "category": category, "unit": unit, "price": Decimal(price),
            })

        ward, _ = Ward.objects.get_or_create(clinic=clinic, name="General Ward", defaults={"description": "General inpatient beds"})
        ward_two, _ = Ward.objects.get_or_create(clinic=clinic, name="Maternity", defaults={"description": "Maternal care beds"})
        for prefix, count, parent in (("G", 6, ward), ("M", 4, ward_two)):
            for number in range(1, count + 1):
                Bed.objects.get_or_create(clinic=clinic, ward=parent, label=f"{prefix}-{number:02d}")
        self.stdout.write(self.style.SUCCESS(f"Clinic setup ready: {CatalogItem.objects.filter(clinic=clinic).count()} catalogue items, {Ward.objects.filter(clinic=clinic).count()} wards, {Bed.objects.filter(clinic=clinic).count()} beds."))
