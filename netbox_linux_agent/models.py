import base64
import datetime
import hashlib
import re
import secrets
from datetime import timedelta

from django.conf import settings as django_settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.dateparse import parse_datetime
from django.utils.functional import cached_property
from utilities.querysets import RestrictedQuerySet

from .i18n import t
from .version import __version__, bundled_agent


def version_of(text):
    return tuple(int(x) if x.isdigit() else 0 for x in text.split(".")[:3])


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def version_key(version):
    return tuple(int(x) for x in version.split(".")) if version.replace(".", "").isdigit() and ".." not in "." + version + "." else ()


def notice_text(lang):
    """The first line is the title, the agent draws the frame. Without diacritics: a console may not have the letters."""
    return {"sk": "SERVER POD OCHRANOU\nServer   {server}\nStrazi   Linux Agent\nSprava   NetBox\n\nVstup iba pre opravnene osoby.",
            "en": "PROTECTED SERVER\nServer     {server}\nGuard      Linux Agent\nManaged    NetBox\n\nAuthorized persons only."}[lang]


PIN_MANY = (3, 12, 6)  # least, most, default; the agent keeps 12


class Settings(models.Model):
    """One row (pk 1)."""

    language = models.CharField(max_length=2, default="sk", choices=(("sk", "Slovenčina"), ("en", "English")))
    time_format = models.CharField(max_length=2, default="eu", choices=(("eu", "EU"), ("us", "USA")))  # 31.12.2026 14:30 or 12/31/2026 2:30 PM
    interval = models.PositiveIntegerField(default=60, validators=[MinValueValidator(10), MaxValueValidator(3600)])  # seconds
    inventory_minutes = models.PositiveIntegerField(default=60, validators=[MinValueValidator(5), MaxValueValidator(1440)])

    agent_version = models.CharField(max_length=20, blank=True, default="", editable=False)  # a newer agent fetched from GitHub
    pin_integration = models.BooleanField(default=False)  # the plugin is a protected area of NetBox_UserPIN
    accounts_enabled = models.BooleanField(default=False)  # SSH keys and locking of users, needs NetBox_UserPIN
    agent_source = models.TextField(blank=True, default="", editable=False)
    # basic equipment of a server (BaseEquipmentView)
    base_packages = models.TextField(blank=True, default="mc wget curl htop net-tools tcpdump")
    base_remove = models.TextField(blank=True, default="")
    base_time = models.CharField(max_length=253, blank=True, default="")
    base_minutes = models.PositiveSmallIntegerField(default=5, choices=[(x, str(x)) for x in (5, 10, 15, 30, 60)])
    base_debian = models.CharField(max_length=200, blank=True, default="")  # mirrors
    base_ubuntu = models.CharField(max_length=200, blank=True, default="")
    notice_text = models.TextField(max_length=1000, blank=True, default="")  # for servers with Server.notice; "" = the text of the plugin
    notice_text_en = models.TextField(max_length=1000, blank=True, default="")
    envelope_hours = models.PositiveSmallIntegerField(default=24, choices=[(x, str(x)) for x in (1, 6, 12, 24, 48, 168)])  # how often to remind (envelope.py)
    envelope_stored_mail = models.BooleanField(default=True)  # a mail also when somebody confirms it
    # mail (MailView); without a server the one of NetBox_UserPIN is used
    mail_server = models.CharField(max_length=253, blank=True, default="")
    mail_port = models.PositiveIntegerField(default=587, validators=[MinValueValidator(1), MaxValueValidator(65535)])
    mail_security = models.CharField(max_length=10, default="starttls", choices=(("starttls", "STARTTLS"), ("ssl", "SSL/TLS")))  # never without
    mail_user = models.CharField(max_length=255, blank=True, default="")
    mail_password = models.TextField(blank=True, default="", editable=False)  # encrypted (mailer.py)
    mail_from = models.EmailField(blank=True, default="")
    mail_name = models.CharField(max_length=100, blank=True, default="")
    mail_admins = models.ManyToManyField(django_settings.AUTH_USER_MODEL, blank=True, related_name="+")  # notices about persons; empty = nobody
    # persons (PersonTextsView)
    people_from = models.CharField(max_length=10, blank=True, default="", choices=[(x, x) for x in ("contacts", "users", "both")])  # "" = nothing chosen, nobody can be added
    admin_contact = models.CharField(max_length=200, blank=True, default="")
    mail_owner = models.BooleanField(default=True)  # the human learns that the account was deleted or locked (logins.tell_owner)
    pin_text = models.TextField(blank=True, default="")  # "" = the text of the plugin (persons.py)
    key_text = models.TextField(blank=True, default="")
    pin_history = models.PositiveSmallIntegerField(default=PIN_MANY[2], validators=[MinValueValidator(PIN_MANY[0]), MaxValueValidator(PIN_MANY[1])])  # so many last own PINs must not come again (owner, 0.9.50)
    plans_hours = models.PositiveSmallIntegerField(default=3, validators=[MinValueValidator(1), MaxValueValidator(168)])  # plans.py: so long after the first change the mail goes
    keep_days = models.PositiveIntegerField(default=365, validators=[MinValueValidator(1), MaxValueValidator(3650)])  # personal data of an ended person

    class Meta:
        verbose_name = verbose_name_plural = "settings"

    @classmethod
    def load(cls):
        return cls.objects.defer("agent_source").filter(pk=1).first() or cls(pk=1)

    def notice(self, server):
        """What people read after they log in to this server, "" = nothing."""
        text = self.notice_text_en if server.notice_lang == "en" else self.notice_text
        return (text.strip() or notice_text(server.notice_lang)).replace("\r", "").replace("{server}", server.name) if server.notice else ""

    @property
    def base_params(self):
        remove = list(dict.fromkeys(self.base_remove.split()))
        return {**({"remove": remove} if remove else {}), "packages": list(dict.fromkeys(self.base_packages.split())), "time": self.base_time, "minutes": self.base_minutes,
                "mirrors": {"debian": self.base_debian, "ubuntu": self.base_ubuntu}}

    @property
    def agent_available(self):
        """Version of the agent offered to the servers."""
        return self.agent_version if version_key(self.agent_version) > version_key(__version__) else bundled_agent()  # fetched from GitHub, or ours


class Offers(models.Model):
    """Every package a system can install, with what it does, as an agent said (offers.py). Servers with the same lists share it."""
    digest = models.CharField(max_length=64, unique=True)
    text = models.TextField()  # "name<tab>summary" on a line


class Server(models.Model):
    objects = RestrictedQuerySet.as_manager()
    name = models.CharField(max_length=100, unique=True)
    status = models.CharField(max_length=10, default="approved", editable=False)  # pending, approved, rejected
    enabled = models.BooleanField(default=True)
    device = models.OneToOneField("dcim.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="linux_agent")
    virtual_machine = models.OneToOneField("virtualization.VirtualMachine", on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name="linux_agent")
    # token: unique for every server; the one in use is stored only as a hash
    key_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    next_key = models.CharField(max_length=64, blank=True, db_index=True, editable=False)  # a random number of the new token until the agent uses it (next_token)
    machine = models.CharField(max_length=64, blank=True, editable=False)  # the machine the token belongs to
    # the admin decided: something runs there that an update would break
    notice = models.BooleanField(default=False)  # who logs in to the server reads Settings.notice()
    notice_lang = models.CharField(max_length=2, default="sk", choices=(("sk", "Slovenčina"), ("en", "English")))
    cover = models.CharField(max_length=12, null=True, blank=True, unique=True)  # logins.py: the word in the phone instead of the name
    login_hours = models.PositiveSmallIntegerField(default=12, validators=[MaxValueValidator(24)])  # so long a code from the phone is remembered
    root_hours = models.PositiveSmallIntegerField(default=4, validators=[MaxValueValidator(24)])  # the same for sudo
    testing = models.BooleanField(default=False)  # new risky functions are allowed only here until they are tried
    no_update = models.BooleanField(default=False)
    no_update_reason = models.CharField(max_length=200, blank=True, default="")
    no_update_since = models.DateTimeField(null=True, blank=True, editable=False)  # switched on or last confirmed
    mirror = models.CharField(max_length=200, blank=True, default="", editable=False)  # own mirror of this server instead of the common one
    base = models.JSONField(default=dict, blank=True, editable=False)  # what base_check found: plan + params
    offers = models.ForeignKey(Offers, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="servers")  # what it can install
    base_own = models.JSONField(default=dict, blank=True, editable=False)  # what is different on this server: {packages, remove, skip, time, minutes, no_time}
    frozen = models.JSONField(default=dict, blank=True, editable=False)  # ops.py: {account: {by, at, state, left}}, NetBox does not change them at all
    ignored = models.JSONField(default=dict, blank=True, editable=False)  # ops.py: {account of the system: what the administrator does not want to see}
    # reported by the agent
    agent_version = models.CharField(max_length=20, blank=True, editable=False)
    accounts_on = models.BooleanField(default=False, editable=False)  # the switch in NetBox (AccountSwitchView)
    allow_accounts = models.BooleanField(default=False, editable=False)  # the agent can do it (0.7.1+, not FORBID_ACCOUNTS=yes)
    agent_shas = models.JSONField(default=list, blank=True, editable=False)  # fingerprints of the agents this server got from here (guard.py)
    agent_sha = models.CharField(max_length=64, blank=True, default="", editable=False)  # the right one that was seen running there
    agent_wrong = models.BooleanField(default=False, editable=False)  # another agent runs there: nothing is saved from it and nothing but the right agent is sent (guard.py)
    changes_bad = models.PositiveIntegerField(default=0, editable=False)  # snapshot.py: so many things are other than before the wrong agent
    agent_alarm = models.JSONField(default=dict, blank=True, editable=False)  # somebody changed the file of the agent: {at, who, back}
    allow_self_update = models.BooleanField(default=True, editable=False)
    allow_updates = models.BooleanField(default=True, editable=False)
    ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    last_seen = models.DateTimeField(null=True, blank=True, editable=False)
    last_inventory = models.DateTimeField(null=True, blank=True, editable=False)
    system = models.JSONField(default=dict, blank=True, editable=False)
    software = models.JSONField(default=list, blank=True, editable=False)
    users = models.JSONField(default=list, blank=True, editable=False)
    services = models.JSONField(default=list, blank=True, editable=False)
    crons = models.JSONField(default=list, blank=True, editable=False)  # what starts by the clock: [{kind, when, user, command, file, problem}]
    cron_plan = models.JSONField(default=dict, blank=True, editable=False)  # what cron_check found + params + backup
    cron_files = models.JSONField(default=list, blank=True, editable=False)  # the files of cron as they are: [{file, text, lines: what may be deleted}]
    ports = models.JSONField(default=list, blank=True, editable=False)
    plans_bad = models.PositiveIntegerField(default=0, editable=False)  # plans.py: so many things planned on the server are other than accepted
    stamp = models.PositiveBigIntegerField(default=0, editable=False)  # restored.py
    restored = models.JSONField(default=dict, blank=True, editable=False)
    reboot_required = models.BooleanField(default=False, editable=False)
    repo_error = models.TextField(blank=True, editable=False)
    n_packages = models.PositiveIntegerField(default=0, editable=False)
    n_updates = models.PositiveIntegerField(default=0, editable=False)
    n_security = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("plugins:netbox_linux_agent:server", args=[self.pk])

    def new_token(self):
        """A new token waits until the agent downloads it and uses it; then only its hash stays."""
        self.next_key = secrets.token_urlsafe(32)
        self.save(update_fields=["next_key"])

    @property
    def next_token(self):
        """The waiting token. In the database is only a random number (next_key), without SECRET_KEY of this NetBox nobody can make the token of it."""
        if not self.next_key:
            return ""
        return base64.urlsafe_b64encode(salted_hmac("netbox_linux_agent.token", f"{self.pk}:{self.next_key}", algorithm="sha256").digest()).decode().rstrip("=")

    @classmethod
    def forget_waiting(cls):
        """Whoever asked for approval and has been silent for a day, asks again when it comes back."""
        cls.objects.filter(status="pending", last_seen__lt=timezone.now() - timedelta(days=1)).delete()

    def cron_entries_here(self):
        """The common and the own lines of cron of this server."""
        return list(CronEntry.objects.filter(models.Q(only=self) | models.Q(only=None) & (models.Q(everywhere=True) | models.Q(servers=self))).distinct())

    def cron_want(self):
        """The cron of this server by NetBox (CronEntry)."""
        rows = self.cron_entries_here()
        return [{"name": x.name, "when": x.when, "user": x.user, "command": x.command, "replace": x.replace, "common": x.only_id is None} for x in rows]

    @property
    def cron_ours(self):
        """Something from NetBox is in its cron."""
        return bool(self.cron_plan.get("ours"))

    def base_want(self, common):
        """The wish for this server: the common one and what is different here (owner, 0.9.62). The own one is stronger."""
        own = self.base_own
        plus, minus, skip = (own.get(k, []) for k in ("packages", "remove", "skip"))
        packages = [x for x in common["packages"] if x not in {*skip, *minus}] + plus
        remove = [x for x in common.get("remove", []) if x not in {*skip, *packages}] + minus
        want = {**{k: v for k, v in common.items() if k != "remove"}, "packages": list(dict.fromkeys(packages))}
        if remove:
            want["remove"] = list(dict.fromkeys(remove))
        if self.mirror:
            want["mirrors"] = {"debian": self.mirror, "ubuntu": self.mirror}
        if own.get("no_time"):
            want["time"] = ""
        elif own.get("time"):
            want.update(time=own["time"], minutes=own["minutes"])
        return want

    @classmethod
    def free_name(cls, base):
        names, n = set(cls.objects.filter(name__startswith=base).values_list("name", flat=True)), 1
        while (f"{base}-{n}" if n > 1 else base) in names:
            n += 1
        return f"{base}-{n}" if n > 1 else base

    @property
    def twins(self):
        """For a waiting server: another one waits under the same host name, one of them may be false (owner, 0.9.77)."""
        host = self.system.get("hostname", "").lower()
        return bool(host) and Server.objects.filter(status="pending", system__hostname__iexact=host).exclude(pk=self.pk).exists()

    @property
    def same_host(self):
        """For a waiting server: an approved one with the same host name (the server was reinstalled)."""
        host = self.system.get("hostname")
        return Server.objects.filter(status="approved", system__hostname=host).exclude(pk=self.pk).first() if host else None

    @classmethod
    def for_key(cls, key):
        """Server of a token. The first use of a new token makes it the only valid one and wipes it from the database."""
        if not key:
            return None
        srv = cls.objects.filter(key_hash=hash_key(key)).first()
        if srv is None:
            srv = next((s for s in cls.objects.filter(enabled=True).exclude(next_key="") if constant_time_compare(s.next_token, key)), None)
            if srv:
                was, srv.key_hash, srv.next_key = srv.next_key, hash_key(key), ""
                cls.objects.filter(pk=srv.pk, next_key=was).update(key_hash=srv.key_hash, next_key="")
        return srv

    @cached_property
    def n_held(self):
        return self.packages.filter(held=True).count()

    @cached_property
    def held_names(self):
        return list(self.packages.filter(held=True).order_by("name").values_list("name", flat=True).distinct())

    @cached_property
    def agent_available(self):
        return Settings.load().agent_available

    @property
    def rebooting(self):
        return self.reboot_required and self.jobs.filter(action="reboot", status__in=Job.ACTIVE).exists()

    @property
    def agent_old(self):
        return bool(self.agent_version) and version_key(self.agent_version) < version_key(self.agent_available)

    @property
    def agent_can_all(self):
        """Knows dist-upgrade and reboot."""
        return version_key(self.agent_version) >= (0, 4, 3)

    @property
    def no_update_check(self):
        """Half a year passed: is it still true?"""
        return bool(self.no_update and self.no_update_since and self.no_update_since < timezone.now() - timedelta(days=182))

    @property
    def alarm_at(self):
        return parse_datetime(self.agent_alarm["at"]) if self.agent_alarm else None

    @property
    def agent_stuck(self):
        """The wrong agent did not take the right one."""
        return self.agent_wrong and bool(self.agent_alarm) and self.alarm_at < timezone.now() - timedelta(minutes=10)

    @property
    def alarm_data(self):
        """The last good data, while a wrong agent runs there."""
        return parse_datetime(self.agent_alarm.get("data") or "")

    @cached_property
    def compared(self):
        from . import snapshot

        return snapshot.page(self)

    @property
    def online(self):
        limit = max(180, 3 * Settings.load().interval)
        return bool(self.last_seen and self.last_seen > timezone.now() - timedelta(seconds=limit))

    @property
    def admins(self):
        return [u for u in self.users if u["level"] in ("admin", "root_group")]

    @property
    def people(self):
        return [u for u in self.users if u["human"] and u["name"] not in self.frozen]

    @property
    def active_job(self):
        return self.jobs.filter(status__in=Job.ACTIVE).order_by("pk").first()


class Package(models.Model):
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="packages")
    name = models.CharField(max_length=200, db_index=True)
    version = models.CharField(max_length=200)
    arch = models.CharField(max_length=30, blank=True)
    summary = models.CharField(max_length=200, blank=True)
    manual = models.BooleanField(default=False)  # apt: installed on request, not as a dependency
    new_version = models.CharField(max_length=200, blank=True)
    security = models.BooleanField(default=False)
    held = models.BooleanField(default=False)  # apt-mark hold: never updated
    held_version = models.CharField(max_length=200, blank=True, default="")  # what waits in the repository

    class Meta:
        ordering = ("name", "arch", "pk")

    def __str__(self):
        return self.name


class ServerPlans(models.Model):
    """What starts by the clock on a server (plans.py). items = {name: {h: fingerprint, kind, text without passwords, ...}}"""
    server = models.OneToOneField(Server, on_delete=models.CASCADE, related_name="plans")
    salt = models.CharField(max_length=32)  # of the fingerprints
    now_digest = models.CharField(max_length=32, blank=True)
    ok_digest = models.CharField(max_length=32, blank=True)
    now = models.JSONField(default=dict, blank=True)
    ok = models.JSONField(default=dict, blank=True)  # what the administrator accepted
    start = models.JSONField(default=dict, blank=True)  # before the first change of the next mail
    log = models.JSONField(default=list, blank=True)  # changes for the next mail
    waiting = models.JSONField(default=list, blank=True)  # changes on the server nobody has accepted
    since = models.DateTimeField(null=True, blank=True)  # the first change of the next mail

    def __str__(self):
        return f"{self.server}"


class ServerSnapshot(models.Model):
    """The fingerprints of a server, and while a wrong agent is being dealt with the state before it and what is different now (snapshot.py)."""
    server = models.OneToOneField(Server, on_delete=models.CASCADE, related_name="snapshot")
    digest = models.CharField(max_length=32, blank=True)
    prints = models.JSONField(default=dict, blank=True)
    old = models.JSONField(default=dict, blank=True)  # the last good state
    since = models.DateTimeField(null=True, blank=True)  # something is to be compared or accepted
    ask = models.CharField(max_length=32, blank=True)  # the agent sends new fingerprints with this word
    waits = models.JSONField(default=list, blank=True)  # not compared yet: data, files, deep
    failed = models.BooleanField(default=False)  # a part could not be looked through on the server
    rows = models.JSONField(default=dict, blank=True)  # {key: {part, kind, name, what, plus, minus}}

    def __str__(self):
        return f"{self.server}"


class Job(models.Model):
    objects = RestrictedQuerySet.as_manager()
    # THE ONLY actions; the agent has the same list (tests compare them)
    ACTIONS = ("refresh", "update_all", "update_security", "update_packages", "update_agent", "dist_check", "dist_upgrade", "reboot",
               "key_add", "key_remove", "key_pause", "key_resume", "user_lock", "user_unlock", "base_check", "base_apply", "cron_check", "cron_apply", "cron_restore", "cron_drop", "plans_back", "source_set", "source_off", "user_add", "root_password", "root_ssh", "login_on", "login_pin", "login_reset", "login_unblock", "login_root", "login_set", "login_time", "user_check", "user_delete", "user_leftover", "backup_list", "backup_open", "backup_restore", "backup_delete", "sys_fix", "prog_add", "prog_inner", "prog_who", "sudo_set")
    ACCOUNT_ACTIONS = ("key_add", "key_remove", "key_pause", "key_resume", "user_lock", "user_unlock", "user_add", "root_password", "root_ssh", "login_on", "login_pin", "login_reset", "login_unblock", "login_root", "login_set", "login_time", "user_check", "user_delete", "user_leftover", "backup_list", "backup_open", "backup_restore", "backup_delete", "sys_fix", "prog_add", "prog_inner", "prog_who", "sudo_set")  # only through accounts.py: administrator + PIN
    BASE_ACTIONS = ("base_check", "base_apply")  # only from the page of the basic equipment
    CRON_ACTIONS = ("cron_check", "cron_apply", "cron_restore", "cron_drop")  # only from the page of cron; all but the check with the PIN
    SOURCE_ACTIONS = ("source_set", "source_off")  # only from the page of the source; source_set only with PIN + 2FA
    TEST_ACTIONS = ("user_add", "root_password", "root_ssh", "login_on", "login_pin", "login_reset", "login_unblock", "login_root", "login_set", "login_time", "user_check", "user_delete", "user_leftover", "backup_list", "backup_open", "backup_restore", "backup_delete", "sys_fix", "prog_add", "prog_inner", "prog_who", "sudo_set")  # only on test servers (Server.testing) until the owner releases them for all
    UPDATE_ACTIONS = ("update_all", "update_security", "update_packages", "dist_check", "dist_upgrade", "base_check", "base_apply", "cron_apply", "cron_restore", "cron_drop", "source_set", "source_off")  # refused with Server.no_update
    ACTIVE = ("queued", "sent", "running")

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="jobs")
    action = models.CharField(max_length=20)
    packages = models.JSONField(default=list, blank=True)
    params = models.JSONField(default=dict, blank=True)  # user, key, fp of the account actions
    plan = models.JSONField(default=dict, blank=True)  # base_apply: what the check said would change, base_check: what it found; only to be shown, the agent does not get it
    status = models.CharField(max_length=10, default="queued")  # queued, sent, running, ok, failed, cancelled
    output = models.TextField(blank=True)
    user = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-pk",)

    def __str__(self):
        return f"{self.server} #{self.pk}"

    @property
    def detail(self):
        if self.action in self.ACCOUNT_ACTIONS:
            key = self.params.get("key", "").split(" ")
            return " · ".join(x for x in (self.params.get("user", ""), "sudo" if self.params.get("sudo") else "", {True: "on", False: "off"}.get(self.params.get("on"), ""), key[2] if len(key) > 2 else self.params.get("comment", ""), self.params.get("fp", ""), self.params.get("note", "")) if x)
        if self.action in self.SOURCE_ACTIONS:
            return " · ".join(x for x in (self.params.get("name", ""), self.params.get("url", ""), " ".join(self.params.get("packages", []))) if x)
        if self.action == "cron_drop":
            return f"{self.params['file']}: {self.params['line'].strip()}"[:800]
        if self.action in self.CRON_ACTIONS:
            return ", ".join(x["name"] for x in self.params.get("entries", []))
        if self.action in self.BASE_ACTIONS:
            return " · ".join(self.changes)
        return ", ".join(self.packages)

    @property
    def changes(self):
        """The basic equipment: only what really changes, never the whole wish (owner, 0.9.72)."""
        if self.action == "base_check":
            from .views import note_text

            p, rows = self.plan, []
            if self.params.get("remove"):  # what was wanted has to be written there (owner, 0.9.75)
                rows.append(t("Chceš odinštalovať: ", "To uninstall: ") + ", ".join(self.params["remove"]))
            if p:
                rows += [t("Po Použiť sa odinštaluje: ", "Apply will uninstall: ") + ", ".join(p["removes"] + p["drop"])] if p["removes"] or p["drop"] else []
                rows += [t("Po Použiť sa nainštaluje: ", "Apply will install: ") + ", ".join(p["install"])] if p["install"] else []
                rows += [note_text(x) for x in p["notes"]]
            return rows + [t("Iba kontrola, nič sa nemení", "Only a check, nothing changes")]
        if self.action != "base_apply":
            return []
        p, rows = self.plan, [t("Odinštaluje: ", "Uninstalls: ") + (", ".join(self.packages) or t("nič", "nothing"))]
        if self.params.get("kernel") or self.params.get("must"):
            return [t("Nainštaluje: ", "Installs: ") + (self.params.get("kernel") or ", ".join(self.params["packages"]))]
        if p:  # jobs from before 0.9.72 do not know it
            rows.append(t("Nainštaluje: ", "Installs: ") + (", ".join(p["install"]) or t("nič", "nothing")))
            rows += [f"ntpdate {self.params.get('time', '')}"] if p["cron"] else []
            rows += [t("Zrkadlo: ", "Mirror: ") + p["mirror"]] if p["mirror"] else []
        return rows

    @property
    def found(self):
        """A check whose result is already told in words, the text of the agent would only repeat it."""
        return self.action == "base_check" and self.status == "ok" and bool(self.plan)

    @classmethod
    def seen_by(cls, user):
        """Who may not manage accounts does not see these jobs either."""
        from .accounts import can_manage

        if can_manage(user):
            return cls.objects.all()
        return cls.objects.restrict(user, "view").filter(server__in=Server.objects.restrict(user, "view")).exclude(action__in=cls.ACCOUNT_ACTIONS + cls.CRON_ACTIONS + ("plans_back",))


class AuditEvent(models.Model):
    """Who did what and what happened. Rows are only added; the names stay when the user or the server is deleted.
    Events of a server (code ev_…, events.py) have the time from the server, the account and the person when she is known."""
    created = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    username = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    server = models.ForeignKey(Server, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    server_name = models.CharField(max_length=100, blank=True)
    code = models.CharField(max_length=30)
    detail = models.CharField(max_length=1000, blank=True)
    ok = models.BooleanField(null=True)  # result; None = only an information
    account = models.CharField(max_length=200, blank=True, default="")  # of the server: who did it
    target = models.CharField(max_length=200, blank=True, default="")  # of the server: under which account
    person = models.ForeignKey("Person", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    person_login = models.CharField(max_length=32, blank=True, default="")
    count = models.PositiveIntegerField(default=1)  # the same thing more times

    class Meta:
        ordering = ("-created", "-pk")

    def __str__(self):
        return f"{self.created} {self.code}"


class Person(models.Model):
    """One login of a real person. She may have two, each with its own PIN and key: x-la may become root, x-lu never (kind; "" = from before
    0.9.13 or not decided yet). Both rows have the same mail (twins). Comes from a NetBox user or contact; name, mail and phone are COPIED: who may edit contacts must not
    be able to redirect keys. The logic is in persons.py."""
    PIN_DAYS = 30

    name = models.CharField(max_length=150)
    login = models.CharField(max_length=32, unique=True)  # for ever: nobody else gets it, also after the person ended
    kind = models.CharField(max_length=2, blank=True, default="", choices=[("la", "la"), ("lu", "lu")])  # linux admin, linux user
    email = models.EmailField()  # one active human
    phone = models.CharField(max_length=50)
    user = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    contact = models.ForeignKey("tenancy.Contact", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    source = models.CharField(max_length=10)  # user, contact: what it was made from, stays after the deletion there
    created = models.DateTimeField(auto_now_add=True)
    verified = models.DateTimeField(null=True, blank=True)  # the mail
    ended = models.DateTimeField(null=True, blank=True)
    # PIN: the first half only as a digest, the second encrypted until the call. Never the whole one.
    pin_sent = models.DateTimeField(null=True, blank=True)
    pin_digest = models.CharField(max_length=200, blank=True, default="")
    pin_second = models.TextField(blank=True, default="")
    pin_tries = models.PositiveIntegerField(default=0)
    pin_told = models.DateTimeField(null=True, blank=True)
    # key: the private one only as files locked with the whole PIN, encrypted once more here
    pub_key = models.TextField(blank=True, default="")
    own_key = models.BooleanField(default=False)  # the person made it, NetBox has only the public one
    own_pin = models.TextField(blank=True, default="")  # the PIN the person has in the head: its slow hash, encrypted (ownpin.py)
    own_pin_at = models.PositiveBigIntegerField(default=0)  # when it was chosen or cancelled, 0 = never
    pin_history = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(PIN_MANY[0]), MaxValueValidator(PIN_MANY[1])])  # empty = by Settings
    file_ppk = models.TextField(blank=True, default="")
    file_openssh = models.TextField(blank=True, default="")
    key_sent = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("name", "pk")
        constraints = [models.UniqueConstraint(fields=("email", "kind"), condition=models.Q(ended=None), name="netbox_linux_agent_person_email_kind")]

    def __str__(self):
        return f"{self.name} ({self.login})"

    def get_absolute_url(self):
        return reverse("plugins:netbox_linux_agent:person", args=[self.pk])

    @property
    def login_fixed(self):
        """An account with this name is on a server, or somebody has already logged in with it: the name stays for ever."""
        return bool(self.pk) and (
            self.accounts.filter(username=self.login).exists() or Job.objects.filter(action="user_add", params__user=self.login, status__in=Job.ACTIVE).exists()
            or AuditEvent.objects.filter(code="seen_code_on", detail=self.login).exists())

    @property
    def login_shown(self):
        """For the field: nothing offered that may not be used, like admin."""
        from .persons import bad_login

        return "" if bad_login(self.base) else self.base

    @property
    def base(self):
        """The login without -la / -lu."""
        from .persons import base_login

        return base_login(self.login)

    @property
    def twins(self):
        """The other login of the same human."""
        return Person.objects.filter(email=self.email, ended=None).exclude(pk=self.pk) if self.email else Person.objects.none()

    @property
    def key_name(self):
        """The end of the public key: whose it is and what the account may. mail_AB123456-la, or only mail_LA when the login was made
        from the mail address."""
        import re

        from .persons import mail_logins

        end = self.kind.upper() if self.base in mail_logins(self.email) else f"{self.base.upper()}-{self.kind}"
        return re.sub(r"[^A-Za-z0-9_@.+-]", "_", f"{self.email[:60]}_{end}") if self.kind else self.login

    @property
    def key_line(self):
        """The public key as it is written to a server."""
        return " ".join(self.pub_key.split()[:2] + [self.key_name]) if self.pub_key and self.kind else self.pub_key

    @property
    def key_servers(self):
        """Names of the servers where the key from NetBox is in use: an own account there, one just being made, or the key at any account but root.
        Empty = the key belongs to nothing alive, the next account gets a new PIN and key (owner, 0.9.13)."""
        if not self.pk or not self.pub_key:
            return []
        fp, own = self.fp, set(self.accounts.filter(username=self.login).values_list("server", flat=True))
        making = set(Job.objects.filter(action="user_add", params__person=self.pk, status__in=Job.ACTIVE).values_list("server", flat=True))
        return [srv.name for srv in Server.objects.filter(status="approved").order_by("name") if srv.pk in making or any(
            u["uid"] and (srv.pk in own and u["name"] == self.login or any(k.get("fp") == fp for k in u.get("keys") or [])) for u in srv.users)]

    @property
    def pin_valid(self):
        return bool(self.pin_digest and self.pin_sent and self.pin_sent > timezone.now() - timedelta(days=self.PIN_DAYS))

    @property
    def pin_until(self):
        return self.pin_sent + timedelta(days=self.PIN_DAYS) if self.pin_sent else None

    @property
    def can_send_key(self):
        return bool(not self.ended and self.file_ppk and self.pin_sent and self.pin_until > timezone.now())

    @property
    def fp(self):
        from .accounts import key_info

        return key_info(self.pub_key)["fp"] if self.pub_key else ""

    @property
    def state(self):
        if self.ended:
            return "ended"
        if self.verified:
            return "verified"
        return "waiting" if self.pin_valid else "expired" if self.pin_sent else "new"


class KeyOwner(models.Model):
    """Whose SSH key it is. service = a key of a service, the person is only responsible for it."""
    fp = models.CharField(max_length=100, unique=True)
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="keys")
    service = models.BooleanField(default=False)
    mailed = models.BooleanField(default=False)  # made by NetBox and mailed: not for a server without 2FA


class KeyLine(models.Model):
    """A public key that is on some server, only encrypted (keylines.py)."""
    fp = models.CharField(max_length=100, unique=True)
    secret = models.TextField()


class AccountOwner(models.Model):
    """Whose account on a server it is. Nothing changes on the server."""
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="account_owners")
    username = models.CharField(max_length=200)
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="accounts")
    service = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("server", "username"), name="linux_agent_account_owner")]


class AccessTime(models.Model):
    """The calendar of one account: when the person may log in (times.py). No row or on=False = always."""
    account = models.OneToOneField(AccountOwner, on_delete=models.CASCADE, related_name="time")
    on = models.BooleanField(default=False)
    mode = models.CharField(max_length=4, default="week", choices=[(x, x) for x in ("week", "days", "all")])  # working days and hours, only the chosen days, every day
    days = models.CharField(max_length=7, default="01234")  # 0 = Monday
    start = models.TimeField(default=datetime.time(8))
    end = models.TimeField(default=datetime.time(16))  # not after the start = the next day
    country = models.CharField(max_length=2, blank=True, default="")  # its public holidays are closed, "" = holidays do not matter
    zone = models.CharField(max_length=64, default="UTC")
    since = models.DateTimeField(null=True, blank=True)
    until = models.DateTimeField(null=True, blank=True)
    special = models.JSONField(default=dict, blank=True)  # {"2026-12-31": ["08:00", "12:00"] or [] = closed}, stronger than the rule
    extra_from = models.DateTimeField(null=True, blank=True)  # opened or made longer by hand
    extra_to = models.DateTimeField(null=True, blank=True)
    sent = models.CharField(max_length=32, blank=True, default="")  # what the server should have, "" = no calendar
    sent_at = models.DateTimeField(null=True, blank=True)


class AccountBackup(models.Model):
    """The encrypted backup of a deleted account; the file is on the server, only here is its key (backups.py)."""
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="backups")
    username = models.CharField(max_length=200)
    person = models.ForeignKey(Person, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    path = models.CharField(max_length=400, blank=True, default="")  # "" = still being made
    size = models.BigIntegerField(default=0)
    mac = models.CharField(max_length=64, blank=True, default="")  # shows that nobody has changed the file
    secret = models.TextField()  # its key, encrypted
    created = models.DateTimeField(auto_now_add=True)
    opened = models.CharField(max_length=400, blank=True, default="")  # the directory it was decrypted into
    restored = models.DateTimeField(null=True, blank=True)
    made_by = models.CharField(max_length=150, blank=True, default="")
    report = models.TextField(blank=True, default="")  # what user_check found before the deletion
    files = models.JSONField(default=dict, blank=True)  # {"files": [[path, size, script], ...], "total": n}

    class Meta:
        ordering = ("-created", "-pk")


class Company(models.Model):
    """A company = a contact group of NetBox. Its people are the persons made from the contacts of the group."""
    name = models.CharField(max_length=200)
    group = models.OneToOneField("tenancy.ContactGroup", on_delete=models.SET_NULL, null=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name", "pk")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("plugins:netbox_linux_agent:company", args=[self.pk])


class CompanyAccount(models.Model):
    """An account on a server that runs the programs of the company. Nothing changes on the server."""
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="accounts")
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="company_accounts")
    username = models.CharField(max_length=200)
    dirs = models.JSONField(default=list, blank=True)  # where the agent looks for changed files
    programs = models.JSONField(default=list, blank=True)  # reported by the agent
    programs_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("server__name", "username")
        constraints = [models.UniqueConstraint(fields=("server", "username"), name="linux_agent_company_account")]


class Source(models.Model):
    """Another source of packages with its own key (packages of a company, Docker). The name is a part of the file names on the servers."""
    name = models.CharField(max_length=40, unique=True)
    url = models.CharField(max_length=200)
    suite = models.CharField(max_length=100, blank=True, default="")  # "" = by the server (trixie, noble)
    components = models.CharField(max_length=200, blank=True, default="main")  # "" = a flat source, suite ends with /
    key = models.TextField()  # public, armored
    fingerprint = models.CharField(max_length=40, editable=False)
    packages = models.TextField(blank=True, default="")  # installed together with the source
    replace = models.BooleanField(default=False)  # its packages may replace those of the distribution

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("plugins:netbox_linux_agent:source", args=[self.pk])

    @property
    def params(self):
        return {"source": self.pk, "name": self.name, "url": self.url, "suite": self.suite, "components": self.components, "key": self.key,
                "packages": self.packages.split(), "replace": self.replace}


class CronEntry(models.Model):
    """One line of cron (owner, 0.9.64): a common one of the menu Cron, or with "only" the own one of a server (0.9.68). The common one is stronger:
    own ones that collide with it are deleted (beaten). On the server it is "## name ##" and the line in /etc/crontab."""
    name = models.CharField(max_length=60)
    only = models.ForeignKey(Server, on_delete=models.CASCADE, null=True, blank=True, editable=False, related_name="own_cron")
    when = models.CharField(max_length=100)
    user = models.CharField(max_length=32, default="root")
    command = models.CharField(max_length=500)
    replace = models.BooleanField(default=True)  # the same program with other arguments in cron of the server is replaced
    everywhere = models.BooleanField(default=False)
    servers = models.ManyToManyField(Server, blank=True, related_name="cron_entries")

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("plugins:netbox_linux_agent:cron_entry", args=[self.pk])

    @property
    def program(self):
        """What it starts, for a script the script: the same as cron_same_program in the agent."""
        words = self.command.split(" ")
        name = words[0].rsplit("/", 1)[-1]
        return (self.user, name, *(words[1:2] if re.fullmatch(r"(python|perl|php|ruby|node|lua)[\d.]*", name) else []))

    def collides(self, common):
        """The same name, or the same program when the common one replaces others."""
        return self.name.lower() == common.name.lower() or common.replace and self.program == common.program

    def beaten(self):
        """The own lines of servers this common one takes the place of."""
        rows = CronEntry.objects.exclude(only=None).select_related("only")
        return [x for x in (rows if self.everywhere else rows.filter(only__in=self.servers.all())) if x.collides(self)]


class SourceOnServer(models.Model):
    """The agent said that the source is on there."""
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="places")
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="sources")
    params = models.JSONField(default=dict)  # what it has; other than source.params = changed since then
    ok = models.BooleanField(default=True)  # False = on, but its packages are not installed

    class Meta:
        constraints = [models.UniqueConstraint(fields=("source", "server"), name="nla_source_on_server")]


class Caretaker(models.Model):
    """Who looks after an account on a server (and its programs): a department = contact group, or what one person of it does (role). An information only,
    it gives no access."""
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="caretakers")
    username = models.CharField(max_length=200)
    contact = models.ForeignKey("tenancy.Contact", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    group = models.ForeignKey("tenancy.ContactGroup", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    role = models.CharField(max_length=10, blank=True, default="", choices=[(x, x) for x in ("main", "works")])  # only with a contact; main = is called first, one for an account

    class Meta:
        ordering = ("pk",)


class RootPassword(models.Model):
    """Password of root of one server, only encrypted (rootpw.py). Who may see it is written here and nowhere else, an administrator too."""
    server = models.OneToOneField(Server, on_delete=models.CASCADE, related_name="root_password")
    secret = models.TextField(blank=True)
    pending = models.JSONField(default=list, blank=True)  # newest first: the server has not said yet that it has this one
    changed = models.DateTimeField(null=True, blank=True)
    seen = models.DateTimeField(null=True, blank=True)  # first shown since the change; a day later it is changed again
    seen_pending = models.BooleanField(default=False)  # somebody saw also the one that is being set now
    users = models.ManyToManyField(django_settings.AUTH_USER_MODEL, blank=True, related_name="+")
    groups = models.ManyToManyField("users.Group", blank=True, related_name="+")
    # envelope.py: printed on paper in a safe, so it never changes by itself
    envelope = models.BooleanField(default=False)
    made = models.DateTimeField(null=True, blank=True)  # somebody asked for a new envelope
    stored = models.DateTimeField(null=True, blank=True)  # confirmed: printed and in the safe. None = the paper is not valid or not there
    stored_by = models.CharField(max_length=150, blank=True, default="")
    told = models.DateTimeField(null=True, blank=True)  # the last mail
    mail_to = models.ManyToManyField(django_settings.AUTH_USER_MODEL, blank=True, related_name="+")  # chosen by the administrator, nobody by itself

    def __str__(self):
        return str(self.server)
