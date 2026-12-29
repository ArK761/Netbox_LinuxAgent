from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0005_agent_file")]

    operations = [
        migrations.AddField(model_name="package", name="held", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="package", name="held_version", field=models.CharField(blank=True, default="", max_length=200)),
    ]
