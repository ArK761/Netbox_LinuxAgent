from django.db import migrations, models


def move(apps, schema_editor):
    """People chosen by name until now solve things there. Only people of a chosen department are shown now, so the department of each is chosen too."""
    Caretaker, Group = apps.get_model("netbox_linux_agent", "Caretaker"), apps.get_model("tenancy", "ContactGroup")
    parents = dict(Group.objects.values_list("pk", "parent"))
    Caretaker.objects.exclude(contact=None).update(role="works")
    for c in Caretaker.objects.exclude(contact=None).select_related("contact"):
        here = {"server_id": c.server_id, "username": c.username}
        chosen, mine, above = set(Caretaker.objects.filter(**here).exclude(group=None).values_list("group", flat=True)), sorted(c.contact.groups.values_list("pk", flat=True)), set()
        for pk in mine:
            while pk in parents and pk not in above:
                above.add(pk)
                pk = parents[pk]
        if mine and not above & chosen:
            Caretaker.objects.create(**here, group_id=mine[0])


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0038_ops"), ("tenancy", "0018_contact_groups")]

    operations = [
        migrations.AddField(model_name="caretaker", name="role", field=models.CharField(blank=True, choices=[("main", "main"), ("works", "works")], default="", max_length=10)),
        migrations.RunPython(move, migrations.RunPython.noop),
    ]
