from dcim.models import Device
from django import forms
from utilities.forms.fields import DynamicModelChoiceField
from virtualization.models import VirtualMachine

from .accounts import can_manage, pin_installed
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
        fields = ("language", "interval", "inventory_minutes", "pin_integration", "accounts_enabled")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        if not can_manage(user):
            del self.fields["accounts_enabled"], self.fields["pin_integration"]
        else:
            pin = self.fields["pin_integration"]
            pin.label = t("Integrácia s NetBox UserPIN", "Integration with NetBox UserPIN")
            pin.disabled = not pin_installed()
            pin.help_text = t("Do Linux Agenta sa vstupuje iba s PIN. Kto má prístup, určíš v UserPIN v Chránených oblastiach (oblasť Linux Agent).",
                              "Linux Agent is entered only with a PIN. Who has access is set in UserPIN, Protected areas (area Linux Agent).") if pin_installed() \
                else t("Plugin NetBox_UserPIN nie je nainštalovaný.", "The plugin NetBox_UserPIN is not installed.")
            field = self.fields["accounts_enabled"]
            field.label = t("Správa SSH kľúčov a používateľov na serveroch", "Management of SSH keys and users on the servers")
            field.disabled = not pin_installed()
            field.help_text = t("Potrebuje zapnutú integráciu s UserPIN, každú zmenu treba potvrdiť PIN a 2FA. Na každom serveri ju ešte povolí root: ",
                                "Needs the integration with UserPIN, every change has to be confirmed with PIN and 2FA. On every server root must allow it too: ") \
                + "sudo netbox-linux-agent --set ALLOW_ACCOUNTS yes" if pin_installed() \
                else t("Potrebuje plugin NetBox_UserPIN.", "Needs the plugin NetBox_UserPIN.")
        self.fields["language"].label = t("Jazyk", "Language")
        self.fields["interval"].label = t("Ako často sa agent hlási (sekundy, 10 – 3600)", "How often the agent reports (seconds, 10 – 3600)")
        self.fields["inventory_minutes"].label = t("Ako často posiela celý zoznam (minúty, 5 – 1440)",
                                                   "How often it sends the full inventory (minutes, 5 – 1440)")

    def clean(self):
        data = super().clean()
        if data.get("accounts_enabled") and not data.get("pin_integration"):
            self.add_error("accounts_enabled", t("Najprv zapni integráciu s NetBox UserPIN.", "Switch on the integration with NetBox UserPIN first."))
        return data
