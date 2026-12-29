from django.db import migrations, models


def keep(apps, schema_editor):
    """The text written until now belongs to the language of the plugin."""
    st = apps.get_model("netbox_linux_agent", "Settings").objects.filter(pk=1, language="en").first()
    if st:
        st.notice_text, st.notice_text_en = "", st.notice_text
        st.save()
        apps.get_model("netbox_linux_agent", "Server").objects.update(notice_lang="en")


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0021_mail")]

    operations = [
        migrations.AddField(model_name="settings", name="notice_text_en", field=models.TextField(blank=True, default="", max_length=1000)),
        migrations.AddField(model_name="server", name="notice_lang", field=models.CharField(choices=[("sk", "Slovenčina"), ("en", "English")], default="sk", max_length=2)),
        migrations.RunPython(keep, migrations.RunPython.noop, elidable=True),
    ]
