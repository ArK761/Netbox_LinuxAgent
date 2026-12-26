import datetime

from django import template
from django.utils import timezone
from django.utils.html import format_html

from ..i18n import t as _t
from ..version import __version__, git_ref

register = template.Library()


@register.simple_tag
def t(sk, en):
    return _t(sk, en)


@register.simple_tag
def plugin_version():
    """Version badge of every plugin page: version + the commit it was installed from (like the ISC DHCP plugin)."""
    ref = git_ref()
    return format_html('<span id="linux-agent-version" class="badge text-bg-primary" title="{}">Linux Agent v{}{}</span>',
                       ref, __version__, "" if ref == "main" else " · " + ref[:7])


@register.filter
def ago(when):
    if not when:
        return _t("nikdy", "never")
    s = int((timezone.now() - when).total_seconds())
    for size, sk, en in ((86400, "d", "d"), (3600, "h", "h"), (60, "min", "min")):
        if s >= size:
            return _t(f"pred {s // size} {sk}", f"{s // size} {en} ago")
    return _t("teraz", "now")


@register.filter
def unixtime(ts):
    return timezone.localtime(datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)).strftime("%d.%m.%Y %H:%M") if ts else ""


@register.filter
def duration(seconds):
    d, h = divmod(int(seconds or 0) // 3600, 24)
    return f"{d} d {h} h"


@register.filter
def gib(n):
    return f"{(n or 0) / 1024 ** 3:.1f} GB"


def _badge(color, text):
    return format_html('<span class="badge text-bg-{}">{}</span>', color, text)


@register.simple_tag
def online(server):
    if not server.enabled:
        return _badge("secondary", _t("vypnutý", "disabled"))
    if not server.last_seen:
        return _badge("secondary", _t("bez agenta", "no agent"))
    if server.rebooting:
        return _badge("blue", _t("reštartuje sa", "rebooting"))
    return _badge("green", "online") if server.online else _badge("red", "offline")


@register.filter
def level(value):
    return _badge(*{
        "root": ("red", "root"),
        "admin": ("red", _t("správca (sudo všetko)", "administrator (full sudo)")),
        "root_group": ("orange", _t("root cez skupinu", "root through a group")),
        "limited": ("yellow", _t("obmedzené sudo", "limited sudo")),
        "user": ("secondary", _t("bežný", "regular")),
    }.get(value, ("secondary", value)))


@register.filter
def password(value):
    return {"set": _t("nastavené", "set"), "locked": _t("zamknuté", "locked"), "none": _t("BEZ HESLA", "NO PASSWORD")}.get(value, "?")


@register.filter
def kind(value):
    return {"dir": _t("adresár", "directory"), "bin": _t("program", "program")}.get(value, value)


@register.filter
def action(value):
    return {"key_add": _t("Pridať SSH kľúč", "Add an SSH key"), "key_remove": _t("Odobrať SSH kľúč", "Remove an SSH key"),
            "key_pause": _t("Pozastaviť SSH kľúč", "Pause an SSH key"), "key_resume": _t("Obnoviť SSH kľúč", "Resume an SSH key"),
            "user_lock": _t("Zablokovať používateľa", "Lock a user"), "user_unlock": _t("Odblokovať používateľa", "Unlock a user"),
            "dist_check": _t("Kontrola dist-upgrade", "Check dist-upgrade"), "dist_upgrade": "dist-upgrade", "reboot": _t("Reštart servera", "Server reboot"), "refresh": _t("Načítať znova", "Refresh"), "update_all": _t("Aktualizovať všetko", "Update everything"),
            "update_security": _t("Bezpečnostné aktualizácie", "Security updates"),
            "update_packages": _t("Aktualizovať vybrané", "Update selected"), "update_agent": _t("Aktualizovať agenta", "Update the agent")}.get(value, value)


@register.filter
def status(value):
    return _badge(*{"queued": ("secondary", _t("čaká na agenta", "waiting for the agent")), "sent": ("blue", _t("odoslaná", "sent")),
                    "running": ("blue", _t("beží", "running")), "ok": ("green", "OK"), "failed": ("red", _t("chyba", "failed")),
                    "cancelled": ("secondary", _t("zrušená", "cancelled"))}.get(value, ("secondary", value)))


@register.filter
def disk_color(pct):
    return "red" if pct >= 85 else "yellow" if pct >= 60 else "green"


@register.filter
def event(e):
    """Text of an audit event."""
    if e.code.startswith(("job_", "done_")):
        kind, name = e.code.split("_", 1)
        return (_t("Úloha: ", "Job: ") if kind == "job" else _t("Dokončené: ", "Finished: ")) + action(name)
    return {
        "enroll": _t("Nový server žiada o potvrdenie", "A new server asks for approval"), "approve": _t("Server potvrdený", "Server approved"),
        "reject": _t("Server odmietnutý", "Server rejected"), "token": _t("Vygenerovaný nový token", "New token generated"),
        "edit": _t("Server upravený", "Server edited"), "delete": _t("Server zmazaný z NetBoxu", "Server deleted from NetBox"),
        "cancel": _t("Úloha zrušená", "Job cancelled"), "agent_fetch": _t("Stiahnutá nová verzia agenta", "New agent downloaded"),
        "settings": _t("Zmenené nastavenia", "Settings changed"),
        "seen_user_new": _t("Na serveri pribudol používateľ", "New user on the server"), "seen_user_gone": _t("Na serveri zmizol používateľ", "User gone from the server"),
        "seen_rights": _t("Na serveri sa zmenili práva", "Rights changed on the server"), "seen_locked": _t("Na serveri je zablokovaný používateľ", "User locked on the server"),
        "seen_unlocked": _t("Na serveri je odblokovaný používateľ", "User unlocked on the server"),
        "seen_key_new": _t("Na serveri pribudol SSH kľúč", "New SSH key on the server"), "seen_key_gone": _t("Na serveri zmizol SSH kľúč", "SSH key gone from the server"),
        "seen_key_paused": _t("Na serveri je pozastavený SSH kľúč", "SSH key paused on the server"), "seen_key_resumed": _t("Na serveri je obnovený SSH kľúč", "SSH key resumed on the server"),
        "seen_reboot": _t("Server sa reštartoval", "The server was rebooted"), "seen_agent": _t("Zmenila sa verzia agenta", "Agent version changed"),
        "accounts_on": _t("Zapnutá správa účtov na serveri", "Managing of accounts switched on"),
        "accounts_off": _t("Vypnutá správa účtov na serveri", "Managing of accounts switched off"),
        "seen_accounts_on": _t("Agent už vie spravovať účty", "The agent can manage accounts now"),
        "seen_accounts_off": _t("Na serveri zakázaná správa účtov", "Managing of accounts forbidden on the server"),
    }.get(e.code, e.code)


@register.filter
def strength(key):
    """Badge weak / medium / strong of an SSH key, the reason in the tooltip."""
    from ..accounts import key_strength

    size = f"RSA {key['bits']} bit" if key["type"] == "ssh-rsa" else "DSA" if key["type"] == "ssh-dss" else key["type"]
    color, text, why = (
        ("red", _t("slabý", "weak"), _t("dá sa prelomiť, vymeň ho za nový", "can be broken, replace it")),
        ("orange", _t("stredný", "medium"), _t("zatiaľ stačí, nový sprav radšej ed25519", "enough for now, make the next one ed25519")),
        ("green", _t("silný", "strong"), _t("v poriadku", "fine")),
    )[key_strength(key)]
    return format_html('<span class="badge text-bg-{}" title="{}: {}">{}</span>', color, size, why, text)
