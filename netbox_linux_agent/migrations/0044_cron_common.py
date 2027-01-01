import django.db.models.deletion
from django.db import migrations, models


def split(apps, schema_editor):
    """A line for exactly one server was made for that server: it is its own, the menu Cron has only the common ones."""
    for x in apps.get_model("netbox_linux_agent", "CronEntry").objects.filter(everywhere=False):
        servers = list(x.servers.all()[:2])
        if len(servers) == 1:
            x.only = servers[0]
            x.save()
            x.servers.clear()


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0043_offers")]

    operations = [
        migrations.AddField(model_name="server", name="cron_files", field=models.JSONField(blank=True, default=list, editable=False)),
        migrations.AddField(model_name="cronentry", name="only", field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="own_cron", to="netbox_linux_agent.server")),
        migrations.AlterField(model_name="cronentry", name="name", field=models.CharField(max_length=60)),
        migrations.RunPython(split, migrations.RunPython.noop),
    ]
