from django.db import migrations


def only_envelope(apps, schema_editor):
    """Every stored password is an envelope now. Who has just printed the present one stays among those who may see it."""
    Event = apps.get_model("netbox_linux_agent", "AuditEvent")
    for rec in apps.get_model("netbox_linux_agent", "RootPassword").objects.exclude(secret="", pending=[]):
        if rec.envelope and rec.changed:
            for pk in set(Event.objects.filter(server_id=rec.server_id, code="envelope_shown", created__gte=rec.changed, user__isnull=False).values_list("user", flat=True)):
                rec.users.add(pk)
        rec.envelope = True
        rec.save()


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0024_envelope_stored_mail")]

    operations = [migrations.RunPython(only_envelope, migrations.RunPython.noop, elidable=True)]
