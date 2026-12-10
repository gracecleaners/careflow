from .tenancy import current_clinic_id
from .models import Clinic, StaffProfile


class ClinicTenantMiddleware:
    """Bind all tenant queries in this request to the signed-in clinic user."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clinic_id = None
        request.careflow_clinic = None
        user = request.user
        if user.is_authenticated and user.is_superuser:
            raw_clinic = request.headers.get("X-Careflow-Clinic", "").strip()
            if raw_clinic.isdigit():
                request.careflow_clinic = Clinic.objects.filter(pk=int(raw_clinic)).first()
                clinic_id = request.careflow_clinic.pk if request.careflow_clinic else None
        elif user.is_authenticated:
            try:
                request.careflow_clinic = user.staff_profile.clinic
                clinic_id = request.careflow_clinic.pk
            except StaffProfile.DoesNotExist:
                pass
        token = current_clinic_id.set(clinic_id)
        try:
            return self.get_response(request)
        finally:
            current_clinic_id.reset(token)
