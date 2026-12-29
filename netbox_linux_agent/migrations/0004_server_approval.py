from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0003_server_token")]

    operations = [
        migrations.AddField(model_name="server", name="status", field=models.CharField(default="approved", editable=False, max_length=10)),
    ]
