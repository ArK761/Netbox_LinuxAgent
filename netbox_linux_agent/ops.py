"""The tab with the hammer of one server (0.9.51): accounts that keep programs alive are frozen there, and what does not fit on the accounts of the system.
A frozen account cannot be changed from NetBox at all, views.queue() refuses it; PIN and 2FA bring it back. On the server nothing changes, but NetBox
remembers how the account looked and says when somebody changed it there. An account of the system is shown only when something is wrong with it."""
import re
import time
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import audit
from .i18n import t
from .models import AccountOwner, Job, Person, Server, version_of

AGENT = (0, 9, 51)  # sends "system", "base" and "pw_day"
FIX = (0, 9, 53)  # the first agent with sys_fix
PROG = (0, 9, 56)  # the first agent with prog_add and prog_inner
SUDO = (0, 9, 60)  # the first agent with sudo_set
WHO = (0, 9, 57)  # the first agent with prog_who, the menu
UNIT = r"^[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,150}\.service\Z"  # these two are the same in the agent, which has the last word
KEEP_UNITS = (r"^(netbox-linux-agent|ssh|sshd|ssh@.*|sshd@.*|systemd-.*|dbus.*|polkit|network|networking|NetworkManager.*|ifup@.*|getty@.*|serial-getty@.*|"
              r"user@.*|user-runtime-dir@.*|cron|crond|rsyslog|auditd|ufw|firewalld|nftables|iptables|apparmor|emergency|rescue|sssd|nscd|snapd.*|init|"
              r"reboot|poweroff|halt|kexec.*|console-.*|cloud-.*|multipathd|lvm2.*|udisks2|unattended-upgrades|apt-.*|dnf-.*|packagekit)\.service\Z")
FREE = ("backup_list", "backup_open", "backup_delete")  # they touch only the backup of an account that is gone


def state(u):
    """What must stay as it is."""
    return {"uid": u["uid"], "shell": u.get("shell", ""), "home": u.get("home", ""), "level": u["level"], "password": u.get("password", ""), "disabled": bool(u.get("disabled")),
            "groups": sorted(u.get("groups", [])), "sudo": sorted(u.get("sudo", [])), "keys": {k["fp"]: bool(k.get("paused")) for k in u.get("keys", [])},
            **({"pw_day": u["pw_day"]} if "pw_day" in u else {}), **({"console": u["console"]} if "console" in u else {})}


def changes(row, u):
    """What is different on the server since the account was frozen (row = Server.frozen[name]), in words."""
    was, res = row.get("state") or {}, []
    if u is None:
        return [t("účet na serveri už nie je", "the account is gone from the server")]
    now = state(u)
    if row.get("inner") and u.get("inner") != "on":
        res.append(t("dá sa naň prihlásiť zvonka, hoci má byť iba zvnútra", "it can be logged in to from outside, it should be only from inside"))
    words = {"uid": "uid", "shell": "shell", "home": t("domovský priečinok", "home directory"), "groups": t("skupiny", "groups"), "sudo": "sudo"}
    for k, word in words.items():
        if k in was and was[k] != now[k]:
            a, b = ((", ".join(map(str, x)) if isinstance(x, list) else str(x)) or "—" for x in (was[k], now[k]))
            res.append(f"{word}: {a} → {b}")
    if "console" in was and "console" in now and was["console"] != now["console"]:
        res.append(t("zmenilo sa, kto doň smie cez ponuku", "it changed who may enter it from the menu"))
    if "level" in was and was["level"] != now["level"]:
        res.append(t("zmenili sa práva", "the rights changed"))
    if "disabled" in was and was["disabled"] != now["disabled"]:
        res.append(t("účet je zablokovaný", "the account is locked") if now["disabled"] else t("účet je odblokovaný", "the account is unlocked"))
    if was.get("password", now["password"]) != now["password"] or was.get("pw_day", now.get("pw_day")) != now.get("pw_day", was.get("pw_day")):
        res.append(t("zmenilo sa heslo", "the password changed"))
    if "keys" in was:
        names = {k["fp"]: k.get("comment") or k["fp"] for k in u.get("keys", [])}
        res += [t("pribudol kľúč", "a new key") + ": " + names[fp] for fp in now["keys"] if fp not in was["keys"]]
        res += [t("zmizol kľúč", "a key is gone") + ": " + fp for fp in was["keys"] if fp not in now["keys"]]
        for fp, paused in now["keys"].items():
            if fp in was["keys"] and was["keys"][fp] != paused and not (paused and fp in row.get("left", [])):  # left = the person of the key was ended in NetBox
                res.append((t("pozastavený kľúč", "a paused key") if paused else t("obnovený kľúč", "a resumed key")) + ": " + names[fp])
    return res


def is_system(u):
    """Made by the system or by a package. An agent older than 0.9.51 does not say it, there only accounts without a login count."""
    return bool(u["uid"] and (u.get("system") or not u["human"]))


def findings(server, users=None):
    """[{user, codes, texts}] of the accounts of the system where something does not fit, also the ignored ones."""
    users, rows = server.users if users is None else users, []
    root_homes = {u.get("home") for u in users if not u["uid"]}
    for u in users:
        if not is_system(u) or u["name"] in server.frozen:
            continue
        found, base = {}, u.get("base") or {}
        if u.get("password") == "none":
            found["password:none"] = t("má prázdne heslo", "has an empty password")
        elif u.get("password") == "set":
            found["password:set"] = t("má heslo, nemá ho mať", "has a password, it should not")
        if base and u["login"] and base["shell"].endswith(("nologin", "false")):
            found["shell:" + u["shell"]] = t("dá sa ním prihlásiť", "can log in") + f" ({u['shell']})"
        if u.get("home") not in root_homes:  # operator of Red Hat has the home of root
            for k in u.get("keys", []):
                if not k.get("paused"):
                    found["key:" + k["fp"]] = t("má SSH kľúč", "has an SSH key") + ": " + (k.get("comment") or k["fp"])
        if u["level"] in ("admin", "root_group"):
            found["level:" + u["level"]] = t("má práva správcu", "has the rights of an administrator")
        if base and base["uid"] != u["uid"] and not (u["name"] == "_apt" and 100 <= u["uid"] < 1000):  # _apt got a fixed number only in newer systems
            found[f"uid:{u['uid']}"] = t(f"iné číslo účtu: {u['uid']}, v distribúcii je {base['uid']}", f"another number of the account: {u['uid']}, the distribution has {base['uid']}")
        if found:
            rows.append({"user": u, "codes": sorted(found), "texts": [found[x] for x in sorted(found)]})
    return rows


def fixable(codes):
    """The agent can repair everything but the number of the account: its files would belong to nobody."""
    return [x for x in codes if not x.startswith("uid:")]


def why_no_fix(server):
    if not server.testing:
        return t("Opraviť ide zatiaľ iba na testovacích serveroch.", "Repair works only on test servers for now.")
    if version_of(server.agent_version) < FIX:
        return t("Na Opraviť treba aktualizovať agenta.", "Repair needs an update of the agent.")
    if not (server.enabled and server.accounts_on and server.allow_accounts):
        return t("Na Opraviť treba na serveri zapnúť správu účtov.", "Repair needs managing of accounts switched on for the server.")
    return ""


def why_no_prog(server):
    if not server.testing:
        return t("Pridať účet ide zatiaľ iba na testovacích serveroch.", "Adding an account works only on test servers for now.")
    if version_of(server.agent_version) < PROG:
        return t("Na pridanie účtu treba aktualizovať agenta.", "Adding an account needs an update of the agent.")
    if not (server.enabled and server.accounts_on and server.allow_accounts):
        return t("Na pridanie účtu treba na serveri zapnúť správu účtov.", "Adding an account needs managing of accounts switched on for the server.")
    return ""


def why_no_who(server):
    if version_of(server.agent_version) < WHO:
        return t("Na výber ľudí treba aktualizovať agenta.", "Choosing the people needs an update of the agent.")
    return why_no_prog(server)


def may_enter(server):
    """[{login, person, menu}]: ordinary accounts (-lu) of persons with a code on this server."""
    owners = {o.username: o.person for o in AccountOwner.objects.filter(server=server, service=False, person__kind="lu", person__ended=None).select_related("person")}
    return [{"login": u["name"], "person": owners[u["name"]], "menu": u["code"].get("menu", False)} for u in sorted(server.users, key=lambda u: u["name"])
            if u["name"] in owners and u.get("code") and u["level"] == "user" and not u.get("disabled")]


def units(server):
    """The services the server has sent, without those nobody may touch from the menu."""
    return [x["name"] for x in server.services if re.match(UNIT, x["name"]) and not re.match(KEEP_UNITS, x["name"])]


def choices(server, now):
    """For the page: everything that can be chosen, now = what is on."""
    on = {k: now.get(k, []) for k in ("people", "restart", "log")}
    names = sorted({*units(server), *on["restart"], *on["log"]})
    return {"people": [{**p, "on": p["login"] in on["people"]} for p in may_enter(server)],
            "units": [{"name": x, "short": x[:-8], "restart": x in on["restart"], "log": x in on["log"]} for x in names]}


def chosen(server, post, now):
    """({"people", "restart", "log"}, why not) from the form; only what the page offered."""
    known = {*units(server), *now.get("restart", []), *now.get("log", [])}
    who = {"people": sorted(set(post.getlist("people"))), "restart": sorted(set(post.getlist("restart"))), "log": sorted(set(post.getlist("log")))}
    if set(who["people"]) - {p["login"] for p in may_enter(server)} or set(who["restart"] + who["log"]) - known:
        return who, t("Na serveri sa medzitým niečo zmenilo, vyber to znova.", "Something changed on the server meanwhile, choose it again.")
    if not who["people"] and (who["restart"] or who["log"]):
        return who, t("Vyber aj človeka, služby bez neho nemá kto použiť.", "Choose a person too, nobody could use the services.")
    return who, ""


def note(who):
    short = lambda k: ", ".join(re.sub(r"\.service$", "", x) for x in who.get(k, []))  # noqa: E731
    return "; ".join(f"{word}: {short(k)}" for k, word in (("people", t("smie dnu", "may enter")), ("restart", t("reštart", "restart")), ("log", "log")) if who.get(k))


def why_no_rights(server, u):
    """"" or why this account cannot get some rights of root through sudo (owner, 0.9.60)."""
    if version_of(server.agent_version) < SUDO:
        return t("Na práva sudo treba aktualizovať agenta.", "Rights with sudo need an update of the agent.")
    if not AccountOwner.objects.filter(server=server, username=u["name"], service=False, person__ended=None).exclude(person=None).exists() or not u.get("code"):
        return t("Práva sudo môže mať iba človek s kódom z mobilu.", "Only a person with a code from the phone can have rights with sudo.")
    if u["level"] != "user":
        return t("Tento účet už má práva roota.", "This account has rights of root already.")
    return why_no_prog(server)


def rights_chosen(server, post, now):
    """({"restart", "log", "update", "reboot"}, why not) from the form; only what the page offered."""
    known = {*units(server), *now.get("restart", []), *now.get("log", [])}
    want = {"restart": sorted(set(post.getlist("restart"))), "log": sorted(set(post.getlist("log"))), "update": "update" in post, "reboot": "reboot" in post}
    return want, t("Na serveri sa medzitým niečo zmenilo, vyber to znova.", "Something changed on the server meanwhile, choose it again.") if set(want["restart"] + want["log"]) - known else ""


def rights_note(r):
    return "; ".join(x for x in (note({k: r.get(k, []) for k in ("restart", "log")}), t("aktualizácie", "updates") if r.get("update") else "", t("reštart servera", "restart of the server") if r.get("reboot") else "") if x)


def bad_name(server, name):
    """"" or why a new account of a program cannot have this name."""
    if not re.fullmatch(r"[a-z][a-z0-9_.-]{1,31}", name):
        return t("Meno účtu: malé písmená bez diakritiky, číslice, bodka, - alebo _, začína písmenom.", "The name of the account: small letters, digits, a dot, - or _, it starts with a letter.")
    if name in ("root", "sudo", "wheel", "admin", "adm", "docker", "disk", "shadow", "lxd", "incus", "libvirt") or name.startswith(("nla-", "nb-", "netbox-", "systemd-")):
        return t("Toto meno má v Linuxe zvláštny význam, zvoľ iné.", "This name has a special meaning in Linux, choose another one.")  # its own group would have rights
    if re.search(r"-(la|lu)$", name) or Person.objects.filter(login__iexact=name).exists() or AccountOwner.objects.filter(username=name, service=False).exists():
        return t("Toto je meno účtu človeka, zvoľ iné.", "This is a name of an account of a person, choose another one.")
    if name in server.frozen or name in {u["name"] for u in server.users}:
        return t("Účet s týmto menom už na serveri je.", "An account with this name is already on the server.")
    return ""


def prog_done(job):
    """The new account is frozen at once; and what is expected of the login from outside, so a change made by hand on the server is seen.
    The new data came before the result of the job."""
    name = job.params["user"]
    with transaction.atomic():
        now = Server.objects.select_for_update().get(pk=job.server_id)
        u = next((x for x in now.users if x["name"] == name), None)
        if job.action == "prog_add":
            if job.status != "ok" and not job.output.startswith("account "):  # nothing was made; an account of this name may be somebody else's
                return
            inner = job.params["inner"]
            row = {"by": job.user.username if job.user else "", "at": int(time.time()), "state": state(u) if u else {}}
            audit.log("ops_on", now, detail=name)
        else:
            if name not in now.frozen:
                return
            row = now.frozen[name]
            if job.action == "prog_who":  # what it really did, also when it ended in the middle
                if u and "console" in u:
                    Server.objects.filter(pk=now.pk).update(frozen={**now.frozen, name: {**row, "state": {**(row.get("state") or {}), "console": u["console"]}}})
                return
            inner = job.params["on"] if job.status == "ok" else bool(u and u.get("inner"))
        Server.objects.filter(pk=now.pk).update(frozen={**now.frozen, name: {**row, "inner": inner}})


def opening(server, name):
    """Asked for in NetBox: from now on it is no foreign change."""
    now = Server.objects.select_for_update().get(pk=server.pk)
    if name in now.frozen:
        Server.objects.filter(pk=now.pk).update(frozen={**now.frozen, name: {**now.frozen[name], "inner": False}})


def fix_params(server, name, request):
    """What the job may repair: what the administrator saw on the page and what is still there. None = nothing."""
    row = next((r for r in findings(server) if r["user"]["name"] == name), None)
    codes = [x for x in fixable(row["codes"]) if x in request.POST.getlist("code")] if row else []
    return {"user": name, "codes": codes} if codes else None


def found(server):
    """The findings for the page, with what the last repair of each said."""
    res, last = open_findings(server), {}
    for job in Job.objects.filter(server=server, action="sys_fix", created__gte=timezone.now() - timedelta(days=1)).order_by("pk"):
        last[job.params.get("user")] = job
    for r in res:
        job = last.get(r["user"]["name"])
        r.update(fix=bool(fixable(r["codes"])), number=any(x.startswith("uid:") for x in r["codes"]), fixing=bool(job and job.status in Job.ACTIVE), failed=job.output if job and job.status == "failed" else "")
    return res


def open_findings(server):
    """Ignored is only what was seen when it was ignored; anything new on the account shows the whole account again."""
    return [r for r in findings(server) if set(r["codes"]) - set(server.ignored.get(r["user"]["name"], []))]


def checked(server):
    """Every account of the system that was looked at, under the operational accounts (owner, 0.9.55): [{user, state}], state = "", "bad" or "ignored"."""
    wrong, shown = {r["user"]["name"] for r in findings(server)}, {r["user"]["name"] for r in open_findings(server)}
    return [{"user": u, "state": "bad" if u["name"] in shown else "ignored" if u["name"] in wrong else ""} for u in sorted(server.users, key=lambda u: u["name"]) if is_system(u) and u["name"] not in server.frozen]


def rows(server):
    """The frozen accounts of the tab."""
    users = {u["name"]: u for u in server.users}
    res = [{"name": name, **row, "u": users.get(name), "changes": changes(row, users.get(name))} for name, row in sorted(server.frozen.items())]
    for r in res:
        for x in ((r["u"] or {}).get("console") or {}).get("people", []):
            if x in users and not (users[x].get("code") or {}).get("menu"):
                r["changes"].append(t(f"{x} má na serveri normálnu konzolu namiesto ponuky", f"{x} has an ordinary console on the server instead of the menu"))
    return res


def bad(server):
    """The red number at the tab."""
    return sum(1 for r in rows(server) if r["changes"]) + len(open_findings(server))


def why_not(server, name):
    """"" or why this account cannot be frozen."""
    u = next((x for x in server.users if x["name"] == name), None)
    if u is None:
        return t("Taký účet na serveri nie je.", "There is no such account on the server.")
    if not u["uid"]:
        return t("Root nemôže byť prevádzkový účet, má obálku.", "Root cannot be an operational account, it has the envelope.")
    if u.get("code") or AccountOwner.objects.filter(server=server, username=name, service=False).exists():
        return t("Toto je účet človeka, nie programu.", "This is an account of a person, not of a program.")
    if Job.objects.filter(server=server, status__in=Job.ACTIVE, action__in=Job.ACCOUNT_ACTIONS, params__user=name).exists():
        return t("S účtom sa práve niečo robí, skús to o minútu.", "Something is being done with the account, try it in a minute.")
    return ""


def freeze(server, name, request):
    """"" or why not. The caller holds a transaction."""
    now = Server.objects.select_for_update().get(pk=server.pk)
    if name in now.frozen:
        return ""
    if why := why_not(now, name):
        return why
    u = next(x for x in now.users if x["name"] == name)
    Server.objects.filter(pk=now.pk).update(frozen={**now.frozen, name: {"by": request.user.username, "at": int(time.time()), "state": state(u)}})
    audit.log("ops_on", server, request, name)
    return ""


def thaw(server, name, request):
    """The caller has checked PIN and 2FA."""
    now = Server.objects.select_for_update().get(pk=server.pk)
    if name in now.frozen:
        Server.objects.filter(pk=now.pk).update(frozen={k: v for k, v in now.frozen.items() if k != name})
        audit.log("ops_off", server, request, name)


def left(server, name, fp):
    """The person of this key was ended in NetBox and the key is being paused: that is no foreign change."""
    now = Server.objects.select_for_update().get(pk=server.pk)
    if name in now.frozen:
        row = now.frozen[name]
        Server.objects.filter(pk=now.pk).update(frozen={**now.frozen, name: {**row, "left": sorted({*row.get("left", []), fp})}})


def ignore(server, name, request):
    now = Server.objects.select_for_update().get(pk=server.pk)
    row = next((r for r in findings(now) if r["user"]["name"] == name), None)
    # only what the administrator saw on the page, not what came meanwhile
    seen = [x for x in row["codes"] if x in request.POST.getlist("code")] if row else []
    if seen:
        Server.objects.filter(pk=now.pk).update(ignored={**now.ignored, name: seen})
        audit.log("sys_ignored", server, request, f"{name}: {', '.join(seen)}")


def seen(before, users):
    """New data from the agent (before = the server with the old ones, locked). Returns the fields to save."""
    new = {u["name"]: u for u in users}
    old = {u["name"]: u for u in before.users}
    frozen = {}
    for name, row in before.frozen.items():
        u = new.get(name)
        if u is not None:  # what the agent did not send before (or the account was frozen by the update of the plugin) starts to count now
            row = {**row, "state": {**state(u), **(row.get("state") or {})}}
            if console := row["state"].get("console"):  # a deleted account of a person is gone from the menu too
                console = {**console, "people": [x for x in console["people"] if x in new]}
                row["state"]["console"] = console if any(console.values()) else {}
            if "console" in u and before.jobs.filter(action="prog_who", params__user=name, status__in=Job.ACTIVE).exists():
                row["state"]["console"] = u["console"]
            if u.get("inner") == "on" and not before.jobs.filter(action="prog_inner", status__in=Job.ACTIVE).exists():
                row["inner"] = True  # only the agent closes it
            if (now := changes(row, u)) and now != (changes(row, old[name]) if name in old else None):
                audit.log("seen_ops_changed", before, detail=f"{name}: {'; '.join(now)}")
        frozen[name] = row
    was, ignored = {r["user"]["name"]: r["codes"] for r in findings(before)} if before.users else None, {}
    for r in findings(before, users):
        name = r["user"]["name"]
        if keep := [x for x in before.ignored.get(name, []) if x in r["codes"]]:  # what ended and comes back is new again
            ignored[name] = keep
        if was is not None and set(r["codes"]) - set(was.get(name, [])):
            audit.log("seen_system", before, detail=f"{name}: {'; '.join(r['texts'])}")
    return {"frozen": frozen, "ignored": ignored}


def old_agent(server):
    return version_of(server.agent_version) < AGENT
