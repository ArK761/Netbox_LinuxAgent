"""Public keys that are already on a server, so that they can be put on another one. NetBox only carries them: agent -> (https) -> here
encrypted -> (https) -> agent. The key is never shown, never in a job and never in the audit, there is only its fingerprint."""
from . import accounts, backups
from .i18n import t
from .models import KeyLine, KeyOwner, Server


def _crypto():
    try:
        from netbox_user_pin import crypto
    except ImportError:  # without UserPIN nothing can be encrypted, so nothing is kept
        return None
    return crypto


def _aad(fp):
    return f"netbox_linux_agent key {fp}".encode()


def _fps(users):
    return {k["fp"] for u in users for k in u.get("keys", [])}


def remember(before, users, raw):
    """After an inventory. raw = users as the agent sent them, with the keys."""
    crypto, new = _crypto(), {}
    for u in raw if isinstance(raw, list) else []:
        for k in (u.get("keys") if isinstance(u, dict) else None) or []:
            if isinstance(k, dict) and isinstance(k.get("line"), str) and len(k["line"]) < 20000:
                try:
                    line = accounts.clean_key(k["line"])
                    new[accounts.key_info(line)["fp"]] = line  # counted here: an agent cannot give a key a fingerprint of another one
                except ValueError:
                    pass
    if crypto:
        for fp in set(new) - set(KeyLine.objects.filter(fp__in=new).values_list("fp", flat=True)):
            KeyLine.objects.get_or_create(fp=fp, defaults={"secret": crypto.encrypt(new[fp], _aad(fp))})
    if _fps(before) - _fps(users):  # a key that is nowhere any more is forgotten
        KeyLine.objects.exclude(fp__in=set().union(*(_fps(x) for x in Server.objects.values_list("users", flat=True)),
                                                         *({k["fp"] for keys in r.get("keys", {}).values() for k in keys} for r in Server.objects.values_list("restored", flat=True)))).delete()


def line(fp):
    """The key, or "" when NetBox does not have it."""
    crypto, rec = _crypto(), KeyLine.objects.filter(fp=fp).first()
    try:
        return accounts.clean_key(crypto.decrypt(rec.secret, _aad(fp))) if crypto and rec else ""
    except (ValueError, crypto.DecryptionError):
        return ""


def params(job):
    """What the agent gets: the key goes in only now."""
    if job.action == "key_add" and job.params.get("known"):
        return {"user": job.params["user"], "key": line(job.params["fp"])}
    if job.action == "user_delete" or job.action.startswith("backup_"):
        return backups.params(job)
    return job.params


def nobody(owner):
    """A key can appear on a server by itself, so it is not offered anywhere else before a person is behind it."""
    return "" if owner else t("nikomu nepatrí, najprv ho priraď osobe", "belongs to nobody, first assign it to a person")


def offer():
    """Keys to choose from. why = the reason why this one cannot be chosen."""
    have, rows = set(KeyLine.objects.values_list("fp", flat=True)), []
    for k in accounts.all_keys():
        if k["owner"] and (k["owner"].mailed or k["owner"].person.ended) or all(p for _s, _u, p in k["places"]):
            continue
        if k["type"] == "ssh-dss" or k["type"] == "ssh-rsa" and k["bits"] < 2048:
            continue
        k["names"] = list(dict.fromkeys(s.name for s, _u, _p in k["places"]))
        k["why"] = nobody(k["owner"]) or "" if k["fp"] in have else t("má obmedzenia, neprenáša sa", "has restrictions, cannot be carried") if k.get("options") else t(
            f"aktualizuj agenta na {k['names'][0]}", f"update the agent on {k['names'][0]}")
        rows.append(k)
    seen = {k["fp"] for k in rows} | _fps(u for x in Server.objects.values_list("users", flat=True) for u in x)
    for srv in Server.objects.filter(status="approved").exclude(restored={}):  # it was there before the server was restored or installed again
        for k in (k for keys in srv.restored.get("keys", {}).values() for k in keys):
            owner = KeyOwner.objects.filter(fp=k["fp"]).select_related("person").first()
            if k["fp"] in have and k["fp"] not in seen and not (owner and (owner.mailed or owner.person.ended)):
                seen.add(k["fp"])
                rows.append({"type": k["fp"], **k, "owner": owner, "names": [t(f"{srv.name} predtým", f"{srv.name} before")], "why": nobody(owner)})
    return sorted(rows, key=lambda k: (bool(k["why"]), -len(k["names"]), k["comment"].lower()))
