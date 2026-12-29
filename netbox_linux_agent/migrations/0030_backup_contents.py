from django.db import migrations, models


def reports(apps, schema_editor):
    """Backups made by 0.9.7: what the agent found is still in the job."""
    Job = apps.get_model("netbox_linux_agent", "Job")
    for rec in apps.get_model("netbox_linux_agent", "AccountBackup").objects.filter(report=""):
        job = Job.objects.filter(server_id=rec.server_id, action="user_check", status="ok", params__user=rec.username, created__lte=rec.created).order_by("-pk").first()
        if job:
            rec.report = job.output
            rec.save(update_fields=["report"])


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0029_accountbackup")]

    operations = [
        migrations.AddField("accountbackup", "report", models.TextField(blank=True, default="")),
        migrations.AddField("accountbackup", "files", models.JSONField(blank=True, default=dict)),
        migrations.RunPython(reports, migrations.RunPython.noop),
    ]
