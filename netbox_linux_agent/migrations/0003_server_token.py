from django.db import migrations, models


def drop_waiting(apps, schema_editor):
    """0.2.0 registrations nobody approved: they hold no data and there is no approval any more."""
    apps.get_model("netbox_linux_agent", "Server").objects.exclude(status="approved").delete()


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0002_enrollment")]

    operations = [
        migrations.RunPython(drop_waiting, migrations.RunPython.noop),
        migrations.RemoveField(model_name="server", name="status"),
        migrations.RemoveField(model_name="settings", name="enroll_token"),
        migrations.AddField(model_name="server", name="next_key", field=models.CharField(blank=True, db_index=True, editable=False, max_length=64)),
        migrations.AddField(model_name="server", name="machine", field=models.CharField(blank=True, editable=False, max_length=64)),
    ]
