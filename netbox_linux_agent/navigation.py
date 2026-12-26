from netbox.plugins import PluginMenu, PluginMenuItem

from .i18n import t_lazy


def _item(link, sk, en, perm):
    return PluginMenuItem(link=f"plugins:netbox_linux_agent:{link}", link_text=t_lazy(sk, en), permissions=[f"netbox_linux_agent.{perm}"])


menu = PluginMenu(
    label="Linux Agent",
    groups=(("Linux Agent", (
        _item("servers", "Servery", "Servers", "view_server"),
        _item("packages", "Hľadať balíčky", "Find packages", "view_server"),
        _item("keys", "SSH kľúče", "SSH keys", "manage_server"),
        _item("jobs", "Úlohy", "Jobs", "view_job"),
        _item("audit", "Audit", "Audit log", "manage_server"),
        _item("settings", "Nastavenia", "Settings", "change_settings"),
    )),),
    icon_class="mdi mdi-penguin",
)
