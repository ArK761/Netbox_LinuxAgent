"""Needs NetBox:  python manage.py test netbox_linux_agent"""
import gzip
import hashlib
import json
import re
import secrets
import time
from unittest import mock

from core.models import ObjectType
from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from ipam.models import IPAddress
from users.models import ObjectPermission
from virtualization.models import VirtualMachine, VMInterface

from . import accounts, agent_file
from .models import AuditEvent, Job, Server, Settings, hash_key
from .services import clean_inventory
from .version import __version__

API = "/api/plugins/linux-agent/agent/"
INV = {
    "system": {"hostname": "web1", "os": "Debian 13", "disks": [{"mount": "/", "total": 1000, "pct": 90}], "ips": ["eth0 192.0.2.1/24"]},
    "packages": [{"name": "openssl", "version": "1", "arch": "amd64", "new": "2", "security": True}, {"name": "vim", "version": "1", "new": "2"},
                 {"name": "bash", "version": "5", "new": "", "security": True}],
    "software": [{"kind": "dir", "name": "netbox", "version": "4.7.7", "path": "/opt/netbox", "owner": "root", "info": "<script>x</script>"}],
    "users": [{"name": "root", "uid": 0, "level": "root", "human": True, "login": True, "groups": ["root"]},
              {"name": "eva", "uid": 1000, "level": "admin", "human": True, "login": True, "groups": ["sudo"], "sudo": ["(ALL : ALL) ALL"]},
              {"name": "daemon", "uid": 1, "level": "user", "human": False}],
    "services": [{"name": "ssh.service", "state": "running"}], "ports": [{"proto": "tcp", "addr": "*", "port": "22", "process": "sshd"}],
    "reboot_required": True, "repo_error": "",
}


class Base(TestCase):
    def setUp(self):
        self.srv, self.key = self.make("web1")
        self.admin = get_user_model().objects.create_superuser("adm")

    @staticmethod
    def make(name, **kw):
        key = secrets.token_urlsafe(32)
        return Server.objects.create(name=name, key_hash=hash_key(key), **kw), key

    def agent(self, path, data, key=None, status=200, extra=None):
        r = self.client.post(API + path, gzip.compress(json.dumps(data).encode()), content_type="application/json",
                             headers={"Authorization": "Token " + (key or self.key), "Content-Encoding": "gzip", **(extra or {})})
        self.assertEqual(r.status_code, status, r.content[:300])
        return r.json()


class AgentAPI(Base):
    def test_dist_upgrade(self):
        run = reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk])
        updates = reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "updates"])
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(run, {"action": "dist_check"}).status_code, 404)  # not known to be apt
        self.agent("inventory/", {**INV, "system": {**INV["system"], "manager": "apt"}})
        self.agent("checkin/", {"version": __version__})
        self.assertContains(self.client.get(updates), "dist_check")
        self.client.post(run, {"action": "dist_upgrade"})
        self.assertFalse(Job.objects.exists())  # never without a check
        self.client.post(run, {"action": "dist_check"})
        pk = self.agent("checkin/", {"version": __version__})["job"]["id"]
        self.client.post(run, {"action": "dist_upgrade", "check": pk})
        self.assertEqual(Job.objects.count(), 1)  # the check is not finished
        self.agent(f"job/{pk}/", {"status": "ok", "output": "REMOVING (1): old<b>", "removes": ["old<b>"]})
        page = self.client.get(reverse("plugins:netbox_linux_agent:job", args=[pk]))
        self.assertContains(page, 'value="dist_upgrade"')
        self.assertNotContains(page, "old<b>")
        self.client.post(run, {"action": "dist_upgrade", "check": pk, "package": ["bash"]})
        job = self.agent("checkin/", {"version": __version__})["job"]
        self.assertEqual((job["action"], job["packages"]), ("dist_upgrade", ["old<b>"]))
        self.agent(f"job/{job['id']}/", {"status": "ok", "removes": ["x"]})
        self.assertEqual(Job.objects.get(pk=job["id"]).packages, ["old<b>"])
        self.client.post(run, {"action": "dist_upgrade", "check": pk})
        self.assertEqual(Job.objects.count(), 2)  # one check = one run

    def test_reboot_only_when_needed(self):
        run = reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk])
        self.client.force_login(self.admin)
        self.agent("checkin/", {"version": __version__})
        self.agent("inventory/", {**INV, "reboot_required": False})
        self.assertNotContains(self.client.get(self.srv.get_absolute_url()), 'value="reboot"')
        self.client.post(run, {"action": "reboot"})
        self.assertFalse(Job.objects.exists())
        self.agent("inventory/", INV)
        self.assertContains(self.client.get(self.srv.get_absolute_url()), 'value="reboot"')
        self.client.post(run, {"action": "reboot"})
        self.assertEqual(self.agent("checkin/", {"version": __version__})["job"]["action"], "reboot")
        # until the server is back nothing can be clicked again
        job = Job.objects.get()
        self.agent(f"job/{job.pk}/", {"status": "running"})
        page = self.client.get(self.srv.get_absolute_url())
        self.assertContains(page, "spinner-border")
        self.assertContains(page, "alert-warning")
        self.assertNotContains(page, 'value="reboot"')
        self.client.post(run, {"action": "reboot"})
        self.assertEqual(Job.objects.count(), 1)
        self.agent("inventory/", {**INV, "reboot_required": False})
        self.agent(f"job/{job.pk}/", {"status": "ok"})
        page = self.client.get(self.srv.get_absolute_url())
        self.assertNotContains(page, "spinner-border")
        self.assertNotContains(page, 'value="reboot"')

    def test_fetch_newer_agent(self):
        source = agent_file.bundled().decode()
        new = source.replace(f'VERSION = "{__version__}"', 'VERSION = "99.0.0"', 1)
        url, servers = reverse("plugins:netbox_linux_agent:agent_fetch"), reverse("plugins:netbox_linux_agent:servers")

        def fetch(tag, text):
            def get(url, **kw):
                self.assertTrue(url.startswith("https://"))
                return mock.Mock(status_code=200, content=text.encode(), json=lambda: {"tag_name": tag})
            with mock.patch("requests.get", get):
                self.assertRedirects(self.client.post(url), servers)
            return Settings.load().agent_available

        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.agent("checkin/", {"version": __version__, "allow_self_update": True})
        self.assertEqual(self.client.get(url).status_code, 405)
        for tag, text in ((__version__, new), ("99.0.0", source), ("99.0.0", new + "\n((("), ("../x", new), ("0.0.1", new),
                          ("99.0.0", re.sub('MIN_PLUGIN = "[^"]+"', 'MIN_PLUGIN = "99.0.0"', new)), ("99.0.0", new.replace("MIN_PLUGIN", "X"))):
            self.assertEqual(fetch(tag, text), __version__)
        self.assertEqual(fetch("99.0.0", new), "99.0.0")
        self.assertContains(self.client.get(self.srv.get_absolute_url()), 'value="update_agent"')
        self.assertContains(self.client.get(servers), "99.0.0")
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:install")), "/99.0.0/agent/install.sh")
        self.assertFalse(Job.objects.exists())  # nothing is sent by itself
        self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]), {"action": "update_agent"})
        job = self.agent("checkin/", {"version": __version__, "allow_self_update": True})["job"]
        self.assertEqual(job["sha256"], hashlib.sha256(new.encode()).hexdigest())
        raw = self.client.post(API + "self/", headers={"Authorization": "Token " + self.key}).content
        self.assertEqual(raw, new.encode())
        # saving the settings keeps it
        self.client.post(reverse("plugins:netbox_linux_agent:settings"), {"language": "sk", "interval": 30, "inventory_minutes": 60})
        self.assertEqual(agent_file.agent_script()[0], new.encode())

    def test_held_package(self):
        held = {"name": "filebeat", "version": "8.1", "arch": "amd64", "new": "", "held": True, "held_new": "8.2"}
        self.agent("inventory/", {**INV, "packages": [held, {"name": "apparmor", "version": "", "held": True}]})
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.n_updates, self.srv.n_security, self.srv.n_packages, self.srv.n_held), (0, 0, 1, 2))
        self.client.force_login(self.admin)
        page = self.client.get(reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "updates"]))
        self.assertContains(page, "filebeat")
        self.assertContains(page, "8.2")
        self.assertContains(page, "apparmor")
        self.assertContains(page, "nie je nainštalovaný")
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:servers")), "2 hold")
        self.assertNotContains(self.client.get(reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "packages"])), "apparmor")
        self.assertNotContains(page, 'value="filebeat"')  # cannot be ticked
        self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]), {"action": "update_packages", "package": ["filebeat"]})
        self.assertFalse(Job.objects.exists())

    def test_link_to_netbox(self):
        self.agent("inventory/", INV)
        self.srv.refresh_from_db()
        self.assertIsNone(self.srv.virtual_machine)  # nothing in NetBox
        site = Site.objects.create(name="ls", slug="ls")
        other = VirtualMachine.objects.create(name="other", site=site)
        port = VMInterface.objects.create(virtual_machine=other, name="eth0")
        IPAddress.objects.create(address="192.0.2.1/24", assigned_object=port)
        self.agent("inventory/", INV)
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.virtual_machine, other)  # by its IP
        vm = VirtualMachine.objects.create(name="WEB1.example.org", site=site)
        self.agent("inventory/", INV)
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.virtual_machine, other)  # a link is never changed
        Server.objects.filter(pk=self.srv.pk).update(virtual_machine=None)
        self.agent("inventory/", INV)
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.virtual_machine, vm)  # the name goes first
        two, key = self.make("two")
        self.agent("inventory/", INV, key=key)
        two.refresh_from_db()
        self.assertIsNone(two.virtual_machine)  # taken already
        VirtualMachine.objects.create(name="web1", site=site)
        Server.objects.filter(pk=self.srv.pk).update(virtual_machine=None)
        self.agent("inventory/", INV)
        self.srv.refresh_from_db()
        self.assertIsNone(self.srv.virtual_machine)  # two with the same name: no guess

    def test_key(self):
        self.agent("checkin/", {}, key="bad", status=403)
        self.assertEqual(self.client.post(API + "checkin/").status_code, 403)
        Server.objects.create(name="nokey")  # an empty key never matches a server without a key
        self.assertEqual(self.client.post(API + "checkin/", headers={"X-Agent-Key": ""}).status_code, 403)
        self.assertEqual(self.client.post(API + "checkin/", headers={"Authorization": "Token "}).status_code, 403)
        Server.objects.filter(pk=self.srv.pk).update(enabled=False)
        self.agent("checkin/", {}, status=403)

    def test_enroll_approve_token(self):
        servers = reverse("plugins:netbox_linux_agent:servers")
        tmp, m1, m2 = secrets.token_urlsafe(32), {"X-Agent-Machine": "a" * 32}, {"X-Agent-Machine": "b" * 32}
        self.agent("enroll/", {}, key="short", status=400)
        for _ in range(2):
            self.assertEqual(self.agent("enroll/", {"hostname": "new<b>1", "os": "Debian 13"}, key=tmp, extra=m1)["reason"], "pending")
        srv = Server.objects.get(status="pending")
        self.assertEqual((srv.name, srv.next_key), ("newb1", ""))
        for path in ("checkin/", "inventory/", "self/", ""):
            self.assertEqual(self.agent(path, INV, key=tmp, extra=m1, status=403)["reason"], "pending")  # nothing before the approval
        self.assertEqual(srv.packages.count(), 0)
        url = reverse("plugins:netbox_linux_agent:server_approve", args=[srv.pk])
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertEqual(self.client.post(url, {"do": "approve"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(servers), "newb1")
        self.client.post(url, {"do": "reject"})
        self.assertEqual(self.agent("checkin/", {}, key=tmp, extra=m1, status=403)["reason"], "rejected")
        self.client.post(url, {"do": "approve"})
        # NetBox made the token, the agent downloads it; the temporary key ends
        first = self.agent("checkin/", {}, key=tmp, extra=m1)["token"]
        self.assertIsNone(self.agent("checkin/", {}, key=first, extra=m1)["token"])
        self.agent("checkin/", {}, key=tmp, extra=m1, status=403)
        srv.refresh_from_db()
        self.assertEqual((srv.next_key, srv.key_hash), ("", hash_key(first)))
        for other in (m2, {}):
            self.assertEqual(self.agent("checkin/", {}, key=first, extra=other, status=403)["reason"], "machine")
        self.assertEqual(self.client.post(url, {"do": "reject"}).status_code, 404)  # approved already
        # new token
        self.client.post(reverse("plugins:netbox_linux_agent:server_token", args=[srv.pk]))
        second = self.agent("checkin/", {}, key=first, extra=m1)["token"]
        self.assertNotIn(second, (None, first))
        self.assertNotContains(self.client.get(srv.get_absolute_url()), second)
        self.agent("checkin/", {}, key=second, extra=m1)
        self.agent("checkin/", {}, key=first, extra=m1, status=403)

    def test_reinstalled_server(self):
        self.agent("inventory/", INV)
        tmp = secrets.token_urlsafe(32)
        self.agent("enroll/", {"hostname": "web1"}, key=tmp)
        new = Server.objects.get(name="web1-2")
        self.client.force_login(self.admin)
        self.client.post(reverse("plugins:netbox_linux_agent:server_approve", args=[new.pk]), {"do": "replace"})
        self.agent("checkin/", {}, status=403)
        self.assertTrue(self.agent("checkin/", {}, key=tmp)["token"])
        self.assertEqual(Server.objects.get().pk, self.srv.pk)

    def test_queue_is_limited(self):
        Server.objects.bulk_create([Server(name=f"x{i}", status="pending", key_hash=str(i)) for i in range(100)])
        self.assertIn("too many", self.agent("enroll/", {"hostname": "y"}, key=secrets.token_urlsafe(32))["reason"])

    def test_agent_update(self):
        self.client.force_login(self.admin)
        run = reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk])
        self.agent("checkin/", {"version": "0.1.0"})
        self.client.post(run, {"action": "update_agent"})
        self.assertEqual(Job.objects.count(), 0)  # an agent that does not know it
        self.agent("checkin/", {"version": "0.1.9", "allow_self_update": True})
        self.client.post(run, {"action": "update_agent"})
        job = self.agent("checkin/", {"allow_self_update": True})["job"]
        r = self.client.post(API + "self/", headers={"Authorization": "Token " + self.key})
        self.assertEqual(hashlib.sha256(r.content).hexdigest(), job["sha256"])

    def test_bad_data(self):
        for body in (b"x", b"[]", gzip.compress(b"0" * (31 * 1024 * 1024))):
            r = self.client.post(API + "inventory/", body, content_type="application/json",
                                 headers={"Authorization": "Token " + self.key, **({"Content-Encoding": "gzip"} if len(body) > 5 else {})})
            self.assertEqual(r.status_code, 400)
        self.agent("inventory/", {"system": 1, "packages": [1, {}], "users": [{"level": []}], "software": {}, "ports": None})
        clean_inventory({"users": [{"uid": 1e400, "groups": "x"}], "system": {"disks": [{"pct": "a"}]}})

    def test_flow(self):
        self.assertTrue(self.agent("checkin/", {"version": "0.1.0"})["inventory"])
        self.agent("inventory/", INV)
        self.agent("inventory/", INV)
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.n_packages, self.srv.n_updates, self.srv.n_security), (3, 2, 1))
        self.assertTrue(self.srv.online)
        self.client.force_login(self.admin)
        run = reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk])
        self.client.post(run, {"action": "update_packages", "package": ["vim", "bash", "evil"]})
        job = Job.objects.get()
        self.assertEqual(job.packages, ["vim"])  # only packages with an update
        self.client.post(run, {"action": "update_all"})
        self.assertEqual(Job.objects.count(), 1)  # one active job per server
        for _ in range(2):  # offered again until the result
            ans = self.agent("checkin/", {})
            self.assertEqual(ans["job"], {"id": job.pk, "action": "update_packages", "packages": ["vim"], "params": {}})
            self.assertFalse(ans["inventory"])
        other = self.make("other")[1]
        self.assertFalse(self.agent(f"job/{job.pk}/", {"status": "ok"}, key=other)["saved"])
        self.agent(f"job/{job.pk}/", {"status": "running", "output": "a"})
        self.assertTrue(self.agent(f"job/{job.pk}/", {"status": "ok", "output": "done"})["saved"])
        self.assertFalse(self.agent(f"job/{job.pk}/", {"status": "failed", "output": "x"})["saved"])
        self.assertIsNone(self.agent("checkin/", {"allow_updates": False})["job"])
        self.client.post(run, {"action": "update_all"})
        self.assertEqual(Job.objects.count(), 1)  # the server forbids updates


class Pages(Base):
    def url(self, name, *args):
        return reverse(f"plugins:netbox_linux_agent:{name}", args=args)

    def test_all_pages(self):
        self.agent("inventory/", INV)
        job = Job.objects.create(server=self.srv, action="refresh", output="<b>x</b>")
        self.client.force_login(self.admin)
        for status in ("pending", "rejected"):
            Server.objects.create(name=status, status=status, system={"hostname": "web1", "os": "<script>x</script>"})
        for lang in ("sk", "en"):
            Settings.objects.update_or_create(pk=1, defaults={"language": lang})
            for u in ([self.url(n) for n in ("servers", "packages", "jobs", "settings", "install")] + [self.url("packages") + "?q=ssl&updates=1"]
                      + [self.url("server", self.srv.pk), self.url("server_edit", self.srv.pk), self.url("job", job.pk)]
                      + [self.url("server_tab", self.srv.pk, x) for x in ("updates", "packages", "software", "users", "services", "jobs")]):
                r = self.client.get(u)
                self.assertEqual(r.status_code, 200, u)
                self.assertNotIn(b"<script>x</script>", r.content)
                self.assertContains(r, f"Linux Agent v{__version__}", 1)
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "users")), "eva")
        self.assertNotContains(self.client.get(self.url("server_tab", self.srv.pk, "users")), "daemon")
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "software")), "/opt/netbox")

    def test_rights(self):
        self.client.force_login(get_user_model().objects.create_user("bob"))
        for u in (self.url("servers"), self.url("server", self.srv.pk), self.url("settings")):
            self.assertEqual(self.client.get(u).status_code, 403)
        for u in (self.url("server_run", self.srv.pk), self.url("server_delete", self.srv.pk), self.url("server_token", self.srv.pk), self.url("server_approve", self.srv.pk), self.url("servers")):
            self.assertEqual(self.client.post(u, {"action": "update_all", "pk": self.srv.pk}).status_code, 403)
        self.assertEqual(Job.objects.count(), 0)

    def test_device_panel(self):
        m = Manufacturer.objects.create(name="m", slug="m")
        dev = Device.objects.create(name="d1", site=Site.objects.create(name="s", slug="s"), role=DeviceRole.objects.create(name="r", slug="r"),
                                    device_type=DeviceType.objects.create(manufacturer=m, model="t", slug="t"))
        self.srv.device = dev
        self.srv.save()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(dev.get_absolute_url()), self.srv.get_absolute_url())
        dev.delete()
        self.srv.refresh_from_db()
        self.assertIsNone(self.srv.device)


KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f eva@pc"


class Accounts(Base):
    def setUp(self):
        super().setUp()
        self.users = [{"name": n, "uid": uid, "level": lv, "human": True, "local": True, "login": True, "disabled": False, "keys": [], "groups": [], "sudo": [], "password": "set"}
                      for n, uid, lv in (("root", 0, "root"), ("eva", 1000, "admin"))]
        self.users[1]["keys"] = [{"type": "ssh-rsa", "fp": "SHA256:abc", "comment": "eva@old", "bits": 1024}]
        self.agent("inventory/", {**INV, "users": self.users})
        Server.objects.filter(pk=self.srv.pk).update(allow_accounts=True, accounts_on=True)
        self.add = reverse("plugins:netbox_linux_agent:account", args=["key_add"])
        self.target = f"{self.srv.pk}:eva"

    def on(self):
        Settings.objects.update_or_create(pk=1, defaults={"pin_integration": True, "accounts_enabled": True, "language": "en"})
        self.enterContext(mock.patch("netbox_linux_agent.accounts.gate", return_value=None))
        self.enterContext(mock.patch("netbox_linux_agent.accounts.entry_gate", return_value=None))

    def test_off_and_without_pin(self):
        self.client.force_login(self.admin)
        self.client.post(self.add, {"target": self.target, "key": KEY})
        self.assertEqual(Job.objects.count(), 0)  # switched off
        Settings.objects.update_or_create(pk=1, defaults={"pin_integration": True, "accounts_enabled": True})
        r = self.client.post(self.add, {"target": self.target, "key": KEY})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/user-pin/", r.url)
        self.assertEqual(Job.objects.count(), 0)  # no PIN, no change

    def test_pin_once(self):
        """The PIN is asked once, not again every few minutes, and never the short administrative window."""
        from netbox_user_pin import service
        pin = service.get_settings()
        pin.require_2fa_admin = False
        pin.save()
        service.set_pin(self.admin, "739164")
        Settings.objects.update_or_create(pk=1, defaults={"pin_integration": True, "accounts_enabled": True})
        self.client.force_login(self.admin)
        r = self.client.get(self.add)
        self.assertIn("/unlock/", r.url)
        self.assertRedirects(self.client.post(r.url, {"pin": "739164", "next": self.add, "scope": "area-netbox_linux_agent"}), self.add)
        for minutes in (8, 16, 24):  # working all the time
            with mock.patch("netbox_user_pin.service.time.time", return_value=time.time() + minutes * 60):
                for name in ("keys", "audit", "servers", "account_switch"):
                    self.assertEqual(self.client.get(reverse(f"plugins:netbox_linux_agent:{name}")).status_code, 200, (name, minutes))
                self.client.post(self.add, {"target": self.target, "key": KEY})
        self.assertEqual(Job.objects.count(), 1)
        with mock.patch("netbox_user_pin.service.time.time", return_value=time.time() + 3 * 3600):  # away for hours
            self.assertIn("/unlock/", self.client.post(self.add, {"target": self.target, "key": KEY}).url)

    def test_only_administrator(self):
        self.on()
        Job.objects.create(server=self.srv, action="user_lock", params={"user": "eva"})
        bob = get_user_model().objects.create_user("bob")
        perm = ObjectPermission.objects.create(name="p", actions=["view", "add", "change", "delete"])
        perm.object_types.set(ObjectType.objects.filter(app_label="netbox_linux_agent"))
        perm.users.add(bob)
        self.client.force_login(bob)
        for u in (self.add, reverse("plugins:netbox_linux_agent:keys"), reverse("plugins:netbox_linux_agent:audit")):
            self.assertEqual(self.client.get(u).status_code, 403)
        self.assertEqual(self.client.post(self.add, {"target": self.target, "key": KEY}).status_code, 403)
        self.assertEqual(self.client.get(reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "users"])).status_code, 404)
        self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]), {"action": "user_lock"})
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(list(Job.seen_by(bob)), [])

    def test_actions(self):
        self.on()
        self.client.force_login(self.admin)
        for bad in ("", "x", "-----BEGIN OPENSSH PRIVATE KEY-----", KEY + "\n" + KEY, 'command="id" ' + KEY):
            self.client.post(self.add, {"target": self.target, "key": bad})
        self.client.post(self.add, {"target": f"{self.srv.pk}:nobody", "key": KEY})
        self.client.post(self.add, {"key": KEY})
        self.assertEqual(Job.objects.count(), 0)
        self.client.post(self.add, {"target": self.target, "key": KEY + "\n"})
        job = Job.objects.get()
        self.assertEqual((job.action, job.params), ("key_add", {"user": "eva", "key": KEY}))
        self.assertEqual(self.agent("checkin/", {})["job"]["params"], job.params)
        self.agent(f"job/{job.pk}/", {"status": "ok", "output": "eva: the key was added"})
        lock = reverse("plugins:netbox_linux_agent:account", args=["user_lock"])
        self.client.post(lock, {"target": f"{self.srv.pk}:root"})
        self.assertEqual(Job.objects.count(), 1)  # never root
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:keys")), "SHA256:abc")
        for page in (reverse("plugins:netbox_linux_agent:keys"), reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "users"])):
            self.assertContains(self.client.get(page), "RSA 1024 bit")
        self.assertEqual([accounts.key_strength({"type": x, "bits": n}) for x, n in (("ssh-dss", 1024), ("ssh-rsa", 1024), ("ssh-rsa", 2048), ("ssh-rsa", 4096), ("ssh-ed25519", 0))], [0, 0, 1, 2, 2])
        self.assertEqual(self.client.get(self.add).status_code, 200)
        r = self.client.get(reverse("plugins:netbox_linux_agent:audit"))
        self.assertContains(r, "the key was added")
        self.assertContains(r, self.admin.username)

    def test_pause(self):
        self.on()
        self.client.force_login(self.admin)
        url = lambda x: reverse("plugins:netbox_linux_agent:account", args=[x]) + "?fp=SHA256:abc"  # noqa: E731
        self.client.post(url("key_pause"), {"target": self.target})
        self.assertEqual(Job.objects.count(), 0)  # the agent is too old for it
        keys = self.users[1]["keys"][0]
        for paused, action, other in ((False, "key_pause", "key_resume"), (True, "key_resume", "key_pause")):
            keys["paused"] = paused
            self.agent("inventory/", {**INV, "users": self.users})
            r = self.client.get(reverse("plugins:netbox_linux_agent:keys"))
            self.assertContains(r, f"accounts/{action}/")
            self.assertNotContains(r, f"accounts/{other}/")
            self.client.post(url(other), {"target": self.target})
            self.client.post(url(action), {"target": self.target})
            job = Job.objects.latest("pk")
            self.assertEqual((job.action, job.params), (action, {"user": "eva", "fp": "SHA256:abc"}))
            self.agent("checkin/", {"allow_accounts": True})
            self.agent(f"job/{job.pk}/", {"status": "ok", "output": "x"})
        self.assertEqual(Job.objects.count(), 2)
        self.assertTrue(AuditEvent.objects.filter(code="seen_key_paused").exists())

    def test_switch_of_servers(self):
        self.on()
        url = reverse("plugins:netbox_linux_agent:account_switch")
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertEqual(self.client.post(url, {"shown": self.srv.pk}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), "checked")
        self.client.post(url, {})  # not shown on the page = not touched
        self.srv.refresh_from_db()
        self.assertTrue(self.srv.accounts_on)
        self.client.post(url, {"shown": self.srv.pk})
        self.client.post(self.add, {"target": self.target, "key": KEY})
        self.assertEqual(Job.objects.count(), 0)
        self.client.post(url, {"shown": self.srv.pk, "pk": self.srv.pk})
        self.client.post(self.add, {"target": self.target, "key": KEY})
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(list(AuditEvent.objects.filter(code__startswith="accounts_").values_list("code", flat=True)), ["accounts_on", "accounts_off"])

    def test_changes_on_server_are_logged(self):
        self.users[1].update(level="user", keys=[{"type": "ssh-ed25519", "fp": "SHA256:new", "comment": "x", "bits": 0}], disabled=True)
        self.agent("inventory/", {**INV, "users": self.users + [{**self.users[0], "name": "mallory", "uid": 0}]})
        codes = set(AuditEvent.objects.values_list("code", flat=True))
        self.assertLessEqual({"seen_user_new", "seen_rights", "seen_locked", "seen_key_new", "seen_key_gone"}, codes)
        n = AuditEvent.objects.count()
        self.agent("inventory/", {**INV, "users": self.users + [{**self.users[0], "name": "mallory", "uid": 0}]})
        self.assertEqual(AuditEvent.objects.count(), n)

    def test_integration_switch(self):
        self.client.force_login(self.admin)
        url, data = reverse("plugins:netbox_linux_agent:settings"), {"language": "en", "interval": 60, "inventory_minutes": 60}
        self.client.post(url, {**data, "accounts_enabled": "on"})
        self.assertFalse(Settings.load().accounts_enabled)  # not without the integration
        r = self.client.post(url, {**data, "pin_integration": "on"})
        self.assertIn("/user-pin/", r.url)
        self.assertFalse(Settings.load().pin_integration)  # not without the PIN
        with mock.patch("netbox_linux_agent.accounts.gate", return_value=None):
            self.client.post(url, {**data, "pin_integration": "on", "accounts_enabled": "on"})
        self.assertTrue(Settings.load().pin_integration)
        r = self.client.get(reverse("plugins:netbox_linux_agent:servers"))
        self.assertIn("/user-pin/", r.url)  # every page needs the PIN
        self.agent("checkin/", {})  # agents go on
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertNotContains(self.client.get(reverse("plugins:netbox_linux_agent:servers"), follow=True), "web1", status_code=403)
