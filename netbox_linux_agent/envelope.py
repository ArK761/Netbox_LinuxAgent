"""The password of root on paper in a safe, the only place where it is shown. Two lists of every server: who may see it, and who only gets the mails. It never changes by itself: the paper must work also when everybody forgot about it. It changes only
when somebody prints a new one. Until she confirms that it is printed and stored, the people chosen for this server get a mail again and again (Settings.envelope_hours)."""
import io
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from . import audit, mailer, rootpw
from .accounts import can_view
from .i18n import stamp, t
from .mailer import MailError
from .models import AuditEvent, RootPassword, Settings

PRINT = timedelta(minutes=30)  # who made it sees it so long
AFTER = timedelta(hours=1)  # time to print it before the first mail
YEAR = timedelta(days=365)


def state(rec):
    """"" = no envelope, ok, or what is wrong: new, left, seen, year."""
    if not (rec and rec.envelope):
        return ""
    return "new" if not rec.stored or rec.pending else "left" if left(rec) else "seen" if rec.seen else "year" if rec.stored < timezone.now() - YEAR else "ok"


def left(rec):
    """Names of people who saw this very password and may not see it any more (taken from the list or the group, account ended)."""
    if not rec.changed:
        return []
    rows = AuditEvent.objects.filter(server_id=rec.server_id, code__in=("envelope_shown", "root_shown"), created__gte=rec.changed).exclude(ok=False).select_related("user")
    people = {e.username: e.user for e in rows}
    return sorted(name for name, u in people.items() if u is None or not rootpw.chosen(u).filter(pk=rec.pk).exists())


def text(what, rec=None):
    who = ", ".join(left(rec)) if what == "left" else ""
    return {"left": t(f"heslo pozná {who} a už ho vidieť nesmie, treba vytlačiť novú", f"{who} knows the password and may not see it any more, print a new one"),
            "new": t("nová obálka nie je potvrdená: vytlačiť, uložiť do trezora a potvrdiť", "the new envelope is not confirmed: print it, put it into the safe and confirm"),
            "seen": t("heslo z obálky si niekto pozrel, treba vytlačiť novú", "somebody looked at the password of the envelope, print a new one"),
            "year": t("obálka je staršia ako rok, treba vytlačiť novú", "the envelope is older than a year, print a new one")}.get(what, "")


def people(rec):
    """Only who was chosen and still has access to the plugin."""
    return [u for u in rec.mail_to.filter(is_active=True).exclude(email="") if can_view(u)]


def tell(rec, subject, body):
    """An information for the chosen people of one server. Returns the problem or ""."""
    try:
        for u in people(rec):
            mailer.send(u.email, subject, body, server=rec.server)
    except MailError as e:
        audit.log("envelope_mail_failed", rec.server, detail=str(e)[:300], ok=False)
        return str(e)
    return ""


def viewers(rec, user, added, removed):
    """The list of who may see it changed: never quietly, an administrator can add also herself."""
    who, name = user.get_full_name() or user.username, rec.server.name
    lines = "\n".join([f"+ {x}" for x in added] + [f"- {x}" for x in removed])
    return tell(rec, t(f"Obálka: {name}, zmena kto vidí heslo roota", f"Envelope: {name}, who sees the password of root was changed"), t(
        f"{who} zmenil zoznam ľudí, ktorí môžu vidieť heslo roota servera {name}:\n\n{lines}\n\n+ pridaný, - odobratý\n",
        f"{who} changed the list of people who may see the password of root of the server {name}:\n\n{lines}\n\n+ added, - removed\n"))


def made(rec, user):
    """At once when somebody makes a new one. Returns the problem or ""."""
    who, name = user.get_full_name() or user.username, rec.server.name
    problem = tell(rec, t(f"Obálka: {name}, nové heslo roota", f"Envelope: {name}, a new password of root"), t(
        f"{who} vytvára novú obálku s heslom roota servera {name}.\n\nTreba ju vytlačiť, uložiť do trezora a potvrdiť: Linux Agent, server {name}, záložka Obálka. Stará obálka prestane platiť.\n",
        f"{who} is making a new envelope with the password of root of the server {name}.\n\nIt has to be printed, put into the safe and confirmed: Linux Agent, server {name}, tab Envelope. The old envelope ends.\n"))
    if not problem and people(rec):
        RootPassword.objects.filter(pk=rec.pk).update(told=timezone.now())
    return problem


def stored(rec, user):
    """The end: printed and in the safe, no more reminders. Returns the problem or ""."""
    if not Settings.load().envelope_stored_mail:
        return ""
    who, name, when = user.get_full_name() or user.username, rec.server.name, stamp(rec.stored)
    return tell(rec, t(f"Obálka: {name}, vytlačená a uložená", f"Envelope: {name}, printed and stored"), t(
        f"Nová obálka s heslom roota servera {name} je vytlačená a uložená v trezore.\n\nPotvrdil: {who}, {when}\n\nStarú obálku znič, už neplatí. Pripomienky končia.\n",
        f"The new envelope with the password of root of the server {name} is printed and in the safe.\n\nConfirmed by: {who}, {when}\n\nDestroy the old one, it does not work any more. The reminders end.\n"))


def seen(rec, user):
    """At once when somebody looked."""
    who = user.get_full_name() or user.username
    if rec.envelope and people(rec):
        name = rec.server.name
        problem = tell(rec, t(f"Obálka: {name}, heslo roota bolo zobrazené", f"Envelope: {name}, the password of root was shown"), t(
            f"{who} si v NetBoxe pozrel heslo roota servera {name}.\n\n{"Obálka v trezore stále platí, treba však" if rec.stored else "Treba"} vytlačiť novú: Linux Agent, server {name}, záložka Obálka.\n",
            f"{who} looked at the password of root of the server {name} in NetBox.\n\n{"The envelope in the safe still works, but a" if rec.stored else "A"} new one is needed: Linux Agent, server {name}, tab Envelope.\n"))
        if not problem:
            RootPassword.objects.filter(pk=rec.pk).update(told=timezone.now())


def remind():
    """Every hour (jobs.py): one mail for everybody with all her servers, as often as it is set."""
    every = timedelta(hours=Settings.load().envelope_hours)
    now, todo, rows = timezone.now(), defaultdict(list), RootPassword.objects.filter(envelope=True, server__status="approved").select_related("server")
    for rec in rows:
        what = state(rec)
        if what == "ok" or rec.server.active_job or what == "new" and rec.made and rec.made > now - AFTER or rec.told and rec.told > now - (max(every, timedelta(days=7)) if what == "year" else every) + timedelta(minutes=10):
            continue
        for u in people(rec):
            todo[u].append((rec, what))
    for u, items in todo.items():
        lines = "\n".join(f"- {rec.server.name}: {text(what, rec)}" for rec, what in items)
        try:
            mailer.send(u.email, t("Obálka: treba vytlačiť heslo roota", "Envelope: the password of root has to be printed"), t(
                f"{lines}\n\nNetBox: Linux Agent, server, záložka Obálka. Tento mail sa opakuje, kým to niekto nepotvrdí.\n",
                f"{lines}\n\nNetBox: Linux Agent, the server, tab Envelope. This mail is repeated until somebody confirms it.\n"))
        except MailError as e:
            audit.log("envelope_mail_failed", None, detail=f"{u.username}: {e}"[:300], ok=False)
            continue
        RootPassword.objects.filter(pk__in=[rec.pk for rec, _what in items]).update(told=now)


def password(rec):
    """For the paper; only when the server has confirmed it."""
    from netbox_user_pin import crypto

    return crypto.decrypt(rec.secret, rootpw._aad(rec)) if rec.secret and not rec.pending else ""


def qr(value):
    """Plain text, a USB scanner types it like a keyboard. Made here, nothing goes out."""
    import segno

    out = io.BytesIO()
    segno.make(value, error="m", micro=False).save(out, kind="svg", scale=5, border=4, dark="#000", light="#fff", xmldecl=False, svgns=True)
    return out.getvalue().decode()
