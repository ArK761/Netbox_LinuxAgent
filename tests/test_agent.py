"""Agent alone, no NetBox needed:  python3 -m unittest tests.test_agent"""
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parent.parent / "netbox_linux_agent"
loader = importlib.machinery.SourceFileLoader("nla", str(ROOT / "agent_dist" / "netbox-linux-agent"))
nla = importlib.util.module_from_spec(importlib.util.spec_from_loader("nla", loader))
loader.exec_module(nla)


def pkg(name, new="2", security=False, arch="amd64"):
    return {"name": name, "version": "1", "arch": arch, "new": new, "security": security}


class Parsers(unittest.TestCase):
    def test_apt(self):
        out = ("Listing...\njq/noble-updates,noble-security 1.7.1-4 amd64 [upgradable from: 1.7.1-3]\n"
               "tzdata/noble-updates 2026a all [upgradable from: 2025b]\n")
        self.assertEqual(nla.parse_apt_upgradable(out), {("jq", "amd64"): ("1.7.1-4", True), ("tzdata", "all"): ("2026a", False)})

    def test_dpkg_only_installed(self):
        rows = nla.parse_dpkg("ii \tjq\t1.7\tamd64\tJSON\nrc \told\t1\tamd64\tremoved\nhi \theld\t1\tamd64\tx\n", {"jq"})
        self.assertEqual([(r["name"], r["manual"]) for r in rows], [("jq", True), ("held", False)])

    def test_dnf(self):
        out = "\nopenssl.x86_64    1:3.0.7-28.el9   baseos\nbash.x86_64   5.1.8-9.el9  baseos\nObsoleting Packages\nx.noarch 1 y\n"
        sec = "RLSA-1 Important/Sec. openssl-3.0.7-28.el9.x86_64\n"
        self.assertEqual(nla.parse_dnf_updates(out, sec),
                         {("openssl", "x86_64"): ("1:3.0.7-28.el9", True), ("bash", "x86_64"): ("5.1.8-9.el9", False)})

    def test_sudo_levels(self):
        full = nla.parse_sudo("Matching Defaults\n\nUser a may run the following commands on h:\n    (ALL : ALL) ALL\n    (root) NOPASSWD: /bin/ls\n")
        self.assertEqual(full, ["(ALL : ALL) ALL", "(root) NOPASSWD: /bin/ls"])
        self.assertEqual(nla.level_of(1000, [], full), "admin")
        self.assertEqual(nla.level_of(1000, [], ["(ALL) NOPASSWD: ALL"]), "admin")
        self.assertEqual(nla.level_of(1000, [], ["(root) /usr/bin/apt"]), "limited")
        self.assertEqual(nla.level_of(1000, ["docker"], ["(root) /usr/bin/apt"]), "root_group")
        self.assertEqual(nla.level_of(1000, ["users"], nla.parse_sudo("User b is not allowed to run sudo on h.")), "user")
        self.assertEqual(nla.level_of(0, [], []), "root")

    def test_versions(self):
        with tempfile.TemporaryDirectory() as d:
            nb = pathlib.Path(d, "netbox", "netbox")
            nb.mkdir(parents=True)
            (nb / "release.yaml").write_text('version: "4.7.7"\nedition: "Community"\n')
            self.assertEqual(nla.dir_version(str(nb.parent)), "4.7.7")
            app = pathlib.Path(d, "app-1.2.3")
            app.mkdir()
            self.assertEqual(nla.dir_version(str(app)), "1.2.3")

    def test_ssh_keys_never_leak_the_key(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, ".ssh")
            p.mkdir()
            (p / "authorized_keys").write_text("# c\nssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f me@pc\nroot:$6$hash:1::\n")
            key, = nla.ssh_keys(d)
            self.assertEqual((key["type"], key["comment"]), ("ssh-ed25519", "me@pc"))
            self.assertNotIn("AAAA", str(key))


class Jobs(unittest.TestCase):
    def setUp(self):
        for name, value in (("manager", "apt"), ("native_arch", "amd64")):
            p = mock.patch.object(nla, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_only_known_updates(self):
        pkgs = [pkg("jq", security=True), pkg("vim"), pkg("bash", new="")]
        cmd = nla.job_command("update_packages", ["jq", "vim-", "bash", "--purge", "evil"], pkgs)
        self.assertEqual(cmd[-2:], ["install", "jq"])
        self.assertIn("--only-upgrade", cmd)
        self.assertEqual(nla.job_command("update_security", [], pkgs)[-1], "jq")
        self.assertEqual(nla.job_command("update_packages", ["evil"], pkgs), [])
        with self.assertRaises(ValueError):
            nla.job_command("rm", [], pkgs)

    def agent(self, **conf):
        a = nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k", **conf))
        a.sent = []
        a.post = lambda path, data: a.sent.append((path, data)) or {}
        return a

    def test_key_header(self):
        a = nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k1"))
        a.http = mock.MagicMock()
        a.http.open.return_value.__enter__.return_value.read.return_value = b"{}"
        a.post("checkin/", {})
        self.assertEqual(a.http.open.call_args[0][0].get_header("Authorization"), "Token k1")  # NetBox_UserPIN needs this form

    def test_read_only_and_unknown_action(self):
        a = self.agent(ALLOW_UPDATES="no")
        self.assertEqual(a.execute({"id": 1, "action": "update_all"})[0], "failed")
        self.assertIn("SECURITY", a.execute({"id": 1, "action": "shell"})[1])

    def test_new_token(self):
        a, saved = self.agent(), []
        with mock.patch.object(nla, "save_conf", lambda c: saved.append(c["KEY"])), mock.patch.object(nla, "log"):
            for bad in ("x", 'a"; rm' + "x" * 40, None):
                a.take_token(bad)
            self.assertEqual(saved, [])
            a.take_token("n" * 43)
            self.assertEqual((a.conf["KEY"], saved), ("n" * 43, ["n" * 43]))

            def refuse(path, data):
                raise nla.urllib.error.HTTPError("u", 403, "", None, None)
            a.post = refuse
            a.take_token("m" * 43)
            self.assertEqual((a.conf["KEY"], saved[-1]), ("n" * 43, "n" * 43))

    def test_job_runs_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "log"):
            a, runs = self.agent(), []
            a.execute = lambda job: runs.append(job["id"]) or ("ok", "done")
            for _ in range(2):  # the answer was lost, NetBox offers it again
                a.handle({"id": 7, "action": "update_all"})
            self.assertEqual(runs, [7])
            self.assertEqual(a.sent, [("job/7/", {"status": "ok", "output": "done"})] * 2)
            pathlib.Path(d, "job.json").write_text(json.dumps({"id": 8}))  # restarted in the middle of job 8
            a.handle({"id": 8, "action": "update_all"})
            self.assertEqual((runs, a.sent[-1][1]["status"]), ([7], "failed"))

    def test_self_update(self):
        with tempfile.TemporaryDirectory() as d:
            me = pathlib.Path(d, "agent")
            a = self.agent()
            good, bad = b"print('9.9.9')\n", b"import sys; sys.exit('broken')\n"
            sha = lambda x: nla.hashlib.sha256(x).hexdigest()  # noqa: E731
            with mock.patch.object(nla, "__file__", str(me), create=True):
                for raw, want, result in ((good, sha(bad), "failed"), (good, None, "failed"), (bad, sha(bad), "failed"), (good, sha(good), "ok")):
                    me.write_bytes(b"old")
                    a.download = lambda path, raw=raw: raw
                    self.assertEqual(a.self_update(want)[0], result)
                    self.assertEqual(me.read_bytes(), good if result == "ok" else b"old")
                    self.assertEqual(a.restart, result == "ok")
            self.assertFalse(pathlib.Path(d, "agent.new").exists())
        for off in ("ALLOW_UPDATES", "ALLOW_SELF_UPDATE"):
            self.assertEqual(self.agent(**{off: "no"}).execute({"id": 1, "action": "update_agent", "sha256": "x"})[0], "failed")

    def test_http_refused(self):
        with self.assertRaises(SystemExit):
            nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="http://nb.example/api/", KEY="k"))


class Users(unittest.TestCase):
    def test_service_and_domain_accounts(self):
        U = nla.pwd.struct_passwd
        local = [U(("root", "x", 0, 0, "", "/root", "/bin/bash")), U(("librenms", "x", 999, 999, "", "/opt/librenms", "/bin/bash")),
                 U(("www-data", "x", 33, 33, "", "/var/www", "/usr/sbin/nologin")), U(("app", "x", 1014, 5014, "", "/opt/app", "/usr/sbin/nologin")),
                 U(("poller", "x", 998, 998, "", "/opt/librenms", "/usr/sbin/nologin")), U(("nobody", "x", 65534, 65534, "", "/nonexistent", "/usr/sbin/nologin"))]
        eva, adam = U(("eva@corp", "*", 70001, 70001, "", "/home/corp/eva", "/bin/bash")), U(("adam@corp", "*", 70002, 70002, "", "/home/x", "/bin/bash"))
        with mock.patch.object(nla.pwd, "getpwall", return_value=local), mock.patch.object(nla.pwd, "getpwuid", return_value=eva), \
                mock.patch.object(nla.pwd, "getpwnam", side_effect=lambda n: {"adam@corp": adam}[n]), \
                mock.patch.object(nla.grp, "getgrall", return_value=[nla.grp.struct_group(("sudo", "x", 27, ["adam@corp", "deleted"]))]), \
                mock.patch.object(nla.glob, "glob", side_effect=[["/home/corp"], []]), mock.patch.object(nla.os.path, "isdir", return_value=True), \
                mock.patch.object(nla.os, "stat", return_value=mock.Mock(st_uid=70001)), mock.patch.object(nla, "have", return_value=False), \
                mock.patch.object(nla, "ssh_keys", return_value=[]), mock.patch.object(nla, "read", return_value=""), \
                mock.patch.object(nla, "groups_of", return_value=[]), mock.patch.object(nla, "system_accounts", return_value={"www-data", "nobody"}), mock.patch.object(nla, "last_logins", return_value={}):
            rows = {u["name"]: u["human"] for u in nla.users()}
        self.assertEqual(rows, {"root": True, "librenms": True, "www-data": False, "app": True, "poller": True, "nobody": False, "eva@corp": True, "adam@corp": True})

    def test_system_accounts(self):
        files = {"/s.conf": 'u systemd-network - "x"\ng render -\nu! new-one 5\n', "/a.postinst": "adduser --system \\\n  --home /var/lib/snmp Debian-snmp\n",
                 "/b.postinst": 'MYSQL_USER="mysql"\nuseradd -r $MYSQL_USER\n', "/c.postinst": "echo librenms\n"}
        with mock.patch.object(nla, "read", side_effect=lambda p, *a: files.get(p, "")), \
                mock.patch.object(nla.glob, "glob", side_effect=[["/s.conf"], ["/a.postinst", "/b.postinst", "/c.postinst"], []]):
            names = nla.system_accounts()
        self.assertLessEqual({"www-data", "systemd-network", "new-one", "Debian-snmp", "mysql"}, names)
        self.assertFalse({"librenms", "render"} & names)


class Held(unittest.TestCase):
    def test_never_offered(self):
        def run(cmd, *a):
            return 0, {"dpkg-query": "hi \tfilebeat\t8.1\tamd64\tx\nii \tjq\t1\tamd64\tx\n", "apt": "filebeat/s-security 8.2 amd64 [upgradable from: 8.1]\n"
                       "jq/s 2 amd64 [upgradable from: 1]\n", "apt-mark": "apparmor\nfilebeat\n" if "showhold" in cmd else ""}.get(cmd[0], "")
        with mock.patch.object(nla, "manager", return_value="apt"), mock.patch.object(nla, "native_arch", return_value="amd64"), \
                mock.patch.object(nla, "run", run):
            rows = nla.packages()
            absent = rows.pop(0)
            self.assertEqual((absent["name"], absent["version"], absent["held"], absent["new"]), ("apparmor", "", True, ""))
            held = rows[0]
            self.assertEqual((held["name"], held["new"], held["security"], held["held_new"]), ("filebeat", "", False, "8.2"))
            self.assertEqual(rows[1]["new"], "2")
            self.assertEqual(nla.job_command("update_packages", ["filebeat"], rows), [])
            self.assertEqual(nla.job_command("update_security", [], rows), [])


K1 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f eva@pc"


class Accounts(unittest.TestCase):
    def test_keys_file(self):
        with tempfile.TemporaryDirectory() as home:
            path = pathlib.Path(home, ".ssh", "authorized_keys")
            nla.edit_keys(home, add=K1)
            self.assertEqual((path.read_text(), path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777), (K1 + "\n", 0o600, 0o700))
            self.assertIn("already", nla.edit_keys(home, add=K1.replace("eva@pc", "x")))
            other = '# note\nfrom="10.0.0.1" ' + K1 + "\nssh-rsa broken\nlast line"
            path.write_text(other)
            fp = nla.parse_key(K1)["fp"]
            self.assertRegex(fp, r"^SHA256:[\w+/]{43}$")
            nla.edit_keys(home, fp=fp)
            self.assertEqual(path.read_text(), "# note\nssh-rsa broken\nlast line")
            with self.assertRaises(ValueError):
                nla.edit_keys(home, fp=fp)
            target = pathlib.Path(home, "target")
            target.write_text("keep")
            os.replace(path, path.with_name("old"))
            path.symlink_to(target)
            with self.assertRaises(OSError):  # never through a link
                nla.edit_keys(home, add=K1)
            self.assertEqual(target.read_text(), "keep")

    def test_pause(self):
        with tempfile.TemporaryDirectory() as home:
            path, fp = pathlib.Path(home, ".ssh", "authorized_keys"), nla.parse_key(K1)["fp"]
            path.parent.mkdir()
            text = '# my keys\n# old note ' + K1 + '\nfrom="10.0.0.1",command="a b" ' + K1 + "\n" + K1.replace("HR4f", "HR4e") + "\n"
            path.write_text(text)
            self.assertEqual([k["paused"] for k in nla.ssh_keys(home)], [False, False])
            nla.edit_keys(home, fp=fp, do="pause")
            self.assertEqual(path.read_text(), text.replace("from=", "# from="))  # only this one line
            self.assertEqual([k["paused"] for k in nla.ssh_keys(home)], [True, False])
            for bad in ({"fp": fp, "do": "pause"}, {"add": K1}):  # paused already; adding must not go around the pause
                with self.assertRaises(ValueError):
                    nla.edit_keys(home, **bad)
            nla.edit_keys(home, fp=fp, do="resume")
            self.assertEqual(path.read_text(), text)
            nla.edit_keys(home, fp=fp, do="pause")
            nla.edit_keys(home, fp=fp)  # a paused key can be removed
            self.assertNotIn("from=", path.read_text())

    def test_only_good_keys(self):
        self.assertEqual(nla.clean_key(K1), K1)
        for bad in ("", "x", K1 + "\n" + K1, 'command="id" ' + K1, K1.replace("AAAAC3", "AAAAC4"), K1.replace("ssh-ed25519 ", "ssh-rsa "), "-----BEGIN"):
            with self.assertRaises(ValueError, msg=bad):
                nla.clean_key(bad)
        self.assertEqual(nla.clean_key(K1 + " $(id)"), K1 + "___id_")

    def test_locks(self):
        def user(name, uid=1000, level="user", **kw):
            return dict({"name": name, "uid": uid, "level": level, "human": True, "local": True, "login": True, "disabled": False,
                         "password": "set", "keys": []}, **kw)
        people = [user("root", 0, "root"), user("eva", 1001, "admin"), user("bob", 1002), user("www-data", 33, human=False), user("ad", local=False)]
        with mock.patch.object(nla, "users", return_value=people), mock.patch.object(nla, "run", return_value=(0, "")) as r, \
                mock.patch.object(nla.Agent, "save"), mock.patch.object(nla, "lock_file", return_value={"bob": ["", "locked"]}):
            for name in ("root", "www-data", "ad", "nobody-knows", "eva", ""):  # eva = the last administrator
                self.assertEqual(nla.account_job("user_lock", {"user": name})[0], "failed", name)
            r.assert_not_called()
            self.assertEqual(nla.account_job("user_lock", {"user": "bob"})[0], "ok")
            r.assert_called_once_with(["usermod", "-L", "-e", "1", "bob"])
            people.append(user("adam", 1003, "admin"))
            self.assertEqual(nla.account_job("user_lock", {"user": "eva"})[0], "ok")
            r.reset_mock()
            nla.account_job("user_unlock", {"user": "bob"})
            r.assert_called_once_with(["usermod", "-e", "", "bob"])  # it had no password before

    def test_forbidden_on_the_server(self):
        a = nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k", FORBID_ACCOUNTS="yes"))
        with mock.patch.object(a, "post"), mock.patch.object(nla, "account_job") as job:
            for action in nla.ACCOUNT_ACTIONS:
                self.assertEqual(a.execute({"id": 1, "action": action})[0], "failed")
            job.assert_not_called()


class Safety(unittest.TestCase):
    """Owner's rule: the agent deletes no directories and no system files, NetBox cannot make it run a shell."""

    def test_no_dangerous_delete(self):
        agent = (ROOT / "agent_dist" / "netbox-linux-agent").read_text()
        for bad in ("rmtree", "removedirs", "rmdir", "os.remove", "os.system", "shell=True", '"rm"', "rm -", "autoremove", "purge"):
            self.assertNotIn(bad, agent)
        self.assertEqual(re.findall(r"os\.unlink\((.*?)\)", agent), ["new"])  # only its own unused .new file
        sh = (ROOT.parent / "agent" / "install.sh").read_text()
        rms = re.findall(r"^\s*(rm .*)$", sh, re.M)
        self.assertEqual(rms, ["rm -f /usr/local/sbin/netbox-linux-agent /usr/local/sbin/netbox-linux-agent.old "
                               "/etc/systemd/system/netbox-linux-agent.service"])
        self.assertNotRegex(sh, r"rm\s+-\w*r|find .*-delete")

    def test_apt_never_removes_packages(self):
        with mock.patch.object(nla, "manager", return_value="apt"), mock.patch.object(nla, "native_arch", return_value="amd64"):
            for action in ("update_all", "update_security", "update_packages"):
                self.assertIn("--no-remove", nla.job_command(action, ["jq"], [pkg("jq", security=True)]))

    def test_dist_upgrade_removes_only_approved(self):
        sim = "Remv old [1]\nInst jq [1] (2 Debian [amd64])\nInst linux-image-9 (9 Debian [amd64])\nConf jq (2 Debian [amd64])\n"
        with mock.patch.object(nla, "run", return_value=(0, sim)) as r:
            plan, text = nla.dist_plan()
        self.assertIn("-s", r.call_args[0][0])
        self.assertEqual(plan, ["old"])
        self.assertIn("INSTALLING (1): linux-image-9", text)
        self.assertIsNone(nla.dist_command(plan, []))
        self.assertIsNone(nla.dist_command(["old", "dhcp"], ["old"]))
        self.assertNotIn("--no-remove", nla.dist_command(plan, ["old"]))
        self.assertIn("--no-remove", nla.dist_command([], ["old"]))

    def test_reboot_only_when_needed(self):
        with mock.patch.object(nla, "run", return_value=(0, "")) as r, mock.patch.object(nla, "apt_busy", return_value=False):
            with mock.patch.object(nla, "reboot_required", return_value=False):
                self.assertEqual(nla.may_reboot()[0], "failed")
            with mock.patch.object(nla, "reboot_required", return_value=True):
                self.assertEqual(nla.may_reboot()[0], "rebooting")
            r.assert_not_called()

    def test_reboot_job_ends_after_the_boot(self):
        self.assertRegex(nla.boot_id(), r"^[0-9a-f-]{36}:\d+$")
        a, job = nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k")), {"id": 9, "action": "reboot"}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "log"), \
                mock.patch.object(a, "post") as post, mock.patch.object(nla, "boot_id", return_value="one") as boot, \
                mock.patch.object(nla, "run", return_value=(0, "")) as r, \
                mock.patch.object(a, "execute", return_value=("rebooting", "x")) as ex:
            last = lambda: post.call_args[0][1]["status"]  # noqa: E731
            for _ in range(2):  # before the reboot, also when the agent restarts
                self.assertEqual((a.handle(job), last()), (10, "running"))
            boot.return_value = "two"
            a.handle(job)
            self.assertEqual((last(), ex.call_count), ("ok", 1))
            r.assert_called_once_with(["systemctl", "reboot"])
            boot.return_value = "one"
            with mock.patch.object(nla.time, "time", return_value=nla.time.time() + 700):
                a.handle(job)
            self.assertEqual(last(), "failed")

    @unittest.skipUnless(nla.have("dpkg"), "needs dpkg")
    def test_newer_kernel(self):
        a, b = "6.12.121+deb13-amd64", "6.12.122+deb13-amd64"
        self.assertTrue(nla.newer_kernel(a, [a, b]))
        self.assertFalse(nla.newer_kernel(b, [a, b]))  # rebooted, also by hand
        self.assertFalse(nla.newer_kernel(a, [a, "6.12.122+deb13-cloud-amd64"]))
        self.assertTrue(nla.newer_kernel("6.8.0-9-generic", ["6.8.0-9-generic", "6.8.0-50-generic"]))
        self.assertFalse(nla.newer_kernel(a, []))


class SameAsPlugin(unittest.TestCase):
    def test_actions_and_version(self):
        models = (ROOT / "models.py").read_text()
        self.assertEqual(eval(re.search(r"ACTIONS = (\(.*?\))", models, re.S).group(1)), nla.ACTIONS)
        self.assertIn(f'"{nla.VERSION}"', (ROOT / "version.py").read_text())
        self.assertIn(f'REF="{nla.VERSION}"', (ROOT.parent / "agent" / "install.sh").read_text())


if __name__ == "__main__":
    unittest.main()
