"""Agent data -> database: only known fields, right types, limited lengths."""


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


LEVELS = ("root", "admin", "root_group", "limited", "user")


def clean_inventory(data):
    """(fields of Server, [fields of Package])"""
    raw = data.get("system") if isinstance(data.get("system"), dict) else {}
    system = {k: _s(raw.get(k)) for k in ("hostname", "os", "os_id", "os_version", "kernel", "arch", "manager")}
    system.update({k: _i(raw.get(k)) for k in ("cpus", "mem_total", "mem_available", "uptime")})
    system["ips"] = _strs(raw.get("ips"), 50, 100)
    system["disks"] = [{"mount": _s(d.get("mount")), "total": _i(d.get("total")), "pct": min(_i(d.get("pct")), 100)}
                       for d in _dicts(raw.get("disks"), 50)]
    packages = [{"name": _s(p.get("name")), "version": _s(p.get("version")), "arch": _s(p.get("arch"), 30),
                 "summary": _s(p.get("summary")), "manual": bool(p.get("manual")), "new_version": _s(p.get("new")),
                 "security": bool(p.get("security") and p.get("new"))}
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
            "login": bool(u.get("login")), "human": bool(u.get("human")),
        } for u in _dicts(data.get("users"), 1000)],
        "services": [{k: _s(x.get(k)) for k in ("name", "state", "info")} for x in _dicts(data.get("services"), 1000)],
        "ports": [{k: _s(x.get(k), 100) for k in ("proto", "addr", "port", "process")} for x in _dicts(data.get("ports"), 1000)],
        "reboot_required": bool(data.get("reboot_required")),
        "repo_error": _s(data.get("repo_error"), 1000),
    }
    return fields, packages
