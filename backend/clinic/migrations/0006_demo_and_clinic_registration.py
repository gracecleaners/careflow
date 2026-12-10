from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("clinic", "0005_alter_staffprofile_role")]

    operations = [
        migrations.AddField(model_name="staffprofile", name="is_demo", field=models.BooleanField(default=False)),
        migrations.CreateModel(
            name="ClinicRegistrationRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(blank=True, max_length=20, unique=True)),
                ("clinic_name", models.CharField(max_length=140)),
                ("contact_name", models.CharField(max_length=160)),
                ("email", models.EmailField(max_length=254)),
                ("phone", models.CharField(max_length=32)),
                ("team_size", models.CharField(blank=True, max_length=40)),
                ("message", models.TextField(blank=True, max_length=1200)),
                ("status", models.CharField(choices=[("pending", "Pending"), ("contacted", "Contacted"), ("approved", "Approved"), ("declined", "Declined")], default="pending", max_length=16)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
        ),
    ]
