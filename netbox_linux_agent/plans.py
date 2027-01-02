"""What is planned on a server (owner, 0.9.77): cron, cron.daily and so on, timers of systemd, jobs of "at". The agent sends it at a change, here is what
was accepted (ok), what is there now and what happened. A change made on the server = a red mark until somebody puts it back or accepts it, both with the
PIN; a change by a job from NetBox is right at once. One mail for a server, hours after the first change, with everything in between."""
import difflib
import hashlib
import json
import secrets
import threading
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import audit, mailer
from .i18n import stamp, t
from .models import Job, Server, ServerPlans, Settings
from .services import _dicts, _i, _s, _strs

KINDS = ("file", "script", "link", "timer", "at")
MOST = 500  # things on one server
LOG = 300  # changes kept for one mail
LINES = 60  # lines of one change that are kept


def digest(hashes):
    """The same is in the agent (plan_digest)."""
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:32]


def hashes(items):
    return {k: x["h"] for k, x in items.items()}


def want(server):
    """For the answer at a contact: what NetBox knows, the agent sends only something else."""
    row = ServerPlans.objects.filter(server=server).only("salt", "now_digest", "ok_digest").first()
    if not row:
        row, _new = ServerPlans.objects.get_or_create(server=server, defaults={"salt": secrets.token_hex(16)})
    return {"salt": row.salt, "now": row.now_digest, "ok": row.ok_digest}


def clean(rows):
    res = {}
    for x in _dicts(rows, MOST):
        name, kind = _s(x.get("name"), 300), x.get("kind")
        if name and kind in KINDS and isinstance(x.get("h"), str) and x["h"]:
            res[name] = {"h": _s(x["h"], 64), "kind": kind, "text": _s(x.get("text"), 30000), "rights": _s(x.get("rights"), 120), "to": _s(x.get("to"), 300), "package": _s(x.get("package"), 100),
                         **({"t": _i(x.get("t")), "user": _s(x.get("user"), 100)} if kind == "at" else {})}
    return res


def ran(item):
    """A job of "at" is gone after it ran, that is no change."""
    return item["kind"] == "at" and item.get("t", 0) <= timezone.now().timestamp() + 60


def differences(old, new):
    """[{name, kind, what, plus, minus, package}], what: new, gone, lines, rights, link, content."""
    rows = []
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a and b and a["h"] == b["h"] or a and not b and ran(a):
            continue
        x, lines = b or a, lambda y: [z for z in y["text"].split("\n") if z.strip()] if y else []
        row = {"name": name, "kind": x["kind"], "what": "new" if not a else "gone" if not b else "lines", "plus": [], "minus": [], "package": (b or {}).get("package", "")}
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, one := lines(a), two := lines(b), False).get_opcodes():
            if tag != "equal":
                row["minus"] += one[i1:i2]
                row["plus"] += two[j1:j2]
        if a and b and not row["plus"] and not row["minus"]:
            if a["to"] != b["to"]:
                row.update(what="link", minus=[a["to"]], plus=[b["to"]])
            elif a["rights"] != b["rights"]:
                row.update(what="rights", minus=[a["rights"]], plus=[b["rights"]])
            else:
                row["what"] = "content"
        if x["kind"] == "at":
            row.update(t=x["t"], user=x["user"])
        for k in ("plus", "minus"):
            row[k] = [z[:500] for z in row[k][:LINES]] + (["…"] if len(row[k]) > LINES else [])
        rows.append(row)
    return rows


def title(row):
    """What it is, for people."""
    name = row["name"]
    if row["kind"] == "timer":
        return t("časovač ", "timer ") + name[6:]
    if row["kind"] == "at":
        from datetime import datetime, timezone as tz

        try:
            when = stamp(datetime.fromtimestamp(row.get("t", 0), tz.utc))
        except (ValueError, OverflowError, OSError):
            when = "?"
        return t(f"jednorazová úloha (at) č. {name[3:]}, {when}, účet {row.get('user', '')}", f"one-time job (at) no. {name[3:]}, {when}, account {row.get('user', '')}")
    return name


def note(row):
    """What happened with it, when the lines do not say it alone."""
    script = row["kind"] == "script"
    return {"new": t("nový skript", "a new script") if script else t("nový odkaz", "a new link") if row["kind"] == "link" else t("nové", "new"),
            "gone": t("skript už nie je alebo sa nespúšťa", "the script is gone or does not start any more") if script else t("už nie je", "is gone"),
            "rights": t("zmenený vlastník alebo práva súboru", "the owner or the rights of the file changed"), "link": t("odkaz vedie inam", "the link leads elsewhere"),
            "content": t("zmenil sa obsah skriptu", "the content of the script changed") if script else t("zmenilo sa niečo, čo NetBox neukazuje (heslo alebo nastavenie jednotky)", "something NetBox does not show changed (a password or a setting of the unit)")}.get(row["what"], "")


def show(rows):
    return [{**x, "title": title(x), "note": note(x)} for x in rows]


def who_text(row):
    if row.get("by"):
        return t(f"{row['by']} (cez NetBox)", f"{row['by']} (from NetBox)")
    if row.get("job"):
        return t("úloha z NetBoxu", "a job from NetBox")
    names = ", ".join(row.get("who", []))
    return t(f"na serveri, prihlásení vtedy: {names or 'nikto'}", f"on the server, logged in at that time: {names or 'nobody'}")


def short(row):
    """One change on one line, for the audit."""
    text = " · ".join([*("- " + x for x in row["minus"][:5]), *("+ " + x for x in row["plus"][:5])])
    return ": ".join(x for x in (title(row), note(row) if row["what"] != "lines" else "", text) if x) + (t(f" · súbor programu {row['package']}", f" · a file of the program {row['package']}") if row["package"] else "")


def save(server, data):
    """The agent says what is planned. Returns {name: fingerprint} of the right state."""
    now, at = clean(data.get("items")), timezone.now()
    want(server)
    with transaction.atomic():
        row = ServerPlans.objects.select_for_update().get(server=server)
        if not row.now_digest:  # the first time: what is there is the beginning
            row.now = row.ok = now
            row.now_digest = row.ok_digest = digest(hashes(now))
            row.save()
            return hashes(now)
        job = server.jobs.filter(pk=_i(data.get("job")), status__in=("sent", "running")).select_related("user").first() if data.get("job") else None
        changes = differences(row.now, now)
        merged = clean(data.get("ok")) if job and job.action != "plans_back" and isinstance(data.get("ok"), list) else row.ok
        ok = {k: x for k, x in merged.items() if not (x["kind"] == "at" and k not in now)}  # it ran or was cancelled, nobody can bring it back
        if changes:
            said = {"at": at.isoformat(), "who": _strs(data.get("who"), 20, 130), "by": job.user.username if job and job.user else "", "job": job.pk if job else 0}
            if not row.since:
                row.since, row.start = at, row.now
            fresh = [{**said, **x} for x in changes]
            row.log = (row.log + fresh)[-LOG:]
            if not job:
                row.waiting = (row.waiting + fresh)[-LOG:]
            for x in fresh[:50]:
                audit.log("seen_plans", server, detail=f"{short(x)} · {who_text(x)}", ok=None if job else False)
        row.now, row.ok = now, ok
        row.now_digest, row.ok_digest = digest(hashes(now)), digest(hashes(ok))
        bad = len(differences(ok, now))
        if not bad:
            row.waiting = []
        row.save()
        Server.objects.filter(pk=server.pk).update(plans_bad=bad)
    return hashes(ok)


def page(server):
    """For the tab Cron: {rows, log, now} or None when everything is as it should be."""
    row = ServerPlans.objects.filter(server=server).first() if server.plans_bad else None
    if not row:
        return None
    rows = show(differences(row.ok, row.now))
    return {"rows": rows, "now": row.now_digest, "log": [{"at": parse_datetime(x["at"]), "title": title(x), "who": who_text(x)} for x in reversed(row.waiting[-30:])]} if rows else None


def accept(server, seen):
    """What is there now is right. seen = the state the administrator was looking at. Returns why not."""
    with transaction.atomic():
        row = ServerPlans.objects.select_for_update().filter(server=server).first()
        if not row or row.now_digest != seen:
            return t("Medzitým sa to zmenilo znova, pozri si to ešte raz.", "It has changed again meanwhile, look at it once more.")
        rows = differences(row.ok, row.now)
        row.ok, row.ok_digest, row.waiting = row.now, row.now_digest, []
        row.save()
        Server.objects.filter(pk=server.pk).update(plans_bad=0)
    return rows


def back_params(server, seen):
    """For the job plans_back, None = it changed meanwhile."""
    row = ServerPlans.objects.filter(server=server).first()
    return {"salt": row.salt, "ok": hashes(row.ok), "now": row.now_digest} if row and row.now_digest == seen else None


def mail_text(server, rows, start, now):
    """The time line: when, what, who, and the result."""
    lines, last = [], None
    for x in rows:
        head = (stamp(parse_datetime(x["at"])), who_text(x))
        if head != last:
            lines += ([" │"] if last else []) + [f"{head[0]}   {head[1]}"]
            last = head
        text = note(x) if x["what"] != "lines" else ""
        lines.append(f" │   {title(x)}" + (f"   ({text})" if text else "") + (t(f"   [súbor programu {x['package']}]", f"   [a file of the program {x['package']}]") if x["package"] else ""))
        lines += [f" │     - {y}" for y in x["minus"]] + [f" │     + {y}" for y in x["plus"]]
    lines += ["", t("VÝSLEDOK oproti stavu pred prvou zmenou", "THE RESULT against the state before the first change")]
    result = differences(start, now)
    for x in result:
        text = note(x) if x["what"] != "lines" else ""
        lines += [f"  {title(x)}" + (f"   ({text})" if text else "")] + [f"    - {y}" for y in x["minus"]] + [f"    + {y}" for y in x["plus"]]
    return lines + ([] if result else [t("  Nič. Je to ako predtým.", "  Nothing. It is as before.")])


def send(server, row):
    from .backups import mail_people

    people = mail_people()
    if not people:
        return True
    a, b = stamp(row.since), stamp(timezone.now())
    subject = t(f"Linux Agent: server {server.name}, zmeny v plánovaných úlohách", f"Linux Agent: server {server.name}, changes of what is planned")
    wait = Server.objects.get(pk=server.pk).plans_bad
    text = "\n".join([t(f"Server {server.name}: zmeny v crone a plánovaných úlohách, {a} – {b}", f"Server {server.name}: changes of cron and planned jobs, {a} – {b}"), "", *mail_text(server, row.log, row.start, row.now), "",
                      t("Pri serveri svieti výkričník: v záložke Cron daj Vrátiť späť alebo Akceptovať zmenu.", "There is a red mark at the server: in the tab Cron choose Put back or Accept the change.") if wait else t("V NetBoxe netreba nič robiť.", "Nothing has to be done in NetBox."), ""])
    for u in people:
        try:
            mailer.send(u.email, subject, text, server=server)
        except mailer.MailError as e:
            audit.log("code_mail_failed", server, detail=str(e), ok=False)
            return False
    return True


def mail_due(server=None):
    """One mail for a server, so many hours after the first change. Whoever comes first takes it, so it never goes twice."""
    limit = timezone.now() - timedelta(hours=Settings.load().plans_hours)
    for row in ServerPlans.objects.filter(since__lte=limit, **({"server": server} if server else {})).select_related("server"):
        if not ServerPlans.objects.filter(pk=row.pk, since=row.since).update(since=None, log=[], start={}):
            continue
        if not send(row.server, row):  # the mail server does not work: in an hour again, with everything
            with transaction.atomic():
                now = ServerPlans.objects.select_for_update().get(pk=row.pk)
                now.log, now.start, now.since = (row.log + now.log)[-LOG:], row.start, timezone.now() - timedelta(hours=Settings.load().plans_hours - 1)
                now.save(update_fields=["log", "start", "since"])


def mail_later(server):
    """At a contact: the agent does not wait for the mail server."""
    if not ServerPlans.objects.filter(server=server, since__lte=timezone.now() - timedelta(hours=Settings.load().plans_hours)).exists():
        return

    def go():
        try:
            mail_due(server)
        finally:
            connection.close()

    threading.Thread(target=go, daemon=True).start()
