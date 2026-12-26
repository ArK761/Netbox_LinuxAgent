"""SSH keys and locking of users on the servers. Only for administrators, only with NetBox_UserPIN (fresh PIN + 2FA)."""
import base64
import re
import struct
from urllib.parse import urlencode

from django.apps import apps
from django.shortcuts import redirect
from django.urls import reverse

from .i18n import t, t_lazy
from .models import Server, Settings

AREA = "netbox_linux_agent"
PERM = "netbox_linux_agent.manage_server"
KEY = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp\d+|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) ([A-Za-z0-9+/]+={0,2})(?: +([^\r\n]*))?")


def pin_installed():
    return apps.is_installed("netbox_user_pin")


def pin_on():
    return pin_installed() and Settings.load().pin_integration


def can_manage(user):
    """Administrator: the NetBox permission and, with the integration, also the right in NetBox_UserPIN."""
    if not user.has_perm(PERM):
        return False
    if not pin_on():
        return True
    from netbox_user_pin import areas

    return areas.can(user, AREA, "manage")


def can_view(user):
    if not user.has_perm("netbox_linux_agent.view_server"):
        return False
    if not pin_on():
        return True
    from netbox_user_pin import areas

    return areas.can(user, AREA, "view")


def entry_gate(request):
    """With the integration every page needs the PIN. The area itself asks for it only after its owners are named in NetBox_UserPIN."""
    if not pin_on():
        return None
    from netbox_user_pin.mixins import pin_gate

    return pin_gate(request, scope=f"area-{AREA}")


def switched_on():
    return pin_on() and Settings.load().accounts_enabled


def register_area():
    """NetBox_UserPIN protects the whole plugin while the switch in the settings is on."""
    from netbox_user_pin import areas

    areas.register(AREA, "Linux Agent", targets=[AREA], rights={"manage": t_lazy("SSH kľúče, používatelia a audit", "SSH keys, users and audit")},
                   profiles=[("Read", ["view"]), ("Updates", ["view", "add", "change"]), ("Administrator", ["view", "add", "change", "delete", "manage"])],
                   enabled=lambda: Settings.load().pin_integration)


def would_see(user):
    """Would this user still get to the settings when the area is on?"""
    from netbox_user_pin import areas

    areas.sync_plugin_areas()
    return areas.is_exempt(user) or {"view", "change"} <= areas.rights_of(user, areas.get_area(AREA))


def area_changed():
    from netbox_user_pin import areas

    areas.clear_cache()


def gate(request):
    """None = the PIN was entered and freshly confirmed; otherwise the answer of NetBox_UserPIN (its page for the PIN)."""
    from netbox_user_pin.mixins import pin_gate, step_up_gate

    first = pin_gate(request, scope=f"area-{AREA}")
    answer = first or step_up_gate(request)
    unlock, confirm = (reverse(f"plugins:netbox_user_pin:{x}") for x in ("unlock", "step_up"))
    if answer is not None and request.method == "POST" and answer.status_code == 302 and answer.url.startswith((unlock, confirm)):
        # after a form: the PIN and the confirmation one after the other, then back to this very page
        # (UserPIN itself would use the Referer header, which it may refuse)
        after = f"{confirm}?{urlencode({'next': request.get_full_path(), 'level': 'full'})}"
        return redirect(f"{unlock}?{urlencode({'next': after, 'scope': f'area-{AREA}'})}" if first else after)
    return answer


def clean_key(text):
    """One public key in the usual form, or ValueError. The agent checks it again."""
    m = KEY.fullmatch(text.strip())
    if "PRIVATE KEY" in text:
        raise ValueError(t("Toto je súkromný kľúč, ten sem nepatrí. Vlož verejný (súbor .pub).", "This is a private key, it does not belong here. Paste the public one (.pub file)."))
    try:
        raw = base64.b64decode(m.group(2), validate=True)
        size = struct.unpack(">I", raw[:4])[0]
        good = raw[4:4 + size] == m.group(1).encode()
    except (AttributeError, ValueError, struct.error):
        good = False
    if not good:
        raise ValueError(t("Toto nie je platný verejný SSH kľúč.", "This is not a valid public SSH key."))
    return f"{m.group(1)} {m.group(2)} {re.sub(r'[^A-Za-z0-9_@.+-]', '_', (m.group(3) or '').strip())[:100]}".strip()


def targets(action, user="", fp=""):
    """[(server, user)] where the action makes sense."""
    rows = []
    for srv in Server.objects.filter(status="approved", enabled=True, accounts_on=True, allow_accounts=True).order_by("name"):
        for u in srv.users:
            if not (u["human"] or u["level"] != "user") or (user and u["name"] != user):
                continue
            if action in ("user_lock", "user_unlock") and (not u["uid"] or not u.get("local") or u.get("disabled") == (action == "user_lock")):
                continue
            if action == "key_remove" and not any(k["fp"] == fp for k in u.get("keys", [])):
                continue
            rows.append((srv, u))
    return rows


def all_keys():
    """Every key once, with the places where it is."""
    keys = {}
    for srv in Server.objects.filter(status="approved").order_by("name"):
        for u in srv.users:
            for k in u.get("keys", []):
                row = keys.setdefault(k["fp"], {**k, "places": [], "weak": k["type"] == "ssh-dss" or (k["type"] == "ssh-rsa" and k["bits"] < 3072)})
                row["comment"] = row["comment"] or k["comment"]
                row["places"].append((srv, u["name"]))
    return sorted(keys.values(), key=lambda k: (k["comment"].lower(), k["fp"]))
