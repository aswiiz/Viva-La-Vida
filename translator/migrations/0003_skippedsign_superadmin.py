import django.db.models.deletion
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations, models


def create_superadmin(apps, schema_editor):
    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)
    if not User.objects.filter(username="superadmin").exists():
        User.objects.create(
            username="superadmin",
            password=make_password("admin@123"),
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )


def remove_superadmin(apps, schema_editor):
    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)
    User.objects.filter(username="superadmin", is_superuser=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("translator", "0002_feedback"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SkippedSign",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sign_id", models.CharField(max_length=32)),
                ("skip_count", models.PositiveIntegerField(default=0)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="skipped_signs", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="skippedsign",
            constraint=models.UniqueConstraint(fields=("user", "sign_id"), name="unique_user_skipped_sign"),
        ),
        migrations.RunPython(create_superadmin, remove_superadmin),
    ]
