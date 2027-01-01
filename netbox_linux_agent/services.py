"""Agent data -> database: only known fields, right types, limited lengths."""
import ipaddress


def _s(value, n=200):
    return str(value if value is not None else "").replace("\x00", "")[:n]


def _i(value):
    try:
        return max(0, min(int(value), 2 ** 62))
    except (TypeError, ValueError, OverflowError):
        return 0


def _dicts(value, limit):
    return [x for x in value if isinstance(x, dict)][:limit] if isinstance(value, list) else []


def _strs(value, limit=100, n=300):
    return [_s(x, n) for x in value[:limit]] if isinstance(value, list) else []


def clean_base(plan, params):
    """The plan of the basic equipment from an agent, together with the wish it belongs to."""
    m = plan["mirror"] if isinstance(plan.get("mirror"), dict) else {}
    return {**{k: _strs(plan.get(k), 200, 200) for k in ("install", "unknown", "removes", "drop", "notes")}, "cron": bool(plan.get("cron")), "cron_line": _s(plan.get("cron_line"), 500), "time": _s(plan.get("time"), 253),
            "conflicts": [{"name": _s(c.get("name")), "with": _strs(c.get("with"), 50, 200)} for c in _dicts(plan.get("conflicts"), 100)], "params": params,
            "sources": _strs(plan.get("sources"), 100, 300),
            "mirror": {"from": _strs(m.get("from"), 20, 300), "to": _s(m.get("to"), 200)} if m.get("to") else {}}


CRON_STATES = ("bad", "same", "done", "new", "replace")


def clean_cron(plan, params):
    """What the agent said about cron, with the wish it was made for."""
    plan = plan if isinstance(plan, dict) else {}
    line = lambda x: {"file": _s(x.get("file"), 300), "line": _s(x.get("line"), 600)}  # noqa: E731
    return {"rows": [{"name": _s(x.get("name"), 60), "state": x["state"], "why": _s(x.get("why"), 300), "line": _s(x.get("line"), 700), "notes": _strs(x.get("notes"), 20, 300), "old": [line(y) for y in _dicts(x.get("old"), 50)]}
                     for x in _dicts(plan.get("rows"), 50) if x.get("state") in CRON_STATES],
            "ours": _strs(plan.get("ours"), 100, 60), "gone": [{"name": _s(x.get("name"), 60), "line": _s(x.get("line"), 700)} for x in _dicts(plan.get("gone"), 50)], "notes": _strs(plan.get("notes"), 20, 300),
            "change": bool(plan.get("change")), "digest": _s(plan.get("digest"), 64), "entries": params.get("entries", [])}


def clean_ip(value):
    try:
        return str(ipaddress.ip_address(_s(value, 60).split("%")[0]))
    except ValueError:
        return None


def _code(value):
    """Login with a code from the phone (logins.py)."""
    if not isinstance(value, dict) or value.get("state") not in ("setup", "open", "ready", "broken"):
        return {}
    return {"code": {"state": value["state"], "since": _i(value.get("since")), "blocked": value.get("blocked") is True, "why": _s(value.get("why")), **({"own": value["own"]} if type(value.get("own")) is bool else {}), "cal": _s(value.get("cal"), 32), **({"menu": True} if value.get("menu") is True else {})}}


def _made(u):
    """Is the account from the system or a package, what the distribution says about it, and the day of its password (ops.py)."""
    base = u.get("base") if isinstance(u.get("base"), dict) else None
    allowed = u.get("console") if isinstance(u.get("console"), dict) else None
    rights = u.get("rights") if isinstance(u.get("rights"), dict) else {}
    return {**({"rights": {**{k: sorted(_strs(rights.get(k), 100, 200)) for k in ("restart", "log")}, **{k: rights.get(k) is True for k in ("update", "reboot")}}} if any(rights.values()) else {}), **({"console": {k: sorted(_strs(allowed.get(k), 100, 200)) for k in ("people", "restart", "log")} if any(allowed.values()) else {}} if allowed is not None else {}), **({"inner": u["inner"]} if u.get("inner") in ("", "on", "broken") else {}), **({"system": u["system"]} if type(u.get("system")) is bool else {}), **({"leftover": True} if u.get("leftover") is True else {}), **({"pw_day": _i(u["pw_day"])} if "pw_day" in u else {}),
            **({"base": {"uid": _i(base.get("uid")), "shell": _s(base.get("shell"))}} if base else {})}


LEVELS = ("root", "admin", "root_group", "limited", "user")


def clean_inventory(data):
    """(fields of Server, [fields of Package])"""
    raw = data.get("system") if isinstance(data.get("system"), dict) else {}
    ways = data.get("root_ways") if isinstance(data.get("root_ways"), dict) else {}  # what root runs and this account can change
    system = {k: _s(raw.get(k)) for k in ("hostname", "os", "os_id", "os_version", "kernel", "arch", "manager", "root_ssh", "root_says", "nobody", "kernel_missing")}
    system.update({k: _i(raw.get(k)) for k in ("cpus", "mem_total", "mem_available", "uptime")})
    system["ips"] = _strs(raw.get("ips"), 50, 100)
    system["disks"] = [{"mount": _s(d.get("mount")), "total": _i(d.get("total")), "pct": min(_i(d.get("pct")), 100)}
                       for d in _dicts(raw.get("disks"), 50)]
    packages = [{"name": _s(p.get("name")), "version": _s(p.get("version")), "arch": _s(p.get("arch"), 30),
                 "summary": _s(p.get("summary")), "manual": bool(p.get("manual")), "new_version": _s(p.get("new")),
                 "security": bool(p.get("security") and p.get("new")), "held": bool(p.get("held")), "held_version": _s(p.get("held_new"))}
                for p in _dicts(data.get("packages"), 50000) if p.get("name")]
    fields = {
        "system": system,
        "software": [{k: _s(x.get(k), 300) for k in ("kind", "name", "version", "path", "owner", "info")}
                     for x in _dicts(data.get("software"), 2000)],
        "users": [{
            **{k: _s(u.get(k)) for k in ("name", "gecos", "home", "shell", "password")},
            "uid": _i(u.get("uid")), "last_login": _i(u.get("last_login")),
            "groups": _strs(u.get("groups")), "sudo": _strs(u.get("sudo")), "ssh_keys": _strs(u.get("ssh_keys")),
            "level": u.get("level") if u.get("level") in LEVELS else "user",
            **({"keys": [{**{x: _s(k.get(x), 100) for x in ("type", "fp", "comment")}, "bits": _i(k.get("bits")), **({"paused": bool(k["paused"])} if "paused" in k else {}), **({"options": True} if k.get("options") is True else {})} for k in _dicts(u.get("keys"), 200)],
                "disabled": bool(u.get("disabled")), "local": bool(u.get("local"))} if "keys" in u else {}),
            "login": bool(u.get("login")), "human": bool(u.get("human")), **_code(u.get("code")), **_made(u), **({"ways": _strs(ways[u["name"]], 10, 300)} if isinstance(u.get("name"), str) and ways.get(u["name"]) else {}),
        } for u in _dicts(data.get("users"), 1000)],
        "services": [{k: _s(x.get(k)) for k in ("name", "state", "info")} for x in _dicts(data.get("services"), 1000)],
        "ports": [{k: _s(x.get(k), 100) for k in ("proto", "addr", "port", "process")} for x in _dicts(data.get("ports"), 1000)],
        "cron_files": [{"file": _s(x.get("file"), 300), "text": _s(x.get("text"), 30000),
                        "lines": [{"n": _i(y.get("n")), "note": bool(y.get("note")), "user": _s(y.get("user"), 100), "name": _s(y.get("name"), 60), "problem": _s(y.get("problem"), 300)} for y in _dicts(x.get("lines"), 1000)]} for x in _dicts(data.get("cron_files"), 60)],
        "crons": [{"kind": "cron", **{k: _s(x.get(k), 500) for k in ("when", "user", "command", "file", "problem")}} for x in _dicts(data.get("crons"), 2000) if x.get("kind") != "timer"],
        "reboot_required": bool(data.get("reboot_required")),
        "repo_error": _s(data.get("repo_error"), 1000),
    }
    return fields, packages


def find_in_netbox(server):
    """The NetBox device or virtual machine of this server: the same name, else the same IP address. Only one clear match counts."""
    from dcim.models import Device, Interface
    from django.db.models import Q
    from ipam.models import IPAddress
    from virtualization.models import VirtualMachine, VMInterface

    host = server.system.get("hostname", "")
    if host:
        short = host.split(".")[0]
        q = Q(name__iexact=host) | Q(name__iexact=short) | Q(name__istartswith=short + ".")
        found = [*Device.objects.filter(q)[:2], *VirtualMachine.objects.filter(q)[:2]]
        if len(found) > 1:
            return None
        if found:
            return found[0]
    q = Q()
    for line in server.system.get("ips", []):
        try:
            q |= Q(address__net_host=str(ipaddress.ip_interface(line.split()[-1]).ip))
        except (ValueError, IndexError):
            pass
    if not q:
        return None
    found = set()
    for ip in IPAddress.objects.filter(q)[:50]:
        port = ip.assigned_object
        if isinstance(port, Interface):
            found.add(port.device)
        elif isinstance(port, VMInterface):
            found.add(port.virtual_machine)
    return found.pop() if len(found) == 1 else None


def link_to_netbox(server):
    """Fills an empty link only, a link chosen by hand is never changed."""
    if server.device_id or server.virtual_machine_id:
        return
    obj = find_in_netbox(server)
    if obj is None:
        return
    field = "device" if obj._meta.model_name == "device" else "virtual_machine"
    if not type(server).objects.filter(**{field: obj}).exists():
        setattr(server, field, obj)
        server.save(update_fields=[field])
