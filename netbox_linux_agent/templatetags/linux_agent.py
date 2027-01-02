import datetime
import re

from django import template
from django.utils import timezone
from django.utils.html import format_html

from ..i18n import date as _date
from ..i18n import stamp
from ..i18n import t as _t
from ..version import REQUIREMENTS_FILE, __version__, git_ref, requirements_line, requirements_state

register = template.Library()


@register.simple_tag
def pin_on():
    """Is the PIN asked for adding and deleting of a server (accounts.confirm_server)?"""
    from ..accounts import pin_on

    return pin_on()


@register.simple_tag
def t(sk, en):
    return _t(sk, en)


@register.simple_tag(takes_context=True)
def plugin_version(context):
    """Version badge of every plugin page: version + the commit it was installed from (like the ISC DHCP plugin). Under it the box about
    /opt/netbox/local_requirements.txt in the same look: red on every page while the file must be changed, green only in the settings (owner)."""
    ref, (state, found) = git_ref(), requirements_state()
    match = getattr(context.get("request"), "resolver_match", None)
    badge = format_html('<div class="text-end"><span id="linux-agent-version" class="badge text-bg-primary" title="{}">Linux Agent v{}{}</span></div>',
                        ref, __version__, "" if ref == "main" else " · " + ref[:7])
    if state in ("ok", "unknown") and not (match and match.url_name == "settings"):
        return badge
    color, title, note = {
        "ok": ("success", _t("✓ OK – local_requirements.txt je správne", "✓ OK – local_requirements.txt is right"), ""),
        "wrong": ("danger", _t("✗ Aktualizuj local_requirements.txt", "✗ Update local_requirements.txt"), _t("Teraz je v ňom:", "It has now:")),
        "missing": ("danger", _t("✗ Doplň riadok do local_requirements.txt", "✗ Add the line to local_requirements.txt"), ""),
        "unknown": ("warning", _t("? local_requirements.txt sa nedá prečítať, skontroluj ho", "? local_requirements.txt cannot be read, check it"), ""),
    }[state]
    now = format_html('<div class="mt-2">{}</div><code class="text-danger bg-transparent p-0 text-break">{}</code>', note, found) if found else ""
    want = "" if state == "ok" else format_html('<div class="mt-2">{}</div>', _t("Má v ňom byť presne:", "It must have exactly:"))
    why = "" if state == "ok" else format_html('<div class="mt-2 text-secondary">{}</div>', _t(
        "Inak sa pri ďalšej aktualizácii NetBoxu nainštaluje stará verzia pluginu alebo žiadna.", "Otherwise the next upgrade of NetBox installs an old version of the plugin or none."))
    return badge + format_html(
        '<div id="linux-agent-file" class="border border-{} rounded p-3 mt-2 text-start"><div class="fs-3 fw-bold text-{}">{}</div><div>{}</div>{}{}'
        '<code id="linux-agent-line" class="user-select-all text-success bg-transparent p-0 fw-bold text-break">{}</code>{}</div>',
        color, color, title, REQUIREMENTS_FILE, now, want, requirements_line(), why)


@register.filter
def rights(r):
    from ..ops import rights_note
    return rights_note(r)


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
    return stamp(datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)) if ts else ""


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
def root_tab(server, user):
    """An administrator, or a person chosen to see the password of this server."""
    from .. import accounts, rootpw

    return server.status == "approved" and accounts.switched_on() and (accounts.can_manage(user) or rootpw.may_see(user).filter(server=server).exists())


@register.filter
def envelope_bad(server):
    from ..envelope import state
    from ..models import RootPassword

    return state(RootPassword.objects.filter(server=server).first()) not in ("", "ok")


@register.filter
def ops_tab(server):
    """The tab with the hammer: None = not shown, otherwise how many red things are there."""
    from .. import accounts, ops

    return ops.bad(server) if server.status == "approved" and accounts.switched_on() else None


@register.filter
def dt(x):
    """Date and time as the plugin settings say (EU / USA)."""
    return stamp(x) if x else ""


@register.filter
def dts(x):
    return stamp(x, seconds=True) if x else ""


@register.filter
def day(x):
    return _date(timezone.localtime(x) if isinstance(x, datetime.datetime) else x) if x else ""


@register.filter
def by_four(text):
    return [text[i:i + 4] for i in range(0, len(text), 4)]


@register.filter
def action(value):
    return {"key_add": _t("Pridať SSH kľúč", "Add an SSH key"), "key_remove": _t("Odobrať SSH kľúč", "Remove an SSH key"),
            "key_pause": _t("Pozastaviť SSH kľúč", "Pause an SSH key"), "key_resume": _t("Obnoviť SSH kľúč", "Resume an SSH key"),
            "login_on": _t("Zapnúť prihlásenie s kódom z mobilu", "Login with a code from the phone"), "login_pin": _t("Povoliť prvé prihlásenie", "Allow the first login"),
            "login_root": _t("Právo prejsť do roota", "Right to become root"), "login_set": _t("Ako dlho platí kód", "How long a code is valid"),
            "login_reset": _t("Reset 2FA", "Reset of 2FA"), "login_unblock": _t("Odblokovať prihlásenie", "Unblock the login"), "login_time": _t("Kalendár účtu", "Calendar of an account"),
            "user_add": _t("Vytvoriť účet", "Make an account"),
            "root_ssh": _t("Root cez SSH iba kľúčom", "Root over SSH only with a key"),
            "root_password": _t("Nové heslo roota", "New password of root"),
            "sys_fix": _t("Opraviť systémový účet", "Repair an account of the system"),
            "sudo_set": _t("Práva sudo", "Rights with sudo"), "prog_add": _t("Vytvoriť účet programu", "Make an account of a program"), "prog_inner": _t("Prihlásenie na účet iba zvnútra", "Login to the account only from inside"), "prog_who": _t("Kto smie do účtu programu", "Who may enter an account of a program"),
            "user_check": _t("Skontrolovať väzby účtu", "Check the connections of an account"), "user_delete": _t("Zmazať účet", "Delete an account"), "user_leftover": _t("Zmazať účet po odinštalovanom programe", "Delete the account of an uninstalled program"),
            "backup_list": _t("Zobraziť obsah zálohy účtu", "Show the contents of the backup of an account"), "backup_open": _t("Rozbaliť zálohu účtu", "Decrypt the backup of an account"), "backup_restore": _t("Obnoviť účet zo zálohy", "Restore an account from the backup"),
            "backup_delete": _t("Zmazať zálohu účtu", "Delete the backup of an account"),
            "user_lock": _t("Zablokovať používateľa", "Lock a user"), "user_unlock": _t("Odblokovať používateľa", "Unlock a user"),
            "base_check": _t("Kontrola: inštalovať / odinštalovať", "Check: install / uninstall"), "base_apply": _t("Inštalovať / Odinštalovať", "Install / Uninstall"),
            "plans_back": _t("Vrátiť plánované úlohy späť", "Put planned jobs back"), "cron_check": _t("Kontrola cronu", "Check of cron"), "cron_apply": _t("Zápis do cronu", "Writing to cron"), "cron_drop": _t("Zmazať riadok z cronu", "Delete a line of cron"), "cron_restore": _t("Cron vrátiť späť", "Cron back as it was"),
            "source_set": _t("Pridať zdroj balíkov", "Add a source of packages"), "source_off": _t("Vypnúť zdroj balíkov", "Switch off a source of packages"),
            "dist_check": _t("Kontrola dist-upgrade", "Check dist-upgrade"), "dist_upgrade": "dist-upgrade", "reboot": _t("Reštart servera", "Server reboot"), "refresh": _t("Načítať znova", "Refresh"), "update_all": _t("Aktualizovať všetko", "Update everything"),
            "update_security": _t("Bezpečnostné aktualizácie", "Security updates"),
            "update_packages": _t("Aktualizovať vybrané", "Update selected"), "update_agent": _t("Aktualizovať agenta", "Update the agent")}.get(value, value)


@register.filter
def status(value):
    return _badge(*{"queued": ("secondary", _t("čaká na agenta", "waiting for the agent")), "sent": ("blue", _t("odoslaná", "sent")),
                    "running": ("blue", _t("beží", "running")), "ok": ("green", "OK"), "failed": ("red", _t("chyba", "failed")),
                    "cancelled": ("secondary", _t("zrušená", "cancelled"))}.get(value, ("secondary", value)))


@register.filter
def code_state(code):
    """The login with a code from the phone of one account."""
    color, text = {"ready": ("green", _t("kód z mobilu", "code from the phone")), "open": ("blue", _t("čaká na prvé prihlásenie", "waits for the first login")),
                   "setup": ("orange", _t("čaká na telefonát", "waits for the call")), "broken": ("red", _t("ochrana nesedí", "protection is not right"))}[code["state"]]
    badge = format_html('<span class="badge text-bg-{}" title="{}">{}</span>', color, code.get("why", ""), text)
    if code["state"] == "ready" and "own" in code:
        badge += format_html(" {}", _badge("green", "PIN") if code["own"] else _badge("orange", _t("PIN zrušený, nový si zvolí pri prihlásení", "PIN cancelled, a new one is chosen at the login") if code.get("own_gone") else _t("PIN ešte nie je zvolený", "no PIN chosen yet")))
    return badge + format_html(' <span class="badge text-bg-red">{}</span>', _t("blokovaný, 5 zlých pokusov", "blocked, 5 wrong tries")) if code.get("blocked") else badge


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
        "server_refused": _t("Pridať alebo zmazať server sa nepodarilo", "Adding or deleting a server was refused"), "enroll": _t("Nový server žiada o potvrdenie", "A new server asks for approval"), "approve": _t("Server potvrdený", "Server approved"),
        "reject": _t("Server odmietnutý", "Server rejected"), "token": _t("Vygenerovaný nový token", "New token generated"),
        "edit": _t("Server upravený", "Server edited"), "delete": _t("Server zmazaný z NetBoxu", "Server deleted from NetBox"),
        "cancel": _t("Úloha zrušená", "Job cancelled"), "agent_fetch": _t("Stiahnutá nová verzia agenta", "New agent downloaded"),
        "settings": _t("Zmenené nastavenia", "Settings changed"),
        "no_update_ok": _t("NEAKTUALIZOVAŤ stále platí", "DO NOT UPDATE is still true"), "owner": _t("Určené, komu patrí účet alebo kľúč", "Owner of an account or key set"),
        "person_add": _t("Pridaná osoba", "Person added"), "person_edit": _t("Upravená osoba", "Person edited"), "person_mail": _t("Zmenený mail osoby", "Mail of a person changed"),
        "person_pin": _t("Odoslaná prvá polovica aktivačného kódu a nový kľúč", "First half of the activation code sent, new key made"), "person_key": _t("Odoslaný kľúč", "Key sent"),
        "key_new": _t("Nový kľúč osobe, starý končí", "New key for a person, the old one ends"), "key_guide": _t("Odoslaný návod na súbor .ppk", "Guide for the .ppk file sent"),
        "mail_sent": _t("Odišiel mail", "Mail sent"), "mail_failed": _t("Mail neodišiel", "Mail was not sent"),
        "key_forgotten": _t("Aktivačný kód a kľúč zahodené, posledný účet je zmazaný", "Activation code and key forgotten, the last account is deleted"),
        "rekey": _t("Tajomstvá prešifrované novým kľúčom", "Secrets encrypted with the new key"),
        "login_hours": _t("Zmenené, ako dlho platí kód", "Changed how long a code is valid"),
        "person_new_pin": _t("Odoslaná prvá polovica nového aktivačného kódu, kľúč ostáva", "First half of a new activation code sent, the key stays"),
        "seen_code_on": _t("Osoba si nastavila kód z mobilu", "The code from the phone was set up"), "seen_code_blocked": _t("Päťkrát zlý kód z mobilu, prihlásenie blokované", "Five wrong codes, login blocked"),
        "seen_code_broken": _t("Ochrana prihlásenia na serveri nesedí", "Protection of the login on the server is not right"), "seen_code_gone": _t("Kód z mobilu na serveri zmizol", "Code from the phone gone from the server"),
        "code_mail_failed": _t("Mail o kóde z mobilu sa neposlal", "Mail about the code was not sent"),
        "person_call": _t("Telefonát: overenie prvej polovice aktivačného kódu", "Call: check of the first half of the activation code"), "person_verified": _t("Mail osoby je overený", "Mail of the person verified"),
        "person_own_key": _t("Osoba dodala vlastný kľúč", "The person gave an own key"), "person_end": _t("Osoba ukončená", "Person ended"), "person_reopen": _t("Osoba znova otvorená", "Person opened again"),
        "person_texts": _t("Zmenené maily osobám", "Mails for persons changed"),
        "cron_saved": _t("Cron uložený v NetBoxe", "Cron saved in NetBox"), "cron_deleted": _t("Cron zmazaný z NetBoxu", "Cron deleted from NetBox"), "seen_plans": _t("Zmena v plánovaných úlohách", "Change of what is planned"), "plans_ok": _t("Zmena v plánovaných úlohách akceptovaná", "Change of what is planned accepted"), "cron_refused": _t("Cron: zlý PIN alebo kód", "Cron: wrong PIN or code"),
        "source_saved": _t("Zdroj balíkov uložený", "Source of packages saved"), "source_deleted": _t("Zdroj balíkov zmazaný z NetBoxu", "Source of packages deleted from NetBox"),
        "source_refused": _t("Pridanie zdroja odmietnuté (PIN alebo 2FA)", "Adding of a source refused (PIN or 2FA)"),
        "base_settings": _t("Zmenené, čo inštalovať / odinštalovať", "What to install / uninstall changed"),
        "envelope_shown": _t("Heslo roota zobrazené na tlač do obálky", "Password of root shown to print it"), "envelope_stored": _t("Obálka vytlačená a uložená", "Envelope printed and stored"),
        "envelope_leaked": _t("Heslo do obálky niekto videl, vytvára sa nové", "Somebody saw the password of the envelope, a new one is made"),
        "envelope_people": _t("Určené, komu chodia maily o obálke", "Who gets mails about the envelope set"), "envelope_mail_failed": _t("Mail o obálke sa neposlal", "Mail about the envelope was not sent"),
        "mail": _t("Nastavenie mailu", "Mail settings"),
        "root_viewers": _t("Určené, kto vidí heslo roota", "Who sees the password of root set"), "root_shown": _t("Heslo roota zobrazené", "Password of root shown"),
        "caretakers": _t("Určené, kto sa stará", "Who looks after it set"),
        "critical_on": _t("Účet chránený pred vypnutím", "Account protected from switching off"), "critical_off": _t("Účet už nie je chránený", "Account is not protected any more"),
        "critical_refused": _t("PIN alebo 2FA nesedí, nič sa nestalo", "Wrong PIN or 2FA, nothing happened"),
        "ops_on": _t("Účet zamrazený ako prevádzkový", "Account frozen as operational"), "ops_off": _t("Prevádzkový účet odomknutý", "Operational account unlocked"),
        "seen_ops_changed": _t("Niekto na serveri zmenil prevádzkový účet", "Somebody changed an operational account on the server"),
        "seen_system": _t("Na systémovom účte niečo nesedí", "Something does not fit on an account of the system"), "sys_ignored": _t("Nález na systémovom účte ignorovaný", "Finding on an account of the system ignored"),
        "company_add": _t("Pridaná firma", "Company added"), "company_delete": _t("Firma odobratá", "Company removed"),
        "company_account": _t("Účet firmy", "Account of a company"), "company_dirs": _t("Strážené priečinky", "Watched directories"),
        "ev_login": _t("Prihlásenie", "Login"), "ev_logout": _t("Odhlásenie", "Logout"), "ev_login_failed": _t("Odmietnuté prihlásenie", "Login refused"),
        "ev_switch": _t("Prechod do účtu", "Switched to the account"), "ev_switch_failed": _t("Odmietnutý prechod do účtu", "Switch to the account refused"),
        "ev_sudo": _t("Príkaz cez sudo", "Command with sudo"), "ev_sudo_failed": _t("Odmietnutý príkaz cez sudo", "Command with sudo refused"),
        "ev_console": _t("Vošiel/a cez ponuku do účtu", "Entered an account from the menu"), "ev_console_end": _t("Odišiel/a z účtu do ponuky", "Left the account to the menu"),
        "ev_menu_restart": _t("Reštartoval/a službu cez ponuku", "Restarted a service from the menu"), "ev_menu_restart_failed": _t("Reštart služby cez ponuku sa nepodaril", "Restart of a service from the menu failed"),
        "ev_menu_log": _t("Pozrel/a log služby cez ponuku", "Read the log of a service from the menu"),
        "ev_menu_start": _t("Zapol/a službu cez ponuku", "Started a service from the menu"), "ev_menu_start_failed": _t("Zapnutie služby cez ponuku sa nepodarilo", "Start of a service from the menu failed"),
        "ev_menu_stop": _t("Vypol/a službu cez ponuku", "Stopped a service from the menu"), "ev_menu_stop_failed": _t("Vypnutie služby cez ponuku sa nepodarilo", "Stop of a service from the menu failed"),
        "ev_menu_update": _t("Aktualizoval/a balíky cez ponuku", "Updated the packages from the menu"), "ev_menu_update_failed": _t("Aktualizácia cez ponuku sa nepodarila", "Update from the menu failed"),
        "ev_menu_reboot": _t("Reštartoval/a server cez ponuku", "Restarted the server from the menu"),
        "ev_service_start": _t("Služba spustená", "Service started"), "ev_service_stop": _t("Služba zastavená", "Service stopped"),
        "ev_service_restart": _t("Služba reštartovaná", "Service restarted"), "ev_service_failed": _t("Služba spadla", "Service failed"),
        "ev_file": _t("Zmenený súbor", "File changed"), "ev_file_new": _t("Nový súbor", "New file"), "ev_file_gone": _t("Súbor zmizol", "File gone"),
        "seen_user_new": _t("Na serveri pribudol používateľ", "New user on the server"), "seen_user_gone": _t("Na serveri zmizol používateľ", "User gone from the server"),
        "seen_rights": _t("Na serveri sa zmenili práva", "Rights changed on the server"), "seen_locked": _t("Na serveri je zablokovaný používateľ", "User locked on the server"),
        "seen_unlocked": _t("Na serveri je odblokovaný používateľ", "User unlocked on the server"),
        "seen_key_new": _t("Na serveri pribudol SSH kľúč", "New SSH key on the server"), "seen_key_gone": _t("Na serveri zmizol SSH kľúč", "SSH key gone from the server"),
        "seen_key_paused": _t("Na serveri je pozastavený SSH kľúč", "SSH key paused on the server"), "seen_key_resumed": _t("Na serveri je obnovený SSH kľúč", "SSH key resumed on the server"),
        "seen_reboot": _t("Server sa reštartoval", "The server was rebooted"), "seen_own_pin": _t("Človek si zvolil nový PIN", "The person chose a new PIN"), "own_pin_again": _t("PIN zmenený druhýkrát v ten istý deň", "The PIN changed for the second time in one day"), "own_pin_late": _t("Nepustený: najprv treba PuTTY (PIN alebo 2FA)", "Not let in: PuTTY first (PIN or 2FA)"), "own_pin_reset": _t("Reset PIN", "Reset PIN"), "own_pin_many": _t("Zmenené, koľko posledných PIN-ov sa nesmie opakovať", "Changed how many last PINs must not come again"), "seen_agent_changed": _t("Niekto zmenil súbor agenta", "Somebody changed the file of the agent"), "alarm_closed": _t("Zmena agenta vybavená", "Change of the agent closed"), "seen_agent_back": _t("Správny agent je späť", "The right agent is back"), "seen_changed": _t("Iné ako pred zmenou agenta", "Other than before the change of the agent"), "compared": _t("Server porovnaný, nič sa nezmenilo", "The server was compared, nothing changed"), "changed_ok": _t("Zmena na serveri akceptovaná", "Change on the server accepted"), "changed_refused": _t("Akceptovanie zmien: zlý PIN", "Accepting of changes: wrong PIN"), "seen_agent": _t("Zmenila sa verzia agenta", "Agent version changed"),
        "seen_restored": _t("Server bol obnovený zo starej zálohy", "The server was restored from an old copy"), "restored_closed": _t("Obnova servera vybavená", "Restore of the server closed"),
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


@register.filter
def person_state(p):
    return _badge(*{"new": ("secondary", _t("Aktivačný kód ešte neodoslaný", "Activation code not sent yet")), "waiting": ("blue", _t("čaká na telefonát", "waiting for the call")),
                    "expired": ("orange", _t("PIN už neplatí", "PIN not valid any more")), "verified": ("green", _t("mail overený", "mail verified")),
                    "ended": ("red", _t("ukončená", "ended"))}[p.state])


@register.simple_tag
def owner(o):
    """Whose key or account it is (KeyOwner / AccountOwner or None)."""
    if not o:
        return format_html('<span class="text-secondary">{}</span>', _t("nikto", "nobody"))
    link = format_html('<a href="{}">{}</a>', o.person.get_absolute_url(), o.person.name)
    if o.service:
        link = format_html("{} ({} {})", _t("služba", "service"), _t("zodpovedá", "responsible:"), link)
    return format_html("{} {}", link, _badge("red", _t("ukončená osoba", "ended person"))) if o.person.ended else link


@register.simple_tag
def who(e):
    """Who did it: a user of NetBox, a person on a server, only an account, or honestly unknown."""
    if e.username:
        return format_html("<strong>{}</strong>", e.username)
    if e.person:
        return format_html('<a href="{}"><strong>{}</strong></a><br><small class="text-secondary">{}</small>', e.person.get_absolute_url(), e.person.name, e.account)
    if e.person_login:
        return format_html("<strong>{}</strong>", e.person_login)
    if e.account:
        return format_html('{}<br><small class="text-secondary">{}</small>', e.account, _t("osoba neznáma", "person unknown"))
    if e.code == "ev_login_failed":
        return "—"
    if e.code.startswith("ev_service"):
        return format_html('<span class="text-secondary">{}</span>', _t("systém alebo root", "system or root"))
    return format_html('<span class="text-secondary">{}</span>', "—" if e.code.startswith("ev_") else "agent")


@register.filter
def unixtime(value):
    from datetime import datetime, timezone

    return datetime.fromtimestamp(value, timezone.utc) if isinstance(value, int) and value else None


@register.simple_tag
def people_from():
    """Where people are chosen from (Settings), "" = nobody has chosen yet."""
    from ..models import Settings

    return Settings.load().people_from


def _cron_days(text):
    """Days of the week of cron in words, None = too complicated."""
    names = [_t(*x) for x in (("nedeľa", "Sunday"), ("pondelok", "Monday"), ("utorok", "Tuesday"), ("streda", "Wednesday"), ("štvrtok", "Thursday"), ("piatok", "Friday"), ("sobota", "Saturday"))]
    short = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
    one = lambda x: names[int(x) % 7] if re.fullmatch("[0-7]", x) else names[short.index(x.lower())] if x.lower() in short else None  # noqa: E731
    parts = []
    for x in text.split(","):
        ends = [one(y) for y in x.split("-")]
        if None in ends or len(ends) > 2:
            return None
        parts.append(_t(" až ", " to ").join(ends))
    return ", ".join(parts)


@register.filter
def cron_when(value):
    """When it starts, in words. What is not simple stays as it is written in cron."""
    value = value.strip()
    if value.startswith("@"):
        return {"@reboot": _t("po štarte servera", "after the start of the server"), "@hourly": _t("každú hodinu", "every hour"), "@daily": _t("denne", "daily"), "@midnight": _t("denne 00:00", "daily 00:00"),
                "@weekly": _t("každý týždeň", "weekly"), "@monthly": _t("každý mesiac", "monthly"), "@yearly": _t("raz za rok", "once a year"), "@annually": _t("raz za rok", "once a year")}.get(value, value)
    if m := re.fullmatch(r"\*-\*-\* (\d\d?(?:,\d\d?)*):(\d\d)(:00)?", value):  # a timer of systemd
        return _t("denne ", "daily ") + ", ".join(f"{int(x):02}:{m[2]}" for x in m[1].split(","))
    if m := re.fullmatch(r"anacron (\d+)", value):
        return _t("denne", "daily") if m[1] == "1" else _t(f"raz za {m[1]} dní", f"once in {m[1]} days")
    parts = value.split()[:5]
    if len(parts) < 5 or not all(re.fullmatch(r"[\d*,/\w-]+", x) for x in parts):
        return value
    minute, hour, day, month, week = parts
    raw = " ".join(parts)
    if day == month == week == "*":
        if raw == "* * * * *" or minute == "*/1" and hour == "*":
            return _t("každú minútu", "every minute")
        if (m := re.fullmatch(r"(?:\*|0-59)/(\d+)", minute)) and hour == "*":
            return _t(f"každých {m[1]} min", f"every {m[1]} min")
        if minute.isdecimal() and hour == "*":
            return _t(f"každú hodinu, minúta {minute}", f"every hour, minute {minute}")
        if minute.isdecimal() and (m := re.fullmatch(r"\*/(\d+)", hour)):
            return _t(f"každých {m[1]} h, minúta {minute}", f"every {m[1]} h, minute {minute}")
    if not minute.isdecimal() or not re.fullmatch(r"\d+(,\d+)*", hour) or month != "*":
        return raw
    at = ", ".join(f"{int(x):02}:{int(minute):02}" for x in hour.split(","))
    if day == week == "*":
        return _t("denne ", "daily ") + at
    if day == "*" and (days := _cron_days(week)):
        return f"{days} {at}"
    if week == "*" and re.fullmatch(r"\d+(,\d+)*", day):
        return _t("v mesiaci ", "day of the month ") + ", ".join(f"{x}." for x in day.split(",")) + _t(" deň ", " ") + at
    return raw


@register.filter
def cron_problem(value):
    code, _, name = value.partition(" ")
    return {"missing": _t(f"{name} na serveri nie je, nespustí sa", f"{name} is not on the server, it does not start"), "not_exec": _t(f"{name} sa nedá spustiť, chýba právo x", f"{name} cannot be started, the right x is missing"),
            "ignored": _t("cron tento súbor preskočí, v názve je bodka alebo iný zakázaný znak", "cron skips this file, there is a dot or another bad character in its name")}.get(code, value)


@register.filter
def cron_bad(server):
    return sum(1 for x in server.crons if x["problem"] and x["problem"] != "ignored")


@register.filter
def cron_why(value):
    """Why a line cannot be written, and the notes of the agent."""
    code, _, x = value.partition(" ")
    return {"no_user": _t(f"účet {x} na serveri nie je", f"there is no account {x} on the server"), "blocked": _t(f"{x} sa z NetBoxu spúšťať nedá. Daj to do skriptu na serveri a sem napíš jeho cestu", f"{x} cannot be started from NetBox. Put it into a script on the server and write its path here"),
            "missing": _t(f"príkaz {x} na serveri nie je", f"the command {x} is not on the server"), "not_exec": _t(f"{x} sa nedá spustiť, chýba právo x", f"{x} cannot be started, the right x is missing"),
            "need_script": _t(f"za {x} patrí celá cesta ku skriptu", f"the whole path of a script belongs after {x}"), "not_safe": _t(f"{x} môže zmeniť aj niekto iný ako root, pod rootom sa nespustí", f"somebody else than root can change {x}, it does not run as root"),
            "time_daemon": _t(f"na serveri je {x}, s ntpdate by kolidoval. Odinštaluj ho na záložke Inštalovať / Odinštalovať", f"{x} is on the server, it is in the way of ntpdate. Uninstall it in the tab Install / Uninstall"),
            "inside": _t(f"ten istý program je aj v zložitejšom riadku v {x}, ten ostane", f"the same program is also in a longer line in {x}, that one stays"),
            "sections": _t("zmení sa iba zaradenie pod Global agent cron a Individual agent cron", "only the place under Global agent cron and Individual agent cron changes"),
            "no_cron": _t("na serveri nie je cron, nič by sa nespustilo", "there is no cron on the server, nothing would start")}.get(code, value)


@register.filter
def missing_program(value):
    """The program that is not on the server; its package is said by the filter package."""
    code, _, x = value.partition(" ")
    return x if code == "missing" and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9+._-]{0,99}", x) else "cron" if code == "no_cron" else ""


@register.filter
def package(server, program):
    from .. import offers
    return offers.package(server, program)
