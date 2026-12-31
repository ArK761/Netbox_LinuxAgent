"""Login with a code from the phone (2FA) for the accounts of persons, own for every server. The server makes the secret and checks the code
itself, NetBox never sees either of them: it only names the server, allows the first login with a PIN and shows the state."""
import hashlib
import re
import secrets

from django.db import IntegrityError, transaction
from django.views.decorators.debug import sensitive_variables

from . import audit, mailer
from .i18n import t
from .models import AccountOwner, KeyOwner, RootPassword, Server, Settings, version_of

AGENT = (0, 9, 4)
STATES = ("setup", "open", "ready", "broken")
WORDS = """JAVOR SOKOL MESIAC BREZA OROL LIPA JASTRAB SMREK VLNA KAMEN DUB BOROVICA KVET OBLAK POTOK SKALA TULIPAN VRANA ZUBOR RYS
JELEN BOCIAN LASKAVEC FIALKA MALINA JAHODA ORECH SLIVKA HRUSKA CERESNA KORAL PERLA JANTAR OPAL RUBIN TOPAZ ZAFIR SAFRAN SKORICA VANILKA
KOMETA HVIEZDA PLANETA DUHA ROSA HMLA VIETOR BURKA LAGUNA OSTROV LUKA DOLINA KANON SAVANA TUNDRA DELFIN VELRYBA TULEN PELIKAN LABUT
KOLIBRIK PAPAGAJ GEPARD PUMA LAMA ZEBRA ZIRAFA PANDA KOALA BIZON""".split()


def clean_cover(server, word):
    """The word in the phone and in the question of the server. Who finds the phone must not learn which server it is."""
    word = word.strip().upper()
    if not re.fullmatch(r"[A-Z]{3,12}", word):
        raise ValueError(t("Jedno slovo, 3 až 12 písmen bez diakritiky.", "One word, 3 to 12 letters without accents."))
    obj = server.device or server.virtual_machine
    names = [server.name, server.system.get("hostname", ""), *([obj.name or "", getattr(obj.tenant, "name", "") or ""] if obj else [])]
    if any(len(x) > 2 and (x in word or word in x) for n in names for x in re.split(r"[^A-Z]+", n.upper())):
        raise ValueError(t("Krycie meno nesmie prezradiť názov servera ani zákazníka.", "The cover name must not give away the name of the server or of the customer."))
    if Server.objects.filter(cover=word).exclude(pk=server.pk).exists():
        raise ValueError(t("Toto krycie meno už má iný server.", "Another server already has this cover name."))
    return word


def cover(server):
    """The cover name, a random one the first time."""
    free = list(WORDS)
    while not server.cover:
        if not free:
            raise ValueError(t("Krycie mená sa minuli, zadaj ho pri serveri (Upraviť).", "There are no more cover names, write one at the server (Edit)."))
        word = free.pop(secrets.randbelow(len(free)))
        try:
            word = clean_cover(server, word)
            with transaction.atomic():
                Server.objects.filter(pk=server.pk, cover=None).update(cover=word)
        except (ValueError, IntegrityError):
            continue
        server.refresh_from_db(fields=["cover"])
    return server.cover


def why_not(server, person, key=True):
    """"" or why the login with a code cannot be set up there now."""
    root = next((u for u in server.users if not u["uid"]), {})
    if version_of(server.agent_version) < AGENT:
        return t("treba aktualizovať agenta", "update the agent")
    if not (server.accounts_on and server.allow_accounts):
        return t("zapni zmeny účtov pri serveri, záložka Prístup", "switch on changes of accounts at the server, tab Access")
    if root.get("password") != "set" and not RootPassword.objects.filter(server=server).exclude(secret="").exists():
        return t("root nemá heslo na núdzu, najprv sprav Obálku", "root has no password for an emergency, make the envelope first")
    if key and not person.pub_key:
        return t("osoba ešte nemá kľúč, najprv jej pošli aktivačný kód alebo vlož vlastný kľúč", "the person has no key yet, send the activation code first or enter an own key")
    if server.active_job:
        return t("beží úloha", "a job is running")
    return ""


def settings(server):
    return {"cover": cover(server), "lang": server.notice_lang, "login_hours": server.login_hours, "root_hours": server.root_hours}


def params(server, person):
    return {**settings(server), "key": person.key_line}


def state(server, username):
    return next((u.get("code") or {} for u in server.users if u["name"] == username), {})


def with_pin(code, person):
    """The state with the PIN as NetBox knows it, at once; the list from the server is up to some minutes old (owner, 0.9.43)."""
    return {**code, "own": bool(person.own_pin), "own_gone": bool(person.own_pin_at and not person.own_pin)} if "own" in code else code


def places(person):
    """[(account, its state on the server)] of the accounts the person logs in to."""
    return [(a, with_pin(state(a.server, a.username), person)) for a in person.accounts.select_related("server").order_by("server__name", "username")]


def restartable(person):
    """The accounts "Reset konta" works with: her own login with a code; an own key is not made here."""
    return [] if person.ended or person.own_key else [a for a, code in places(person) if code and not a.service and a.username == person.login]


def used(server):
    return any(u.get("code") for u in server.users)


@sensitive_variables("pin", "digest")
def pin_params(username, pin):
    """The first login is allowed. The server asks for the PIN once, the agent gets only its slow hash; it is wiped from the job when the job ends."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200000).hex()
    return {"user": username, "pin": f"{salt}${digest}"}


def finished(job):
    if job.action == "login_pin" and "pin" in job.params:
        job.params = {k: v for k, v in job.params.items() if k != "pin"}
        job.save(update_fields=["params"])


def changed(server, old, new):
    """What the agent reported: the code was switched on, somebody tries wrong codes, somebody changed the protection by hand."""
    before = {u["name"]: u.get("code") or {} for u in old or []}
    for u in new or []:
        a, b = before.get(u["name"], {}), u.get("code") or {}
        if b.get("state") == "ready" and a.get("since") != b.get("since"):
            tell(server, u["name"], "seen_code_on", True)
        if b.get("blocked") and not a.get("blocked"):
            tell(server, u["name"], "seen_code_blocked", Settings.load().mail_owner)
        if b.get("state") == "broken" and a.get("state") != "broken":
            tell(server, u["name"], "seen_code_broken", why=b.get("why", ""))
        if a and not b:
            tell(server, u["name"], "seen_code_gone")


def told_owner(job, name):
    """(sk, en, may the human log in with it after that) of an action the owner of the account learns about, or None. What sends its own mail
    (a reset, a new account, a key) is not here."""
    on = job.params.get("on")
    return {
        "user_delete": (f"váš účet {name} bol zmazaný", f"your account {name} was deleted", False),
        "user_lock": (f"váš účet {name} bol pozastavený", f"your account {name} was suspended", False),
        "user_unlock": (f"váš účet {name} bol znova povolený", f"your account {name} was allowed again", True),
        "key_pause": (f"váš kľúč k účtu {name} bol pozastavený", f"your key for the account {name} was paused", False),
        "key_resume": (f"váš kľúč k účtu {name} bol znova povolený", f"your key for the account {name} was allowed again", True),
        "login_unblock": (f"prihlásenie na účet {name} bolo odblokované", f"the login to the account {name} was unblocked", True),
        "login_root": (f"účet {name} smie prejsť do roota príkazom sudo -i", f"the account {name} may become root with sudo -i", True) if on else
                      (f"účet {name} už nesmie prejsť do roota, prihlásenie ostáva", f"the account {name} may not become root any more, the login stays", True),
        "login_time": (f"zmenil sa kalendár účtu {name}", f"the calendar was changed for the account {name}", True) if job.params.get("mail") else None,
    }.get(job.action)


def tell_owner(job, person=None, told=()):
    """The human learns what the administrator did with the account or the key (owner, 0.9.16, 0.9.26); only the cover name of the server.
    told = addresses that have just got a mail about the same."""
    server, name = job.server, job.params.get("user", "")
    what = told_owner(job, name)
    if not what or job.status != "ok" or not Settings.load().mail_owner:
        return
    if person is None:
        row = KeyOwner.objects.filter(fp=job.params.get("fp", ""), service=False) if job.action.startswith("key_") else AccountOwner.objects.filter(server=server, username=name, service=False)
        row = row.select_related("person").first()
        person = row and row.person
    if not person or not person.email or person.email.lower() in told:
        return
    sk, en, good = what
    at = t(f" na serveri s krycím menom {server.cover}", f" on the server with the cover name {server.cover}") if server.cover else ""
    contact = Settings.load().admin_contact or "—"
    end_sk, end_en = ("", "") if good else ("Týmto účtom alebo kľúčom sa už neprihlásite.\n", "You cannot log in with it any more.\n")
    more = f"\n{job.params['mail']}\n\n" if job.params.get("mail") else ""
    try:
        mailer.send(person.email, t(f"Prístup na server: {sk}", f"Access to a server: {en}"), t(
            f"Dobrý deň, {person.name},\n\n{sk}{at}.\n{end_sk}{more}Ak o tom neviete, volajte správcu: {contact}\n",
            f"Hello {person.name},\n\n{en}{at}.\n{end_en}{more}If you do not know about it, call the administrator: {contact}\n"), server=server, person=person)
    except mailer.MailError as e:
        audit.log("code_mail_failed", server, detail=f"{name}: {e}", ok=False)


def tell(server, username, code, person_too=False, why=""):
    from .accounts import can_view

    audit.log(code, server, detail=f"{username} {why}".strip())
    what = {"seen_code_on": t("kód z mobilu je nastavený", "the code from the phone is set up"),
            "seen_code_blocked": t("päťkrát zlý kód po správnom kľúči, prihlásenie je na 15 minút zablokované. Niekto môže mať cudzí kľúč, over to",
                                   "five wrong codes after the right key, the login is blocked for 15 minutes. Somebody may have a stolen key, check it"),
            "seen_code_broken": t("ochrana prihlásenia na serveri nesedí, niekto ju zmenil", "the protection of the login on the server is not right, somebody changed it"),
            "seen_code_gone": t("kód z mobilu na serveri zmizol", "the code from the phone is gone from the server")}[code]
    st = Settings.load()
    mails = [(u.email, f"Linux Agent: {server.name}, {username}", f"{server.name}, {username}: {what}. {why}\n") for u in st.mail_admins.filter(is_active=True).exclude(email="") if can_view(u)]
    owner = AccountOwner.objects.filter(server=server, username=username, service=False).select_related("person").first()
    if person_too and owner and owner.person.verified and not owner.person.ended:  # only the cover name, never which server it is
        mails.append((owner.person.email, t(f"Prihlásenie na účet {username} je zablokované", f"The login to the account {username} is blocked"), t(
            f"Dobrý deň, {owner.person.name},\n\nna serveri s krycím menom {server.cover} niekto päťkrát zadal zlý kód z mobilu pre účet {username}. Prihlásenie je na 15 minút zablokované.\n\n"
            f"BOLI STE TO VY? Počkajte 15 minút alebo zavolajte správcovi, odblokuje to hneď. Použite najnovší riadok v mobile, každý kód platí iba raz.\n"
            f"NEBOLI STE TO VY? Niekto má váš kľúč. Ihneď volajte správcu: {st.admin_contact or '—'}\n",
            f"Hello {owner.person.name},\n\nsomebody typed a wrong code from the phone five times for the account {username} on the server with the cover name {server.cover}. The login is blocked for 15 minutes.\n\n"
            f"WAS IT YOU? Wait 15 minutes or call the administrator, who can unblock it at once. Use the newest row in the phone, every code works only once.\n"
            f"WAS IT NOT YOU? Somebody has your key. Call the administrator at once: {st.admin_contact or '—'}\n")) if code == "seen_code_blocked" else (owner.person.email, t("Kód z mobilu je nastavený", "The code from the phone is set up"), t(
            f"Dobrý deň, {owner.person.name},\n\nna serveri s krycím menom {server.cover} bol práve nastavený kód z mobilu pre účet {username}.\nAk ste to neboli vy, ihneď volajte správcu: {st.admin_contact or '—'}\n",
            f"Hello {owner.person.name},\n\nthe code from the phone for the account {username} was just set up on the server with the cover name {server.cover}.\nIf it was not you, call the administrator at once: {st.admin_contact or '—'}\n")))
    for to, subject, body in mails:
        try:
            mailer.send(to, subject, body, server=server, person=owner.person if owner and to == owner.person.email else None)
        except mailer.MailError as e:
            audit.log("code_mail_failed", server, detail=f"{username}: {e}", ok=False)
            break
