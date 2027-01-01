from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0040_base_own")]

    operations = [migrations.AddField(model_name="server", name="crons", field=models.JSONField(blank=True, default=list, editable=False))]
