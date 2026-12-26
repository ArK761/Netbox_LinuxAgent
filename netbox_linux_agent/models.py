import hashlib
import secrets
from datetime import timedelta

from django.conf import settings as django_settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property

from .version import __version__


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def version_key(version):
    return tuple(int(x) for x in version.split(".")) if version.replace(".", "").isdigit() and ".." not in "." + version + "." else ()


class Settings(models.Model):
    """One row (pk 1)."""

    language = models.CharField(max_length=2, default="sk", choices=(("sk", "Slovenčina"), ("en", "English")))
    interval = models.PositiveIntegerField(default=60, validators=[MinValueValidator(10), MaxValueValidator(3600)])  # seconds
    inventory_minutes = models.PositiveIntegerField(default=60, validators=[MinValueValidator(5), MaxValueValidator(1440)])

    agent_version = models.CharField(max_length=20, blank=True, default="", editable=False)  # a newer agent fetched from GitHub
    pin_integration = models.BooleanField(default=False)  # the plugin is a protected area of NetBox_UserPIN
    accounts_enabled = models.BooleanField(default=False)  # SSH keys and locking of users, needs NetBox_UserPIN
    agent_source = models.TextField(blank=True, default="", editable=False)

    class Meta:
        verbose_name = verbose_name_plural = "settings"

    @classmethod
    def load(cls):
        return cls.objects.defer("agent_source").filter(pk=1).first() or cls(pk=1)

    @property
    def agent_available(self):
        """Version of the agent offered to the servers."""
        return max(self.agent_version, __version__, key=version_key)


class Server(models.Model):
    name = models.CharField(max_length=100, unique=True)
    status = models.CharField(max_length=10, default="approved", editable=False)  # pending, approved, rejected
    enabled = models.BooleanField(default=True)
    device = models.OneToOneField("dcim.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="linux_agent")
    virtual_machine = models.OneToOneField("virtualization.VirtualMachine", on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name="linux_agent")
    # token: unique for every server; the one in use is stored only as a hash
    key_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    next_key = models.CharField(max_length=64, blank=True, db_index=True, editable=False)  # new token until the agent uses it
    machine = models.CharField(max_length=64, blank=True, editable=False)  # the machine the token belongs to
    # reported by the agent
    agent_version = models.CharField(max_length=20, blank=True, editable=False)
    accounts_on = models.BooleanField(default=False, editable=False)  # the switch in NetBox (AccountSwitchView)
    allow_accounts = models.BooleanField(default=False, editable=False)  # the agent can do it (0.7.1+, not FORBID_ACCOUNTS=yes)
    allow_self_update = models.BooleanField(default=True, editable=False)
    allow_updates = models.BooleanField(default=True, editable=False)
    ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    last_seen = models.DateTimeField(null=True, blank=True, editable=False)
    last_inventory = models.DateTimeField(null=True, blank=True, editable=False)
    system = models.JSONField(default=dict, blank=True, editable=False)
    software = models.JSONField(default=list, blank=True, editable=False)
    users = models.JSONField(default=list, blank=True, editable=False)
    services = models.JSONField(default=list, blank=True, editable=False)
    ports = models.JSONField(default=list, blank=True, editable=False)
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
        """Waits in next_key until the agent downloads it and uses it; then only its hash stays."""
        self.next_key = secrets.token_urlsafe(32)
        self.save(update_fields=["next_key"])

    @classmethod
    def free_name(cls, base):
        names, n = set(cls.objects.filter(name__startswith=base).values_list("name", flat=True)), 1
        while (f"{base}-{n}" if n > 1 else base) in names:
            n += 1
        return f"{base}-{n}" if n > 1 else base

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
            srv = cls.objects.filter(next_key=key, enabled=True).first()
            if srv:
                srv.key_hash, srv.next_key = hash_key(key), ""
                cls.objects.filter(pk=srv.pk, next_key=key).update(key_hash=srv.key_hash, next_key="")
        return srv

    @cached_property
    def n_held(self):
        return self.packages.filter(held=True).count()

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
    def online(self):
        limit = max(180, 3 * Settings.load().interval)
        return bool(self.last_seen and self.last_seen > timezone.now() - timedelta(seconds=limit))

    @property
    def admins(self):
        return [u for u in self.users if u["level"] in ("admin", "root_group")]

    @property
    def people(self):
        return [u for u in self.users if u["human"]]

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


class Job(models.Model):
    # THE ONLY actions; the agent has the same list (tests compare them)
    ACTIONS = ("refresh", "update_all", "update_security", "update_packages", "update_agent", "dist_check", "dist_upgrade", "reboot",
               "key_add", "key_remove", "key_pause", "key_resume", "user_lock", "user_unlock")
    ACCOUNT_ACTIONS = ("key_add", "key_remove", "key_pause", "key_resume", "user_lock", "user_unlock")  # only through accounts.py: administrator + PIN
    ACTIVE = ("queued", "sent", "running")

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="jobs")
    action = models.CharField(max_length=20)
    packages = models.JSONField(default=list, blank=True)
    params = models.JSONField(default=dict, blank=True)  # user, key, fp of the account actions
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
            return " · ".join(x for x in (self.params.get("user", ""), key[2] if len(key) > 2 else "", self.params.get("fp", "")) if x)
        return ", ".join(self.packages)

    @classmethod
    def seen_by(cls, user):
        """Who may not manage accounts does not see these jobs either."""
        from .accounts import can_manage

        rows = cls.objects.all()
        return rows if can_manage(user) else rows.exclude(action__in=cls.ACCOUNT_ACTIONS)


class AuditEvent(models.Model):
    """Who did what and what happened. Rows are only added; the names stay when the user or the server is deleted."""
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    username = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    server = models.ForeignKey(Server, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    server_name = models.CharField(max_length=100, blank=True)
    code = models.CharField(max_length=30)
    detail = models.CharField(max_length=1000, blank=True)
    ok = models.BooleanField(null=True)  # result; None = only an information

    class Meta:
        ordering = ("-pk",)

    def __str__(self):
        return f"{self.created} {self.code}"
