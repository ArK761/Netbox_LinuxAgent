from django.db import migrations, models


def move(apps, schema_editor):
    """Protected accounts become operational (frozen). How they look now is remembered with the next data from the agent (ops.seen).
    Root has the envelope and the account of a person belongs to the person: these two are never frozen, so they are left out."""
    people = set(apps.get_model("netbox_linux_agent", "AccountOwner").objects.filter(service=False).values_list("server_id", "username"))
    for srv in apps.get_model("netbox_linux_agent", "Server").objects.exclude(critical=[]):
        users = {u["name"]: u for u in srv.users}
        srv.frozen = {name: {} for name in srv.critical if (srv.pk, name) not in people and users.get(name, {}).get("uid", 1) and not users.get(name, {}).get("code")}
        srv.save(update_fields=["frozen"])


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0037_pin_history")]

    operations = [
        migrations.AddField(model_name="server", name="frozen", field=models.JSONField(blank=True, default=dict, editable=False)),
        migrations.AddField(model_name="server", name="ignored", field=models.JSONField(blank=True, default=dict, editable=False)),
        migrations.RunPython(move, migrations.RunPython.noop),
        migrations.RemoveField(model_name="server", name="critical"),
    ]
