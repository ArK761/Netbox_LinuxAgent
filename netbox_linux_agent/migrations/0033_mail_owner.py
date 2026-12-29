from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0032_person_kind")]

    operations = [
        migrations.AddField("settings", "mail_owner", models.BooleanField(default=True)),
    ]
