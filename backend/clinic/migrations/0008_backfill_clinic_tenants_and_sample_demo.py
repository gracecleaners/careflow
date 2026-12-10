from datetime import timedelta

from django.db import migrations
from django.utils import timezone


def attach_clinic_data(apps, schema_editor):
    db = schema_editor.connection.alias
    Clinic = apps.get_model("clinic", "Clinic")
    User = apps.get_model("auth", "User")
    StaffProfile = apps.get_model("clinic", "StaffProfile")
    default, _ = Clinic.objects.using(db).get_or_create(
        pk=1, defaults={"name": "My clinic", "slug": "my-clinic"})
    if not default.slug:
        default.slug = "my-clinic"
        default.save(using=db, update_fields=["slug"])

    demo, _ = Clinic.objects.using(db).get_or_create(
        slug="careflow-demo", defaults={"name": "Careflow Demo Clinic", "is_demo": True, "active": True})
    demo.is_demo = True
    demo.active = True
    demo.save(using=db, update_fields=["is_demo", "active"])

    for model_name in ("AirtimeTransaction", "Appointment", "Bed", "CatalogItem", "ClinicalOrder",
                       "InventoryItem", "Invoice", "Patient", "Payer", "Payment", "Prescription",
                       "PrescriptionLine", "SMSMessage", "StockMovement", "Visit", "Ward"):
        apps.get_model("clinic", model_name).objects.using(db).filter(clinic__isnull=True).update(clinic_id=default.pk)
    StaffProfile.objects.using(db).filter(clinic__isnull=True).update(clinic_id=default.pk)
    User.objects.using(db).filter(is_superuser=False, is_staff=True).update(is_staff=False)

    user, _ = User.objects.using(db).get_or_create(
        username="careflow-sample-demo", defaults={"first_name": "Careflow", "last_name": "Demo", "password": "!"})
    profile, _ = StaffProfile.objects.using(db).get_or_create(
        user_id=user.pk, defaults={"role": "administrator", "is_demo": True, "clinic_id": demo.pk})
    StaffProfile.objects.using(db).filter(pk=profile.pk).update(clinic_id=demo.pk, is_demo=True, role="administrator")

    Patient = apps.get_model("clinic", "Patient")
    Visit = apps.get_model("clinic", "Visit")
    Appointment = apps.get_model("clinic", "Appointment")
    InventoryItem = apps.get_model("clinic", "InventoryItem")
    today = timezone.localdate()
    sample_people = [
        ("Demo", "Joyce", "Nakato", "female", "CF-DEMO-001"),
        ("Demo", "Peter", "Kato", "male", "CF-DEMO-002"),
        ("Demo", "Grace", "Mugisha", "female", "CF-DEMO-003"),
        ("Demo", "David", "Muwonge", "male", "CF-DEMO-004"),
    ]
    patients = []
    for prefix, first, last, gender, record_number in sample_people:
        patient, _ = Patient.objects.using(db).get_or_create(record_number=record_number, defaults={
            "clinic_id": demo.pk, "first_name": first, "last_name": last, "gender": gender,
            "phone": f"+256 700 99{record_number[-3:]}", "notes": "Fictional demonstration record."})
        patients.append(patient)
    for index, patient in enumerate(patients[:3]):
        Visit.objects.using(db).get_or_create(patient_id=patient.pk, reason=f"Demo visit {index + 1}", defaults={
            "clinic_id": demo.pk, "status": "waiting" if index == 0 else "completed",
            "clinician": "Dr. Sample", "clinical_notes": "Fictional demo encounter."})
    for index, patient in enumerate(patients[1:]):
        Appointment.objects.using(db).get_or_create(patient_id=patient.pk, reason="Demo follow-up", defaults={
            "clinic_id": demo.pk, "starts_at": timezone.now() + timedelta(days=index + 1), "clinician": "Dr. Sample"})
    for index, name in enumerate(("Demo antimalarial", "Demo antibiotic", "Demo diagnostic test"), 1):
        InventoryItem.objects.using(db).get_or_create(sku=f"CF-DEMO-SKU-{index:03d}", defaults={
            "clinic_id": demo.pk, "name": name, "category": "Demonstration", "unit": "units",
            "quantity": 20, "reorder_level": 5, "unit_cost": 0})


class Migration(migrations.Migration):
    dependencies = [("clinic", "0007_airtimetransaction_clinic_appointment_clinic_and_more")]
    operations = [migrations.RunPython(attach_clinic_data, migrations.RunPython.noop)]
