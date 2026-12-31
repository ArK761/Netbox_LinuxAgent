"""Backups of deleted accounts (owner, 0.9.7). The file stays on the server; its key is made here for that one file, is stored encrypted with the
key of NetBox_UserPIN and the agent gets it only with the job. rekey() keeps ALL secrets of this plugin under the current key of NetBox_UserPIN,
userpin_rotate_key knows only its own ones."""
import re
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import audit, logins, mailer
from .i18n import t
from .models import AccountBackup, AccountOwner, Caretaker, Job, KeyLine, Person, RootPassword, Server, Settings, version_of

DIR = "/var/backups/netbox-linux-agent"
PATH = re.compile(r"(/[\w.-]+)+/[a-z_][a-z0-9_.-]{0,31}-\d{8}-\d{6}\.tar\.gz\.enc")
ACTIONS = {"list": "backup_list", "open": "backup_open", "restore": "backup_restore", "delete": "backup_delete"}


def _aad(rec):
    return b"netbox_linux_agent:backup:%d" % rec.pk


def new(server, username, request, report=""):
    from netbox_user_pin import crypto

    owner = AccountOwner.objects.filter(server=server, username=username, service=False).first()
    rec = AccountBackup.objects.create(server=server, username=username, person=owner.person if owner else None, made_by=request.user.username, secret="-", report=report)
    rec.secret = crypto.encrypt(secrets.token_hex(32), _aad(rec))
    rec.save(update_fields=["secret"])
    return rec


def good_dir(path):
    """The agent checks it again on the server."""
    path = path.strip().rstrip("/") or DIR
    if not re.fullmatch(r"(/[\w.-]+)+", path) or re.search(r"/\.\.?(/|$)", path) or re.match(r"/(proc|sys|dev|run|tmp|boot|home|etc)(/|$)", path) or len(path) > 200:
        raise ValueError(t("Tento priečinok sa na zálohu nedá použiť. Celá cesta bez medzier, nie /home, /tmp ani /etc.", "This directory cannot be used for a backup. The whole path without spaces, not /home, /tmp or /etc."))
    return path


def params(job):
    """What the agent gets: the key goes in only now, never into the job."""
    from netbox_user_pin import crypto

    rec = AccountBackup.objects.filter(pk=job.params.get("backup"), server=job.server).first()
    try:
        key = crypto.decrypt(rec.secret, _aad(rec)) if rec else ""
    except crypto.DecryptionError:
        key = ""  # the agent refuses
    if job.action == "user_delete":
        return {"user": job.params["user"], "fresh": True} if job.params.get("fresh") else {"user": job.params["user"], "dir": job.params["dir"], "key": key}
    return {"path": rec.path if rec else "", "mac": rec.mac if rec else "", "key": key}


def clean_files(saved):
    """The list of files as the agent sent it; only shown."""
    rows = saved.get("files")
    rows = [[x[0][:300], max(0, x[1]), x[2] is True] for x in (rows if isinstance(rows, list) else [])[:2000]
            if isinstance(x, list) and len(x) == 3 and isinstance(x[0], str) and isinstance(x[1], int)]
    total = saved.get("total")
    return {"files": rows, "total": max(len(rows), total) if isinstance(total, int) else len(rows)}


COMMON = re.compile(r"/home/[^/]+/(\.(bashrc|bash_logout|bash_history|profile|sudo_as_admin_successful|lesshst|viminfo|wget-hsts|ssh/(authorized_keys|known_hosts)(\.old)?)|\.cache/.*)")


def advice(rec):
    """May the backup go? (level, own files): "" = the list is not here, keep = something of the person is in it, free = only what every account has."""
    if not rec.files:
        return "", 0
    rows = rec.files.get("files", [])
    own = sum(1 for path, size, script in rows if not COMMON.fullmatch(path) and (size or script)) + max(0, rec.files.get("total", 0) - len(rows))
    return ("keep" if own else "free"), own


def fresh(server, username):
    """Nobody has finished the first login: there is nothing to back up (owner, 0.9.16). The agent looks into the account itself and refuses when
    something is there; for an hour after that only the way with a backup is offered."""
    code = next((u.get("code") or {} for u in server.users if u["name"] == username), {})
    return (code.get("state") in ("setup", "open") and not code.get("since") and version_of(server.agent_version) >= (0, 9, 16)
            and not Job.objects.filter(server=server, action="user_delete", params__user=username, params__fresh=True, status="failed", created__gte=timezone.now() - timedelta(hours=1)).exists())


def finished(job, base):
    """After the result; the inventory with the accounts has come before it."""
    from . import ownpin, persons

    rec, ok = AccountBackup.objects.filter(pk=job.params.get("backup"), server=job.server).first(), job.status == "ok"
    if rec is None:
        return
    saved = base.get("backup") if isinstance(base, dict) else None
    if job.action == "backup_list" and ok and isinstance(saved, dict):
        rec.files = clean_files(saved)
        rec.save(update_fields=["files"])
    elif job.action == "user_delete":
        if isinstance(saved, dict) and PATH.fullmatch(str(saved.get("path"))) and re.fullmatch(r"[0-9a-f]{64}", str(saved.get("mac"))) and isinstance(saved.get("size"), int):
            rec.path, rec.mac, rec.size = saved["path"], saved["mac"], max(0, min(saved["size"], 1 << 60))
            rec.files = clean_files(saved)
            rec.save()
        if any(u["name"] == job.params["user"] for u in Server.objects.get(pk=job.server_id).users):
            if not rec.path and not ok:  # refused before anything was made; otherwise the key is never thrown away here
                rec.delete()
        else:
            for model in (AccountOwner, Caretaker):
                model.objects.filter(server=job.server, username=job.params["user"]).delete()
            p = rec.person
            if p and p.own_pin and not p.accounts.exists():
                ownpin.forget(p)
                p.save(update_fields=["own_pin", "own_pin_at"])
            if p and not p.own_key and p.pub_key and not p.key_servers:  # the last account is gone: the PIN and the key end with it
                persons.forget_key(p)
                p.save()
                audit.log("key_forgotten", job.server, detail=p.login)
    elif job.action == "backup_open" and ok:
        rec.opened = rec.path[:-len(".tar.gz.enc")]
        rec.save(update_fields=["opened"])
    elif job.action == "backup_restore" and ok:
        rec.restored = timezone.now()
        rec.save(update_fields=["restored"])
        if rec.person and not rec.person.ended:
            AccountOwner.objects.get_or_create(server=rec.server, username=rec.username, defaults={"person": rec.person, "service": False})
    if job.action in ("user_delete", "backup_restore", "backup_delete"):
        tell(job, rec)
    if rec.pk and (job.action == "backup_delete" and ok or job.params.get("fresh")):
        rec.delete()


def mail_people(doer=None):
    """Who gets a mail about a deletion: the one who did it, always (owner, 0.9.16), and the people chosen on the page Mail."""
    from .accounts import can_view

    people = [u for u in Settings.load().mail_admins.filter(is_active=True).exclude(email="").order_by("username") if can_view(u)]
    return ([doer] if doer and doer.email and doer.email.lower() not in {u.email.lower() for u in people} else []) + people


def tell(job, rec):
    """What was done with an account or its backup; a failure of the mail stops nothing and is in the audit."""
    ok, name, server = job.status == "ok", rec.username, job.server.name
    what = {"user_delete": t(f"účet {name} je zmazaný", f"the account {name} is deleted") if ok else t(f"účet {name} sa NEPODARILO zmazať", f"the account {name} could NOT be deleted"),
            "backup_delete": t(f"záloha účtu {name} je zmazaná", f"the backup of the account {name} is deleted") if ok else t(f"zálohu účtu {name} sa NEPODARILO zmazať", f"the backup of the account {name} could NOT be deleted"),
            "backup_restore": t(f"účet {name} je obnovený zo zálohy a zablokovaný", f"the account {name} is restored from the backup and locked") if ok else t(f"účet {name} sa NEPODARILO obnoviť", f"the account {name} could NOT be restored")}.get(job.action)
    if not what:
        return
    lines = [f"{server}: {what}", "", f"{t('Spravil', 'Done by')}: {job.user or '—'}"]
    if rec.person:
        lines.append(f"{t('Účet patril', 'The account belonged to')}: {rec.person.name}")
    if rec.path:
        lines.append(f"{t('Záloha', 'Backup')}: {rec.path}" + (t(" (už neexistuje, účet sa nedá obnoviť)", " (does not exist any more, the account cannot be restored)") if ok and job.action == "backup_delete" else ""))
    elif job.action == "user_delete" and ok and job.params.get("fresh"):
        lines.append(t("Bez zálohy, účet ešte nikto nepoužil.", "No backup, nobody had used the account yet."))
    elif job.action == "user_delete" and not ok:
        lines.append(t("Záloha nevznikla, na serveri sa nič nezmazalo.", "No backup was made, nothing was deleted on the server."))
    if not ok:
        lines += ["", job.output.strip()[-500:]]
    people = mail_people(job.user)
    logins.tell_owner(job, rec.person, {u.email.lower() for u in people})
    for u in people:
        try:
            mailer.send(u.email, f"Linux Agent: {server}, {what}", "\n".join(lines) + "\n", server=job.server)
        except mailer.MailError as e:
            audit.log("code_mail_failed", job.server, detail=f"{name}: {e}", ok=False)
            break


INFO = ("group", "skipped")  # said, but no reason to be careful


def links(output):
    """What the agent found before the deletion: {"stop": reasons why it cannot be deleted, "found": [(title, texts)], "clear": [titles of what was searched and nothing was there],
    "warn": is there something to look at, "size": kB of the backup}."""
    new = "searched\t2" in output.splitlines()  # an agent from 0.9.11: searches more and everything of the account goes into the backup
    kinds = {
        "only_admin": t("Je to posledný správca servera s vlastným účtom. Po zmazaní sa na server dostaneš iba kľúčom ako", "It is the last administrator with an own account. After the deletion the server opens only with the key of"),
        "tool": t("Jeho skripty a programy inde na serveri. Budú v zálohe, na disku ostanú", "Its scripts and programs elsewhere on the server. They are in the backup and stay on the disk"),
        "file": t("Ostatné súbory inde na serveri, kde je vlastník on alebo jeho skupina. Budú v zálohe, na disku ostanú", "Other files elsewhere on the server owned by it or its group. They are in the backup and stay on the disk") if new else
        t("Jeho súbory mimo domovského priečinka. Ostanú na disku a nie sú v zálohe", "Its files outside the home directory. They stay on the disk and are not in the backup"),
        "script": t("Skripty a programy v jeho priečinku. Budú v zálohe", "Scripts and programs in its home. They are in the backup"),
        "ref": t("Skripty a nastavenia servera, ktoré ho spomínajú alebo používajú jeho priečinok. Budú v zálohe, na disku ostanú", "Scripts and settings of the server that mention it or use its directory. They are in the backup and stay on the disk") if new else
        t("Tieto súbory servera ho spomínajú alebo používajú jeho priečinok", "These files of the server mention it or use its directory"),
        "link": t("Odkazy, ktoré vedú do jeho priečinka. Prestanú fungovať", "Links into its home. They stop working"),
        "acl": t("Cudzie súbory, ku ktorým má osobitné práva (ACL)", "Files of others it has special rights to (ACL)"),
        "process": t("Programy, ktoré pod ním bežia. Pri zmazaní sa jeho prihlásenia ukončia, ak niečo ostane bežať, nezmaže sa nič", "Programs running under it. Its sessions are ended; when something goes on, nothing is deleted"),
        "cron": t("Jeho cron úlohy. Prestanú bežať, budú v zálohe", "Its cron jobs. They stop and are in the backup"),
        "foreign": t("Súbory iných používateľov v jeho priečinku. Zmažú sa, budú v zálohe", "Files of other users in its home. They are deleted and are in the backup"),
        "member": t("Členovia jeho skupiny. Prídu o práva cez ňu", "Members of its group. They lose the rights given by it"),
        "group": t("Ďalšie skupiny, v ktorých je", "Other groups it is in"),
        "skipped": t("Neprehľadané: sieťové disky a kontajnery", "Not searched: network disks and containers"),
        "unknown": t("Nepodarilo sa zistiť", "Could not be found out")}
    rows, stop, size = {}, [], 0
    for line in output.splitlines():
        kind, _, text = line.partition("\t")
        if kind == "stop":
            stop.append(t("Je to posledný správca servera a ako root sa naň kľúčom prihlásiť nedá. Najprv vytvor iný účet, ktorý smie prejsť do roota.",
                          "It is the last administrator and root cannot log in with a key. First make another account that may become root.") if "is the last administrator" in text else text)
        elif kind == "size" and text.isdecimal():
            size = int(text)
        elif kind == "more":
            what, _, n = text.partition(" ")
            rows.setdefault(what, []).append(t(f"… a ďalších {n}", f"… and {n} more"))
        elif kind in kinds:
            rows.setdefault(kind, []).append(text)
    searched = [k for k in kinds if k not in ("skipped", "unknown", "only_admin")] if new else ["file", "ref", "process", "cron", "foreign", "member"] if output else []
    return {"stop": stop, "found": [(title, rows[k]) for k, title in kinds.items() if k in rows], "clear": [re.split(r"\. ", kinds[k])[0] for k in searched if k not in rows],
            "warn": any(k not in INFO for k in rows), "size": size}


# ---------------------------------------------------------------- a new key of NetBox_UserPIN

def _secrets():
    """(object, field, aad) of everything encrypted in this plugin"""
    from . import keylines, mailer, persons, rootpw

    for rec in RootPassword.objects.select_for_update():
        yield rec, "secret", rootpw._aad(rec)
        yield rec, "pending", rootpw._aad(rec)
    for rec in KeyLine.objects.select_for_update():
        yield rec, "secret", keylines._aad(rec.fp)
    for rec in Person.objects.select_for_update():
        for field in ("pin_second", "file_ppk", "file_openssh", "own_pin"):
            yield rec, field, persons.AAD
    for rec in Settings.objects.select_for_update():
        yield rec, "mail_password", mailer.AAD
    for rec in AccountBackup.objects.select_for_update():
        yield rec, "secret", _aad(rec)


def rekey():
    """Everything under an older key is encrypted with the current one. Returns (changed, not possible: the old key is not in the configuration)."""
    from netbox_user_pin import crypto

    active, done, lost = crypto.active_key_id(), 0, 0
    with transaction.atomic():
        for rec, field, aad in _secrets():
            old = getattr(rec, field)
            many = old if isinstance(old, list) else [old]
            res = []
            for token in many:
                if token and crypto.token_key_id(token) != active:
                    try:
                        token = crypto.encrypt(crypto.decrypt(token, aad), aad)
                        done += 1
                    except crypto.DecryptionError:
                        lost += 1
                res.append(token)
            if res != many:
                setattr(rec, field, res if isinstance(old, list) else res[0])
                rec.save(update_fields=[field])
    if done:
        audit.log("rekey", detail=f"{done} -> {active}" + (f", {lost} ?" if lost else ""), ok=not lost)
    return done, lost
