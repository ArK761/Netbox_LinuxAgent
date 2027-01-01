from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0039_care_role")]

    operations = [
        migrations.AddField(model_name="settings", name="base_remove", field=models.TextField(blank=True, default="")),
        migrations.AddField(model_name="server", name="base_own", field=models.JSONField(blank=True, default=dict, editable=False)),
    ]
