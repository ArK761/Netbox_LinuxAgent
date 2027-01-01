from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0041_crons")]

    operations = [
        migrations.AddField(model_name="server", name="cron_plan", field=models.JSONField(blank=True, default=dict, editable=False)),
        migrations.CreateModel(
            name="CronEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60, unique=True)),
                ("when", models.CharField(max_length=100)),
                ("user", models.CharField(default="root", max_length=32)),
                ("command", models.CharField(max_length=500)),
                ("replace", models.BooleanField(default=True)),
                ("everywhere", models.BooleanField(default=False)),
                ("servers", models.ManyToManyField(blank=True, related_name="cron_entries", to="netbox_linux_agent.server")),
            ],
            options={"ordering": ("name",)},
        ),
    ]
