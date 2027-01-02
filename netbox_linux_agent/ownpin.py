"""The own PIN of a person (owner, 0.9.39): 6 digits only in the head, for the case of a stolen phone and key together. The person chooses it on a
server, every day a new one; sudo -i asks for it and so does the login, separately after the code from the phone. NetBox never sees the PIN: it
carries the slow hash from the server where it was chosen to the other ones with an account of the same person. 6 digits can be guessed from
the hash, so it is encrypted here (backups._secrets) and never in a job, in the audit or in a mail."""
import re
import threading
import time
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from . import audit, mailer, persons
from .i18n import stamp, t
from .models import AccountOwner, AuditEvent, Person, Settings

HASH = re.compile(r"[0-9a-f]{32}\$[0-9a-f]{64}")
MOST = 500
MAIL_AGAIN = 15  # minutes between two mails "NOT with WinSCP" to one account


def on(server):
    """For now only test servers: what changes the login goes there first."""
    return server.testing and server.accounts_on


def _number(x):
    return x if type(x) is int and 0 <= x < 1 << 40 else 0


def exchange(server, data):
    """What a server knows and what it should know. The newer one wins, a server only talks about the accounts of persons it really has."""
    from netbox_user_pin import crypto

    if not on(server) or not isinstance(data, dict):
        return {}
    have, new = (data.get(x) if isinstance(data.get(x), dict) else {} for x in ("have", "new"))
    names = {u["name"] for u in server.users if u.get("code")} & {str(x) for x in list(have)[:MOST]}
    pins, many, usual = {}, {}, Settings.load().pin_history
    for a in AccountOwner.objects.filter(server=server, username__in=names, service=False, person__ended=None).select_related("person"):
        p, mine, sent = a.person, _number(have.get(a.username)), new.get(a.username)
        many[a.username] = p.pin_history or usual
        try:
            if isinstance(sent, dict) and HASH.fullmatch(str(sent.get("hash"))) and _number(sent.get("at")) > p.own_pin_at:
                p = _save(p.pk, sent["hash"], sent["at"])
                audit.log("seen_own_pin", server, detail=a.username)
                if p.own_first:
                    _later(told, p, server)
                elif p.own_again:
                    audit.log("own_pin_again", server, detail=a.username, ok=False, person=p)
                    _later(again, p, server)
            if p.own_pin_at and (p.own_pin_at != mine or sent):
                pins[a.username] = {"hash": crypto.decrypt(p.own_pin, persons.AAD) if p.own_pin else "", "at": p.own_pin_at}
        except crypto.DecryptionError:  # the key of UserPIN is gone: the servers keep what they have
            continue
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    late = {str(x) for x in data["late"][:MOST]} if isinstance(data.get("late"), list) else set()
    for a in AccountOwner.objects.filter(server=server, username__in=names & late, service=False, person__ended=None).select_related("person"):
        phone = next(u["code"] for u in server.users if u["name"] == a.username)["state"] in ("setup", "open")  # the QR code was not shown yet
        if phone or a.person.own_pin_at < midnight.timestamp() or not a.person.own_pin:  # else chosen elsewhere meanwhile
            what, since = a.person.login + (" 2FA" if phone else ""), timezone.now() - timedelta(minutes=MAIL_AGAIN)
            reset = AuditEvent.objects.filter(code="own_pin_reset", detail=a.person.login, created__gte=since).first()
            if reset and not phone:  # a new reason, so once more
                since = reset.created
            # every try is in the audit; the mail not with every one, WinSCP tries it again by itself every 30 s (owner, 0.9.47)
            told_now = AuditEvent.objects.filter(code="own_pin_late", detail=what, created__gte=since).exists()
            audit.log("own_pin_late", server, detail=what + (t(", mail už odišiel pred chvíľou", ", the mail went a moment ago") if told_now else ""), ok=False, person=a.person)
            if not told_now:
                _later(no_window, a.person, server, phone)
    return {"pins": pins, "many": many, "since": int(midnight.timestamp()), "every": Settings.load().interval}


def _save(pk, digest, at):
    from netbox_user_pin import crypto

    with transaction.atomic():
        p = Person.objects.select_for_update().get(pk=pk)
        p.own_first = not p.own_pin
        p.own_again = bool(p.own_pin) and p.own_pin_at >= timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        if at > p.own_pin_at:  # a clock of a server that goes ahead must not win for ever
            p.own_pin, p.own_pin_at = crypto.encrypt(digest, persons.AAD), max(min(at, int(time.time())), p.own_pin_at + 1)
            p.save(update_fields=["own_pin", "own_pin_at"])
    return p


def again(person, server):
    """A second PIN in one day: nobody is asked for it twice, so it may be somebody else (owner, 0.9.77)."""
    contact = Settings.load().admin_contact or "—"
    try:
        mailer.send(person.email, t(f"PIN sa dnes zmenil druhýkrát, účet {person.login}", f"The PIN was changed for the second time today, account {person.login}"), t(
            f"Dobrý deň, {person.name},\n\nPIN k účtu {person.login} sa dnes zmenil ešte raz.\n\nKedy: {stamp(timezone.now())}\nServer, krycie meno: {server.cover or '—'}\n\n"
            f"Nový PIN si volíte iba raz za deň. AK STE HO TERAZ NEZMENILI VY, ihneď volajte správcu: {contact}\n",
            f"Hello {person.name},\n\nthe PIN of the account {person.login} was changed once more today.\n\nWhen: {stamp(timezone.now())}\nServer, cover name: {server.cover or '—'}\n\n"
            f"You choose a new PIN only once a day. IF IT WAS NOT YOU WHO CHANGED IT NOW, call the administrator at once: {contact}\n"), server=server, person=person)
    except mailer.MailError as e:
        audit.log("code_mail_failed", server, detail=f"{person.login}: {e}", ok=False)


def _later(f, *args):
    """The person waits at the server for the answer, the mail server may be slow."""
    def run():
        try:
            f(*args)
        finally:
            connection.close()

    threading.Thread(target=run, daemon=True).start()


def told(person, server):
    """The first PIN, also after "Reset PIN": where it is typed and how often (owner, 0.9.40). Not at the change of every day. Never the PIN itself."""
    def often(hours):
        return (t(f"raz za {hours} h z toho istého počítača, inde po každom novom PIN-e", f"once in {hours} h from the same computer, elsewhere after every new PIN"), t(f"raz za {hours} h", f"once in {hours} h")) if hours else (t("zakaždým", "every time"),) * 2

    root, contact = person.kind != "lu", Settings.load().admin_contact or "—"
    sk_root, en_root = ("2. Pri príkaze sudo -i: iba PIN.\n", "2. At the command sudo -i: only the PIN.\n") if root else ("", "")
    login, sudo = often(server.login_hours)[0], f"- sudo -i: {t('v každom novom prihlásení na server, v tom istom ', 'in every new login to the server, in the same one ')}{often(server.root_hours)[1]}\n" if root else ""
    try:
        mailer.send(person.email, t(f"PIN je nastavený, účet {person.login}: kde a ako často ho zadávate", f"The PIN is set, account {person.login}: where and how often you type it"), t(
            f"Dobrý deň, {person.name},\n\nk účtu {person.login} máte nastavený vlastný PIN, 6 číslic. Nepozná ho nikto, ani správca, preto v tomto maile nie je.\n\n"
            f"KDE HO ZADÁVATE\n1. Pri prihlásení na server: najprv kód z mobilu, potom sa server opýta na PIN.\n{sk_root}Nikde inde. Nikomu ho nehovorte ani neposielajte, ani správcovi.\n\n"
            f"AKO ČASTO\n- prihlásenie: {login}\n{sudo}- každý deň si pri prvom prihlásení zvolíte nový PIN\n\n"
            f"DOBRÉ VEDIEŤ\n- Jeden PIN platí pre tento účet na všetkých serveroch, ktoré PIN pýtajú. Zmeníte ho raz.\n- WinSCP: každý deň sa najprv prihláste cez PuTTY alebo ssh a zvoľte si PIN, až potom spustite WinSCP. Bez dnešného PIN-u vás nepustí. Pýta sa rovnako: kód z mobilu, potom PIN. Zvoliť nový PIN sa v ňom nedá.\n"
            f"- Päť zlých pokusov = 15 minút počkať.\n- Zabudnutý PIN: zavolajte správcu, zruší ho a zvolíte si nový.\n\n"
            f"Ak ste si PIN nenastavili vy, ihneď volajte správcu: {contact}\n",
            f"Hello {person.name},\n\nyour own PIN of the account {person.login} is set, 6 digits. Nobody knows it, not even the administrator, so it is not in this mail.\n\n"
            f"WHERE YOU TYPE IT\n1. At the login to a server: first the code from the phone, then the server asks for the PIN.\n{en_root}Nowhere else. Do not tell or send it to anybody, not even to the administrator.\n\n"
            f"HOW OFTEN\n- login: {login}\n{sudo}- every day you choose a new PIN at the first login\n\n"
            f"GOOD TO KNOW\n- One PIN works for this account on all servers that ask for a PIN. You change it once.\n- WinSCP: every day log in with PuTTY or ssh first and choose the PIN, only then start WinSCP. Without the PIN of today it does not let you in. It asks the same: the code from the phone, then the PIN. A new PIN cannot be chosen in it.\n"
            f"- Five wrong tries = wait 15 minutes.\n- A forgotten PIN: call the administrator, who cancels it and you choose a new one.\n\n"
            f"If it was not you who set the PIN, call the administrator at once: {contact}\n"), server=server, person=person)
    except mailer.MailError as e:
        audit.log("code_mail_failed", server, detail=f"{person.login}: {e}", ok=False)


def no_window(person, server, phone=False):
    """She came first with WinSCP or another program that cannot show our window (owner, 0.9.41): the PIN of the day, or the QR code of the
    first login (phone; there WinSCP does not get in at all)."""
    login, contact = person.login, Settings.load().admin_contact or "—"
    if phone:
        subject = t(f"NIE cez WinSCP: najprv nastavte kód z mobilu, účet {login}", f"NOT with WinSCP: first set up the code from the phone, account {login}")
        why_sk, why_en = "kód z mobilu (2FA) ešte nemáte nastavený, preto vás WinSCP nepustil. QR kód vo WinSCP nevidno", "the code from the phone (2FA) is not set up yet, so WinSCP did not let you in. It cannot show the QR code"
        do_sk, do_en = "Server ukáže, čo treba: aktivačný kód, QR kód do mobilu a váš PIN.", "The server shows what is needed: the activation code, the QR code for the phone and your PIN."
    else:
        subject = t(f"NIE cez WinSCP: najprv si zvoľte nový PIN, účet {login}", f"NOT with WinSCP: first choose a new PIN, account {login}")
        why_sk, why_en = ("váš PIN je ešte z predošlého dňa", "your PIN is from an earlier day") if person.own_pin else ("nemáte zvolený PIN", "you have no PIN")
        why_sk, why_en = why_sk + ". Nový sa vo WinSCP zvoliť nedá", why_en + ". A new one cannot be chosen in WinSCP"
        do_sk, do_en = "Server vás sám vyzve, zvolíte si nový PIN, 6 číslic.", "The server asks you itself, you choose a new PIN, 6 digits."
    try:
        mailer.send(person.email, subject, t(
            f"Dobrý deň, {person.name},\n\nváš účet {login} sa pokúsil prihlásiť na server s krycím menom {server.cover or '—'}, ale {why_sk}.\n\n"
            f"ČO TREBA SPRAVIŤ\n1. Prihláste sa na ten istý server cez PuTTY alebo príkazom ssh -l {login} IP.\n2. {do_sk}\n3. Až potom spustite WinSCP. Kód z mobilu aj PIN v ňom fungujú.\n\n"
            f"Tento mail príde najviac raz za {MAIL_AGAIN} minút.\nAk ste sa neprihlásili vy, ihneď volajte správcu: {contact}\n",
            f"Hello {person.name},\n\nyour account {login} tried to log in to the server with the cover name {server.cover or '—'}, but {why_en}.\n\n"
            f"WHAT TO DO\n1. Log in to the same server with PuTTY or the command ssh -l {login} IP.\n2. {do_en}\n3. Only then start WinSCP. The code from the phone and the PIN work in it.\n\n"
            f"This mail comes once in {MAIL_AGAIN} minutes at most.\nIf it was not you who logged in, call the administrator at once: {contact}\n"), server=server, person=person)
    except mailer.MailError as e:
        audit.log("code_mail_failed", server, detail=f"{login}: {e}", ok=False)


def forget(person):
    """The servers learn it at the next contact, the person chooses a new one at the next login. Not saved here."""
    if person.own_pin_at:
        person.own_pin, person.own_pin_at = "", max(int(time.time()), person.own_pin_at + 1)


def reset(person):
    """Reset PIN: forgotten. The key and the code from the phone stay. Returns why the mail did not go, "" = it did."""
    with transaction.atomic():
        person = Person.objects.select_for_update().get(pk=person.pk)
        forget(person)
        person.save(update_fields=["own_pin", "own_pin_at"])
    contact = Settings.load().admin_contact or "—"
    try:
        mailer.send(person.email, t(f"Reset PIN, účet {person.login}: zvolíte si nový", f"Reset of the PIN, account {person.login}: choose a new one"), t(
            f"Dobrý deň, {person.name},\n\nsprávca zrušil váš PIN k účtu {person.login}. Kto je práve prihlásený, toho server do minúty odpojí. Kľúč aj kód z mobilu OSTÁVAJÚ, nič s nimi nerobte.\n\n"
            f"ČO TREBA SPRAVIŤ\n1. Počkajte minútu a prihláste sa cez PuTTY alebo príkazom ssh -l {person.login} IP. NIE cez WinSCP, bez PIN-u vás nepustí.\n2. Server si vypýta iba 6 číslic z mobilu.\n3. Hneď potom si zvolíte nový PIN, 6 číslic. Majte ho iba v hlave.\n4. Až potom spustite WinSCP.\n\n"
            f"Ak ste o to nežiadali, ihneď volajte správcu: {contact}\n",
            f"Hello {person.name},\n\nthe administrator cancelled your PIN of the account {person.login}. Whoever is logged in now is disconnected within a minute. The key and the code from the phone STAY, do nothing with them.\n\n"
            f"WHAT TO DO\n1. Wait a minute and log in with PuTTY or the command ssh -l {person.login} IP. NOT with WinSCP, it does not let you in without a PIN.\n2. The server asks only for the 6 digits from the phone.\n3. Right after that you choose a new PIN, 6 digits. Keep it only in your head.\n4. Only then start WinSCP.\n\n"
            f"If you did not ask for it, call the administrator at once: {contact}\n"), person=person)
    except mailer.MailError as e:
        audit.log("mail_failed", None, None, f"Reset PIN, {person.login}: {e}", ok=False, person=person)
        return str(e)
    return ""
