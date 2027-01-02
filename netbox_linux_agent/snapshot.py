"""A wrong agent ran on a server (guard.py): the last good state is kept, and when the right agent is back, the server is compared with it (owner,
0.9.78). Accounts, packages, services and ports are in the data of the server; files that root runs, settings of logins, passwords, setuid files
and the check of packages come only as fingerprints. Nothing is changed by itself. Cron and timers have their own guard (plans.py)."""
import hashlib
import json
import re
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import audit
from .i18n import t
from .models import Package, Server, ServerSnapshot
from .services import _s

MOST = 1000  # differences that are kept
KINDS = ("users", "keys", "run", "login", "core", "setuid", "verify", "units", "services", "ports", "software", "packages")
# what starts and ends by itself all the time; a changed unit of it is found by its file
COMES = re.compile(r"^(user@|user-runtime-dir@|session-|run-|packagekit|fwupd|apt-daily|man-db|logrotate|systemd-(hostnamed|timedated|localed|tmpfiles-clean)|dpkg-db-backup|motd-news|fstrim|dnf-makecache|e2scrub|netbox-linux-agent)")


def want(server):
    """For the answer at a contact."""
    row = ServerSnapshot.objects.filter(server=server).only("digest", "ask", "waits").first()
    return {"digest": row.digest if row else "", "ask": row.ask if row and set(row.waits) & {"files", "deep"} else ""}


def packages(server):
    return {f"{n} {a}".strip(): v for n, a, v in Package.objects.filter(server=server).exclude(version="").values_list("name", "arch", "version")}


def begin(server):
    """Before anything of a wrong agent could be saved. What is not accepted yet stays the good state."""
    if not server.last_inventory:
        return
    with transaction.atomic():
        row = ServerSnapshot.objects.select_for_update().get_or_create(server=server)[0]
        if not row.since:
            row.old = {"users": server.users, "software": server.software, "services": server.services, "ports": server.ports, "packages": packages(server), "prints": row.prints}
            row.since, row.rows, row.failed = timezone.now(), {}, False
        row.save()
    again(server)


def again(server):
    """Compare everything (once more)."""
    row = ServerSnapshot.objects.filter(server=server, since__isnull=False).first()
    if row:
        prints = row.old["prints"]
        row.ask, row.waits = secrets.token_hex(8), ["data"] + (["files"] if prints else []) + (["deep"] if prints.get("setuid") is not None or prints.get("verify") is not None else [])
        row.since = timezone.now()
        row.save(update_fields=["ask", "waits", "since"])


def waiting(server):
    """The list from the server is needed now."""
    return any("data" in x for x in ServerSnapshot.objects.filter(server=server, since__isnull=False).values_list("waits", flat=True))


def _map(value, most, n=200):
    return {_s(k, 300): _s(v, n) for k, v in list(value.items())[:most]} if isinstance(value, dict) else {}


def save(server, data):
    """The fingerprints from the agent."""
    files = {_s(k, 300): [_s(v[0], 64), v[1], _s(v[2], 100)] for k, v in list(data["files"].items())[:5000] if isinstance(v, list) and len(v) == 3 and v[1] in ("run", "login", "core")} if isinstance(data.get("files"), dict) else {}
    with transaction.atomic():
        row = ServerSnapshot.objects.select_for_update().get_or_create(server=server)[0]
        deep = {k: _map(data[k], 2000) if isinstance(data.get(k), dict) else row.prints.get(k) for k in ("setuid", "verify")}  # None = not looked through yet
        row.prints = {"files": files, "pw": _map(data.get("pw"), 2000), "units": _map(data.get("units"), 2000), **deep}
        row.digest = _s(data.get("digest"), 32)
        if row.since:
            if row.ask and data.get("asked") == row.ask or "files" not in row.waits:
                _step(server, row, "files", _files(row.old, row.prints, packages(server)))
            if row.ask and data.get("deep") == row.ask or "deep" not in row.waits:
                row.failed = row.failed or "deep" in row.waits and (data.get("setuid") is None or data.get("verify") is None)
                _step(server, row, "deep", _deep(row.old["prints"], row.prints))
        row.save()
        _end(server, row)


def inventory(server):
    """A new list from the server is saved."""
    with transaction.atomic():
        row = ServerSnapshot.objects.select_for_update().filter(server=server, since__isnull=False).first()
        if row:
            _step(server, row, "data", _data(row.old, server))
            row.save()
            _end(server, row)


def _step(server, row, part, found):
    """The first comparison finds what is different, the next ones only what of it is right again: later changes are no business of this."""
    if part in row.waits:
        row.waits.remove(part)
        fresh = {k: x for k, x in found.items() if k not in row.rows}
        row.rows = dict(list({**{k: x for k, x in row.rows.items() if x["part"] != part or k in found}, **found}.items())[:MOST])
        for x in list(fresh.values())[:50]:
            audit.log("seen_changed", server, detail=short(x), ok=False)
    else:
        row.rows = {k: found.get(k, x) for k, x in row.rows.items() if x["part"] != part or k in found}


def _end(server, row):
    if not row.since:
        return
    bad = len(row.rows)
    if not bad and not row.waits and not row.failed:  # everything is as before
        ServerSnapshot.objects.filter(pk=row.pk).update(since=None, ask="", old={}, rows={})
        audit.log("compared", server, ok=True)
        Server.objects.filter(pk=server.pk).update(agent_alarm={**Server.objects.get(pk=server.pk).agent_alarm, "same": True})
    Server.objects.filter(pk=server.pk).update(changes_bad=bad)


def _row(part, kind, name, what, plus=(), minus=(), package=""):
    """plus and minus: [[word of LABELS, value]]"""
    return {f"{kind} {name}": {"part": part, "kind": kind, "name": name, "what": what, "plus": [list(x) for x in plus][:30], "minus": [list(x) for x in minus][:30], "package": package}}


def _sets(part, kind, old, new, text=lambda x: ""):
    """Two dictionaries {name: value}."""
    res = {}
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a != b:
            res.update(_row(part, kind, name, "new" if a is None else "gone" if b is None else "changed", [["", text(b)]] if b is not None and text(b) else (), [["", text(a)]] if a is not None and text(a) else ()))
    return res


def _data(old, server):
    a, b, res = {u["name"]: u for u in old["users"]}, {u["name"]: u for u in server.users}, {}
    for name in sorted(set(a) | set(b)):
        x, y = a.get(name), b.get(name)
        said = [[*(("", v) for v in (f"uid {u['uid']}", u["shell"])), *(("group", v) for v in u["groups"]), *(("sudo", v) for v in u["sudo"]), ("password", u["password"])] if u else [] for u in (x, y)]
        if x and y:
            said = [[*said[i], *([("off", "")] if u.get("disabled") else [])] for i, u in enumerate((x, y))]
        plus, minus = [v for v in said[1] if v not in said[0]], [v for v in said[0] if v not in said[1]]
        if plus or minus:
            res.update(_row("data", "users", name, "changed" if x and y else "new" if y else "gone", plus, minus))
        keys = [{k["fp"]: f"{k['type']} {k['comment']}".strip() + (" #" if k.get("paused") else "") for k in (u or {}).get("keys", [])} for u in (x, y)]
        for fp in sorted(set(keys[0]) | set(keys[1])):
            one, two = keys[0].get(fp), keys[1].get(fp)
            if one != two:
                res.update(_row("data", "keys", f"{name}: {(two or one).rstrip(' #')} {fp}", "new" if one is None else "gone" if two is None else "paused" if two.endswith(" #") else "resumed"))
    same = lambda x: x  # noqa: E731
    res.update(_sets("data", "packages", old["packages"], packages(server), same))
    res.update(_sets("data", "software", *({x["path"] or f"{x['kind']} {x['name']}": x["version"] for x in rows} for rows in (old["software"], server.software)), same))
    res.update(_sets("data", "services", *({x["name"]: "" for x in rows if x["state"] == "running" and not COMES.match(x["name"])} for rows in (old["services"], server.services))))
    had = {x["process"] for x in old["ports"]}
    moves = lambda x: x["proto"] == "udp" and x["port"].isdigit() and int(x["port"]) >= 32768 and x["process"] in had  # noqa: E731 - a random port of a program that was there
    res.update(_sets("data", "ports", *({f"{x['proto']} {x['addr']}:{x['port']} {x['process']}".strip(): "" for x in rows if not moves(x)} for rows in (old["ports"], server.ports))))
    return res


def _files(old, now, installed):
    was, res, had = old["prints"], {}, {u["name"] for u in old["users"]}
    new_version = {k.split(" ")[0] for k in set(old["packages"]) | set(installed) if old["packages"].get(k) != installed.get(k)}
    for path in sorted(set(was["files"]) | set(now["files"])):
        a, b = was["files"].get(path), now["files"].get(path)
        package = (b or a)[2]
        if (a or [""])[0] == (b or [""])[0] or package and package in new_version and (b or a)[1] != "login":  # the package itself is in the list
            continue
        res.update(_row("files", (b or a)[1], path, "new" if not a else "gone" if not b else "changed", package=package))
    for name in sorted(set(was["pw"]) | set(now["pw"])):
        if was["pw"].get(name) != now["pw"].get(name) and name in had:  # of a new account it is said already
            res.update(_row("files", "users", f"{name}: ", "pw"))
    res.update(_sets("files", "units", *({k: "" for k in x["units"] if not COMES.match(k)} for x in (was, now))))
    return res


def _deep(was, now):
    res = {}
    for kind in ("setuid", "verify"):
        if was.get(kind) is not None and now.get(kind) is not None:
            res.update(_sets("deep", kind, was[kind], now[kind], (lambda x: x) if kind == "setuid" else lambda x: ""))
    return {k: {**x, "what": "changed"} if x["kind"] == "verify" else x for k, x in res.items() if not (x["kind"] == "verify" and x["what"] == "gone")}  # gone = right again


def title(kind):
    return {"users": t("Účty", "Accounts"), "keys": t("SSH kľúče", "SSH keys"), "run": t("Súbory, ktoré spúšťa root", "Files that root runs"), "login": t("Nastavenia prihlásenia a štartu", "Settings of logins and of the start"),
            "core": t("Systémové programy", "Programs of the system"), "setuid": t("Programy, ktoré bežia s cudzími právami (setuid)", "Programs that run with the rights of somebody else (setuid)"),
            "verify": t("Súbory balíkov, ktoré nesedia s balíkom", "Files that are other than their package"), "units": t("Čo sa spúšťa pri štarte", "What starts with the server"),
            "services": t("Bežiace služby", "Running services"), "ports": t("Otvorené porty", "Open ports"), "software": t("Softvér mimo balíčkov", "Software outside packages"), "packages": t("Balíčky", "Packages")}[kind]


def note(what):
    return {"new": t("nové", "new"), "gone": t("už nie je", "is gone"), "changed": t("zmenené", "changed"), "pw": t("zmenené heslo", "the password changed"), "paused": t("pozastavený", "paused"), "resumed": t("znova povolený", "allowed again")}[what]


def _note(x):
    return note(x["what"]) + (t(f", súbor balíka {x['package']}", f", a file of the package {x['package']}") if x["package"] else "")


def _words(rows):
    names = {"group": t("skupina ", "group "), "sudo": "sudo ", "password": t("heslo: ", "password: "), "off": t("účet je vypnutý", "the account is switched off")}
    states = {"set": t("nastavené", "set"), "locked": t("žiadne alebo zamknuté", "none or locked"), "none": t("PRÁZDNE", "EMPTY")}
    return [names.get(a, "") + (states.get(b, b) if a == "password" else b) for a, b in rows if a != "password" or b]


def short(x):
    text = " · ".join([*("- " + y for y in _words(x["minus"])), *("+ " + y for y in _words(x["plus"]))])
    return f"{title(x['kind'])}: {x['name'].rstrip(': ')} ({_note(x)})" + (f" · {text}" if text else "")


def mark(row):
    return hashlib.sha256(json.dumps(row.rows, sort_keys=True).encode()).hexdigest()[:32]


def page(server):
    """For the red card of the server: {waits, failed, ready, seen, n, groups}, None = nothing to compare."""
    row = ServerSnapshot.objects.filter(server=server, since__isnull=False).first()
    if not row:
        return None
    groups = []
    for kind in KINDS:
        rows = [{**x, "name": x["name"].rstrip(": "), "note": _note(x), "plus": _words(x["plus"]), "minus": _words(x["minus"])} for x in row.rows.values() if x["kind"] == kind]
        if rows:
            groups.append({"kind": kind, "title": title(kind), "rows": rows})
    return {"waits": bool(row.waits), "failed": row.failed, "ready": not server.agent_wrong and (not row.waits or row.since < timezone.now() - timedelta(hours=1)), "seen": mark(row), "n": len(row.rows), "groups": groups}


def accept(server, seen):
    """It is all right so. seen = what the administrator was looking at. Returns the rows, or why not."""
    with transaction.atomic():
        row = ServerSnapshot.objects.select_for_update().filter(server=server, since__isnull=False).first()
        if not row or mark(row) != seen:
            return t("Medzitým sa to zmenilo znova, pozri si to ešte raz.", "It has changed again meanwhile, look at it once more.")
        rows = list(row.rows.values())
        row.since, row.ask, row.waits, row.old, row.rows, row.failed = None, "", [], {}, {}, False
        row.save()
        Server.objects.filter(pk=server.pk).update(changes_bad=0, agent_alarm={})
    return rows
