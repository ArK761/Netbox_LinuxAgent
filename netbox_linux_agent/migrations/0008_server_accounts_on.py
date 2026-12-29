from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0007_accounts")]

    operations = [
        migrations.AddField(model_name="server", name="accounts_on", field=models.BooleanField(default=False, editable=False)),
    ]
