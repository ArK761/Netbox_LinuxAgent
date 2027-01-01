"""SSH keys and locking of users on the servers. Only for administrators, only with NetBox_UserPIN (PIN, 2FA)."""
import base64
import hashlib
import re
import struct
from urllib.parse import urlencode

from django.apps import apps
from django.shortcuts import redirect
from django.urls import reverse

from .i18n import t, t_lazy
from .models import Job, KeyOwner, Server, Settings, version_of

AREA = "netbox_linux_agent"
PERM = "netbox_linux_agent.manage_server"
KEY = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp\d+|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) ([A-Za-z0-9+/]+={0,2})(?: +([^\r\n]*))?")


def pin_installed():
    return apps.is_installed("netbox_user_pin")


def pin_on():
    return pin_installed() and Settings.load().pin_integration


def all_of(user):
    """The right to manage is for the whole plugin. Given in NetBox only for some objects it is no right to manage, never one for everything."""
    return any(not c for c in user._object_perm_cache.get(PERM, ())) if hasattr(user, "_object_perm_cache") else True


def can_manage(user):
    """Administrator: the NetBox permission and, with the integration, also the right in NetBox_UserPIN."""
    if not user.has_perm(PERM) or not user.is_superuser and not all_of(user):
        return False
    if not pin_on():
        return True
    from netbox_user_pin import areas

    return areas.can(user, AREA, "manage")


def servers_of(user):
    """The servers this user may see: the constraints of the NetBox permission hold here too. A manager of servers sees all of them."""
    return Server.objects.all() if can_manage(user) else Server.objects.restrict(user, "view")


def confirm_server(request):
    """Which machine is which server: the PIN right at the button ("" = right, otherwise why not). Without the integration NetBox alone decides."""
    return confirm(request, second=False) if pin_on() else ""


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
    return areas.is_exempt(user) or {"view", "change", "manage"} <= areas.rights_of(user, areas.get_area(AREA))


def area_changed():
    from netbox_user_pin import areas

    areas.clear_cache()


def gate(request):
    """None = may go on; otherwise the answer of NetBox_UserPIN. The PIN is entered once and stays valid while NetBox is used, 2FA is asked
    again only after the hours set in NetBox_UserPIN (area_gate). Not step_up_gate: that one asks every 5 minutes, the owner refused it."""
    from netbox_user_pin.mixins import area_gate

    answer = area_gate(request, scope=f"area-{AREA}")
    if answer is not None and request.method == "POST" and answer.status_code == 302:
        # after a form come back to this very page; UserPIN itself could use the Referer header, which it may refuse
        return redirect(f"{answer.url.split('?')[0]}?{urlencode({'next': request.get_full_path(), 'scope': f'area-{AREA}'})}")
    return answer


def confirm(request, second=True):
    """PIN and 2FA together (second=False: only the PIN, for what was already confirmed with both), new ones for this very action. "" = right, otherwise why not. Never only one of them,
    whatever is set in NetBox_UserPIN, and nothing stays open after it."""
    from netbox_user_pin import service

    pin, otp = request.POST.get("pin", ""), request.POST.get("otp", "")
    if second and not service.has_2fa(request.user):
        return t("Bez 2FA sa to nedá. Najprv si ju zapni v UserPIN (Môj PIN).", "This is not possible without 2FA. Switch it on in UserPIN (My PIN) first.")
    if not pin or second and not otp:
        return t("Zadaj PIN aj kód z mobilu.", "Enter the PIN and the code from the phone.") if second else t("Zadaj PIN.", "Enter the PIN.")
    if service.pin_expired(request.user):
        return t("Tvoj PIN vypršal, najprv ho zmeň.", "Your PIN has expired, change it first.")
    result = service.verify_pin(request.user, pin, request=request, scope="linux-agent-critical")
    if result and second:
        result = service.verify_second_factor(request.user, otp, request=request, scope="linux-agent-critical")
    status = service.VerifyStatus
    return {
        status.OK: "",
        status.WRONG: t("Nesprávny PIN.", "Wrong PIN."),
        status.WRONG_2FA: t("Nesprávny kód. Každý kód platí iba raz, počkaj na nový.", "Wrong code. Every code works only once, wait for a new one."),
        status.LOCKED_OUT: t("Priveľa zlých pokusov, PIN je dočasne zablokovaný.", "Too many wrong tries, the PIN is locked for a while."),
    }.get(result.status, t("PIN sa nedá použiť, pozri UserPIN.", "The PIN cannot be used, see UserPIN."))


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


def key_info(key):
    """type, bits and fingerprint of a public key that went through clean_key (the same values the agent sends)"""
    kind, blob = key.split(" ")[:2]
    raw, parts = base64.b64decode(blob), []
    while raw:
        size = struct.unpack(">I", raw[:4])[0]
        parts.append(raw[4:4 + size])
        raw = raw[4 + size:]
    return {"type": kind, "bits": int.from_bytes(parts[2], "big").bit_length() if kind == "ssh-rsa" and len(parts) > 2 else 0,
            "fp": "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(blob)).digest()).decode().rstrip("=")}


def key_strength(key):
    """0 weak, 1 medium, 2 strong"""
    if key["type"] == "ssh-rsa":
        return 0 if key["bits"] < 2048 else 1 if key["bits"] < 3072 else 2
    return 0 if key["type"] == "ssh-dss" else 2


def may_delete(server, u):
    """An account of a human that may be deleted for ever. The agent checks much more (what runs under it, its home, the last administrator)."""
    return bool(server.testing and u["human"] and 1000 <= u["uid"] < 60000 and u.get("local") and u["name"] not in server.frozen
                and version_of(server.agent_version) >= (0, 9, 7) and not server.company_accounts.filter(username=u["name"]).exists())


def may_sweep(server, u):
    """The account left by an uninstalled program (owner, 0.9.76), the agent looks at everything again."""
    return bool(u.get("leftover") and 0 < u["uid"] < 1000 and u["name"] not in server.frozen and server.accounts_on and server.allow_accounts
                and ("user_leftover" not in Job.TEST_ACTIONS or server.testing) and not server.company_accounts.filter(username=u["name"]).exists())


def targets(action, user="", fp="", frozen=False):
    """[(server, user)] where the action makes sense; frozen = also the operational accounts, only for the key of an ended person."""
    rows = []
    for srv in Server.objects.filter(status="approved", enabled=True, accounts_on=True, allow_accounts=True).order_by("name"):
        for u in srv.users:
            if not (u["human"] or u["level"] != "user") or (user and u["name"] != user):
                continue
            if action in ("user_lock", "user_unlock") and (not u["uid"] or not u.get("local") or u.get("disabled") == (action == "user_lock")):
                continue
            if action == "key_add" and srv.testing and not u["uid"]:  # root has only the envelope
                continue
            if u["name"] in srv.frozen and not frozen:
                continue
            keys = [k for k in u.get("keys", []) if k["fp"] == fp]
            if action == "key_add" and keys:  # a known key (?fp=): it is there already
                continue
            if action == "key_pause":
                keys = [k for k in keys if k.get("paused") is False]  # an agent older than 0.7.3 does not send it and cannot do it
            elif action == "key_resume":
                keys = [k for k in keys if k.get("paused")]
            if action.startswith("key_") and action != "key_add" and not keys:
                continue
            rows.append((srv, u))
    return rows


def all_keys():
    """Every key once, with the places where it is and whose it is."""
    keys, owners = {}, {o.fp: o for o in KeyOwner.objects.select_related("person")}
    for srv in Server.objects.filter(status="approved").order_by("name"):
        for u in srv.users:
            for k in u.get("keys", []):
                row = keys.setdefault(k["fp"], {**k, "places": [], "owner": owners.get(k["fp"]), "can_pause": False, "can_resume": False})
                row["comment"] = row["comment"] or k["comment"]
                row["places"].append((srv, u["name"], k.get("paused")))
                row["can_pause"] |= k.get("paused") is False
                row["can_resume"] |= bool(k.get("paused"))
    return sorted(keys.values(), key=lambda k: (key_strength(k), k["comment"].lower(), k["fp"]))  # the weak ones first
