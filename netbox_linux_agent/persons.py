"""Persons: verification of the mail, PIN in two halves, SSH key locked with it. Everything only from the pages of the administrator."""
import re
import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import accounts, audit, keyfiles, mailer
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

pripravujeme vám prístup na server. Toto je prvá polovica vášho aktivačného kódu (8 znakov):

{pin}

Aktivačný kód má 16 znakov. Prvých 8 je v tomto maile, druhých 8 vám povie správca telefonicky. Píšu sa spolu, bez medzery.
Kľúč na prihlásenie príde v ďalšom maile, je v ňom aj celý postup.

Pripravte si:
- do mobilu si nainštalujte aplikáciu Google Authenticator alebo Microsoft Authenticator

Dodržte, prosím:
- aktivačný kód je iba na jedno použitie: server si ho vypýta raz, pri prvom prihlásení; potom tento mail zmažte aj z koša
- tento mail ani aktivačný kód nikomu neposielajte a nehovorte
- nemajte zapnuté preposielanie pošty na iné adresy
- k vašej schránke nesmie mať prístup nikto iný
- kľúč a mobil s kódmi používate iba vy a zodpovedáte za ne
- pri strate alebo podozrení ihneď volajte správcu
- ak ste o prístup nežiadali, oznámte nám to
- prihlásenia a zmeny na serveri sa zaznamenávajú

Správca: {kontakt}
""", """Hello {meno},

we are preparing your access to a server. This is the first half of your activation code (8 characters):

{pin}

The activation code has 16 characters. The first 8 are in this mail, the administrator tells you the other 8 by phone. They are written together, without a space.
The key for the login comes in the next mail, with all the steps.

Prepare:
- install Google Authenticator or Microsoft Authenticator on your phone

Please:
- the activation code is for one use: the server asks for it once, at the first login; then delete this mail, also from the trash
- do not send or tell this mail or the activation code to anybody
- do not have forwarding to other addresses switched on
- nobody else may have access to your mailbox
- only you use the key and the phone with the codes and you are responsible for them
- if you lose them or suspect anything, call the administrator at once
- if you did not ask for the access, tell us
- logins and changes on the server are recorded

Administrator: {kontakt}
""")


def winscp_steps(login):
    """In every mail that is about a key (owner, 0.9.44). With a saved password WinSCP would send it instead of the code from the phone."""
    return t(f"""1. V hlavnom okne vyplňte adresu servera a meno účtu {login}. Heslo nechajte PRÁZDNE.
2. Pokročilé > SSH > Overovanie (Advanced > SSH > Authentication): pri "Súbor s privátnym kľúčom" (Private key file) vyberte súbor {login}.ppk.
3. Na tom istom mieste zrušte zaškrtnutie "Odpovedať heslom na prvú výzvu" (Respond with password to the first prompt).
4. OK, Uložiť, Prihlásiť. Najprv napíšte 6 číslic z mobilu, potom váš PIN.
Prvé prihlásenie a každý deň nový PIN robte vždy najprv cez PuTTY alebo ssh, až potom spustite WinSCP.""",
             f"""1. In the main window fill in the address of the server and the account {login}. Leave the password EMPTY.
2. Advanced > SSH > Authentication: at "Private key file" choose the file {login}.ppk.
3. At the same place untick "Respond with password to the first prompt".
4. OK, Save, Login. First type the 6 digits from the phone, then your PIN.
The first login and the new PIN of every day: always with PuTTY or ssh first, only then start WinSCP.""")


def key_text():
    return t("""Dobrý deň, {meno},

v prílohe je váš kľúč na prihlásenie: {subor}. Je to ten istý kľúč v dvoch tvaroch, .ppk je pre PuTTY a WinSCP, druhý pre Linux, Mac a ostatné programy.

Najprv počkajte na telefonát správcu, povie vám druhú polovicu aktivačného kódu. Prvú ste dostali iným mailom.

WINDOWS: PuTTY 0.75 alebo novšia
1. Uložte si súbor .ppk do svojho počítača.
2. Connection > SSH > Auth > Credentials, súbor vyberte pri "Private key file".

WINDOWS: WinSCP
{winscp}

LINUX A MAC
1. Súbor bez .ppk uložte do priečinka ~/.ssh, meno mu nemeňte.
2. Raz spustite tieto príkazy, stačí ich skopírovať:

{prikaz}

3. Odvtedy sa prihlasujete iba takto (IP je adresa servera, povie vám ju správca):

ssh -l {login} IP

PRVÉ PRIHLÁSENIE (cez PuTTY alebo ssh, nie cez WinSCP)
1. Server si vypýta celý aktivačný kód, 16 znakov spolu. Je to iba raz, potom ho už nikdy nepotrebujete.
2. Ukáže QR kód, naskenujte ho v mobile a napíšte 6 číslic.
3. Zvolíte si vlastný PIN.
4. Server vás odpojí a prihlásite sa ešte raz.

KAŽDÉ ĎALŠIE PRIHLÁSENIE
Kľúč, 6 číslic z mobilu a potom váš vlastný PIN. PIN si zvolíte pri prvom prihlásení a každý deň nový, 6 číslic. Majte ho iba v hlave, nikam ho nepíšte. Aktivačný kód už netreba.

Kľúč nikomu nedávajte. Keď ho stratíte, ihneď volajte správcu. Po uložení súboru tento mail zmažte aj z koša.

Správca: {kontakt}
""", """Hello {meno},

your login key is attached: {subor}. It is the same key in two forms, .ppk for PuTTY and WinSCP, the other one for Linux, Mac and other programs.

First wait for the call of the administrator, who tells you the second half of the activation code. You got the first one by another mail.

WINDOWS: PuTTY 0.75 or newer
1. Save the .ppk file to your computer.
2. Connection > SSH > Auth > Credentials, choose the file at "Private key file".

WINDOWS: WinSCP
{winscp}

LINUX AND MAC
1. Save the file without .ppk into the folder ~/.ssh, do not rename it.
2. Run these commands once, just copy them:

{prikaz}

3. From then on you log in only like this (IP is the address of the server, the administrator tells you):

ssh -l {login} IP

THE FIRST LOGIN (with PuTTY or ssh, not WinSCP)
1. The server asks for the whole activation code, 16 characters together. Only once, you never need it again.
2. It shows a QR code, scan it with the phone and type the 6 digits.
3. You choose your own PIN.
4. The server disconnects you and you log in once more.

EVERY OTHER LOGIN
The key, 6 digits from the phone and then your own PIN. You choose the PIN at the first login and a new one every day, 6 digits. Keep it only in your head, never write it down. The activation code is not needed any more.

Do not give the key to anybody. If you lose it, call the administrator at once. After saving the file delete this mail, also from the trash.

Administrator: {kontakt}
""")


def reset_text(login, covers):
    """The mail of "Reset konta" (owner, 0.9.22). It goes before the new key: the new file has the same name, so the old one must be deleted first."""
    lines = ", ".join(covers)
    sk_phone = f"- v mobile, v aplikácii na kódy, starý riadok {lines} ({login})\n" if covers else f"- v mobile, v aplikácii na kódy, starý riadok k účtu {login}\n"
    en_phone = f"- in the phone, in the app for the codes, the old line {lines} ({login})\n" if covers else f"- in the phone, in the app for the codes, the old line of the account {login}\n"
    return t(f"""Dobrý deň, {{meno}},

správca resetoval váš účet {login}. Staré údaje UŽ NEPLATIA: starý aktivačný kód, starý kľúč ani starý kód z mobilu. Začínate ako s novým účtom. Vaše súbory na serveri ostali.

NAJPRV ZMAŽTE STARÉ (skôr, než si uložíte nový kľúč, má totiž rovnaké meno súboru)
- starý súbor {login}.ppk (Windows: PuTTY, WinSCP), ak ho máte aj v programe Pageant, odoberte ho aj tam
- starý súbor {key_file(login)}, na Linuxe a Macu týmto príkazom:

rm -f ~/.ssh/{key_file(login)}

{sk_phone}- staré maily s aktivačným kódom a kľúčom, aj z koša

POTOM
1. Prídu vám ešte dva maily: 2/3 prvá polovica nového aktivačného kódu a 3/3 nový kľúč.
2. Počkajte na telefonát správcu, povie vám druhú polovicu.
3. Prihláste sa a naskenujte nový QR kód do mobilu.

Ak o resete neviete, ihneď volajte správcu: {{kontakt}}
""", f"""Hello {{meno}},

the administrator has reset your account {login}. The old data ARE NOT VALID ANY MORE: the old activation code, the old key and the old code from the phone. You start as with a new account. Your files on the server stayed.

DELETE THE OLD THINGS FIRST (before you save the new key, its file has the same name)
- the old file {login}.ppk (Windows: PuTTY, WinSCP), if you have it in Pageant too, remove it there as well
- the old file {key_file(login)}, on Linux and Mac with this command:

rm -f ~/.ssh/{key_file(login)}

{en_phone}- the old mails with the activation code and the key, also from the trash

THEN
1. You get two more mails: 2/3 the first half of the new activation code and 3/3 the new key.
2. Wait for the call of the administrator, who tells you the second half.
3. Log in and scan the new QR code with the phone.

If you do not know about the reset, call the administrator at once: {{kontakt}}
""")


def pin_mail(kind, login, covers):
    """(subject, text) of the mail with the first half of the activation code. Every reason has its own (owner, 0.9.26): the human must see what happened and
    what to do. new = a new account (the text may be changed by the administrator), reset = "Reset konta", 2fa = "Reset 2FA", server = one more
    server, again = the last activation code was not used in time."""
    if kind == "new":
        return t(f"Nový prístup na server, účet {login} (1/2): prvá polovica aktivačného kódu", f"New access to a server, account {login} (1/2): the first half of the activation code"), Settings.load().pin_text or pin_text()
    rows = ", ".join(covers)
    old_sk, old_en = f"starý riadok {rows} ({login})" if covers else f"starý riadok k účtu {login}", f"the old row {rows} ({login})" if covers else f"the old row of the account {login}"
    same_sk, same_en = "Kľúč OSTÁVA ten istý, nič s ním nerobte.", "The key STAYS the same, do nothing with it."
    subject, sk, en, first_sk, first_en = {
        "2fa": (t(f"Reset 2FA, účet {login}: nastavte si nový kód z mobilu", f"Reset of 2FA, account {login}: set up a new code from the phone"),
                f"správca zrušil váš starý kód z mobilu (2FA) pre účet {login}. Starý kód UŽ NEPLATÍ, treba si nastaviť nový.\n{same_sk}",
                f"the administrator cancelled your old code from the phone (2FA) for the account {login}. The old code IS NOT VALID ANY MORE, set up a new one.\n{same_en}",
                f"V mobile, v aplikácii na kódy, vymažte {old_sk}.", f"In the phone, in the app for the codes, delete {old_en}."),
        "reset": (t(f"Reset konta, účet {login} (2/3): prvá polovica nového aktivačného kódu", f"Reset of the account {login} (2/3): the first half of the new activation code"),
                  f"toto je nový aktivačný kód k resetovanému účtu {login}. Starý už neplatí. Nový kľúč príde v ďalšom maile.",
                  f"this is the new activation code for the account {login} after the reset. The old one is not valid any more. The new key comes in the next mail.",
                  "Zmažte staré údaje podľa mailu 1/3 a uložte si nový kľúč z mailu 3/3.", "Delete the old data as the mail 1/3 says and save the new key from the mail 3/3."),
        "server": (t(f"Prístup na ďalší server, účet {login}: prvá polovica aktivačného kódu", f"Access to one more server, account {login}: the first half of the activation code"),
                   f"správca vám pripravil účet {login} na ďalšom serveri. {same_sk} Kód z mobilu bude pre tento server nový, vlastný riadok.",
                   f"the administrator prepared the account {login} for you on one more server. {same_en} The code from the phone is a new one for this server, with its own row.",
                   "Staré riadky v mobile nechajte, platia pre iné servery.", "Leave the other rows in the phone, they are for other servers."),
        "again": (t(f"Nový aktivačný kód, účet {login}: prvá polovica", f"New activation code, account {login}: the first half"),
                  f"správca vám poslal nový aktivačný kód k účtu {login}, predošlý už neplatí. {same_sk}",
                  f"the administrator sent you a new activation code for the account {login}, the last one is not valid any more. {same_en}",
                  "Majte po ruke mobil s aplikáciou Google alebo Microsoft Authenticator.", "Have the phone with Google or Microsoft Authenticator ready."),
    }[kind]
    return subject, t(f"""Dobrý deň, {{meno}},

{sk}

PRVÁ POLOVICA AKTIVAČNÉHO KÓDU (8 znakov):

{{pin}}

Aktivačný kód má 16 znakov. Prvých 8 je v tomto maile, druhých 8 vám povie správca telefonicky. Píšu sa spolu, bez medzery. Platí iba aktivačný kód z najnovšieho mailu.

ČO TREBA SPRAVIŤ
1. {first_sk}
2. Počkajte na telefonát správcu. Prečítate mu prvú polovicu aktivačného kódu, on vám povie druhú.
3. Prihláste sa kľúčom cez PuTTY alebo príkazom ssh -l {login} IP (nie cez WinSCP).
4. Server si raz vypýta celý aktivačný kód, 16 znakov.
5. Ukáže QR kód. Naskenujte ho v mobile a napíšte 6 číslic z nového riadku.
6. Ak ešte nemáte vlastný PIN, zvolíte si ho: 6 číslic, iba do hlavy, každý deň nový.
7. Server vás odpojí. Prihláste sa ešte raz: najprv nové číslo z mobilu, potom sa server opýta na PIN. Aktivačný kód už netreba, tento mail zmažte aj z koša.

Aktivačný kód nikomu neposielajte. Ak o tom neviete, ihneď volajte správcu: {{kontakt}}
""", f"""Hello {{meno}},

{en}

THE FIRST HALF OF THE ACTIVATION CODE (8 characters):

{{pin}}

The activation code has 16 characters. The first 8 are in this mail, the administrator tells you the other 8 by phone. They are written together, without a space. Only the activation code from the newest mail is valid.

WHAT TO DO
1. {first_en}
2. Wait for the call of the administrator. You read out the first half of the activation code and get the second one.
3. Log in with the key: PuTTY or the command ssh -l {login} IP (not WinSCP).
4. The server asks once for the whole activation code, 16 characters.
5. It shows a QR code. Scan it with the phone and type the 6 digits of the new row.
6. If you have no own PIN yet, you choose it: 6 digits, only in your head, a new one every day.
7. The server disconnects you. Log in once more: first a new number from the phone, then the server asks for the PIN. The activation code is not needed any more, delete this mail, also from the trash.

Do not send the activation code to anybody. If you do not know about it, call the administrator at once: {{kontakt}}
""")


def send_reset(person, covers):
    mailer.send(person.email, t(f"Reset konta, účet {person.login} (1/3): staré údaje neplatia, čo zmazať", f"Reset of the account {person.login} (1/3): the old data are not valid, what to delete"),
                fill(reset_text(person.login, covers), person), person=person)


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
              "login": person.login, "prikaz": setup_commands(person.login), "winscp": winscp_steps(person.login)}
    return re.sub(r"\{(meno|pin|subor|kontakt|login|prikaz|winscp)\}", lambda m: values[m[1]], text)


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
def send_pin(person, keep=False, kind="", covers=()):
    """A new PIN for one use (the server asks for it once, before the QR code) and a new key; the first half goes by mail. Without a sent mail
    nothing changes. keep = the key stays: her own one, a lost phone, another server."""
    from netbox_user_pin import crypto

    keep = bool(keep and person.pub_key)
    first, second = ("".join(secrets.choice(ALPHABET) for _ in range(HALF)) for _ in range(2))
    pub, ppk, openssh = ("", "", "") if keep else keyfiles.new_key(person.key_name)
    subject, text = pin_mail(kind or ("again" if keep else "new"), person.login, covers)
    mailer.send(person.email, subject, fill(text, person, pin=first), person=person)
    person.pin_digest, person.pin_second = crypto.keyed_digest(first, _purpose(person)), crypto.encrypt(second, AAD)
    person.pin_sent, person.pin_tries, person.pin_told = timezone.now(), 0, None
    if keep:
        person.save()
        return
    person.pub_key, person.own_key, person.key_sent = pub, False, None
    person.file_ppk, person.file_openssh = crypto.encrypt(ppk, AAD), crypto.encrypt(openssh, AAD)
    person.save()
    KeyOwner.objects.update_or_create(fp=person.fp, defaults={"person": person, "service": False, "mailed": True})


def one_pin(person, kind, covers=()):
    """Every setup of a code needs a PIN. After a reset of 2FA always a new one with its own mail; for one more server not when a PIN that
    nobody has used yet is on the way (more servers at once, one call)."""
    if kind == "2fa" or not (person.pin_valid and person.pin_second and not person.pin_told):
        send_pin(person, True, kind, covers)
        audit.log("person_new_pin", None, None, person.login)


def forget_key(person):
    """The login has changed, nobody has used the key yet: a new PIN and key with the new name go out. Not saved here; an own key stays."""
    if not person.own_key:
        person.pub_key = person.file_ppk = person.file_openssh = person.pin_digest = person.pin_second = ""
        person.pin_sent = person.pin_told = person.key_sent = None


def send_key(person, reset=False):
    from netbox_user_pin import crypto

    if not person.can_send_key:
        raise MailError(t("Kľúč už nie je k dispozícii, pošli nový aktivačný kód.", "The key is not available any more, send a new activation code."))
    files = [(name, crypto.decrypt(secret, AAD)) for name, secret in ((f"{person.login}.ppk", person.file_ppk), (key_file(person.login), person.file_openssh)) if secret]
    text = Settings.load().key_text or key_text()
    if "{prikaz}" not in text:  # an own text from before 0.9.15
        text = text.rstrip() + t("\n\nLinux a Mac, spustite raz:\n\n{prikaz}\n\nPotom stačí: ssh -l {login} IP\n", "\n\nLinux and Mac, run once:\n\n{prikaz}\n\nThen this is enough: ssh -l {login} IP\n")
    if "{winscp}" not in text:  # and from before 0.9.44
        text = text.rstrip() + "\n\nWinSCP:\n{winscp}\n"
    mailer.send(person.email, t(f"Reset konta, účet {person.login} (3/3): nový kľúč", f"Reset of the account {person.login} (3/3): the new key") if reset else
                t(f"Nový prístup na server, účet {person.login} (2/2): váš kľúč a postup", f"New access to a server, account {person.login} (2/2): your key and the steps"), fill(text, person, file=", ".join(name for name, _ in files)), files, person=person)
    person.key_sent = timezone.now()
    person.save(update_fields=["key_sent"])


def ppk_commands(login):
    """For the computer of the person: from the Linux file the .ppk. One command joined with &&, so a question of sudo does not swallow the rest of what was pasted."""
    return ("(command -v puttygen >/dev/null || sudo apt install -y putty-tools || sudo dnf install -y putty) && \\\n"
            f"puttygen ~/.ssh/{key_file(login)} -o ~/{login}.ppk && \\\n"
            f"ls -l ~/{login}.ppk")


def send_guide(person):
    """She has one of the two files and needs the other one (owner, 0.9.42). There is no key in the mail and nothing changes anywhere."""
    login, file = person.login, key_file(person.login)
    back = (f"mkdir -p ~/.ssh && puttygen ~/{login}.ppk -O private-openssh -o ~/.ssh/{file}\n" + setup_commands(login))
    mailer.send(person.email, t(f"Návod: ako si vyrobiť súbor .ppk, účet {login}", f"Guide: how to make the .ppk file, account {login}"), fill(t(f"""Dobrý deň, {{meno}},

váš kľúč máte v súbore pre Linux a potrebujete ho aj pre PuTTY a WinSCP. Je to ten istý kľúč, iba v inom tvare. Vyrobíte si ho sami, nič nové netreba a na serveri sa nič nemení.

1. Na SVOJOM počítači s Linuxom, kde kľúč máte (nie na serveri), otvorte terminál a vložte naraz celý tento príkaz:

{ppk_commands(login)}

2. V domovskom priečinku vznikne súbor {login}.ppk. Preneste ho do Windows na USB kľúči, nikdy nie mailom.
3. PuTTY: Connection > SSH > Auth > Credentials, súbor vyberte pri "Private key file".
4. Súbor z USB kľúča zmažte.

WINSCP
{{winscp}}

Píše, že súbor {file} neexistuje? Možno ho máte v inom priečinku. Ak ho nemáte nikde, zavolajte správcovi, pošle vám nový kľúč.

NAOPAK, máte {login}.ppk a chýba vám súbor pre Linux? Uložte .ppk do domovského priečinka na Linuxe a vložte (treba program puttygen, balík putty-tools):

{back}

Prihlasujete sa ako doteraz, kód z mobilu aj PIN ostávajú. Kľúč nikomu neposielajte.
Ak ste o tento návod nežiadali, nič nerobte a zavolajte správcovi: {{kontakt}}
""", f"""Hello {{meno}},

you have your key in the file for Linux and need it for PuTTY and WinSCP too. It is the same key, only in another form. You make it yourself, nothing new is needed and nothing changes on the server.

1. On YOUR computer with Linux where the key is (not on the server) open a terminal and paste this whole command at once:

{ppk_commands(login)}

2. The file {login}.ppk appears in your home folder. Carry it to Windows on a USB stick, never by mail.
3. PuTTY: Connection > SSH > Auth > Credentials, choose the file at "Private key file".
4. Delete the file from the USB stick.

WINSCP
{{winscp}}

It says that the file {file} does not exist? Maybe it is in another folder. If you do not have it anywhere, call the administrator, who sends you a new key.

THE OTHER WAY ROUND, you have {login}.ppk and miss the file for Linux? Save the .ppk to your home folder on Linux and paste (the program puttygen is needed, package putty-tools):

{back}

You log in as before, the code from the phone and the PIN stay. Do not send the key to anybody.
If you did not ask for this guide, do nothing and call the administrator: {{kontakt}}
"""), person), person=person)


@sensitive_variables("ppk", "openssh")
def replace_key(person):
    """"Nový kľúč" (owner, 0.9.42): both files were lost. Only the key changes, the activation code, the code from the phone and the PIN stay.
    Returns the files; the private key goes straight to the mail and is never stored."""
    pub, ppk, openssh = keyfiles.new_key(person.key_name)
    person.pub_key, person.own_key, person.key_sent, person.file_ppk, person.file_openssh = pub, False, timezone.now(), "", ""
    person.save()
    KeyOwner.objects.update_or_create(fp=person.fp, defaults={"person": person, "service": False, "mailed": True})
    return [(f"{person.login}.ppk", ppk), (key_file(person.login), openssh)]


@sensitive_variables("files")
def send_new_key(person, files, covers):
    """The last step, the caller rolls everything back when the mail does not go."""
    login, file = person.login, key_file(person.login)
    at_sk, at_en = (f" Platí pre servery s krycím menom {', '.join(covers)}.", f" It is for the servers with the cover names {', '.join(covers)}.") if covers else ("", "")
    mailer.send(person.email, t(f"Nový kľúč, účet {login}: starý už neplatí", f"New key, account {login}: the old one is not valid any more"), fill(t(f"""Dobrý deň, {{meno}},

správca vám vymenil kľúč k účtu {login}. V prílohe je nový, {{subor}}. Starý do pár minút prestane platiť.{at_sk}
Kód z mobilu aj váš PIN OSTÁVAJÚ, s mobilom nič nerobte.

1. NAJPRV ZMAŽTE STARÉ SÚBORY, nové majú rovnaké meno: {login}.ppk (aj v programe Pageant) a {file}.

2. WINDOWS: uložte si súbor .ppk do svojho počítača.
PuTTY: Connection > SSH > Auth > Credentials, súbor vyberte pri "Private key file".

3. LINUX A MAC: súbor bez .ppk uložte do priečinka ~/.ssh, meno mu nemeňte, a spustite:

{{prikaz}}

4. Prihláste sa cez PuTTY alebo príkazom ssh -l {login} IP. Server si vypýta kód z mobilu a potom PIN.

5. AŽ POTOM WINSCP
{{winscp}}

Oba súbory si odložte, je to ten istý kľúč v dvoch tvaroch. Potom tento mail zmažte aj z koša.
Ak ste o nový kľúč nežiadali, ihneď volajte správcu: {{kontakt}}
""", f"""Hello {{meno}},

the administrator has changed your key for the account {login}. The new one is attached, {{subor}}. The old one ends within a few minutes.{at_en}
The code from the phone and your PIN STAY, do nothing with the phone.

1. DELETE THE OLD FILES FIRST, the new ones have the same names: {login}.ppk (also in Pageant) and {file}.

2. WINDOWS: save the .ppk file to your computer.
PuTTY: Connection > SSH > Auth > Credentials, choose the file at "Private key file".

3. LINUX AND MAC: save the file without .ppk into the folder ~/.ssh, do not rename it, and run:

{{prikaz}}

4. Log in with PuTTY or the command ssh -l {login} IP. The server asks for the code from the phone and then for the PIN.

5. ONLY THEN WINSCP
{{winscp}}

Keep both files, it is the same key in two forms. Then delete this mail, also from the trash.
If you did not ask for a new key, call the administrator at once: {{kontakt}}
"""), person, file=", ".join(name for name, _ in files)), files, person=person)


@sensitive_variables("half", "second")
def check_first_half(person, half):
    """(second half, "") when the person read the right first half from the mail, else ("", why). The mail is verified by it."""
    from netbox_user_pin import crypto

    if person.ended or not person.pin_valid or not person.pin_second or (person.pin_told and person.pin_told < timezone.now() - SHOWN):
        return "", t("Aktivačný kód už neplatí, pošli nový.", "The activation code is not valid any more, send a new one.")
    if not crypto.check_keyed_digest(re.sub(r"[\s-]", "", half).upper(), _purpose(person), person.pin_digest):
        person.pin_tries += 1
        if person.pin_tries >= TRIES:
            wipe_pin(person)
        person.save()
        left = TRIES - person.pin_tries
        return "", t(f"Nesedí. Zostáva pokusov: {left}.", f"It does not match. Attempts left: {left}.") if left > 0 else \
            t("Päťkrát zle, aktivačný kód prestal platiť. Pošli nový.", "Wrong five times, the activation code is not valid any more. Send a new one.")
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
    from . import ownpin

    ownpin.forget(person)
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
        audit.log("mail_failed", None, request, f"{subject}: {e}", ok=False)
        return str(e)
    return ""


def cleanup():
    """Once a day (jobs.py): what is not needed any more leaves the database."""
    now = timezone.now()
    Person.objects.filter(pin_told__lt=now - SHOWN).exclude(pin_digest="", file_ppk="").update(pin_digest="", pin_second="", file_ppk="", file_openssh="")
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
