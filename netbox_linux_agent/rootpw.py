"""Password of root: made here, stored only encrypted, shown only to the people the administrator chose. The server gets only its hash."""
import hashlib
import secrets

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import audit
from .accounts import can_view, switched_on
from .i18n import t
from .models import Job, RootPassword, Server, version_of

LETTERS = "abcdefghijkmnpqrstuvwx"  # typed in a console: no y z (keyboards differ), no l o, no digits
LENGTH = 16  # 71 bits, shown by four
_B64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def sha512_crypt(password, salt):
    """$6$ of crypt(3): every Linux knows it, Python has no crypt any more. The tests compare it with openssl."""
    pw, st, sha = password.encode(), salt.encode(), hashlib.sha512
    b = sha(pw + st + pw).digest()
    a = sha(pw + st + (b * (len(pw) // 64 + 1))[:len(pw)])
    n = len(pw)
    while n:
        a.update(b if n & 1 else pw)
        n >>= 1
    a = a.digest()
    p = (sha(pw * len(pw)).digest() * (len(pw) // 64 + 1))[:len(pw)]
    s = (sha(st * (16 + a[0])).digest() * (len(st) // 64 + 1))[:len(st)]
    for i in range(5000):
        a = sha((p if i & 1 else a) + (s if i % 3 else b"") + (p if i % 7 else b"") + (a if i & 1 else p)).digest()
    out, (x, y, z) = "", (0, 21, 42)
    for _ in range(21):
        v = a[x] << 16 | a[y] << 8 | a[z]
        out += "".join(_B64[v >> k & 63] for k in (0, 6, 12, 18))
        x, y, z = y + 1, z + 1, x + 1
    return f"$6${salt}${out}{_B64[a[63] & 63]}{_B64[a[63] >> 6]}"


def _aad(rec):
    return b"netbox_linux_agent:root:%d" % rec.server_id


def new(rec, password=""):
    """Make a new password (or set the same one again) and give its hash for the job. The old one stays until the agent says the new one is set."""
    from netbox_user_pin import crypto

    password = password or "".join(secrets.choice(LETTERS) for _ in range(LENGTH))
    rec.pending, rec.seen_pending = [crypto.encrypt(password, _aad(rec)), *rec.pending][:5], False
    return {"user": "root", "hash": sha512_crypt(password, "".join(secrets.choice(_B64[2:]) for _ in range(16)))}


def show(rec):
    """[(password, sure)]; not sure = the server has not confirmed it. Shown = a new envelope is needed."""
    from netbox_user_pin import crypto

    rows = [(crypto.decrypt(x, _aad(rec)), x == rec.secret) for x in filter(None, [rec.secret, *rec.pending])]
    with transaction.atomic():
        rec = RootPassword.objects.select_for_update().get(pk=rec.pk)
        rec.seen, rec.seen_pending = rec.seen or timezone.now(), bool(rec.pending)
        rec.save(update_fields=["seen", "seen_pending"])
    return rows


def chosen(user):
    """Records of the servers whose password this user may see, also when there is none yet."""
    if not (user.is_active and can_view(user)):
        return RootPassword.objects.none()
    return RootPassword.objects.filter(Q(users=user) | Q(groups__in=user.groups.values("pk")), server__status="approved").distinct()


def may_see(user):
    """Passwords this user was chosen for. Nobody has them just because of being an administrator."""
    return chosen(user).exclude(secret="", pending=[])


def finished(job, taken=True):
    """The job ended. A failed one keeps both passwords: better one more than none. The hash is not needed any more."""
    Job.objects.filter(pk=job.pk).update(params={"user": "root"})
    with transaction.atomic():
        rec = RootPassword.objects.select_for_update().filter(server_id=job.server_id).first()
        if not rec or not rec.pending:
            return
        if job.status == "ok":
            if not job.params.get("same"):
                rec.stored = None  # the paper in the safe has another one
            rec.secret, rec.pending, rec.changed, rec.seen = rec.pending[0], [], timezone.now(), timezone.now() if rec.seen_pending else None
        elif not taken:  # the server never got it
            rec.pending = rec.pending[1:]
        if job.status != "ok" and job.params.get("same"):
            rec.stored = None  # after the restore the old password stayed there
        rec.save()


def reinstalled(server, paper=False):
    """The new system may have another password."""
    rec = RootPassword.objects.filter(server=server).first()
    if rec and rec.secret:
        rec.secret, rec.pending = "", [*rec.pending, rec.secret][-5:]
        rec.stored = rec.stored if paper else None
        rec.save()


def ready(server, version=(0, 8, 12)):
    """"" or why the password (or logging in, RootSshView) cannot be changed there."""
    if version_of(server.agent_version) < version:
        return t("Treba aktualizovať agenta.", "Update the agent.")
    if not server.testing:
        return t("Zatiaľ to ide iba na testovacích serveroch.", "For now it works only on test servers.")
    if not (server.enabled and server.accounts_on and server.allow_accounts):
        return t("Správa účtov nie je na serveri zapnutá.", "Managing of accounts is not switched on for the server.")
    return ""


def change_after_restore(server):
    """The old copy has an old password, NetBox knows only the new one."""
    rec = RootPassword.objects.filter(server=server).exclude(secret="", pending=[]).first()
    if rec is None:
        return
    why = t("server bol obnovený zo starej zálohy", "the server was restored from an old copy")
    if not (switched_on() and _change(server, why)):  # the same one again, so the paper stays valid
        RootPassword.objects.filter(pk=rec.pk).update(stored=None)


def _change(server, why):
    """Set the password NetBox knows once more. A new one is made only by a person (envelope.py)."""
    from netbox_user_pin import crypto

    with transaction.atomic():
        now = Server.objects.select_for_update().get(pk=server.pk)  # queue() waits for the same lock
        if ready(now) or now.active_job:
            return None
        rec = RootPassword.objects.select_for_update().get(server=server)
        try:
            params = new(rec, crypto.decrypt(rec.pending[-1], _aad(rec))) | {"same": True}
        except crypto.DecryptionError:
            return None
        rec.save()
        job = Job.objects.create(server=now, action="root_password", params=params)
        audit.log("job_root_password", now, detail=f"#{job.pk} " + why)
        return job
