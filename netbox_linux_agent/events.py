"""Events from the servers (who logged in, sudo, services, changed files) -> audit log. Everything from an agent is untrusted."""
from datetime import datetime, timedelta, timezone as tz

from django.db.models import F
from django.utils import timezone

from . import logins
from .i18n import t
from .models import AccountOwner, AuditEvent, CompanyAccount, KeyOwner, Person
from .services import _dicts, _i, _s, clean_ip

KINDS = ("login", "logout", "login_failed", "switch", "switch_failed", "sudo", "sudo_failed", "service_start", "service_stop", "service_restart",
         "service_failed", "file", "file_new", "file_gone", "console", "console_end", "menu_restart", "menu_restart_failed", "menu_log", "menu_start", "menu_start_failed", "menu_stop", "menu_stop_failed", "menu_update", "menu_update_failed", "menu_reboot")
NOBODY = ("nemá tu účet", "has no account here")
MAX_BAD = 200  # rows of refused logins of one server in a day, then all addresses together


def watch(server):
    """What the agent has to look at; an agent collects nothing without it."""
    rows = list(server.company_accounts.all())
    return {"accounts": [a.username for a in rows], "dirs": {d: a.username for a in rows for d in a.dirs}}


def _time(value):
    now = timezone.now()
    try:
        at = datetime.fromtimestamp(_i(value), tz.utc)
    except (ValueError, OverflowError, OSError):
        return now
    return at if now - timedelta(days=366) < at < now else now


def save_events(server, data):
    """People: every login and command. Services, unknown accounts and refused logins repeat all day: one row with a count for an hour."""
    owners = {o.username: o for o in AccountOwner.objects.filter(server=server).select_related("person")}
    events = [e for e in _dicts(data.get("events"), 2000) if e.get("kind") in KINDS]
    keys = {o.fp: o for o in KeyOwner.objects.filter(fp__in={_s(e.get("fp"), 100) for e in events if e.get("fp")}).select_related("person")}
    saved = 0
    for e in events:
        kind, account, target, at, n = e["kind"], _s(e.get("user")), _s(e.get("target")), _time(e.get("t")), max(1, min(_i(e.get("n")), 1000000))
        ip, detail = clean_ip(e.get("ip")), _s(e.get("text"), 1000)
        fp = _s(e.get("fp"), 100)
        if kind == "login":
            # the key says it exactly; without a key (password) the owner of the account
            owner = keys.get(fp) if fp else owners.get(account)
            detail = f"{'SSH' if detail == 'publickey' else t('SSH, kľúč a kód z mobilu', 'SSH, key and code from the phone') if detail == 'keyboard-interactive/pam' and logins.state(server, account) else detail} {fp}".strip()
        else:
            owner = owners.get(account) if kind != "login_failed" else None
        known = owner is not None and not owner.service
        person, nobody = owner.person if known else None, kind == "login_failed" and e.get("nobody") is True and account
        if nobody:  # a name that is not on this server (owner, 0.9.37): each has its own row, and whose name it is. The name was only typed, it proves nothing
            detail, person = t(*NOBODY), Person.objects.filter(login__iexact=account).order_by("ended", "pk").first()
        rows = AuditEvent.objects.filter(server=server, code="ev_" + kind)
        if kind == "login_failed":
            day = rows.filter(created__gt=at - timedelta(days=1), created__lte=at + timedelta(days=1))
            same = day.filter(ip=ip, created__gt=at - timedelta(hours=1), **({"account": account, "detail": detail} if nobody else {}))
            same = same if nobody else same.exclude(detail__in=NOBODY)
            if not same.exists() and day.count() >= MAX_BAD * (2 if person else 1):
                ip, detail, account, same = None, "…", "", day.filter(ip=None)
        elif not kind.startswith(("service_", "file")) and not known:
            same = rows.filter(account=account, target=target, ip=ip, detail=detail, created__gt=at - timedelta(hours=1), created__lte=at + timedelta(minutes=1))
        else:
            same = rows.none()
        if rows.filter(created=at, account=account, target=target, ip=ip, detail=detail, count=n).exists():
            continue  # the agent sends a batch again when our answer was lost
        if (row := same.order_by("-pk").first()) is not None:
            AuditEvent.objects.filter(pk=row.pk).update(count=F("count") + n)
            continue
        AuditEvent.objects.create(
            code="ev_" + kind, server=server, server_name=server.name, created=at, account=account, target=target, ip=ip, detail=detail, count=n,
            person=person, person_login=person.login if person else "", ok=False if kind.endswith("_failed") else None)
        saved += 1
    return saved


def save_programs(server, data):
    programs = data.get("programs")
    if not isinstance(programs, dict):
        return
    for a in CompanyAccount.objects.filter(server=server, username__in=[str(x) for x in list(programs)[:200]]):
        a.programs = [{"kind": _s(p.get("kind"), 10), "name": _s(p.get("name")), "state": _s(p.get("state"), 100),
                       "since": _i(p.get("since"))} for p in _dicts(programs[a.username], 200)]
        a.programs_at = timezone.now()
        a.save(update_fields=["programs", "programs_at"])
