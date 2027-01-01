"""Tab Access of one server, the only one about people and accounts (0.9.30): who gets there and what she may do. A person is chosen from the contact groups of NetBox, she gets her own account,
key and code from the phone. Two levels = two accounts, each with its own key
and code: x-lu is ordinary and never gets root, x-la may become root (sudo -i asks for a new code)."""
import time

from . import accounts, companies, envelope, logins, mailer, rootpw, times
from .i18n import t
from .models import AccountOwner, AuditEvent, Job, RootPassword
from .persons import bad_login


IDLE = 30  # days without a login, then it is said
ORDER = {"root": 0, "admin": 1, "root_group": 2, "limited": 3, "user": 4}


def everybody(server):
    """Every account of the server exactly once: root (more names with uid 0 are possible), people, others = services and accounts of nobody. Not here:
    the frozen ones (they have the tab with the hammer, ops.py) and those of the system without a login, which are shown only there and only when something is wrong."""
    whose = {o.username: o for o in AccountOwner.objects.filter(server=server).select_related("person")}
    care, on = companies.caretakers(server=server), accounts.switched_on()
    users = {}
    for u in sorted(server.users, key=lambda u: (ORDER.get(u["level"], 5), u["uid"], u["name"])):
        users[u["name"]] = {**u, "care": care.get((server.pk, u["name"])), "frozen": u["name"] in server.frozen, "owner": whose.get(u["name"]), "key_rows": u.get("keys", []), "can_delete": accounts.may_delete(server, u), "can_sweep": on and accounts.may_sweep(server, u),
                            "change": on and server.accounts_on and server.allow_accounts and (u["human"] or u["level"] != "user"), "real": u["human"] or u["level"] != "user"}
    people = rows(server, users)
    names = {r["u"]["name"] for r in people}
    rest = [u for u in users.values() if u["uid"] and u["name"] not in names]
    return {"roots": [u for u in users.values() if not u["uid"]], "people": people, "others": [u for u in rest if u["real"] and not (on and u["frozen"])], "root": root(server)}


def root(server):
    """The line of root: the envelope (only a link, everything about it is in its own tab) and the message for who tries it over SSH."""
    rec, now = RootPassword.objects.filter(server=server).first(), server.system.get("root_ssh", "")
    state, keys = envelope.state(rec), [k for u in server.users if not u["uid"] for k in u.get("keys", []) if not k.get("paused")]
    why = rootpw.ready(server, (0, 9, 28)) or ("" if now else t("Agent ešte neposlal, ako sa root hlási cez SSH.", "The agent has not sent yet how root logs in over SSH."))
    if not why and now == "yes" and not keys:
        why = t("Root ide cez SSH heslom a nemá žiadny kľúč, nikto by sa naň nedostal.", "Root logs in over SSH with a password and has no key, nobody would get there.")
    return {"envelope": state, "bad": envelope.text(state, rec), "ssh": now, "says": server.system.get("root_says") == "yes", "why": why, "keys": keys}


def rows(server, users=None):
    """People with an account here; services are not people."""
    users, res = users or {u["name"]: u for u in server.users}, []
    owners = AccountOwner.objects.filter(server=server, service=False).select_related("person").order_by("person__name", "username")
    under, now = companies.under({a.person for a in owners}), time.time()
    for a in owners:
        u = users.get(a.username)
        if u is None or not u["uid"]:
            continue
        code, p = logins.with_pin(u.get("code") or {}, a.person), a.person
        waits = code.get("state") in ("setup", "open")
        idle = int((now - u["last_login"]) // 86400) if u.get("last_login") else 0
        res.append({"under": under.get(p.pk), "idle": idle if idle >= IDLE else 0, "time": times.status(a), "again": [x.server.name for x in logins.restartable(p)], "a": a, "p": p, "u": u, "code": code, "root": u["level"] == "admin", "never": p.kind == "lu" and a.username == p.login, "taken": p.kind == "la" and a.username == p.login and u["level"] != "admin", "why": "" if code else logins.why_not(server, p),
                    "delete": accounts.may_delete(server, u), "wrong": a.username == p.login and unused(p), "call": waits and not p.ended})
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
        why = t("tento účet tu už má", "has this account here already") if login and here(server, login) else mailer.problem()
        res.append({"kind": kind, "level": level, "login": login, "servers": servers, "own": own, "why": why})
    return res
