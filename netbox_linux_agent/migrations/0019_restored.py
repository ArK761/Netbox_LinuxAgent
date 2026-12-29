from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("netbox_linux_agent", "0018_keyline"),
    ]

    operations = [
        migrations.AddField(model_name="server", name="stamp", field=models.PositiveBigIntegerField(default=0, editable=False)),
        migrations.AddField(model_name="server", name="restored", field=models.JSONField(blank=True, default=dict, editable=False)),
    ]
