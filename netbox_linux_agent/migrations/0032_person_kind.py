import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL), ("netbox_linux_agent", "0031_people_from")]

    operations = [
        migrations.AddField("person", "kind", models.CharField(blank=True, choices=[("la", "la"), ("lu", "lu")], default="", max_length=2)),
        migrations.AlterField("person", "user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AlterField("person", "contact", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="tenancy.contact")),
        migrations.RemoveConstraint("person", "netbox_linux_agent_person_email"),
        migrations.AddConstraint("person", models.UniqueConstraint(condition=models.Q(("ended", None)), fields=("email", "kind"), name="netbox_linux_agent_person_email_kind")),
    ]
