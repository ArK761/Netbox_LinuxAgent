"""Needs NetBox:  python manage.py test netbox_linux_agent"""
import gzip
import json

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Job, Server, Settings
from .services import clean_inventory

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
        self.srv = Server.objects.create(name="web1")
        self.key = self.srv.new_key()
        self.admin = get_user_model().objects.create_superuser("adm")

    def agent(self, path, data, key=None, status=200):
        r = self.client.post(API + path, gzip.compress(json.dumps(data).encode()), content_type="application/json",
                             headers={"X-Agent-Key": key or self.key, "Content-Encoding": "gzip"})
        self.assertEqual(r.status_code, status, r.content[:300])
        return r.json()


class AgentAPI(Base):
    def test_key(self):
        self.agent("checkin/", {}, key="bad", status=403)
        self.assertEqual(self.client.post(API + "checkin/").status_code, 403)
        Server.objects.create(name="nokey")  # an empty key never matches a server without a key
        self.assertEqual(self.client.post(API + "checkin/", headers={"X-Agent-Key": ""}).status_code, 403)
        Server.objects.filter(pk=self.srv.pk).update(enabled=False)
        self.agent("checkin/", {}, status=403)

    def test_bad_data(self):
        for body in (b"x", b"[]", gzip.compress(b"0" * (31 * 1024 * 1024))):
            r = self.client.post(API + "inventory/", body, content_type="application/json",
                                 headers={"X-Agent-Key": self.key, **({"Content-Encoding": "gzip"} if len(body) > 5 else {})})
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
            self.assertEqual(ans["job"], {"id": job.pk, "action": "update_packages", "packages": ["vim"]})
            self.assertFalse(ans["inventory"])
        other = Server.objects.create(name="other").new_key()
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
        for lang in ("sk", "en"):
            Settings.objects.update_or_create(pk=1, defaults={"language": lang})
            for u in ([self.url(n) for n in ("servers", "packages", "jobs", "settings", "server_add")] + [self.url("packages") + "?q=ssl&updates=1"]
                      + [self.url("server", self.srv.pk), self.url("server_edit", self.srv.pk), self.url("job", job.pk)]
                      + [self.url("server_tab", self.srv.pk, x) for x in ("updates", "packages", "software", "users", "services", "jobs")]):
                r = self.client.get(u)
                self.assertEqual(r.status_code, 200, u)
                self.assertNotIn(b"<script>x</script>", r.content)
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "users")), "eva")
        self.assertNotContains(self.client.get(self.url("server_tab", self.srv.pk, "users")), "daemon")
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "software")), "/opt/netbox")

    def test_add_shows_key_once(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.url("server_add"), {"name": "new", "enabled": "on"}, follow=True)
        key = r.context["new_key"]
        self.assertEqual(Server.for_key(key).name, "new")
        self.assertNotContains(self.client.get(r.request["PATH_INFO"]), key)

    def test_rights(self):
        self.client.force_login(get_user_model().objects.create_user("bob"))
        for u in (self.url("servers"), self.url("server", self.srv.pk), self.url("settings")):
            self.assertEqual(self.client.get(u).status_code, 403)
        for u in (self.url("server_run", self.srv.pk), self.url("server_delete", self.srv.pk), self.url("server_key", self.srv.pk), self.url("servers")):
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
