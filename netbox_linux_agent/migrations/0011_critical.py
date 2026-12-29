import django.db.models.deletion
from django.db import migrations, models


def mark(apps, schema_editor):
    """The accounts of companies run programs: critical from the beginning, the administrator can change it."""
    for a in apps.get_model("netbox_linux_agent", "CompanyAccount").objects.select_related("server"):
        srv = apps.get_model("netbox_linux_agent", "Server").objects.get(pk=a.server_id)
        srv.critical = sorted({*srv.critical, a.username})
        srv.save(update_fields=["critical"])


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0010_companies"), ("tenancy", "0002_squashed_0011")]

    operations = [
        migrations.AddField(model_name="server", name="critical", field=models.JSONField(blank=True, default=list)),
        migrations.CreateModel(
            name="Caretaker",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ("username", models.CharField(max_length=200)),
                ("contact", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="+", to="tenancy.contact")),
                ("group", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="+", to="tenancy.contactgroup")),
                ("server", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="caretakers", to="netbox_linux_agent.server")),
            ],
            options={"ordering": ("pk",)},
        ),
        migrations.RunPython(mark, migrations.RunPython.noop),
    ]
