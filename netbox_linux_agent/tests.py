"""Needs NetBox:  python manage.py test netbox_linux_agent"""
import base64
import datetime
import gzip
import hashlib
import json
import re
import secrets
import time
from datetime import timedelta
from zoneinfo import ZoneInfo
from urllib.parse import quote
from pathlib import Path
from unittest import mock

from core.models import ObjectType
from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from ipam.models import IPAddress
from tenancy.models import Contact, ContactGroup, Tenant
from users.models import ObjectPermission
from virtualization.models import VirtualMachine, VMInterface

from . import accounts, agent_file, backups, companies, envelope, logins, mailer, persons, rootpw, times, views
from .models import AccessTime, AccountBackup, AccountOwner, AuditEvent, Caretaker, Company, CompanyAccount, Job, KeyOwner, Person, RootPassword, Server, Settings, hash_key, Source
from .services import clean_inventory
from .version import __version__, bundled_agent

SEND = mailer.send  # the real one, most tests replace it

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
        if path == "checkin/":  # the right agent, when the test does not say otherwise
            data = {"sha256": agent_file.agent_script()[1], **data}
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
        self.assertContains(page, "Reštartuje sa")
        self.assertEqual(self.client.get(reverse("plugins:netbox_linux_agent:live") + f"?server={self.srv.pk}").json()["jobs"][0]["state"], "server sa reštartuje")
        self.assertNotContains(page, 'value="reboot"')
        self.client.post(run, {"action": "reboot"})
        self.assertEqual(Job.objects.count(), 1)
        self.agent(f"job/{job.pk}/", {"status": "ok"})  # the first thing after the boot, the list of packages comes later (owner, 0.9.37)
        page = self.client.get(self.srv.get_absolute_url())
        self.assertNotContains(page, "Reštartuje sa")
        self.assertNotContains(page, 'value="reboot"')

    def test_fetch_newer_agent(self):
        source = agent_file.bundled().decode()
        new = source.replace(f'VERSION = "{bundled_agent()}"', 'VERSION = "99.0.0"', 1)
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
            self.assertEqual(fetch(tag, text), bundled_agent())
        for version, old in ((bundled_agent(), False), (__version__, False), ("0.8.1", True)):  # a new plugin alone makes no agent old
            Server.objects.update(agent_version=version)
            self.assertEqual(Server.objects.get(pk=self.srv.pk).agent_old, old)
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:install")), f"/{__version__}/agent/install.sh")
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
        def tab(name):  # noqa: E306
            return self.client.get(reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, name]))
        self.assertContains(tab("overview"), "apparmor, filebeat")
        self.assertContains(tab("services"), "2 hold")  # on the tab Updates, seen from every tab
        self.assertContains(tab("packages"), "apparmor")
        self.assertContains(tab("packages"), "nie je nainštalovaný", 1)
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
        replace = reverse("plugins:netbox_linux_agent:server_approve", args=[new.pk]), {"do": "replace", "old": self.srv.pk}
        self.client.post(*replace)
        self.agent("checkin/", {})  # the real server still reports: nobody takes its place
        self.assertEqual(AuditEvent.objects.get(code="server_refused").ok, False)
        Server.objects.filter(pk=self.srv.pk).update(last_seen=timezone.now() - timedelta(minutes=10))
        self.client.post(*replace)
        self.agent("checkin/", {}, status=403)
        self.assertTrue(self.agent("checkin/", {}, key=tmp)["token"])
        self.assertEqual(Server.objects.get().pk, self.srv.pk)

    def test_queue_is_limited(self):
        Server.objects.bulk_create([Server(name=f"x{i}", status="pending", key_hash=str(i)) for i in range(100)])
        self.assertIn("too many", self.agent("enroll/", {"hostname": "y"}, key=secrets.token_urlsafe(32))["reason"])

    def test_installer(self):
        """The first part (install.sh) gets the token and the fingerprint of the whole agent only after the approval, then it downloads it."""
        tmp, m1 = secrets.token_urlsafe(32), {"X-Agent-Machine": "a" * 32}
        ask = lambda key=tmp, extra=m1, **data: self.agent("enroll/", {"hostname": "n1", "os": "Debian 13", **data}, key=key, extra=extra)  # noqa: E731
        self.assertEqual(ask(), {"reason": "pending"})
        srv = Server.objects.get(name="n1")
        Server.objects.filter(pk=srv.pk).update(last_seen=timezone.now() - timedelta(hours=23))
        ask()
        srv.refresh_from_db()
        self.assertTrue(srv.online)  # it waits on
        self.client.force_login(self.admin)
        self.client.post(reverse("plugins:netbox_linux_agent:server_approve", args=[srv.pk]), {"do": "approve"})
        self.assertContains(self.client.get(srv.get_absolute_url()), "trvá to asi minútu")
        self.assertEqual(ask(extra={"X-Agent-Machine": "b" * 32}), {"reason": "machine"})  # the key alone is not enough
        got = ask(problem="python cannot <b>be</b> installed")
        self.assertContains(self.client.get(srv.get_absolute_url()), "python cannot bbe/b installed")
        self.assertEqual(got["sha256"], agent_file.agent_script()[1])
        self.assertEqual(ask(key=got["token"])["token"], None)  # the token is in use
        self.agent("checkin/", {}, key=tmp, extra=m1, status=403)
        r = self.client.post(API + "self/", headers={"Authorization": "Token " + got["token"], **m1})
        self.assertEqual(hashlib.sha256(r.content).hexdigest(), got["sha256"])

    def test_agent_guards_itself(self):
        """A changed file of the agent: audit, one mail to the chosen people, a warning at the server. An update from NetBox is no alarm."""
        boss = get_user_model().objects.create_user("boss", email="boss@firma.sk", is_superuser=True)
        Settings.load().save()
        Settings.load().mail_admins.add(boss)
        page, close = self.srv.get_absolute_url(), reverse("plugins:netbox_linux_agent:alarm", args=[self.srv.pk])
        self.client.force_login(self.admin)

        def contact(**data):
            return self.agent("checkin/", {"version": __version__, "allow_self_update": True, **data})

        def rows():
            return AuditEvent.objects.filter(code="seen_agent_changed")

        with mock.patch.object(mailer, "send") as send:
            contact(sha256="", version="0.9.31")  # an old agent does not know it
            contact()
            self.assertFalse(rows().exists())
            self.assertTrue(contact(guard={"n": 2, "what": "changed", "back": True, "who": ["eva 192.0.2.5"]})["guard"])
            self.assertIn("eva 192.0.2.5", rows().get().detail)
            self.assertContains(self.client.get(page), "Správny agent je späť")
            contact(guard={"n": 1, "what": "deleted", "who": "x"})
            self.assertEqual((rows().count(), send.call_count, send.call_args[0][0]), (2, 1, "boss@firma.sk"))  # one mail until it is closed
            self.client.post(close)
            self.assertNotContains(self.client.get(page), "Niekto zmenil")
            for bad in ("e" * 64, "e" * 64, ""):  # another agent runs there, or it says nothing about itself
                contact(sha256=bad)
            self.assertEqual((rows().count(), send.call_count), (3, 2))
            self.client.post(close)  # not before it is right again
            self.assertContains(self.client.get(page), "NEOPRAVENÉ")
            contact()
            self.assertContains(self.client.get(page), "Vybavené, skryť")
            self.client.post(close)
            with mock.patch("netbox_linux_agent.agent_file.agent_script", return_value=(b"new", "f" * 64)):
                contact(sha256=self.given())  # a newer plugin, the agent is still the one from before
            self.assertEqual(rows().count(), 3)

    def test_only_the_last_agent_is_right(self):
        """Right is the last agent NetBox gave (owner, 0.9.78). Another one: nothing is saved, nothing is sent but the right one, then the server is compared."""
        from . import snapshot
        from .models import ServerSnapshot

        good, older, load = agent_file.agent_script()[1], "a" * 64, lambda: Server.objects.get(pk=self.srv.pk)  # noqa: E731
        page, close = self.srv.get_absolute_url(), reverse("plugins:netbox_linux_agent:alarm", args=[self.srv.pk])
        self.client.force_login(self.admin)

        def contact(sha=good, version=__version__, **data):
            return self.agent("checkin/", {"version": version, "sha256": sha, **data})

        # an update that fails is no alarm: both are right until the new one was seen running
        Server.objects.update(agent_shas=[older])
        contact(older, "0.9.77")
        self.client.post(API + "self/", headers={"Authorization": "Token " + self.key})
        contact(older, "0.9.77")
        self.assertEqual((load().agent_wrong, load().agent_shas), (False, [older, good]))
        contact()
        self.assertEqual((load().agent_wrong, load().agent_shas, load().agent_sha), (False, [good], good))
        # the good state
        user = {"name": "eva", "uid": 1000, "shell": "/bin/bash", "groups": ["eva"], "sudo": [], "password": "set", "level": "user", "human": True, "keys": [{"type": "ssh-ed25519", "fp": "SHA256:a", "comment": "eva"}]}
        inv = {**INV, "users": [user], "software": [{"kind": "dir", "name": "app", "version": "1", "path": "/opt/app"}], "services": [{"name": "app.service", "state": "running"}], "ports": [{"proto": "tcp", "addr": "*", "port": "22", "process": "sshd"}]}
        prints = {"files": {"/opt/app/run": ["1", "run", ""], "/etc/sudoers": ["1", "login", "sudo"], "/usr/bin/vim": ["1", "core", "vim"]}, "pw": {"eva": "1"}, "units": {"app.service": "enabled"}, "setuid": {"/usr/bin/su": "4755 root:root"}, "verify": {}}
        self.agent("inventory/", inv)
        self.agent("prints/", {**prints, "digest": "d1"})
        self.assertEqual(contact()["prints"], {"digest": "d1", "ask": ""})
        at, wait = load().last_inventory, Job.objects.create(server=self.srv, action="refresh", status="running")
        # the one from before, the right version number with another file, and an old one that does not say what it is
        job = contact(older, "0.9.77")
        self.assertEqual(set(job), {"interval", "inventory", "guard", "job"})
        self.assertEqual((job["job"]["action"], job["job"]["sha256"]), ("update_agent", good))
        wait.refresh_from_db()
        self.assertEqual(wait.status, "failed")
        for sha, version in ((older, __version__), ("", "0.9.10"), ("", "")):
            self.assertEqual(set(contact(sha, version)), {"interval", "inventory", "guard", "job"})
        self.assertEqual((load().agent_version, Job.objects.filter(action="update_agent").count()), (__version__, 1))
        Server.objects.update(accounts_on=True, allow_accounts=True)
        bad = {**inv, "users": [{**user, "name": "evil"}], "packages": []}
        for path, data in (("inventory/", bad), ("prints/", {"files": {}}), ("plans/", {"items": []}), ("events/", {"events": [{"kind": "sudo"}]}), ("pins/", {"have": {}, "new": {}}), ("offers/", {"digest": "x" * 64})):
            self.assertEqual(self.agent(path, data), {})
        self.assertEqual((load().last_inventory, load().users[0]["name"], load().n_packages), (at, "eva", 3))
        later = Job.objects.create(server=self.srv, action="key_pause", params={"user": "eva", "fp": "x"})
        self.assertFalse(self.agent(f"job/{later.pk}/", {"status": "ok"})["saved"])
        self.assertIsNone(views.queue(load(), "refresh", [], None)[0])
        self.assertContains(self.client.get(page), "NetBox odtiaľ nič neukladá")
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:servers")), "zmenil agenta")
        # it does not obey: again in an hour, and the install command is offered
        self.agent(f"job/{job['job']['id']}/", {"status": "failed", "output": "no"})
        self.assertIsNone(contact(older)["job"])
        Job.objects.filter(action="update_agent").update(created=timezone.now() - timedelta(hours=2))
        self.assertTrue(contact(older)["job"])
        Server.objects.update(agent_alarm={**load().agent_alarm, "at": (timezone.now() - timedelta(minutes=11)).isoformat()})
        self.assertContains(self.client.get(page), "inštalačný príkaz")
        # the right one is back: the whole list, and what waited goes
        ans = contact()
        self.assertEqual((ans["inventory"], ans["job"]["id"], Job.objects.filter(action="update_agent", status="ok").count()), (True, later.pk, 1))
        ask = ans["prints"]["ask"]
        self.assertTrue(ask)
        self.assertContains(self.client.get(page), "sa porovnáva")
        self.client.post(close)
        self.assertTrue(load().agent_alarm)
        new = {**inv, "users": [{**user, "groups": ["eva", "sudo"], "keys": [{"type": "ssh-rsa", "fp": "SHA256:b", "comment": "<b>x"}]}, {**user, "name": "evil", "keys": []}],
               "software": [], "services": [*inv["services"], {"name": "bad.service", "state": "running"}, {"name": "packagekit.service", "state": "running"}], "ports": [*inv["ports"], {"proto": "tcp", "addr": "*", "port": "4444", "process": "nc"}]}
        self.agent("inventory/", new)
        self.agent("prints/", {**prints, "files": {}, "digest": "old"})  # not what was asked for
        files = {"/opt/app/run": ["2", "run", ""], "/etc/sudoers": ["1", "login", "sudo"], "/usr/bin/vim": ["2", "core", "vim"], "/etc/profile.d/x.sh": ["1", "login", ""]}
        now = {"files": files, "pw": {"eva": "2", "evil": "3"}, "units": prints["units"], "setuid": {**prints["setuid"], "/tmp/x": "4755 root:root"}, "verify": {"/usr/bin/ps": "changed"}}
        self.agent("prints/", {**now, "setuid": None, "verify": None, "digest": "d2", "asked": ask})
        self.assertEqual(ServerSnapshot.objects.get().waits, ["deep"])
        self.agent("prints/", {**now, "digest": "d3", "asked": ask, "deep": ask})
        rows = ServerSnapshot.objects.get().rows
        self.assertEqual(sorted(rows), sorted(["users eva", "users eva: ", "users evil", "keys eva: ssh-rsa <b>x SHA256:b", "keys eva: ssh-ed25519 eva SHA256:a", "software /opt/app", "services bad.service", "ports tcp *:4444 nc",
                                               "run /opt/app/run", "core /usr/bin/vim", "login /etc/profile.d/x.sh", "setuid /tmp/x", "verify /usr/bin/ps"]))
        self.assertEqual((rows["users eva"]["plus"], load().changes_bad), ([["group", "sudo"]], 13))
        html = self.client.get(page).content.decode()
        self.assertIn("skupina sudo", html)
        self.assertNotIn("<b>x", html)
        self.assertEqual(AuditEvent.objects.filter(code="seen_changed", ok=False).count(), 13)
        # repaired = it goes away by itself; what comes later is no business of this
        self.agent("inventory/", {**new, "users": [user], "software": []})
        self.assertEqual({x["kind"] for x in ServerSnapshot.objects.get().rows.values() if x["part"] == "data"}, {"software", "services", "ports"})
        # accepted only with the PIN and only what was seen
        seen = snapshot.page(load())["seen"]
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="Wrong PIN.") as asked:
            self.client.post(close, {"seen": seen})
        self.assertEqual((asked.call_args.kwargs, load().changes_bad > 0), ({"second": False}, True))
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value=""):
            self.client.post(close, {"seen": "other"})
            self.assertTrue(load().agent_alarm)
            self.client.post(close, {"seen": seen})
        self.assertEqual((load().changes_bad, load().agent_alarm, ServerSnapshot.objects.get().since), (0, {}, None))
        # the agent put its file back itself: compared too, and when nothing is different, it says so
        ask = contact(guard={"n": 1, "what": "changed", "who": []})["prints"]["ask"]
        self.agent("inventory/", {**new, "users": [user], "software": []})
        self.agent("prints/", {**now, "digest": "d4", "asked": ask, "deep": ask})
        self.assertEqual((load().changes_bad, load().agent_alarm["same"]), (0, True))
        self.assertContains(self.client.get(page), "je všetko ako predtým")
        self.client.post(close)
        self.assertEqual(load().agent_alarm, {})
        # restored from an old copy: it is said so, and compared; without any number it is no restore
        Server.objects.update(stamp=50)
        ans = contact(older, "0.9.77", stamp={"n": 9, "t": "2026-12-01T10:00:00+00:00"})
        self.assertEqual((ans["stamp"]["n"], ans["job"]["action"], load().agent_alarm["old"]), (10, "update_agent", True))
        self.assertContains(self.client.get(page), "mal starého agenta")
        Server.objects.update(stamp=50, agent_wrong=False, agent_alarm={})
        self.assertNotIn("stamp", contact(older, "0.9.77"))
        self.assertFalse(load().agent_alarm["old"])

    def given(self):
        return Server.objects.get(pk=self.srv.pk).agent_shas[-1]

    def test_nobody(self):
        """A name that is not on the server: its own row in the audit and whose name it is."""
        eva = Person.objects.create(name="Eva", login="eva-lu", email="eva@firma.sk", source="user")
        now = int(time.time())
        bad = [{"kind": "login_failed", "user": u, "ip": "192.0.2.9", "t": now, "n": 1, "nobody": True} for u in ("eva-lu", "oracle")]
        self.agent("events/", {"events": bad + [{"kind": "login_failed", "user": "", "text": "root", "ip": "192.0.2.9", "t": now, "n": 3}]})
        self.agent("events/", {"events": [{**bad[0], "t": now + 1}]})
        rows = {(e.account, e.person, e.detail, e.count) for e in AuditEvent.objects.filter(code="ev_login_failed")}
        self.assertEqual(rows, {("eva-lu", eva, "nemá tu účet", 2), ("oracle", None, "nemá tu účet", 1), ("", None, "root", 3)})
        self.assertFalse(self.agent("checkin/", {})["nobody"])
        for testing, on, result in ((True, False, False), (True, True, True), (False, True, False)):  # for now only test servers
            Server.objects.filter(pk=self.srv.pk).update(testing=testing, accounts_on=on)
            self.assertEqual(self.agent("checkin/", {})["nobody"], result)

    def test_fake_servers(self):
        """Anybody in the network can ask for approval: five from one address, only a short message, away after a day."""
        def ask(ip):
            return self.agent("enroll/", {"hostname": "x"}, key=secrets.token_urlsafe(32), extra={"X-Real-IP": ip})["reason"]

        self.assertEqual([ask("192.0.2.9") for _ in range(6)][4:], ["pending", "too many servers wait for approval"])
        self.assertEqual([ask(f"2001:db8::{i}") for i in range(1, 7)][4:], ["pending", "too many servers wait for approval"])  # one /64 is one neighbour
        self.assertEqual(ask("192.0.2.10"), "pending")
        self.assertEqual(Server.objects.filter(status="pending").count(), 11)
        Server.objects.filter(status="pending").update(last_seen=timezone.now() - timedelta(hours=25))
        self.assertEqual(ask("192.0.2.9"), "pending")
        self.assertEqual(Server.objects.filter(status="pending").count(), 1)
        big = {"hostname": "x", "os": "x" * 70000}
        self.assertEqual(self.agent("enroll/", big, key=secrets.token_urlsafe(32), status=400)["error"], "too big")  # packed it is small
        r = self.client.post(API + "enroll/", json.dumps(big), content_type="application/json", headers={"Authorization": "Token " + "x" * 40})
        self.assertEqual(r.status_code, 400)
        self.agent("enroll/", {"hostname": "x"}, key=secrets.token_urlsafe(32), extra={"X-Real-IP": "nonsense"})

    def test_token_is_not_in_the_database(self):
        self.srv.new_token()
        self.srv.refresh_from_db()
        token = self.agent("checkin/", {})["token"]
        self.assertNotIn(token, repr(Server.objects.values().get()))
        self.agent("checkin/", {}, key=self.srv.next_key, status=403)  # what is in the database opens nothing
        self.agent("checkin/", {}, key=token)
        self.agent("checkin/", {}, status=403)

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
                self.assertContains(r, f">netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@{__version__}</code>", 1)
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "users"), follow=True), "eva")
        self.assertNotContains(self.client.get(self.url("server_tab", self.srv.pk, "users")), "daemon")  # an account of the system
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "software")), "/opt/netbox")

    def test_rights(self):
        self.client.force_login(get_user_model().objects.create_user("bob"))
        for u in (self.url("servers"), self.url("server", self.srv.pk), self.url("settings")):
            self.assertEqual(self.client.get(u).status_code, 403)
        for u in (self.url("server_run", self.srv.pk), self.url("server_delete", self.srv.pk), self.url("server_token", self.srv.pk), self.url("server_approve", self.srv.pk), self.url("servers")):
            self.assertEqual(self.client.post(u, {"action": "update_all", "pk": self.srv.pk}).status_code, 403)
        self.assertEqual(Job.objects.count(), 0)

    def limited(self, name, perms, constraints=None):
        user = get_user_model().objects.create_user(name)
        for model, actions in perms.items():
            perm = ObjectPermission.objects.create(name=name + model, actions=actions, constraints=constraints)
            perm.object_types.set(ObjectType.objects.filter(app_label="netbox_linux_agent", model=model))
            perm.users.add(user)
        return user

    def test_only_own_servers(self):
        """The constraints of a NetBox permission: who may see one server does not see the others anywhere and does nothing there."""
        other, key = self.make("secret-db", last_seen=timezone.now())
        self.agent("inventory/", INV)
        self.agent("inventory/", INV, key=key)
        far = Job.objects.create(server=other, action="refresh")
        user = self.limited("lim", {"server": ["view"]}, {"name": "web1"})
        for name, constraints in (("v", None), ("a", {"action": "refresh"})):
            perm = ObjectPermission.objects.create(name=name, actions=["view"] if name == "v" else ["add"], constraints=constraints)
            perm.object_types.set(ObjectType.objects.filter(app_label="netbox_linux_agent", model="job"))
            perm.users.add(user)
        self.client.force_login(user)
        self.assertContains(self.client.get(self.srv.get_absolute_url()), "web1")
        for page in (self.url("server", other.pk), self.url("server_tab", other.pk, "packages"), self.url("job", far.pk)):
            self.assertEqual(self.client.get(page).status_code, 404, page)
        for page in (self.url("servers"), self.url("packages") + "?q=openssl", self.url("jobs"), self.url("live") + f"?ids={far.pk}", self.url("live") + f"?server={other.pk}"):
            self.assertNotContains(self.client.get(page), "secret-db")
        for post in ((self.url("server_run", other.pk), {"action": "refresh"}), (self.url("servers"), {"action": "refresh", "pk": other.pk}), (self.url("job_cancel", far.pk), {}),
                     (self.url("server_run", self.srv.pk), {"action": "update_all"})):
            self.client.post(*post)
        self.assertEqual([(j.pk, j.status) for j in Job.objects.all()], [(far.pk, "queued")])
        self.client.post(self.url("server_run", self.srv.pk), {"action": "refresh"})
        self.assertEqual(Job.objects.count(), 2)
        # managing given only for one server is no managing: it would be of all of them
        self.assertFalse(accounts.can_manage(self.limited("part", {"server": ["view", "manage"]}, {"name": "web1"})))
        self.assertTrue(accounts.can_manage(self.limited("whole", {"server": ["view", "manage"]})))

    def test_servers_only_by_managers_with_pin(self):
        """Adding, replacing and deleting of a server: a manager with the PIN. All other rights only look."""
        from netbox_user_pin import service

        self.agent("enroll/", {"hostname": "n1"}, key=secrets.token_urlsafe(32))
        new = Server.objects.get(status="pending")
        approve, delete = self.url("server_approve", new.pk), self.url("server_delete", self.srv.pk)
        self.client.force_login(self.limited("upd", {"server": ["view", "add", "change", "delete"], "settings": ["view", "change"]}))
        for page in (self.url("install"), self.url("server_edit", self.srv.pk), self.url("settings")):
            self.assertEqual(self.client.get(page).status_code, 403, page)
        for page in (approve, delete, self.url("server_token", self.srv.pk), self.url("server_no_update", self.srv.pk), self.url("agent_fetch")):
            self.assertEqual(self.client.post(page, {"do": "approve"}).status_code, 403, page)
        self.assertNotContains(self.client.get(self.url("servers")), 'value="approve"')
        Settings.objects.update_or_create(pk=1, defaults={"pin_integration": True, "language": "en"})
        self.enterContext(mock.patch("netbox_linux_agent.accounts.entry_gate", return_value=None))
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url("servers")), 'value="approve" data-ask-pin="1"')
        self.assertContains(self.client.get(self.srv.get_absolute_url()), 'class="btn btn-danger" data-ask-pin="1"')
        with mock.patch.object(service, "pin_expired", return_value=False), mock.patch.object(service, "verify_pin", side_effect=lambda u, pin, **k: service.VerifyResult(
                service.VerifyStatus.OK if pin == "739164" else service.VerifyStatus.WRONG)):
            for wrong in ({}, {"pin": ""}, {"pin": "000000"}):
                self.client.post(approve, {"do": "approve", **wrong})
                self.client.post(approve, {"do": "replace", "old": self.srv.pk, **wrong})
                self.client.post(delete, wrong)
            new.refresh_from_db()
            self.assertEqual((new.status, Server.objects.count(), AuditEvent.objects.filter(code="server_refused", ok=False).count()), ("pending", 2, 9))
            self.client.post(approve, {"do": "approve", "pin": "739164"})
            new.refresh_from_db()
            self.assertEqual(new.status, "approved")
            self.client.post(delete, {"pin": "739164"})
        self.assertFalse(Server.objects.filter(pk=self.srv.pk).exists())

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


class NoUpdate(Base):
    def test_testing(self):
        self.client.force_login(self.admin)
        page, servers = (reverse(f"plugins:netbox_linux_agent:{x}") for x in ("testing", "servers"))
        link = f'href="{self.srv.get_absolute_url()}"'
        for sent, on in (("mark", True), ("unmark", False)):
            self.client.post(page, {sent: self.srv.pk})
            self.srv.refresh_from_db()
            self.assertEqual(self.srv.testing, on)
        self.assertContains(self.client.get(servers), link)
        self.client.post(reverse("plugins:netbox_linux_agent:server_edit", args=[self.srv.pk]), {"name": "web1", "enabled": "on", "testing": "on"})
        self.assertNotContains(self.client.get(servers), link)  # never among the production ones
        self.assertContains(self.client.get(page), link)
        self.assertContains(self.client.get(self.srv.get_absolute_url()), "TESTOVACÍ")
        self.assertEqual(AuditEvent.objects.filter(code="edit").count(), 3)
        r = self.client.post(page, {"action": "refresh", "pk": self.srv.pk})
        self.assertEqual((r.url, Job.objects.count()), (page, 1))
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.client.post(page, {"unmark": self.srv.pk})
        self.srv.refresh_from_db()
        self.assertTrue(self.srv.testing)

    def test_kernel(self):
        self.client.force_login(self.admin)
        pages = [reverse("plugins:netbox_linux_agent:servers"), self.srv.get_absolute_url(), reverse("plugins:netbox_linux_agent:base_equipment")]
        for value in ("", "linux-image-amd64"):
            Server.objects.update(system={"kernel_missing": value}, agent_version=__version__)
            for page in pages:
                self.assertEqual("nedostane nové jadro" in self.client.get(page).content.decode(), bool(value), page)

    def test_kernel_and_live(self):
        self.client.force_login(self.admin)
        live = reverse("plugins:netbox_linux_agent:live")

        def strip(query=""):
            return [(x["state"].split(",")[0], x["color"], x["end"], x["gone"]) for x in self.client.get(f"{live}?server={self.srv.pk}&ids={query}").json()["jobs"]]

        for left, want in (("", ("hotovo", "success", True, True)), ("linux-image-amd64", ("nepodarilo sa", "danger", True, False))):
            Server.objects.update(system={"kernel_missing": "linux-image-amd64"}, base={"install": ["mc", "linux-image-amd64"], "params": {}})
            r = self.client.post(reverse("plugins:netbox_linux_agent:kernel", args=[self.srv.pk]))
            self.assertEqual(r.url, self.srv.get_absolute_url())  # stays at the server
            job = self.agent("checkin/", {"version": __version__})["job"]
            self.assertEqual((job["action"], job["params"]["packages"], job["params"]["mirrors"]), ("base_apply", [], {}))
            self.assertEqual(strip(), [("beží", "info", False, False)])
            Server.objects.update(system={"kernel_missing": left})
            self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"notes": ["boot_small linux-image-amd64"]}})
            self.assertEqual((strip(), strip(job["id"])), ([], [want]))
            self.srv.refresh_from_db()
            self.assertEqual(self.srv.base["install"], ["mc"] if not left else ["mc", "linux-image-amd64"])
        self.assertIn("200 MB", Job.objects.first().output)
        self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]) + "?tab=services", {"action": "refresh"})
        self.assertEqual(strip(), [("čaká", "info", False, False)])
        for minutes, n in ((0, 1), (11, 0)):  # the lists
            Job.objects.update(created=timezone.now() - timedelta(minutes=minutes))
            self.assertEqual(len(self.client.get(live).json()["jobs"]), n)
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertEqual(self.client.get(live).status_code, 403)

    def test_live_state(self):
        self.client.force_login(self.admin)
        live = reverse("plugins:netbox_linux_agent:live")
        for query in (f"?server={self.srv.pk}", "?server="):
            Server.objects.update(last_seen=timezone.now(), last_inventory=None)
            seen = [self.client.get(live + query).json()["state"] for _ in range(2)]
            self.assertEqual(seen[0], seen[1])
            Server.objects.update(last_inventory=timezone.now())
            seen.append(self.client.get(live + query).json()["state"])
            Server.objects.update(last_seen=timezone.now() - timedelta(hours=1))
            seen.append(self.client.get(live + query).json()["state"])
            self.assertEqual(len(set(seen)), 3)

    def test_menu_of_test_server(self):
        self.client.force_login(self.admin)
        for testing in (True, False):
            Server.objects.filter(pk=self.srv.pk).update(testing=testing)
            for name in ("server", "server_edit"):
                page = self.client.get(reverse(f"plugins:netbox_linux_agent:{name}", args=[self.srv.pk]))
                self.assertEqual(b"MutationObserver(move)" in page.content, testing)
        Server.objects.filter(pk=self.srv.pk).update(testing=True)
        r = self.client.post(reverse("plugins:netbox_linux_agent:server_delete", args=[self.srv.pk]))
        self.assertEqual(r.url, reverse("plugins:netbox_linux_agent:testing"))

    def test_notice(self):
        def notice():
            return self.agent("checkin/", {"version": __version__})["notice"]

        self.assertEqual(self.agent("checkin/", {"version": __version__})["ops"], [])
        Server.objects.filter(pk=self.srv.pk).update(frozen={"prog": {}, "app": {}})
        self.assertEqual(self.agent("checkin/", {"version": __version__})["ops"], ["app", "prog"])  # for the command "menu"
        self.assertEqual(notice(), "")  # off everywhere until it is switched on at the server
        self.client.force_login(self.admin)
        edit = reverse("plugins:netbox_linux_agent:server_edit", args=[self.srv.pk])
        self.client.post(edit, {"name": "web1", "enabled": "on", "notice": "on", "notice_lang": "sk"})
        self.assertIn("web1\n", notice())
        self.client.post(reverse("plugins:netbox_linux_agent:settings"), {"language": "sk", "interval": 60, "inventory_minutes": 60, "notice_text": "Ahoj {server}\r\n{x} %s"})
        self.assertEqual(notice(), "Ahoj web1\n{x} %s")
        self.client.post(edit, {"name": "web1", "enabled": "on", "notice": "on", "notice_lang": "en"})
        self.assertIn("PROTECTED SERVER\nServer     web1", notice())
        self.client.post(edit, {"name": "web1", "enabled": "on"})
        self.assertEqual(notice(), "")

    def test_no_update(self):
        self.agent("inventory/", INV)
        other, _ = self.make("web2")
        Server.objects.filter(pk=other.pk).update(allow_self_update=True)
        Settings.objects.update_or_create(pk=1, defaults={"language": "en"})
        self.client.force_login(self.admin)
        edit, run = (reverse(f"plugins:netbox_linux_agent:{n}", args=[self.srv.pk]) for n in ("server_edit", "server_run"))
        updates = reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "updates"])
        self.client.post(run, {"action": "update_all"})
        job = Job.objects.get()
        data = {"name": "web1", "enabled": "on", "no_update": "on"}
        self.assertContains(self.client.post(edit, data), "Write the reason")
        self.client.post(edit, {**data, "no_update_reason": "old ERP"})
        job.refresh_from_db()
        self.assertEqual(job.status, "cancelled")  # the agent did not take it yet
        page = self.client.get(updates)
        self.assertContains(page, "old ERP")
        self.assertContains(page, "openssl")  # still seen
        self.assertNotContains(page, 'value="update_')
        for action in Job.UPDATE_ACTIONS:
            self.client.post(run, {"action": action, "pkg": "openssl"})
        r = self.client.post(reverse("plugins:netbox_linux_agent:servers"), {"action": "update_all", "pk": [self.srv.pk, other.pk]}, follow=True)
        self.assertContains(r, "Skipped, DO NOT UPDATE is on: web1")
        self.assertEqual(list(Job.objects.exclude(pk=job.pk).values_list("server__name", "action")), [("web2", "update_all")])
        Server.objects.filter(pk=self.srv.pk).update(allow_self_update=True)
        self.client.post(run, {"action": "update_agent"})
        self.assertTrue(self.srv.jobs.filter(action="update_agent").exists())
        self.assertNotContains(self.client.get(updates), "Is the reason still true")
        Server.objects.filter(pk=self.srv.pk).update(no_update_since=timezone.now() - timedelta(days=190))
        self.assertContains(self.client.get(updates), "Is the reason still true")
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:servers")), "still true?")
        self.client.post(reverse("plugins:netbox_linux_agent:server_no_update", args=[self.srv.pk]))
        self.assertNotContains(self.client.get(updates), "Is the reason still true")


class BaseEquipment(Base):
    def test_check_then_apply(self):
        self.client.force_login(self.admin)
        url, srv = reverse("plugins:netbox_linux_agent:base_equipment"), {"pk": self.srv.pk}
        for bad in ({"base_packages": "mc -o"}, {"base_time": "x y"}, {"base_minutes": 7}, {"base_debian": "http://x/ y"}):
            self.client.post(url, {"do": "save", "base_packages": "mc", "base_time": "", "base_minutes": 5, **bad})
        self.assertEqual(Settings.load().base_packages, "mc wget curl htop net-tools tcpdump")
        self.client.post(url, {"do": "save", "base_packages": "mc, htop mc", "base_time": "time.sk", "base_minutes": 10, "country": "SK", "base_debian": "http://ftp.sk.debian.org/debian/"})
        want = {"packages": ["mc", "htop"], "time": "time.sk", "minutes": 10, "mirrors": {"debian": "http://ftp.sk.debian.org/debian", "ubuntu": ""}}
        self.assertEqual(Settings.load().base_params, want)
        self.agent("checkin/", {"version": "0.8.7"})
        self.client.post(url, {"do": "check", **srv})
        self.assertEqual(Job.objects.count(), 0)  # an old agent
        self.agent("checkin/", {"version": __version__})
        self.client.post(url, {"do": "apply", **srv})
        self.assertEqual(Job.objects.count(), 0)  # never without a check
        for action in ("base_check", "base_apply"):
            self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]), {"action": action})
        self.assertEqual(Job.objects.count(), 0)  # only from its own page
        self.client.post(url, {"do": "check", **srv})
        job = self.agent("checkin/", {"version": __version__})["job"]
        self.assertEqual((job["action"], job["params"]), ("base_check", want))
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"install": ["mc"], "removes": ["chrony"], "cron": True, "time": "time.sk", "notes": ["gives_time", "<b>x"], "mirror": {"from": ["http://old.sk/debian"], "to": "http://ftp.sk.debian.org/debian"}, "sources": ["https://docker (Docker)"],
                                                                "conflicts": [{"name": "htop", "with": ["top"]}, 5]}})
        page = self.client.get(url)
        for text in ("chrony", "htop", "port 123", "ntpdate -4 time.sk", "http://old.sk/debian →", "https://docker (Docker)"):
            self.assertContains(page, text)
        self.assertNotContains(page, "<b>x")
        self.client.post(url, {"do": "apply", "packages": "openssh-server", **srv})
        job = self.agent("checkin/", {"version": __version__})["job"]
        self.assertEqual((job["action"], job["packages"]), ("base_apply", ["chrony"]))
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {}})
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"install": ["late"]}})
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk])), "má všetko")
        self.client.post(url, {"do": "save", "base_packages": "mc", "base_time": "", "base_minutes": 5})
        self.client.post(url, {"do": "apply", **srv})
        self.assertEqual(Job.objects.count(), 2)  # another wish needs a new check
        mine = reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk])  # its own mirror is only for this server
        self.client.post(mine, {"do": "own", "minutes": 5, "mirror": "file:/x"})
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.mirror, "")
        self.client.post(mine, {"do": "own", "minutes": 5, "mirror": "http://mirror.firma.sk/debian"})
        self.client.post(mine, {"do": "check", **srv})
        job = Job.objects.latest("pk")
        self.assertEqual(job.params["mirrors"], {"debian": "http://mirror.firma.sk/debian", "ubuntu": "http://mirror.firma.sk/debian"})
        self.assertEqual(Settings.load().base_params["mirrors"]["debian"], "http://ftp.sk.debian.org/debian")
        job.delete()
        Server.objects.update(no_update=True, no_update_reason="old ERP")
        self.assertContains(self.client.get(url), "old ERP")
        self.client.post(url, {"do": "check", **srv})
        self.assertEqual(Job.objects.count(), 2)
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_own_settings_and_uninstalling(self):
        """Every server can differ and anything can be uninstalled, on test servers and with PIN + 2FA (owner, 0.9.62)."""
        self.client.force_login(self.admin)
        url = reverse("plugins:netbox_linux_agent:base_equipment")
        mine, common = reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk]), {"do": "save", "base_time": "time.sk", "base_minutes": 5}
        want = lambda: Server.objects.get(pk=self.srv.pk).base_want(Settings.load().base_params)  # noqa: E731
        from .models import Package

        for name in ("telnetd", "ftp", "mc", "htop"):
            Package.objects.create(server=self.srv, name=name, version="1")
        self.client.post(url, {**common, "base_remove": ["ntp"]})  # only what really is on the servers (owner, 0.9.76)
        self.client.post(mine, {"do": "own", "minutes": 5, "remove": ["ntp"]})
        self.assertEqual((Settings.load().base_remove, Server.objects.get().base_own), ("", {}))
        Server.objects.update(base_own={"remove": ["ntp"]})  # saved by an older version: it stays, but it is not offered again
        self.assertContains(self.client.get(mine), 'data-gone="ntp"')
        self.assertNotContains(self.client.get(mine), 'data-gone="ftp')
        Server.objects.update(base_own={})
        self.agent("checkin/", {"version": "0.9.61"})
        self.client.post(url, {**common, "base_packages": ["mc", "htop"], "base_remove": ["htop"]})
        self.client.post(url, {**common, "base_packages": ["mc"], "base_remove": ["a b;c"]})
        self.assertEqual(Settings.load().base_remove, "")
        self.client.post(url, {**common, "base_packages": ["mc", "htop"], "base_remove": ["telnetd", "ftp"]})
        self.assertFalse(self.srv.testing)
        self.assertEqual((want()["packages"], want()["remove"]), (["mc", "htop"], ["telnetd", "ftp"]))  # on every server (owner, 0.9.70)
        self.assertNotContains(self.client.get(url), "iba na testovacích")
        self.client.post(url, {"do": "check", "pk": self.srv.pk})
        self.assertEqual(Job.objects.count(), 0)  # an old agent would not uninstall
        for bad in ({"packages": ["x"], "remove": ["x"]}, {"remove": ["-x"]}, {"time": "x y"}, {"minutes": 7}):
            self.client.post(mine, {"do": "own", "minutes": 5, **bad})
        self.assertEqual(Server.objects.get().base_own, {})
        self.client.post(mine, {"do": "own", "minutes": 10, "packages": ["nmap", "ftp"], "remove": ["mc"], "skip": ["telnetd"], "time": "10.0.0.1"})
        self.assertEqual({k: want().get(k) for k in ("packages", "remove", "time", "minutes")}, {"packages": ["htop", "nmap", "ftp"], "remove": ["mc"], "time": "10.0.0.1", "minutes": 10})
        self.client.post(mine, {"do": "own", "minutes": 5, "no_time": "on", "remove": ["mc"]})
        self.assertEqual(want()["time"], "")
        for page in (url, mine):
            self.assertEqual(self.client.get(page).status_code, 200)
        self.assertContains(self.client.get(self.srv.get_absolute_url()), f'href="{mine}"')  # a tab of the server (owner, 0.9.63)
        other = Server.objects.create(name="other", status="approved", testing=True, agent_version="0.9.62")
        Server.objects.filter(pk=self.srv.pk).update(agent_version="0.9.62")
        self.client.post(mine, {"do": "check", "pk": other.pk})  # the tab changes only its server
        self.assertEqual(list(Job.objects.values_list("server", flat=True)), [self.srv.pk])
        Job.objects.all().delete()
        other.delete()
        self.assertContains(self.client.get(url), "Má vlastné nastavenie")

        self.agent("checkin/", {"version": "0.9.62"})
        self.client.post(mine, {"do": "check", "pk": self.srv.pk})
        job = self.agent("checkin/", {"version": "0.9.62"})["job"]
        self.assertEqual(job["params"]["remove"], ["telnetd", "ftp", "mc"])
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"drop": ["mc", "mc-data"], "notes": ["must_stay sudo|sudo", "no_package tool /usr/local/bin/tool"]}})
        page = self.client.get(mine)
        for text in ("mc, mc-data", "server potrebuje: sudo", "agent súbory nemaže", 'data-pin="1"'):
            self.assertContains(page, text)
        apply = lambda why: mock.patch("netbox_linux_agent.accounts.confirm", return_value=why)  # noqa: E731
        with apply("Wrong PIN.") as asked:
            self.client.post(mine, {"do": "apply", "pk": self.srv.pk})
        self.assertEqual(asked.call_args.kwargs, {"second": False})  # only the PIN (owner, 0.9.71)
        srv = Server.objects.get()
        self.assertIsNone(views.queue(srv, "base_apply", ["mc"], None, srv.base_want(Settings.load().base_params))[0])
        self.assertEqual(Job.objects.count(), 1)
        with apply(""):
            self.client.post(mine, {"do": "apply", "pk": self.srv.pk, "packages": "sudo"})
            self.assertEqual(Job.objects.latest("pk").packages, ["mc", "mc-data"])
            job = Job.objects.latest("pk")
            page = self.client.get(reverse("plugins:netbox_linux_agent:job", args=[job.pk]))
            self.assertContains(page, "<div>Odinštaluje: mc, mc-data</div><div>Nainštaluje: nič</div>")  # not the whole wish (owner, 0.9.72)
            self.assertNotContains(page, "htop")
            self.assertEqual(job.detail, "Odinštaluje: mc, mc-data · Nainštaluje: nič")
            self.assertNotIn("plan", self.agent("checkin/", {"version": "0.9.62"})["job"])
            Job.objects.latest("pk").delete()
        self.assertEqual(Job.objects.count(), 1)

    def test_done_only_when_it_is_done(self):
        """The green "it has everything" never stands next to a wish that was not fulfilled (owner, 0.9.65)."""
        from .views import NOT_DONE, note_text

        self.client.force_login(self.admin)
        empty = {"install": [], "removes": [], "cron": False, "params": self.srv.base_want(Settings.load().base_params)}
        for more, done in [({}, True), ({"notes": ["renamed a b"]}, True), ({"unknown": ["ntpdate"]}, False), ({"conflicts": [{"name": "x", "with": []}]}, False)] + [({"notes": [x + " a b"]}, False) for x in NOT_DONE]:
            Server.objects.update(agent_version=__version__, base={**empty, **more})
            for page in (reverse("plugins:netbox_linux_agent:base_equipment"), reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk])):
                (self.assertContains if done else self.assertNotContains)(self.client.get(page), "Hotovo, má všetko")
        tab = reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk])  # not as if everything was right (owner, 0.9.75)
        job = Job.objects.create(server=self.srv, action="base_check", status="running", params={"packages": [], "remove": ["ntp"]})
        self.agent(f"job/{job.pk}/", {"status": "ok", "output": "NOTES: not_here", "base": {"notes": ["not_here ntp|ntpsec-ntpdate, python3-ntp"]}})
        said, job = "ntp na serveri nie je, sú tam: ntpsec-ntpdate, python3-ntp", Job.objects.get()
        self.assertEqual(job.detail, f"Chceš odinštalovať: ntp · {said} · Iba kontrola, nič sa nemení")
        self.assertNotContains(self.client.get(reverse("plugins:netbox_linux_agent:job", args=[job.pk])), "not_here")
        base = Server.objects.get().base
        Server.objects.update(base={**base, "params": empty["params"]})
        self.assertContains(self.client.get(tab), said)
        self.assertNotContains(self.client.get(tab), "Hotovo, má všetko")
        Job.objects.all().delete()
        for x in NOT_DONE:
            self.assertNotEqual(note_text(x + " a b"), x + " a b")
        self.client.post(reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk]), {"do": "own", "packages": "mc", "minutes": 5})
        job = Job.objects.get()  # saving looks at the server by itself
        self.assertEqual((job.action, job.params), ("base_check", Server.objects.get(pk=self.srv.pk).base_want(Settings.load().base_params)))

    def test_cron_of_one_server(self):
        """Opened at a server it is for that server: no other one is offered and none can be sent (owner, 0.9.67)."""
        from .models import CronEntry

        self.client.force_login(self.admin)
        other = Server.objects.create(name="other-one", status="approved")
        Server.objects.update(agent_version=__version__)
        add, tab = reverse("plugins:netbox_linux_agent:cron_add"), reverse("plugins:netbox_linux_agent:server_cron", args=[self.srv.pk])
        mine = f"{add}?server={self.srv.pk}"
        self.assertContains(self.client.get(tab), mine)
        for text in ("other-one", 'name="servers"', 'name="everywhere"'):
            self.assertNotContains(self.client.get(mine), text)
            self.assertContains(self.client.get(add), text)
        good = {"do": "save", "name": "x", "often": "*/5 * * * *", "user": "root", "command": "uptime", "everywhere": "on", "servers": [other.pk]}
        self.assertRedirects(self.client.post(mine, good), tab, fetch_redirect_response=False)
        entry = CronEntry.objects.get()
        self.assertEqual((entry.everywhere, entry.only, list(entry.servers.all())), (False, self.srv, []))
        self.assertContains(self.client.post(mine, good), "Príkaz s týmto názvom už je")
        self.assertEqual(self.client.get(add + "?server=999999").status_code, 404)

    def test_only_what_servers_have_is_offered(self):
        """Names of packages come from the servers, never from a list written by hand (owner, 0.9.65)."""
        import hashlib

        from .models import Offers

        self.client.force_login(self.admin)
        mine, all_ = reverse("plugins:netbox_linux_agent:server_offers", args=[self.srv.pk]), reverse("plugins:netbox_linux_agent:offers")
        get = lambda url, q: {x["value"]: x["text"] for x in self.client.get(url, {"q": q}).json()["rows"]}  # noqa: E731
        self.assertEqual(get(mine, "ntpdate"), {})
        text = "bind9-dnsutils\tClients provided with BIND 9\nfirma-x\tOur <b>tool</b>\nntpsec-ntpdate\tset time\nbad name\tx"
        digest = hashlib.sha256(text.encode()).hexdigest()
        self.assertEqual(self.agent("offers/", {"digest": digest}), {"need": True})
        self.assertEqual(self.agent("offers/", {"digest": digest, "text": "other\tx"}), {"need": True})  # not what it says
        self.assertEqual(Offers.objects.count(), 0)
        self.assertEqual(self.agent("offers/", {"digest": digest, "text": text}), {"need": False})
        self.assertEqual(self.agent("offers/", {"digest": digest}), {"need": False})
        self.assertEqual(list(get(mine, "ntpdate")), ["ntpsec-ntpdate"])  # ntpdate itself is not there, so it is not offered
        self.assertEqual(get(mine, "tool"), {"firma-x": "firma-x – Our <b>tool</b>"})
        self.assertEqual(list(get(mine, "dig")), ["bind9-dnsutils"])  # the program is inside of it
        self.assertEqual((get(mine, "("), get(mine, ""), get(mine, "bad")), ({}, {}, {}))
        other = Server.objects.create(name="other", status="approved")
        for q in ("old\ttool",):
            from . import offers
            offers.save(other, hashlib.sha256(q.encode()).hexdigest(), q)
        self.assertIn("nie je na: other", get(all_, "firma")["firma-x"])
        self.assertNotIn("old", get(mine, "tool"))
        page = self.client.get(reverse("plugins:netbox_linux_agent:server_base", args=[self.srv.pk]))
        self.assertContains(page, f'data-url="{mine}"')
        self.assertNotContains(page, "nastavenie času zo servera")
        other.delete()
        self.agent("offers/", {"digest": digest})
        self.assertEqual(Offers.objects.count(), 1)  # a list nobody uses goes away
        with mock.patch("netbox_linux_agent.accounts.can_manage", return_value=False):
            self.assertNotEqual(self.client.get(mine).status_code, 200)

    def test_cron_to_read(self):
        """What starts by the clock (owner, 0.9.63): in words, the command, and whether it can start at all. Only for administrators."""
        from .templatetags.linux_agent import cron_when
        for raw, text in (("*/5 * * * *", "každých 5 min"), ("30 2 * * *", "denne 02:30"), ("0 6,18 * * 1-5", "pondelok až piatok 06:00, 18:00"), ("15 * * * *", "každú hodinu, minúta 15"), ("0 */4 * * *", "každých 4 h, minúta 0"),
                          ("5 1 1 * *", "v mesiaci 1. deň 01:05"), ("@reboot", "po štarte servera"), ("1-9 5 * 2 *", "1-9 5 * 2 *"), ("0 5 * * sun", "nedeľa 05:00"), ("*/5 * * * * root /usr/sbin/ntpdate -4 x", "každých 5 min")):
            self.assertEqual(cron_when(raw), text)
        rows = [{"kind": "cron", "when": "30 2 * * *", "user": "root", "command": "/opt/<b>x</b>.sh", "file": "/etc/cron.d/x", "problem": "missing /opt/x.sh"}, "bad", {"kind": "timer", "when": "*-*-* 06:00:00", "user": "root", "command": "/usr/bin/y", "file": "y.timer"}]
        text = "SHELL=/bin/sh\n17 *\t* * *   root    cd / && run-parts /etc/cron.hourly"
        url = reverse("plugins:netbox_linux_agent:server_cron", args=[self.srv.pk])
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), "Najprv ho aktualizuj")
        self.agent("checkin/", {"version": __version__})
        Server.objects.update(cron_plan={"digest": "x"})
        self.agent("inventory/", {**INV, "crons": rows, "cron_files": [{"file": "/etc/cron.d/x", "text": "30 2 * * * root /opt/<b>x</b>.sh"}, "bad", {"file": "/etc/crontab", "text": text}]})
        self.assertEqual(Job.objects.get().action, "cron_check")  # the first time with the new agent it looks by itself
        html = self.client.get(url).content.decode()
        self.assertIn('<pre class="mb-0">' + "".join(f"<span data-at>{escape(line)}</span>\n" for line in text.split("\n")) + "</pre>", html)  # as "cat /etc/crontab" shows it (owner, 0.9.68)
        self.assertLess(html.index("/etc/crontab"), html.index("/etc/cron.d/x"))
        for x in ("/opt/x.sh na serveri nie je", "/opt/&lt;b&gt;x"):
            self.assertIn(x, html)
        for x in ("y.timer", "systemd"):
            self.assertNotIn(x, html)
        with mock.patch("netbox_linux_agent.accounts.can_manage", return_value=False):
            self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_twins_wait(self):
        """Two waiting servers under one name: one of them may be false (owner, 0.9.77)."""
        self.client.force_login(self.admin)
        for n in (1, 2):
            Server.objects.create(name=f"db-{n}", status="pending", ip=f"192.0.2.{n}", last_seen=timezone.now(), system={"hostname": "DB" if n == 1 else "db"})
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:servers")), "Rovnaké meno hlási viac serverov", count=2)
        Server.objects.filter(name="db-2").update(system={"hostname": "db2"})
        self.assertNotContains(self.client.get(reverse("plugins:netbox_linux_agent:servers")), "Rovnaké meno hlási viac serverov")

    def test_guarded_plans(self):
        """Cron and the rest that starts by the clock: a change on the server = the red mark and one mail, put back or accepted with the PIN (owner, 0.9.77)."""
        from .models import ServerPlans
        from . import plans
        self.client.force_login(self.admin)
        tab, go = reverse("plugins:netbox_linux_agent:server_cron", args=[self.srv.pk]), lambda *rows, **more: self.agent("plans/", {"items": list(rows), "who": ["eva 192.0.2.7"], **more})["ok"]
        item = lambda name, h, text="", kind="file", **more: {"name": name, "h": h, "kind": kind, "text": text, **more}  # noqa: E731
        ask = lambda: self.agent("checkin/", {"version": __version__})  # noqa: E731
        first = ask()["plans"]
        self.assertEqual((len(first["salt"]), first["now"]), (32, ""))
        table, script, soon = item("/etc/crontab", "a", "1 1 * * * root /opt/a"), item("/etc/cron.daily/x", "s", kind="script"), item("at 5", "t", "/opt/once", "at", t=5, user="root")
        self.assertEqual(go(table, script, soon, "bad", {"name": "x"}, item("x", "1", kind="bad")), {"/etc/crontab": "a", "/etc/cron.daily/x": "s", "at 5": "t"})
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.plans_bad, AuditEvent.objects.filter(code="seen_plans").count(), ask()["plans"]["salt"]), (0, 0, first["salt"]))
        self.assertEqual(ask()["plans"]["now"], plans.digest({"/etc/crontab": "a", "/etc/cron.daily/x": "s", "at 5": "t"}))
        # by hand: the line with <b>, the script, a timer; the job of "at" has run, that is no change
        timer = item("timer bad.timer", "q", "OnCalendar=daily\nExecStart=/opt/<b>", "timer", package="bad")
        now = [item("/etc/crontab", "b", "1 1 * * * root /opt/a\n2 2 * * * root /opt/<b>"), item("/etc/cron.daily/x", "s2", kind="script"), timer]
        self.assertEqual(go(*now), {"/etc/crontab": "a", "/etc/cron.daily/x": "s"})
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.plans_bad, AuditEvent.objects.filter(code="seen_plans", ok=False).count()), (3, 3))
        html = self.client.get(tab).content.decode()
        for x in ("+ 2 2 * * * root /opt/&lt;b&gt;", "zmenil sa obsah skriptu", "časovač bad.timer", "súbor programu bad", "eva 192.0.2.7", "Akceptovať zmenu"):
            self.assertIn(x, html)
        self.assertNotIn("/opt/<b>", html)
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:servers")), "Niekto na serveri zmenil cron")
        confirm = lambda why: mock.patch("netbox_linux_agent.accounts.confirm", return_value=why)  # noqa: E731
        seen = ServerPlans.objects.get().now_digest
        with confirm("Wrong PIN.") as asked:
            for do in ("plans_ok", "plans_back"):
                self.client.post(tab, {"do": do, "now": seen})
        self.assertEqual(asked.call_args.kwargs, {"second": False})
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.plans_bad, Job.objects.count()), (3, 0))
        self.assertIsNone(views.queue(self.srv, "plans_back", [], None, {})[0])  # never without the PIN
        with confirm(""):
            for do in ("plans_ok", "plans_back"):
                self.client.post(tab, {"do": do, "now": "other"})  # it changed while she was looking
            self.assertEqual((ServerPlans.objects.get().ok_digest == seen, Job.objects.count()), (False, 0))
            self.client.post(tab, {"do": "plans_back", "now": seen})
        job = ask()["job"]
        self.assertEqual((job["action"], job["params"]), ("plans_back", {"salt": first["salt"], "ok": {"/etc/crontab": "a", "/etc/cron.daily/x": "s"}, "now": seen}))
        go(table, script, job=job["id"])
        self.agent(f"job/{job['id']}/", {"status": "ok"})
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.plans_bad, AuditEvent.objects.filter(code="seen_plans", ok=None).count()), (0, 3))
        self.assertNotContains(self.client.get(tab), "Akceptovať zmenu")
        # a job from NetBox is right at once, what somebody changed by hand before still waits; a finished job says nothing
        go(table, item("/etc/cron.daily/x", "s9", kind="script"))
        work = Job.objects.create(server=self.srv, action="cron_apply", status="running", user=self.admin)
        go(item("/etc/crontab", "c", "1 1 * * * root /opt/a\n3 3 * * * root /opt/c"), item("/etc/cron.daily/x", "s9", kind="script"), job=work.pk, ok=[item("/etc/crontab", "c", "1 1 * * * root /opt/a\n3 3 * * * root /opt/c"), script])
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.plans_bad, 1)
        Job.objects.update(status="ok")
        go(table, item("/etc/cron.daily/x", "s9", kind="script"), job=work.pk, ok=[table, item("/etc/cron.daily/x", "s9", kind="script")])
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.plans_bad, 2)
        with confirm(""):
            self.client.post(tab, {"do": "plans_ok", "now": ServerPlans.objects.get().now_digest})
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.plans_bad, AuditEvent.objects.filter(code="plans_ok", user=self.admin).count()), (0, 2))
        # one mail, three hours after the first change, only to the chosen ones; when it fails, in an hour again with everything
        sent = []
        with mock.patch("netbox_linux_agent.mailer.send", side_effect=lambda *a, **k: sent.append(a)), mock.patch("netbox_linux_agent.backups.mail_people", return_value=[self.admin]):
            plans.mail_due()
            self.assertEqual(sent, [])
            ServerPlans.objects.update(since=timezone.now() - timedelta(hours=3, minutes=1))
            with mock.patch("netbox_linux_agent.mailer.send", side_effect=mailer.MailError("no")):
                plans.mail_due()
            self.assertGreater(len(ServerPlans.objects.get().log), 5)
            plans.mail_due()
            self.assertEqual(sent, [])
            ServerPlans.objects.update(since=timezone.now() - timedelta(hours=3, minutes=1))
            plans.mail_due()
            plans.mail_due()
        self.assertEqual(len(sent), 1)
        for x in ("+ 2 2 * * * root /opt/<b>", "eva 192.0.2.7", f"{self.admin.username} (cez NetBox)", "VÝSLEDOK", "V NetBoxe netreba nič robiť"):
            self.assertIn(x, sent[0][2])
        self.assertEqual((ServerPlans.objects.get().since, ServerPlans.objects.get().log), (None, []))

    def test_old_line_of_cron_goes_away(self):
        """The bin at an old command: the PIN, one line, never of a frozen account (owner, 0.9.73)."""
        self.client.force_login(self.admin)
        tab, path = reverse("plugins:netbox_linux_agent:server_cron", args=[self.srv.pk]), "/etc/crontab"
        self.agent("checkin/", {"version": __version__})
        files = [{"file": path, "text": "## a ##\n0 3 * * * root /opt/<b>.sh\n1 1 * * * web /opt/w", "lines": [{"n": 1, "user": "root", "problem": "missing /opt/<b>.sh"}, {"n": 2, "user": "web", "problem": ""}, {"n": 9, "user": "root"}, "bad"]}]
        self.agent("inventory/", {**INV, "cron_files": files})
        Server.objects.update(frozen={"web": {}})
        html = self.client.get(tab).content.decode()
        self.assertEqual(html.count('name="drop"'), 1)
        self.assertIn("/opt/&lt;b&gt;.sh na serveri nie je", html)
        self.assertNotIn("/opt/<b>", html)
        confirm = lambda why: mock.patch("netbox_linux_agent.accounts.confirm", return_value=why)  # noqa: E731
        with confirm("Wrong PIN.") as asked:
            self.client.post(tab, {"drop": f"1:{path}"})
        self.assertEqual(asked.call_args.kwargs, {"second": False})
        with confirm(""):
            for bad in (f"2:{path}", f"9:{path}", f"0:{path}", "1:/etc/passwd", "x"):
                self.client.post(tab, {"drop": bad})
            self.client.post(reverse("plugins:netbox_linux_agent:cron"), {"drop": f"1:{path}"})
            self.assertEqual(Job.objects.count(), 0)
            self.client.post(tab, {"drop": f"1:{path}"})
        job = self.agent("checkin/", {"version": __version__})["job"]
        self.assertEqual((job["action"], job["params"]), ("cron_drop", {"entries": [], "file": path, "n": 1, "user": "root", "line": "0 3 * * * root /opt/<b>.sh"}))
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"cron": {"rows": [], "ours": [], "digest": "e" * 64, "backup": "cron-20270101-120000.json"}}})
        self.assertContains(self.client.get(tab), "Vrátiť späť")
        self.assertEqual(views.queue(self.srv, "cron_drop", [], None, {})[0], None)  # never without the PIN
        Job.objects.all().delete()
        self.agent("inventory/", {**INV, "cron_files": [{"file": path, "text": "# 5 5 * * * root /opt/off\nSHELL=/bin/sh", "lines": [{"n": 0, "note": True, "user": "", "name": "", "problem": ""}]}]})
        self.assertContains(self.client.get(tab), "Riadok s # sa nespúšťa", count=1)
        with confirm(""):
            self.client.post(tab, {"drop": f"0:{path}"})
        self.assertEqual(Job.objects.get(action="cron_drop").params["line"], "# 5 5 * * * root /opt/off")

        from .models import CronEntry
        Job.objects.all().delete()
        CronEntry.objects.create(name="Glob", when="1 1 * * *", user="root", command="/opt/g", everywhere=True)
        CronEntry.objects.create(name="Ind", when="1 1 * * *", user="root", command="/opt/i", only=self.srv)
        line = lambda n, name: {"n": n, "user": "root", "name": name, "problem": ""}  # noqa: E731
        Server.objects.update(cron_files=[{"file": path, "text": "1 1 * * * root /opt/g\n1 1 * * * root /opt/i\n1 1 * * * root /opt/left", "lines": [line(0, "Glob"), line(1, "Ind"), line(2, "Gone")]}])
        html = self.client.get(tab).content.decode()  # NetBox knows what each one is
        self.assertEqual((html.count('name="drop"'), html.count("INDIVIDUAL, iba"), html.count("Starý príkaz"), html.count("GLOBAL: je na")), (2, 1, 1, 1))
        with confirm(""):
            self.client.post(tab, {"drop": f"0:{path}"})  # a common one never from the page of one server
            self.assertEqual((Job.objects.count(), CronEntry.objects.count()), (0, 2))
            self.client.post(tab, {"drop": f"1:{path}"})
        self.assertEqual(([x["name"] for x in Job.objects.get().params["entries"]], list(CronEntry.objects.values_list("name", flat=True))), (["Glob"], ["Glob"]))

    def test_common_cron_is_stronger(self):
        """The menu Cron has only the common ones; a common one that collides with the own one of a server deletes it (owner, 0.9.68)."""
        from .models import CronEntry

        self.client.force_login(self.admin)
        other = Server.objects.create(name="other-one", status="approved")
        add, menu, tab = reverse("plugins:netbox_linux_agent:cron_add"), reverse("plugins:netbox_linux_agent:cron"), reverse("plugins:netbox_linux_agent:server_cron", args=[self.srv.pk])
        Server.objects.update(agent_version=__version__)
        new = lambda url, name, command, **k: self.client.post(url, {"do": "save", "name": name, "often": "*/5 * * * *", "user": "root", "command": command, "replace": "on", **k})  # noqa: E731
        mine, his = f"{add}?server={self.srv.pk}", f"{add}?server={other.pk}"
        for url, name, command in ((mine, "Cas", "ntpdate -4 a"), (mine, "Zaloha", "/opt/z.sh"), (mine, "SynchoTime", "/opt/iny"), (his, "Cas", "/usr/sbin/ntpdate b")):
            new(url, name, command)
        names = lambda: sorted((x.only.name if x.only else "", x.name) for x in CronEntry.objects.all())  # noqa: E731
        self.assertEqual(len(names()), 4)
        self.assertNotContains(self.client.get(menu), "Zaloha")
        self.assertContains(self.client.get(tab), "iba tento server")
        page = new(add, "synchotime", "ntpdate -4 c", servers=[self.srv.pk])
        self.assertRedirects(page, menu, fetch_redirect_response=False)
        self.assertEqual(names(), sorted([("", "synchotime"), (self.srv.name, "Zaloha"), ("other-one", "Cas")]))  # the same name and the same program, only where it is
        self.assertContains(self.client.get(menu), "nahradil spoločný synchotime")
        self.assertContains(self.client.get(tab), "spoločný")
        self.assertContains(new(mine, "Este", "ntpdate d"), "už rieši spoločný synchotime")  # and it cannot come back
        self.assertEqual(len(names()), 3)
        common = CronEntry.objects.get(only=None)
        self.client.post(common.get_absolute_url(), {"do": "save", "name": "synchotime", "often": "*/5 * * * *", "user": "root", "command": "ntpdate -4 c", "everywhere": "on"})
        self.assertEqual(len(names()), 3)  # "replace others" is off, so another name with the same program stays
        new(common.get_absolute_url(), "synchotime", "ntpdate -4 c", everywhere="on")
        self.assertEqual(names(), [("", "synchotime"), (self.srv.name, "Zaloha")])
        own = CronEntry.objects.get(name="Zaloha")
        self.assertNotContains(self.client.get(own.get_absolute_url()), 'name="servers"')
        self.assertRedirects(self.client.post(own.get_absolute_url(), {"do": "delete"}), tab, fetch_redirect_response=False)
        Job.objects.update(status="ok")
        Server.objects.filter(pk=self.srv.pk).update(cron_files=[{"file": "/etc/crontab", "text": "# dlhy text"}], cron_plan={"entries": Server.objects.get(pk=self.srv.pk).cron_want(), "digest": "d" * 64, "ours": [], "gone": [], "notes": [], "change": True,
                                                            "rows": [{"name": "synchotime", "state": "new", "why": "", "line": "x", "old": [], "notes": ["time_daemon ntpsec"]}]})
        html = self.client.get(tab).content.decode()
        self.assertLess(html.index("na serveri je ntpsec, s ntpdate by kolidoval"), html.index("# dlhy text"))  # at the top, not under the long text (owner, 0.9.69)
        self.assertContains(new(mine, "## Global agent cron ##", "/opt/q"), "je nadpis v crone")
        new(mine, "Daco", "/opt/daco")
        self.assertEqual({x["name"]: x["common"] for x in self.srv.cron_want()}, {"synchotime": True, "Daco": False})  # under which heading it is

    def test_cron_from_netbox(self):
        """Common cron with chosen servers (owner, 0.9.64): check, PIN + 2FA, apply exactly what was shown, put back."""
        import hashlib

        from . import offers
        from .models import CronEntry

        self.client.force_login(self.admin)
        add, page, tab = reverse("plugins:netbox_linux_agent:cron_add"), reverse("plugins:netbox_linux_agent:cron"), reverse("plugins:netbox_linux_agent:server_cron", args=[self.srv.pk])
        good = {"do": "save", "name": "TimeSyncro", "often": "*/5 * * * *", "user": "root", "command": "ntpdate -4 a.sk,b.sk", "replace": "on", "everywhere": "on"}
        for bad in ({"command": "ntpdate x; reboot"}, {"command": "x --password=abc"}, {"command": "A=1 x"}, {"command": "x $(y)"}, {"command": "x\ny|z"}, {"name": "a\nb ## x"}, {"name": "##"}, {"user": "root x"}, {"often": "own", "own": "*/5 * * *"},
                    {"often": "own", "own": "61 * * * *"}, {"often": "own", "own": "@reboot"}, {"often": "day"}, {"everywhere": ""}, {"command": ""}):
            self.client.post(add, {**good, **bad})
            self.assertEqual(CronEntry.objects.filter(command__contains="\n").count() + CronEntry.objects.exclude(name="a b").count(), 0, bad)
        CronEntry.objects.all().delete()
        Job.objects.all().delete()
        self.agent("checkin/", {"version": __version__})
        self.client.post(add, {**good, "name": "## TimeSyncro ##"})  # written as it looks in cron
        entry = CronEntry.objects.get()
        self.assertEqual(entry.name, "TimeSyncro")
        self.assertEqual((entry.command, entry.when), ("ntpdate -4 a.sk b.sk", "*/5 * * * *"))  # ntpdate takes no commas
        job = self.agent("checkin/", {"version": __version__})["job"]  # looking starts by itself
        self.assertEqual((job["action"], job["params"]["entries"][0]["name"]), ("cron_check", "TimeSyncro"))
        plan = {"rows": [{"name": "TimeSyncro", "state": "replace", "line": "*/5 * * * * root /usr/sbin/ntpdate -4 a.sk b.sk", "old": [{"file": "/etc/crontab", "line": "0 1 * * * root ntpdate <old>"}], "notes": ["time_daemon chrony"]},
                         {"name": "x", "state": "bad", "why": "missing ntpdate"}, {"state": "odd"}], "change": True, "digest": "d" * 64, "ours": []}
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"cron": plan}})
        self.assertNotContains(self.client.get(tab), 'name="install"')  # no list of packages yet, so no name is guessed
        for text, real in (("mc\tfiles", ""), ("ntpsec-ntpdate\tset time", "ntpsec-ntpdate"), ("ntpdate\told\nntpsec-ntpdate\tx", "ntpdate")):
            offers.save(self.srv, hashlib.sha256(text.encode()).hexdigest(), text)
            html = self.client.get(tab).content.decode()
            self.assertEqual(re.findall(r'name="install" value="\d+:([^"]*)"', html), [real] if real else [])
            self.assertEqual(f"Nainštalovať {real}</button>" in html, bool(real))
        for url in (page, tab):
            for text in ("ntpdate &lt;old&gt;", "na serveri je chrony", f'name="install" value="{self.srv.pk}:ntpdate"'):
                self.assertContains(self.client.get(url), text)
        Job.objects.all().delete()
        self.client.post(tab, {"install": f"{self.srv.pk}:-x;y"})
        self.assertEqual(Job.objects.count(), 0)
        self.agent("checkin/", {"version": __version__})
        self.client.post(tab, {"install": f"{self.srv.pk}:ntpdate"})  # one click installs, then cron is looked at again by itself
        job = self.agent("checkin/", {"version": __version__})["job"]
        self.assertEqual((job["action"], job["params"]["packages"], job["params"]["must"]), ("base_apply", ["ntpdate"], True))
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {}})
        job = self.agent("checkin/", {"version": __version__})["job"]
        self.assertEqual(job["action"], "cron_check")
        self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"cron": plan}})
        confirm = lambda why: mock.patch("netbox_linux_agent.accounts.confirm", return_value=why)  # noqa: E731
        n = Job.objects.count()
        for url in (page, tab):
            self.assertNotContains(self.client.get(url), 'data-ask-pin="2"')
        for do in ("apply", "restore"):
            with confirm("Wrong PIN.") as asked:
                self.client.post(tab, {"do": do})
            self.assertEqual(asked.call_args.kwargs, {"second": False})  # the PIN, never nothing (owner, 0.9.68)
        srv = Server.objects.get()
        for action in ("cron_apply", "cron_restore"):
            self.assertIsNone(views.queue(srv, action, [], None, {})[0])  # never without the PIN
        self.assertFalse(srv.testing)  # on every server (owner, 0.9.70)
        with confirm(""):
            self.client.post(tab, {"do": "restore"})  # no copy yet
            self.assertEqual(Job.objects.count(), n)
            self.client.post(page, {"do": "apply", "pk": self.srv.pk})
            job = self.agent("checkin/", {"version": __version__})["job"]
            self.assertEqual((job["action"], job["params"]["plan"]), ("cron_apply", "d" * 64))
            self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"cron": {"rows": [{"name": "TimeSyncro", "state": "done"}], "ours": ["TimeSyncro"], "digest": "e" * 64, "backup": "cron-20270101-120000.json"}}})
            self.assertContains(self.client.get(tab), "je v crone")
            self.client.post(tab, {"do": "restore"})
            job = self.agent("checkin/", {"version": __version__})["job"]
            self.assertEqual((job["action"], job["params"]["backup"]), ("cron_restore", "cron-20270101-120000.json"))
            self.agent(f"job/{job['id']}/", {"status": "ok", "base": {"cron": {"rows": [], "digest": "f" * 64, "backup": ""}}})
        self.assertEqual(Server.objects.get().cron_plan["backup"], "")
        self.client.post(entry.get_absolute_url(), {**good, "often": "week", "day": "1", "at": "02:30", "everywhere": "", "servers": [self.srv.pk]})
        self.assertEqual((CronEntry.objects.get().when, Server.objects.get().cron_want()[0]["when"]), ("30 2 * * 1", "30 2 * * 1"))
        self.assertContains(self.client.get(entry.get_absolute_url()), 'value="02:30"')
        self.assertEqual(Server.objects.create(name="other", status="approved").cron_want(), [])
        self.client.post(entry.get_absolute_url(), {"do": "delete"})
        self.assertEqual(Server.objects.get(pk=self.srv.pk).cron_want(), [])
        with mock.patch("netbox_linux_agent.accounts.can_manage", return_value=False):
            for url in (page, tab, add):
                self.assertNotEqual(self.client.get(url).status_code, 200)

PGP_KEY = """-----BEGIN PGP PUBLIC KEY BLOCK-----

mDMEazEp5hYJKwYBBAHaRw8BAQdAFSlY3HBgVohOKUqfDU/j6zS7WVHVYmHxuWwP
x9GqTVW0BWN1ZHppiJMEExYKADsWIQRkIPfBp5uS6Nts98zC1P3GV2139QUCazEp
5gIbAwULCQgHAgIiAgYVCgkICwIEFgIDAQIeBwIXgAAKCRDC1P3GV2139T39AQCI
1HNoeVI89MRkpspvpNwJX0oK/PL4YawE4FzrGNjQNwD+Nq8UxGfJG3MX/inEH0Fj
H+puWu44+F89Ad1+Klzq3gQ=
=nqOx
-----END PGP PUBLIC KEY BLOCK-----
"""


class Accounts(Base):
    def setUp(self):
        Base.setUp(self)
        self.users = [{"name": n, "uid": uid, "level": lv, "human": True, "local": True, "login": True, "disabled": False, "keys": [], "groups": [], "sudo": [], "password": "set"}
                      for n, uid, lv in (("root", 0, "root"), ("eva", 1000, "admin"))]
        self.users[1]["keys"] = [{"type": "ssh-rsa", "fp": "SHA256:abc", "comment": "eva@old", "bits": 1024}]
        self.agent("inventory/", {**INV, "users": self.users})
        Server.objects.filter(pk=self.srv.pk).update(allow_accounts=True, accounts_on=True)
        self.add = reverse("plugins:netbox_linux_agent:account", args=["key_add"])
        self.target = f"{self.srv.pk}:eva"

    @staticmethod
    def whose():
        return Person.objects.first() or Person.objects.create(name="Eva", login="eva", email="eva@firma.sk", phone="1", source="user")

    def on(self):
        Settings.objects.update_or_create(pk=1, defaults={"pin_integration": True, "accounts_enabled": True, "language": "en"})
        self.enterContext(mock.patch("netbox_linux_agent.accounts.gate", return_value=None))
        self.enterContext(mock.patch("netbox_linux_agent.accounts.entry_gate", return_value=None))

    def test_off_and_without_pin(self):
        self.client.force_login(self.admin)
        self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 0)  # switched off
        Settings.objects.update_or_create(pk=1, defaults={"pin_integration": True, "accounts_enabled": True})
        r = self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk})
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
                self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 1)
        with mock.patch("netbox_user_pin.service.time.time", return_value=time.time() + 3 * 3600):  # away for hours
            self.assertIn("/unlock/", self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk}).url)

    def test_carry_known_key(self):
        """A key that is on one server goes to another one: encrypted here, never in the job, in the page or in the audit."""
        from . import keylines
        from .models import KeyLine

        info, body = accounts.key_info(KEY), KEY.split(" ")[1]
        self.users[1]["keys"] = [{**info, "comment": "eva@pc", "bits": 256, "paused": False, "options": False, "line": KEY}]
        self.agent("inventory/", {**INV, "users": self.users})
        self.assertNotIn(body, repr(list(KeyLine.objects.values())) + repr(list(Server.objects.values())))
        self.assertEqual(keylines.line(info["fp"]).split(" ")[1], body)
        self.on()
        self.client.force_login(self.admin)
        # anybody on a server can put a key there with any name: nobody's key is not carried anywhere (a check as an attacker, 0.9.37)
        page = self.client.get(self.add, {"fp": info["fp"]})
        self.assertContains(page, f'<option value="{info["fp"]}" data-person="" disabled>')
        self.assertContains(page, "belongs to nobody")
        self.client.post(self.add, {"target": f"{self.srv.pk}:root", "known": info["fp"], "person": self.whose().pk})
        self.assertFalse(Job.objects.exists() or KeyOwner.objects.exists())
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:keys")), "First assign it to a person")
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:owner"), {"fp": info["fp"]}), "The key comes from the server: <strong>web1</strong>")
        KeyOwner.objects.create(fp=info["fp"], person=self.whose())
        page = self.client.get(self.add, {"fp": info["fp"]})
        self.assertContains(page, f'<option value="{info["fp"]}" data-person="{self.whose().pk}" selected>')
        Server.objects.update(users=[], restored={"kind": "new", "keys": {"eva": [{"fp": info["fp"], "comment": "eva@pc"}]}})  # it was there before the server was installed again
        self.assertContains(self.client.get(self.add), "web1 before")
        self.agent("inventory/", {**INV, "users": self.users})
        Server.objects.update(restored={})
        self.assertNotContains(page, body)
        self.assertNotContains(page, f'value="{self.target}"')  # it is there already
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:keys")), "Add to another server")
        root = {"target": f"{self.srv.pk}:root", "known": info["fp"], "person": self.whose().pk}
        self.client.post(self.add, {**root, "known": "SHA256:other"})
        self.client.post(self.add, {**root, "person": ""})
        self.assertFalse(Job.objects.exists())
        self.client.post(self.add, root)
        job = Job.objects.get()
        self.assertNotIn(body, repr(job.params) + repr(list(AuditEvent.objects.values())))
        self.assertEqual(KeyOwner.objects.get().person, self.whose())
        sent = self.agent("checkin/", {"version": __version__, "allow_accounts": True})["job"]["params"]
        self.assertEqual((sent["user"], sent["key"].split(" ")[1]), ("root", body))
        self.assertNotContains(self.client.get(reverse("plugins:netbox_linux_agent:job", args=[job.pk])), body)
        # a key under a fingerprint of another one is counted here, a key that is nowhere is forgotten
        self.users[1]["keys"] = [{**info, "fp": "SHA256:fake", "comment": "x", "bits": 256, "paused": False, "line": KEY}]
        self.agent("inventory/", {**INV, "users": self.users})
        self.assertFalse(KeyLine.objects.exists())
        self.assertIn("update the agent", keylines.offer()[0]["why"])

    def test_restored(self):
        """The stamp: an old copy of the server is recognized, keys are only offered, everything stays with the record."""
        key = {**accounts.key_info(KEY), "comment": "eva@pc", "bits": 256, "paused": False}
        old, fp = self.users[1]["keys"], key["fp"]
        self.on()
        self.client.force_login(self.admin)

        def contact(stamp):
            return self.agent("checkin/", {"version": __version__, "allow_accounts": True, "stamp": stamp})

        one = contact({})["stamp"]
        self.users[1]["keys"] = [{**key, "line": KEY}]
        self.agent("inventory/", {**INV, "users": self.users})
        two = contact(one)["stamp"]
        contact(one)  # the answer got lost, nothing happened
        self.srv.refresh_from_db()
        self.assertEqual((one["n"], two["n"], self.srv.restored), (1, 2, {}))
        for _ in range(5):
            two = contact(two)["stamp"]
        self.assertTrue(contact(one)["inventory"])  # asks for everything again
        contact(one)
        self.assertEqual(AuditEvent.objects.filter(code="seen_restored").count(), 1)
        page = self.client.get(self.srv.get_absolute_url())
        self.assertContains(page, "restored from an old copy, state from")
        self.assertContains(page, "Waiting for the data")
        self.users[1]["keys"] = old
        self.agent("inventory/", {**INV, "users": self.users})
        page = self.client.get(self.srv.get_absolute_url())
        self.assertContains(page, "eva: eva@old")  # came back
        self.assertContains(page, "eva: eva@pc")  # is missing
        self.assertNotContains(page, "only with a key before")
        Server.objects.update(system={"root_ssh": "yes"}, restored={**Server.objects.get(pk=self.srv.pk).restored, "root_ssh": "prohibit-password"})
        self.assertContains(self.client.get(self.srv.get_absolute_url()), "only with a key before")
        self.assertFalse(Job.objects.exists())  # nothing by itself
        KeyOwner.objects.create(fp=fp, person=self.whose())
        self.client.post(f"{self.add}?server={self.srv.pk}&user=eva&fp={quote(fp, safe='')}", {"target": self.target, "known": fp, "person": self.whose().pk})
        self.assertEqual(Job.objects.get().params["fp"], fp)  # NetBox still has it although it is nowhere now
        self.client.post(reverse("plugins:netbox_linux_agent:restored", args=[self.srv.pk]))
        self.assertNotContains(self.client.get(self.srv.get_absolute_url()), "restored from")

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
        self.assertEqual(self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk}).status_code, 403)
        self.assertEqual(self.client.get(reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "users"]), follow=True).status_code, 404)
        self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]), {"action": "user_lock"})
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(list(Job.seen_by(bob)), [])

    def test_actions(self):
        self.on()
        self.client.force_login(self.admin)
        for bad in ("", "x", "-----BEGIN OPENSSH PRIVATE KEY-----", KEY + "\n" + KEY, 'command="id" ' + KEY):
            self.client.post(self.add, {"target": self.target, "key": bad, "person": self.whose().pk})
        self.client.post(self.add, {"target": f"{self.srv.pk}:nobody", "key": KEY})
        self.client.post(self.add, {"key": KEY, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 0)
        self.client.post(self.add, {"target": self.target, "key": KEY + "\n", "person": self.whose().pk})
        job = Job.objects.get()
        self.assertEqual((job.action, job.params), ("key_add", {"user": "eva", "key": KEY}))
        self.assertEqual(self.agent("checkin/", {})["job"]["params"], job.params)
        self.agent(f"job/{job.pk}/", {"status": "ok", "output": "eva: the key was added"})
        lock = reverse("plugins:netbox_linux_agent:account", args=["user_lock"])
        self.client.post(lock, {"target": f"{self.srv.pk}:root"})
        self.assertEqual(Job.objects.count(), 1)  # never root
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:keys")), "SHA256:abc")
        for page in (reverse("plugins:netbox_linux_agent:keys"), reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "users"])):
            self.assertContains(self.client.get(page, follow=True), "RSA 1024 bit")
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
            self.assertContains(r, reverse("plugins:netbox_linux_agent:account", args=[action]))
            self.assertNotContains(r, reverse("plugins:netbox_linux_agent:account", args=[other]))
            self.client.post(url(other), {"target": self.target})
            self.client.post(url(action), {"target": self.target})
            job = Job.objects.latest("pk")
            self.assertEqual((job.action, job.params), (action, {"user": "eva", "fp": "SHA256:abc"}))
            self.agent("checkin/", {"allow_accounts": True})
            self.agent(f"job/{job.pk}/", {"status": "ok", "output": "x"})
        self.assertEqual(Job.objects.count(), 2)
        self.assertTrue(AuditEvent.objects.filter(code="seen_key_paused").exists())

    def test_ops(self):
        """An operational account is frozen: NetBox changes nothing on it, only PIN + 2FA bring it back, and a change on the server is said."""
        from netbox_user_pin import service
        self.on()
        self.client.force_login(self.admin)
        user = lambda **kw: {**self.users[1], "shell": "/bin/bash", "home": "/home/eva", "pw_day": 20000, "keys": [{**self.users[1]["keys"][0], "paused": False}], **kw}  # noqa: E731
        send = lambda *u: self.agent("inventory/", {**INV, "users": [self.users[0], *u]})  # noqa: E731
        send(user())
        Server.objects.update(testing=True)
        ops_, access_ = (reverse(f"plugins:netbox_linux_agent:{x}", args=[self.srv.pk]) for x in ("ops", "access"))
        url = lambda x: reverse("plugins:netbox_linux_agent:account", args=[x]) + "?fp=SHA256:abc"  # noqa: E731
        frozen = lambda: Server.objects.get(pk=self.srv.pk).frozen  # noqa: E731
        self.assertContains(self.client.get(access_), 'value="freeze"', 1)  # never at root
        self.assertEqual(self.client.post(ops_ + "?user=eva", {"do": "hack"}).status_code, 404)
        for name in ("root", "nobody-here"):
            self.client.post(ops_ + f"?user={name}", {"do": "freeze"})
        person = AccountOwner.objects.create(server=self.srv, username="eva", person=self.whose())
        self.client.post(ops_ + "?user=eva", {"do": "freeze"})
        self.assertEqual(frozen(), {})  # an account of a person
        person.delete()
        wait = Job.objects.create(server=self.srv, action="user_lock", params={"user": "eva"})
        self.client.post(ops_ + "?user=eva", {"do": "freeze"})
        self.assertEqual(frozen(), {})  # something is being done with it
        wait.delete()
        self.client.post(ops_ + "?user=eva", {"do": "freeze"})
        row = frozen()["eva"]
        self.assertEqual((row["by"], row["state"]["shell"], row["state"]["keys"]), ("adm", "/bin/bash", {"SHA256:abc": False}))
        self.assertNotContains(self.client.get(access_), 'id="acc-eva"')
        page = lambda: self.client.get(ops_).content.decode()  # noqa: E731
        self.assertIn('id="acc-eva"', page())
        for word in ("changed it on the server", "/key_pause/", "/key_remove/", "/user_lock/", 'value="freeze"'):
            self.assertNotIn(word, page())
        self.srv.refresh_from_db()
        for action in Job.ACCOUNT_ACTIONS:  # also what was not on the page
            if action not in ("backup_list", "backup_open", "backup_delete"):
                self.assertIn("frozen", views.queue(self.srv, action, [], None, {"user": "eva", "fp": "SHA256:abc"}, confirmed=action not in ("prog_inner", "prog_who"))[1], action)
                self.assertIn("frozen", views.queue(self.srv, action, [], None, {"user": "eva"}, confirmed=action not in ("prog_inner", "prog_who"), ended=action != "key_pause")[1], action)
        for action in ("user_lock", "key_pause", "key_remove", "key_add"):
            self.client.post(url(action), {"target": self.target, "key": KEY, "person": self.whose().pk, "pin": "1", "otp": "2"})
        self.assertEqual(Job.objects.count(), 0)
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:keys")), "is frozen")
        whose = reverse("plugins:netbox_linux_agent:owner") + f"?server={self.srv.pk}&user=eva"
        self.client.post(whose, {"person": self.whose().pk})
        self.assertFalse(AccountOwner.objects.exists())  # only as a service
        self.assertRedirects(self.client.post(whose, {"person": self.whose().pk, "service": "on"}), ops_ + "#acc-eva", fetch_redirect_response=False)
        # somebody changed it on the server
        for change, word in (({"shell": "/bin/sh"}, "/bin/bash → /bin/sh"), ({"pw_day": 20001}, "the password changed"), ({"password": "locked"}, "the password changed"), ({"groups": ["docker"]}, "groups: — → docker"),
                             ({"level": "user"}, "the rights changed"), ({"disabled": True}, "is locked"), ({"keys": []}, "a key is gone"), ({"uid": 1005}, "1000 → 1005"), ({"home": "/x"}, "/home/eva → /x"),
                             ({"keys": [*user()["keys"], {"type": "ssh-rsa", "fp": "SHA256:evil", "comment": "<evil>", "bits": 4096}]}, "a new key: &lt;evil&gt;")):
            AuditEvent.objects.filter(code="seen_ops_changed").delete()
            send(user(**change))
            send(user(**change))
            self.assertIn(word, page())
            self.assertEqual(AuditEvent.objects.filter(code="seen_ops_changed").count(), 1, change)  # once, not with every inventory
            send(user())
            self.assertNotIn("changed it on the server", page())
        send()
        self.assertIn("gone from the server", page())
        send(user())
        # the person of the key is ended: the key is paused also here, and that is no foreign change
        KeyOwner.objects.create(fp="SHA256:abc", person=self.whose())
        self.client.post(reverse("plugins:netbox_linux_agent:person", args=[self.whose().pk]), {"do": "end"})
        self.assertEqual([(j.action, j.params["user"]) for j in Job.objects.all()], [("key_pause", "eva")])
        Job.objects.all().delete()
        send(user(keys=[{**user()["keys"][0], "paused": True}]))
        self.assertNotIn("changed it on the server", page())
        # back only with both
        ok, bad = service.VerifyResult(service.VerifyStatus.OK), service.VerifyResult(service.VerifyStatus.WRONG)
        good = {"do": "thaw", "pin": "739164", "otp": "123456"}
        self.client.post(ops_ + "?user=eva", good)  # no 2FA at all
        with mock.patch.object(service, "has_2fa", return_value=True), mock.patch.object(service, "pin_expired", return_value=False), \
                mock.patch.object(service, "verify_pin", side_effect=lambda u, pin, **k: ok if pin == "739164" else bad), \
                mock.patch.object(service, "verify_second_factor", side_effect=lambda u, otp, **k: ok if otp == "123456" else service.VerifyResult(service.VerifyStatus.WRONG_2FA)):
            for wrong in ({"pin": "", "otp": ""}, {"otp": ""}, {"pin": ""}, {"pin": "000000"}, {"otp": "000000"}):
                self.client.post(ops_ + "?user=eva", {**good, **wrong})
                self.assertIn("eva", frozen())
            self.assertRedirects(self.client.post(ops_ + "?user=eva", good), access_ + "#acc-eva", fetch_redirect_response=False)
        self.assertEqual(frozen(), {})
        self.client.post(url("user_lock"), {"target": self.target})
        self.assertEqual(Job.objects.latest("pk").action, "user_lock")
        self.assertEqual({*AuditEvent.objects.filter(code__startswith="ops_").values_list("code", flat=True)}, {"ops_on", "ops_off"})
        # frozen by the update of the plugin: how it looks starts with the next data
        Server.objects.update(frozen={"eva": {}})
        send(user())
        self.assertNotIn("changed it on the server", page())
        send(user(shell="/bin/sh"))
        self.assertIn("/bin/bash → /bin/sh", page())

    def test_system_accounts(self):
        """An account of the system is not shown at all; only what does not fit, and Ignore hides it until something else changes."""
        self.on()
        self.client.force_login(self.admin)
        www = {"name": "www-data", "uid": 33, "level": "user", "human": False, "login": False, "shell": "/usr/sbin/nologin", "home": "/var/www", "password": "locked", "keys": [], "local": True, "disabled": False,
               "system": True, "base": {"uid": 33, "shell": "/usr/sbin/nologin"}}
        apt = {**www, "name": "_apt", "uid": 104, "base": {"uid": 42, "shell": "/usr/sbin/nologin"}}  # an older system
        key = {"type": "ssh-ed25519", "bits": 256, "fp": "SHA256:x", "comment": "<k>", "paused": False}
        operator = {**www, "name": "operator", "uid": 11, "home": "/root", "keys": [key]}  # Red Hat: the home of root
        operator.pop("base")
        db = {**operator, "name": "postgres", "uid": 110, "human": True, "login": True, "shell": "/bin/bash", "home": "/var/lib/postgresql", "keys": []}  # a package gives it a shell, that is right
        root = {**self.users[0], "home": "/root", "keys": [key]}
        send = lambda **kw: self.agent("inventory/", {**INV, "users": [root, apt, operator, db, {**www, **kw}]})  # noqa: E731
        page = lambda: self.client.get(reverse("plugins:netbox_linux_agent:ops", args=[self.srv.pk])).content.decode()  # noqa: E731
        send()
        self.assertIn("are all right, checked: 4", page())  # everybody who was looked at, not folded
        self.assertIn("<strong>www-data</strong>", page())
        self.assertNotIn("la-checked\" hidden", page())
        html = self.client.get(reverse("plugins:netbox_linux_agent:access", args=[self.srv.pk])).content.decode()
        self.assertNotIn("www-data", html)
        self.assertIn('id="acc-postgres"', html)  # can log in: it can be marked with the hammer
        self.assertFalse(AuditEvent.objects.filter(code="seen_system").exists())
        for change, word in (({"password": "none"}, "an empty password"), ({"password": "set"}, "has a password"), ({"shell": "/bin/bash", "login": True, "human": True}, "can log in (/bin/bash)"),
                             ({"keys": [key]}, "&lt;k&gt;"), ({"level": "admin"}, "rights of an administrator"), ({"level": "root_group"}, "rights of an administrator"), ({"uid": 3333}, "3333, the distribution has 33")):
            send(**change)
            self.assertIn(word, page())
            self.assertIn('id="la-found"', page())
        send(keys=[{**key, "paused": True}])
        self.assertIn("are all right", page())
        self.assertTrue(AuditEvent.objects.filter(code="seen_system", detail__startswith="www-data").exists())
        ignore = lambda *codes: self.client.post(reverse("plugins:netbox_linux_agent:ops", args=[self.srv.pk]) + "?user=www-data", {"do": "ignore", "code": codes})  # noqa: E731
        send(password="set")
        ignore("key:SHA256:x")  # not what is there
        self.assertIn('id="la-found"', page())
        send(password="set", keys=[key])
        ignore("password:set")  # the key came after the page was opened
        self.assertIn('id="la-found"', page())
        ignore("password:set", "key:SHA256:x")
        self.assertNotIn('id="la-found"', page())
        self.assertIn(">ignored</span>", page())
        send(password="set", keys=[key])
        self.assertNotIn('id="la-found"', page())
        send(password="set", keys=[key, {**key, "fp": "SHA256:y"}])
        self.assertIn('id="la-found"', page())  # something else changed
        send()
        send(password="set")
        self.assertIn('id="la-found"', page())  # it was right meanwhile
        self.assertEqual(AuditEvent.objects.filter(code="sys_ignored").count(), 2)
        self.assertEqual(Job.objects.count(), 0)
        # Repair: for now only on test servers and with the new agent
        fix = lambda *codes, user="www-data": self.client.post(reverse("plugins:netbox_linux_agent:ops", args=[self.srv.pk]) + f"?user={user}", {"do": "fix", "code": codes})  # noqa: E731
        send(password="set", uid=3333)
        Server.objects.update(agent_version="0.9.53")
        self.assertIn("only on test servers", page())
        fix("password:set")
        Server.objects.update(testing=True, agent_version="0.9.52")
        self.assertIn("needs an update of the agent", page())
        fix("password:set")
        Server.objects.update(agent_version="0.9.53")
        self.assertIn('value="fix"', page())
        for codes, user in ((["password:none"], "www-data"), (["uid:3333"], "www-data"), ([], "www-data"), (["password:set"], "root"), (["password:set"], "eva"), (["password:set"], "postgres")):
            fix(*codes, user=user)
        self.assertEqual(Job.objects.count(), 0)
        fix("password:set", "uid:3333", "key:x")
        job = Job.objects.get()
        self.assertEqual((job.action, job.params), ("sys_fix", {"user": "www-data", "codes": ["password:set"]}))
        self.assertIn("being repaired", page())
        self.assertNotIn('value="fix"', page())
        Job.objects.update(status="failed", output="<b>no</b>")
        self.assertIn("&lt;b&gt;no", page())
        send(uid=3333)
        self.assertNotIn('value="fix"', page())  # the number is never changed
        self.assertIn("would lose its files", page())
        self.assertEqual(self.client.get(reverse("plugins:netbox_linux_agent:account", args=["sys_fix"])).status_code, 404)

    def test_program_menu(self):
        """Who may enter an account of a program (owner, 0.9.57): only -lu persons with a code, PIN + 2FA, a frozen account; every foreign change is seen."""
        self.on()
        self.client.force_login(self.admin)
        lu, la = Person.objects.create(name="Eva Low", login="eva-lu", email="eva@x.y", kind="lu"), Person.objects.create(name="Eva High", login="eva-la", email="eva@x.y", kind="la")
        base = {"uid": 1010, "level": "user", "human": True, "login": True, "shell": "/bin/bash", "home": "/x", "password": "locked", "keys": [], "local": True, "disabled": False, "system": False}
        code = {"state": "ready", "since": 1}
        console = {}
        extra = {}

        def send(menu=True):
            users = [{**base, "name": "prog", "console": console}, {**base, "name": "eva-lu", "uid": 1011, "code": {**code, **({"menu": True} if menu else {})}}, {**base, "name": "eva-la", "uid": 1012, "code": code, "level": "admin"},
                     {**base, "name": "bob-lu", "uid": 1013}]
            return self.agent("inventory/", {**INV, "users": [*self.users, *users], "services": [{"name": x + ".service", "state": "running", "info": ""} for x in ("apache2", "ssh", "netbox-linux-agent", "dbus")], **extra})

        def done(status="ok"):
            Job.objects.filter(status="queued").update(status="sent")
            return self.agent(f"job/{Job.objects.latest('pk').pk}/", {"status": status, "output": "prog: x"})
        Server.objects.update(testing=True, agent_version="0.9.57")
        send(False)
        for p in (lu, la):
            AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        ops, who, add = (reverse("plugins:netbox_linux_agent:" + x, args=[self.srv.pk]) for x in ("ops", "program_who", "program_add"))
        page = lambda url=ops: self.client.get(url).content.decode()  # noqa: E731
        self.assertEqual(self.client.get(who + "?user=prog").status_code, 404)  # not frozen
        self.assertEqual(self.confirmed(who + "?user=prog", {"people": ["eva-lu"]}).status_code, 404)
        srv = Server.objects.get()
        srv.frozen = {"prog": {"by": "x", "at": 1, "state": {}}}
        srv.save()
        send(False)
        for url in (who + "?user=prog", add):
            text = page(url)
            self.assertIn("Eva Low", text)
            self.assertIn('value="apache2.service"', text)
            for bad in ("Eva High", "bob-lu", 'value="ssh.service"', 'value="netbox-linux-agent.service"', 'value="dbus.service"'):
                self.assertNotIn(bad, text)
        for bad in ({"people": ["eva-la"]}, {"people": ["bob-lu"]}, {"people": ["prog"]}, {"people": ["root"]}, {"people": ["eva-lu"], "restart": ["ssh.service"]}, {"people": ["eva-lu"], "log": ["x; id"]}, {"restart": ["apache2.service"]}):
            self.confirmed(who + "?user=prog", bad)
            self.confirmed(add, {"name": "prog2", "inner": "on", **bad})
        good = {"people": ["eva-lu"], "restart": ["apache2.service"], "log": ["apache2.service"]}
        r = self.confirmed(who + "?user=prog", good, "Wrong PIN.")
        self.assertContains(r, 'value="eva-lu" checked')  # nothing is chosen again
        self.assertEqual(Job.objects.count(), 0)
        self.assertIsNone(views.queue(srv, "prog_who", [], None, {"user": "prog", **good})[0])  # never without PIN + 2FA
        Server.objects.update(agent_version="0.9.56")
        self.assertIn("needs an update of the agent", page(who + "?user=prog"))
        self.confirmed(who + "?user=prog", good)
        self.assertNotIn("Eva Low", page(add))
        Server.objects.update(agent_version="0.9.57", testing=False)
        self.confirmed(who + "?user=prog", good)
        self.assertEqual(Job.objects.count(), 0)
        Server.objects.update(testing=True)
        bob = get_user_model().objects.create_user("bob")
        self.client.force_login(bob)
        self.assertIn(self.confirmed(who + "?user=prog", good).status_code, (302, 403, 404))
        self.assertIn(self.client.get(who + "?user=prog").status_code, (302, 403, 404))
        self.assertEqual(Job.objects.count(), 0)
        self.client.force_login(self.admin)
        self.confirmed(who + "?user=prog", good)
        job = Job.objects.get()
        self.assertEqual((job.action, {k: job.params[k] for k in ("user", *good)}), ("prog_who", {"user": "prog", **good}))
        console = good
        Job.objects.update(status="sent")
        send()
        done()
        red = "changed it on the server"
        self.assertNotIn(red, page())
        self.assertIn("<strong>eva-lu</strong>", page())
        self.assertIn("only the menu", self.client.get(reverse("plugins:netbox_linux_agent:access", args=[self.srv.pk])).content.decode())
        self.assertFalse(AuditEvent.objects.filter(code="seen_ops_changed").exists())
        send(False)
        self.assertIn("ordinary console on the server instead of the menu", page())
        console = {**good, "people": ["bob-lu", "eva-lu"]}
        send()
        self.assertIn("who may enter it from the menu", page())
        self.assertEqual(AuditEvent.objects.filter(code="seen_ops_changed").count(), 1)
        console = good
        extra = {"root_ways": {"prog": ["cron: /opt/<b>x"], "": ["x"], "eva-lu": "x"}}
        send()
        self.assertIn("cron: /opt/&lt;b&gt;x", page())
        self.assertIn("way to root", page(who + "?user=prog"))
        # with a new account in one job
        self.confirmed(add, {"name": "prog2", "inner": "on", **good})
        self.assertEqual(Job.objects.latest("pk").params["who"], good)
        done("failed")
        # nobody any more
        self.confirmed(who + "?user=prog", {})
        self.assertEqual(Job.objects.latest("pk").params["people"], [])
        console = {}
        send()
        done()
        self.assertNotIn(red, page())
        # what a person did in the menu is hers
        now = int(timezone.now().timestamp())
        self.agent("events/", {"events": [{"kind": "console", "user": "eva-lu", "target": "prog", "text": "", "t": now, "n": 1}, {"kind": "menu_restart_failed", "user": "eva-lu", "target": "apache2.service", "text": "", "t": now, "n": 1}]})
        self.assertEqual({(e.code, e.person, e.target, e.ok) for e in AuditEvent.objects.filter(code__in=("ev_console", "ev_menu_restart_failed"))}, {("ev_console", lu, "prog", None), ("ev_menu_restart_failed", lu, "apache2.service", False)})
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:audit")), "Entered an account from the menu")

    def test_deleted_person_leaves_the_menu(self):
        from . import ops

        prog = {"name": "prog", "uid": 1010, "level": "user", "human": True, "shell": "", "home": "", "keys": [], "console": {"people": ["a-lu"], "restart": [], "log": []}}
        srv = Server.objects.get(pk=self.srv.pk)
        srv.users = [prog, {**prog, "name": "a-lu", "uid": 1011}]
        srv.frozen = {"prog": {"state": ops.state(prog)}}
        row = ops.seen(srv, [{**prog, "console": {}}])["frozen"]["prog"]
        self.assertEqual(ops.changes(row, {**prog, "console": {}}), [])

    def test_program_accounts(self):
        """An account of a program made from NetBox and closed from outside (owner, 0.9.56): PIN + 2FA, only test servers, frozen at once."""
        self.on()
        self.client.force_login(self.admin)
        url = lambda name: reverse("plugins:netbox_linux_agent:" + name, args=[self.srv.pk])  # noqa: E731
        page = lambda: self.client.get(url("ops")).content.decode()  # noqa: E731
        good = {"name": "Program1 ", "about": "<b>x</b>", "inner": "on"}
        add = lambda why="", **kw: self.confirmed(url("program_add"), {**good, **kw}, why)  # noqa: E731
        Server.objects.update(agent_version="0.9.56")
        self.assertIn("only on test servers", page())
        add()
        Server.objects.update(testing=True, agent_version="0.9.53")
        self.assertIn("needs an update of the agent", page())
        add()
        Server.objects.update(agent_version="0.9.56")
        self.assertIn("Add an account", page())
        for bad in ("", "x", "1a", "a b", "a*", "a,b", "root", "admin", "sudo", "nla-x", "jozko-la", "eva", "é", "a" * 33, "a\nb"):
            add(name=bad)
        r = add(why="Wrong PIN.")
        self.assertContains(r, 'value="program1"')  # nothing is typed again
        self.assertContains(r, "&lt;b&gt;x")
        self.assertEqual(Job.objects.count(), 0)
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertIn(add().status_code, (302, 403, 404))
        self.assertEqual(Job.objects.count(), 0)
        self.client.force_login(self.admin)
        self.assertRedirects(add(), url("ops"), fetch_redirect_response=False)
        job = Job.objects.get()
        self.assertEqual((job.action, job.params["user"], job.params["name"], job.params["inner"]), ("prog_add", "program1", "<b>x</b>", True))
        self.assertIsNone(views.queue(self.srv, "prog_add", [], None, {"user": "x"})[0])  # never without PIN + 2FA
        prog = {"name": "program1", "uid": 1007, "level": "user", "human": True, "login": True, "shell": "/bin/bash", "home": "/home/program1", "password": "locked", "keys": [], "local": True, "disabled": False, "system": False, "inner": "on"}
        send = lambda **kw: self.agent("inventory/", {**INV, "users": [*self.users, {**prog, **kw}]})  # noqa: E731
        done = lambda status="ok", out="account program1 (1007) made": (Job.objects.filter(status="queued").update(status="sent"), self.agent(f"job/{Job.objects.latest('pk').pk}/", {"status": status, "output": out}))  # noqa: E731
        frozen = lambda: Server.objects.get().frozen.get("program1")  # noqa: E731
        send(uid=1003)
        done("failed", "the account program1 is already here, nothing done")
        self.assertIsNone(frozen())  # it is not ours
        Job.objects.update(status="queued")
        send()
        done()
        self.assertEqual((frozen()["inner"], frozen()["by"]), (True, self.admin.username))
        self.assertIn("Login only from inside", page())
        self.assertNotIn("changed it on the server", page())
        add()  # it is there already
        self.assertEqual(Job.objects.count(), 1)
        for how in ("broken", ""):  # somebody changed sshd by hand
            send(inner=how)
            self.assertIn("it should be only from inside", page())
        send()
        self.assertNotIn("changed it on the server", page())
        n = AuditEvent.objects.filter(code="seen_ops_changed").count()
        # open it again: PIN + 2FA, frozen or not; no false alarm
        self.confirmed(url("ops") + "?user=program1", {"do": "inner_off"}, "Wrong PIN.")
        self.assertEqual(Job.objects.count(), 1)
        self.confirmed(url("ops") + "?user=program1", {"do": "inner_off"})
        self.assertEqual((Job.objects.latest("pk").action, Job.objects.latest("pk").params), ("prog_inner", {"user": "program1", "on": False}))
        send(inner="")
        done(out="open")
        self.assertFalse(frozen()["inner"])
        self.assertIn("Only from inside", page())
        self.confirmed(url("ops") + "?user=program1", {"do": "inner_on"})
        send()
        done(out="closed")
        self.assertTrue(frozen()["inner"])
        self.assertEqual(AuditEvent.objects.filter(code="seen_ops_changed").count(), n)
        self.confirmed(url("ops") + "?user=eva", {"do": "inner_on"})  # not operational
        self.assertEqual(Job.objects.count(), 3)
        self.client.post(reverse("plugins:netbox_linux_agent:account", args=["user_lock"]), {"target": f"{self.srv.pk}:program1"})
        self.assertEqual(Job.objects.count(), 3)  # frozen
        for x in ("prog_add", "prog_inner"):
            self.assertEqual(self.client.get(reverse("plugins:netbox_linux_agent:account", args=[x])).status_code, 404)

    def test_rights_with_sudo(self):
        """Some rights of root for a person (owner, 0.9.60): only chosen from what the server has, only with PIN + 2FA."""
        self.on()
        self.client.force_login(self.admin)
        eva = Person.objects.create(name="Eva", login="eva-lu", kind="lu")
        user = lambda name, **k: {"name": name, "uid": 1001, "gecos": "", "home": "/home/" + name, "shell": "/bin/bash", "groups": [], "sudo": [], "level": "user", "login": True, "human": True, "password": "locked", "ssh_keys": [], "keys": [], "disabled": False, "local": True, "last_login": 0, "code": {"state": "on"}, **k}  # noqa: E731
        services = [{"name": x, "state": "active", "sub": "running", "enabled": "enabled", "description": ""} for x in ("apache2.service", "ssh.service")]
        Server.objects.update(testing=True, enabled=True, accounts_on=True, allow_accounts=True, agent_version="0.9.60", services=services, users=[user("eva-lu"), user("root1", level="admin"), user("prog")])
        for n, p in (("eva-lu", eva), ("root1", eva)):
            AccountOwner.objects.create(server=self.srv, username=n, person=p)
        url = reverse("plugins:netbox_linux_agent:rights", args=[self.srv.pk]) + "?user="
        good = {"restart": ["apache2.service"], "log": ["apache2.service"], "update": "on"}
        text = self.client.get(url + "eva-lu").content.decode()
        self.assertIn('value="apache2.service"', text)
        self.assertNotIn('value="ssh.service"', text)
        self.assertEqual(self.client.get(url + "nobody").status_code, 404)
        for name, data in (("eva-lu", {"restart": ["ssh.service"]}), ("eva-lu", {"log": ["x; id"]}), ("root1", good), ("prog", good)):
            self.confirmed(url + name, data)
        self.assertContains(self.confirmed(url + "eva-lu", good, "Wrong PIN."), 'name="update" checked')
        for field, value in (("testing", False), ("agent_version", "0.9.59"), ("accounts_on", False)):
            was = getattr(Server.objects.get(), field)
            Server.objects.update(**{field: value})
            self.confirmed(url + "eva-lu", good)
            Server.objects.update(**{field: was})
        self.assertIsNone(views.queue(Server.objects.get(), "sudo_set", [], None, {"user": "eva-lu"})[0])
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertIn(self.confirmed(url + "eva-lu", good).status_code, (302, 403, 404))
        self.client.force_login(self.admin)
        self.assertEqual(Job.objects.count(), 0)
        self.confirmed(url + "eva-lu", good)
        job = Job.objects.get()
        self.assertEqual((job.action, {k: v for k, v in job.params.items() if k != "note"}), ("sudo_set", {"user": "eva-lu", "restart": ["apache2.service"], "log": ["apache2.service"], "update": True, "reboot": False}))
        from .services import clean_inventory
        self.assertEqual(clean_inventory({"users": [user("eva-lu", rights={"restart": ["b"], "log": "x", "update": 1, "reboot": True, "x": 1})]})[0]["users"][0]["rights"], {"restart": ["b"], "log": [], "update": False, "reboot": True})

    def confirmed(self, url, data, why=""):
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value=why):
            return self.client.post(url, data)

    def test_caretakers(self):
        """A department with ALL its people, nobody without a department; one main person, others solve and add (owner, 0.9.54)."""
        self.on()
        self.client.force_login(self.admin)
        it = ContactGroup.objects.create(name="IT", slug="it")
        apps, net = (ContactGroup.objects.create(name=n, slug=n.lower(), parent=it) for n in ("Apps", "Net"))
        people = [Contact.objects.create(name=f"Man{i}", phone=f"0911{i}") for i in range(10)]
        for x in people:
            x.groups.set([net])
        lost, low = Contact.objects.create(name="Lost"), Contact.objects.create(name="<Low>")
        low.groups.set([apps])
        url, page, ops_ = (reverse("plugins:netbox_linux_agent:" + n, args=a) for n, a in (("caretakers", [self.srv.pk]), ("important", []), ("ops", [self.srv.pk])))
        Server.objects.update(frozen={"eva": {}})
        self.assertEqual(self.client.get(url + "?user=nobody").status_code, 404)
        url += "?user=eva"
        html = lambda x=url: self.client.get(x, follow=True).content.decode()  # noqa: E731
        self.assertIn("IT / Net", html())
        self.assertNotIn("Man1", html())  # nobody without a department
        self.assertRedirects(self.client.post(url, {"groups": [net.pk]}), url)
        self.assertEqual([html().count(f"<strong>Man{i}</strong>") for i in range(10)], [1] * 10)
        self.assertNotIn("Lost", html())
        self.assertNotIn("Low", html())
        for bad in (lost.pk, low.pk, "x", "", 999999):
            self.assertEqual(self.client.post(url, {"main": bad}).status_code, 404)
        self.assertEqual(self.client.post(url, {"groups": ["999999"]}).status_code, 404)
        self.assertIn("not set", html(ops_))
        self.assertIn("People:</strong>", html(ops_))
        self.assertIn("Man5 · 09115", html(ops_))
        self.client.post(url, {"main": people[1].pk})
        self.client.post(url, {"main": people[2].pk})  # only one is the main one
        self.client.post(url, {"works": people[3].pk})
        self.client.post(url, {"works": people[4].pk})
        self.client.post(url, {"works": people[4].pk})  # the second click takes it away
        self.assertEqual([*Caretaker.objects.exclude(contact=None).values_list("contact__name", "role")], [("Man2", "main"), ("Man3", "works")])
        self.assertContains(self.client.get(reverse("plugins:netbox_linux_agent:audit")), "eva: IT / Net; main: Man2; solves and adds: Man3")
        self.assertEqual((Job.objects.count(), Person.objects.count()), (0, 0))  # an information only
        for where in (page, ops_, page + f"?group={it.pk}", page + f"?group={net.pk}", page + "?q=man7"):
            text = html(where)
            self.assertLess(text.index("Man2 · 09112"), text.index("Man3 · 09113"))
            self.assertLess(text.index("Man3 · 09113"), text.index("Others:</strong>"))
            self.assertNotIn('data-more="care-', text)
            self.assertIn("Man9", text)
            self.assertNotIn("Lost", text)
        for where in (page + f"?group={apps.pk}", page + "?q=zzz"):
            self.assertContains(self.client.get(where), "Nothing yet")
        Server.objects.update(frozen={})
        self.assertIn("IT / Net</span> · Man2", html(reverse("plugins:netbox_linux_agent:access", args=[self.srv.pk])))
        self.client.post(url, {"groups": [it.pk]})  # the department above: also the people under it, the roles stay
        self.assertIn("&lt;Low&gt;", html())
        self.assertEqual(Caretaker.objects.count(), 3)
        # who leaves the department in the contacts leaves it here
        people[2].groups.clear()
        Server.objects.update(frozen={"eva": {}})
        self.assertNotIn("Man2", html(ops_))
        self.assertIn("not set", html(ops_))
        self.client.post(url, {"groups": [apps.pk]})
        self.assertEqual(Caretaker.objects.count(), 1)  # the roles of the other department are gone
        self.client.post(url, {})
        self.assertEqual(Caretaker.objects.count(), 0)
        # chosen by name before, without a department in the contacts: shown as soon as the person has one
        Caretaker.objects.create(server=self.srv, username="eva", contact=lost, role="works")
        self.assertNotIn("Lost", html(ops_))
        lost.groups.set([apps])
        self.assertIn("IT / Apps /</span> Lost", html(ops_))

    def test_new_key_has_an_owner(self):
        self.on()
        self.client.force_login(self.admin)
        eva, data = self.whose(), {"target": self.target, "key": KEY}
        fero = Person.objects.create(name="Fero", login="fero", email="f@firma.sk", phone="1", source="user")
        old = Person.objects.create(name="Old", login="old", email="o@firma.sk", phone="1", source="user", ended=timezone.now())
        for bad in ("", "x", str(old.pk), "999999"):
            self.assertContains(self.client.post(self.add, {**data, "person": bad}), "Choose whose key it is")
        self.client.post(self.add, {"key": KEY, "person": eva.pk})  # no server ticked
        self.assertEqual((Job.objects.count(), KeyOwner.objects.count()), (0, 0))
        self.client.post(self.add, {**data, "target": f"{self.srv.pk}:root", "person": eva.pk, "service": "on"})  # root too
        o = KeyOwner.objects.get()
        self.assertEqual((o.person, o.service, o.fp, Job.objects.get().params["user"]), (eva, True, accounts.key_info(KEY)["fp"], "root"))
        Job.objects.all().delete()
        self.assertContains(self.client.post(self.add, {**data, "person": fero.pk}), "already belongs to: Eva")
        self.assertEqual(Job.objects.count(), 0)

    def test_person_made_on_the_way(self):
        """A contact chosen while adding a key: back to the key with the person selected."""
        Settings.objects.update_or_create(pk=1, defaults={"people_from": "both"})
        self.on()
        self.client.force_login(self.admin)
        c = Contact.objects.create(name="Jozko", email="j@firma.sk", phone="1")
        add = reverse("plugins:netbox_linux_agent:person_add_contact", args=[c.pk])
        page = self.client.get(reverse("plugins:netbox_linux_agent:person_choose"), {"next": self.add + "?server=1"})
        self.assertContains(page, add + "?next=")
        r = self.client.post(add + "?next=" + self.add + "%3Fserver%3D1", {"login": "jozko"})
        self.assertEqual(r.url, f"{self.add}?server=1&person={Person.objects.get().pk}")
        self.assertContains(self.client.get(r.url), " selected>Jozko (jozko)")
        for bad in ("https://evil.com", "//evil.com", "/logout/"):
            self.assertNotContains(self.client.get(reverse("plugins:netbox_linux_agent:person_choose"), {"next": bad}), 'name="next"')

    def test_key_only_somewhere(self):
        """One key on more servers: the page shows every place and only the ticked ones change."""
        self.on()
        users = [dict(u) for u in self.users]
        users[0]["keys"] = users[1]["keys"] = [{"type": "ssh-ed25519", "fp": "SHA256:abc", "comment": "eva@pc", "bits": 256, "paused": False}]
        self.agent("inventory/", {**INV, "users": users})
        other, key = self.make("web2")
        self.agent("inventory/", {**INV, "users": users}, key=key)
        Server.objects.filter(pk=other.pk).update(allow_accounts=True)  # not chosen for managing
        self.client.force_login(self.admin)
        page = self.client.get(reverse("plugins:netbox_linux_agent:keys"))
        self.assertIn("no-store", page["Cache-Control"])
        html = page.content.decode()
        for value, able in ((f"{self.srv.pk}:eva", True), (f"{self.srv.pk}:root", True), (f"{other.pk}:eva", False)):
            box = re.search(f'<input[^>]*value="{value}"[^>]*>', html)[0]
            self.assertEqual("disabled" in box, not able, value)
        url = reverse("plugins:netbox_linux_agent:account", args=["key_pause"]) + "?fp=SHA256%3Aabc"
        self.client.post(url, {"target": [self.target, f"{other.pk}:eva"]})
        self.assertEqual([(j.server_id, j.params["user"]) for j in Job.objects.all()], [(self.srv.pk, "eva")])
        Job.objects.all().delete()
        self.client.post(url, {"target": [self.target, f"{self.srv.pk}:root"]})  # two users of one server
        self.assertEqual(sorted(j.params["user"] for j in Job.objects.all()), ["eva", "root"])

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
        self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 0)
        self.client.post(url, {"shown": self.srv.pk, "pk": self.srv.pk})
        self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(list(AuditEvent.objects.filter(code__startswith="accounts_").values_list("code", flat=True)), ["accounts_on", "accounts_off"])

    def test_switch_of_one_server(self):
        """The button on the page of a server never touches another one."""
        self.on()
        other = Server.objects.create(name="other", status="approved")
        Server.objects.update(accounts_on=False)
        url, tab = (reverse(f"plugins:netbox_linux_agent:{n}", args=a) for n, a in (("accounts_here", [self.srv.pk]), ("access", [self.srv.pk])))
        self.client.force_login(get_user_model().objects.create_user("bob"))
        self.assertEqual(self.client.post(url, {"on": "1"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(tab), f'action="{url}"')
        self.assertEqual(self.client.get(url).status_code, 200)
        for on in (True, False):
            self.assertRedirects(self.client.post(url, {"on": "1" if on else "0"}), tab)
            self.srv.refresh_from_db()
            other.refresh_from_db()
            self.assertEqual((self.srv.accounts_on, other.accounts_on), (on, False))
        self.assertEqual(AuditEvent.objects.filter(code__startswith="accounts_").count(), 2)
        Server.objects.update(accounts_on=True, allow_accounts=True, users=self.users)
        page = self.client.get(self.add, {"server": self.srv.pk, "user": "eva"})  # the same with a key: only this server is there
        self.assertContains(page, f'value="{self.target}"')
        self.assertNotContains(page, f'value="{other.pk}:eva"')
        self.client.post(f"{self.add}?server={self.srv.pk}", {"target": f"{other.pk}:eva", "key": KEY, "person": self.whose().pk})
        self.assertFalse(Job.objects.exists())
        self.assertContains(self.client.get(self.add), f'value="{other.pk}:eva"')  # from SSH keys: all of them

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

    def test_source(self):
        self.on()
        Server.objects.update(system={"manager": "apt"})
        self.client.force_login(self.admin)
        add, good = reverse("plugins:netbox_linux_agent:source_add"), {"do": "save", "name": "firma-x", "url": "http://repo.firma.sk/deb/", "suite": "", "components": "main", "key": PGP_KEY, "packages": "program"}
        for bad in ({"name": "../x"}, {"url": "file:/x"}, {"suite": "a\nTrusted: yes"}, {"components": ""}, {"key": "x"}, {"key": PGP_KEY.replace("PUBLIC", "PRIVATE")}, {"packages": "-o"}):
            self.client.post(add, {**good, **bad})
        self.assertFalse(Source.objects.exists())
        page = self.client.post(add, good, follow=True)
        source = Source.objects.get()
        self.assertEqual((source.fingerprint, source.url), ("6420F7C1A79B92E8DB6CF7CCC2D4FDC6576D77F5", "http://repo.firma.sk/deb"))
        self.assertContains(page, source.fingerprint)
        with mock.patch("netbox_linux_agent.pgp.download", return_value=PGP_KEY.encode()) as get:  # the key from its address
            self.client.post(source.get_absolute_url(), {**good, "key": "https://repo.firma.sk/key.asc"})
            get.assert_called_once()
        url, srv = source.get_absolute_url(), {"pk": self.srv.pk}
        self.agent("checkin/", {"version": __version__, "allow_accounts": True})
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="Wrong PIN."):
            self.assertContains(self.client.post(url, {"do": "set", **srv}, follow=True), "Wrong PIN.")
        self.client.post(reverse("plugins:netbox_linux_agent:server_run", args=[self.srv.pk]), {"action": "source_set"})
        self.assertFalse(Job.objects.exists())

        def run(do, status, on):
            with mock.patch("netbox_linux_agent.accounts.confirm", return_value=""):
                self.client.post(url, {"do": do, **srv})
            job = self.agent("checkin/", {"version": __version__, "allow_accounts": True})["job"]
            self.assertEqual((job["action"], job["params"]["name"], job["params"]["key"]), ("source_" + do, "firma-x", PGP_KEY))
            self.agent(f"job/{job['id']}/", {"status": status, "base": {"source_on": on}})

        run("set", "failed", False)
        self.assertFalse(source.places.exists())
        run("set", "ok", True)
        self.assertTrue(source.places.get().ok)
        self.client.post(url, {"do": "delete"})
        self.assertTrue(Source.objects.exists())  # still on a server
        self.client.post(url, {**good, "packages": "program second", "name": "other"})
        self.assertContains(self.client.get(url), "changed since then")
        self.assertEqual(Source.objects.get().name, "firma-x")
        run("off", "ok", False)
        Server.objects.update(no_update=True, no_update_reason="old ERP")
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value=""):
            self.client.post(url, {"do": "set", **srv})
        self.assertFalse(Job.objects.filter(status="queued").exists())
        self.client.post(url, {"do": "delete"})
        self.assertFalse(Source.objects.exists())


class Tips(TestCase):
    def test_every_button_says_what_it_does(self):
        """The mouse over a button shows what happens after the click (owner, 0.9.43): title, or the question of data-ask. A new button needs it too."""
        from pathlib import Path

        tag = re.compile(r'<(button|a)\b((?:"(?:\{%.*?%\}|\{\{.*?\}\}|[^"])*"|\{%.*?%\}|\{\{.*?\}\}|[^>"])*)>', re.S)
        n, bad = 0, []
        for f in sorted((Path(__file__).parent / "templates/netbox_linux_agent").glob("*.html")):
            for kind, inside in tag.findall(f.read_text()):
                if kind == "a" and "btn" not in inside:
                    continue
                n += 1
                if 'title="' not in inside and 'data-ask="' not in inside:
                    bad.append((f.name, inside[:90]))
        self.assertEqual(bad, [])
        self.assertGreater(n, 150)


class Persons(Base):
    """With a mocked gate and mail server, on the server of Accounts with eva and her key."""
    on, whose = Accounts.on, staticmethod(Accounts.whose)

    def setUp(self):
        Accounts.setUp(self)
        self.on()
        self.sent = []
        Settings.objects.update(people_from="both")
        self.enterContext(mock.patch("netbox_linux_agent.mailer.problem", return_value=""))
        self.enterContext(mock.patch("netbox_linux_agent.mailer.send", side_effect=lambda *a, **k: self.sent.append(a)))
        self.contact = Contact.objects.create(name="Jozko Novak", email="Jozko@firma.sk", phone="+421 900 111 222")
        self.client.force_login(self.admin)

    def url(self, name, *args):
        return reverse(f"plugins:netbox_linux_agent:{name}", args=args)

    def person(self):
        self.client.post(self.url("person_add_contact", self.contact.pk), {"login": "eva", "name": "Hacker", "email": "x@evil.com", "phone": "1"})
        return Person.objects.get(contact=self.contact)

    def do(self, p, action, **data):
        r = self.client.post(self.url("person", p.pk), {"do": action, **data}, follow=True)
        p.refresh_from_db()
        return r

    def at(self, do, **data):
        """A button of the tab Access."""
        return self.client.post(self.url("access", self.srv.pk), {"do": do, "sure": "1", **data}, follow=True)

    def pin(self):
        return re.search(r"^([A-Z2-9]{8})$", self.sent[-1][2], re.M)[1]

    def test_dates_as_chosen(self):
        """Every date looks like the settings say, never like Django wants (owner, 0.9.38)."""
        for f in (Path(__file__).parent / "templates").rglob("*.html"):
            for x in re.findall(r"{{[^}]*}}", f.read_text()):
                if re.search(r"unixtime|\.(created|finished|changed|ended|since|last_seen|last_inventory|programs_at|pin_until|alarm_at)\b", x) and "form." not in x:
                    self.assertRegex(x, r"\|(dts?|day|ago)\b", f.name)
        self.srv.refresh_from_db()  # 31.12.2025 13:00 UTC
        Server.objects.filter(pk=self.srv.pk).update(users=[{**u, "last_login": 1767186000} for u in self.srv.users])
        for style, text in (("eu", "Last login to this server: 31.12.2025 13:00"), ("us", "Last login to this server: 12/31/2025 1:00 PM")):
            Settings.objects.update_or_create(pk=Settings.load().pk, defaults={"time_format": style})
            self.assertContains(self.client.get(self.url("access", self.srv.pk)), text)

    def test_add(self):
        p = self.person()
        self.assertEqual((p.name, p.email, p.phone, p.login), ("Jozko Novak", "jozko@firma.sk", "+421 900 111 222", "eva"))  # copied, the browser cannot change it
        self.assertEqual(self.client.get(self.url("person_add_contact", self.contact.pk)).status_code, 404)  # not twice
        again = Contact.objects.create(name="Copy", email="jozko@firma.sk", phone="1")
        self.assertContains(self.client.post(self.url("person_add_contact", again.pk), {"login": "copy"}), "Another person has this mail")
        shared = Contact.objects.create(name="Support", email="podpora@firma.sk", phone="1")
        self.assertContains(self.client.post(self.url("person_add_contact", shared.pk), {"login": "sup"}), "shared mailbox")
        plain = Contact.objects.create(name="No mail")
        for login in ("root", "Feró", "a b", "-x"):
            self.client.post(self.url("person_add_contact", plain.pk), {"login": login, "email": "a@b.sk", "phone": "1"})
        self.assertEqual(Person.objects.count(), 1)

    def test_login_stays_name_changes(self):
        """The login is tied to the human for ever; a new login = the old person ends, a new one is made."""
        p, edit = self.person(), {"phone": "1", "name": "Jozko Novak"}
        self.client.post(self.url("person_edit", p.pk), {**edit, "login": "AB123456"})
        p.refresh_from_db()
        self.assertEqual(p.login, "ab123456")
        AccountOwner.objects.create(server=self.srv, username="ab123456", person=p)
        Contact.objects.filter(pk=self.contact.pk).update(name="Jozko Vydaty")
        self.assertContains(self.client.get(p.get_absolute_url()), "The name in NetBox is different now")
        self.client.post(self.url("person_edit", p.pk), {**edit, "login": "other", "name": "Jozko Vydaty"})
        p.refresh_from_db()
        self.assertEqual((p.login, p.name), ("ab123456", "Jozko Vydaty"))
        self.assertTrue(AuditEvent.objects.filter(code="person_edit", detail__contains="Jozko Novak -> Jozko Vydaty").exists())
        self.assertEqual(self.client.get(self.url("person_add_contact", self.contact.pk)).status_code, 404)
        self.do(p, "end")
        self.assertContains(self.client.post(self.url("person_add_contact", self.contact.pk), {"login": "ab123456"}), "already exists")
        self.client.post(self.url("person_add_contact", self.contact.pk), {"login": "ab777777"})
        new = Person.objects.get(login="ab777777")
        p.refresh_from_db()
        self.assertEqual((new.contact, new.email, p.contact, p.email), (self.contact, p.email, None, p.email))
        self.assertContains(self.do(p, "reopen"), "already has a new person")
        self.assertTrue(p.ended)

    def test_user_and_contact_are_one(self):
        user = get_user_model().objects.create_user("jozko", email="jozko@firma.sk", first_name="Jozko")
        self.client.post(self.url("person_add_user", user.pk), {"login": "jozko"})
        p = Person.objects.get()
        self.assertEqual((p.user, p.contact, p.phone), (user, self.contact, "+421 900 111 222"))
        self.assertNotContains(self.client.get(self.url("person_choose")), "jozko")

    def test_filters(self):
        group = ContactGroup.objects.create(name="G", slug="g")
        Tenant.objects.create(name="TENANT9", slug="t")
        inner = ContactGroup.objects.create(name="I", slug="i", parent=group)
        fero = Contact.objects.create(name="Fero")
        fero.groups.add(inner)
        page = self.client.get(self.url("person_choose") + f"?group={group.pk}")
        self.assertContains(page, "Fero")
        self.assertNotContains(page, "Jozko")
        self.assertNotContains(page, "TENANT9")  # company = contact group, never a tenant
        self.assertContains(page, ">· I</option>")  # the tree of NetBox
        self.assertContains(page, "G / I")

    def test_tree(self):
        """A person is chosen from the contact groups: every level, also an empty one, and the contacts under them."""
        rows = lambda **x: [(r["pad"], r.get("group") or (r.get("person") or r["contact"]).name) for r in companies.people_tree(self.admin, **x)[0]]  # noqa: E731
        a = ContactGroup.objects.create(name="GLOBAL", slug="a")
        b = ContactGroup.objects.create(name="IT", slug="b", parent=a)
        c = ContactGroup.objects.create(name="Network", slug="c", parent=b)
        ContactGroup.objects.create(name="Empty", slug="d", parent=c)
        self.assertEqual(rows()[-2:], [(1, "Without a group"), (3, "Jozko Novak")])
        self.contact.groups.add(c)
        tree = [(1, "GLOBAL"), (3, "IT"), (5, "Network"), (7, "Jozko Novak"), (7, "Empty")]
        self.assertEqual([r for r in rows() if r in tree], tree)
        self.assertEqual(rows(q="jozko"), tree[:4])
        self.assertEqual(rows(group=str(c.pk)), tree[2:])
    def test_envelope(self):
        """On paper: never changes by itself, mails only to the chosen people until somebody confirms the new one."""
        from netbox_user_pin import crypto, service

        U, page = get_user_model(), self.url("envelope", self.srv.pk)
        me = U.objects.create_superuser("me", "me@firma.sk")
        U.objects.create_superuser("other", "other@firma.sk")
        supplier = U.objects.create_user("supplier", "supplier@else.sk")
        ready = {"version": __version__, "allow_accounts": True}
        self.agent("checkin/", ready)
        Server.objects.update(testing=True)

        def rec():
            return RootPassword.objects.get()

        def plain():
            return crypto.decrypt(rec().secret, b"netbox_linux_agent:root:%d" % self.srv.pk)

        def remind():
            self.sent.clear()
            envelope.remind()
            return [m[0] for m in self.sent]

        def make(confirm=""):
            with mock.patch("netbox_linux_agent.accounts.confirm", return_value=confirm):
                return self.client.post(page, {"do": "make"}, follow=True)

        def done(status="ok"):
            job = self.agent("checkin/", ready)["job"]
            self.agent(f"job/{job['id']}/", {"status": status})

        r = self.client.post(page, {"do": "people", "mail_to": [supplier.pk]})
        self.assertEqual(r.status_code, 200)  # a supplier cannot be chosen
        self.client.post(page, {"do": "people", "mail_to": [me.pk]})
        rec().users.add(self.admin)
        self.assertContains(make("Wrong PIN."), "Wrong PIN.")
        self.assertFalse(Job.objects.exists())
        make()
        self.assertEqual([m[0] for m in self.sent], ["me@firma.sk"])  # at once
        self.assertEqual(self.client.post(page, {"do": "stored"}).status_code, 404)  # not on the server yet
        self.assertNotContains(self.client.get(page), 'value="make"')  # nothing a browser could fill in while the page waits
        done()
        first = plain()
        self.assertContains(self.client.get(page), "The last mail was sent")
        rec().mail_to.clear()
        self.assertContains(self.client.get(page), "Nobody is chosen")
        rec().mail_to.add(me)
        r = self.client.get(page)  # somebody may stand behind: first a warning and the PIN, every time
        self.assertContains(r, "nobody stands behind you")
        self.assertNotContains(r, first[:4])

        def show(why=""):
            with mock.patch("netbox_linux_agent.accounts.confirm", return_value=why):
                self.client.post(page, {"do": "show"})
            return self.client.get(page)

        self.assertNotContains(show("Wrong PIN."), f">{first[:4]}</span>")
        r = show()
        self.assertContains(r, f">{first[:4]}</span>")
        self.assertNotContains(self.client.get(page), f">{first[:4]}</span>")
        self.assertContains(r, "<svg")
        self.assertEqual(r["Referrer-Policy"], "same-origin")
        self.assertIn("no-store", r["Cache-Control"])
        self.assertEqual(AuditEvent.objects.filter(code="envelope_shown").count(), 1)
        self.client.post(page, {"do": "again"})  # somebody saw it: a new one with one click
        self.assertNotContains(self.client.get(page), f">{first[:4]}</span>")
        done()
        self.assertNotEqual(plain(), first)
        first = plain()
        self.assertContains(show(), f">{first[:4]}</span>")
        rec().users.add(me)
        self.client.force_login(me)
        self.assertNotContains(show(), f">{first[:4]}</span>")
        self.assertEqual(self.client.post(page, {"do": "again"}).status_code, 404)  # only who made it
        self.client.force_login(self.admin)
        self.client.post(page, {"do": "make"})
        self.assertEqual(remind(), [])  # an hour to print it
        RootPassword.objects.update(made=timezone.now() - timedelta(days=1), told=timezone.now() - timedelta(days=1))
        self.assertEqual((remind(), remind()), (["me@firma.sk"], []))  # once a day
        RootPassword.objects.update(told=timezone.now() - timedelta(hours=6))
        self.assertEqual(remind(), [])
        Settings.objects.filter(pk=1).update(envelope_hours=6)
        self.assertEqual((remind(), remind()), (["me@firma.sk"], []))
        Settings.objects.filter(pk=1).update(envelope_hours=24)
        self.sent.clear()
        self.client.post(page, {"do": "stored"})
        self.assertEqual([(m[0], "printed and stored" in m[1], first in str(m)) for m in self.sent], [("me@firma.sk", True, False)])
        self.assertEqual((envelope.state(rec()), remind()), ("ok", []))
        self.assertNotContains(self.client.get(page), f">{first[:4]}</span>")

        # somebody looks: a mail at once, the password stays
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value=""):
            self.client.post(page, {"do": "show"}, follow=True)
        self.assertEqual([m[0] for m in self.sent], ["me@firma.sk"])
        RootPassword.objects.update(seen=timezone.now() - timedelta(days=9), told=timezone.now() - timedelta(days=1))
        self.assertIsNone(self.agent("checkin/", ready)["job"])
        self.assertEqual((plain(), envelope.state(rec()), remind()), (first, "seen", ["me@firma.sk"]))
        self.assertNotIn(first, str(self.sent))

        RootPassword.objects.update(seen=None)  # restored from an old copy: the same password again, the paper stays valid
        rootpw.reinstalled(self.srv, paper=True)
        rootpw.change_after_restore(self.srv)
        done()
        self.assertEqual((plain(), envelope.state(rec())), (first, "ok"))
        RootPassword.objects.update(stored=timezone.now() - timedelta(days=400), told=None)
        self.assertEqual(remind(), ["me@firma.sk"])
        make()
        done()
        self.assertNotEqual(plain(), first)
        self.assertEqual(envelope.state(rec()), "new")
        Settings.objects.filter(pk=1).update(envelope_stored_mail=False)
        self.sent.clear()
        self.client.post(page, {"do": "stored"})
        self.assertEqual((envelope.state(rec()), self.sent), ("ok", []))

    def test_menu_stays_open(self):
        """NetBox opens the group of the menu whose item is at the start of the address."""
        from .navigation import menu
        from .urls import urlpatterns

        items = [reverse(i.link).partition("/linux-agent/")[2] for g in menu.groups for i in g.items]
        for p in urlpatterns:
            route = str(p.pattern).lstrip("^")
            if p.name not in ("live", "agent_fetch"):  # not pages: data, and a button that goes back
                self.assertTrue(any(route.startswith(i) for i in items), route)

    def test_no_window_of_the_browser(self):
        """The owner wants every question on the page itself (laAsk in base.html)."""
        for x in (Path(__file__).parent / "templates").rglob("*.html"):
            self.assertNotRegex(x.read_text(), r"\b(confirm|alert|prompt)\(", x.name)

    def test_who_sees_the_password(self):
        """The only place is the envelope: its list says who sees the password, an administrator or who gets the mails does not."""
        from netbox_user_pin import crypto, service

        U = get_user_model()
        bob, boss = U.objects.create_superuser("bob", "bob@firma.sk"), U.objects.create_superuser("boss", "boss@firma.sk")
        page, show = (reverse(f"plugins:netbox_linux_agent:{x}", args=[self.srv.pk]) for x in ("envelope", "root_password_show"))
        ready = {"version": __version__, "allow_accounts": True}

        def post(user, why="", **data):
            self.client.force_login(user)
            with mock.patch("netbox_linux_agent.accounts.confirm", return_value=why):
                return self.client.post(page, data, follow=True)

        def shown(user, why=""):  # the administrator gives PIN and 2FA on the tab
            self.client.logout()
            r = post(user, why, do="show")
            if r.status_code == 200 and not why:
                self.assertRedirects(self.client.get(show), page, fetch_redirect_response=False)  # F5: hidden
            return r

        def rec():
            return RootPassword.objects.get()

        def plain(x):
            return crypto.decrypt(x, b"netbox_linux_agent:root:%d" % self.srv.pk)

        self.agent("checkin/", ready)
        Server.objects.update(testing=True)
        post(self.admin, do="people", mail_to=[boss.pk])
        self.assertContains(post(bob, do="make"), "Add yourself to the list first")
        self.assertContains(post(self.admin, "Wrong PIN.", do="viewers", users=[bob.pk]), "Wrong PIN.")
        self.assertFalse(rec().users.exists())
        post(self.admin, do="viewers", users=[bob.pk])
        self.assertEqual([(m[0], "+ bob" in m[2]) for m in self.sent], [("boss@firma.sk", True)])
        self.assertContains(post(self.admin, do="make"), "Add yourself to the list first")
        Server.objects.update(testing=False)
        self.assertContains(post(bob, do="make"), "only on test servers")
        Server.objects.update(testing=True)
        self.assertFalse(Job.objects.exists())

        post(bob, do="make")
        job = self.agent("checkin/", ready)["job"]
        first = plain(rec().pending[0])
        self.assertFalse([m for m in self.sent if first in str(m)])
        self.assertEqual(job["params"]["hash"], rootpw.sha512_crypt(first, job["params"]["hash"].split("$")[2]))
        self.assertNotIn(first, json.dumps(job) + str(rec().pending))
        self.assertEqual(self.client.get(self.url("account", "root_password")).status_code, 404)
        self.agent(f"job/{job['id']}/", {"status": "ok"})
        self.assertEqual((plain(rec().secret), rec().pending, Job.objects.get().params), (first, [], {"user": "root"}))

        for user in (self.admin, boss):  # administrators, one of them gets the mails
            self.assertEqual(shown(user).status_code, 404)
            r = self.client.get(page)
            self.assertNotContains(r, 'value="show"')
            self.assertNotContains(r, first[:4])
            self.assertEqual(post(user, do="stored").status_code, 404)
        r = shown(bob, "Wrong PIN.")
        self.assertContains(r, "Wrong PIN.")
        self.assertContains(r, "Careful, the password will be shown")
        self.assertNotContains(r, first[:4])
        self.sent.clear()
        r = shown(bob)  # not in the safe yet: the sheet to print it, later than half an hour too
        self.assertContains(r, f">{first[:4]}</span>")
        self.assertContains(r, 'value="stored"')
        self.assertIn("no-store", r["Cache-Control"])
        self.assertEqual(self.sent, [])
        post(bob, do="stored")
        self.sent.clear()
        r = shown(bob)
        self.assertContains(r, "data-password")
        self.assertNotContains(r, 'value="stored"')
        self.assertEqual(([m[0] for m in self.sent], envelope.state(rec())), (["boss@firma.sk"], "seen"))
        self.assertEqual(AuditEvent.objects.filter(code="root_shown", username="bob", ok=True).count(), 2)
        self.assertFalse(AuditEvent.objects.filter(detail__contains=first).exists())

        eve = U.objects.create_user("eve")  # chosen, no administrator: the tab has only the button
        may = ObjectPermission.objects.create(name="look", actions=["view"])
        may.object_types.add(ObjectType.objects.get_for_model(Server))
        may.users.add(eve)
        self.client.force_login(eve)
        with mock.patch("netbox_linux_agent.accounts.can_view", return_value=True), mock.patch("netbox_linux_agent.rootpw.can_view", return_value=True), mock.patch("netbox_linux_agent.accounts.entry_gate", return_value=None):
            self.assertNotContains(self.client.get(self.srv.get_absolute_url()), page)
            self.assertNotEqual(self.client.get(page).status_code, 200)
            rec().users.add(eve)
            self.assertContains(self.client.get(self.srv.get_absolute_url()), page)
            r = self.client.get(page)
            self.assertContains(r, show)
            with mock.patch.object(service, "has_2fa", return_value=False):
                self.assertRedirects(self.client.get(show), page, fetch_redirect_response=False)
            with mock.patch.object(service, "has_2fa", return_value=True), mock.patch("netbox_user_pin.mixins.step_up_gate", return_value=HttpResponse("PIN?")):
                self.assertEqual(self.client.get(show).content, b"PIN?")
            for x in ("make", "viewers", "people"):
                self.assertNotContains(r, f'value="{x}"')
            self.assertNotEqual(self.client.post(page, {"do": "make"}).status_code, 200)
        self.assertEqual(Job.objects.count(), 1)

        RootPassword.objects.update(seen=None)  # bob saw it and may not any more: a new envelope is needed
        self.assertEqual(envelope.state(rec()), "ok")
        r = post(self.admin, do="viewers", users=[self.admin.pk])
        self.assertContains(r, "bob knows the password")
        self.assertEqual((envelope.state(rec()), shown(bob).status_code), ("left", 404))
        self.sent.clear()
        RootPassword.objects.update(told=None)
        envelope.remind()
        self.assertIn("bob knows the password", self.sent[0][2])
        post(self.admin, do="make")
        job = self.agent("checkin/", ready)["job"]
        self.agent(f"job/{job['id']}/", {"status": "failed"})  # both stay: better one more than none
        self.assertEqual((plain(rec().secret), len(rec().pending)), (first, 1))
        post(self.admin, do="make")
        job = self.agent("checkin/", ready)["job"]
        self.agent(f"job/{job['id']}/", {"status": "ok"})
        post(self.admin, do="stored")
        self.assertEqual((envelope.state(rec()), plain(rec().secret) == first), ("ok", False))
        post(self.admin, do="make")
        self.client.post(reverse("plugins:netbox_linux_agent:job_cancel", args=[Job.objects.first().pk]))
        self.assertEqual((rec().pending, envelope.state(rec())), ([], "ok"))  # the server never got it

    def test_root_ssh(self):
        page = reverse("plugins:netbox_linux_agent:root_ssh", args=[self.srv.pk])
        self.agent("checkin/", {"version": __version__, "allow_accounts": True})
        self.assertContains(self.client.post(page, {"on": "1"}, follow=True), "only on test servers")
        Server.objects.update(testing=True, system={"root_ssh": "yes"})
        self.assertContains(self.client.get(page, follow=True), "has no key")
        self.client.post(page, {"on": "1"})
        job = self.agent("checkin/", {"version": __version__, "allow_accounts": True})["job"]
        self.assertEqual((job["action"], job["params"]), ("root_ssh", {"user": "root", "on": True}))
        self.agent(f"job/{job['id']}/", {"status": "ok"})
        Server.objects.update(system={"root_ssh": "prohibit-password"})
        for answer, n in (("Wrong PIN.", 1), ("", 2)):  # back only with PIN and 2FA
            with mock.patch("netbox_linux_agent.accounts.confirm", return_value=answer):
                self.client.post(page, {"off": "1"})
            self.assertEqual(Job.objects.count(), n)
        self.assertEqual(self.client.get(self.url("account", "root_ssh")).status_code, 404)
        for now in ("no", "prohibit-password"):  # closed already: only the message is missing
            Server.objects.update(system={"root_ssh": now})
            Job.objects.all().delete()
            self.assertContains(self.client.get(page, follow=True), 'aria-checked="false" name="on" value="1">')  # one click
            Server.objects.update(system={"root_ssh": now, "root_says": "yes"})
            self.assertContains(self.client.get(page, follow=True), 'aria-checked="true" name="off" value="1" data-ask-pin="2"')  # weaker: PIN + 2FA
        users = Server.objects.get().users
        next(u for u in users if u["name"] == "root")["keys"] = [{"type": "ssh-ed25519", "bits": 256, "fp": "SHA256:x", "comment": "my-key", "paused": False}]
        Server.objects.update(system={"root_ssh": "yes"}, users=users)
        self.assertContains(self.client.get(page, follow=True), "my-key. Is at least one yours")  # nobody closes the way for herself

    def test_one_tab(self):
        """People and accounts together, every account once; the envelope of root is only a link, or a warning when it does not work."""
        p, page = self.person(), self.url("access", self.srv.pk)
        users = [{"name": n, "uid": i, "level": lv, "human": h, "login": h, "local": True, "password": "locked", "keys": []} for n, i, lv, h in (
            ("root", 0, "root", True), ("toor", 0, "root", True), (p.login, 1001, "user", True), ("backup2", 1002, "user", True), ("daemon", 1, "user", False))]
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, users=users)
        AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        self.assertRedirects(self.client.get(self.url("server_tab", self.srv.pk, "users")), page)
        html = self.client.get(page).content.decode()
        self.assertEqual([html.count(f'<tr id="acc-{u["name"]}" hidden>') for u in users], [1, 1, 1, 1, 0])
        self.assertEqual((html.count("another account with the rights of root"), html.count("root has no envelope")), (1, 1))
        self.assertNotIn("daemon", html)  # an account of the system, test_system_accounts
        rec = RootPassword.objects.create(server=self.srv, envelope=True, stored=timezone.now(), changed=timezone.now())
        self.assertContains(self.client.get(page), "the password is in the envelope")
        RootPassword.objects.filter(pk=rec.pk).update(stored=None)
        self.assertContains(self.client.get(page), "the envelope is not right")
        # locking right from the row; a frozen account is in the tab with the hammer
        r = self.client.post(self.url("account", "user_lock") + f"?server={self.srv.pk}&user=backup2", {"target": f"{self.srv.pk}:backup2"})
        self.assertEqual((r.url, Job.objects.get().action), (page + "#acc-backup2", "user_lock"))
        Job.objects.all().delete()
        Server.objects.update(frozen={"backup2": {}})
        self.assertNotContains(self.client.get(page), 'id="acc-backup2"')
        self.client.post(self.url("account", "user_lock") + f"?server={self.srv.pk}&user=backup2", {"target": f"{self.srv.pk}:backup2"})
        self.assertFalse(Job.objects.exists())
        with mock.patch("netbox_linux_agent.accounts.switched_on", return_value=False):  # only to read
            r = self.client.get(page, follow=True)
            self.assertContains(r, 'id="acc-backup2"')
            self.assertNotContains(r, "user_lock")

    def test_new_account(self):
        p = self.person()
        Person.objects.filter(pk=p.pk).update(login="jozko")
        p.refresh_from_db()
        make = lambda level="root": self.at("create", person=p.pk, level=level)  # noqa: E731
        self.assertContains(make(), "only on test servers")
        Server.objects.update(testing=True)
        self.assertContains(make(), "update the agent")
        self.agent("checkin/", {"version": __version__, "allow_accounts": True})
        Server.objects.update(users=[{"name": "root", "uid": 0, "level": "root", "human": True, "password": "locked", "groups": [], "sudo": [], "ssh_keys": []}])
        self.assertContains(make(), "make the envelope first")
        Server.objects.update(users=[{"name": "root", "uid": 0, "level": "root", "human": True, "password": "set", "groups": [], "sudo": [], "ssh_keys": []}])
        self.assertContains(make("all"), "Choose what the person may do")
        for action in ("user_add", "login_on", "login_root", "login_set"):  # only here
            self.assertEqual(self.client.get(self.url("account", action)).status_code, 404)
        with mock.patch("netbox_linux_agent.mailer.send", side_effect=mailer.MailError("no mail")):
            self.assertContains(make(), "no mail")
        p.refresh_from_db()
        self.assertEqual((p.pub_key, Job.objects.count(), self.sent), ("", 0, []))  # a mail did not go, nothing is made
        make()
        p.refresh_from_db()
        self.assertEqual([[n for n, _ in (m[3] if len(m) > 3 else [])] for m in self.sent], [[], ["jozko-la.ppk", "id_ed25519_jozko-la"]])  # the PIN, then the key in both forms
        for part in ("chmod 600 ~/.ssh/id_ed25519_jozko-la\n", "Match user jozko-la", "\nssh -l jozko-la IP\n", "Only once, you never need it again"):  # all to copy, nothing to fill in but the address
            self.assertIn(part, self.sent[1][2])
        self.assertNotIn("{", self.sent[1][2])
        job = self.agent("checkin/", {"version": __version__, "allow_accounts": True})["job"]
        word = Server.objects.get().cover
        self.assertIn(word, logins.WORDS)
        self.assertEqual((job["action"], job["params"]), ("user_add", {"user": "jozko-la", "name": "Jozko Novak", "person": p.pk, "sudo": True, "key": "",
                                                                      "login": {"cover": word, "lang": "sk", "login_hours": 12, "root_hours": 4, "key": p.key_line}}))
        self.agent(f"job/{job['id']}/", {"status": "failed", "output": "account jozko-la (1001) made, without a password\nsshd did not take it"})
        self.assertEqual(p.accounts.get().username, "jozko-la")
        self.assertContains(make(), "is already on the server")
        self.assertEqual(Job.objects.count(), 1)
        self.srv.testing = False  # the queue checks it again
        self.srv.save()
        self.assertIsNone(views.queue(self.srv, "user_add", [], None, {"user": "x"})[0])

    def test_wrong_login(self):
        """The login is seen before the account is made; a wrong one can be corrected until the first login."""
        p = self.person()
        Person.objects.filter(pk=p.pk).update(login="admin")
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True)
        root = {"name": "root", "uid": 0, "level": "root", "human": True, "login": True, "local": True, "password": "set", "keys": []}

        def seen(name="admin", state="setup", since=0):
            self.agent("inventory/", {**INV, "users": [root, {"name": name, "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "password": "none", "keys": [],
                                                                "code": {"state": state, "since": since, "blocked": False, "why": ""}}]})
        self.agent("inventory/", {**INV, "users": [root]})
        page = self.url("access", self.srv.pk)
        self.assertContains(self.client.get(f"{page}?person={p.pk}"), 'name="login" value=""')  # admin is not offered
        self.assertContains(self.at("create", person=p.pk, level="root", login="root"), "is no name of a person")
        self.assertContains(self.at("create", person=p.pk, level="root", login="a b"), "Only letters")
        self.assertFalse(Job.objects.exists() or self.sent)
        self.at("create", person=p.pk, level="root", login="admin")
        self.assertNotContains(self.client.get(page), "Change the login")  # still being made
        Job.objects.update(status="ok")
        AccountOwner.objects.get_or_create(server=self.srv, username="admin", person=p)
        seen()
        self.assertContains(self.client.get(page), "Change the login")
        r = self.client.post(self.url("person_edit", p.pk), {"name": "Jozko Novak", "phone": "1", "login": "AB123456"})
        self.assertRedirects(r, f"{page}?person={p.pk}", fetch_redirect_response=False)
        p.refresh_from_db()
        self.assertEqual((p.login, p.pub_key, p.pin_sent, p.accounts.count()), ("ab123456", "", None, 0))
        self.assertEqual(list(Job.objects.filter(status="queued").order_by("pk").values_list("action", "params")),
                         [("login_root", {"user": "admin", "on": False}), ("user_lock", {"user": "admin"})])
        Job.objects.update(status="ok")
        self.at("create", person=p.pk, level="root")
        self.assertEqual(Job.objects.get(status="queued").params["user"], "ab123456-la")
        self.assertEqual(self.sent[-1][3][0][0], "ab123456-la.ppk")
        p.refresh_from_db()
        # after the first login never again, also after a reset
        Job.objects.update(status="ok")
        AccountOwner.objects.get_or_create(server=self.srv, username="ab123456-la", person=p)
        seen("ab123456-la", "ready", 1700000000)
        seen("ab123456-la")
        self.client.post(self.url("person_edit", p.pk), {"name": "Jozko Novak", "phone": "1", "login": "other"})
        p.refresh_from_db()
        self.assertEqual(p.login, "ab123456-la")

    def test_leftover(self):
        """The account of an uninstalled program goes with the bin at its line, PIN + 2FA (owner, 0.9.76)."""
        from . import accounts
        from .models import Caretaker, Job

        left = {"name": "ntp", "uid": 105, "level": "user", "human": True, "login": False, "local": True, "disabled": False, "password": "locked", "keys": [], "leftover": True}
        self.agent("inventory/", {**INV, "users": [left, {**left, "name": "app", "leftover": "yes"}]})
        Server.objects.update(agent_version=__version__, allow_accounts=True, testing=True)
        srv = Server.objects.get(pk=self.srv.pk)
        html = self.client.get(self.url("access", srv.pk)).content.decode()
        self.assertEqual((html.count("Left by an uninstalled program"), html.count('value="leftover"')), (1, 1))
        page = lambda name: self.url("account_delete", srv.pk) + "?user=" + name  # noqa: E731
        with mock.patch.object(accounts, "confirm", return_value="") as asked:
            self.assertEqual(self.client.post(page("app"), {"do": "leftover"}).status_code, 404)
            asked.assert_not_called()
            asked.return_value = "Wrong PIN."
            self.client.post(page("ntp"), {"do": "leftover"})
            self.assertEqual(asked.call_args.kwargs, {})  # the PIN and the code
            self.assertFalse(Job.objects.filter(action="user_leftover").exists())
            self.assertIsNone(views.queue(srv, "user_leftover", [], None, {"user": "ntp"})[0])
            asked.return_value = ""
            self.client.post(page("ntp"), {"do": "leftover"})
        job = Job.objects.get(action="user_leftover")
        self.assertEqual(job.params, {"user": "ntp"})
        Job.objects.filter(pk=job.pk).update(status="running")
        Caretaker.objects.create(server=srv, username="ntp")
        self.agent(f"job/{job.pk}/", {"status": "ok", "output": "the account ntp is deleted"})
        self.assertFalse(Caretaker.objects.filter(username="ntp").exists())
        Server.objects.update(frozen={"ntp": {}})
        self.assertFalse(accounts.may_sweep(Server.objects.get(pk=srv.pk), left))

    def test_delete_account(self):
        """For ever, only with PIN + 2FA; never root, a frozen account, one of a company, or on a production server."""
        root = {"name": "root", "uid": 0, "level": "root", "human": True, "login": True, "local": True, "disabled": False, "password": "set", "keys": []}
        user = {"name": "admin", "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "disabled": False, "password": "none", "keys": []}
        p = self.person()
        Person.objects.filter(pk=p.pk).update(login="admin")
        self.agent("inventory/", {**INV, "users": [root, user]})
        AccountOwner.objects.create(server=self.srv, username="admin", person=p)
        Server.objects.update(agent_version=__version__, allow_accounts=True)
        page = self.url("account_delete", self.srv.pk) + "?user=admin"
        root_page = self.url("account_delete", self.srv.pk) + "?user=root"
        good = {"do": "delete", "dir": "/var/backups/x", "pin": "1", "otp": "2"}
        self.assertEqual(self.client.get(page).status_code, 302)  # not a test server
        self.assertEqual(self.client.post(page, good).status_code, 404)
        Server.objects.update(testing=True)
        self.assertEqual(self.client.post(root_page, good).status_code, 404)
        Server.objects.update(frozen={"admin": {}})
        self.assertEqual(self.client.post(page, good).status_code, 404)
        self.srv.refresh_from_db()
        self.assertIn("frozen", views.queue(self.srv, "user_delete", [], None, {"user": "admin"}, confirmed=True)[1])
        Server.objects.update(frozen={})
        self.srv.refresh_from_db()
        for action in ("user_delete", "backup_open", "backup_restore", "backup_delete"):
            self.assertIn("2FA", views.queue(self.srv, action, [], None, {"user": "admin"})[1])
        for x in (self.url("access", self.srv.pk), self.url("server_tab", self.srv.pk, "users")):
            self.assertContains(self.client.get(x, follow=True), "Delete the account", 1)
        yes = mock.patch("netbox_linux_agent.accounts.confirm", return_value="")

        def run(status, output="", users=(), base=None):
            job = self.agent("checkin/", {"version": __version__, "allow_accounts": True})["job"]
            self.agent("inventory/", {**INV, "users": [root, *users]})
            self.agent(f"job/{job['id']}/", {"status": status, "output": output, **({"base": base} if base else {})})
            return job

        with yes:
            self.assertContains(self.client.post(page, good), "First let the agent check")
        self.client.post(page, {"do": "check"})
        self.assertContains(self.client.get(page), "The agent is working")
        run("ok", "stop\tapp.service\nfile\t/srv/a", [user])
        self.assertContains(self.client.get(page), "app.service")
        self.assertContains(self.client.get(page), "CANNOT be deleted")
        with yes:
            self.assertContains(self.client.post(page, good), "First let the agent check")
        self.client.post(page, {"do": "check"})
        self.assertEqual(run("ok", "file\t/srv/<b>\nmore\tfile 7\nref\t/etc/x\nsize\t2048", [user])["params"], {"user": "admin"})
        r = self.client.get(page)
        for x in ("/srv/&lt;b&gt;", "and 7 more", "/etc/x", "2.0", "/var/backups/netbox-linux-agent"):
            self.assertContains(r, x)
        with yes:
            for bad in ("/home/x", "/tmp", "/var/../etc", "/a b"):
                self.assertContains(self.client.post(page, {**good, "dir": bad}), "cannot be used for a backup")
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="Wrong PIN."):
            self.assertContains(self.client.post(page, good), "Wrong PIN.")
        old, new = backups.links("size\t1"), backups.links("tool\t/usr/bin/x\ngroup\tsudo\nsize\t1\nsearched\t2")
        self.assertEqual((old["warn"], len(old["clear"]), new["warn"], len(new["found"]), len(new["clear"])), (False, 6, True, 2, 9))
        self.assertFalse(backups.links("group\tsudo\nsearched\t2")["warn"])  # only information
        self.assertTrue(backups.links("only_admin\troot\nsearched\t2")["warn"])
        self.assertIn("First make another account", backups.links("stop\teva is the last administrator of this server, nothing done")["stop"][0])
        self.assertContains(r, "Searched, nothing was there")
        self.assertFalse(AccountBackup.objects.exists() or Job.objects.filter(action="user_delete").exists())
        saved = {"path": "/var/backups/x/admin-20260101-000000.tar.gz.enc", "size": 5000, "mac": "a" * 64, "files": [["/home/admin/x.sh", 9, True], ["/home/admin/<i>", 5, False], 7], "total": 12}
        for left in (True, False):  # refused by the server, then deleted
            with yes:
                self.assertRedirects(self.client.post(page, good), self.url("access", self.srv.pk), fetch_redirect_response=False)
            job = run("failed" if left else "ok", users=[user] * left, base=None if left else {"backup": saved})
            self.assertEqual((job["action"], job["params"]["user"], job["params"]["dir"], len(job["params"]["key"])), ("user_delete", "admin", "/var/backups/x", 64))
            self.assertNotIn(job["params"]["key"], str(Job.objects.values_list("params", "output")) + str(AccountBackup.objects.values()))
            self.assertEqual((p.accounts.count(), AccountBackup.objects.count()), (int(left), int(not left)))
        rec, key = AccountBackup.objects.get(), job["params"]["key"]
        self.assertEqual((rec.path, rec.person), (saved["path"], p))
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), saved["path"])
        self.assertContains(self.client.get(self.url("server", self.srv.pk)), "nobody can open the backups")
        one = self.url("backup", self.srv.pk, rec.pk)
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="Wrong PIN."):
            self.assertContains(self.client.post(one, {"do": "open"}), "Wrong PIN.")
        r = self.client.get(one)
        for x in ("/home/admin/x.sh", "/home/admin/&lt;i&gt;", "not in the list: 10", "/etc/x"):  # the files and what was found before
            self.assertContains(r, x)
        self.assertNotContains(r, "Show the contents")
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="Wrong PIN."):  # looking does not ask for the code again
            AccountBackup.objects.update(files={})
            self.assertContains(self.client.get(one), "reading the list")  # asked for by itself, once
            self.client.get(one)
            self.assertEqual(Job.objects.filter(action="backup_list").count(), 1)
            run("failed")
            self.assertContains(self.client.get(one), 'value="list"')
            self.client.post(one, {"do": "list"})
        with mock.patch("netbox_linux_agent.accounts.gate", return_value=HttpResponse("PIN please")):
            self.assertContains(self.client.post(one, {"do": "list"}), "PIN please")
        with yes:
            run("ok", base={"backup": {"files": [["/home/admin/y.py", 1, True]], "total": 1}})
            self.assertContains(self.client.get(one), "/home/admin/y.py")
            self.assertContains(self.client.get(one), "Better keep the backup")
            AccountBackup.objects.update(files={"files": [["/home/admin/.bashrc", 9, False], ["/home/admin/.ssh/authorized_keys", 9, False]], "total": 2})
            self.assertContains(self.client.get(one), "The backup can be deleted")
            for files, total in ([["/home/admin/x/.bashrc", 9, False]], 1), ([["/var/mail/admin", 9, False]], 1), ([], 3):
                self.assertEqual(backups.advice(AccountBackup(files={"files": files, "total": total}))[0], "keep")
            self.client.post(one, {"do": "open"})
            self.assertEqual(run("ok")["params"], {"path": rec.path, "mac": rec.mac, "key": key})
            self.assertContains(self.client.get(one), "/var/backups/x/admin-20260101-000000<")
            self.client.post(one, {"do": "restore"})
            run("ok", users=[user])
            self.assertEqual(p.accounts.count(), 1)
            self.client.post(one, {"do": "delete"})
            run("failed", users=[user])
            self.assertTrue(AccountBackup.objects.exists())
            self.client.post(one, {"do": "delete"})
            run("ok", users=[user])
        self.assertFalse(AccountBackup.objects.exists())

    def test_delete_unused_account(self):
        """Nobody has finished the first login: at once and without a backup, but never without the PIN and 2FA."""
        self.admin.email = "sef@firma.sk"
        self.admin.save()
        user = {"name": "nova-lu", "uid": 1001, "level": "user", "human": True, "login": True, "local": True, "disabled": False, "password": "locked", "keys": [], "code": {"state": "setup", "since": 0}}
        put = lambda version=__version__, **code: Server.objects.update(testing=True, agent_version=version, allow_accounts=True, users=[{**user, "code": {**user["code"], **code}}])  # noqa: E731
        page, good = self.url("account_delete", self.srv.pk) + "?user=nova-lu", {"do": "fresh", "pin": "1", "otp": "2"}
        yes = mock.patch("netbox_linux_agent.accounts.confirm", return_value="")
        for args in ({"state": "ready"}, {"since": 5}, {"version": "0.9.11"}):
            put(**args)
            self.assertNotContains(self.client.get(page), 'value="fresh"')
            with yes:
                self.assertContains(self.client.post(page, good), "cannot be deleted without a backup")
        put()
        self.assertContains(self.client.get(page), 'value="fresh"')
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="Wrong PIN."):
            self.assertContains(self.client.post(page, good), "Wrong PIN.")
        self.assertFalse(Job.objects.exists() or AccountBackup.objects.exists())
        with yes:
            self.client.post(page, good)
        job = Job.objects.get()
        self.assertEqual(backups.params(job), {"user": "nova-lu", "fresh": True})
        Job.objects.update(status="failed")
        backups.finished(Job.objects.get(), None)
        self.assertFalse(AccountBackup.objects.exists())
        self.assertNotContains(self.client.get(page), 'value="fresh"')  # the agent has found something: only with a backup
        Job.objects.all().delete()
        with yes:
            self.client.post(page, good)
        Job.objects.update(status="ok")
        Server.objects.update(users=[])
        self.sent.clear()
        backups.finished(Job.objects.get(), None)
        self.assertFalse(AccountBackup.objects.exists())
        self.assertEqual([m[0] for m in self.sent], [self.admin.email])
        self.assertIn("No backup, nobody had used", self.sent[0][2])

    def test_owner_learns_it(self):
        """Deleted, locked, paused: the human gets a mail without the name of the server; a service and a failed job do not."""
        p = self.person()
        Person.objects.filter(pk=p.pk).update(email="jozko@firma.sk")
        AccountOwner.objects.create(server=self.srv, username="eva", person=p)
        KeyOwner.objects.create(fp="SHA256:abc", person=p)
        Server.objects.update(cover="SOKOL")
        def end(action, status="ok", **params):  # noqa: E306
            self.sent.clear()
            job = Job.objects.create(server=self.srv, action=action, params={"user": "eva", **params}, status="sent")
            self.agent(f"job/{job.pk}/", {"status": status, "output": ""})
            return [m[0] for m in self.sent]
        for action, params in (("user_lock", {}), ("key_pause", {"fp": "SHA256:abc"})):
            self.assertEqual(end(action, **params), ["jozko@firma.sk"])
            self.assertIn("SOKOL", self.sent[0][2])
            self.assertNotIn(self.srv.name, self.sent[0][1] + self.sent[0][2])
            self.assertEqual(end(action, "failed", **params), [])
        for action, params, word in (("user_unlock", {}, "allowed again"), ("key_resume", {"fp": "SHA256:abc"}, "allowed again"), ("login_unblock", {}, "unblocked"),
                                     ("login_root", {"on": True}, "sudo -i"), ("login_root", {"on": False}, "may not become root")):
            self.assertEqual(end(action, **params), ["jozko@firma.sk"], action)
            self.assertIn(word, self.sent[0][1])
            self.assertNotIn("cannot log in", self.sent[0][2])
        self.assertEqual(end("login_reset"), [])  # it has its own mail with the PIN
        Settings.objects.filter(pk=1).update(mail_owner=False)
        self.assertEqual(end("user_lock"), [])
        Settings.objects.filter(pk=1).update(mail_owner=True)
        rec = AccountBackup.objects.create(server=self.srv, username="eva", person=p, secret="x")
        self.assertEqual(end("user_delete", backup=rec.pk, fresh=True), ["jozko@firma.sk"])
        AccountOwner.objects.update_or_create(server=self.srv, username="eva", defaults={"person": p, "service": True})
        self.assertEqual(end("user_lock"), [])

    def test_new_key_after_deletion(self):
        """Without any account a new one gets a new PIN and key; root does not count. Mails about a deletion go only to the chosen people."""
        self.admin.email = "sef@firma.sk"
        self.admin.save()
        p, key = self.person(), {"type": "ssh-ed25519", "bits": 256, "comment": "x", "paused": False}
        account = lambda name, uid, keys=(): {"name": name, "uid": uid, "human": True, "login": True, "local": True, "disabled": False, "level": "user", "password": "set", "keys": list(keys), "groups": []}  # noqa: E731
        put = lambda *users: Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, users=users)  # noqa: E731
        page, make = self.url("access", self.srv.pk) + f"?person={p.pk}", {"do": "create", "sure": "1", "person": p.pk, "level": "user", "login": "AB777777"}
        persons.send_pin(p)
        p.refresh_from_db()
        old, key["fp"] = p.pub_key, p.fp
        put(account("root", 0, [key]))
        AccountOwner.objects.create(server=self.srv, username="root", person=p)
        self.assertEqual(p.key_servers, [])
        self.assertContains(self.client.get(page), "Two new mails go out")
        self.sent.clear()
        self.client.post(self.url("access", self.srv.pk), make)
        p.refresh_from_db()
        self.assertEqual((p.login, len(self.sent), p.key_servers), ("ab777777-lu", 2, [self.srv.name]))  # being made
        self.assertNotEqual(p.pub_key, old)
        Job.objects.all().delete()
        AccountOwner.objects.create(server=self.srv, username="ab777777-lu", person=p)
        put(account("root", 0), account("ab777777-lu", 1001))
        self.assertEqual(p.key_servers, [self.srv.name])
        other = Server.objects.create(name="other", status="approved", testing=True, agent_version=__version__, allow_accounts=True, accounts_on=True, users=[account("root", 0)])
        r = self.client.get(self.url("access", other.pk) + f"?person={p.pk}")
        self.assertContains(r, "Uses the key it already has on the server")
        self.assertContains(r, "only for this server")
        self.sent.clear()
        boss = get_user_model().objects.create_superuser("boss", "boss@firma.sk")
        get_user_model().objects.create_superuser("stranger", "stranger@firma.sk")
        rec = AccountBackup.objects.create(server=self.srv, username="ab777777-lu", person=p, secret="x")
        done = lambda action, status="ok", base=None: backups.finished(Job.objects.create(server=self.srv, action=action, user=self.admin, params={"user": "ab777777-lu", "backup": rec.pk}, status=status, output="why"), base)  # noqa: E731
        saved = {"backup": {"path": "/var/x/ab777777-20260101-000000.tar.gz.enc", "size": 1, "mac": "a" * 64}}
        put(account("root", 0))
        with mock.patch("netbox_linux_agent.accounts.can_view", return_value=True):
            done("user_delete", base=saved)
            self.assertEqual([m[0] for m in self.sent], [p.email, self.admin.email])  # nobody is chosen: the owner and the one who did it
            self.sent.clear()
            p.refresh_from_db()
            self.assertEqual((p.pub_key, p.pin_digest, p.file_ppk), ("", "", ""))  # the last account is gone
            Settings.load().mail_admins.add(boss)
            done("user_delete", "failed", saved)
            done("backup_restore")
            done("backup_delete")
        self.assertEqual([m[0] for m in self.sent], [self.admin.email, "boss@firma.sk"] * 3)
        for m, text in zip(self.sent[1::2], ("could NOT be deleted", "restored from the backup", "the backup of the account ab777777-lu is deleted")):
            self.assertIn(text, m[1])
            self.assertIn(self.admin.username, m[2])
        self.assertFalse(AccountBackup.objects.exists())

    def test_login_from_the_mail(self):
        """Not every organization has numbers: the mail address is the other possibility."""
        self.client.post(self.url("person_add_contact", self.contact.pk), {"login": ""})
        p = Person.objects.get()
        self.assertEqual(p.login, "jozko")
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, users=[{"name": "root", "uid": 0, "level": "root", "human": True, "login": True, "password": "set", "keys": []}])
        Person.objects.update(login="admin")
        self.assertContains(self.client.get(self.url("access", self.srv.pk) + f"?person={p.pk}"), "Use the mail")
        # first it is only shown, nothing is made or sent
        r = self.client.post(self.url("access", self.srv.pk), {"do": "create", "person": p.pk, "level": "user", "by": "mail"})
        for text in ("Check and confirm", "jozko-lu", "jozko@firma.sk_LU", "never becomes root", 'name="sure"'):
            self.assertContains(r, text)
        r = self.client.post(self.url("access", self.srv.pk), {"do": "create", "person": p.pk, "level": "root", "by": "number", "login": "AB777"})
        back = self.client.get(self.url("access", self.srv.pk) + "?" + r.context["plan"]["back"]).content.decode()  # what was written stays
        self.assertIn('value="AB777"', back)
        self.assertEqual(re.findall(r'value="(\w+)"[^>]* checked', back), ["number", "root"])
        self.assertEqual((Person.objects.get().login, Person.objects.get().kind, Job.objects.count(), self.sent), ("admin", "", 0, []))
        self.assertFalse(AuditEvent.objects.filter(code="person_edit").exists())
        self.at("create", person=p.pk, level="user", by="mail", login="ignored")
        p, job = Person.objects.get(), Job.objects.get()
        self.assertEqual((p.login, job.params["user"]), ("jozko-lu", "jozko-lu"))
        self.assertTrue(job.params["login"]["key"].endswith(" jozko@firma.sk_LU"))
        # the same name at another company
        self.client.post(self.url("person_add_contact", Contact.objects.create(name="Iny", email="jozko@druha-firma.sk", phone="1").pk), {"login": ""})
        self.assertEqual(Person.objects.get(name="Iny").login, "jozko.druha-firma")
        for mail, login in (("123@x.sk", ""), ("admin@x.sk", "admin.x"), ("Ján.O'Hara+x@x.sk", "j_n.o_hara_x"), ("a" * 60 + "@x.sk", "a" * 29)):
            self.assertEqual(persons.mail_login(Person(email=mail)), login)

    def test_two_logins(self):
        """One human: x-lu never becomes root, x-la may; each has its own PIN and key, the end of the key says whose it is."""
        p = self.person()
        account = lambda name, uid, level="user", code=None: {"name": name, "uid": uid, "human": True, "login": True, "local": True, "disabled": False, "level": level, "password": "set", "keys": [], "groups": [], **({"code": code} if code else {})}  # noqa: E731
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, users=[account("root", 0, "root")])
        page = self.url("access", self.srv.pk)
        self.at("create", person=p.pk, level="user", login="AB123456-la")  # the level decides, not what is written
        lu, job = Person.objects.get(), Job.objects.get()
        self.assertEqual((lu.pk, lu.login, lu.kind, job.params["user"], job.params["sudo"]), (p.pk, "ab123456-lu", "lu", "ab123456-lu", False))
        self.assertTrue(job.params["login"]["key"].endswith(" jozko@firma.sk_AB123456-lu"))
        self.assertIn("ab123456-lu", self.sent[0][1])
        self.assertIn("Comment: jozko@firma.sk_AB123456-lu", self.sent[1][3][0][1])
        AccountOwner.objects.create(server=self.srv, username="ab123456-lu", person=lu)
        Job.objects.update(status="ok")
        code = {"state": "ready", "since": 1, "blocked": False, "why": ""}
        Server.objects.update(users=[account("root", 0, "root"), account("ab123456-lu", 1001, code=code)])
        html = self.client.get(page).content.decode()
        self.assertNotIn('value="root_on"', html)
        self.assertContains(self.at("root_on", account=AccountOwner.objects.get(username="ab123456-lu").pk), "never becomes root")
        self.assertFalse(Job.objects.filter(action="login_root").exists())
        # the second one
        r = self.client.get(f"{page}?person={lu.pk}")
        self.assertContains(r, "has this account here already")
        self.assertContains(r, "ab123456-la")
        self.assertContains(self.at("create", person=lu.pk, level="user"), "already on the server")
        self.sent.clear()
        self.at("create", person=lu.pk, level="root", login="AB999999")  # the beginning is fixed now
        la, job = Person.objects.get(kind="la"), Job.objects.get(action="user_add", status="queued")
        lu.refresh_from_db()
        self.assertEqual((la.login, la.name, la.email, la.phone, la.contact, job.params["sudo"], len(self.sent)), ("ab123456-la", lu.name, lu.email, lu.phone, lu.contact, True, 2))
        self.assertTrue(la.key_line.endswith(" jozko@firma.sk_AB123456-la"))
        self.assertNotEqual((la.fp, la.pin_digest), (lu.fp, lu.pin_digest))
        AccountOwner.objects.create(server=self.srv, username="ab123456-la", person=la)
        Job.objects.update(status="ok")
        Server.objects.update(users=[account("root", 0, "root"), account("ab123456-lu", 1001, code=code), account("ab123456-la", 1002, code=code)])
        self.assertContains(self.client.get(page), "root taken away")
        self.assertContains(self.client.get(page), 'value="root_on"')
        r = self.client.get(page + "?add=1").content.decode()
        self.assertEqual(r.count("jozko@firma.sk"), 1)  # one human, one row
        self.assertNotIn("?person=", r.split("<tbody>")[-1])
        for x in (la, lu):
            self.assertEqual(self.client.get(x.get_absolute_url()).status_code, 200)
        # nobody else gets the login, one mail = one human
        other = Contact.objects.create(name="Other", email="other@firma.sk", phone="2")
        self.assertContains(self.client.post(self.url("person_add_contact", other.pk), {"login": "AB123456"}), "already exists")
        copy = Contact.objects.create(name="Copy", email="jozko@firma.sk", phone="2")
        self.assertContains(self.client.post(self.url("person_add_contact", copy.pk), {"login": "copy"}), "Another person has this mail")
        # what belongs to the human changes at both
        self.client.post(self.url("person_edit", la.pk), {"name": "Jozko Novy", "phone": "77", "login": "ab123456-la"})
        self.client.post(self.url("person_mail", la.pk), {"email": "novy@firma.sk"})
        self.assertEqual(set(Person.objects.values_list("name", "email", "phone", "pin_digest")), {("Jozko Novy", "novy@firma.sk", "77", "")})
        self.do(la, "end")
        self.assertFalse(Person.objects.filter(ended=None).exists())
        for x in (la, lu):
            self.do(x, "reopen")
        self.assertEqual(Person.objects.filter(ended=None).count(), 2)

    def test_where_people_come_from(self):
        """Nothing is chosen at the beginning: the pages say so and nobody can be added."""
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True)
        user = get_user_model().objects.create_user("jana", "jana@firma.sk")
        access, users, choose = self.url("access", self.srv.pk) + "?add=1", self.url("server_tab", self.srv.pk, "users"), self.url("person_choose")
        contact_url, user_url = self.url("person_add_contact", self.contact.pk), self.url("person_add_user", user.pk)
        for source, contact_ok, user_ok in (("", False, False), ("contacts", True, False), ("users", False, True), ("both", True, True)):
            Settings.objects.update(people_from=source)
            for page in (access, users, choose):
                self.assertEqual("la-people-from" in self.client.get(page, follow=True).content.decode(), not source, (page, source))
            for page in (access, choose):
                html = self.client.get(page).content.decode()
                self.assertEqual((contact_url in html, user_url in html), (contact_ok, user_ok), (page, source))
            self.assertEqual([self.client.get(x).status_code for x in (contact_url, user_url)], [200 if x else 404 for x in (contact_ok, user_ok)])
        Settings.objects.update(people_from="")
        self.assertContains(self.client.get(self.url("settings")), "not chosen yet")

    def test_login_of_a_person(self):
        """Empty at the beginning; no names of the system or shared ones, no strange characters."""
        page = self.url("person_add_contact", self.contact.pk)
        r = self.client.get(page)
        self.assertEqual(r.context["form"]["login"].value() or "", "")
        for bad in ("admin", "Root", "www-data", "systemd-x", "jožo", "a b", "1un", "-un", "a", "un:1", "un/1", "un$(id)", "un\n1", "x" * 33):
            self.assertEqual(self.client.post(page, {"login": bad}).status_code, 200, bad)
        self.assertFalse(Person.objects.exists())
        self.client.post(page, {"login": "AB123456"})
        self.assertEqual(Person.objects.get().login, "ab123456")
        Person.objects.update(login="admin")  # an old one from before
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True)
        page = self.url("access", self.srv.pk)
        self.assertNotContains(self.client.get(f"{page}?person={Person.objects.get().pk}"), 'value="admin"')
        for login in ("", "admin"):
            self.client.post(page, {"do": "create", "sure": "1", "person": Person.objects.get().pk, "level": "user", "login": login})
        self.assertFalse(Job.objects.exists())

    def test_backup_after_a_crash(self):
        """The server went down in the middle: the key of the backup stays as long as the account is not there."""
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, users=[])
        rec = AccountBackup.objects.create(server=self.srv, username="eva", secret="x")
        job = Job.objects.create(server=self.srv, action="user_delete", params={"user": "eva", "backup": rec.pk, "dir": "/var/x"}, status="failed")
        backups.finished(job, None)
        self.assertTrue(AccountBackup.objects.exists())

    def test_rekey(self):
        """A new key of NetBox_UserPIN: every secret of the plugin moves to it, then the old key may go."""
        from netbox_user_pin import crypto

        rec = AccountBackup.objects.create(server=self.srv, username="eva", secret="-")
        rec.secret = crypto.encrypt("tajne", backups._aad(rec))
        rec.save()
        env = RootPassword.objects.create(server=self.srv)
        env.secret, env.pending = crypto.encrypt("heslo", rootpw._aad(env)), [crypto.encrypt("dalsie", rootpw._aad(env))]
        env.save()
        self.assertEqual(backups.rekey(), (0, 0))
        conf = settings.PLUGINS_CONFIG["netbox_user_pin"]
        new = {"n2": base64.b64encode(b"7" * 32).decode()}
        with mock.patch.dict(conf, {"active_key_id": "n2", "encryption_keys": {**conf["encryption_keys"], **new}}):
            self.assertEqual(backups.rekey(), (3, 0))
            self.assertEqual(backups.rekey(), (0, 0))
        with mock.patch.dict(conf, {"active_key_id": "n2", "encryption_keys": new}):  # the old one is gone
            rec.refresh_from_db()
            env.refresh_from_db()
            self.assertEqual(crypto.decrypt(rec.secret, backups._aad(rec)), "tajne")
            self.assertEqual([crypto.decrypt(x, rootpw._aad(env)) for x in (env.secret, *env.pending)], ["heslo", "dalsie"])
        self.assertEqual(backups.rekey(), (0, 3))  # a key that is missing changes nothing
        env.refresh_from_db()
        self.assertTrue(env.secret.startswith("n2:"))

    def test_choose_at_the_server(self):
        """The tab Access: the groups of NetBox, the person, what she may do; root gets no key any more."""
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True)
        page = self.url("access", self.srv.pk)
        group = ContactGroup.objects.create(name="IT", slug="it")
        self.contact.groups.add(group)
        r = self.client.get(page + f"?add=1&group={group.pk}")
        self.assertContains(r, "IT")
        add = self.url("person_add_contact", self.contact.pk) + "?next=" + quote(page, safe="")
        self.assertContains(r, add)
        r = self.client.post(add, {"login": "AB123456"})
        p = Person.objects.get()
        self.assertRedirects(r, f"{page}?person={p.pk}", fetch_redirect_response=False)
        self.assertContains(self.client.get(f"{page}?person={p.pk}"), "ab123456")
        self.assertNotContains(self.client.post(self.url("person_add_contact", self.contact.pk) + "?next=//evil.sk/", {"login": "x"}), "evil.sk", status_code=404)
        users = lambda: self.client.get(self.url("server_tab", self.srv.pk, "users"), follow=True).content.decode()  # noqa: E731
        self.agent("inventory/", {**INV, "users": [{"name": "root", "uid": 0, "level": "root", "human": True, "login": True, "local": True, "password": "set", "keys": []}]})
        self.assertNotIn("Add key", users())
        self.assertFalse(accounts.targets("key_add", "root"))
        Server.objects.update(testing=False)
        self.assertIn("Add key", users())
        self.assertNotContains(self.client.get(page), "Add a person")

    def test_way_back(self):
        """Every page opened from an account leads back to it with the arrow (owner, 0.9.36)."""
        p = self.person()
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, accounts_on=True, cover="JAVOR")
        a = AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        self.agent("inventory/", {"system": {"hostname": "web1"}, "packages": [], "users": [
            {"name": p.login, "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "password": "locked", "keys": [], "code": {"state": "ready", "since": 5, "blocked": False}}]})
        pk, there = self.srv.pk, f"?server={self.srv.pk}&user={p.login}"
        home = f'id="la-back" href="{self.url("access", pk)}#acc-{p.login}"'
        for page in (self.url("calendar", pk, a.pk), self.url("account", "key_add") + there, self.url("owner") + there, self.url("caretakers", pk) + f"?user={p.login}",
                     self.url("account_delete", pk) + f"?user={p.login}", self.url("person", p.pk) + f"?at={pk}"):
            self.assertIn(home, self.client.get(page).content.decode(), page)
        for page, to in ((self.url("person", p.pk), "persons"), (self.url("person", p.pk) + "?at=x", "persons"), (self.url("person", p.pk) + "?at=999999", "persons"), (self.url("account", "key_add"), "keys")):
            self.assertIn(f'id="la-back" href="{self.url(to)}"', self.client.get(page).content.decode(), page)
        self.assertNotContains(self.client.get(self.url("access", pk)), 'id="la-back"')

    def test_calendar(self):
        """The rule, days ahead, longer now, the time format, what goes to the server and to the mail."""
        p = self.person()
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True, cover="JAVOR")
        a = AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        url, back = self.url("calendar", self.srv.pk, a.pk), lambda **d: self.client.post(url, d, follow=True)

        def seen(cal=""):
            self.agent("inventory/", {"system": {"hostname": "web1"}, "packages": [], "users": [
                {"name": p.login, "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "password": "locked", "keys": [], "code": {"state": "ready", "since": 5, "blocked": False, "cal": cal}}]})
        rule = {"do": "rule", "mode": "week", "days": list("01234"), "start": "08:00", "end": "14:30", "country": "SK", "zone": "Europe/Bratislava", "since": "", "until": ""}
        self.assertContains(back(**rule), "no code from the phone yet")
        seen()
        with mock.patch("netbox_linux_agent.times.holidays_known", return_value=False):
            self.assertContains(back(**rule), "library holidays is missing")  # never silently without the holidays
        for bad in ({"days": []}, {"zone": "Mars/Base"}, {"since": "2027-01-02T10:00", "until": "2027-01-01T10:00"}, {"start": ""}):
            back(**{**rule, **bad})
            self.assertFalse(AccessTime.objects.exists(), bad)
        self.assertContains(self.client.get(url), "The login is open always")
        now = datetime.datetime(2026, 12, 23, 9, 0, tzinfo=datetime.timezone.utc)  # Wednesday, 10:00 in Bratislava
        with mock.patch("netbox_linux_agent.times.timezone.now", return_value=now), mock.patch("netbox_linux_agent.views.timezone.now", return_value=now):
            page = back(**rule)
            self.assertContains(page, "open now")
            self.assertContains(page, "23.12.2026 14:30")
            self.assertContains(page, "not on the server yet")
            job = Job.objects.latest("pk")
            cal = job.params["time"]
            self.assertEqual((job.action, job.params["user"], cal["id"]), ("login_time", p.login, AccessTime.objects.get().sent))
            local = [datetime.datetime.fromtimestamp(w[0], ZoneInfo("Europe/Bratislava")).strftime("%d.%m. %H:%M") for w in cal["windows"][:5]]
            self.assertEqual(local, ["22.12. 08:00", "23.12. 08:00", "28.12. 08:00", "29.12. 08:00", "30.12. 08:00"])  # no Christmas, no weekend
            self.assertEqual({w[2] for w in cal["windows"]}, {60, 120})  # summer time
            self.assertTrue(all(w[1] - w[0] == 23400 for w in cal["windows"]))
            self.assertIn("Štedrý", cal["names"]["2026-12-24"] + cal["names"]["2026-12-25"])
            self.assertEqual(cal["names"]["2026-12-27"], "")
            seen(cal["id"])
            self.assertNotContains(self.client.get(url), "not on the server yet")
            self.assertContains(self.client.get(self.url("access", self.srv.pk)), "Mon–Fri 08:00 – 14:30, except public holidays")
            job.status = "ok"
            job.save()
            self.sent.clear()
            logins.tell_owner(job)
            self.assertIn("Mon–Fri 08:00 – 14:30", self.sent[-1][2])
            self.assertIn("JAVOR", self.sent[-1][2])
            self.assertNotIn(self.srv.name, self.sent[-1][2])
            # more days ahead
            back(do="days_off", day=["2026-12-28", "2026-12-29", "nonsense"])
            back(do="days_on", day=["2026-12-26"], **{"from": "09:15", "to": "12:00"})
            back(do="days_on", day=["2026-12-27"], whole="1")
            row = AccessTime.objects.get()
            self.assertEqual(row.special, {"2026-12-26": ["09:15", "12:00"], "2026-12-27": ["00:00", "00:00"], "2026-12-28": [], "2026-12-29": []})
            zone = ZoneInfo("Europe/Bratislava")
            self.assertEqual([[x.astimezone(zone).strftime("%d. %H:%M") for x in w] for w in times.windows(row)[2:5]], [["26. 09:15", "26. 12:00"], ["27. 00:00", "28. 00:00"], ["30. 08:00", "30. 14:30"]])
            back(do="days_back", day=["2026-12-26", "2026-12-28", "2026-12-29"])
            self.assertEqual(list(AccessTime.objects.get().special), ["2026-12-27"])
            count = Job.objects.count()
            for bad in ({"do": "days_off"}, {"do": "days_on", "day": ["2026-12-30"], "from": "", "to": "9"}, {"do": "longer", "hours": "999"}):
                back(**bad)
                self.assertEqual(Job.objects.count(), count, bad)
            # longer: from the end of the open window, twice adds up
            back(do="longer", hours="2")
            self.assertContains(back(do="longer", hours="1"), "23.12.2026 17:30")
            Settings.objects.update(time_format="us")
            self.assertContains(self.client.get(url), "12/23/2026 5:30 PM")
            back(do="days_off", day=["2026-12-31"])
            self.assertEqual((Job.objects.latest("pk").params["time"]["format"], Job.objects.latest("pk").params["time"]["rule"].count("PM")), ("us", 1))
            Settings.objects.update(time_format="eu")
            # a night shift, a hard end, only the chosen days, every day
            back(**{**rule, "start": "22:00", "end": "06:00", "country": "", "until": "2026-12-25T01:00"})
            row = AccessTime.objects.get()
            self.assertEqual([[x.astimezone(zone).strftime("%d. %H:%M") for x in w] for w in times.windows(row)[1:]], [["23. 22:00", "24. 06:00"], ["24. 22:00", "25. 01:00"], ["27. 00:00", "28. 00:00"]][:2])
            back(**{**rule, "mode": "days"})
            self.assertEqual(len(times.windows(AccessTime.objects.get())), 1)
            back(do="days_back", day=["2026-12-31"])
            back(**{**rule, "mode": "all"})
            self.assertEqual(len(times.windows(AccessTime.objects.get())), 1)
            self.assertContains(back(do="longer", hours="1"), "open for long")
            # another calendar on the server (a restored backup) is put right without a mail, once a day after a failure
            Job.objects.all().delete()
            seen("0" * 16)
            Server.objects.update(last_seen=now, last_inventory=now + datetime.timedelta(hours=1))
            times.renew()
            times.renew()
            job = Job.objects.get()
            self.assertEqual((job.action, "mail" in job.params, job.user), ("login_time", False, None))
            self.assertIsNone(logins.told_owner(job, p.login))
            job.status = "failed"
            job.save()
            Job.objects.update(created=now)
            times.renew()
            self.assertEqual(Job.objects.count(), 1)
            Job.objects.all().delete()
            seen(AccessTime.objects.get().sent)
            times.renew()
            self.assertFalse(Job.objects.exists())
            back(do="off")
            self.assertIsNone(Job.objects.get().params["time"])
            self.assertContains(self.client.get(url), "The login is open always")
        Server.objects.update(testing=False)
        count = Job.objects.count()
        self.assertContains(back(**rule), "only on test servers")
        self.assertEqual(Job.objects.count(), count)
        self.client.force_login(get_user_model().objects.create_user("nobody2"))
        self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_code_from_the_phone(self):
        """The call allows the first login, the second half waits for the server; reset; mails; NetBox never keeps the PIN."""
        level = ["admin"]

        def seen(state, since=0, **more):
            code = {"state": state, "since": since, "blocked": False, **more}
            self.agent("inventory/", {"system": {"hostname": "web1"}, "packages": [], "users": [
                {"name": "root", "uid": 0, "level": "root", "human": True, "login": True, "local": True, "password": "set", "keys": []},
                {"name": p.login, "uid": 1001, "level": level[0], "human": True, "login": True, "local": True, "password": "locked", "keys": [], "code": code}]})

        def job():
            return self.agent("checkin/", {"version": __version__, "allow_accounts": True})["job"]

        p = self.person()
        Settings.objects.filter(pk=1).update(admin_contact="0900 111")
        Server.objects.update(testing=True, agent_version=__version__, allow_accounts=True)
        AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        self.do(p, "send_pin")
        first = self.pin()
        seen("setup")
        self.assertContains(self.client.get(p.get_absolute_url()), "waits for the call")
        busy = Job.objects.create(server=self.srv, action="user_add", params={"user": p.login})
        self.assertContains(self.do(p, "call", half=first), "still being prepared")
        busy.delete()
        r = self.do(p, "call", half=first)
        second = persons.second_half(Person.objects.get(pk=p.pk))
        self.assertContains(r, "Stay on the phone")
        self.assertNotContains(r, second)
        got = job()
        self.assertEqual((got["action"], got["params"]["user"]), ("login_pin", p.login))
        salt, _, digest = got["params"]["pin"].partition("$")
        self.assertEqual(digest, hashlib.pbkdf2_hmac("sha256", (first + second).encode(), bytes.fromhex(salt), 200000).hex())
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        self.assertEqual(Job.objects.get(pk=got["id"]).params, {"user": p.login})
        self.assertContains(self.client.get(p.get_absolute_url()), second)
        s = self.client.session
        s["linux_agent_call"] = {**s["linux_agent_call"], "until": 0}
        s.save()
        self.assertNotContains(self.client.get(p.get_absolute_url()), second)

        Server.objects.update(cover="JAVOR")
        self.sent.clear()
        seen("ready", 1700000000)
        seen("ready", 1700000000)
        self.assertEqual([m[0] for m in self.sent if m[0] == p.email], [p.email])  # once
        mail = next(m for m in self.sent if m[0] == p.email)
        self.assertIn("JAVOR", mail[2])
        self.assertNotIn("web1", mail[1] + mail[2])
        self.assertEqual(AuditEvent.objects.filter(code="seen_code_on").count(), 1)
        seen("ready", 1700000000, blocked=True)
        self.assertEqual(AuditEvent.objects.filter(code="seen_code_blocked").count(), 1)
        self.assertEqual((self.sent[-1][0], "WAS IT NOT YOU?" in self.sent[-1][2], "web1" in self.sent[-1][2]), (p.email, True, False))
        self.assertContains(self.client.get(p.get_absolute_url()), "blocked, 5 wrong tries")
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), 'value="login_unblock"')
        self.at("login_unblock", account=p.accounts.get().pk)
        got = job()
        self.assertEqual((got["action"], got["params"]), ("login_unblock", {"user": p.login}))
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        seen("ready", 1700000000)
        self.assertNotContains(self.client.get(self.url("access", self.srv.pk)), 'value="login_unblock"')

        a, key, times = p.accounts.get(), Person.objects.get(pk=p.pk).pub_key, {"cover": "JAVOR", "lang": "sk", "login_hours": 12, "root_hours": 4}
        self.assertContains(self.client.get(self.url("persons")), ">root</span>")
        self.at("root_off", account=a.pk)
        got = job()
        self.assertEqual((got["action"], got["params"]), ("login_root", {"user": p.login, "on": False}))
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        level[0] = "user"
        seen("ready", 1700000000)
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), 'value="root_on"')
        self.at("hours", login_hours=0, root_hours=25)
        self.assertFalse(Job.objects.filter(action="login_set").exists())
        self.at("hours", login_hours=0, root_hours=2)
        got = job()
        self.assertEqual((got["action"], got["params"]), ("login_set", {**times, "login_hours": 0, "root_hours": 2}))
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        # a lost phone: one button, a mail with a new PIN for one use and a call; the key stays
        self.sent.clear()
        self.at("login_reset", account=a.pk)
        got = job()
        self.assertEqual((got["action"], got["params"]), ("login_reset", {"user": p.login}))
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        self.assertIn("Reset of 2FA", self.sent[-1][1])
        for word in ("STAYS the same", "the old row JAVOR", "WHAT TO DO", "16 characters"):
            self.assertIn(word, self.sent[-1][2])
        self.assertNotIn("{", self.sent[-1][2])
        self.assertNotIn("preparing", self.sent[-1][2])
        self.assertEqual(Person.objects.get(pk=p.pk).pub_key, key)
        again = self.pin()
        self.assertNotEqual(again, first)
        seen("setup")
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), "#la-call")
        self.assertEqual(self.client.post(self.url("access", self.srv.pk), {"do": "allow", "account": a.pk}).status_code, 404)  # never without the PIN
        self.do(p, "call", half=again)
        got = job()
        self.assertRegex(got["params"]["pin"], r"^[0-9a-f]{32}\$[0-9a-f]{64}$")
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        # it was used and the person has not set up the code in time: a new PIN, the key stays
        self.assertContains(self.client.get(p.get_absolute_url()), 'value="new_pin"')
        n = len(self.sent)
        self.do(p, "new_pin")
        self.assertEqual((len(self.sent), Person.objects.get(pk=p.pk).pub_key), (n + 1, key))
        self.assertEqual(self.client.post(self.url("access", self.srv.pk), {"do": "login_reset", "account": 99999}).status_code, 404)
        self.at("login_on", account=a.pk)
        got = job()
        self.assertEqual(got["params"], {"user": p.login, **times, "login_hours": 0, "root_hours": 2, "key": key})
        self.agent(f"job/{got['id']}/", {"status": "ok"})
        # the PIN ran out or the key was lost: the new key goes to the server by itself
        self.do(p, "send_pin")
        new = Person.objects.get(pk=p.pk).pub_key
        self.assertNotEqual(new, key)
        got = job()
        self.assertEqual((got["action"], got["params"]["key"]), ("login_on", new))

    def test_own_pin(self):
        """The PIN in the head (0.9.39): one account = one PIN on all test servers, NetBox carries only the encrypted slow hash."""
        from netbox_user_pin import crypto

        p, other_key = self.person(), "o" * 43
        user = {"name": p.login, "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "password": "locked", "keys": [{"type": "ssh-ed25519", "bits": 256, "comment": "x", "paused": False, "fp": "SHA256:x"}], "code": {"state": "ready", "since": 1, "blocked": False, "own": False}, "last_login": 1}
        other = Server.objects.create(name="web2", key_hash=hash_key(other_key))
        Server.objects.update(status="approved", testing=True, accounts_on=True, allow_accounts=True, agent_version=__version__, users=[user, {**user, "name": "eva2"}])
        for s in (self.srv, other):
            AccountOwner.objects.create(server=s, username=p.login, person=p)
        one, two, now = "a" * 32 + "$" + "1" * 64, "b" * 32 + "$" + "2" * 64, int(timezone.now().timestamp())
        self.enterContext(mock.patch("netbox_linux_agent.ownpin._later", side_effect=lambda f, *a: f(*a)))
        ask = lambda have, new=None, key=None: self.agent("pins/", {"have": have, "new": new or {}}, key)  # noqa: E731
        self.assertEqual(ask({p.login: 0})["pins"], {})
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), "no PIN chosen yet")
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), "days without a login")
        # what is no PIN, or of an account that is not of a person here, is not taken
        for bad in ("739164", one + "x", "", None, 5):
            self.assertEqual(ask({p.login: 0}, {p.login: {"hash": bad, "at": now}})["pins"], {})
        self.assertEqual(ask({"eva2": 0}, {"eva2": {"hash": one, "at": now}, "root": {"hash": one, "at": now}})["pins"], {})
        # a clock that goes ahead does not win for ever
        self.assertLessEqual(ask({p.login: 0}, {p.login: {"hash": one, "at": now + 99999}})["pins"][p.login]["at"], int(timezone.now().timestamp()))
        p.refresh_from_db()
        self.assertEqual((len(self.sent), self.sent[-1][0]), (1, p.email))  # the first one: where and how often (owner, 0.9.40)
        for word in ("sudo -i: in every new login to the server, in the same one once in 4 h", "login: once in 12 h", "first the code from the phone", "every day"):
            self.assertIn(word, self.sent[-1][2])
        self.assertNotIn(one[:32], self.sent[-1][2])
        self.assertNotIn(one, p.own_pin)
        self.assertEqual(crypto.decrypt(p.own_pin, persons.AAD), one)
        self.assertEqual(ask({p.login: 0}, key=other_key)["pins"][p.login]["hash"], one)  # the other server gets it
        self.assertEqual(ask({p.login: p.own_pin_at}, key=other_key)["pins"], {})  # once
        self.assertEqual(ask({p.login: 5}, {p.login: {"hash": two, "at": 5}}, other_key)["pins"][p.login]["hash"], one)  # an older one loses
        with self.assertRaises(AssertionError):
            self.agent("pins/", {}, "x" * 43)
        r = self.agent("checkin/", {"version": __version__, "allow_accounts": True, "pins": {"have": {p.login: 0}, "new": {}}})
        self.assertEqual((r["own_pin"], r["pins"]["pins"][p.login]["hash"]), (True, one))
        self.assertLessEqual(r["pins"]["since"], now)
        for text in [str(e.detail) for e in AuditEvent.objects.all()] + [str(j.params) for j in Job.objects.all()]:
            self.assertNotIn("1" * 64, text)
        Person.objects.filter(pk=p.pk).update(own_pin_at=now - 86400)
        ask({p.login: now - 86400}, {p.login: {"hash": two, "at": now - 5}})  # the change of every day sends nothing
        self.assertEqual(len(self.sent), 1)
        p.refresh_from_db()
        ask({p.login: p.own_pin_at}, {p.login: {"hash": one, "at": now}})  # the second one in a day does (owner, 0.9.77)
        self.assertIn("second time today", self.sent.pop()[1])
        self.assertTrue(AuditEvent.objects.filter(code="own_pin_again", person=p, ok=False).exists())
        p.refresh_from_db()
        # WinSCP: one mail in a quarter of an hour, only when the PIN is not of today
        late = lambda: self.agent("pins/", {"have": {p.login: p.own_pin_at}, "new": {}, "late": [p.login, "root"]})  # noqa: E731
        late()
        self.assertEqual(len(self.sent), 1)
        Person.objects.filter(pk=p.pk).update(own_pin_at=p.own_pin_at - 2 * 86400)
        late()
        late()
        self.assertEqual((len(self.sent), "first choose a new PIN" in self.sent[-1][1]), (2, True))
        Server.objects.filter(pk=self.srv.pk).update(users=[{**user, "code": {**user["code"], "state": "open"}}])
        late()
        self.assertIn("first set up the code from the phone", self.sent.pop()[1])
        Server.objects.filter(pk=self.srv.pk).update(users=[user, {**user, "name": "eva2"}])
        Person.objects.filter(pk=p.pk).update(own_pin_at=p.own_pin_at)
        # the list from the server is old and says nothing about the PIN: NetBox knows better
        for x in Server.objects.all():
            Server.objects.filter(pk=x.pk).update(users=[{**user, "code": {**user["code"], "own": False}}])
        for url in (self.url("access", self.srv.pk), p.get_absolute_url()):
            self.assertNotContains(self.client.get(url), "no PIN chosen yet")
        Person.objects.filter(pk=p.pk).update(own_pin="")
        for url in (self.url("access", self.srv.pk), p.get_absolute_url()):
            self.assertContains(self.client.get(url), "PIN cancelled, a new one is chosen at the login")
        Person.objects.filter(pk=p.pk).update(own_pin=p.own_pin)
        # how many last PINs must not come again: in Settings for all, another number for one account on all its servers (owner, 0.9.50)
        many = lambda k=None: ask({p.login: p.own_pin_at}, key=k)["many"]  # noqa: E731
        self.assertEqual(many(), {p.login: 6})
        account = p.accounts.get(server=self.srv)
        choose = lambda x: self.client.post(self.url("access", self.srv.pk), {"do": "own_many", "account": account.pk, "many": x})  # noqa: E731
        self.assertRedirects(choose("10"), self.url("access", self.srv.pk) + f"#acc-{account.username}", fetch_redirect_response=False)
        self.assertEqual((many(), many(other_key)), ({p.login: 10}, {p.login: 10}))
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), '<option value="10" selected>')
        for bad in ("2", "13", "x", "-5"):
            choose(bad)
            self.assertEqual(many(), {p.login: 10})
        self.assertTrue(AuditEvent.objects.filter(code="own_pin_many", person=p, detail=f"{p.login}: 10").exists())
        Settings.objects.update_or_create(pk=1, defaults={"pin_history": 4})
        self.assertEqual(many(), {p.login: 10})
        choose("")
        self.assertEqual((many(), many(other_key)), ({p.login: 4}, {p.login: 4}))
        # Reset PIN: only with the PIN of the administrator, the key stays, the servers forget it
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), 'value="own_reset"')
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value="wrong"):
            self.do(p, "own_reset")
        self.assertTrue(p.own_pin)
        n = len(self.sent)
        with mock.patch("netbox_linux_agent.accounts.confirm", return_value=""):
            r = self.do(p, "own_reset")
        self.assertEqual((p.own_pin, len(self.sent)), ("", n + 1))
        self.assertIn("STAY", self.sent[-1][2])
        for s, k in ((self.srv, None), (other, other_key)):
            self.assertEqual(ask({p.login: p.own_pin_at - 1}, key=k)["pins"], {p.login: {"hash": "", "at": p.own_pin_at}})
        n = len(self.sent)
        for _ in range(2):  # WinSCP after the reset: a new reason, once
            self.agent("pins/", {"have": {p.login: p.own_pin_at}, "new": {}, "late": [p.login]})
        self.assertEqual((len(self.sent), "you have no PIN" in self.sent[-1][2]), (n + 1, True))
        rows = AuditEvent.objects.filter(code="own_pin_late", server=self.srv, person=p, ok=False)
        self.assertEqual([x.detail for x in rows[:2]], [p.login + ", the mail went a moment ago", p.login])  # every try is there (owner, 0.9.47)
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "audit")), "Not let in: PuTTY first")
        AuditEvent.objects.filter(code__in=("own_pin_late", "own_pin_reset")).update(created=timezone.now() - timedelta(minutes=16))
        self.agent("pins/", {"have": {p.login: p.own_pin_at}, "new": {}, "late": [p.login]})
        self.assertEqual(len(self.sent), n + 2)  # a quarter of an hour later the mail comes again
        # not on a server that is no test one, not for who has left
        ask({p.login: p.own_pin_at}, {p.login: {"hash": two, "at": p.own_pin_at + 1}})
        Server.objects.filter(pk=other.pk).update(testing=False)
        self.assertEqual(ask({p.login: 0}, key=other_key), {})
        p.refresh_from_db()
        self.assertTrue(p.own_pin)
        persons.end(p)
        self.assertEqual((p.own_pin, ask({p.login: 0})["pins"]), ("", {}))

    def test_buttons_of_a_person(self):
        """A person has no "protect" and no "who is responsible" (owner, 0.9.39), a service has; where she belongs is read from the contacts."""
        p, url = self.person(), self.url("access", self.srv.pk)
        user = {"name": p.login, "uid": 1001, "level": "user", "human": True, "login": True, "local": True, "password": "locked", "keys": [{"type": "ssh-ed25519", "bits": 256, "comment": "x", "paused": False, "fp": "SHA256:x"}], "code": {"state": "ready", "since": 1, "blocked": False}}
        Server.objects.update(testing=True, accounts_on=True, allow_accounts=True, agent_version=__version__, users=[user])
        page = lambda: self.client.get(url).content.decode()  # noqa: E731
        self.assertNotIn('value="freeze"', page())  # a code from the phone = a person
        Server.objects.update(users=[{**user, "code": {}}])
        for word in ("key_add/?server=", 'value="freeze"', "Who is responsible"):
            self.assertIn(word, page())
        Server.objects.update(users=[user])
        AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        for word in ("key_add/?server=", 'value="freeze"', "Who is responsible"):
            self.assertNotIn(word, page())
        self.assertIn("in the contacts without a group", page())
        top = ContactGroup.objects.create(name="Firm", slug="firm")
        low = ContactGroup.objects.create(name="<Net>", slug="net", parent=ContactGroup.objects.create(name="IT", slug="it", parent=top))
        self.contact.groups.set([low, ContactGroup.objects.create(name="Shift", slug="shift")])
        self.assertIn("Firm / IT / &lt;Net&gt;; Shift", page())
        Person.objects.filter(pk=p.pk).update(contact=None, email="nobody@firma.sk")
        self.assertIn("not in the contacts", page())
        Server.objects.update(users=[{**user, "keys": []}])
        self.assertIn("key_add/?server=", page())

    def test_audit_of_a_server(self):
        """The small audit: only this server, only for the administrator."""
        other = Server.objects.create(name="other")
        for srv, code, detail in ((self.srv, "ev_login", "mine"), (self.srv, "seen_code_blocked", "wrongcode"), (other, "ev_login", "foreign")):
            AuditEvent.objects.create(server=srv, server_name=srv.name, code=code, detail=detail)
        url = reverse("plugins:netbox_linux_agent:server_tab", args=[self.srv.pk, "audit"])
        r = self.client.get(url)
        self.assertContains(r, "mine")
        self.assertNotContains(r, "foreign")
        self.assertContains(self.client.get(url + "?only=failed"), "wrongcode")
        self.assertNotContains(self.client.get(url + "?only=failed"), "mine")
        self.assertNotContains(self.client.get(url + "?q=nothing"), "mine")
        with mock.patch("netbox_linux_agent.accounts.can_manage", return_value=False):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_start_again(self):
        """New PIN, key and code, the account stays; all or nothing."""
        p = self.person()
        persons.send_pin(p)
        p.refresh_from_db()
        old = p.fp
        user = {"name": p.login, "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "password": "locked", "keys": [{"type": "ssh-ed25519", "bits": 256, "comment": "x", "paused": False, "fp": old}, {"type": "ssh-ed25519", "bits": 256, "comment": "y", "paused": True, "fp": "SHA256:older"}], "code": {"state": "ready", "since": 5}}
        Person.objects.filter(pk=p.pk).update(verified=timezone.now())
        Server.objects.update(cover="JAVOR", testing=True, agent_version=__version__, allow_accounts=True, users=[user])
        page = p.get_absolute_url()
        self.assertNotContains(self.client.get(page), 'value="restart"')  # not her account
        AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        self.assertContains(self.client.get(page), 'value="restart"')
        self.assertContains(self.client.get(self.url("access", self.srv.pk)), 'value="restart"')
        self.sent.clear()
        self.assertContains(self.do(p, "restart"), "Enter the PIN.")
        r = self.client.post(page + f"?server={self.srv.pk}", {"do": "restart"})
        self.assertRedirects(r, self.url("access", self.srv.pk), fetch_redirect_response=False)
        self.assertEqual((self.sent, Job.objects.count()), ([], 0))
        yes = mock.patch("netbox_linux_agent.accounts.confirm", return_value="")
        yes.start()
        self.addCleanup(yes.stop)
        Server.objects.update(enabled=False)
        self.do(p, "restart")
        self.assertEqual((self.sent, Job.objects.count(), Person.objects.get(pk=p.pk).fp), ([], 0, old))
        Server.objects.update(enabled=True)
        self.do(p, "restart")
        p.refresh_from_db()
        self.assertNotEqual(p.fp, old)
        self.assertEqual(([m[0] for m in self.sent], p.pin_told, p.verified), ([p.email] * 3, None, None))
        first = self.sent[0][1] + self.sent[0][2]
        for word in ("NOT VALID ANY MORE", "JAVOR", f"rm -f ~/.ssh/id_ed25519_{p.login}\n", f"{p.login}.ppk"):
            self.assertIn(word, first)
        self.assertNotIn(self.srv.name, first)
        self.assertNotIn("{", "".join(m[1] + m[2] for m in self.sent))
        self.assertEqual([re.search(r"\((\d/\d)\)", m[1])[1] for m in self.sent], ["1/3", "2/3", "3/3"])
        self.assertNotIn("preparing", self.sent[1][2])
        jobs = list(Job.objects.order_by("pk").values_list("action", "params"))
        self.assertEqual([x for x, _ in jobs], ["login_reset", "login_on", "key_remove", "key_remove"])
        self.assertEqual((jobs[1][1]["key"], jobs[2][1]["fp"], jobs[3][1]["fp"]), (p.key_line, old, "SHA256:older"))
        self.do(p, "restart")  # still working: nothing for the second time
        self.assertEqual((len(self.sent), Job.objects.count()), (3, 4))

    def test_new_key_and_guide(self):
        """Only the key changes, the code, the PIN and the call stay; the guide has no key in it and needs no PIN."""
        p = self.person()
        page, access = p.get_absolute_url(), self.url("access", self.srv.pk)
        self.do(p, "key_guide")
        self.assertEqual(self.sent, [])  # no key yet
        persons.send_pin(p)
        p.refresh_from_db()
        old, digest = p.fp, p.pin_digest
        key = lambda fp, paused=False: {"type": "ssh-ed25519", "bits": 256, "comment": "x", "paused": paused, "fp": fp}  # noqa: E731
        user = {"name": p.login, "uid": 1001, "level": "admin", "human": True, "login": True, "local": True, "password": "locked", "keys": [key(old), key("SHA256:older", True), key("SHA256:stranger")], "sudo": [], "groups": [], "code": {"state": "ready", "since": 5}}
        team = {**user, "name": "team", "uid": 1002, "keys": [key(old)], "code": {}}
        root = {**user, "name": "root", "uid": 0, "password": "set", "keys": [], "code": {}}
        KeyOwner.objects.create(fp="SHA256:older", person=p)
        Person.objects.filter(pk=p.pk).update(verified=timezone.now(), own_pin="x", own_pin_at=5)
        AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        Server.objects.update(cover="JAVOR", testing=True, accounts_on=True, agent_version=__version__, allow_accounts=True, users=[root, user, team])
        for url in (page, access):
            for do in ("key_new", "key_guide"):
                self.assertContains(self.client.get(url), f'value="{do}"')
        self.sent.clear()
        r = self.client.post(page + f"?server={self.srv.pk}", {"do": "key_guide"})
        self.assertRedirects(r, access + f"#acc-{p.login}", fetch_redirect_response=False)
        mail = self.sent.pop()
        self.assertEqual((mail[0], len(mail) > 3 and bool(mail[3]), Job.objects.count()), (p.email, False, 0))
        self.assertIn(f"puttygen ~/.ssh/id_ed25519_{p.login} -o ~/{p.login}.ppk", mail[2])
        self.assertNotIn("PRIVATE", mail[2])
        self.assertContains(self.do(p, "key_new"), "Enter the PIN.")
        self.assertEqual((self.sent, Job.objects.count(), p.fp), ([], 0, old))
        self.enterContext(mock.patch("netbox_linux_agent.accounts.confirm", return_value=""))
        Server.objects.update(enabled=False)
        self.do(p, "key_new")
        self.assertEqual((self.sent, Job.objects.count(), p.fp, p.keys.count()), ([], 0, old, 2))
        Server.objects.update(enabled=True)
        with mock.patch("netbox_linux_agent.persons.mailer.send", side_effect=mailer.MailError("no mail")):
            self.assertContains(self.do(p, "key_new"), "no mail")
        self.assertEqual((Job.objects.count(), p.fp), (0, old))
        r = self.do(p, "key_new")
        self.assertContains(r, f"{self.srv.name}/team")  # it works there too, said and not touched
        self.assertNotEqual(p.fp, old)
        self.assertEqual((p.file_ppk, p.file_openssh, p.pin_digest, p.own_pin, bool(p.verified), p.keys.filter(fp=p.fp).count()), ("", "", digest, "x", True, 1))
        jobs = list(Job.objects.order_by("pk").values_list("action", "params"))
        self.assertEqual([x for x, _ in jobs], ["login_on", "key_remove", "key_remove"])
        self.assertEqual((jobs[0][1]["key"], [j[1]["fp"] for j in jobs[1:]]), (p.key_line, [old, "SHA256:older"]))  # not the one of a stranger
        mail = self.sent.pop()
        self.assertEqual((mail[0], [n for n, _ in mail[3]]), (p.email, [f"{p.login}.ppk", f"id_ed25519_{p.login}"]))
        for word in ("JAVOR", "DELETE THE OLD FILES FIRST", "Pageant", f"IdentityFile ~/.ssh/id_ed25519_{p.login}"):
            self.assertIn(word, mail[2])
        self.assertNotIn(self.srv.name, mail[1] + mail[2])
        self.assertNotIn("{", mail[1] + mail[2])
        secret = mail[3][1][1].splitlines()[2]
        for text in [str(e.detail) for e in AuditEvent.objects.all()] + [str(j.params) for j in Job.objects.all()]:
            self.assertNotIn(secret, text)
        self.do(p, "key_new")  # still working: nothing for the second time
        self.assertEqual((self.sent, Job.objects.count()), ([], 3))
        Job.objects.all().delete()
        Person.objects.filter(pk=p.pk).update(own_key=True)  # her own pair: NetBox cannot make it
        for do in ("key_new", "key_guide"):
            self.do(p, do)
            self.assertNotContains(self.client.get(access), f'value="{do}"')
        self.assertEqual((self.sent, Job.objects.count()), ([], 0))

    def test_mails_in_audit(self):
        """Every mail that went out: to whom and what about, never the text; in the small audit of the servers of the person."""
        p, other = self.person(), Server.objects.create(name="web2", key_hash=hash_key("o" * 43), status="approved")
        AccountOwner.objects.create(server=self.srv, username=p.login, person=p)
        persons.send_pin(p)
        with mock.patch("netbox_linux_agent.mailer.deliver") as out, mock.patch("netbox_linux_agent.mailer.send", SEND):
            mailer.send(p.email, "Guide\nfor you", "SECRET-TEXT", [("a.ppk", "SECRET-FILE")], person=p)
            mailer.send("boss@example.com", "only web2", "x", server=other)
        self.assertEqual(out.call_count, 2)
        rows = list(AuditEvent.objects.filter(code="mail_sent").order_by("pk"))
        self.assertEqual([(e.detail, e.person, e.server) for e in rows], [(f"Guide for you → {p.email}", p, None), ("only web2 → boss@example.com", None, other)])
        with CaptureQueriesContext(connection) as asked:  # the language is asked once, not for every word
            self.client.get(self.url("audit"))
        self.assertLess(len(asked), 60)
        with mock.patch("netbox_linux_agent.mailer.deliver"), mock.patch("netbox_linux_agent.mailer.send", SEND):
            self.do(p, "key_guide")
        row = AuditEvent.objects.filter(code="mail_sent").order_by("pk").last()
        self.assertEqual((row.username, "Guide: how to make the .ppk file" in row.detail, row.person), (get_user_model().objects.get(pk=row.user_id).username, True, p))  # who clicked
        with mock.patch("netbox_linux_agent.mailer.send", side_effect=mailer.MailError("no TLS")):
            self.do(p, "key_guide")
        self.assertTrue(AuditEvent.objects.filter(code="mail_failed", person=p, ok=False, detail__contains="no TLS").exists())
        here, there = (self.client.get(self.url("server_tab", s.pk, "audit")) for s in (self.srv, other))
        self.assertContains(here, "Guide for you")
        self.assertNotContains(here, "only web2")
        self.assertNotContains(here, "SECRET")
        self.assertContains(there, "only web2")
        self.assertNotContains(there, "Guide for you")

    def test_winscp_in_every_mail_about_a_key(self):
        """New account, reset, new key, guide, and an own text of the administrator too (owner, 0.9.44)."""
        p = self.person()
        persons.send_pin(p)
        self.sent.clear()
        persons.send_key(p)
        persons.send_key(p, reset=True)
        Settings.objects.filter(pk=1).update(key_text="Own text {subor}\n{prikaz}\n")
        persons.send_key(p)
        persons.send_guide(p)
        persons.send_new_key(p, persons.replace_key(p), ["JAVOR"])
        self.assertEqual(len(self.sent), 5)
        for m in self.sent:
            for word in ("Leave the password EMPTY", "Respond with password to the first prompt", f"choose the file {p.login}.ppk", "always with PuTTY or ssh first"):
                self.assertEqual(m[2].count(word), 1, (m[1], word))
            self.assertNotIn("{", m[2])
        self.assertIn("Own text", self.sent[2][2])

    def test_cover_name(self):
        for word, why in (("WEB", "give away"), ("ja vor", "One word"), ("DĂB", "One word")):
            with self.assertRaisesMessage(ValueError, why):
                logins.clean_cover(self.srv, word)
        Server.objects.create(name="other", cover="SOKOL")
        with self.assertRaisesMessage(ValueError, "Another server"):
            logins.clean_cover(self.srv, "sokol")
        self.assertEqual(logins.clean_cover(self.srv, "javor"), "JAVOR")
        self.assertEqual(len(set(logins.WORDS)), len(logins.WORDS))
        self.assertTrue(all(re.fullmatch("[A-Z]{3,12}", x) for x in logins.WORDS))

    def test_pin_and_key(self):
        from cryptography.hazmat.primitives.serialization import load_ssh_private_key

        p = self.person()
        self.do(p, "send_pin")
        first = self.pin()
        self.assertEqual(self.sent[-1][0], "jozko@firma.sk")
        self.assertNotIn(first, " ".join(str(v) for v in Person.objects.filter(pk=p.pk).values()[0].values()))
        self.assertIsNone(p.verified)
        self.do(p, "send_key")
        (name, ppk), (_other, openssh) = self.sent[-1][3]
        self.assertEqual(name, "eva.ppk")
        self.assertIn("Encryption: none", ppk)
        self.assertNotIn(first, self.sent[-1][2] + ppk)
        r = self.do(p, "call", half="WRONGXXX")
        self.assertContains(r, "Attempts left: 4")
        self.assertNotContains(r, 'id="la-second"')
        r = self.do(p, "call", half=f" {first[:4].lower()} {first[4:]}")
        self.assertContains(r, "No server waits for the first login")
        second = re.search(r'id="la-second"[^>]*>([A-Z2-9]{8})<', r.content.decode())[1]
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIsNotNone(p.verified)
        s = self.client.session
        s["linux_agent_call"] = {**s["linux_agent_call"], "until": 0}  # five minutes later
        s.save()
        self.assertNotContains(self.client.get(self.url("person", p.pk)), second)
        key = load_ssh_private_key(openssh.encode(), None)  # the PIN is for the server, once (owner, 0.9.23)
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        self.assertEqual(key.public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH).decode(), p.pub_key.rsplit(" ", 1)[0])
        self.assertFalse(AuditEvent.objects.filter(detail__contains=first).exists() or AuditEvent.objects.filter(detail__contains=second).exists())
        # this key goes to a server only with 2FA (0.9)
        self.client.post(self.add, {"target": self.target, "key": p.pub_key, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 0)
        # a new PIN: the old one stops at once
        self.do(p, "send_pin")
        self.assertNotContains(self.do(p, "call", half=first), 'id="la-second"')

    def test_five_wrong_and_expired(self):
        p = self.person()
        self.do(p, "send_pin")
        first = self.pin()
        for _ in range(5):
            self.do(p, "call", half="AAAAAAAA")
        self.assertEqual((p.pin_digest, p.pin_second, p.file_ppk), ("", "", ""))
        self.assertNotContains(self.do(p, "call", half=first), 'id="la-second"')
        self.do(p, "send_pin")
        Person.objects.update(pin_sent=timezone.now() - timedelta(days=31))
        self.assertNotContains(self.do(p, "call", half=self.pin()), 'id="la-second"')
        n = len(self.sent)
        self.do(p, "send_key")
        self.assertEqual(len(self.sent), n)
        persons.cleanup()
        p.refresh_from_db()
        self.assertEqual((p.pin_second, p.file_ppk, p.file_openssh), ("", "", ""))

    def test_failed_mail_changes_nothing(self):
        p = self.person()
        with mock.patch("netbox_linux_agent.mailer.send", side_effect=mailer.MailError("no TLS")):
            self.assertContains(self.do(p, "send_pin"), "no TLS")
        self.assertEqual((p.pin_digest, p.pub_key), ("", ""))
        self.assertTrue(AuditEvent.objects.filter(code="person_pin", ok=False).exists())

    def test_change_of_mail(self):
        adm2 = get_user_model().objects.create_superuser("adm2", email="adm2@firma.sk")
        get_user_model().objects.create_superuser("adm3", email="adm3@firma.sk")  # not chosen on the page Mail
        Settings.objects.get(pk=1).mail_admins.add(adm2)
        p = self.person()
        self.assertEqual(self.sent[-1][0], "adm2@firma.sk")  # the other administrator knows about a new person
        self.do(p, "send_pin")
        self.do(p, "call", half=self.pin())
        self.client.post(self.url("person_mail", p.pk), {"email": "new@firma.sk"})
        p.refresh_from_db()
        self.assertEqual((p.email, p.verified, p.file_ppk, p.pin_digest), ("new@firma.sk", None, "", ""))
        self.assertEqual({m[0] for m in self.sent[-2:]}, {"adm2@firma.sk", "jozko@firma.sk"})
        self.assertContains(self.client.get(self.url("person", p.pk)), "The mail in NetBox is different")

    def test_source_deleted(self):
        p = self.person()
        self.contact.delete()
        self.assertContains(self.client.get(self.url("person", p.pk)), "Deleted in NetBox")
        self.assertContains(self.client.get(self.url("persons")), "Deleted in NetBox")

    def test_owner_and_end(self):
        p, users = self.person(), [dict(u) for u in self.users]
        users[1]["keys"] = [{"type": "ssh-ed25519", "fp": "SHA256:abc", "comment": "eva@old", "bits": 256, "paused": False},
                            {"type": "ssh-ed25519", "fp": "SHA256:svc", "comment": "backup", "bits": 256, "paused": False},
                            {"type": "ssh-ed25519", "fp": "SHA256:other", "comment": "stranger", "bits": 256, "paused": False}]
        self.agent("inventory/", {**INV, "users": users})
        owner = self.url("owner")
        self.client.post(owner + "?fp=SHA256:abc", {"person": p.pk})
        self.client.post(owner + "?fp=SHA256:svc", {"person": p.pk, "service": "on"})
        self.client.post(owner + f"?server={self.srv.pk}&user=eva", {"person": p.pk})
        self.assertEqual(self.client.get(owner + "?fp=SHA256:none").status_code, 404)
        self.assertEqual(AccountOwner.objects.get().person, p)
        self.assertEqual(Job.objects.count(), 0)  # nothing on the server
        self.assertContains(self.client.get(self.url("keys")), "Jozko Novak")
        self.assertContains(self.client.get(self.url("server_tab", self.srv.pk, "users"), follow=True), "Jozko Novak")
        self.assertContains(self.client.get(self.url("person", p.pk)), "stranger")  # a key of nobody in her account
        self.do(p, "send_pin")
        Job.objects.create(server=self.srv, action="refresh", user=self.admin)  # a running job does not stop it
        self.do(p, "end")
        self.assertEqual([j.params for j in Job.objects.filter(action="key_pause")], [{"user": "eva", "fp": "SHA256:abc"}])  # not the service
        self.assertEqual((p.file_ppk, p.pin_digest), ("", ""))
        n = len(self.sent)
        self.assertEqual(self.client.post(self.url("person", p.pk), {"do": "send_pin"}).status_code, 404)
        self.assertEqual(self.client.get(self.url("person_mail", p.pk)).status_code, 404)
        self.assertEqual(len(self.sent), n)
        self.assertContains(self.client.get(self.url("keys")), "ended person")
        self.do(p, "reopen")
        self.assertEqual((p.ended, p.verified), (None, None))
        Person.objects.update(ended=timezone.now() - timedelta(days=366))
        persons.cleanup()
        self.assertEqual((Person.objects.count(), KeyOwner.objects.count()), (0, 0))

    def test_one_key_one_person(self):
        p, q = self.person(), Person.objects.create(name="Fero", login="fero", email="fero@firma.sk", phone="1", source="user")
        url = self.url("owner") + "?fp=SHA256:abc"
        self.client.post(url, {"person": p.pk})
        self.assertContains(self.client.get(url), "The key belongs to")
        self.client.post(url, {"person": q.pk})
        self.client.post(url, {"person": ""})
        self.assertEqual(KeyOwner.objects.get().person, p)
        self.client.post(url, {"cancel": "1"})
        self.assertFalse(KeyOwner.objects.exists())
        self.assertContains(self.client.post(url, {"person": ""}), "Choose whose key it is")
        self.client.post(url, {"person": q.pk})
        self.assertEqual(KeyOwner.objects.get().person, q)
        KeyOwner.objects.update(mailed=True)
        self.client.post(url, {"cancel": "1"})
        self.assertTrue(KeyOwner.objects.exists())  # made by NetBox for her

    def test_company(self):
        group = ContactGroup.objects.create(name="Firma X", slug="x")
        contact = Contact.objects.create(name="Jano X", email="jano@x.sk", phone="1")
        contact.groups.add(group)
        Contact.objects.create(name="Cudzi", email="c@y.sk")
        self.assertContains(self.client.get(self.url("companies")), "Firma X")
        self.client.post(self.url("companies"), {"group": group.pk})
        c = Company.objects.get()
        page = self.url("company", c.pk)
        self.assertContains(self.client.get(page), "Jano X")
        self.assertNotContains(self.client.get(page), "Cudzi")
        self.assertIsNone(CompanyAccount.objects.first())
        for account, dirs in ((f"{self.srv.pk}:root", ""), (f"{self.srv.pk}:nobody", ""), ("x", ""), (self.target, "/etc"), (self.target, "opt"), (self.target, "/opt/../etc")):
            self.client.post(page, {"do": "add", "account": account, "dirs": dirs})
        self.assertEqual(CompanyAccount.objects.count(), 0)
        self.assertEqual(self.agent("checkin/", {"version": __version__})["watch"], {"accounts": [], "dirs": {}})
        self.client.post(page, {"do": "add", "account": self.target, "dirs": "/opt/p/"})
        self.assertEqual(self.agent("checkin/", {"version": __version__})["watch"], {"accounts": ["eva"], "dirs": {"/opt/p": "eva"}})
        self.assertEqual([*Server.objects.get(pk=self.srv.pk).frozen], ["eva"])  # it runs programs
        p = Person.objects.create(name="Jano X", login="jano", email="jano@x.sk", phone="1", source="contact", contact=contact)
        KeyOwner.objects.create(fp="SHA256:jano", person=p)
        AccountOwner.objects.create(server=self.srv, username="jano", person=p)
        now = int(time.time())
        batch = {"events": [
            {"kind": "login", "user": "root", "ip": "192.0.2.9", "fp": "SHA256:jano", "text": "publickey", "t": now - 60, "n": 1},
            {"kind": "login", "user": "root", "ip": "192.0.2.8", "fp": "SHA256:who", "text": "publickey", "t": now - 50, "n": 1},
            {"kind": "switch", "user": "jano", "target": "eva", "t": now - 40, "n": 1},
            {"kind": "service_restart", "user": "", "target": "eva", "text": "<b>prog", "t": now - 30, "n": 1},
            {"kind": "login_failed", "user": "", "ip": "bad", "text": "a", "t": "x", "n": -5}, {"kind": "zle"}, 7],
            "programs": {"eva": [{"kind": "service", "name": "<b>prog", "state": "running", "since": now}, "x"], "cudzi": []}}
        self.agent("events/", batch)
        self.agent("events/", {**batch, "programs": "x"})  # the answer was lost, the same again
        self.assertEqual(AuditEvent.objects.filter(code__in=("ev_login", "ev_switch", "ev_service_restart")).count(), 4)
        root = AuditEvent.objects.get(code="ev_login", ip="192.0.2.9")
        self.assertEqual((root.person, root.account, int(root.created.timestamp())), (p, "root", now - 60))
        self.assertIsNone(AuditEvent.objects.get(ip="192.0.2.8").person)
        r = self.client.get(page)
        self.assertContains(r, "Switched to the account")
        self.assertContains(r, "system or root")
        self.assertNotContains(r, "<b>prog")
        self.assertNotContains(r, "192.0.2.8")  # not a person of the company
        audit = self.url("audit")
        self.assertContains(self.client.get(audit), "person unknown")
        for q, yes, no in ((f"company={c.pk}", "192.0.2.9", "192.0.2.8"), (f"person={p.pk}", "192.0.2.9", "192.0.2.8"), ("only=logins", "192.0.2.8", "prog"),
                           (f"server={self.srv.pk}&since=2020-01-01&until=2999-01-01", "192.0.2.8", "zzz"), ("until=2020-01-01&person=x&since=zle", "Nothing yet", "192.0.2.8")):
            r = self.client.get(audit + "?" + q)
            self.assertContains(r, yes)
            self.assertNotContains(r, no)
        for i in range(5):  # an unknown account that comes all the time makes one row
            self.agent("events/", {"events": [{"kind": "sudo", "user": "zabbix", "target": "root", "text": "x", "t": now - 100 + i, "n": 1}]})
        self.assertEqual(AuditEvent.objects.get(account="zabbix").count, 5)
        group.delete()
        self.assertEqual(self.client.get(page).status_code, 200)
        self.client.post(page, {"do": "delete"})
        self.assertEqual((Company.objects.count(), Person.objects.count(), Job.objects.count()), (0, 1, 0))

    def test_end_says_what_stays(self):
        p = self.person()
        self.client.post(self.url("owner") + "?fp=SHA256:abc", {"person": p.pk})
        Server.objects.update(accounts_on=False)
        self.assertContains(self.do(p, "end"), "Pause these keys by hand: web1/eva")

    def test_own_key(self):
        p = self.person()
        self.assertContains(self.client.post(self.url("person_key", p.pk), {"key": "-----BEGIN OPENSSH PRIVATE KEY-----"}), "invalid")
        self.client.post(self.url("person_key", p.pk), {"key": KEY})
        p.refresh_from_db()
        self.assertTrue(p.own_key)
        self.client.post(self.add, {"target": self.target, "key": KEY, "person": self.whose().pk})
        self.assertEqual(Job.objects.count(), 1)  # an own key may go to a server

    def test_texts(self):
        self.client.post(self.url("person_texts"), {"admin_contact": "Admin 0900", "pin_text": "nic", "key_text": "x", "keep_days": "10"})
        self.assertEqual(Settings.load().admin_contact, "")
        self.client.post(self.url("person_texts"), {"admin_contact": "Admin 0900", "pin_text": "Ahoj {meno}\n\n{pin}\n{kontakt} {ine}", "key_text": persons.key_text(), "keep_days": "10"})
        self.assertEqual((Settings.load().key_text, Settings.load().keep_days), ("", 10))
        self.do(self.person(), "send_pin")
        self.assertIn("Admin 0900 {ine}", self.sent[-1][2])

    def test_only_administrator_persons(self):
        p = self.person()
        user = get_user_model().objects.create_user("viewer")
        perm = ObjectPermission.objects.create(name="v", actions=["view", "add", "change"])
        perm.object_types.set(ObjectType.objects.filter(app_label="netbox_linux_agent"))
        perm.users.add(user)
        self.client.force_login(user)
        for url in (self.url("persons"), self.url("person_choose"), self.url("person", p.pk), self.url("person_edit", p.pk), self.url("person_texts"), self.url("owner") + "?fp=SHA256:abc",
                    self.url("companies"), self.url("important"), self.url("caretakers", self.srv.pk) + "?user=eva", self.url("ops", self.srv.pk), self.url("company", Company.objects.create(name="x").pk)):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_mail_needs_tls(self):
        from netbox_user_pin import service
        st = service.get_settings()
        st.smtp_server, st.mail_from_address, st.smtp_security = "mail.firma.sk", "nb@firma.sk", "none"
        with mock.patch.object(service, "get_settings", return_value=st):
            self.assertIn("encryption", REAL_PROBLEM())
            st.smtp_security = "starttls"
            self.assertEqual(REAL_PROBLEM(), "")

    def test_mail_page(self):
        """Own mail server: the password only encrypted, never shown and never sent to another server."""
        from netbox_user_pin import service
        from netbox_user_pin.mail import encrypt_password

        page, data = self.url("mail"), {"do": "save", "mail_from": "nb@firma.sk", "mail_server": "mail.firma.sk", "mail_port": 587, "mail_security": "starttls", "mail_user": "nb", "mail_owner": "on"}
        st = service.get_settings()
        st.smtp_server, st.mail_from_address, st.smtp_security, st.smtp_auth, st.smtp_username, st.smtp_password = "pin.firma.sk", "pin@firma.sk", "ssl", True, "pin", encrypt_password("Tajne1")
        with mock.patch.object(service, "get_settings", return_value=st):
            self.assertContains(self.client.get(page), "pin.firma.sk")
            self.client.post(page, {"do": "take"})
        now = Settings.load()
        self.assertEqual((now.mail_server, now.mail_security, now.mail_user), ("pin.firma.sk", "ssl", "pin"))
        self.assertNotIn("Tajne1", now.mail_password)

        def login():
            with mock.patch("smtplib.SMTP") as smtp:
                REAL_SEND("eva@firma.sk", "x", "y")
            return smtp.return_value.login.call_args[0]

        with mock.patch("smtplib.SMTP_SSL") as smtp:
            REAL_SEND("eva@firma.sk", "x", "y")
        smtp.return_value.login.assert_called_once_with("pin", "Tajne1")
        self.assertContains(self.client.post(page, data), "Enter the password.")
        self.client.post(page, {**data, "password": "Tajne2"})
        self.client.post(page, {**data, "mail_name": "NetBox"})  # empty = the stored one stays
        self.assertEqual(login(), ("nb", "Tajne2"))
        self.assertNotContains(self.client.get(page), "Tajne2")
        self.assertFalse(AuditEvent.objects.filter(detail__contains="Tajne").exists())
        self.sent.clear()
        self.client.post(page, {"do": "test", "to": "me@firma.sk"})
        self.assertEqual([m[0] for m in self.sent], ["me@firma.sk"])


REAL_SEND = mailer.send
REAL_PROBLEM = mailer.problem
