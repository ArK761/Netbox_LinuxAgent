from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0030_backup_contents")]

    operations = [
        migrations.AddField("settings", "people_from", models.CharField(blank=True, choices=[("contacts", "contacts"), ("users", "users"), ("both", "both")], default="", max_length=10)),
    ]
