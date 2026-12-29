import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0006_package_held"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.AddField(model_name="settings", name="pin_integration", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="settings", name="accounts_enabled", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="server", name="allow_accounts", field=models.BooleanField(default=False, editable=False)),
        migrations.AddField(model_name="job", name="params", field=models.JSONField(blank=True, default=dict)),
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("username", models.CharField(blank=True, max_length=150)),
                ("ip", models.GenericIPAddressField(blank=True, null=True)),
                ("server_name", models.CharField(blank=True, max_length=100)),
                ("code", models.CharField(max_length=30)),
                ("detail", models.CharField(blank=True, max_length=1000)),
                ("ok", models.BooleanField(null=True)),
                ("server", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="netbox_linux_agent.server")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-pk",)},
        ),
    ]
