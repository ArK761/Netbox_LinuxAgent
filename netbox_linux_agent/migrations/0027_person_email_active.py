from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("netbox_linux_agent", "0026_server_cover")]

    operations = [
        migrations.AlterField(model_name="person", name="email", field=models.EmailField(max_length=254)),
        migrations.AddConstraint(model_name="person", constraint=models.UniqueConstraint(condition=models.Q(ended=None), fields=("email",), name="netbox_linux_agent_person_email")),
    ]
