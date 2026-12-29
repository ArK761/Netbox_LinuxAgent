from django.core.validators import MaxValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0027_person_email_active")]

    operations = [
        migrations.AddField(model_name="server", name="login_hours", field=models.PositiveSmallIntegerField(default=12, validators=[MaxValueValidator(24)])),
        migrations.AddField(model_name="server", name="root_hours", field=models.PositiveSmallIntegerField(default=4, validators=[MaxValueValidator(24)])),
        migrations.RemoveField(model_name="person", name="key_format"),
    ]
