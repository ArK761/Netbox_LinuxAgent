"""Tab Access of one server: who gets there and what she may do. A person is chosen from the contact groups of NetBox, she gets her own account,
key and code from the phone. Two levels = two accounts, each with its own key
and code: x-lu is ordinary and never gets root, x-la may become root (sudo -i asks for a new code)."""
from . import accounts, logins, mailer
from .i18n import t
from .models import AccountOwner, AuditEvent, Job
from .persons import bad_login


def rows(server):
    """People with an account here; services are not people."""
    users, res = {u["name"]: u for u in server.users}, []
    for a in AccountOwner.objects.filter(server=server, service=False).select_related("person").order_by("person__name", "username"):
        u = users.get(a.username)
        if u is None or not u["uid"]:
            continue
        code, p = u.get("code") or {}, a.person
        waits = code.get("state") in ("setup", "open")
        res.append({"again": [x.server.name for x in logins.restartable(p)], "a": a, "p": p, "u": u, "code": code, "root": u["level"] == "admin", "never": p.kind == "lu" and a.username == p.login, "taken": p.kind == "la" and a.username == p.login and u["level"] != "admin", "why": "" if code else logins.why_not(server, p),
                    # the key from NetBox is opened with the PIN; an own key is not, there the server asks for the PIN
                    "delete": accounts.may_delete(server, u), "wrong": a.username == p.login and unused(p), "call": waits and not p.ended and (p.own_key or not p.pin_told), "allow": waits and not p.ended and not p.own_key and bool(p.pin_told)})
    return res


def here(server, login):
    return any(u["name"] == login for u in server.users) or server.account_owners.filter(username=login).exists()


def unused(person):
    """The login can still be corrected: accounts were made with it, but nobody has ever finished the first login."""
    places = [(a, logins.state(a.server, a.username)) for a in person.accounts.filter(username=person.login).select_related("server")]
    return bool(places) and not Job.objects.filter(status__in=Job.ACTIVE, params__user=person.login).exists() and all(
        not a.service and a.server.testing and code.get("state") in ("setup", "open") and not code.get("since")
        and not AuditEvent.objects.filter(server=a.server, code="seen_code_on", detail=a.username).exists() for a, code in places)


def why_new(server, person):
    """"" or why this person cannot get an account here now. A key is made on the way; a login that may still change is no reason."""
    if not (server.testing and server.enabled):
        return t("zatiaľ to ide iba na testovacích serveroch", "for now it works only on test servers")
    if person.ended:
        return t("prístup tohto človeka je ukončený", "the access of this person has ended")
    return logins.why_not(server, person, key=False)


def base_of(person):
    """The login without -la / -lu when it cannot change any more, else ""."""
    return next((p.base for p in [person, *person.twins] if p.login_fixed and not bad_login(p.base)), "")


def target(person, kind):
    """The login of this kind: the one she has, or this one when nothing was made with it yet. None = a second one is to be made."""
    if person.kind == kind:
        return person
    return person.twins.filter(kind=kind).first() or (None if person.login_fixed or person.key_servers else person)


def choices(server, person):
    """What can be made here, for the form: an ordinary account (-lu) and one that may become root (-la)."""
    base, res = base_of(person), []
    for kind, level in (("lu", "user"), ("la", "root")):
        p = target(person, kind)
        login = p.login if p and p.kind == kind and p.login_fixed else f"{base}-{kind}" if base else ""
        servers = p.key_servers if p else []
        own = bool(p and p.own_key)
        why = t("tento účet tu už má", "has this account here already") if login and here(server, login) else "" if own or servers else mailer.problem()
        res.append({"kind": kind, "level": level, "login": login, "servers": servers, "own": own, "why": why})
    return res
