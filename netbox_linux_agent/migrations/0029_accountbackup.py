import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0028_access")]

    operations = [
        migrations.CreateModel(name="AccountBackup", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
            ("username", models.CharField(max_length=200)),
            ("path", models.CharField(blank=True, default="", max_length=400)),
            ("size", models.BigIntegerField(default=0)),
            ("mac", models.CharField(blank=True, default="", max_length=64)),
            ("secret", models.TextField()),
            ("created", models.DateTimeField(auto_now_add=True)),
            ("opened", models.CharField(blank=True, default="", max_length=400)),
            ("restored", models.DateTimeField(blank=True, null=True)),
            ("made_by", models.CharField(blank=True, default="", max_length=150)),
            ("person", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="netbox_linux_agent.person")),
            ("server", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="backups", to="netbox_linux_agent.server")),
        ], options={"ordering": ("-created", "-pk")}),
    ]
