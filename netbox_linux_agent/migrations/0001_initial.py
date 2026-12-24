
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("dcim", "0003_squashed_0130"),
        ("virtualization", "0001_squashed_0022"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Settings",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("language", models.CharField(default="sk", max_length=2)),
                (
                    "interval",
                    models.PositiveIntegerField(
                        default=60,
                        validators=[
                            django.core.validators.MinValueValidator(10),
                            django.core.validators.MaxValueValidator(3600),
                        ],
                    ),
                ),
                (
                    "inventory_minutes",
                    models.PositiveIntegerField(
                        default=60,
                        validators=[
                            django.core.validators.MinValueValidator(5),
                            django.core.validators.MaxValueValidator(1440),
                        ],
                    ),
                ),
            ],
            options={
                "verbose_name": "settings",
                "verbose_name_plural": "settings",
            },
        ),
        migrations.CreateModel(
            name="Server",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("name", models.CharField(max_length=100, unique=True)),
                ("enabled", models.BooleanField(default=True)),
                (
                    "key_hash",
                    models.CharField(
                        blank=True, db_index=True, editable=False, max_length=64
                    ),
                ),
                (
                    "agent_version",
                    models.CharField(blank=True, editable=False, max_length=20),
                ),
                ("allow_updates", models.BooleanField(default=True, editable=False)),
                (
                    "ip",
                    models.GenericIPAddressField(blank=True, editable=False, null=True),
                ),
                (
                    "last_seen",
                    models.DateTimeField(blank=True, editable=False, null=True),
                ),
                (
                    "last_inventory",
                    models.DateTimeField(blank=True, editable=False, null=True),
                ),
                ("system", models.JSONField(blank=True, default=dict, editable=False)),
                (
                    "software",
                    models.JSONField(blank=True, default=list, editable=False),
                ),
                ("users", models.JSONField(blank=True, default=list, editable=False)),
                (
                    "services",
                    models.JSONField(blank=True, default=list, editable=False),
                ),
                ("ports", models.JSONField(blank=True, default=list, editable=False)),
                ("reboot_required", models.BooleanField(default=False, editable=False)),
                ("repo_error", models.TextField(blank=True, editable=False)),
                ("n_packages", models.PositiveIntegerField(default=0, editable=False)),
                ("n_updates", models.PositiveIntegerField(default=0, editable=False)),
                ("n_security", models.PositiveIntegerField(default=0, editable=False)),
                (
                    "device",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="linux_agent",
                        to="dcim.device",
                    ),
                ),
                (
                    "virtual_machine",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="linux_agent",
                        to="virtualization.virtualmachine",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="Package",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("name", models.CharField(db_index=True, max_length=200)),
                ("version", models.CharField(max_length=200)),
                ("arch", models.CharField(blank=True, max_length=30)),
                ("summary", models.CharField(blank=True, max_length=200)),
                ("manual", models.BooleanField(default=False)),
                ("new_version", models.CharField(blank=True, max_length=200)),
                ("security", models.BooleanField(default=False)),
                (
                    "server",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="packages",
                        to="netbox_linux_agent.server",
                    ),
                ),
            ],
            options={
                "ordering": ("name", "arch", "pk"),
            },
        ),
        migrations.CreateModel(
            name="Job",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("action", models.CharField(max_length=20)),
                ("packages", models.JSONField(blank=True, default=list)),
                ("status", models.CharField(default="queued", max_length=10)),
                ("output", models.TextField(blank=True)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("started", models.DateTimeField(blank=True, null=True)),
                ("finished", models.DateTimeField(blank=True, null=True)),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "server",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="jobs",
                        to="netbox_linux_agent.server",
                    ),
                ),
            ],
            options={
                "ordering": ("-pk",),
            },
        ),
    ]
