import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0045_job_plan")]

    operations = [
        migrations.AddField(model_name="settings", name="plans_hours", field=models.PositiveSmallIntegerField(default=3, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(168)])),
        migrations.AddField(model_name="server", name="plans_bad", field=models.PositiveIntegerField(default=0, editable=False)),
        migrations.CreateModel(name="ServerPlans", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
            ("salt", models.CharField(max_length=32)),
            ("now_digest", models.CharField(blank=True, max_length=32)),
            ("ok_digest", models.CharField(blank=True, max_length=32)),
            ("now", models.JSONField(blank=True, default=dict)),
            ("ok", models.JSONField(blank=True, default=dict)),
            ("start", models.JSONField(blank=True, default=dict)),
            ("log", models.JSONField(blank=True, default=list)),
            ("waiting", models.JSONField(blank=True, default=list)),
            ("since", models.DateTimeField(blank=True, null=True)),
            ("server", models.OneToOneField(on_delete=models.deletion.CASCADE, related_name="plans", to="netbox_linux_agent.server")),
        ]),
    ]
