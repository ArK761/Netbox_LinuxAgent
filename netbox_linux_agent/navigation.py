from netbox.plugins import PluginMenu, PluginMenuItem

from .i18n import t_lazy


def _item(link, sk, en, perm):
    return PluginMenuItem(link=f"plugins:netbox_linux_agent:{link}", link_text=t_lazy(sk, en), permissions=[f"netbox_linux_agent.{perm}"])


menu = PluginMenu(
    label="Linux Agent",
    groups=(("Linux Agent", (
        _item("servers", "Servery", "Servers", "view_server"),
        _item("testing", "Testovacie servery", "Test servers", "view_server"),
        _item("packages", "Hľadať balíčky", "Find packages", "view_server"),
        _item("base_equipment", "Inštalovať / Odinštalovať", "Install / Uninstall", "manage_server"),
        _item("cron", "Cron", "Cron", "manage_server"),
        _item("sources", "Zdroje balíkov", "Sources of packages", "manage_server"),
        _item("companies", "Firmy", "Companies", "manage_server"),
        _item("important", "Dôležité účty", "Important accounts", "manage_server"),
        _item("persons", "Prístupy", "Access", "manage_server"),
        _item("keys", "SSH kľúče", "SSH keys", "manage_server"),
        _item("account_switch", "Správa účtov", "Managing of accounts", "manage_server"),
        _item("jobs", "Úlohy", "Jobs", "view_job"),
        _item("audit", "Audit", "Audit log", "manage_server"),
        _item("mail", "Mail", "Mail", "manage_server"),
        _item("settings", "Nastavenia", "Settings", "manage_server"),
    )),),
    icon_class="mdi mdi-penguin",
)
