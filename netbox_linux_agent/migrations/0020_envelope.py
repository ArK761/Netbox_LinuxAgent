from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("netbox_linux_agent", "0019_restored"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="rootpassword", name="envelope", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="rootpassword", name="made", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="rootpassword", name="stored", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="rootpassword", name="stored_by", field=models.CharField(blank=True, default="", max_length=150)),
        migrations.AddField(model_name="rootpassword", name="told", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="rootpassword", name="mail_to", field=models.ManyToManyField(blank=True, related_name="+", to=settings.AUTH_USER_MODEL)),
    ]
