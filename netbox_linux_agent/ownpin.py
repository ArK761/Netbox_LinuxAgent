"""The own PIN of a person (owner, 0.9.39): 6 digits only in the head, for the case of a stolen phone and key together. The person chooses it on a
server, every day a new one; sudo -i asks for it and so does the login, together with the code from the phone. NetBox never sees the PIN: it
carries the slow hash from the server where it was chosen to the other ones with an account of the same person. 6 digits can be guessed from
the hash, so it is encrypted here (backups._secrets) and never in a job, in the audit or in a mail."""
import re
import time

from django.db import transaction
from django.utils import timezone

from . import audit, mailer, persons
from .i18n import t
from .models import AccountOwner, Person, Settings

HASH = re.compile(r"[0-9a-f]{32}\$[0-9a-f]{64}")
MOST = 500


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
    pins = {}
    for a in AccountOwner.objects.filter(server=server, username__in=names, service=False, person__ended=None).select_related("person"):
        p, mine, sent = a.person, _number(have.get(a.username)), new.get(a.username)
        try:
            if isinstance(sent, dict) and HASH.fullmatch(str(sent.get("hash"))) and _number(sent.get("at")) > p.own_pin_at:
                p = _save(p.pk, sent["hash"], sent["at"])
                audit.log("seen_own_pin", server, detail=a.username)
            if p.own_pin_at and (p.own_pin_at != mine or sent):
                pins[a.username] = {"hash": crypto.decrypt(p.own_pin, persons.AAD) if p.own_pin else "", "at": p.own_pin_at}
        except crypto.DecryptionError:  # the key of UserPIN is gone: the servers keep what they have
            continue
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return {"pins": pins, "since": int(midnight.timestamp()), "every": Settings.load().interval}


def _save(pk, digest, at):
    from netbox_user_pin import crypto

    with transaction.atomic():
        p = Person.objects.select_for_update().get(pk=pk)
        if at > p.own_pin_at:  # a clock of a server that goes ahead must not win for ever
            p.own_pin, p.own_pin_at = crypto.encrypt(digest, persons.AAD), max(min(at, int(time.time())), p.own_pin_at + 1)
            p.save(update_fields=["own_pin", "own_pin_at"])
    return p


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
            f"Dobrý deň, {person.name},\n\nsprávca zrušil váš PIN k účtu {person.login}. Kľúč aj kód z mobilu OSTÁVAJÚ, nič s nimi nerobte.\n\n"
            f"ČO TREBA SPRAVIŤ\n1. Počkajte minútu a prihláste sa ako vždy.\n2. Server si vypýta iba 6 číslic z mobilu.\n3. Hneď potom si zvolíte nový PIN, 6 číslic. Majte ho iba v hlave.\n\n"
            f"Ak ste o to nežiadali, ihneď volajte správcu: {contact}\n",
            f"Hello {person.name},\n\nthe administrator cancelled your PIN of the account {person.login}. The key and the code from the phone STAY, do nothing with them.\n\n"
            f"WHAT TO DO\n1. Wait a minute and log in as always.\n2. The server asks only for the 6 digits from the phone.\n3. Right after that you choose a new PIN, 6 digits. Keep it only in your head.\n\n"
            f"If you did not ask for it, call the administrator at once: {contact}\n"))
    except mailer.MailError as e:
        return str(e)
    return ""
