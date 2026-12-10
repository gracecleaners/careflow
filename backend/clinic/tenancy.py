from contextvars import ContextVar

from django.db import models


current_clinic_id = ContextVar("careflow_current_clinic_id", default=None)


class TenantManager(models.Manager):
    def get_queryset(self):
        queryset = super().get_queryset()
        clinic_id = current_clinic_id.get()
        if clinic_id:
            queryset = queryset.filter(clinic_id=clinic_id)
        return queryset

    def create(self, **kwargs):
        clinic_id = current_clinic_id.get()
        if clinic_id:
            kwargs.setdefault("clinic_id", clinic_id)
        return super().create(**kwargs)


class TenantModel(models.Model):
    clinic = models.ForeignKey("clinic.Clinic", on_delete=models.CASCADE,
                               related_name="%(app_label)s_%(class)s_records")
    objects = TenantManager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        clinic_id = current_clinic_id.get()
        if clinic_id:
            if self.clinic_id and self.clinic_id != clinic_id:
                raise ValueError("A clinic record cannot be moved into another clinic.")
            self.clinic_id = clinic_id
        super().save(*args, **kwargs)
