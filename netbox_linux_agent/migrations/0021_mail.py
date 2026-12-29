import django.core.validators
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("netbox_linux_agent", "0020_envelope"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="settings", name="mail_server", field=models.CharField(blank=True, default="", max_length=253)),
        migrations.AddField(model_name="settings", name="mail_port", field=models.PositiveIntegerField(default=587, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(65535)])),
        migrations.AddField(model_name="settings", name="mail_security", field=models.CharField(choices=[("starttls", "STARTTLS"), ("ssl", "SSL/TLS")], default="starttls", max_length=10)),
        migrations.AddField(model_name="settings", name="mail_user", field=models.CharField(blank=True, default="", max_length=255)),
        migrations.AddField(model_name="settings", name="mail_password", field=models.TextField(blank=True, default="", editable=False)),
        migrations.AddField(model_name="settings", name="mail_from", field=models.EmailField(blank=True, default="", max_length=254)),
        migrations.AddField(model_name="settings", name="mail_name", field=models.CharField(blank=True, default="", max_length=100)),
        migrations.AddField(model_name="settings", name="mail_admins", field=models.ManyToManyField(blank=True, related_name="+", to=settings.AUTH_USER_MODEL)),
    ]
