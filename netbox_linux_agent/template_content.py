from netbox.plugins import PluginTemplateExtension

from .accounts import can_view
from .models import Server


class LinuxPanel(PluginTemplateExtension):
    """State of the agent on the page of the linked device / virtual machine."""
    models = ["dcim.device", "virtualization.virtualmachine"]

    def right_page(self):
        if not can_view(self.context["request"].user):
            return ""
        obj = self.context["object"]
        field = "device" if obj._meta.model_name == "device" else "virtual_machine"
        srv = Server.objects.filter(**{field: obj}).first()
        return self.render("netbox_linux_agent/panel.html", {"server": srv}) if srv else ""


template_extensions = [LinuxPanel]
