"""Access by the calendar: when a person may log in to one account of one server (owner, 0.9.29). NetBox works out a year of windows with the
working days and public holidays of NetBox_UserPIN and sends them to the agent; the server keeps the time alone."""
import datetime
import hashlib
import json
import zoneinfo

from django.conf import settings as django_settings
from django.utils import timezone, translation

from . import audit
from .i18n import clock, date, t
from .models import AccessTime, Job, Settings, version_of

try:
    from netbox_user_pin import work
except ImportError:  # the pages of accounts are closed without NetBox_UserPIN anyway
    work = None

AGENT = (0, 9, 29)
YEAR = 366  # days sent to the server
AGAIN = 30  # days, then a new year is sent
UTC = datetime.timezone.utc
DAYS = (("Po", "Mon"), ("Ut", "Tue"), ("St", "Wed"), ("Št", "Thu"), ("Pi", "Fri"), ("So", "Sat"), ("Ne", "Sun"))
CAPITALS = {"SK": "Europe/Bratislava", "CZ": "Europe/Prague", "HU": "Europe/Budapest", "AT": "Europe/Vienna", "PL": "Europe/Warsaw", "DE": "Europe/Berlin", "UA": "Europe/Kyiv",
            "HR": "Europe/Zagreb", "SI": "Europe/Ljubljana", "RO": "Europe/Bucharest", "BG": "Europe/Sofia", "RS": "Europe/Belgrade", "GB": "Europe/London", "IE": "Europe/Dublin",
            "FR": "Europe/Paris", "ES": "Europe/Madrid", "IT": "Europe/Rome", "NL": "Europe/Amsterdam", "BE": "Europe/Brussels", "CH": "Europe/Zurich", "SE": "Europe/Stockholm",
            "NO": "Europe/Oslo", "DK": "Europe/Copenhagen", "FI": "Europe/Helsinki", "PT": "Europe/Lisbon", "GR": "Europe/Athens", "LT": "Europe/Vilnius", "LV": "Europe/Riga",
            "EE": "Europe/Tallinn", "US": "America/New_York", "CA": "America/Toronto"}


def holidays_known():
    return bool(work and work.available())


def countries():
    if not work:
        return []
    with translation.override(Settings.load().language):
        return [(k, str(v)) for k, v in work.country_choices()]


def zones():
    return sorted(x for x in zoneinfo.available_timezones() if "/" in x and not x.startswith(("Etc/", "SystemV/")) or x == "UTC")


def default_zone():
    """The time zone of NetBox; it is UTC when nobody has set it, there nobody works by it."""
    zone = django_settings.TIME_ZONE
    return zone if zone not in ("", "UTC", "Etc/UTC") else CAPITALS["SK"] if Settings.load().language == "sk" else "UTC"


def new(account):
    sk = Settings.load().language == "sk"
    return AccessTime(account=account, country="SK" if sk and holidays_known() else "", zone=default_zone())


def of(account):
    """The calendar of the account, or None when it is open always."""
    row = AccessTime.objects.filter(account=account).first()
    return row if row and row.on else None


# ------------------------------------------------------------- how a time is written

def days_text(days, sk):
    days = sorted(int(d) for d in days)
    names = [DAYS[d][0 if sk else 1] for d in days]
    return f"{names[0]}–{names[-1]}" if len(days) > 2 and days == list(range(days[0], days[-1] + 1)) else ", ".join(names)


def rule(row, sk=None):
    """The rule in one line, for people."""
    sk, res = Settings.load().language == "sk" if sk is None else sk, []
    if row.mode == "week":
        res.append(f"{days_text(row.days, sk)} {clock(row.start)} – {clock(row.end)}")
        if row.country:
            res.append("okrem sviatkov" if sk else "except public holidays")
    elif row.mode == "days":
        res.append("iba vybrané dni" if sk else "only the chosen days")
    elif row.special:
        res.append("každý deň okrem vypnutých" if sk else "every day except those switched off")
    zone = zoneinfo.ZoneInfo(row.zone)
    for when, a, b in ((row.since, "od", "from"), (row.until, "do", "until")):
        if when:
            when = when.astimezone(zone)
            res.append(f"{a if sk else b} {date(when)} {clock(when)}")
    return ", ".join(res) or ("každý deň" if sk else "every day")


# ------------------------------------------------------------- the days

def day_state(row, day):
    """(start, end) of one day, or (None, why it is closed); special = chosen for this day by hand."""
    own = row.special.get(day.isoformat())
    if own is not None:
        return tuple(datetime.time.fromisoformat(x) for x in own) if own else (None, "off")
    if row.mode == "all":
        return datetime.time(0), datetime.time(0)
    if row.mode == "days":
        return None, "unchosen"
    if str(day.weekday()) not in row.days:
        return None, "free"
    name = work.holiday_name(row.country, day) if work and row.country else ""
    return (None, "holiday " + name) if name else (row.start, row.end)


def windows(row, days=YEAR, now=None):
    """[(start, end)] from yesterday on, joined when they touch. An end that is not after the start is the next day (a night shift)."""
    now, zone, res = now or timezone.now(), zoneinfo.ZoneInfo(row.zone), []
    first = now.astimezone(zone).date() - datetime.timedelta(days=1)
    for i in range(days + 1):
        day = first + datetime.timedelta(days=i)
        a, b = day_state(row, day)
        if a is None:
            continue
        a, b = (datetime.datetime.combine(day + datetime.timedelta(days=n), x, zone).astimezone(UTC) for n, x in ((0, a), (0 if b > a else 1, b)))
        res.append((max(a, row.since) if row.since else a, min(b, row.until) if row.until else b))
    if row.extra_from and row.extra_to:  # opened by hand for a while, stronger than everything else
        res.append((row.extra_from, row.extra_to))
    out = []
    for a, b in sorted(x for x in res if x[0] < x[1] and x[1] > now - datetime.timedelta(days=1)):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def status(account):
    """What the pages show at an account with a calendar, {} = open always."""
    row = of(account)
    if row is None:
        return {}
    now, zone = timezone.now(), zoneinfo.ZoneInfo(row.zone)
    rows = windows(row, YEAR, now)
    now_open = next((w for w in rows if w[0] <= now < w[1]), None)
    coming = next((w for w in rows if w[0] > now), None)
    local = lambda x: f"{date(x.astimezone(zone))} {clock(x.astimezone(zone))}"  # noqa: E731
    code = next((u.get("code") or {} for u in account.server.users if u["name"] == account.username), {})
    return {"row": row, "rule": rule(row), "open": bool(now_open), "until": local(now_open[1]) if now_open and now_open[1] - now < datetime.timedelta(days=YEAR - 5) else "", "next": local(coming[0]) if coming else "",
            "there": bool(row.sent) and code.get("cal") == row.sent}


def months(row, year, month, count=3):
    """The months for the page: [{"name", "weeks": [[day or None, ...], ...]}]"""
    today, res = timezone.now().astimezone(zoneinfo.ZoneInfo(row.zone)).date(), []
    names = t("január február marec apríl máj jún júl august september október november december",
              "January February March April May June July August September October November December").split()
    for _ in range(count):
        day, cells = datetime.date(year, month, 1), []
        cells += [None] * day.weekday()
        while day.month == month:
            a, b = day_state(row, day)
            start, end = (datetime.datetime.combine(day, datetime.time(0), zoneinfo.ZoneInfo(row.zone)) + datetime.timedelta(days=n) for n in (0, 1))
            outside = bool(row.since and end <= row.since or row.until and start >= row.until)
            why = b if a is None else ""
            cells.append({"iso": day.isoformat(), "n": day.day, "open": a is not None and not outside, "from": "" if a is None or outside else t("celý deň", "all day") if a == b else clock(a), "to": "" if a is None or outside or a == b else clock(b),
                          "holiday": why[8:] if why.startswith("holiday") else "", "special": day.isoformat() in row.special, "past": day < today, "today": day == today})
            day += datetime.timedelta(days=1)
        cells += [None] * (-len(cells) % 7)
        res.append({"name": f"{names[month - 1]} {year}", "weeks": [cells[i:i + 7] for i in range(0, len(cells), 7)]})
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return res


# ------------------------------------------------------------- to the server

def payload(row):
    """The calendar for the agent. None = open always."""
    if not row.on:
        return None
    now, zone, sk = timezone.now(), zoneinfo.ZoneInfo(row.zone), row.account.server.notice_lang == "sk"
    rows, names = windows(row, YEAR, now), {}
    minutes = lambda x: int(x.astimezone(zone).utcoffset().total_seconds() // 60)  # noqa: E731
    first = now.astimezone(zone).date()
    for i in range(YEAR):
        day = first + datetime.timedelta(days=i)
        a, why = day_state(row, day)
        if a is None:
            names[day.isoformat()] = {"off": "tento den je vypnuty" if sk else "this day is switched off", "free": "", "unchosen": "tento den nie je vybrany" if sk else "this day is not chosen"}.get(why) if why in ("off", "free", "unchosen") else ("sviatok: " if sk else "public holiday: ") + why[8:].split(" (")[0]
    res = {"windows": [[int(a.timestamp()), int(b.timestamp()), minutes(a)] for a, b in rows], "rule": rule(row, sk), "names": names, "format": Settings.load().time_format,
           "contact": Settings.load().admin_contact, "since": int(row.since.timestamp()) if row.since else 0, "until": int(row.until.timestamp()) if row.until else 0, "offset": minutes(now)}
    return {"id": hashlib.sha256(json.dumps(res, sort_keys=True).encode()).hexdigest()[:16], **res}


def params(row, mail=""):
    """For the job login_time; the calendar that was sent is remembered, so the page knows when the server has it."""
    data = payload(row)
    AccessTime.objects.filter(pk=row.pk).update(sent=data["id"] if data else "", sent_at=timezone.now())
    row.sent = data["id"] if data else ""
    return {"user": row.account.username, "time": data, "note": rule(row) if data else t("bez kalendára", "no calendar"), **({"mail": mail} if mail else {})}


def why_not(server):
    if version_of(server.agent_version) < AGENT:
        return t("Treba aktualizovať agenta.", "Update the agent.")
    if not server.testing:
        return t("Zatiaľ to ide iba na testovacích serveroch.", "For now it works only on test servers.")
    if not (server.enabled and server.accounts_on and server.allow_accounts):
        return t("Správa účtov nie je na serveri zapnutá.", "Managing of accounts is not switched on for the server.")
    return ""


def renew():
    """Every hour: a server gets the next year in time, and the calendar again when it has another one (restored from a backup)."""
    now = timezone.now()
    for row in AccessTime.objects.select_related("account__server"):
        server = row.account.server
        code = next((u.get("code") or {} for u in server.users if u["name"] == row.account.username), {})
        old = row.on and (row.sent_at is None or now - row.sent_at > datetime.timedelta(days=AGAIN))
        if not code or row.account.username in server.frozen or why_not(server) or not server.online or not old and code.get("cal", "") == row.sent:
            continue
        mine = server.jobs.filter(action="login_time", params__user=row.account.username)
        if mine.filter(status__in=Job.ACTIVE).exists() or mine.filter(created__gt=now - datetime.timedelta(days=1), status="failed").exists():
            continue
        if not old and server.last_inventory and row.sent_at and server.last_inventory < row.sent_at + datetime.timedelta(minutes=10):
            continue  # it has not told about itself since then
        job = Job.objects.create(server=server, action="login_time", packages=[], params=params(row))
        audit.log("job_login_time", server, detail=f"#{job.pk} {job.detail}")


def tidy(row):
    """Chosen days that are over are forgotten."""
    today = (timezone.now().astimezone(zoneinfo.ZoneInfo(row.zone)).date() - datetime.timedelta(days=1)).isoformat()
    row.special = {k: v for k, v in sorted(row.special.items()) if k >= today}
