from django.contrib import admin
from .models import Appointment, Clinic, ClinicRegistrationRequest, InventoryItem, Invoice, Patient, Payment, StockMovement, Visit


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("record_number", "first_name", "last_name", "phone", "created_at")
    search_fields = ("record_number", "first_name", "last_name", "phone")
    readonly_fields = ("record_number", "created_at", "updated_at")


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("patient", "starts_at", "reason", "clinician", "status")
    list_filter = ("status", "starts_at")
    search_fields = ("patient__first_name", "patient__last_name", "reason")


@admin.register(Visit)
class VisitAdmin(admin.ModelAdmin):
    list_display = ("patient", "arrived_at", "reason", "clinician", "status")
    list_filter = ("status", "arrived_at")
    search_fields = ("patient__first_name", "patient__last_name", "reason")


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "patient", "amount_due", "amount_paid", "status", "issued_at")
    list_filter = ("status", "issued_at")
    search_fields = ("invoice_number", "patient__first_name", "patient__last_name")


admin.site.register([Clinic, Payment, InventoryItem, StockMovement])


@admin.register(ClinicRegistrationRequest)
class ClinicRegistrationRequestAdmin(admin.ModelAdmin):
    list_display = ("reference", "clinic_name", "contact_name", "email", "phone", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("reference", "clinic_name", "contact_name", "email", "phone")
    readonly_fields = ("reference", "created_at")
