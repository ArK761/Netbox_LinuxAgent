import hashlib
import secrets
from datetime import timedelta

from django.conf import settings as django_settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from .version import __version__


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


class Settings(models.Model):
    """One row (pk 1)."""

    language = models.CharField(max_length=2, default="sk", choices=(("sk", "Slovenčina"), ("en", "English")))
    interval = models.PositiveIntegerField(default=60, validators=[MinValueValidator(10), MaxValueValidator(3600)])  # seconds
    inventory_minutes = models.PositiveIntegerField(default=60, validators=[MinValueValidator(5), MaxValueValidator(1440)])

    enroll_token = models.CharField(max_length=64, blank=True, editable=False)  # in the install command; allows only to ask for approval

    class Meta:
        verbose_name = verbose_name_plural = "settings"

    @classmethod
    def get_enroll_token(cls, new=False):
        obj, _ = cls.objects.get_or_create(pk=1)
        if new or not obj.enroll_token:
            obj.enroll_token = secrets.token_urlsafe(24)
            obj.save(update_fields=["enroll_token"])
        return obj.enroll_token

    @classmethod
    def load(cls):
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class Server(models.Model):
    name = models.CharField(max_length=100, unique=True)
    status = models.CharField(max_length=10, default="approved", editable=False)  # pending, approved, rejected
    enabled = models.BooleanField(default=True)
    device = models.OneToOneField("dcim.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="linux_agent")
    virtual_machine = models.OneToOneField("virtualization.VirtualMachine", on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name="linux_agent")
    key_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False)  # the key itself is never stored
    # reported by the agent
    agent_version = models.CharField(max_length=20, blank=True, editable=False)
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

    @classmethod
    def for_key(cls, key):
        """Server of an agent key (any status). The agent makes the key, NetBox stores only its hash."""
        return cls.objects.filter(key_hash=hash_key(key)).first() if key else None

    @property
    def code(self):
        """The same check code as `netbox-linux-agent --code`."""
        return "-".join(self.key_hash[i:i + 4] for i in range(0, 16, 4)) if self.key_hash else ""

    @property
    def same_host(self):
        """For a waiting server: an approved one with the same host name (reinstalled server, new key)."""
        host = self.system.get("hostname")
        return Server.objects.filter(status="approved", system__hostname=host).exclude(pk=self.pk).first() if host else None

    @property
    def agent_old(self):
        return bool(self.agent_version) and self.agent_version != __version__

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

    class Meta:
        ordering = ("name", "arch", "pk")

    def __str__(self):
        return self.name


class Job(models.Model):
    # THE ONLY actions; the agent has the same list (tests compare them)
    ACTIONS = ("refresh", "update_all", "update_security", "update_packages", "update_agent")
    ACTIVE = ("queued", "sent", "running")

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="jobs")
    action = models.CharField(max_length=20)
    packages = models.JSONField(default=list, blank=True)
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
