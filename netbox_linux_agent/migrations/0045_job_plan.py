from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0044_cron_common")]

    operations = [migrations.AddField(model_name="job", name="plan", field=models.JSONField(blank=True, default=dict))]
