"""A server that went back in time (an old snapshot, a backup) or is installed again under its old record.

The agent keeps one number, at every contact it gets the next one. When it comes with an older one, the server was restored. Nothing on it is
changed by itself except the password of root (NetBox knows only the new one); keys are only offered: a restore is often done in trouble."""
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import audit, rootpw
from .i18n import stamp
from .models import Server


def _keys(users):
    return {u["name"]: [{"fp": k["fp"], "comment": k["comment"]} for k in u.get("keys", []) if not k.get("paused")] for u in users if u.get("keys")}


def remember(server, kind, since=""):
    """What was there before. The first state stays until somebody closes the message."""
    return server.restored or {"kind": kind, "at": timezone.now().isoformat(), "from": since, "keys": _keys(server.users),
                               "root_ssh": server.system.get("root_ssh", "")}


def older(server, sent):
    """The server went back in time: it has a number of ours, and an old one. Without any number it is no restore."""
    n = sent.get("n") if isinstance(sent, dict) else None
    return type(n) is int and 0 < n < server.stamp - 1


def check(server, sent):
    """At a contact. Returns the next stamp for the agent."""
    sent = sent if isinstance(sent, dict) else {}
    n = sent.get("n") if isinstance(sent.get("n"), int) and 0 <= sent["n"] < 1 << 60 else 0
    fields = {"stamp": n + 1}
    if n < server.stamp - 1:  # one less is only an answer that got lost
        try:
            since = parse_datetime(str(sent.get("t", "")))
        except ValueError:
            since = None
        first = not server.restored
        fields.update(restored=remember(server, "old", since.isoformat() if since and timezone.is_aware(since) else ""), last_inventory=None)
        if first:  # two copies of one server running at once would do it all the time
            audit.log("seen_restored", server, detail=audit_date(since))
    Server.objects.filter(pk=server.pk).update(**fields)
    server.__dict__.update(fields)
    if "restored" in fields and first:
        rootpw.reinstalled(server, paper=True)
        rootpw.change_after_restore(server)
    return {"n": n + 1, "t": timezone.now().isoformat()}


def audit_date(since):
    return stamp(since) if since and timezone.is_aware(since) else ""


def differences(server):
    """For the page: {since, kind, back: keys that came back, gone: keys that are missing} or None."""
    if not server.restored:
        return None
    then, now, names = server.restored.get("keys", {}), _keys(server.users), {u["name"] for u in server.users}
    fresh = server.last_inventory and server.last_inventory > parse_datetime(server.restored["at"])

    def less(a, b):
        return [{"user": user, **k} for user, keys in a.items() for k in keys if k["fp"] not in {x["fp"] for x in b.get(user, [])}] if fresh else []

    ssh = server.restored.get("root_ssh") == "prohibit-password" and server.system.get("root_ssh") == "yes"
    return {"root_ssh": fresh and ssh, "sources": [p.source for p in server.sources.select_related("source")], "base": bool(server.base), "kind": server.restored["kind"], "since": parse_datetime(server.restored.get("from") or "") if server.restored.get("from") else None, "fresh": fresh,
            "back": less(now, then) if server.restored["kind"] == "old" else [], "gone": [{**k, "account": k["user"] in names} for k in less(then, now)]}
