"""Persons: verification of the mail, PIN in two halves, SSH key locked with it. Everything only from the pages of the administrator."""
import re
import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import accounts, keyfiles, mailer
from .i18n import t
from .mailer import MailError
from .models import KeyOwner, Person, Settings

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without 0 O 1 I L
HALF = 8
TRIES = 5
SHOWN = timedelta(hours=24)  # so long the second half can be shown again
AAD = b"netbox_linux_agent:person"
SHARED = {"admin", "administrator", "helpdesk", "info", "it", "kontakt", "contact", "mail", "noreply", "no-reply", "objednavky", "office", "podpora", "postmaster",
          "root", "sekretariat", "servis", "service", "support"}


# names of no person: shared ones and those Linux or a program makes for itself
NOT_LOGIN = SHARED | {"adm", "ansible", "apache", "backup", "bin", "daemon", "debian", "docker", "ftp", "games", "git", "gnats", "guest", "irc", "list", "lp", "man", "messagebus", "mysql", "news", "nginx",
                      "nobody", "operator", "oracle", "postfix", "postgres", "proxy", "redis", "sshd", "sudo", "sync", "sys", "sysadmin", "test", "ubuntu", "user", "users", "uucp", "wheel", "www-data", "zabbix"}
LOGIN_CHARS = r"[A-Za-z][A-Za-z0-9_.\-]{1,28}"  # and -la or -lu, Linux takes 32


def base_login(login):
    return re.sub(r"-(la|lu)$", "", login.lower())


def mail_logins(email):
    """Logins from a mail address, Linux takes no @ in a name: jozko@firma.sk -> jozko, and jozko.firma when somebody else has the first one."""
    local, _, domain = email.lower().partition("@")
    local = re.sub(r"^[^a-z]+", "", re.sub(r"[^a-z0-9_.-]", "_", local))
    return [local[:29], f"{local}.{re.sub(r'[^a-z0-9-]', '', domain.split('.')[0])}"[:29]]


def mail_login(person):
    """The one of them this person can have, or ""."""
    for login in mail_logins(person.email):
        used = Person.objects.filter(login__in=(login, f"{login}-la", f"{login}-lu")).exclude(email=person.email, ended=None)
        if re.fullmatch(LOGIN_CHARS, login) and base_login(login) == login and not bad_login(login) and not used.exists():
            return login
    return ""


def bad_login(login):
    return login.lower() in NOT_LOGIN or login.lower().startswith(("systemd-", "nla-", "netbox-"))


def pin_text():
    return t("""Dobrý deň, {meno},

pripravujeme vám prístup na server. Toto je prvá polovica vášho PIN-u:

{pin}

Druhú polovicu vám povie správca telefonicky, keď sa budete prvýkrát prihlasovať. Celý PIN sa píše spolu, bez medzery.

Pripravte si:
- do mobilu si nainštalujte aplikáciu Google Authenticator alebo Microsoft Authenticator

Dodržte, prosím:
- PIN otvára váš kľúč; keď si na ňom zmeníte heslo, už ho nepotrebujete, potom tento mail zmažte aj z koša
- tento mail ani PIN nikomu neposielajte a nehovorte
- nemajte zapnuté preposielanie pošty na iné adresy
- k vašej schránke nesmie mať prístup nikto iný
- kľúč a mobil s kódmi používate iba vy a zodpovedáte za ne
- pri strate alebo podozrení ihneď volajte správcu
- ak ste o prístup nežiadali, oznámte nám to
- prihlásenia a zmeny na serveri sa zaznamenávajú

Správca: {kontakt}
""", """Hello {meno},

we are preparing your access to a server. This is the first half of your PIN:

{pin}

The administrator tells you the second half by phone when you log in for the first time. The whole PIN is written together, without a space.

Prepare:
- install Google Authenticator or Microsoft Authenticator on your phone

Please:
- you need the PIN only for the first login, then delete this mail, also from the trash
- do not send or tell this mail or the PIN to anybody
- do not have forwarding to other addresses switched on
- nobody else may have access to your mailbox
- only you use the key and the phone with the codes and you are responsible for them
- if you lose them or suspect anything, call the administrator at once
- if you did not ask for the access, tell us
- logins and changes on the server are recorded

Administrator: {kontakt}
""")


def key_text():
    return t("""Dobrý deň, {meno},

v prílohe je váš kľúč na prihlásenie: {subor}. Je to ten istý kľúč v dvoch tvaroch, .ppk je pre PuTTY a WinSCP, druhý pre Linux, Mac a ostatné programy. Je zamknutý vaším PIN-om. PIN v tomto maile nie je: prvú polovicu ste dostali mailom, druhú vám povie správca.

Najprv počkajte na telefonát správcu, bez druhej polovice PIN-u sa súbor neotvorí.

WINDOWS (PuTTY 0.75 alebo novšia, WinSCP)
1. Uložte si súbor .ppk do svojho počítača.
2. PuTTY: Connection > SSH > Auth > Credentials, súbor vyberte pri "Private key file".

LINUX A MAC
1. Súbor bez .ppk uložte do priečinka ~/.ssh, meno mu nemeňte.
2. Raz spustite tieto príkazy, stačí ich skopírovať:

{prikaz}

3. Odvtedy sa prihlasujete iba takto (IP je adresa servera, povie vám ju správca):

ssh -l {login} IP

ČO KDE NAPÍSAŤ PRI PRIHLÁSENÍ
- "Enter passphrase" alebo "Passphrase for key": celý PIN, 16 znakov spolu. Nie kód z mobilu.
- "Kod z mobilu": 6 číslic z mobilu. Server sa naň opýta až po PIN-e.

Pri prvom prihlásení vám server ukáže QR kód. Naskenujete ho v mobile, server vás odpojí a prihlásite sa ešte raz, už aj s kódom z mobilu. Prvýkrát to musí byť cez PuTTY alebo ssh, nie cez WinSCP.

KEĎ UŽ PIN NECHCETE ZADÁVAŤ
Po prvom prihlásení ho môžete zo súboru odstrániť, potom stačí kľúč a kód z mobilu:
- Linux a Mac: spustite tento príkaz, zadajte PIN a potom dvakrát iba Enter:

ssh-keygen -p -f ~/.ssh/id_ed25519_{login}

- Windows: PuTTYgen, Load, zadať PIN, vymazať obe políčka Key passphrase, Save private key

Kľúč nikomu nedávajte. Keď ho stratíte, ihneď volajte správcu. Po uložení súboru tento mail zmažte aj z koša.

Správca: {kontakt}
""", """Hello {meno},

your login key is attached: {subor}. It is the same key in two forms, .ppk for PuTTY and WinSCP, the other one for Linux, Mac and other programs. It is locked with your PIN. The PIN is not in this mail: you got the first half by mail, the administrator tells you the second one.

First wait for the call of the administrator, the file does not open without the second half of the PIN.

WINDOWS (PuTTY 0.75 or newer, WinSCP)
1. Save the .ppk file to your computer.
2. PuTTY: Connection > SSH > Auth > Credentials, choose the file at "Private key file".

LINUX AND MAC
1. Save the file without .ppk into the folder ~/.ssh, do not rename it.
2. Run these commands once, just copy them:

{prikaz}

3. From then on you log in only like this (IP is the address of the server, the administrator tells you):

ssh -l {login} IP

WHAT TO TYPE WHERE
- "Enter passphrase" or "Passphrase for key": the whole PIN, 16 characters together. Not the code from the phone.
- "Code from the phone": 6 digits from the phone. The server asks for it only after the PIN.

At the first login the server shows you a QR code. Scan it with the phone, the server disconnects you and you log in once more, now also with a code from the phone. The first time it must be PuTTY or ssh, not WinSCP.

WHEN YOU DO NOT WANT TO TYPE THE PIN ANY MORE
After the first login you can remove it from the file, then the key and the code from the phone are enough:
- Linux and Mac: run this command, enter the PIN and then only press Enter twice:

ssh-keygen -p -f ~/.ssh/id_ed25519_{login}

- Windows: PuTTYgen, Load, enter the PIN, clear both fields Key passphrase, Save private key

Do not give the key to anybody. If you lose it, call the administrator at once. After saving the file delete this mail, also from the trash.

Administrator: {kontakt}
""")


def reset_text(login, covers):
    """The mail of "Reset konta" (owner, 0.9.22). It goes before the new key: the new file has the same name, so the old one must be deleted first."""
    lines = ", ".join(covers)
    sk_phone = f"- v mobile, v aplikácii na kódy, starý riadok {lines} ({login})\n" if covers else f"- v mobile, v aplikácii na kódy, starý riadok k účtu {login}\n"
    en_phone = f"- in the phone, in the app for the codes, the old line {lines} ({login})\n" if covers else f"- in the phone, in the app for the codes, the old line of the account {login}\n"
    return t(f"""Dobrý deň, {{meno}},

správca resetoval váš účet {login}. Staré údaje UŽ NEPLATIA: starý PIN, starý kľúč ani starý kód z mobilu. Začínate ako s novým účtom. Vaše súbory na serveri ostali.

NAJPRV ZMAŽTE STARÉ (skôr, než si uložíte nový kľúč, má totiž rovnaké meno súboru)
- starý súbor {login}.ppk (Windows: PuTTY, WinSCP), ak ho máte aj v programe Pageant, odoberte ho aj tam
- starý súbor {key_file(login)}, na Linuxe a Macu týmto príkazom:

rm -f ~/.ssh/{key_file(login)}

{sk_phone}- staré maily s PIN-om a kľúčom, aj z koša

POTOM
1. Príde vám mail s prvou polovicou nového PIN-u a mail s novým kľúčom.
2. Počkajte na telefonát správcu, povie vám druhú polovicu.
3. Prihláste sa a naskenujte nový QR kód do mobilu.

Ak o resete neviete, ihneď volajte správcu: {{kontakt}}
""", f"""Hello {{meno}},

the administrator has reset your account {login}. The old data ARE NOT VALID ANY MORE: the old PIN, the old key and the old code from the phone. You start as with a new account. Your files on the server stayed.

DELETE THE OLD THINGS FIRST (before you save the new key, its file has the same name)
- the old file {login}.ppk (Windows: PuTTY, WinSCP), if you have it in Pageant too, remove it there as well
- the old file {key_file(login)}, on Linux and Mac with this command:

rm -f ~/.ssh/{key_file(login)}

{en_phone}- the old mails with the PIN and the key, also from the trash

THEN
1. You get a mail with the first half of the new PIN and a mail with the new key.
2. Wait for the call of the administrator, who tells you the second half.
3. Log in and scan the new QR code with the phone.

If you do not know about the reset, call the administrator at once: {{kontakt}}
""")


def send_reset(person, covers):
    mailer.send(person.email, t(f"Prístup na server, účet {person.login}: reset, staré údaje neplatia", f"Access to a server, account {person.login}: reset, the old data are not valid"),
                fill(reset_text(person.login, covers), person))


def key_file(login):
    return f"id_ed25519_{login}"


def setup_commands(login):
    """What the person runs once on Linux / Mac: ssh then finds the key by the login, "ssh -l login IP" is enough. Only ~/.ssh/config of the person, twice does no harm."""
    return (f"chmod 600 ~/.ssh/{key_file(login)}\n"
            f"grep -qsxF 'Match user {login}' ~/.ssh/config || printf '\\nMatch user {login}\\n    IdentityFile ~/.ssh/{key_file(login)}\\n' >> ~/.ssh/config\n"
            "chmod 600 ~/.ssh/config")


@sensitive_variables("pin", "values")
def fill(text, person, pin="", file=""):
    values = {"meno": person.name, "pin": pin, "subor": file, "kontakt": Settings.load().admin_contact or "—",
              "login": person.login, "prikaz": setup_commands(person.login)}
    return re.sub(r"\{(meno|pin|subor|kontakt|login|prikaz)\}", lambda m: values[m[1]], text)


def shared_mailbox(email):
    return email.split("@")[0].lower() in SHARED


def warnings(person):
    """What changed at the source in NetBox. Nothing is blocked or changed by itself."""
    rows = []
    if person.ended:
        return rows
    src = person.user if person.source == "user" else person.contact
    if src is None:
        rows.append(t("V NetBoxe bol zmazaný.", "Deleted in NetBox."))
    name = src and (src.get_full_name() if person.source == "user" else src.name)
    if name and name != person.name:
        rows.append(t(f"V NetBoxe má teraz iné meno: {name}. Zmeníš ho cez Upraviť, login ostáva.", f"The name in NetBox is different now: {name}. Change it with Edit, the login stays."))
    if person.user and not person.user.is_active:
        rows.append(t("Jeho účet v NetBoxe je vypnutý.", "The NetBox user is disabled."))
    if src is not None and src.email and src.email.lower() != person.email:
        rows.append(t(f"V NetBoxe má teraz iný mail: {src.email}. Zmenu treba nanovo overiť.", f"The mail in NetBox is different now: {src.email}. The change must be verified again."))
    if person.contact and person.contact.phone and person.contact.phone.strip() != person.phone:
        rows.append(t(f"V NetBoxe má teraz iný telefón: {person.contact.phone}.", f"The phone in NetBox is different now: {person.contact.phone}."))
    return rows


def _purpose(person):
    return f"linux-agent-pin:{person.pk}"


def wipe_pin(person):
    person.pin_digest = person.pin_second = person.file_ppk = person.file_openssh = ""


@sensitive_variables("first", "second")
def send_pin(person, keep=False):
    """A new PIN and a new key locked with it; the first half goes by mail. Without a sent mail nothing changes.
    keep = the key stays (her own one, or a lost phone): the PIN is only for the server."""
    from netbox_user_pin import crypto

    if not keyfiles.bcrypt_ready():
        raise MailError(t("Na NetBox serveri chýba knižnica bcrypt, spusti celý inštalačný príkaz pluginu.", "The library bcrypt is missing on the NetBox server, run the whole install command of the plugin."))
    keep = bool(keep and person.pub_key)
    first, second = ("".join(secrets.choice(ALPHABET) for _ in range(HALF)) for _ in range(2))
    pub, ppk, openssh = ("", "", "") if keep else keyfiles.new_key(person.key_name, first + second)
    mailer.send(person.email, t(f"Prístup na server, účet {person.login}: prvá polovica PIN-u", f"Access to a server, account {person.login}: the first half of the PIN"), fill(Settings.load().pin_text or pin_text(), person, pin=first) + (t(
        "\nSúbor s kľúčom ostáva ten istý a otvárate ho ako doteraz. Tento PIN si vypýta iba server, keď si na ňom budete nastavovať kód z mobilu.\n",
        "\nThe file with the key stays the same and you open it as before. Only the server asks for this PIN when you set up the code from the phone.\n") if keep else ""))
    person.pin_digest, person.pin_second = crypto.keyed_digest(first, _purpose(person)), crypto.encrypt(second, AAD)
    person.pin_sent, person.pin_tries, person.pin_told = timezone.now(), 0, None
    if keep:
        person.file_ppk = person.file_openssh = ""  # locked with the old PIN, which nobody knows any more
        person.save()
        return
    person.pub_key, person.own_key, person.key_sent = pub, False, None
    person.file_ppk, person.file_openssh = crypto.encrypt(ppk, AAD), crypto.encrypt(openssh, AAD)
    person.save()
    KeyOwner.objects.update_or_create(fp=person.fp, defaults={"person": person, "service": False, "mailed": True})


def forget_key(person):
    """The login has changed, nobody has used the key yet: a new PIN and key with the new name go out. Not saved here; an own key stays."""
    if not person.own_key:
        person.pub_key = person.file_ppk = person.file_openssh = person.pin_digest = person.pin_second = ""
        person.pin_sent = person.pin_told = person.key_sent = None


def send_key(person):
    from netbox_user_pin import crypto

    if not person.can_send_key:
        raise MailError(t("Kľúč už nie je k dispozícii, pošli nový PIN.", "The key is not available any more, send a new PIN."))
    files = [(name, crypto.decrypt(secret, AAD)) for name, secret in ((f"{person.login}.ppk", person.file_ppk), (key_file(person.login), person.file_openssh)) if secret]
    text = Settings.load().key_text or key_text()
    if "{prikaz}" not in text:  # an own text from before 0.9.15
        text = text.rstrip() + t("\n\nLinux a Mac, spustite raz:\n\n{prikaz}\n\nPotom stačí: ssh -l {login} IP\n", "\n\nLinux and Mac, run once:\n\n{prikaz}\n\nThen this is enough: ssh -l {login} IP\n")
    mailer.send(person.email, t(f"Prístup na server, účet {person.login}: váš kľúč", f"Access to a server, account {person.login}: your key"), fill(text, person, file=", ".join(name for name, _ in files)), files)
    person.key_sent = timezone.now()
    person.save(update_fields=["key_sent"])


@sensitive_variables("half", "second")
def check_first_half(person, half):
    """(second half, "") when the person read the right first half from the mail, else ("", why). The mail is verified by it."""
    from netbox_user_pin import crypto

    if person.ended or not person.pin_valid or not person.pin_second or (person.pin_told and person.pin_told < timezone.now() - SHOWN):
        return "", t("PIN už neplatí, pošli nový.", "The PIN is not valid any more, send a new one.")
    if not crypto.check_keyed_digest(re.sub(r"[\s-]", "", half).upper(), _purpose(person), person.pin_digest):
        person.pin_tries += 1
        if person.pin_tries >= TRIES:
            wipe_pin(person)
        person.save()
        left = TRIES - person.pin_tries
        return "", t(f"Nesedí. Zostáva pokusov: {left}.", f"It does not match. Attempts left: {left}.") if left > 0 else \
            t("Päťkrát zle, PIN prestal platiť. Pošli nový.", "Wrong five times, the PIN is not valid any more. Send a new one.")
    person.pin_tries, person.pin_told, person.verified = 0, person.pin_told or timezone.now(), person.verified or timezone.now()
    person.save()
    return crypto.decrypt(person.pin_second, AAD), ""


def second_half(person):
    from netbox_user_pin import crypto

    return crypto.decrypt(person.pin_second, AAD) if person.pin_second else ""


def set_own_key(person, text):
    """The person made the pair, NetBox gets only the public key. ValueError = why not."""
    key = accounts.clean_key(text)
    info = accounts.key_info(key)
    if accounts.key_strength(info) == 0:
        raise ValueError(t("Tento kľúč je slabý. Treba ed25519 alebo RSA aspoň 2048 bitov.", "This key is weak. Use ed25519 or RSA with at least 2048 bits."))
    owner = KeyOwner.objects.filter(fp=info["fp"]).select_related("person").first()
    if owner and owner.person_id != person.pk:
        raise ValueError(t(f"Tento kľúč už patrí: {owner.person}.", f"This key already belongs to: {owner.person}."))
    person.pub_key, person.own_key, person.key_sent, person.file_ppk, person.file_openssh = key, True, None, "", ""
    person.save()
    KeyOwner.objects.update_or_create(fp=info["fp"], defaults={"person": person, "service": False, "mailed": False})


def change_mail(person, email):
    """The old PIN and the unsent key end, the new address must be verified. Returns the old address."""
    old = person.email
    for p in [person, *person.twins.select_for_update()]:
        p.email, p.verified = email, None
        wipe_pin(p)
        p.pin_sent = p.pin_told = None
        p.save()
    return old


def key_places(person):
    """[(server, user of the server, key)] where the keys of the person work now; keys of services do not count."""
    fps = set(person.keys.filter(service=False).values_list("fp", flat=True))
    return [(s, u, k["fp"]) for k in accounts.all_keys() if k["fp"] in fps for s, u, paused in k["places"] if not paused]


def other_keys(person):
    """Working keys in her accounts that belong to nobody: after the end somebody could still log in with them."""
    known = set(KeyOwner.objects.values_list("fp", flat=True))
    mine = {(a.server_id, a.username) for a in person.accounts.filter(service=False)}
    return [(s, u, k["comment"] or k["fp"]) for k in accounts.all_keys() if k["fp"] not in known for s, u, paused in k["places"] if not paused and (s.pk, u) in mine]


def end(person):
    person.ended = timezone.now()
    wipe_pin(person)
    person.save()


def release(user, contact):
    """The same human comes back with a new login: the ended person keeps the history, the link to NetBox goes to the new one."""
    for who in ({"user": user}, {"contact": contact}):
        if next(iter(who.values())):
            Person.objects.exclude(ended=None).filter(**who).update(**dict.fromkeys(who))


def reopen(person):
    """Came back: everything from the beginning, the mail must be verified again."""
    if any(p.base != person.base or p.kind == person.kind for p in person.twins):
        raise ValueError(t("Tento človek už má novú osobu s rovnakým mailom.", "This human already has a new person with the same mail."))
    person.ended = person.verified = person.pin_sent = person.pin_told = person.key_sent = None
    person.save()


def tell_admins(request, subject, body, extra=()):
    """Only the people chosen on the page Mail (and extra addresses). An information only: its failure stops nothing. Returns the problem or ""."""
    st = Settings.load()
    to = {u.email.lower() for u in st.mail_admins.filter(is_active=True).exclude(email="").exclude(pk=request.user.pk) if accounts.can_view(u)}
    try:
        for address in sorted(to | set(extra)):
            mailer.send(address, subject, body)
    except MailError as e:
        return str(e)
    return ""


def cleanup():
    """Once a day (jobs.py): what is not needed any more leaves the database."""
    now = timezone.now()
    Person.objects.filter(pin_told__lt=now - SHOWN).exclude(pin_digest="").update(pin_digest="", pin_second="")
    Person.objects.filter(pin_sent__lt=now - timedelta(days=Person.PIN_DAYS)).exclude(pin_digest="", file_ppk="").update(
        pin_digest="", pin_second="", file_ppk="", file_openssh="")
    return Person.objects.filter(ended__lt=now - timedelta(days=Settings.load().keep_days)).delete()[0]


def candidates(request, q="", group="", every=False):
    """NetBox users and contacts that are not persons yet. Only what the administrator may see in NetBox and what is chosen in Settings (every = both)."""
    from tenancy.models import Contact, ContactGroup

    users = get_user_model().objects.filter(is_active=True).exclude(pk__in=Person.objects.filter(ended=None).exclude(user=None).values("user"))
    contacts = Contact.objects.restrict(request.user, "view").exclude(pk__in=Person.objects.filter(ended=None).exclude(contact=None).values("contact"))
    if q:
        users = users.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q))
        contacts = contacts.filter(Q(name__icontains=q) | Q(email__icontains=q))
    if group.isdigit() and (g := ContactGroup.objects.restrict(request.user, "view").filter(pk=group).first()):
        users, contacts = users.none(), contacts.filter(groups__in=g.get_descendants(include_self=True))
    if not request.user.has_perm("users.view_user"):
        users = users.none()
    source = Settings.load().people_from
    if not every and source not in ("users", "both"):
        users = users.none()
    if not every and source not in ("contacts", "both"):
        contacts = contacts.none()
    return users.order_by("username"), contacts.distinct().order_by("name", "pk")
