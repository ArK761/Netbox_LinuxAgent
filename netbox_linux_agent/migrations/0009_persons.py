import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("netbox_linux_agent", "0008_server_accounts_on"),
        ("tenancy", "0002_squashed_0011"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="server",
            name="no_update",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="server",
            name="no_update_reason",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
        migrations.AddField(
            model_name="server",
            name="no_update_since",
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="settings",
            name="admin_contact",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
        migrations.AddField(
            model_name="settings",
            name="keep_days",
            field=models.PositiveIntegerField(
                default=365,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(3650),
                ],
            ),
        ),
        migrations.AddField(
            model_name="settings",
            name="key_text",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="settings",
            name="pin_text",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.CreateModel(
            name="Person",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("name", models.CharField(max_length=150)),
                ("login", models.CharField(max_length=32, unique=True)),
                ("email", models.EmailField(max_length=254, unique=True)),
                ("phone", models.CharField(max_length=50)),
                ("key_format", models.CharField(default="ppk", max_length=10)),
                ("source", models.CharField(max_length=10)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("verified", models.DateTimeField(blank=True, null=True)),
                ("ended", models.DateTimeField(blank=True, null=True)),
                ("pin_sent", models.DateTimeField(blank=True, null=True)),
                (
                    "pin_digest",
                    models.CharField(blank=True, default="", max_length=200),
                ),
                ("pin_second", models.TextField(blank=True, default="")),
                ("pin_tries", models.PositiveIntegerField(default=0)),
                ("pin_told", models.DateTimeField(blank=True, null=True)),
                ("pub_key", models.TextField(blank=True, default="")),
                ("own_key", models.BooleanField(default=False)),
                ("file_ppk", models.TextField(blank=True, default="")),
                ("file_openssh", models.TextField(blank=True, default="")),
                ("key_sent", models.DateTimeField(blank=True, null=True)),
                (
                    "contact",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="tenancy.contact",
                    ),
                ),
                (
                    "user",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("name", "pk"),
            },
        ),
        migrations.CreateModel(
            name="KeyOwner",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("fp", models.CharField(max_length=100, unique=True)),
                ("service", models.BooleanField(default=False)),
                ("mailed", models.BooleanField(default=False)),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="keys",
                        to="netbox_linux_agent.person",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="AccountOwner",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False
                    ),
                ),
                ("username", models.CharField(max_length=200)),
                ("service", models.BooleanField(default=False)),
                (
                    "server",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="account_owners",
                        to="netbox_linux_agent.server",
                    ),
                ),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="accounts",
                        to="netbox_linux_agent.person",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("server", "username"), name="linux_agent_account_owner"
                    )
                ],
            },
        ),
    ]
