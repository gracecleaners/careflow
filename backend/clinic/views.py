import json
import secrets
from django.conf import settings
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Sum, F, Count, Q
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from .models import (AirtimeTransaction, Appointment, Bed, CatalogItem, Clinic, ClinicRegistrationRequest, ClinicalOrder, InventoryItem, Payer,
                     Invoice, Patient, Payment, Prescription, PrescriptionLine,
                     SMSMessage, StaffProfile, StockMovement, Visit, Ward)


def body_json(request):
    try:
        return json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Request body must be valid JSON.")


def fail(message, status=400):
    return JsonResponse({"error": message}, status=status)


def request_clinic(request):
    clinic = getattr(request, "careflow_clinic", None)
    if clinic:
        return clinic
    try:
        return request.user.staff_profile.clinic
    except StaffProfile.DoesNotExist:
        return None


def api_user(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return fail("Sign in is required.", 401)
        owner_workspace = request.user.is_superuser and request_clinic(request) is not None
        if request.user.is_superuser and not owner_workspace:
            return fail("Select a clinic workspace from the software owner portal.", 403)
        if request.user.is_staff and not request.user.is_superuser:
            return fail("Django staff accounts must use the software owner portal.", 403)
        if not owner_workspace:
            try:
                clinic = request_clinic(request)
                if not clinic or not clinic.active or (clinic.is_demo and clinic.demo_expires_at and clinic.demo_expires_at <= timezone.now()):
                    return fail("This account is not assigned to an active clinic.", 403)
            except StaffProfile.DoesNotExist:
                return fail("This account is not assigned to a clinic.", 403)
        role = staff_role(request.user)
        if role not in ROLE_ACCESS.get(view.__name__, {"administrator"}):
            return fail("Your staff role does not have access to this section.", 403)
        return view(request, *args, **kwargs)
    return wrapped


ROLE_ACCESS = {
    "auth_logout": {"administrator", "reception", "clinician", "nurse", "lab", "radiographer", "pharmacy", "cashier"},
    "dashboard": {"administrator", "reception", "clinician", "nurse", "lab", "radiographer", "pharmacy", "cashier"},
    "patients": {"administrator", "reception", "clinician", "nurse", "lab", "radiographer", "pharmacy", "cashier"},
    "patient_detail": {"administrator", "reception", "clinician", "nurse", "lab", "radiographer", "pharmacy", "cashier"},
    "appointments": {"administrator", "reception", "clinician", "nurse"},
    "appointment_detail": {"administrator", "reception", "clinician", "nurse"},
    "visits": {"administrator", "reception", "clinician", "nurse", "cashier"},
    "visit_detail": {"administrator", "reception", "clinician", "nurse", "cashier"},
    "billing": {"administrator", "cashier"}, "record_payment": {"administrator", "cashier"},
    "inventory": {"administrator", "pharmacy"}, "inventory_detail": {"administrator", "pharmacy"},
    "stock_movement": {"administrator", "pharmacy"},
    "report_summary": {"administrator", "clinician", "cashier"},
    "performance_report": {"administrator", "clinician"},
    "financial_history": {"administrator", "cashier"},
    "clinic_settings": {"administrator", "reception", "clinician", "nurse", "lab", "radiographer", "pharmacy", "cashier"},
    "catalog": {"administrator", "pharmacy"}, "catalog_detail": {"administrator", "pharmacy"},
    "prescriptions": {"administrator", "clinician", "pharmacy"},
    "prescription_detail": {"administrator", "clinician", "pharmacy"},
    "clinical_orders": {"administrator", "clinician", "nurse", "lab", "radiographer"},
    "clinical_order_detail": {"administrator", "clinician", "nurse", "lab", "radiographer"},
    "wards": {"administrator", "clinician", "nurse"}, "beds": {"administrator", "clinician", "nurse"},
    "bed_detail": {"administrator", "clinician", "nurse"},
    "staff_accounts": {"administrator"}, "communications": {"administrator", "reception", "cashier"},
}


def staff_role(user):
    if user.is_superuser or user.is_staff:
        return "administrator"
    try:
        return user.staff_profile.role
    except StaffProfile.DoesNotExist:
        return "reception"


def platform_owner(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_superuser:
            return fail("Software owner access is required.", 403)
        return view(request, *args, **kwargs)
    return wrapped


def decimal_value(value, field, minimum=Decimal("0")):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError):
        raise ValueError(f"{field} must be a number.")
    if not result.is_finite() or result < minimum:
        raise ValueError(f"{field} must be at least {minimum}.")
    return result


def parse_date(value, field):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        raise ValueError(f"{field} must use YYYY-MM-DD format.")


def parse_datetime(value, field):
    if not value:
        raise ValueError(f"{field} is required.")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        raise ValueError(f"{field} must be an ISO date and time.")
    if timezone.is_naive(result):
        result = timezone.make_aware(result, timezone.get_current_timezone())
    return result


def patient_dict(patient):
    return {"id": patient.id, "record_number": patient.record_number, "first_name": patient.first_name,
            "last_name": patient.last_name, "full_name": patient.full_name, "age": patient.age,
            "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
            "gender": patient.gender, "phone": patient.phone, "email": patient.email,
            "address": patient.address, "next_of_kin": patient.next_of_kin,
            "allergies": patient.allergies, "notes": patient.notes,
            "created_at": patient.created_at.isoformat()}


def visit_dict(visit):
    return {"id": visit.id, "patient": patient_dict(visit.patient), "patient_id": visit.patient_id,
            "reason": visit.reason, "status": visit.status, "clinician": visit.clinician,
            "arrived_at": visit.arrived_at.isoformat(), "triage_notes": visit.triage_notes,
            "clinical_notes": visit.clinical_notes, "diagnosis": visit.diagnosis,
            "vitals": {"temperature_c": str(visit.temperature_c) if visit.temperature_c is not None else None,
                       "weight_kg": str(visit.weight_kg) if visit.weight_kg is not None else None,
                       "pulse_bpm": visit.pulse_bpm, "systolic_bp": visit.systolic_bp,
                       "diastolic_bp": visit.diastolic_bp, "oxygen_saturation": visit.oxygen_saturation}}


def appointment_dict(appointment):
    return {"id": appointment.id, "patient": patient_dict(appointment.patient),
            "patient_id": appointment.patient_id, "starts_at": appointment.starts_at.isoformat(),
            "reason": appointment.reason, "clinician": appointment.clinician,
            "status": appointment.status, "notes": appointment.notes}


def invoice_dict(invoice):
    return {"id": invoice.id, "invoice_number": invoice.invoice_number,
            "patient": patient_dict(invoice.patient), "patient_id": invoice.patient_id,
            "visit_id": invoice.visit_id, "description": invoice.description,
            "amount_due": str(invoice.amount_due), "amount_paid": str(invoice.amount_paid),
            "balance": str(invoice.amount_due - invoice.amount_paid), "status": invoice.status,
            "issued_at": invoice.issued_at.isoformat(),
            "payments": [{"id": p.id, "amount": str(p.amount), "method": p.method,
                          "reference": p.reference, "received_at": p.received_at.isoformat()}
                         for p in invoice.payments.all()]}


def inventory_dict(item):
    return {"id": item.id, "sku": item.sku, "name": item.name, "category": item.category,
            "strength": item.strength, "unit": item.unit, "quantity": str(item.quantity),
            "reorder_level": str(item.reorder_level), "unit_cost": str(item.unit_cost),
            "expiry_date": item.expiry_date.isoformat() if item.expiry_date else None,
            "stock_state": item.stock_state}


def prescription_dict(prescription):
    return {"id": prescription.id, "visit_id": prescription.visit_id,
            "patient": patient_dict(prescription.patient), "clinician": prescription.clinician,
            "status": prescription.status, "notes": prescription.notes,
            "created_at": prescription.created_at.isoformat(),
            "items": [{"id": line.id, "medicine_name": line.medicine_name, "dosage": line.dosage,
                       "frequency": line.frequency, "duration": line.duration,
                       "quantity": str(line.quantity), "unit": line.unit, "directions": line.directions}
                      for line in prescription.items.all()]}


def clinical_order_dict(order):
    return {"id": order.id, "visit_id": order.visit_id, "patient": patient_dict(order.patient),
            "order_type": order.order_type, "test_name": order.test_name, "details": order.details,
            "result": order.result, "status": order.status, "ordered_by": order.ordered_by,
            "created_at": order.created_at.isoformat(),
            "completed_at": order.completed_at.isoformat() if order.completed_at else None}


@ensure_csrf_cookie
@require_http_methods(["GET"])
def csrf_token(request):
    return JsonResponse({"csrfToken": get_token(request)})


@require_http_methods(["GET"])
def auth_session(request):
    if not request.user.is_authenticated:
        return fail("Sign in is required.", 401)
    if request.user.is_superuser:
        clinic = request_clinic(request)
        if not clinic:
            return fail("Select a clinic workspace from the software owner portal.", 403)
        return JsonResponse({"user": {"id": request.user.id, "username": request.user.username,
            "name": request.user.get_full_name() or "Software owner", "is_staff": True,
            "role": "administrator", "demo": False, "owner_mode": True,
            "clinic_slug": clinic.slug, "clinic_name": clinic.name}, "account_type": "owner-workspace"})
    if request.user.is_staff:
        return fail("Django staff accounts must use the owner portal.", 403)
    try:
        clinic = request.user.staff_profile.clinic
    except StaffProfile.DoesNotExist:
        return fail("This account is not assigned to a clinic.", 403)
    if not clinic.active or (clinic.is_demo and clinic.demo_expires_at and clinic.demo_expires_at <= timezone.now()):
        return fail("This clinic workspace is inactive.", 403)
    return JsonResponse({"user": {"id": request.user.id, "username": request.user.get_username(),
                                   "name": request.user.get_full_name() or request.user.get_username(),
                                   "is_staff": request.user.is_staff, "role": staff_role(request.user),
                                   "demo": bool(request.session.get("careflow_demo")),
                                   "clinic_slug": clinic.slug, "clinic_name": clinic.name}, "account_type": "clinic"})


@require_http_methods(["POST"])
def auth_demo(request):
    return fail("Shared demo sign-in is disabled. Use the credentials provided for your dedicated demo workspace.", 410)


@require_http_methods(["GET"])
def demo_clinics(request):
    clinics = Clinic.objects.filter(is_demo=True, active=True).order_by("name")
    return JsonResponse({"results": [{"slug": clinic.slug, "name": clinic.name} for clinic in clinics
        if not clinic.demo_expires_at or clinic.demo_expires_at > timezone.now()]})


@require_http_methods(["GET"])
def public_clinic(request, slug):
    clinic = Clinic.objects.filter(slug=slug, active=True).first()
    if not clinic:
        return fail("Clinic login page not found.", 404)
    return JsonResponse({"name": clinic.name, "slug": clinic.slug, "facility_code": clinic.facility_code, "is_demo": clinic.is_demo})


@require_http_methods(["POST"])
def clinic_registration(request):
    try:
        data = body_json(request)
        fields = {key: str(data.get(key, "")).strip() for key in ("clinic_name", "contact_name", "email", "phone", "team_size", "message")}
        request_type = str(data.get("request_type", "clinic")).strip()
        if request_type not in dict(ClinicRegistrationRequest.REQUEST_TYPE_CHOICES):
            return fail("Choose clinic registration or demo access.")
        if not all(fields[key] for key in ("clinic_name", "contact_name", "email", "phone")):
            return fail("Clinic name, contact name, email and phone are required.")
        if len(fields["clinic_name"]) > 140 or len(fields["contact_name"]) > 160 or len(fields["phone"]) > 32 or len(fields["message"]) > 1200:
            return fail("One or more fields are too long.")
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError
        try:
            validate_email(fields["email"])
        except ValidationError:
            return fail("Enter a valid email address.")
        registration = ClinicRegistrationRequest.objects.create(**fields, request_type=request_type)
        return JsonResponse({"ok": True, "reference": registration.reference}, status=201)
    except ValueError as error:
        return fail(str(error))


@require_http_methods(["POST"])
def owner_login(request):
    try:
        data = body_json(request)
    except ValueError as error:
        return fail(str(error))
    user = authenticate(request, username=str(data.get("username", "")).strip(), password=data.get("password", ""))
    if not user or not user.is_superuser:
        return fail("The owner username or password is incorrect.", 400)
    login(request, user)
    request.session["careflow_owner"] = True
    return JsonResponse({"ok": True})


@require_http_methods(["GET"])
def owner_session(request):
    if not request.user.is_authenticated or not request.user.is_superuser:
        return fail("Software owner sign-in is required.", 401)
    return JsonResponse({"user": {"id": request.user.id, "username": request.user.username,
                                    "name": request.user.get_full_name() or request.user.username},
                         "account_type": "owner"})


@require_http_methods(["POST"])
@platform_owner
def owner_logout(request):
    logout(request)
    return JsonResponse({"ok": True})


@require_http_methods(["GET", "POST"])
@platform_owner
def owner_clinics(request):
    if request.method == "GET":
        return JsonResponse({"results": [{"id": clinic.id, "name": clinic.name, "slug": clinic.slug,
            "facility_code": clinic.facility_code, "active": clinic.active, "is_demo": clinic.is_demo,
            "demo_expires_at": clinic.demo_expires_at.isoformat() if clinic.demo_expires_at else None,
            "created_at": clinic.updated_at.isoformat(),
            "staff_count": StaffProfile.objects.filter(clinic=clinic, user__is_superuser=False).count()}
            for clinic in Clinic.objects.all().order_by("name")]})
    try:
        data = body_json(request)
        name = str(data.get("name", "")).strip()
        if not name:
            return fail("Clinic name is required.")
        is_demo = bool(data.get("is_demo", False))
        clinic = Clinic(name=name[:140], facility_code=str(data.get("facility_code", "")).strip()[:40],
                        phone=str(data.get("phone", "")).strip()[:32], email=str(data.get("email", "")).strip()[:254],
                        address=str(data.get("address", "")).strip()[:240], is_demo=is_demo)
        if data.get("slug"):
            from django.utils.text import slugify
            clinic.slug = slugify(str(data["slug"]))[:80]
            if not clinic.slug:
                return fail("Enter a valid clinic login slug.")
            if Clinic.objects.filter(slug=clinic.slug).exists():
                return fail("That clinic login slug is already in use.")
        clinic.save()
        username = str(data.get("username", "")).strip() or (f"demo_{clinic.slug}" if is_demo else f"admin_{clinic.slug}")
        User = get_user_model()
        if User.objects.filter(username__iexact=username).exists():
            clinic.delete()
            return fail("That username is already in use.")
        password = "" if is_demo else (str(data.get("password", "")) or secrets.token_urlsafe(12))
        if not is_demo and len(password) < 10:
            clinic.delete()
            return fail("Use an administrator password with at least 10 characters.")
        admin = User.objects.create_user(username=username, password=password or None,
            first_name=str(data.get("admin_first_name", "Clinic")).strip()[:150],
            last_name=str(data.get("admin_last_name", "Administrator")).strip()[:150],
            email=str(data.get("admin_email", clinic.email)).strip()[:254], is_active=True)
        if is_demo:
            admin.set_unusable_password()
            admin.save(update_fields=["password"])
        StaffProfile.objects.create(user=admin, clinic=clinic, role="administrator", is_demo=is_demo)
        return JsonResponse({"clinic": {"id": clinic.id, "name": clinic.name, "slug": clinic.slug,
            "is_demo": clinic.is_demo}, "administrator": {"username": username,
            "password": password or None, "clinic_login": f"/clinic/{clinic.slug}/login"}}, status=201)
    except ValueError as error:
        return fail(str(error))


@require_http_methods(["PATCH"])
@platform_owner
def owner_clinic_detail(request, clinic_id):
    try:
        clinic = Clinic.objects.get(pk=clinic_id)
    except Clinic.DoesNotExist:
        return fail("Clinic workspace not found.", 404)
    try:
        data = body_json(request)
        if "active" in data:
            clinic.active = bool(data["active"])
        if "demo_expires_at" in data:
            value = str(data["demo_expires_at"]).strip()
            clinic.demo_expires_at = datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
        clinic.save()
        return JsonResponse({"ok": True, "active": clinic.active,
            "demo_expires_at": clinic.demo_expires_at.isoformat() if clinic.demo_expires_at else None})
    except ValueError as error:
        return fail(str(error))


@require_http_methods(["POST"])
@platform_owner
def owner_add_clinic_admin(request, clinic_id):
    try:
        clinic = Clinic.objects.get(pk=clinic_id, is_demo=False)
    except Clinic.DoesNotExist:
        return fail("Clinic workspace not found.", 404)
    try:
        data = body_json(request)
        User = get_user_model()
        username = str(data.get("username", "")).strip() or f"admin_{clinic.slug}_{secrets.token_hex(2)}"
        if User.objects.filter(username__iexact=username).exists():
            return fail("That username is already in use.")
        password = str(data.get("password", "")) or secrets.token_urlsafe(12)
        if len(password) < 10:
            return fail("Use an administrator password with at least 10 characters.")
        user = User.objects.create_user(username=username, password=password,
            first_name=str(data.get("first_name", "Clinic")).strip()[:150],
            last_name=str(data.get("last_name", "Administrator")).strip()[:150],
            email=str(data.get("email", "")).strip()[:254], is_active=True)
        StaffProfile.objects.create(user=user, clinic=clinic, role="administrator")
        return JsonResponse({"administrator": {"username": username, "password": password,
            "clinic_login": f"/clinic/{clinic.slug}/login"}}, status=201)
    except ValueError as error:
        return fail(str(error))


@require_http_methods(["GET", "PATCH"])
@platform_owner
def owner_users(request, user_id=None):
    if request.method == "PATCH":
        User = get_user_model()
        try:
            user = User.objects.get(pk=user_id, is_superuser=False)
            profile = StaffProfile.objects.get(user=user)
        except (User.DoesNotExist, StaffProfile.DoesNotExist):
            return fail("Clinic user not found.", 404)
        try:
            data = body_json(request)
            if "active" in data:
                user.is_active = bool(data["active"])
                user.save(update_fields=["is_active"])
            if "role" in data:
                role = str(data["role"])
                if role not in dict(StaffProfile.ROLE_CHOICES):
                    return fail("Choose a valid clinic role.")
                profile.role = role
                profile.save(update_fields=["role"])
            if "clinic_id" in data:
                clinic = Clinic.objects.filter(pk=data["clinic_id"]).first()
                if not clinic:
                    return fail("Clinic not found.", 404)
                profile.clinic = clinic
                profile.save(update_fields=["clinic"])
            return JsonResponse({"ok": True})
        except ValueError as error:
            return fail(str(error))
    profiles = StaffProfile.objects.select_related("user", "clinic").filter(user__is_superuser=False).order_by("clinic__name", "user__username")
    return JsonResponse({"results": [{"id": profile.user_id, "username": profile.user.username,
        "name": profile.user.get_full_name() or profile.user.username, "email": profile.user.email,
        "role": profile.role, "active": profile.user.is_active, "is_demo": profile.is_demo,
        "clinic": profile.clinic.name if profile.clinic_id else "Unassigned",
        "clinic_slug": profile.clinic.slug if profile.clinic_id else ""} for profile in profiles]})


@require_http_methods(["GET", "POST"])
@platform_owner
def owner_demo_accounts(request):
    if request.method == "GET":
        profiles = StaffProfile.objects.select_related("user", "clinic").filter(is_demo=True).order_by("clinic__name", "user__username")
        return JsonResponse({"results": [{"id": profile.user_id, "username": profile.user.username,
            "name": profile.user.get_full_name() or profile.user.username, "active": profile.user.is_active,
            "clinic_name": profile.clinic.name, "clinic_slug": profile.clinic.slug, "clinic_id": profile.clinic_id}
            for profile in profiles]})
    try:
        data = body_json(request)
        account, clinic = create_demo_environment(data)
        return JsonResponse({"account": {**account, "clinic_name": clinic.name,
            "clinic_login": f"/clinic/{clinic.slug}/login"}}, status=201)
    except ValueError as error:
        return fail(str(error))


def create_demo_environment(data):
    """Create one isolated demo tenant and seed it with the shared fictional baseline."""
    User = get_user_model()
    clinic_name = str(data.get("demo_clinic_name") or data.get("clinic_name") or "Careflow Demo").strip()[:140]
    if not clinic_name:
        clinic_name = "Careflow Demo"
    username = str(data.get("username", "")).strip() or f"demo_{secrets.token_hex(4)}"
    if User.objects.filter(username__iexact=username).exists():
        raise ValueError("That username is already in use.")
    password = str(data.get("password", "")) or secrets.token_urlsafe(12)
    if len(password) < 10:
        raise ValueError("Use a demo password with at least 10 characters.")
    with transaction.atomic():
        clinic = Clinic.objects.create(name=clinic_name, is_demo=True, active=True,
            address=str(data.get("address", "Kampala, Uganda"))[:240],
            demo_expires_at=timezone.now() + timedelta(days=14))
        user = User.objects.create_user(username=username, password=password,
            first_name=str(data.get("first_name", "Demo")).strip()[:150] or "Demo",
            last_name=str(data.get("last_name", "User")).strip()[:150] or "User",
            email=str(data.get("email", "")).strip()[:254], is_active=True)
        StaffProfile.objects.create(user=user, clinic=clinic, role="administrator", is_demo=True)
        today = timezone.localdate()
        patient_rows = [("Joyce", "Nakato", "female", 34), ("Peter", "Kato", "male", 52),
            ("Grace", "Mugisha", "female", 27), ("David", "Muwonge", "male", 8),
            ("Ruth", "Mbabazi", "female", 41), ("Sarah", "Atim", "female", 29)]
        patients = [Patient.objects.create(clinic=clinic, first_name=first, last_name=last,
            gender=gender, date_of_birth=today.replace(year=today.year-age),
            phone=f"+256 700 00{clinic.pk:03d}{index:02d}", notes="Fictional demo record.")
            for index, (first, last, gender, age) in enumerate(patient_rows, 1)]
        reasons = ["Antenatal follow-up", "General consultation", "Malaria symptoms", "Fever · Pediatrics"]
        visits = []
        for index, patient in enumerate(patients[:4]):
            visit = Visit.objects.create(clinic=clinic, patient=patient, reason=reasons[index],
                status="waiting" if index % 2 else "in_consultation", clinician="Dr. Sample")
            visits.append(visit)
            Appointment.objects.create(clinic=clinic, patient=patient,
                starts_at=timezone.now() + timedelta(hours=index + 1), reason=reasons[index],
                clinician="Dr. Sample", status="scheduled")
        visits[0].diagnosis = "Routine follow-up"
        visits[0].save(update_fields=["diagnosis"])
        for name, category, strength, unit, quantity, reorder, cost in [
            ("Artemether / Lumefantrine", "Antimalarial", "20/120mg", "packs", 12, 5, 8500),
            ("Amoxicillin", "Antibiotic", "250mg capsules", "packs", 18, 8, 7000),
            ("Paracetamol syrup", "Analgesic", "120mg / 5ml", "bottles", 46, 10, 4500),
            ("Oral rehydration salts", "Rehydration", "ORS sachet", "sachets", 90, 20, 1200)]:
            InventoryItem.objects.create(clinic=clinic, name=name, category=category, strength=strength,
                unit=unit, quantity=Decimal(quantity), reorder_level=Decimal(reorder), unit_cost=Decimal(cost))
        invoice = Invoice.objects.create(clinic=clinic, patient=patients[0], visit=visits[0],
            description="Consultation + follow-up", amount_due=Decimal("45000"), amount_paid=Decimal("45000"))
        Payment.objects.create(clinic=clinic, invoice=invoice, amount=Decimal("45000"), method="mobile_money", reference="DEMO-001")
    return {"id": user.id, "username": username, "password": password}, clinic


def create_registered_clinic(item, data):
    """Provision a clinic registration and its first administrator atomically."""
    User = get_user_model()
    clinic_name = str(item.clinic_name).strip()[:140]
    base_username = str(data.get("username", "")).strip() or f"admin_{secrets.token_hex(4)}"
    username = base_username
    if User.objects.filter(username__iexact=username).exists():
        raise ValueError("That username is already in use.")
    password = str(data.get("password", "")) or secrets.token_urlsafe(12)
    if len(password) < 10:
        raise ValueError("Use an administrator password with at least 10 characters.")
    names = item.contact_name.split()
    with transaction.atomic():
        clinic = Clinic.objects.create(name=clinic_name, email=item.email, phone=item.phone, active=True)
        user = User.objects.create_user(username=username, password=password,
            first_name=(names[0] if names else "Clinic")[:150],
            last_name=(" ".join(names[1:]) or "Administrator")[:150],
            email=item.email, is_active=True)
        StaffProfile.objects.create(user=user, clinic=clinic, role="administrator")
        item.provisioned_clinic = clinic
        item.status = "approved"
        item.save(update_fields=["provisioned_clinic", "status"])
    return {"id": user.id, "username": username, "password": password}, clinic


def send_brevo_transactional_email(recipient, recipient_name, subject, text_content):
    """Send a transactional message through Brevo's HTTPS API (Render Free compatible)."""
    if not (settings.CAREFLOW_BREVO_API_KEY and settings.DEFAULT_FROM_EMAIL):
        return False
    payload = json.dumps({
        "sender": {"name": "Careflow", "email": settings.DEFAULT_FROM_EMAIL},
        "to": [{"email": recipient, "name": recipient_name}],
        "subject": subject,
        "textContent": text_content,
    }).encode("utf-8")
    req = Request("https://api.brevo.com/v3/smtp/email", data=payload, method="POST", headers={
        "accept": "application/json", "api-key": settings.CAREFLOW_BREVO_API_KEY,
        "content-type": "application/json",
    })
    try:
        with urlopen(req, timeout=15) as response:
            return 200 <= response.status < 300
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return False


@require_http_methods(["GET", "PATCH"])
@platform_owner
def owner_registrations(request):
    if request.method == "GET":
        return JsonResponse({"results": [{"id": item.id, "reference": item.reference,
            "clinic_name": item.clinic_name, "contact_name": item.contact_name, "email": item.email,
            "phone": item.phone, "team_size": item.team_size, "message": item.message,
            "request_type": item.request_type, "status": item.status,
            "provisioned_clinic_id": item.provisioned_clinic_id,
            "provisioned_clinic_name": item.provisioned_clinic.name if item.provisioned_clinic_id else "",
            "provisioned_clinic_slug": item.provisioned_clinic.slug if item.provisioned_clinic_id else "",
            "created_at": item.created_at.isoformat()}
            for item in ClinicRegistrationRequest.objects.all()]})
    try:
        data = body_json(request)
        item = ClinicRegistrationRequest.objects.get(pk=data.get("id"))
        if data.get("provision_demo") or data.get("provision_clinic"):
            is_demo_request = bool(data.get("provision_demo"))
            expected_type = "demo" if is_demo_request else "clinic"
            if item.request_type != expected_type:
                return fail("This request type cannot be provisioned with that action.")
            if item.provisioned_clinic_id:
                return fail("This request already has a clinic workspace.", 409)
            try:
                if is_demo_request:
                    account, clinic = create_demo_environment({**data, "demo_clinic_name": item.clinic_name,
                        "email": item.email, "first_name": item.contact_name.split(" ")[0],
                        "last_name": " ".join(item.contact_name.split(" ")[1:]) or "Demo"})
                    item.provisioned_clinic = clinic
                    item.status = "approved"
                    item.save(update_fields=["provisioned_clinic", "status"])
                else:
                    account, clinic = create_registered_clinic(item, data)
            except ValueError as error:
                return fail(str(error))
            public_base = settings.CAREFLOW_PUBLIC_URL or f"{request.scheme}://{request.get_host()}"
            login_url = f"{public_base}/clinic/{clinic.slug}/login"
            credentials_sent = False
            workspace_kind = "demo workspace" if is_demo_request else "clinic workspace"
            email_subject = f"Your Careflow clinic access · {item.clinic_name}"
            email_text = (f"Hello {item.contact_name},\n\nYour Careflow {workspace_kind} is ready. "
                + ("It starts with fictional sample records and is isolated from other demo accounts. "
                   "Changes stay in your workspace.\n\n" if is_demo_request else "Your clinic administrator account is ready.\n\n")
                + f"Clinic login: {login_url}\nUsername: {account['username']}\nPassword: {account['password']}\n\n"
                + "Please keep these credentials private.")
            if settings.CAREFLOW_EMAIL_PROVIDER == "brevo":
                credentials_sent = send_brevo_transactional_email(item.email, item.contact_name, email_subject, email_text)
            elif settings.EMAIL_HOST and settings.DEFAULT_FROM_EMAIL and settings.EMAIL_HOST_PASSWORD:
                credentials_sent = bool(send_mail(
                    subject=email_subject, message=email_text,
                    from_email=settings.DEFAULT_FROM_EMAIL, recipient_list=[item.email], fail_silently=True))
            return JsonResponse({"ok": True, "status": item.status, "account": {**account,
                "clinic_name": clinic.name, "clinic_login": login_url,
                "request_reference": item.reference, "email": item.email,
                "credentials_sent": credentials_sent}})
        status = str(data.get("status", item.status))
        if status not in dict(ClinicRegistrationRequest.STATUS_CHOICES):
            return fail("Choose a valid registration status.")
        if status == "approved" and not item.provisioned_clinic_id:
            return fail("Provision the clinic workspace and administrator to approve this request.")
        item.status = status
        item.save(update_fields=["status"])
        return JsonResponse({"ok": True, "status": item.status})
    except ClinicRegistrationRequest.DoesNotExist:
        return fail("Registration request not found.", 404)
    except ValueError as error:
        return fail(str(error))


@require_http_methods(["POST"])
def auth_login(request):
    try:
        data = body_json(request)
    except ValueError as error:
        return fail(str(error))
    user = authenticate(request, username=str(data.get("username", "")).strip(), password=data.get("password", ""))
    if user is None:
        return fail("The username or password is incorrect.", 400)
    if user.is_superuser or user.is_staff or not hasattr(user, "staff_profile") or not user.staff_profile.clinic_id:
        return fail("Use the correct clinic login page and clinic account.", 403)
    if not user.staff_profile.clinic.active or (user.staff_profile.clinic.is_demo and user.staff_profile.clinic.demo_expires_at and user.staff_profile.clinic.demo_expires_at <= timezone.now()):
        return fail("This clinic workspace is inactive.", 403)
    clinic_slug = str(data.get("clinic_slug", "")).strip()
    clinic_code = str(data.get("clinic_code", "")).strip()
    if (clinic_slug and user.staff_profile.clinic.slug != clinic_slug) or (clinic_code and clinic_code not in {user.staff_profile.clinic.facility_code, user.staff_profile.clinic.slug}):
        return fail("This account does not belong to that clinic.", 403)
    login(request, user)
    if user.staff_profile.is_demo or user.staff_profile.clinic.is_demo:
        request.session["careflow_demo"] = True
    return JsonResponse({"user": {"id": user.id, "username": user.get_username(),
                                  "name": user.get_full_name() or user.get_username(), "is_staff": user.is_staff,
                                  "role": staff_role(user), "demo": bool(request.session.get("careflow_demo")),
                                  "clinic_slug": user.staff_profile.clinic.slug,
                                  "clinic_name": user.staff_profile.clinic.name}})


@require_http_methods(["POST"])
@api_user
def auth_logout(request):
    logout(request)
    return JsonResponse({"ok": True})


@api_user
@require_http_methods(["GET"])
def dashboard(request):
    now = timezone.localtime()
    today = timezone.localdate()
    day_start = timezone.make_aware(datetime.combine(today, time.min))
    day_end = day_start + timedelta(days=1)
    active = Visit.objects.exclude(status__in=["completed", "cancelled"]).select_related("patient")
    week_start = today - timedelta(days=today.weekday())
    chart = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        start = timezone.make_aware(datetime.combine(day, time.min))
        end = start + timedelta(days=1)
        total = Payment.objects.filter(received_at__gte=start, received_at__lt=end).aggregate(value=Sum("amount"))["value"] or Decimal("0")
        chart.append({"date": day.isoformat(), "label": day.strftime("%a"), "amount": str(total)})
    today_payments = Payment.objects.filter(received_at__gte=day_start, received_at__lt=day_end)
    upcoming = Appointment.objects.filter(starts_at__gte=now, starts_at__lt=day_end, status="scheduled").select_related("patient")[:6]
    appointments = Appointment.objects.filter(starts_at__gte=day_start, starts_at__lt=day_end)
    return JsonResponse({
        "date": today.isoformat(), "clinic": request_clinic(request).name,
        "patients_today": Visit.objects.filter(arrived_at__gte=day_start, arrived_at__lt=day_end).count(),
        "queue_count": active.count(), "collected_today": str(today_payments.aggregate(value=Sum("amount"))["value"] or Decimal("0")),
        "appointments_today": appointments.count(),
        "appointments_completed": appointments.filter(status="completed").count(),
        "appointments_upcoming": appointments.filter(status="scheduled").count(),
        "appointments_follow_up": appointments.filter(status="no_show").count(),
        "queue": [visit_dict(v) for v in active[:12]],
        "upcoming": [appointment_dict(a) for a in upcoming], "revenue_week": chart,
        "low_stock": [inventory_dict(item) for item in InventoryItem.objects.all() if item.stock_state in ("low", "out_of_stock")][:6],
    })


@api_user
@require_http_methods(["GET", "POST"])
def patients(request):
    if request.method == "GET":
        query = request.GET.get("q", "").strip()
        records = Patient.objects.all()
        if query:
            from django.db.models import Q
            records = records.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(record_number__icontains=query) | Q(phone__icontains=query))
        records = records[:200]
        return JsonResponse({"results": [patient_dict(p) for p in records]})
    try:
        data = body_json(request)
        patient = Patient.objects.create(**patient_fields(data, creating=True))
        if data.get("add_to_queue"):
            Visit.objects.create(patient=patient, reason=data.get("visit_reason") or "General consultation")
        return JsonResponse(patient_dict(patient), status=201)
    except (ValueError, TypeError) as error:
        return fail(str(error))


def patient_fields(data, creating=False):
    fields = ["first_name", "last_name", "gender", "phone", "email", "address", "next_of_kin", "allergies", "notes"]
    values = {key: str(data.get(key, "") or "").strip() for key in fields if key in data or creating}
    if creating and (not values.get("first_name") or not values.get("last_name")):
        raise ValueError("First name and last name are required.")
    if "date_of_birth" in data or creating:
        values["date_of_birth"] = parse_date(data.get("date_of_birth"), "Date of birth")
    if values.get("gender") and values["gender"] not in {choice[0] for choice in Patient.GENDER_CHOICES}:
        raise ValueError("Choose a valid gender option.")
    return values


@api_user
@require_http_methods(["GET", "PATCH", "DELETE"])
def patient_detail(request, patient_id):
    try:
        patient = Patient.objects.get(pk=patient_id)
    except Patient.DoesNotExist:
        return fail("Patient record not found.", 404)
    if request.method == "GET":
        data = patient_dict(patient)
        data["visits"] = [visit_dict(v) for v in patient.visits.select_related("patient")[:20]]
        data["appointments"] = [appointment_dict(a) for a in patient.appointments.all()[:20]]
        data["invoices"] = [invoice_dict(i) for i in patient.invoices.prefetch_related("payments")[:20]]
        return JsonResponse(data)
    if request.method == "DELETE":
        if patient.visits.exists() or patient.invoices.exists() or patient.appointments.exists():
            return fail("This patient has visit or billing history and cannot be deleted. Update the record instead.", 409)
        patient.delete()
        return JsonResponse({"ok": True})
    try:
        data = patient_fields(body_json(request))
        for key, value in data.items():
            setattr(patient, key, value)
        patient.save()
        return JsonResponse(patient_dict(patient))
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
def appointments(request):
    if request.method == "GET":
        records = Appointment.objects.select_related("patient")
        day = request.GET.get("date")
        if day:
            try:
                start = timezone.make_aware(datetime.combine(parse_date(day, "Date"), time.min))
                records = records.filter(starts_at__gte=start, starts_at__lt=start + timedelta(days=1))
            except ValueError as error:
                return fail(str(error))
        return JsonResponse({"results": [appointment_dict(a) for a in records[:200]]})
    try:
        data = body_json(request)
        patient = Patient.objects.get(pk=data.get("patient_id"))
        appointment = Appointment.objects.create(patient=patient, starts_at=parse_datetime(data.get("starts_at"), "Appointment time"),
            reason=str(data.get("reason", "")).strip(), clinician=str(data.get("clinician", "")).strip(), notes=str(data.get("notes", "")).strip())
        if not appointment.reason:
            appointment.delete()
            return fail("Reason for visit is required.")
        return JsonResponse(appointment_dict(appointment), status=201)
    except Patient.DoesNotExist:
        return fail("Choose an existing patient.")
    except (ValueError, TypeError) as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH", "DELETE"])
def appointment_detail(request, appointment_id):
    try:
        appointment = Appointment.objects.select_related("patient").get(pk=appointment_id)
    except Appointment.DoesNotExist:
        return fail("Appointment not found.", 404)
    if request.method == "DELETE":
        appointment.delete()
        return JsonResponse({"ok": True})
    try:
        data = body_json(request)
        if "starts_at" in data:
            appointment.starts_at = parse_datetime(data["starts_at"], "Appointment time")
        for field in ("reason", "clinician", "notes"):
            if field in data:
                setattr(appointment, field, str(data[field]).strip())
        if "status" in data:
            allowed = {choice[0] for choice in Appointment.STATUS_CHOICES}
            if data["status"] not in allowed:
                return fail("Choose a valid appointment status.")
            appointment.status = data["status"]
        appointment.save()
        if appointment.status == "arrived":
            Visit.objects.get_or_create(appointment=appointment, defaults={
                "patient": appointment.patient, "reason": appointment.reason,
                "clinician": appointment.clinician, "status": "waiting",
            })
        return JsonResponse(appointment_dict(appointment))
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
def visits(request):
    if request.method == "GET":
        records = Visit.objects.select_related("patient")
        status = request.GET.get("status")
        if status and status != "all":
            records = records.filter(status=status)
        return JsonResponse({"results": [visit_dict(v) for v in records[:200]]})
    try:
        data = body_json(request)
        patient = Patient.objects.get(pk=data.get("patient_id"))
        visit = Visit.objects.create(patient=patient, reason=str(data.get("reason", "")).strip() or "General consultation",
            clinician=str(data.get("clinician", "")).strip(), triage_notes=str(data.get("triage_notes", "")).strip())
        return JsonResponse(visit_dict(visit), status=201)
    except Patient.DoesNotExist:
        return fail("Choose an existing patient.")


@api_user
@require_http_methods(["GET", "PATCH", "DELETE"])
def visit_detail(request, visit_id):
    try:
        visit = Visit.objects.select_related("patient").get(pk=visit_id)
    except Visit.DoesNotExist:
        return fail("Visit not found.", 404)
    if request.method == "GET":
        return JsonResponse(visit_dict(visit))
    if request.method == "DELETE":
        if visit.invoices.exists():
            return fail("This visit has billing history and cannot be deleted.", 409)
        visit.delete()
        return JsonResponse({"ok": True})
    try:
        data = body_json(request)
        for field in ("reason", "clinician", "triage_notes", "clinical_notes", "diagnosis"):
            if field in data:
                setattr(visit, field, str(data[field]).strip())
        for field, label in (("temperature_c", "Temperature"), ("weight_kg", "Weight")):
            if field in data:
                setattr(visit, field, decimal_value(data[field], label) if data[field] not in (None, "") else None)
        for field, label in (("pulse_bpm", "Pulse"), ("systolic_bp", "Systolic blood pressure"),
                             ("diastolic_bp", "Diastolic blood pressure"), ("oxygen_saturation", "Oxygen saturation")):
            if field in data:
                value = data[field]
                if value in (None, ""):
                    setattr(visit, field, None)
                else:
                    try:
                        value = int(value)
                    except (ValueError, TypeError):
                        return fail(f"{label} must be a whole number.")
                    if value < 0 or value > 300:
                        return fail(f"{label} is outside the allowed range.")
                    setattr(visit, field, value)
        if "status" in data:
            allowed = {choice[0] for choice in Visit.STATUS_CHOICES}
            if data["status"] not in allowed:
                return fail("Choose a valid visit status.")
            visit.status = data["status"]
        visit.save()
        return JsonResponse(visit_dict(visit))
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
def billing(request):
    if request.method == "GET":
        records = Invoice.objects.select_related("patient").prefetch_related("payments")
        status = request.GET.get("status")
        if status:
            records = records.filter(status=status)
        return JsonResponse({"results": [invoice_dict(i) for i in records[:200]]})
    try:
        data = body_json(request)
        patient = Patient.objects.get(pk=data.get("patient_id"))
        invoice = Invoice.objects.create(patient=patient, description=str(data.get("description", "Clinic services")).strip() or "Clinic services",
            amount_due=decimal_value(data.get("amount_due", 0), "Amount due"), due_date=parse_date(data.get("due_date"), "Due date"))
        return JsonResponse(invoice_dict(invoice), status=201)
    except Patient.DoesNotExist:
        return fail("Choose an existing patient.")
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["POST"])
@transaction.atomic
def record_payment(request, invoice_id):
    try:
        invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
        data = body_json(request)
        amount = decimal_value(data.get("amount"), "Payment amount", Decimal("0.01"))
        if amount > invoice.amount_due - invoice.amount_paid:
            return fail("Payment cannot be greater than the outstanding balance.")
        method = data.get("method", "cash")
        if method not in {choice[0] for choice in Payment.METHOD_CHOICES}:
            return fail("Choose a valid payment method.")
        Payment.objects.create(invoice=invoice, amount=amount, method=method,
            reference=str(data.get("reference", "")).strip(), received_by=request.user)
        invoice.amount_paid += amount
        invoice.save()
        return JsonResponse(invoice_dict(invoice))
    except Invoice.DoesNotExist:
        return fail("Invoice not found.", 404)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
def inventory(request):
    if request.method == "GET":
        items = InventoryItem.objects.all()
        query = request.GET.get("q", "").strip()
        if query:
            from django.db.models import Q
            items = items.filter(Q(name__icontains=query) | Q(sku__icontains=query) | Q(category__icontains=query))
        return JsonResponse({"results": [inventory_dict(i) for i in items[:300]]})
    try:
        data = body_json(request)
        item = InventoryItem.objects.create(sku=str(data.get("sku", "")).strip(), name=str(data.get("name", "")).strip(),
            category=str(data.get("category", "")).strip(), strength=str(data.get("strength", "")).strip(),
            unit=str(data.get("unit", "units")).strip() or "units", quantity=decimal_value(data.get("quantity", 0), "Quantity"),
            reorder_level=decimal_value(data.get("reorder_level", 0), "Reorder level"), unit_cost=decimal_value(data.get("unit_cost", 0), "Unit cost"),
            expiry_date=parse_date(data.get("expiry_date"), "Expiry date"))
        if not item.name:
            item.delete()
            return fail("Item name is required.")
        if item.quantity:
            StockMovement.objects.create(item=item, kind="received", quantity_change=item.quantity, note="Opening balance", created_by=request.user)
        return JsonResponse(inventory_dict(item), status=201)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH", "DELETE"])
def inventory_detail(request, item_id):
    try:
        item = InventoryItem.objects.get(pk=item_id)
    except InventoryItem.DoesNotExist:
        return fail("Stock item not found.", 404)
    if request.method == "DELETE":
        if item.movements.exists():
            return fail("This item has stock movement history and cannot be deleted.", 409)
        item.delete()
        return JsonResponse({"ok": True})
    try:
        data = body_json(request)
        for field in ("sku", "name", "category", "strength", "unit"):
            if field in data:
                setattr(item, field, str(data[field]).strip())
        for field in ("quantity", "reorder_level", "unit_cost"):
            if field in data:
                setattr(item, field, decimal_value(data[field], field.replace("_", " ").title()))
        if "expiry_date" in data:
            item.expiry_date = parse_date(data["expiry_date"], "Expiry date")
        if not item.name:
            return fail("Item name is required.")
        item.save()
        return JsonResponse(inventory_dict(item))
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["POST"])
@transaction.atomic
def stock_movement(request, item_id):
    try:
        item = InventoryItem.objects.select_for_update().get(pk=item_id)
        data = body_json(request)
        kind = data.get("kind")
        choices = {choice[0] for choice in StockMovement.KIND_CHOICES}
        if kind not in choices:
            return fail("Choose a valid stock movement type.")
        quantity = decimal_value(data.get("quantity"), "Quantity", Decimal("0.01"))
        direction = Decimal("1") if kind == "received" else Decimal("-1")
        updated_quantity = item.quantity + (quantity * direction)
        if updated_quantity < 0:
            return fail("Stock movement cannot reduce the available quantity below zero.")
        item.quantity = updated_quantity
        item.save()
        StockMovement.objects.create(item=item, kind=kind, quantity_change=quantity * direction,
            note=str(data.get("note", "")).strip(), created_by=request.user)
        return JsonResponse(inventory_dict(item))
    except InventoryItem.DoesNotExist:
        return fail("Stock item not found.", 404)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET"])
def report_summary(request):
    today = timezone.localdate()
    start = timezone.make_aware(datetime.combine(today, time.min))
    end = start + timedelta(days=1)
    visits_today = Visit.objects.filter(arrived_at__gte=start, arrived_at__lt=end)
    payments = Payment.objects.filter(received_at__gte=start, received_at__lt=end)
    diagnoses = Visit.objects.exclude(diagnosis="").values("diagnosis").annotate(total=Count("id")).order_by("-total")[:20]
    return JsonResponse({"date": today.isoformat(), "visits_today": visits_today.count(),
        "completed_visits": visits_today.filter(status="completed").count(),
        "waiting_visits": visits_today.exclude(status__in=["completed", "cancelled"]).count(),
        "collections_today": str(payments.aggregate(value=Sum("amount"))["value"] or Decimal("0")),
        "appointments_today": Appointment.objects.filter(starts_at__gte=start, starts_at__lt=end).count(),
        "patients_total": Patient.objects.count(), "stock_items": InventoryItem.objects.count(),
        "low_stock_items": InventoryItem.objects.filter(quantity__lte=F("reorder_level")).count(),
        "disease_statistics": list(diagnoses.values("diagnosis", "total"))})


@api_user
@require_http_methods(["GET", "PATCH"])
def clinic_settings(request):
    clinic = request_clinic(request)
    if request.method == "GET":
        return JsonResponse(clinic_payload(clinic))
    if staff_role(request.user) != "administrator":
        return fail("Only an administrator can change clinic settings.", 403)
    try:
        data = body_json(request)
        for field in ("name", "facility_code", "phone", "email", "address"):
            if field in data:
                setattr(clinic, field, str(data[field]).strip())
        if "reporting_enabled" in data:
            clinic.reporting_enabled = bool(data["reporting_enabled"])
        if not clinic.name:
            return fail("Clinic name is required.")
        clinic.save()
        return JsonResponse(clinic_payload(clinic))
    except ValueError as error:
        return fail(str(error))


def clinic_payload(clinic):
    today = timezone.localdate()
    days = max((clinic.subscription_expires_at - today).days, 0) if clinic.subscription_expires_at else None
    subscription_status = "Active" if days and days > 0 else ("Expired" if days == 0 and clinic.subscription_expires_at else "Wallet plan")
    return {"id": clinic.id, "name": clinic.name, "facility_code": clinic.facility_code,
        "phone": clinic.phone, "email": clinic.email, "address": clinic.address,
        "reporting_enabled": clinic.reporting_enabled,
        "sms_airtime_balance": str(clinic.sms_airtime_balance), "daily_staff_rate": str(clinic.daily_staff_rate),
        "sms_unit_cost": str(clinic.sms_unit_cost), "sms_sender_name": clinic.sms_sender_name,
        "subscription_plan": clinic.subscription_plan, "subscription_expires_at": clinic.subscription_expires_at.isoformat() if clinic.subscription_expires_at else None,
        "subscription_days": days, "subscription_status": subscription_status}


@api_user
@require_http_methods(["GET", "POST"])
def catalog(request):
    if request.method == "GET":
        items = CatalogItem.objects.all()
        kind = request.GET.get("kind")
        if kind:
            items = items.filter(kind=kind)
        query = request.GET.get("q", "").strip()
        if query:
            items = items.filter(Q(name__icontains=query) | Q(category__icontains=query))
        return JsonResponse({"results": [{"id": item.id, "kind": item.kind, "name": item.name,
            "category": item.category, "description": item.description, "price": str(item.price),
            "unit": item.unit, "active": item.active} for item in items[:300]]})
    try:
        data = body_json(request)
        kind = data.get("kind")
        if kind not in {choice[0] for choice in CatalogItem.TYPE_CHOICES}:
            return fail("Choose a valid catalogue type.")
        item = CatalogItem.objects.create(kind=kind, name=str(data.get("name", "")).strip(),
            category=str(data.get("category", "")).strip(), description=str(data.get("description", "")).strip(),
            price=decimal_value(data.get("price", 0), "Price"), unit=str(data.get("unit", "service")).strip() or "service",
            active=bool(data.get("active", True)))
        if not item.name:
            item.delete()
            return fail("Item name is required.")
        return JsonResponse({"id": item.id, "kind": item.kind, "name": item.name, "category": item.category,
            "description": item.description, "price": str(item.price), "unit": item.unit, "active": item.active}, status=201)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH", "DELETE"])
def catalog_detail(request, item_id):
    try:
        item = CatalogItem.objects.get(pk=item_id)
    except CatalogItem.DoesNotExist:
        return fail("Catalogue item not found.", 404)
    if request.method == "DELETE":
        item.active = False
        item.save(update_fields=["active"])
        return JsonResponse({"ok": True})
    try:
        data = body_json(request)
        for field in ("name", "category", "description", "unit"):
            if field in data:
                setattr(item, field, str(data[field]).strip())
        if "price" in data:
            item.price = decimal_value(data["price"], "Price")
        if "active" in data:
            item.active = bool(data["active"])
        if not item.name:
            return fail("Item name is required.")
        item.save()
        return JsonResponse({"id": item.id, "kind": item.kind, "name": item.name, "category": item.category,
            "description": item.description, "price": str(item.price), "unit": item.unit, "active": item.active})
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
@transaction.atomic
def prescriptions(request):
    if request.method == "GET":
        records = Prescription.objects.select_related("patient").prefetch_related("items")
        visit_id = request.GET.get("visit")
        if visit_id:
            records = records.filter(visit_id=visit_id)
        return JsonResponse({"results": [prescription_dict(p) for p in records[:200]]})
    try:
        data = body_json(request)
        visit = Visit.objects.select_related("patient").get(pk=data.get("visit_id"))
        items = data.get("items", [])
        if not isinstance(items, list) or not items:
            return fail("Add at least one medicine to the prescription.")
        prescription = Prescription.objects.create(visit=visit, patient=visit.patient,
            clinician=str(data.get("clinician", visit.clinician)).strip(),
            notes=str(data.get("notes", "")).strip())
        for item in items:
            medicine = str(item.get("medicine_name", "")).strip()
            if not medicine:
                return fail("Every prescription line needs a medicine name.")
            PrescriptionLine.objects.create(prescription=prescription, medicine_name=medicine,
                dosage=str(item.get("dosage", "")).strip(), frequency=str(item.get("frequency", "")).strip(),
                duration=str(item.get("duration", "")).strip(),
                quantity=decimal_value(item.get("quantity", 1), "Quantity", Decimal("0.01")),
                unit=str(item.get("unit", "units")).strip() or "units",
                directions=str(item.get("directions", "")).strip())
        return JsonResponse(prescription_dict(prescription), status=201)
    except Visit.DoesNotExist:
        return fail("Visit not found.", 404)
    except (ValueError, TypeError, AttributeError) as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH"])
def prescription_detail(request, prescription_id):
    try:
        prescription = Prescription.objects.select_related("patient").prefetch_related("items").get(pk=prescription_id)
    except Prescription.DoesNotExist:
        return fail("Prescription not found.", 404)
    try:
        status = body_json(request).get("status")
        if status not in {choice[0] for choice in Prescription.STATUS_CHOICES}:
            return fail("Choose a valid prescription status.")
        prescription.status = status
        prescription.save(update_fields=["status"])
        return JsonResponse(prescription_dict(prescription))
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
@transaction.atomic
def clinical_orders(request):
    if request.method == "GET":
        records = ClinicalOrder.objects.select_related("patient")
        order_type = request.GET.get("type")
        if order_type in {"lab", "radiology"}:
            records = records.filter(order_type=order_type)
        status = request.GET.get("status")
        if status:
            records = records.filter(status=status)
        return JsonResponse({"results": [clinical_order_dict(order) for order in records[:200]]})
    try:
        data = body_json(request)
        visit = Visit.objects.select_related("patient").get(pk=data.get("visit_id"))
        order_type = data.get("order_type")
        if order_type not in {choice[0] for choice in ClinicalOrder.TYPE_CHOICES}:
            return fail("Choose lab or radiology for the order type.")
        test_name = str(data.get("test_name", "")).strip()
        if not test_name:
            return fail("Test or procedure name is required.")
        order = ClinicalOrder.objects.create(visit=visit, patient=visit.patient, order_type=order_type,
            test_name=test_name, details=str(data.get("details", "")).strip(),
            ordered_by=str(data.get("ordered_by", visit.clinician)).strip())
        return JsonResponse(clinical_order_dict(order), status=201)
    except Visit.DoesNotExist:
        return fail("Visit not found.", 404)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH"])
def clinical_order_detail(request, order_id):
    try:
        order = ClinicalOrder.objects.select_related("patient").get(pk=order_id)
    except ClinicalOrder.DoesNotExist:
        return fail("Clinical order not found.", 404)
    try:
        data = body_json(request)
        if "status" in data:
            if data["status"] not in {choice[0] for choice in ClinicalOrder.STATUS_CHOICES}:
                return fail("Choose a valid order status.")
            order.status = data["status"]
            order.completed_at = timezone.now() if order.status in {"result_ready", "completed"} else None
        if "result" in data:
            order.result = str(data["result"]).strip()
        order.save()
        return JsonResponse(clinical_order_dict(order))
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
def wards(request):
    if request.method == "GET":
        return JsonResponse({"results": [{"id": ward.id, "name": ward.name, "description": ward.description,
            "active": ward.active, "bed_count": ward.beds.count(), "occupied_count": ward.beds.filter(status="occupied").count()}
            for ward in Ward.objects.all()]})
    try:
        data = body_json(request)
        ward = Ward.objects.create(name=str(data.get("name", "")).strip(), description=str(data.get("description", "")).strip())
        if not ward.name:
            ward.delete()
            return fail("Ward name is required.")
        return JsonResponse({"id": ward.id, "name": ward.name, "description": ward.description, "active": ward.active}, status=201)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET", "POST"])
def beds(request):
    if request.method == "GET":
        records = Bed.objects.select_related("ward", "patient")
        ward_id = request.GET.get("ward")
        if ward_id:
            records = records.filter(ward_id=ward_id)
        return JsonResponse({"results": [{"id": bed.id, "ward_id": bed.ward_id, "ward": bed.ward.name,
            "label": bed.label, "status": bed.status, "patient": patient_dict(bed.patient) if bed.patient_id else None,
            "notes": bed.notes} for bed in records[:300]]})
    try:
        data = body_json(request)
        ward = Ward.objects.get(pk=data.get("ward_id"))
        bed = Bed.objects.create(ward=ward, label=str(data.get("label", "")).strip(),
            status=data.get("status", "available"), notes=str(data.get("notes", "")).strip())
        if not bed.label:
            bed.delete()
            return fail("Bed label is required.")
        return JsonResponse({"id": bed.id, "ward_id": bed.ward_id, "ward": bed.ward.name, "label": bed.label,
            "status": bed.status, "patient": None, "notes": bed.notes}, status=201)
    except Ward.DoesNotExist:
        return fail("Choose an existing ward.")
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH"])
def bed_detail(request, bed_id):
    try:
        bed = Bed.objects.select_related("ward", "patient").get(pk=bed_id)
    except Bed.DoesNotExist:
        return fail("Bed not found.", 404)
    try:
        data = body_json(request)
        if "status" in data:
            if data["status"] not in {choice[0] for choice in Bed.STATUS_CHOICES}:
                return fail("Choose a valid bed status.")
            bed.status = data["status"]
        if "patient_id" in data:
            if data["patient_id"] in (None, ""):
                bed.patient = None
            else:
                bed.patient = Patient.objects.get(pk=data["patient_id"])
                bed.status = "occupied"
        if "notes" in data:
            bed.notes = str(data["notes"]).strip()
        if bed.status != "occupied" and "patient_id" in data:
            bed.patient = None
        bed.save()
        return JsonResponse({"id": bed.id, "ward_id": bed.ward_id, "ward": bed.ward.name,
            "label": bed.label, "status": bed.status, "patient": patient_dict(bed.patient) if bed.patient_id else None,
            "notes": bed.notes})
    except Patient.DoesNotExist:
        return fail("Patient not found.", 404)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["GET"])
def performance_report(request):
    people = Visit.objects.values("clinician").annotate(total=Count("id"),
        completed=Count("id", filter=Q(status="completed"))).order_by("-total")
    collections = {row["invoice__visit__clinician"] or "Unassigned": row["total"] or Decimal("0")
        for row in Payment.objects.values("invoice__visit__clinician").annotate(total=Sum("amount"))}
    result = [{"clinician": row["clinician"] or "Unassigned", "visits": row["total"],
        "completed": row["completed"], "completion_rate": round(row["completed"] * 100 / row["total"]) if row["total"] else 0,
        "collections": str(collections.get(row["clinician"] or "Unassigned", Decimal("0")))} for row in people]
    return JsonResponse({"results": result})


@api_user
@require_http_methods(["GET"])
def financial_history(request):
    payments = Payment.objects.select_related("invoice", "invoice__patient").order_by("-received_at")
    today = timezone.localdate()
    return JsonResponse({"results": [{"id": payment.id, "invoice_number": payment.invoice.invoice_number,
        "patient": patient_dict(payment.invoice.patient), "amount": str(payment.amount),
        "method": payment.method, "reference": payment.reference,
        "received_at": payment.received_at.isoformat(), "received_by": payment.received_by.get_username() if payment.received_by else None}
        for payment in payments[:200]], "today": today.isoformat(),
        "total_collected": str(payments.aggregate(value=Sum("amount"))["value"] or Decimal("0"))})


def staff_dict(user):
    return {"id": user.id, "username": user.username, "name": user.get_full_name() or user.username,
            "first_name": user.first_name, "last_name": user.last_name, "email": user.email,
            "role": staff_role(user), "active": user.is_active, "is_staff": user.is_staff,
            "last_login": user.last_login.isoformat() if user.last_login else None,
            "created_at": user.date_joined.isoformat()}


@api_user
@require_http_methods(["GET", "POST"])
def staff_accounts(request):
    if staff_role(request.user) != "administrator":
        return fail("Only an administrator can manage staff accounts.", 403)
    User = get_user_model()
    roles = {key for key, _ in StaffProfile.ROLE_CHOICES}
    if request.method == "GET":
        clinic = request_clinic(request)
        users = User.objects.filter(staff_profile__clinic=clinic,
                                    is_superuser=False, is_staff=False).order_by("first_name", "username")
        return JsonResponse({"results": [staff_dict(user) for user in users]})
    try:
        data = body_json(request)
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        role = str(data.get("role", "reception"))
        if not username:
            return fail("Username is required.")
        if len(password) < 8:
            return fail("Use a password with at least 8 characters.")
        if role not in roles:
            return fail("Choose a valid clinic staff role.")
        if User.objects.filter(username__iexact=username).exists():
            return fail("That username is already in use.")
        user = User.objects.create_user(username=username, password=password,
            first_name=str(data.get("first_name", "")).strip()[:150],
            last_name=str(data.get("last_name", "")).strip()[:150],
            email=str(data.get("email", "")).strip()[:254], is_active=True)
        StaffProfile.objects.create(user=user, role=role, clinic=request_clinic(request))
        return JsonResponse({"user": staff_dict(user)}, status=201)
    except ValueError as error:
        return fail(str(error))


@api_user
@require_http_methods(["PATCH"])
def staff_account_detail(request, user_id):
    if staff_role(request.user) != "administrator":
        return fail("Only an administrator can manage staff accounts.", 403)
    User = get_user_model()
    try:
        user = User.objects.get(pk=user_id, staff_profile__clinic=request_clinic(request),
                                is_superuser=False, is_staff=False)
    except User.DoesNotExist:
        return fail("Staff account not found.", 404)
    try:
        data = body_json(request)
        role = str(data.get("role", staff_role(user)))
        active = bool(data.get("active", user.is_active))
        if role not in {key for key, _ in StaffProfile.ROLE_CHOICES}:
            return fail("Choose a valid staff role.")
        if user.pk == request.user.pk and not active:
            return fail("You cannot disable your own signed-in account.")
        if user.is_staff and role != "administrator":
            return fail("Change administrator access in Django Admin.", 403)
        if user.is_staff or user.is_superuser:
            return fail("Software owner accounts cannot be managed from a clinic.", 403)
        profile, _ = StaffProfile.objects.get_or_create(user=user)
        profile.role = role
        profile.save(update_fields=["role"])
        user.is_active = active
        fields = ["is_active"]
        if data.get("password"):
            password = str(data["password"])
            if len(password) < 8:
                return fail("Use a password with at least 8 characters.")
            user.set_password(password)
            fields.append("password")
        user.save(update_fields=fields)
        return JsonResponse({"user": staff_dict(user)})
    except ValueError as error:
        return fail(str(error))


def sms_segments(body):
    basic = "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
    extended = "^{}\\[~]|€"
    if all(char in basic or char in extended for char in body):
        units = sum(2 if char in extended else 1 for char in body)
        return max(1, (units + 152) // 153) if units > 160 else 1
    return max(1, (len(body) + 66) // 67) if len(body) > 70 else 1


def message_dict(message):
    return {"id": message.id, "recipient": message.recipient, "body": message.body,
            "status": message.status, "cost": str(message.cost), "provider_reference": message.provider_reference,
            "created_at": message.created_at.isoformat(), "sent_at": message.sent_at.isoformat() if message.sent_at else None,
            "created_by": message.created_by.get_username() if message.created_by else None}


@api_user
@require_http_methods(["GET", "POST", "PATCH"])
def communications(request):
    clinic = request_clinic(request)
    User = get_user_model()
    payment_plans = [
        {"code": "wallet", "name": "Wallet / Airtime", "term": "Flexible access", "price": None, "daily_rate": str(clinic.daily_staff_rate)},
        {"code": "starter_1m", "name": "Starter", "term": "1 month", "price": "21000", "months": 1},
        {"code": "essential_3m", "name": "Essential", "term": "3 months", "price": "63000", "months": 3},
        {"code": "premium_6m", "name": "Premium", "term": "6 months", "price": "126000", "months": 6},
        {"code": "executive_9m", "name": "Executive", "term": "9 months", "price": "189000", "months": 9},
        {"code": "ultimate_12m", "name": "Ultimate", "term": "12 months", "price": "252000", "months": 12},
    ]
    if request.method == "GET":
        messages = SMSMessage.objects.select_related("created_by")[:200]
        transactions = AirtimeTransaction.objects.select_related("created_by")[:100]
        return JsonResponse({"balance": str(clinic.sms_airtime_balance), "unit_cost": str(clinic.sms_unit_cost),
            "sender_name": clinic.sms_sender_name, "provider_connected": False,
            "minimum_top_up": "5000", "daily_staff_rate": str(clinic.daily_staff_rate),
            "active_staff_count": User.objects.filter(is_active=True, staff_profile__clinic=clinic, is_superuser=False).count(),
            "wallet_last_billed_on": clinic.wallet_last_billed_on.isoformat() if clinic.wallet_last_billed_on else None,
            "subscription_plan": clinic.subscription_plan,
            "subscription_expires_at": clinic.subscription_expires_at.isoformat() if clinic.subscription_expires_at else None,
            "plans": payment_plans,
            "payers": [{"id": payer.id, "name": payer.full_name, "phone": payer.phone, "network": payer.network}
                       for payer in Payer.objects.all()],
            "messages": [message_dict(message) for message in messages],
            "transactions": [{"id": tx.id, "kind": tx.kind, "amount": str(tx.amount),
                "balance_after": str(tx.balance_after), "reference": tx.reference, "note": tx.note,
                "plan_code": tx.plan_code,
                "payer": {"id": tx.payer_id, "name": tx.payer.full_name, "phone": tx.payer.phone, "network": tx.payer.network} if tx.payer_id else None,
                "created_at": tx.created_at.isoformat(), "created_by": tx.created_by.get_username() if tx.created_by else None}
                for tx in transactions]})
    try:
        data = body_json(request)
        if request.method == "PATCH":
            if staff_role(request.user) != "administrator":
                return fail("Only an administrator can change SMS settings.", 403)
            if "unit_cost" in data:
                clinic.sms_unit_cost = decimal_value(data["unit_cost"], "SMS unit cost")
            if "daily_staff_rate" in data:
                clinic.daily_staff_rate = decimal_value(data["daily_staff_rate"], "Daily staff rate")
            if "sender_name" in data:
                clinic.sms_sender_name = str(data["sender_name"]).strip()[:32]
            clinic.save()
            return JsonResponse({"balance": str(clinic.sms_airtime_balance), "unit_cost": str(clinic.sms_unit_cost),
                                 "sender_name": clinic.sms_sender_name, "provider_connected": False})
        if data.get("action") == "top_up":
            if staff_role(request.user) != "administrator":
                return fail("Only an administrator can record an airtime top up.", 403)
            amount = decimal_value(data.get("amount"), "Top up amount", Decimal("5000"))
            reference = str(data.get("reference", "")).strip()[:120]
            if not reference:
                return fail("Enter the completed Mobile Money payment reference.")
            if AirtimeTransaction.objects.filter(reference=reference).exists():
                return fail("That payment reference has already been recorded.", 409)
            payer = Payer.objects.filter(pk=data.get("payer_id")).first()
            if not payer:
                return fail("Select or register the Mobile Money payer.")
            note = str(data.get("note", "")).strip()[:240]
            with transaction.atomic():
                locked = Clinic.objects.select_for_update().get(pk=clinic.pk)
                locked.sms_airtime_balance += amount
                locked.save(update_fields=["sms_airtime_balance", "updated_at"])
                AirtimeTransaction.objects.create(kind="top_up", amount=amount, balance_after=locked.sms_airtime_balance,
                    reference=reference, note=note, payer=payer, created_by=request.user)
            return JsonResponse({"balance": str(locked.sms_airtime_balance)}, status=201)
        if data.get("action") == "new_payer":
            if staff_role(request.user) != "administrator":
                return fail("Only an administrator can register payment payers.", 403)
            first_name = str(data.get("first_name", "")).strip()
            last_name = str(data.get("last_name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            network = str(data.get("network", ""))
            digits = phone.lstrip("+").replace(" ", "").replace("-", "")
            if not first_name or not last_name:
                return fail("Enter the payer's first and last name.")
            if not digits.isdigit() or not 7 <= len(digits) <= 15:
                return fail("Enter a valid payer phone number with country code.")
            if network not in {"MTN", "AIRTEL"}:
                return fail("Choose MTN or Airtel Mobile Money.")
            payer, created = Payer.objects.get_or_create(phone=phone, defaults={
                "first_name": first_name, "last_name": last_name, "network": network})
            if not created:
                payer.first_name, payer.last_name, payer.network = first_name, last_name, network
                payer.save(update_fields=["first_name", "last_name", "network"])
            return JsonResponse({"payer": {"id": payer.id, "name": payer.full_name, "phone": payer.phone,
                "network": payer.network}}, status=201 if created else 200)
        if data.get("action") == "daily_charge":
            if staff_role(request.user) != "administrator":
                return fail("Only an administrator can post the daily staff wallet charge.", 403)
            with transaction.atomic():
                locked = Clinic.objects.select_for_update().get(pk=clinic.pk)
                today = timezone.localdate()
                if locked.wallet_last_billed_on == today:
                    return fail("The daily wallet charge was already posted today.", 409)
                staff_count = User.objects.filter(is_active=True, staff_profile__clinic=clinic, is_superuser=False).count()
                amount = locked.daily_staff_rate * staff_count
                locked.sms_airtime_balance -= amount
                locked.wallet_last_billed_on = today
                locked.save(update_fields=["sms_airtime_balance", "wallet_last_billed_on", "updated_at"])
                AirtimeTransaction.objects.create(kind="daily_staff_charge", amount=-amount,
                    balance_after=locked.sms_airtime_balance, note=f"{staff_count} active staff × {locked.daily_staff_rate} UGX", created_by=request.user)
            return JsonResponse({"balance": str(locked.sms_airtime_balance), "staff_count": staff_count,
                "charge": str(amount), "posted_on": today.isoformat()}, status=201)
        if data.get("action") == "buy_plan":
            if staff_role(request.user) != "administrator":
                return fail("Only an administrator can record a subscription payment.", 403)
            selected = next((plan for plan in payment_plans if plan["code"] == data.get("plan_code")), None)
            if not selected or selected["price"] is None:
                return fail("Choose a valid fixed subscription plan.")
            reference = str(data.get("reference", "")).strip()[:120]
            payer = Payer.objects.filter(pk=data.get("payer_id")).first()
            if not reference or not payer:
                return fail("Select a payer and enter the completed Mobile Money payment reference.")
            if AirtimeTransaction.objects.filter(reference=reference).exists():
                return fail("That payment reference has already been recorded.", 409)
            amount = Decimal(selected["price"])
            from calendar import monthrange
            with transaction.atomic():
                locked = Clinic.objects.select_for_update().get(pk=clinic.pk)
                start = locked.subscription_expires_at if locked.subscription_expires_at and locked.subscription_expires_at >= timezone.localdate() else timezone.localdate()
                month = start.month - 1 + selected["months"]
                year = start.year + month // 12
                month = month % 12 + 1
                day = min(start.day, monthrange(year, month)[1])
                locked.subscription_plan = selected["code"]
                locked.subscription_expires_at = start.replace(year=year, month=month, day=day)
                locked.save(update_fields=["subscription_plan", "subscription_expires_at", "updated_at"])
                AirtimeTransaction.objects.create(kind="subscription", amount=amount,
                    balance_after=locked.sms_airtime_balance, reference=reference, payer=payer,
                    plan_code=selected["code"], note=f"{selected['name']} · {selected['term']}", created_by=request.user)
            return JsonResponse({"plan": selected["code"], "expires_at": locked.subscription_expires_at.isoformat()}, status=201)
        if data.get("action") == "queue_sms":
            recipients = data.get("recipients", [])
            if isinstance(recipients, str):
                recipients = recipients.replace(",", "\n").splitlines()
            recipients = list(dict.fromkeys(str(item).strip() for item in recipients if str(item).strip()))
            body = str(data.get("body", "")).strip()
            if not recipients or len(recipients) > 200:
                return fail("Add between 1 and 200 recipient phone numbers.")
            if not body or len(body) > 1000:
                return fail("Message text must contain 1 to 1000 characters.")
            for recipient in recipients:
                digits = recipient.lstrip("+").replace(" ", "").replace("-", "")
                if not digits.isdigit() or not 7 <= len(digits) <= 15:
                    return fail(f"Check the phone number: {recipient}")
            segments = sms_segments(body)
            with transaction.atomic():
                locked = Clinic.objects.select_for_update().get(pk=clinic.pk)
                charge = locked.sms_unit_cost * segments * len(recipients)
                if locked.sms_airtime_balance < charge:
                    return fail("The SMS airtime balance is too low. Top up before queueing messages.", 402)
                locked.sms_airtime_balance -= charge
                locked.save(update_fields=["sms_airtime_balance", "updated_at"])
                created = [SMSMessage.objects.create(recipient=recipient, body=body,
                    cost=locked.sms_unit_cost * segments, status="queued", created_by=request.user) for recipient in recipients]
                if charge:
                    AirtimeTransaction.objects.create(kind="sms_charge", amount=-charge,
                        balance_after=locked.sms_airtime_balance, note=f"{len(created)} queued SMS message(s)", created_by=request.user)
            return JsonResponse({"queued": len(created), "segments_per_message": segments,
                "charged": str(charge), "balance": str(locked.sms_airtime_balance), "provider_connected": False}, status=201)
        return fail("Choose a supported communications action.")
    except ValueError as error:
        return fail(str(error))
