from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from .tenancy import TenantModel


class Clinic(models.Model):
    name = models.CharField(max_length=140, default="My clinic")
    slug = models.SlugField(max_length=80, unique=True, blank=True)
    is_demo = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    demo_expires_at = models.DateTimeField(null=True, blank=True)
    facility_code = models.CharField(max_length=40, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=240, blank=True)
    reporting_enabled = models.BooleanField(default=False)
    sms_airtime_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    sms_unit_cost = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    sms_sender_name = models.CharField(max_length=32, blank=True)
    daily_staff_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("700.00"))
    wallet_last_billed_on = models.DateField(null=True, blank=True)
    subscription_plan = models.CharField(max_length=24, default="wallet")
    subscription_expires_at = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:60] or "clinic"
            slug = base
            suffix = 2
            while type(self).objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{suffix}"
                suffix += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class StaffProfile(TenantModel):
    ROLE_CHOICES = [(key, label) for key, label in [
        ("administrator", "Administrator"), ("reception", "Reception"),
        ("clinician", "Clinician/Doctor"), ("nurse", "Nurse"), ("lab", "Laboratory"),
        ("radiographer", "Radiographer"), ("pharmacy", "Pharmacy"), ("cashier", "Cashier")]]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_profile")
    role = models.CharField(max_length=24, choices=ROLE_CHOICES, default="reception")
    created_at = models.DateTimeField(default=timezone.now)
    is_demo = models.BooleanField(default=False)


class ClinicRegistrationRequest(models.Model):
    REQUEST_TYPE_CHOICES = [("clinic", "Clinic registration"), ("demo", "Demo access")]
    STATUS_CHOICES = [("pending", "Pending"), ("contacted", "Contacted"), ("approved", "Approved"), ("declined", "Declined")]
    reference = models.CharField(max_length=20, unique=True, blank=True)
    clinic_name = models.CharField(max_length=140)
    contact_name = models.CharField(max_length=160)
    email = models.EmailField()
    phone = models.CharField(max_length=32)
    team_size = models.CharField(max_length=40, blank=True)
    message = models.TextField(blank=True, max_length=1200)
    request_type = models.CharField(max_length=12, choices=REQUEST_TYPE_CHOICES, default="clinic")
    provisioned_clinic = models.ForeignKey(Clinic, null=True, blank=True, on_delete=models.SET_NULL, related_name="demo_requests")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(default=timezone.now)

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and not self.reference:
            self.reference = f"CFREQ-{self.pk:05d}"
            type(self).objects.filter(pk=self.pk).update(reference=self.reference)

    def __str__(self):
        return f"{self.reference or 'New request'} · {self.clinic_name}"


class SMSMessage(TenantModel):
    STATUS_CHOICES = [("queued", "Queued"), ("sent", "Sent"), ("failed", "Failed")]
    recipient = models.CharField(max_length=32)
    body = models.TextField(max_length=1000)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="queued")
    cost = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    provider_reference = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]


class Payer(TenantModel):
    NETWORK_CHOICES = [("MTN", "MTN Mobile Money"), ("AIRTEL", "Airtel Money")]
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    phone = models.CharField(max_length=24)
    network = models.CharField(max_length=12, choices=NETWORK_CHOICES)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["first_name", "last_name"]
        constraints = [models.UniqueConstraint(fields=["clinic", "phone"], name="unique_payer_phone_per_clinic")]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()


class AirtimeTransaction(TenantModel):
    KIND_CHOICES = [("top_up", "Top up"), ("adjustment", "Adjustment"), ("sms_charge", "SMS charge"),
                    ("daily_staff_charge", "Daily staff charge"), ("subscription", "Subscription")]
    kind = models.CharField(max_length=24, choices=KIND_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=240, blank=True)
    payer = models.ForeignKey(Payer, null=True, blank=True, on_delete=models.SET_NULL, related_name="transactions")
    plan_code = models.CharField(max_length=24, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]


class Patient(TenantModel):
    GENDER_CHOICES = [("female", "Female"), ("male", "Male"), ("other", "Other"), ("undisclosed", "Undisclosed")]
    record_number = models.CharField(max_length=24, unique=True, blank=True)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=16, choices=GENDER_CHOICES, default="undisclosed")
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=240, blank=True)
    next_of_kin = models.CharField(max_length=120, blank=True)
    allergies = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        today = timezone.localdate()
        return today.year - self.date_of_birth.year - ((today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day))

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and not self.record_number:
            self.record_number = f"CF-{self.pk:05d}"
            type(self).objects.filter(pk=self.pk).update(record_number=self.record_number)

    def __str__(self):
        return self.full_name


class Appointment(TenantModel):
    STATUS_CHOICES = [("scheduled", "Scheduled"), ("arrived", "Arrived"), ("completed", "Completed"), ("cancelled", "Cancelled"), ("no_show", "No show")]
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="appointments")
    starts_at = models.DateTimeField()
    reason = models.CharField(max_length=180)
    clinician = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="scheduled")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["starts_at"]


class Visit(TenantModel):
    STATUS_CHOICES = [("waiting", "Waiting"), ("triage", "Triage"), ("in_consultation", "In consultation"), ("awaiting_payment", "Awaiting payment"), ("completed", "Completed"), ("cancelled", "Cancelled")]
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="visits")
    appointment = models.OneToOneField(Appointment, null=True, blank=True, on_delete=models.SET_NULL, related_name="visit")
    reason = models.CharField(max_length=180)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="waiting")
    clinician = models.CharField(max_length=120, blank=True)
    arrived_at = models.DateTimeField(default=timezone.now)
    triage_notes = models.TextField(blank=True)
    clinical_notes = models.TextField(blank=True)
    diagnosis = models.CharField(max_length=180, blank=True)
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    pulse_bpm = models.PositiveSmallIntegerField(null=True, blank=True)
    systolic_bp = models.PositiveSmallIntegerField(null=True, blank=True)
    diastolic_bp = models.PositiveSmallIntegerField(null=True, blank=True)
    oxygen_saturation = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["arrived_at"]


class Invoice(TenantModel):
    STATUS_CHOICES = [("unpaid", "Unpaid"), ("part_paid", "Part paid"), ("paid", "Paid"), ("void", "Void")]
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="invoices")
    visit = models.ForeignKey(Visit, null=True, blank=True, on_delete=models.SET_NULL, related_name="invoices")
    invoice_number = models.CharField(max_length=24, unique=True, blank=True)
    description = models.CharField(max_length=180, default="Clinic services")
    amount_due = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unpaid")
    issued_at = models.DateTimeField(default=timezone.now)
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-issued_at"]

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        self.amount_paid = max(Decimal("0"), min(self.amount_paid, self.amount_due))
        self.status = "paid" if self.amount_due > 0 and self.amount_paid >= self.amount_due else ("part_paid" if self.amount_paid > 0 else "unpaid")
        super().save(*args, **kwargs)
        if is_new and not self.invoice_number:
            self.invoice_number = f"INV-{self.pk:05d}"
            type(self).objects.filter(pk=self.pk).update(invoice_number=self.invoice_number)


class Payment(TenantModel):
    METHOD_CHOICES = [("cash", "Cash"), ("mobile_money", "Mobile money"), ("card", "Card"), ("bank", "Bank transfer")]
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default="cash")
    reference = models.CharField(max_length=100, blank=True)
    received_at = models.DateTimeField(default=timezone.now)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)


class InventoryItem(TenantModel):
    sku = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=140)
    category = models.CharField(max_length=80, blank=True)
    strength = models.CharField(max_length=80, blank=True)
    unit = models.CharField(max_length=32, default="units")
    quantity = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    reorder_level = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    expiry_date = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["clinic", "sku"], condition=~models.Q(sku=""), name="unique_inventory_sku_per_clinic")]

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and not self.sku:
            self.sku = f"SKU-{self.pk:05d}"
            type(self).objects.filter(pk=self.pk).update(sku=self.sku)

    @property
    def stock_state(self):
        if self.quantity <= 0:
            return "out_of_stock"
        if self.quantity <= self.reorder_level:
            return "low"
        return "healthy"


class StockMovement(TenantModel):
    KIND_CHOICES = [("received", "Received"), ("dispensed", "Dispensed"), ("adjusted", "Adjusted"), ("expired", "Expired")]
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    quantity_change = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=180, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)


class CatalogItem(TenantModel):
    TYPE_CHOICES = [("drug", "Drug"), ("lab_test", "Lab test"), ("radiology", "Radiology"),
                    ("service", "Service"), ("procedure", "Procedure"),
                    ("category", "Category"), ("family_planning", "Family planning")]
    kind = models.CharField(max_length=24, choices=TYPE_CHOICES)
    name = models.CharField(max_length=140)
    category = models.CharField(max_length=80, blank=True)
    description = models.CharField(max_length=240, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    unit = models.CharField(max_length=32, default="service")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["kind", "name"]
        constraints = [models.UniqueConstraint(fields=["clinic", "kind", "name"], name="unique_catalog_kind_name_per_clinic")]


class Prescription(TenantModel):
    STATUS_CHOICES = [("draft", "Draft"), ("issued", "Issued"), ("dispensed", "Dispensed"), ("cancelled", "Cancelled")]
    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, related_name="prescriptions")
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="prescriptions")
    clinician = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="issued")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class PrescriptionLine(TenantModel):
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="items")
    medicine_name = models.CharField(max_length=140)
    dosage = models.CharField(max_length=100, blank=True)
    frequency = models.CharField(max_length=100, blank=True)
    duration = models.CharField(max_length=60, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1"))
    unit = models.CharField(max_length=32, default="units")
    directions = models.CharField(max_length=240, blank=True)


class ClinicalOrder(TenantModel):
    TYPE_CHOICES = [("lab", "Laboratory"), ("radiology", "Radiology")]
    STATUS_CHOICES = [("ordered", "Ordered"), ("collected", "Sample collected"),
                      ("in_progress", "In progress"), ("result_ready", "Result ready"),
                      ("completed", "Completed"), ("cancelled", "Cancelled")]
    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, related_name="clinical_orders")
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="clinical_orders")
    order_type = models.CharField(max_length=16, choices=TYPE_CHOICES)
    test_name = models.CharField(max_length=140)
    details = models.CharField(max_length=240, blank=True)
    result = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="ordered")
    ordered_by = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Ward(TenantModel):
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=240, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["clinic", "name"], name="unique_ward_name_per_clinic")]


class Bed(TenantModel):
    STATUS_CHOICES = [("available", "Available"), ("occupied", "Occupied"),
                      ("maintenance", "Maintenance"), ("reserved", "Reserved")]
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="beds")
    label = models.CharField(max_length=32)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="available")
    patient = models.ForeignKey(Patient, null=True, blank=True, on_delete=models.PROTECT, related_name="bed_stays")
    notes = models.CharField(max_length=240, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["ward__name", "label"]
        constraints = [models.UniqueConstraint(fields=["ward", "label"], name="unique_bed_label_per_ward")]
