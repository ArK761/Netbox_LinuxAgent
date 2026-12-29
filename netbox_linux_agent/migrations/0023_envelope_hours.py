from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0022_notice_language")]

    operations = [
        migrations.AddField(model_name="settings", name="envelope_hours", field=models.PositiveSmallIntegerField(
            choices=[(1, "1"), (6, "6"), (12, "12"), (24, "24"), (48, "48"), (168, "168")], default=24)),
    ]
