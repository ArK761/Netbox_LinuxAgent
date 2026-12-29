from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0025_envelope_only")]

    operations = [
        migrations.AddField(model_name="server", name="cover", field=models.CharField(blank=True, max_length=12, null=True, unique=True)),
    ]
