from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0004_server_approval")]

    operations = [
        migrations.AddField(model_name="settings", name="agent_version", field=models.CharField(blank=True, default="", editable=False, max_length=20)),
        migrations.AddField(model_name="settings", name="agent_source", field=models.TextField(blank=True, default="", editable=False)),
    ]
