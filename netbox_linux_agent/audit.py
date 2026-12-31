"""The audit log of the plugin: actions of people and changes seen on the servers."""
from .models import AuditEvent


def log(code, server=None, request=None, detail="", ok=None, person=None):
    """person = whom it is about; without a server it is then also in the small audit of every server where she has an account."""
    user = request.user if request is not None and request.user.is_authenticated else None
    ip = None
    if request is not None:
        from utilities.request import get_client_ip

        ip = get_client_ip(request)
    AuditEvent.objects.create(
        code=code, server=server if server is not None and server.pk else None, server_name=server.name if server is not None else "",
        user=user, username=user.username if user else "", ip=str(ip) if ip else None, detail=str(detail)[:1000], ok=ok, person=person, person_login=person.login if person else "")


def log_changes(server, old, new):
    """Compare two lists of users of a server: what changed there, no matter who did it."""
    if not old or not new:
        return
    old, new = {u["name"]: u for u in old}, {u["name"]: u for u in new}
    for name in sorted(new.keys() - old.keys()):
        log("seen_user_new", server, detail=f"{name} ({new[name]['uid']}, {new[name]['level']})")
    for name in sorted(old.keys() - new.keys()):
        log("seen_user_gone", server, detail=name)
    for name in sorted(old.keys() & new.keys()):
        a, b = old[name], new[name]
        if a["level"] != b["level"]:
            log("seen_rights", server, detail=f"{name}: {a['level']} -> {b['level']}")
        if "keys" not in a or "disabled" not in a:
            continue  # from an agent older than 0.7.0
        if a["disabled"] != b["disabled"]:
            log("seen_locked" if b["disabled"] else "seen_unlocked", server, detail=name)
        ka, kb = {k["fp"]: k for k in a["keys"]}, {k["fp"]: k for k in b["keys"]}
        for fp in sorted(kb.keys() - ka.keys()):
            log("seen_key_new", server, detail=f"{name}: {kb[fp]['comment']} {fp}")
        for fp in sorted(ka.keys() & kb.keys()):
            if "paused" in ka[fp] and "paused" in kb[fp] and ka[fp]["paused"] != kb[fp]["paused"]:
                log("seen_key_paused" if kb[fp]["paused"] else "seen_key_resumed", server, detail=f"{name}: {kb[fp]['comment']} {fp}")
        for fp in sorted(ka.keys() - kb.keys()):
            log("seen_key_gone", server, detail=f"{name}: {ka[fp]['comment']} {fp}")
