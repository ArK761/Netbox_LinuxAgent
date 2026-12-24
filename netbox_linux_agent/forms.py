from dcim.models import Device
from django import forms
from utilities.forms.fields import DynamicModelChoiceField
from virtualization.models import VirtualMachine

from .i18n import t
from .models import Server, Settings


class ServerForm(forms.ModelForm):
    device = DynamicModelChoiceField(queryset=Device.objects.all(), required=False)
    virtual_machine = DynamicModelChoiceField(queryset=VirtualMachine.objects.all(), required=False)

    class Meta:
        model = Server
        fields = ("name", "device", "virtual_machine", "enabled")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, text in (("name", t("Názov", "Name")), ("device", t("Zariadenie v NetBoxe", "NetBox device")),
                           ("virtual_machine", t("Virtuálny stroj v NetBoxe", "NetBox virtual machine")), ("enabled", t("Zapnutý", "Enabled"))):
            self.fields[name].label = text
        self.fields["device"].help_text = t("Nepovinné. Stav sa potom ukáže aj na stránke zariadenia.",
                                            "Optional. The state is then shown on the device page too.")

    def clean(self):
        data = super().clean()
        if data.get("device") and data.get("virtual_machine"):
            raise forms.ValidationError(t("Vyber zariadenie alebo virtuálny stroj, nie oboje.", "Choose a device or a virtual machine, not both."))
        return data


class SettingsForm(forms.ModelForm):
    class Meta:
        model = Settings
        fields = ("language", "interval", "inventory_minutes")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["language"].label = t("Jazyk", "Language")
        self.fields["interval"].label = t("Ako často sa agent hlási (sekundy, 10 – 3600)", "How often the agent reports (seconds, 10 – 3600)")
        self.fields["inventory_minutes"].label = t("Ako často posiela celý zoznam (minúty, 5 – 1440)",
                                                   "How often it sends the full inventory (minutes, 5 – 1440)")
