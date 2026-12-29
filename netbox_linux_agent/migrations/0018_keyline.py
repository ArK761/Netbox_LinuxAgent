from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("netbox_linux_agent", "0017_notice"),
    ]

    operations = [
        migrations.CreateModel(
            name="KeyLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ("fp", models.CharField(max_length=100, unique=True)),
                ("secret", models.TextField()),
            ],
        ),
    ]
