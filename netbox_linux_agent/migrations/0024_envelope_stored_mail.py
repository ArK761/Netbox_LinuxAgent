from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0023_envelope_hours")]

    operations = [
        migrations.AddField(model_name="settings", name="envelope_stored_mail", field=models.BooleanField(default=True)),
    ]
