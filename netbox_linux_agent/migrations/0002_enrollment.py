
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("netbox_linux_agent", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="server",
            name="allow_self_update",
            field=models.BooleanField(default=True, editable=False),
        ),
        migrations.AddField(
            model_name="server",
            name="status",
            field=models.CharField(default="approved", editable=False, max_length=10),
        ),
        migrations.AddField(
            model_name="settings",
            name="enroll_token",
            field=models.CharField(blank=True, editable=False, max_length=64),
        ),
    ]
