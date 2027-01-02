"""Agent alone, no NetBox needed:  python3 -m unittest tests.test_agent"""
import shutil
import subprocess
import base64
import hashlib
import importlib.machinery
import io
import importlib.util
import json
import os
import pathlib
import pwd
import re
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parent.parent / "netbox_linux_agent"
loader = importlib.machinery.SourceFileLoader("nla", str(ROOT / "agent_dist" / "netbox-linux-agent"))
nla = importlib.util.module_from_spec(importlib.util.spec_from_loader("nla", loader))
loader.exec_module(nla)
nla.STATE_DIR = tempfile.mkdtemp(prefix="nla-test-")  # nothing of a test into the real one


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

    def test_ssh_keys_only_the_public_part(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, ".ssh")
            p.mkdir()
            (p / "authorized_keys").write_text("# c\nssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f me@pc\nroot:$6$hash:1::\n")
            key, = nla.ssh_keys(d)
            self.assertEqual((key["type"], key["comment"]), ("ssh-ed25519", "me@pc"))
            self.assertEqual(key["line"].split(" ")[0], "ssh-ed25519")  # the public key, NetBox can carry it to another server
        with tempfile.TemporaryDirectory() as d:  # with options it stays here, they may hold a secret
            os.mkdir(d + "/.ssh")
            pathlib.Path(d, ".ssh/authorized_keys").write_text('command="run --token=xyz" ' + key["line"] + "\n")
            limited, = nla.ssh_keys(d)
            self.assertTrue(limited["options"])
            self.assertNotIn("AAAA", str(limited))
            self.assertNotIn("xyz", str(limited))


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
            pathlib.Path(d, "job.out").write_text("older")
            a.handle({"id": 77, "action": "refresh"})
            self.assertEqual(pathlib.Path(d, "job.out").read_text(), "")  # never the output of an older job
            runs.pop()
            pathlib.Path(d, "job.json").write_text(json.dumps({"id": 8}))  # restarted in the middle of job 8
            a.handle({"id": 8, "action": "update_all"})
            self.assertEqual((runs, a.sent[-1][1]["status"]), ([7], "failed"))

    def test_self_update(self):
        with tempfile.TemporaryDirectory() as d:
            me = pathlib.Path(d, "agent")
            a = self.agent()
            good, bad = b"print('9.9.9')\n", b"import sys; sys.exit('broken')\n"
            sha = lambda x: nla.hashlib.sha256(x).hexdigest()  # noqa: E731
            with mock.patch.object(nla, "__file__", str(me), create=True), mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "GUARD", nla.Guard()):
                for raw, want, result in ((good, sha(bad), "failed"), (good, None, "failed"), (bad, sha(bad), "failed"), (good, sha(good), "ok")):
                    me.write_bytes(b"old")
                    a.download = lambda path, raw=raw: raw
                    self.assertEqual(a.self_update(want)[0], result)
                    self.assertEqual(me.read_bytes(), good if result == "ok" else b"old")
                    self.assertEqual(a.restart, result == "ok")
                nla.GUARD.look()  # an update from NetBox is no alarm
                self.assertEqual((nla.GUARD.report, me.read_bytes(), oct(me.stat().st_mode)[-3:]), (None, good, "700"))
            self.assertFalse(pathlib.Path(d, "agent.new").exists())
        for off in ("ALLOW_UPDATES", "ALLOW_SELF_UPDATE"):
            self.assertEqual(self.agent(**{off: "no"}).execute({"id": 1, "action": "update_agent", "sha256": "x"})[0], "failed")

    def test_http_refused(self):
        with self.assertRaises(SystemExit):
            nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="http://nb.example/api/", KEY="k"))


class Users(unittest.TestCase):
    def test_service_and_domain_accounts(self):
        U = nla.pwd.struct_passwd
        local = [U(("root", "x", 0, 0, "", "/root", "/bin/bash")), U(("monitor", "x", 999, 999, "", "/opt/monitor", "/bin/bash")),
                 U(("www-data", "x", 33, 33, "", "/var/www", "/usr/sbin/nologin")), U(("app", "x", 1014, 5014, "", "/opt/app", "/usr/sbin/nologin")),
                 U(("poller", "x", 998, 998, "", "/opt/monitor", "/usr/sbin/nologin")), U(("nobody", "x", 65534, 65534, "", "/nonexistent", "/usr/sbin/nologin"))]
        eva, adam = U(("eva@corp", "*", 70001, 70001, "", "/home/corp/eva", "/bin/bash")), U(("adam@corp", "*", 70002, 70002, "", "/home/x", "/bin/bash"))
        with mock.patch.object(nla.pwd, "getpwall", return_value=local), mock.patch.object(nla.pwd, "getpwuid", return_value=eva), \
                mock.patch.object(nla.pwd, "getpwnam", side_effect=lambda n: {"adam@corp": adam}[n]), \
                mock.patch.object(nla.grp, "getgrall", return_value=[nla.grp.struct_group(("sudo", "x", 27, ["adam@corp", "deleted"]))]), \
                mock.patch.object(nla.glob, "glob", side_effect=[["/home/corp"], []]), mock.patch.object(nla.os.path, "isdir", return_value=True), \
                mock.patch.object(nla.os, "stat", return_value=mock.Mock(st_uid=70001)), mock.patch.object(nla, "have", return_value=False), \
                mock.patch.object(nla, "ssh_keys", return_value=[]), mock.patch.object(nla, "read", return_value=""), \
                mock.patch.object(nla, "groups_of", return_value=[]), mock.patch.object(nla, "system_accounts", return_value={"www-data", "nobody"}), mock.patch.object(nla, "last_logins", return_value={}):
            found = nla.users()
        rows, made = {u["name"]: u["human"] for u in found}, {u["name"] for u in found if u["system"]}
        self.assertEqual(rows, {"root": True, "monitor": True, "www-data": False, "app": True, "poller": True, "nobody": False, "eva@corp": True, "adam@corp": True})
        self.assertEqual(made, {"www-data", "nobody"})

    def test_what_the_distribution_says(self):
        """The accounts of the distribution with their right number and shell; from shadow only the state and the day, never the hash."""
        P = nla.pwd.struct_passwd
        files = {"/usr/share/base-passwd/passwd.master": "root:*:0:0:root:/root:/bin/bash\nwww-data:*:33:33:www-data:/var/www:/usr/sbin/nologin\nbad\n",
                 "/etc/passwd": "root:x:\nwww-data:x:\n", "/etc/shadow": "root:*:1:0:::::\nwww-data:$6$secret:20000:0:99999:7:::\n"}
        with mock.patch.object(nla, "accounts", return_value=[P(("root", "x", 0, 0, "", "/root", "/bin/bash")), P(("www-data", "x", 1500, 33, "", "/var/www", "/bin/bash"))]), \
                mock.patch.object(nla, "read", side_effect=lambda p, *a: files.get(p, "")), mock.patch.object(nla, "have", return_value=False), mock.patch.object(nla, "login_states", return_value={}), \
                mock.patch.object(nla, "ssh_keys", return_value=[]), mock.patch.object(nla, "groups_of", return_value=[]), mock.patch.object(nla, "last_logins", return_value={}), mock.patch.object(nla.glob, "glob", return_value=[]):
            root, www = nla.users()
        self.assertNotIn("base", root)
        self.assertEqual((www["base"], www["system"], www["uid"], www["password"], www["pw_day"]), ({"uid": 33, "shell": "/usr/sbin/nologin"}, True, 1500, "set", 20000))
        self.assertNotIn("secret", json.dumps([root, www]))

    def test_system_accounts(self):
        files = {"/s.conf": 'u systemd-network - "x"\ng render -\nu! new-one 5\n', "/a.postinst": "adduser --system \\\n  --home /var/lib/snmp Debian-snmp\n",
                 "/b.postinst": 'MYSQL_USER="mysql"\nuseradd -r $MYSQL_USER\n', "/c.postinst": "echo monitor\n"}
        with mock.patch.object(nla, "read", side_effect=lambda p, *a: files.get(p, "")), \
                mock.patch.object(nla.glob, "glob", side_effect=[["/s.conf"], ["/a.postinst", "/b.postinst", "/c.postinst"], []]):
            names = nla.system_accounts()
        self.assertLessEqual({"www-data", "systemd-network", "new-one", "Debian-snmp", "mysql"}, names)
        self.assertFalse({"monitor", "render"} & names)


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


class LoginCode(unittest.TestCase):
    PAM = "# PAM\n@include common-auth\naccount required pam_nologin.so\n@include common-account\n"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.object(nla, "STATE_DIR", self.dir.name),):
            p.start()
            self.addCleanup(p.stop)

    def test_totp(self):  # RFC 6238
        secret = base64.b32encode(b"12345678901234567890").decode()
        self.assertEqual([nla.totp(secret, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)], ["287082", "081804", "005924", "353130"])

    def test_pam(self):
        new = nla.pam_text(self.PAM, "JAVOR", "sk")
        self.assertEqual(nla.pam_text(new, "JAVOR", "sk"), new)  # twice is once
        self.assertEqual(new.replace(new[new.index(nla.PAM_BEGIN):new.index(nla.PAM_END) + len(nla.PAM_END)], ""), self.PAM)
        rows = new[new.index(nla.PAM_BEGIN):new.index(nla.PAM_END)].splitlines()[1:]
        self.assertIn("success=%d " % (len(rows) - 1), rows[0])  # everybody else jumps exactly over the block
        self.assertIn("notingroup nb-ssh", rows[0])
        self.assertIn("pam_deny.so", rows[4])  # a wrong code falls here, a right one jumps over it
        self.assertIn("success=2 ", rows[2])
        self.assertNotIn("grace_period", new)
        self.assertIn(" grace_period=43200 [", nla.pam_text(self.PAM, "JAVOR", "sk", 12))
        with self.assertRaises(ValueError):
            nla.pam_text("auth required pam_unix.so\n", "JAVOR", "sk")

    CAL = {"id": "ab" * 8, "rule": "Po–Pi 08:00 – 14:30, okrem sviatkov", "names": {"2026-12-24": "sviatok: Štedrý deň", "2026-12-26": ""}, "format": "eu", "contact": "0900", "since": 0, "until": 0, "offset": 60}

    def test_calendar_words(self):
        day = 1798095600  # 24.12.2026 08:00 in Bratislava
        cal, w = {**self.CAL, "windows": [[day - 86400, day - 86400 + 23400, 60], [day + 4 * 86400, day + 4 * 86400 + 23400, 60]]}, nla.WORDS["sk"]
        self.assertEqual([nla.time_say(day + 48720, {**cal, "format": f}, w) for f in ("eu", "us")], ["stvrtok 24.12.2026 21:32", "stvrtok 12/24/2026 9:32 PM"])
        self.assertEqual([nla.time_say(day + x, {**cal, "format": "us"}, w, False) for x in (-8 * 3600, 4 * 3600)], ["12:00 AM", "12:00 PM"])
        self.assertEqual([nla.time_why(cal, day + x, w) for x in (3600, 2 * 86400, 86400)], ["sviatok: Štedrý deň", w["t_day"], w["t_hours"]])
        self.assertEqual((nla.time_why({**cal, "until": day}, day + 5, w), nla.time_why({**cal, "since": day}, day - 5, w)), (w["t_until"], w["t_since"]))
        self.assertEqual((bool(nla.time_open(cal, day - 86400)), nla.time_open(cal, day - 86400 + 23400)), (True, None))
        self.assertEqual(nla.time_cut(cal, day), day - 86400 + 23400 + 1800)
        with mock.patch.object(nla.time, "time", return_value=day + 3600):
            text = nla.time_text("eva", cal, w)
        for part in ("eva", "ZATVORENE", "Najblizsie", "pondelok 28.12.2026 08:00 - 14:30", "0900"):
            self.assertIn(part, text)

    def test_calendar(self):
        now = int(time.time())
        nla.login_state(lambda st: st["users"].update(eva={"ready": 1}, new={"ready": 0}))
        done = []
        with mock.patch.object(nla, "login_user", side_effect=lambda p: {"name": p["user"]}), mock.patch.object(nla, "time_hold", side_effect=lambda n, c: done.append((n, c)) or nla.login_state(lambda st: st["users"][n].update(held=2 if c else 0))), \
                mock.patch.object(nla, "ssh_sessions", return_value=[7]), mock.patch.object(nla, "started", return_value=now - 9000), mock.patch.object(nla, "tell_sessions") as said, mock.patch.object(nla, "disconnect", return_value="") as out, \
                mock.patch.object(nla, "write_root_hint"), mock.patch.object(nla, "log"):
            def put(*windows, user="eva", **more):
                return nla.login_time({"user": user, "time": {**self.CAL, "windows": [[now + a, now + b, 60] for a, b in windows], **more}})[0]
            self.assertEqual((put((-60, 60)), done, said.call_count), ("ok", [], 0))
            self.assertEqual(nla.login_states()["eva"]["cal"], "ab" * 8)
            self.assertEqual((put((900, 1000)), done, said.call_count, out.call_count), ("ok", [("eva", True)], 1, 0))  # closed in the middle of the work: 30 minutes
            nla.time_tick()
            self.assertEqual((said.call_count, len(done)), (1, 1))  # nothing twice
            put((-9000, 60))
            self.assertEqual((done[1:], said.call_count), ([("eva", False)], 2))  # longer again, and told so
            put((-9000, -1700))
            self.assertEqual((said.call_count, out.call_count), (3, 0))
            put((-9000, -1801))
            nla.TIME_TOLD.clear()
            nla.login_state(lambda st: None)
            cal = nla.times()["eva"]
            nla.time_save("eva", {**cal, "cut": 0})
            nla.time_tick()
            self.assertEqual(out.call_count, 1)
            with mock.patch.object(nla, "started", return_value=now + 5):  # it came after the end: only the window with the reason
                nla.time_tick()
            self.assertEqual(out.call_count, 1)
            put((900, 1000), user="new")
            self.assertNotIn("new", [n for n, _ in done])  # before the first login it is in the window anyway
            for service, last, want in (("sshd", -60, 1), ("sudo-i", -60, 0), ("sudo-i", -1900, 1)):  # PAM looks at the clock itself
                nla.time_save("eva", {**cal, "cut": 0, "windows": [[now - 9000, now + last, 60]]})
                with mock.patch.dict(os.environ, PAM_USER="eva", PAM_SERVICE=service), mock.patch("builtins.print"):
                    self.assertEqual((nla.login_check("gate"), nla.login_check("good")), (want, want), service)
            for bad in ({"windows": [[5, 4, 0]]}, {"windows": [[1, 5, 0], [4, 9, 0]]}, {"windows": [["1", 5, 0]]}, {"windows": None}, {"names": []}, {"id": "../x"}):
                self.assertEqual(nla.login_time({"user": "eva", "time": {**self.CAL, "windows": [], **bad}})[0], "failed", bad)
            self.assertEqual(nla.login_time({"user": "nobody", "time": None})[0], "failed")
            done.clear()
            self.assertEqual((nla.login_time({"user": "eva", "time": None})[0], done, "eva" in nla.times()), ("ok", [("eva", False)], False))

    def test_blocked_window(self):
        """Blocked = the key opens only the window with the reason, in colours only on a terminal; it opens by itself or by NetBox."""
        now, done = int(time.time()), []
        nla.login_state(lambda st: st["users"].update(eva={"ready": 1, "blocked": now + 700}))
        hold = mock.patch.object(nla, "time_hold", side_effect=lambda n, c: done.append((n, c)) or nla.login_state(lambda st: st["users"][n].update(held=2 if c else 0)))
        with hold, mock.patch.object(nla, "write_root_hint"), mock.patch.object(nla, "ssh_sessions", return_value=[]):
            nla.time_tick()
            nla.time_tick()
            self.assertEqual(done, [("eva", True)])
            with mock.patch.object(nla, "login_user", side_effect=lambda p: {"name": p["user"]}):
                self.assertEqual(nla.login_unblock({"user": "eva"})[0], "ok")
            self.assertEqual(done[1:], [("eva", False)])
        for lang in nla.WORDS:
            with mock.patch.object(nla.sys, "stdout", mock.Mock(isatty=lambda: False)):
                text = nla.blocked_text("eva", now + 700, {**self.CAL, "windows": []}, nla.WORDS[lang])
            self.assertTrue("12 min" in text and "eva" in text and "0900" in text and "\033" not in text)
            self.assertEqual(len({len(x) for x in text.strip().splitlines()}), 1)  # the right side is straight
        with mock.patch.object(nla.sys, "stdout", mock.Mock(isatty=lambda: True)):
            text = nla.blocked_text("eva", now + 700, None, nla.WORDS["sk"])
        self.assertTrue(text.startswith("\n\033[31m\u2554") and "\033[32m" in text)
        self.assertEqual(nla.notice_frame("A\nbb").count("\033[31m"), 0)  # the notice after the login stays green

    def test_block(self):
        def do(what, name="eva"):
            with mock.patch.dict(os.environ, PAM_USER=name), mock.patch("builtins.print") as p:
                return nla.login_check(what), p.call_count
        nla.login_state(lambda st: st["users"].update(eva={"ready": 1}, new={"ready": 0}))
        self.assertEqual((do("gate"), do("gate", "new"), do("gate", "nobody"), do("good")), ((0, 0), (1, 0), (1, 0), (0, 0)))
        for _ in range(4):
            do("bad")
        self.assertEqual((do("gate"), do("good"), do("gate")), ((0, 1), (0, 0), (0, 0)))  # a right one starts from zero
        for _ in range(5):
            do("bad")
        self.assertTrue(nla.login_states()["eva"]["blocked"])
        self.assertEqual((do("good")[0], do("gate")), (1, (1, 1)))  # a right code does not help now, no code is asked
        self.assertEqual(do("gate"), (1, 0))  # ssh tries it again by itself, said once
        with mock.patch.object(nla, "disconnect") as out:
            for service, kicked in (("sshd", 0), ("sudo-i", 1)):  # with a stolen key nobody throws the owner out; at sudo she is inside already
                nla.login_state(lambda st: st["users"]["eva"].update(blocked=0, tries=0))
                with mock.patch.dict(os.environ, PAM_SERVICE=service, PAM_TTY="/dev/pts/x"):
                    for _ in range(5):
                        self.assertEqual(out.call_count, 0)
                        do("bad")
                self.assertEqual((out.call_count, nla.login_states()["eva"]["blocked"]), (kicked, True))
        with mock.patch.object(nla, "login_user", return_value={"name": "eva"}):
            self.assertEqual(nla.login_unblock({"user": "eva"})[0], "ok")
        self.assertFalse(nla.login_states()["eva"]["blocked"])
        nla.login_state(lambda st: st["users"]["eva"].update(row="JAVOR 29.12. 23h05"))  # which row of the phone, before every question
        self.assertEqual((do("gate"), do("good")[0]), ((0, 1), 0))
        self.assertEqual(os.stat(os.path.join(self.dir.name, "login.json")).st_mode & 0o777, 0o600)

    def test_bad_requests(self):
        good = {"cover": "JAVOR", "lang": "sk", "login_hours": 12, "root_hours": 4, "user": "eva"}
        self.assertEqual(nla.login_settings(good), ("JAVOR", "sk", 12, 4))
        for wrong in ({"cover": "x]\nauth"}, {"lang": "de"}, {"login_hours": "12\n"}, {"login_hours": True}, {"root_hours": 25}, {"root_hours": -1}, {"root_hours": None}, {"user": "../x"}, {"user": "root"}):
            self.assertEqual(nla.login_on({**good, **wrong}, True, None)[0], "failed", wrong)
        self.assertEqual(nla.login_set(good, True, None), ("failed", "nobody has a login with a code here, nothing done"))
        self.assertEqual(nla.login_root({"user": "root", "on": True})[0], "failed")
        with mock.patch.object(nla, "login_user", return_value={"name": "eva"}):
            self.assertEqual(nla.login_pin({"user": "eva", "pin": "plain"})[0], "failed")
            self.assertEqual(nla.login_pin({"user": "eva", "pin": "0" * 32 + "$" + "0" * 64})[0], "failed")  # no code is set up there
            for on in (True, "yes", None):  # root only with a code
                self.assertEqual(nla.login_root({"user": "eva", "on": on})[0], "failed")
            nla.login_state(lambda st: st["users"].update(eva={"ready": 0}))
            self.assertEqual(nla.login_pin({"user": "eva", "pin": ""})[0], "ok")
            self.assertEqual(nla.login_states()["eva"]["state"], "open")


class OwnPin(unittest.TestCase):
    """The PIN of a person (0.9.39)."""

    def setUp(self):
        self.dir = self.enterContext(tempfile.TemporaryDirectory())
        self.salt = "ab" * 16
        self.real_cut = nla.own_cut
        for name, value in (("STATE_DIR", self.dir), ("OWN_FILE", self.dir + "/pins"), ("forget_sudo", mock.Mock()), ("own_cut", mock.Mock()), ("in_group", mock.Mock(return_value=True)), ("my_sshd", lambda name: [7, "8"]), ("pin_hash", lambda pin, salt: hashlib.sha256((pin + salt).encode()).hexdigest())):
            self.enterContext(mock.patch.object(nla, name, value))

    def own(self, pin, at=100, sent=True):
        return {"hash": self.salt + "$" + nla.pin_hash(pin, self.salt), "at": at, "sent": sent}

    def test_choice(self):
        why = lambda pin: nla.own_why(pin, self.own("739164"), [self.own("208467")["hash"]])  # noqa: E731
        for pin in ("12345", "1234567", "", "12345a", "739 16", "७३९१६४"):
            self.assertEqual(why(pin), "six", pin)
        for pin in ("111111", "123456", "890123", "654321", "121212", "123123"):
            self.assertEqual(why(pin), "easy", pin)
        for pin in ("739164", "208467"):
            self.assertEqual(why(pin), "used", pin)
        for pin in ("739165", "039164", "731164"):
            self.assertEqual(why(pin), "near", pin)
        self.assertEqual(why("520874"), "")

    def test_pam(self):
        """No deny in sshd but behind the google module: the credentials are set in another process, where nothing of pam_exec jumps."""
        text = nla.pam_text(LoginCode.PAM, "JAVOR", "sk", 12, "sshd")
        self.assertEqual(nla.pam_text(text, "JAVOR", "sk", 12, "sshd"), text)
        self.assertEqual(nla.pam_text(text, "JAVOR", "sk", 12), nla.pam_text(LoginCode.PAM, "JAVOR", "sk", 12))  # and back
        rows = [x for x in text.split(nla.PAM_BEGIN)[1].split(nla.PAM_END)[0].splitlines() if x]
        self.assertEqual([x.split("--login-")[1] if "--login-" in x else re.search(r"pam_(\w+)\.so", x)[1] for x in rows], ["succeed_if", "gate", "known", "coded", "google_authenticator", "bad", "deny", "ask", "own", "good", "permit"])
        self.assertIn("success=%d " % (len(rows) - 1), rows[0])
        self.assertIn("--login-good", rows[2 + 1 + int(re.search(r"success=(\d)", rows[2])[1])])
        for i, to in ((3, "--login-ask"), (4, "--login-ask"), (7, "--login-good")):
            self.assertIn(to, rows[i + 1 + int(re.search(r"success=(\d)", rows[i])[1])])
        self.assertTrue(rows[8].startswith("auth requisite"))
        self.assertNotIn("forward_pass", text)  # the code and the PIN are two questions
        self.assertNotIn("grace_period", text)
        sudo = nla.pam_text(LoginCode.PAM, "JAVOR", "sk", 0, "sudo")
        self.assertNotIn("google", sudo)
        self.assertNotIn("--login-known", sudo)

    def test_check(self):
        nla.login_state(lambda st: st.update(own_pin=True, login_hours=12, users={"eva": {"ready": 1, "own": self.own("739164")}, "adam": {"ready": 1}}))
        st = nla.login_state()
        eva, adam = st["users"]["eva"], st["users"]["adam"]
        with mock.patch.dict(os.environ, {"PAM_RHOST": "192.0.2.7"}):
            for sudo in (True, False):
                self.assertFalse(nla.own_check("eva", eva, st, "739165", sudo))
                self.assertFalse(nla.own_check("eva", eva, st, "", sudo))
            self.assertFalse(nla.login_known("eva", nla.login_state()["users"]["eva"], st))
            self.assertTrue(nla.own_check("eva", eva, st, "739164", True))
            self.assertFalse(nla.login_known("eva", nla.login_state()["users"]["eva"], st))  # sudo is no login
            self.assertTrue(nla.own_check("eva", eva, st, "739164", False))
            now = nla.login_state()["users"]["eva"]
            self.assertTrue(nla.login_known("eva", now, st))
            self.assertFalse(nla.login_known("eva", now, dict(st, login_hours=0)))
            self.assertFalse(nla.login_known("eva", dict(now, own=None), st))
            self.assertFalse(nla.own_check("adam", adam, st, "", True))  # without a PIN never root
            self.assertTrue(nla.own_check("adam", adam, st, "", False))  # the code was right, the window comes
            self.assertFalse(nla.login_known("adam", nla.login_state()["users"]["adam"], st))
        with mock.patch.dict(os.environ, {"PAM_RHOST": "192.0.2.8"}):
            self.assertFalse(nla.login_known("eva", now, st))

    def test_from_netbox(self):
        nla.login_state(lambda st: st.update(own_pin=True, users={"eva": {"ready": 1, "own": self.own("739164", 100, False), "seen": {"192.0.2.7": 5}}}))
        have, new = nla.Agent.own_have()
        self.assertEqual((have, list(new), new["eva"]["at"]), ({"eva": 100}, ["eva"], 100))
        take = lambda pins, have=have, **kw: nla.Agent.own_take(have, {"pins": pins, "since": 1000, "every": 60, **kw})  # noqa: E731
        for bad in ({"hash": "x", "at": 200}, {"hash": self.own("1")["hash"], "at": "200"}, {"hash": self.own("1")["hash"] + "\n", "at": 200}, {"at": 200}, "x", None):
            take({"eva": bad, "nobody": {"hash": "", "at": 5}})
        self.assertEqual(nla.login_state()["users"]["eva"]["own"]["at"], 100)
        self.assertNotIn("nobody", nla.login_state()["users"])
        self.assertTrue(nla.own_old({"at": 999}))
        self.assertFalse(nla.own_old({"at": 1000}))
        os.utime(nla.OWN_FILE, (1, 1))  # NetBox does not answer: nobody is asked for a change
        self.assertFalse(nla.own_old({"at": 999}))
        other = self.own("208467")["hash"]
        take({"eva": {"hash": other, "at": 200}}, have={"eva": 50})  # chosen here while it was asked
        self.assertEqual(nla.login_state()["users"]["eva"]["own"]["at"], 100)
        take({"eva": {"hash": other, "at": 200}})
        u = nla.login_state()["users"]["eva"]
        self.assertEqual((u["own"], len(u["recent"]), nla.Agent.own_have()), ({"hash": other, "at": 200, "sent": True}, 1, ({"eva": 200}, {})))
        nla.forget_sudo.assert_not_called()
        take({"eva": {"hash": "", "at": 300}}, have={"eva": 200})
        u = nla.login_state()["users"]["eva"]
        self.assertEqual((u["own"], "seen" in u, nla.Agent.own_have()[0]), (None, False, {"eva": 300}))
        nla.forget_sudo.assert_called_once_with("eva")
        nla.own_cut.assert_called_once_with("eva")  # open connections end (owner, 0.9.49)
        take({"eva": {"hash": "", "at": 400}}, have={"eva": 300})  # once more: the window may be open
        self.assertEqual(nla.own_cut.call_count, 2)
        nla.login_state(lambda st: st["users"]["eva"].pop("own_at"))
        take({"eva": {"hash": "", "at": 400}}, have={"eva": 0})  # a server that has never known the PIN
        self.assertEqual(nla.own_cut.call_count, 2)

    def test_many(self):
        """How many last PINs must not come again comes from NetBox; the cancelled one counts too (owner, 0.9.50)."""
        pins = ["739164", "208467", "915372", "460825", "381097", "527306", "694213", "150948"]
        old = [self.own(x)["hash"] for x in pins]
        near = "739165"
        for own, recent in (({"hash": old[0]}, old[1:]), (None, old)):  # None = after Reset PIN
            for many in (3, 6, 8):
                self.assertEqual([nla.own_why(x, own, recent, many) for x in pins], ["used"] * many + [""] * (8 - many), many)
            self.assertEqual(nla.own_why(near, own, recent, 3), "near")
        self.assertEqual([nla.own_many({"many": x}) for x in (3, 12, 2, 13, "9", True, None)], [3, 12, 6, 6, 6, 6, 6])
        nla.login_state(lambda st: st.update(own_pin=True, users={"eva": {"ready": 1}}))
        take = lambda many: nla.Agent.own_take({"eva": 0}, {"pins": {}, "many": many, "since": 1000, "every": 60})  # noqa: E731
        for many, now in (({"eva": 9, "nobody": 9}, 9), ({"eva": 2}, 9), ({"eva": "4"}, 9), (["eva"], 9), (None, 9), ({"eva": 4}, 4)):
            take(many)
            self.assertEqual(nla.login_state()["users"], {"eva": {"ready": 1, "many": now}})

    def test_cut(self):
        nla.login_state(lambda st: st.update(own_pin=True, users={"eva": {"ready": 1}}))
        with mock.patch.object(nla, "tell_sessions") as said, mock.patch.object(nla, "disconnect", return_value="") as out, mock.patch.object(nla, "log"), mock.patch.object(nla.time, "sleep"):
            for service, but in (("sshd", 7), ("sudo", None), ("", None)):  # at the login only the others, in sudo also this one
                with mock.patch.dict(os.environ, {"PAM_SERVICE": service}):
                    self.real_cut("eva")
                    out.assert_called_with("eva", but)
            self.assertIn("ZRUSIL VAS PIN", said.call_args[0][1])
            said.side_effect = KeyError
            self.real_cut("eva")
            self.assertEqual(out.call_count, 3)

    def test_new_key(self):
        """A new key ends the memory of the addresses, the PIN and the code stay; the same key again changes nothing."""
        own = self.own("739164")
        nla.login_state(lambda st: st.update(own_pin=True, users={"eva": {"ready": 1, "own": own, "seen": {"192.0.2.1": 5}}}))
        for name, value in (("login_settings", lambda p: ("LIPA", "sk", 12, 4)), ("clean_key", lambda k: k), ("login_user", lambda p: {"name": "eva"}), ("login_apply", lambda *a: nla.login_state()), ("login_good", lambda n: ""), ("pwd", mock.Mock())):
            self.enterContext(mock.patch.object(nla, name, value))
        for text, seen in (("the key is already there", True), ("the key was added", False)):
            with mock.patch.object(nla, "as_user", return_value=(True, text)):
                self.assertEqual(nla.login_on({"key": "x"}, True, None)[0], "ok")
            user = nla.login_state()["users"]["eva"]
            self.assertEqual(("seen" in user, user["own"], user["ready"], nla.forget_sudo.call_count), (seen, own, 1, int(not seen)))

    def test_no_window(self):
        """WinSCP: the login with an old PIN is reported when no window came."""
        nla.login_state(lambda st: st.update(own_pin=True, users={"eva": {"ready": 1, "late": int(time.time())}, "adam": {"ready": 1, "late": 5}}))
        late = nla.Agent.own_late()
        self.assertEqual(late, {"adam": 5})
        nla.login_state(lambda st: st["users"]["adam"].update(late=9))  # again meanwhile
        nla.Agent.own_told(late)
        self.assertEqual(nla.Agent.own_late(), {"adam": 9})
        nla.Agent.own_told({"adam": 9})
        self.assertEqual(nla.Agent.own_late(), {})

    def test_door(self):
        """No PIN of today = only a terminal, where the window comes first (owner, 0.9.45: WinSCP got in with the code alone after "Reset PIN")."""
        now, groups = int(time.time()), {nla.NEWPIN_GROUP: {"adam", "gone"}}
        nla.write_private(nla.OWN_FILE, json.dumps({"since": now - 100, "every": 60}))

        def in_group(name, group, on):
            (groups[group].add if on else groups[group].discard)(name)
            return True
        users = {"none": {"ready": 1, "own": None}, "old": {"ready": 1, "own": self.own("739164", now - 200)}, "adam": {"ready": 1, "own": self.own("739164", now)}, "new": {"ready": 0}}
        nla.login_state(lambda st: st.update(own_pin=True, users=users))
        with mock.patch.object(nla, "in_group", side_effect=in_group), mock.patch.object(nla, "members", side_effect=lambda g: set(groups.get(g, ()))), mock.patch.object(nla, "own_sync") as sync, \
                mock.patch("builtins.print") as said, mock.patch.object(nla, "own_window", return_value=0) as window, mock.patch.object(nla.sys, "stdin") as i, mock.patch.object(nla.sys, "stdout") as o:
            nla.own_gate()
            self.assertEqual(groups[nla.NEWPIN_GROUP], {"none", "old", "gone"})
            for tty in (False, True):
                i.isatty.return_value = o.isatty.return_value = tty
                for name, res in (("none", 1), ("old", 1), ("adam", 0), ("nobody", 1)):
                    said.reset_mock()
                    with mock.patch.dict(os.environ, {"SUDO_USER": name}):
                        self.assertEqual(nla.own_door(), res, (name, tty))  # a window that ended without a new PIN opens nothing
                    if not tty and name in ("none", "old"):
                        self.assertIn("WinSCP", said.call_args[0][0])
                        self.assertIn(name, nla.Agent.own_late())  # NetBox writes a mail
            self.assertEqual((window.call_count, sync.call_count), (3, 2))
            window.return_value = 3
            with mock.patch.dict(os.environ, {"SUDO_USER": "old"}):
                self.assertEqual(nla.own_door(), 1)
                window.side_effect = lambda: nla.login_state(lambda st: st["users"]["old"].update(own=self.own("520874", now))) and 0
                self.assertEqual(nla.own_door(), 0)
            self.assertEqual(groups[nla.NEWPIN_GROUP], {"none", "gone"})
            nla.login_state(lambda st: st.update(own_pin=False))  # the server is not a test server any more
            nla.own_gate()
            self.assertEqual(groups[nla.NEWPIN_GROUP], {"gone"})
        text = nla.login_sshd_text(True)
        self.assertEqual(re.findall("Match Group (.*)", text), [nla.SETUP_GROUP, nla.NEWPIN_GROUP, nla.MENU_GROUP, nla.LOGIN_GROUP])  # sshd takes the first value
        self.assertEqual(text.count("DisableForwarding yes"), 3)
        self.assertNotIn(nla.NEWPIN_GROUP, nla.login_sshd_text())

    def test_mail_also_after_a_wrong_code(self):
        """The door comes only behind the right code. Who ends before it with WinSCP must get the mail too (owner, 0.9.46)."""
        now = int(time.time())
        nla.write_private(nla.OWN_FILE, json.dumps({"since": now - 100, "every": 60}))
        nla.login_state(lambda st: st.update(own_pin=True, login_hours=12, users={"none": {"ready": 1, "own": None, "own_at": 5, "last": now}, "adam": {"ready": 1, "own": self.own("739164", now)}}))
        with mock.patch.object(nla, "own_sync", return_value={}), mock.patch.object(nla, "my_sshd", return_value=[]), mock.patch("builtins.print") as said:
            for name in ("none", "adam"):
                with mock.patch.dict(os.environ, {"PAM_USER": name, "PAM_SERVICE": "sshd", "PAM_RHOST": "192.0.2.7"}):
                    self.assertEqual(nla.login_check("gate"), 0)
        self.assertNotIn("PIN alebo", " ".join(x[0][0] for x in said.call_args_list[:3]))  # there is no PIN, so only the code was wrong
        users = nla.login_state()["users"]
        self.assertNotIn("late", users["adam"])
        self.assertEqual(nla.Agent.own_late(), {})  # the person may be just typing the code in PuTTY
        with mock.patch.object(nla.time, "time", return_value=now + 135):
            self.assertEqual(list(nla.Agent.own_late()), ["none"])

    def test_new_pin_ends_the_memory(self):
        now = int(time.time())
        st = {"own_pin": True, "login_hours": 12}
        with mock.patch.dict(os.environ, {"PAM_RHOST": "192.0.2.7"}):
            for at, known in ((now - 50, True), (now - 10, False)):
                self.assertEqual(nla.login_known("eva", {"own": self.own("1", at), "seen": {"192.0.2.7": now - 20}}, st), known)

    def test_frame_after_the_login(self):
        """What happened since the last login: five lines, this very connection stays for the next one (owner, 0.9.77)."""
        now = int(time.time())
        nla.login_state(lambda st: st.update(users={"eva": {"ready": 1, "own": self.own("1", now), "proved": [9, "1", now], "log": [[now - 90, "key", "192.0.2.7", [1, "1"]]] * 3}}))
        with mock.patch.object(nla, "my_sshd", return_value=[9, "1"]), mock.patch("builtins.print") as said:
            with mock.patch.dict(os.environ, {"PAM_USER": "eva", "PAM_SERVICE": "sshd", "PAM_RHOST": "192.0.2.8"}):
                self.assertEqual(nla.login_check("good"), 0)
            nla.login_said("eva", nla.WORDS["sk"])
            nla.login_said("eva", nla.WORDS["sk"])
        self.assertEqual(said.call_count, 1)
        self.assertIn("192.0.2.7, iba kluc  3x", said.call_args[0][0])
        self.assertNotIn("192.0.2.8", said.call_args[0][0])
        self.assertEqual([x[1:] for x in nla.login_state()["users"]["eva"]["log"]], [["code", "192.0.2.8", [9, "1"]]])
        with mock.patch.object(nla, "my_sshd", return_value=[]), mock.patch.object(nla, "kick_out"), mock.patch.dict(os.environ, {"PAM_USER": "eva", "PAM_SERVICE": "sudo-i"}):
            nla.login_check("miss")
            nla.login_check("good")  # sudo with the right PIN is no news
        self.assertEqual([x[1] for x in nla.login_state()["users"]["eva"]["log"]], ["code", "sudo"])
        for lang in nla.WORDS:
            self.assertLessEqual(max(len(nla.WORDS[lang]["s_" + k]) for k in ("code", "key", "pin", "phone", "sudo")), 50)

    def test_own_window_is_no_sudo(self):
        line = "eva : TTY=pts/0 ; PWD=/home/eva ; USER=root ; COMMAND=%s --login-newpin"
        self.assertIsNone(nla.sudo_event(line % os.path.realpath(nla.__file__)))
        self.assertIsNone(nla.sudo_event((line % os.path.realpath(nla.__file__)).replace("newpin", "door")))
        self.assertEqual(nla.sudo_event(line % "/home/eva/netbox-linux-agent")["kind"], "sudo")


class DeleteUser(unittest.TestCase):
    """What may never be deleted with userdel -r."""

    def check(self, home="/home/eva", uid=1001, more=(), mounts="", link=False, owner=1001):
        import types
        one = lambda n, u, h: types.SimpleNamespace(pw_name=n, pw_uid=u, pw_dir=h, pw_gid=u)  # noqa: E731
        eva = one("eva", uid, home)
        st = types.SimpleNamespace(st_mode=0o120777 if link else 0o040700, st_uid=owner)
        with mock.patch.object(nla.pwd, "getpwnam", return_value=eva), mock.patch.object(nla.pwd, "getpwall", return_value=[one("root", 0, "/root"), eva] + [one(*x) for x in more]), \
                mock.patch.object(nla.os.path, "lexists", return_value=True), mock.patch.object(nla.os, "lstat", return_value=st), \
                mock.patch.object(nla.os.path, "realpath", side_effect=lambda x: "/root" if link else x), mock.patch.object(nla, "read", return_value=mounts):
            return nla.delete_check("eva")

    def test_home(self):
        self.assertEqual(self.check().pw_uid, 1001)
        self.assertTrue(self.check(mounts="1 2 0:1 / /home rw - ext4 a b\n", more=[("evan", 1002, "/home/evan")]))
        for bad in ({"home": "/"}, {"home": "/root"}, {"home": "/home"}, {"home": "/home/eva/"}, {"home": "/home/eva/../adam"}, {"home": "/srv/eva"}, {"uid": 0}, {"uid": 999},
                    {"link": True}, {"owner": 0}, {"more": [("twin", 1001, "/home/twin")]}, {"more": [("app", 1002, "/home/eva/app")]},
                    {"mounts": "1 2 0:1 / /home/eva/data rw - nfs a b\n"}, {"mounts": "1 2 0:1 / /home/eva rw - ext4 a b\n"}):
            with self.assertRaises(ValueError, msg=bad):
                self.check(**bad)

    def test_leftover(self):
        """Only the empty account of a program that is not here any more (owner, 0.9.76); no file is deleted."""
        import types
        row = {"name": "ntp", "uid": 105, "local": True, "login": False, "keys": [], "system": False, "sudo": [], "level": "user", "password": "locked"}
        busy, gone = {}, {"ntpsec": "mv_conffile /etc/default/ntp /etc/default/ntpsec"}
        for name, value in (("manager", lambda: "apt"), ("installed", lambda: {"bash": set()}), ("dropped_packages", lambda: gone), ("programs", lambda names: busy), ("run", lambda *a, **k: (0, "foo\nbash\n"))):
            self.enterContext(mock.patch.object(nla, name, value))

        def marked(**more):
            rows = [{**row, **more}]
            nla.mark_leftovers(rows)
            return rows[0].get("leftover", False)
        self.assertTrue(marked() and marked(name="ntpsec") and marked(name="foo"))
        for bad in ({"name": "myapp"}, {"name": "bash"}, {"uid": 0}, {"uid": 1000}, {"local": False}, {"login": True}, {"keys": [{}]}, {"system": True}, {"sudo": ["ALL"]}, {"level": "admin"}, {"password": "set"}, {"password": "none"}):
            self.assertFalse(marked(**bad), bad)
        busy["ntp"] = [{"kind": "process", "name": "x", "state": "", "since": 0}]
        self.assertFalse(marked())

        one = lambda n, u, g: types.SimpleNamespace(pw_name=n, pw_uid=u, pw_gid=g, pw_dir="/")  # noqa: E731
        people, groups, calls = [one("root", 0, 0), one("ntp", 105, 105)], [types.SimpleNamespace(gr_name="ntp", gr_gid=105, gr_mem=[])], []
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "stats")
            open(path, "w").close()
            links, named, prog, alive = [("tool", path), ("ref", "/etc/x:1")], [], [], [""]

            def run(cmd, *a, **k):
                calls.append(cmd)
                if cmd[0] == "userdel":
                    del people[1:]
                return 0, alive[0] if cmd[0] == "ps" else ""
            for where, name, value in ((nla, "run", run), (nla, "users", lambda: [{**row, "leftover": True}, {**row, "name": "www"}]), (nla.pwd, "getpwall", lambda: list(people)), (nla.pwd, "getpwnam", lambda n: people[1]),
                                       (nla.grp, "getgrall", lambda: groups), (nla, "program_links", lambda e: prog), (nla, "named_in", lambda n: named), (nla, "disk_links", lambda e, private: links)):
                self.enterContext(mock.patch.object(where, name, value))
            chown = self.enterContext(mock.patch.object(nla.os, "chown"))
            self.assertEqual([nla.delete_leftover({"user": x})[0] for x in ("www", "root", None)], ["failed"] * 3)
            for where, bad in ((named, "/etc/sudoers:3"), (prog, ("stop", "x.service")), (links, ("acl", "/srv/x")), (links, ("unknown", "too long")), (people, one("twin", 105, 9))):
                where.append(bad)
                self.assertEqual(nla.delete_leftover({"user": "ntp"})[0], "failed", bad)
                where.pop()
            alive[0] = "ntpd\n"
            self.assertIn("still runs: ntpd", nla.delete_leftover({"user": "ntp"})[1])
            alive[0] = ""
            self.assertFalse([x for x in calls if x[0] == "userdel"])
            chown.assert_not_called()
            status, text = nla.delete_leftover({"user": "ntp"})
            self.assertEqual((status, [x for x in calls if x[0] != "ps"]), ("ok", [["userdel", "ntp"], ["groupdel", "ntp"]]))
            chown.assert_not_called()
            self.assertTrue(os.path.isfile(path))
            self.assertIn(path, text)

    def test_refused_before_anything(self):
        eva = {"name": "eva", "uid": 1001, "human": True, "local": True, "disabled": False, "level": "user", "keys": [], "groups": []}
        good = {"user": "eva", "dir": "/var/backups/x", "key": "ab" * 32}
        with mock.patch.object(nla, "run") as run, mock.patch.object(nla, "lock_user") as lock, mock.patch.object(nla, "delete_check"), mock.patch.object(nla, "have", return_value=True), \
                mock.patch.object(nla, "program_links", return_value=[("stop", "app.service")]):
            for u in ({}, {"uid": 0}, {"human": False}, {"local": False}, {"level": "admin"}):
                with mock.patch.object(nla, "users", return_value=[{**eva, **u}]):
                    self.assertEqual(nla.delete_user(good, True, print)[::2], ("failed", None))
            for bad in ({"key": ""}, {"key": "x" * 64}, {"user": "root"}):
                with mock.patch.object(nla, "users", return_value=[eva]):
                    self.assertEqual(nla.delete_user({**good, **bad}, True, print)[0], "failed")
            run.assert_not_called()
            lock.assert_not_called()

    def test_no_backup_no_delete(self):
        """When the backup fails, userdel does not run and the account is unlocked again."""
        import types
        eva = {"name": "eva", "uid": 1001, "human": True, "local": True, "disabled": False, "level": "user", "keys": [], "groups": []}
        entry = types.SimpleNamespace(pw_name="eva", pw_uid=1001, pw_gid=1001, pw_dir="/home/eva")
        with mock.patch.object(nla, "users", return_value=[eva]), mock.patch.object(nla, "delete_check", return_value=entry), mock.patch.object(nla, "have", side_effect=lambda x: x == "openssl"), \
                mock.patch.object(nla, "account_links", return_value=[]), mock.patch.object(nla, "program_links", return_value=[]), mock.patch.object(nla, "backup_dir"), mock.patch.object(nla, "lock_user", return_value=("ok", "")), \
                mock.patch.object(nla, "unlock_user") as unlock, mock.patch.object(nla, "run", return_value=(0, "")) as run, mock.patch.object(nla, "backup_make", side_effect=ValueError("disk full")):
            status, text, saved = nla.delete_user({"user": "eva", "dir": "/var/backups/x", "key": "ab" * 32}, True, print)
        self.assertEqual((status, saved), ("failed", None))
        self.assertIn("disk full", text)
        unlock.assert_called_once_with("eva")
        self.assertFalse([c for c in run.call_args_list if c[0][0][0] == "userdel"])

    def test_without_backup_only_when_new(self):
        import types
        with tempfile.TemporaryDirectory() as home:
            entry, new = types.SimpleNamespace(pw_name="nla-nobody", pw_dir=home), {"code": {"state": "setup"}}
            os.mkdir(home + "/.ssh")
            for name in ("/.ssh/authorized_keys", "/empty"):
                with open(home + name, "w") as f:
                    f.write("key" if "ssh" in name else "")
            self.assertEqual(nla.only_new(new, entry, [("group", "sudo")]), "")
            self.assertTrue(nla.only_new(new, entry, [("file", "/srv/a")]))
            self.assertTrue(nla.only_new({"code": {"state": "ready"}}, entry, []))
            self.assertTrue(nla.only_new({}, entry, []))
            with open(home + "/.ssh/notes", "w") as f:
                f.write("x")
            self.assertEqual(nla.only_new(new, entry, []), home + "/.ssh/notes")
            os.unlink(home + "/.ssh/notes")
            os.symlink("/etc/passwd", home + "/link")
            self.assertTrue(nla.only_new(new, entry, []))

    def test_last_administrator(self):
        """May go only when root gets in with a key right now."""
        eva = {"name": "eva", "uid": 1001, "human": True, "local": True, "disabled": False, "level": "admin", "login": True, "password": "set", "keys": [], "groups": [], "code": {"state": "ready"}}
        root = {"name": "root", "uid": 0, "human": True, "local": True, "disabled": False, "level": "root", "login": True, "password": "set", "keys": [{"paused": False}], "groups": []}
        for change, conf, ok in (({}, {"permitrootlogin": "prohibit-password"}, True), ({}, {"permitrootlogin": "yes"}, True), ({}, {"permitrootlogin": "no"}, False), ({}, {}, False),
                                 ({}, {"permitrootlogin": "forced-commands-only"}, False), ({}, {"permitrootlogin": "yes", "pubkeyauthentication": "no"}, False),
                                 ({"keys": []}, {"permitrootlogin": "yes"}, False), ({"keys": [{"paused": True}]}, {"permitrootlogin": "yes"}, False), ({"disabled": True}, {"permitrootlogin": "yes"}, False)):
            with mock.patch.object(nla, "users", return_value=[{**root, **change}, eva]), mock.patch.object(nla, "sshd_config", return_value=conf), mock.patch.object(nla, "delete_check", return_value="entry"):
                if ok:
                    self.assertEqual(nla.deletable({"user": "eva"})[2], "entry")
                else:
                    with self.assertRaises(ValueError, msg=(change, conf)):
                        nla.deletable({"user": "eva"})

    def test_comment_is_no_link(self):
        for x, live in (("#xsh; tty* ;%admin;Al0000-2400;plugdev", False), ("  # admin", False), ("admin ALL=(ALL) ALL", True), ("#includedir /home/admin/x", True), ("a # admin", True)):
            self.assertEqual(nla.live_line(x), live, x)

    def test_backup_paths(self):
        for bad in ("", None, "x", "/", "/tmp/a", "/home/eva", "/etc/x", "/var/../root", "/var/x y", "/var/x/", "/var/x\n"):
            with self.assertRaises(ValueError, msg=bad):
                nla.backup_dir(bad)
        for bad in (None, "/etc/passwd", "/var/backups/eva.tar.gz.enc", "/var/backups/eva-20260101-000000.tar.gz.enc\n", "/tmp/eva-20260101-000000.tar.gz.enc"):
            with self.assertRaises(ValueError, msg=bad):
                nla.backup_file({"path": bad, "key": "ab" * 32, "mac": ""}, False)


class SysFix(unittest.TestCase):
    """Repair of an account of the system: only what NetBox showed and what is still so."""
    U = {"name": "www-data", "uid": 33, "system": True, "local": True, "login": True, "human": True, "disabled": False, "shell": "/bin/bash", "password": "set", "level": "admin", "groups": ["sudo"],
         "keys": [{"fp": "SHA256:a", "paused": False}, {"fp": "SHA256:b", "paused": False}], "base": {"uid": 33, "shell": "/bin/false"}}
    ALL = ["key:SHA256:a", "password:set", "shell:/bin/bash", "level:admin"]

    def fix(self, codes, last=False, after=None, **kw):
        self.cmds, self.keys, u = [], [], {**self.U, **kw}
        with mock.patch.object(nla, "users", side_effect=[[u], [{**u, "level": "user", **(after or {})}]]), mock.patch.object(nla.pwd, "getpwnam", return_value=mock.Mock(pw_dir="/var/www")), mock.patch.object(nla, "last_admin", return_value=last), \
                mock.patch.object(nla, "run", side_effect=lambda c, *a: self.cmds.append(c) or (0, "")), mock.patch.object(nla, "members", side_effect=lambda g: {"www-data"} if g in ("sudo", "docker") else set()), \
                mock.patch.object(nla, "keys_as", return_value=None), mock.patch.object(nla, "as_user", side_effect=lambda e, func: (True, func())), mock.patch.object(nla, "edit_keys", side_effect=lambda h, fp, do: self.keys.append((fp, do)) or "paused"), \
                mock.patch.object(nla, "have", return_value=False), mock.patch.object(nla, "disconnect", return_value="closed"), mock.patch.object(nla.os.path, "exists", return_value=True):
            return nla.sys_fix({"user": "www-data", "codes": codes})

    def test_everything(self):
        self.assertEqual(self.fix(self.ALL)[0], "ok")
        self.assertEqual(self.keys, [("SHA256:a", "pause")])  # the other key was not on the page
        self.assertEqual(self.cmds, [["usermod", "-p", "*", "www-data"], ["usermod", "-s", "/bin/false", "www-data"], ["gpasswd", "-d", "www-data", "docker"], ["gpasswd", "-d", "www-data", "sudo"]])

    def test_only_what_was_shown_and_is_there(self):
        for codes in ([], None, "password:set", ["password:none", "shell:/bin/sh", "level:root_group", "key:SHA256:zzz", "uid:33"]):
            self.assertEqual((self.fix(codes)[1], self.cmds, self.keys), ("www-data: it is right already, nothing done", [], []))
        self.assertEqual(self.fix(["password:none"], password="none")[0], "ok")

    def test_never_somebody_else(self):
        for kw in ({"system": False}, {"uid": 0}, {"local": False}, {"code": {"state": "ready"}}, {"name": "eva"}):
            self.assertEqual((self.fix(self.ALL, **kw)[0], self.cmds, self.keys), ("failed", [], []), kw)

    def test_what_stays(self):
        status, text = self.fix(["level:admin"], last=True)
        self.assertEqual((status, self.cmds), ("failed", []))
        self.assertIn("last administrator", text)
        self.assertEqual(self.fix(["level:admin"], after={"level": "admin"})[0], "failed")  # from sudoers
        self.fix(["shell:/bin/bash"], base={})
        self.assertEqual(self.cmds, [])  # nobody knows what shell it should have

    def test_whose_directory(self):
        with tempfile.TemporaryDirectory() as home:
            home, me = os.path.realpath(home), os.getuid()
            entry = mock.Mock(pw_dir=home, pw_uid=me)
            with self.assertRaises(ValueError):
                nla.keys_as(entry)  # no .ssh
            os.mkdir(home + "/real")
            os.symlink(home + "/real", home + "/.ssh")
            with self.assertRaises(ValueError):
                nla.keys_as(entry)
            os.unlink(home + "/.ssh")
            os.mkdir(home + "/.ssh")
            self.assertIs(nla.keys_as(entry), entry)
            with self.assertRaises(ValueError):  # /tmp is writable for everybody: root does not write there
                nla.keys_as(mock.Mock(pw_dir=home, pw_uid=me + 1))


class Safety(unittest.TestCase):
    """Owner's rule: the agent deletes no directories and no system files, NetBox cannot make it run a shell."""

    def test_no_dangerous_delete(self):
        agent = (ROOT / "agent_dist" / "netbox-linux-agent").read_text()
        for bad in ("rmtree", "removedirs", "rmdir", "os.remove", "os.system", "shell=True", '"rm"', "rm -", "autoremove", "purge"):
            self.assertNotIn(bad, agent)
        self.assertEqual(re.findall(r"os\.unlink\((.*?)\)", agent), ["path", "secret", "path", "new"])  # only its own: a backup not finished, the secret of a deleted account, a backup deleted in NetBox, an unused .new file
        self.assertEqual(re.findall(r"userdel.*", agent.split("def delete_user", 1)[1].split("\ndef ", 1)[0].split('"""', 2)[2])[0], 'userdel", "-r", name], 1800)[0]')
        self.assertEqual(re.findall(r'"userdel".*', agent), ['"userdel", "-r", name], 1800)[0]', '"userdel", name])[0]  # without -r: no file goes away'])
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


def rec(tag, text, uid="0", exe="", t=1000, **kw):
    return dict({"SYSLOG_IDENTIFIER": tag, "MESSAGE": text, "_UID": uid, "_EXE": exe, "_PID": "50", "__REALTIME_TIMESTAMP": str(t * 1000000)}, **kw)


class Events(unittest.TestCase):
    """The texts are from Debian 12, 13 and Ubuntu 24.04."""
    SUDO = "   jozko : TTY=pts/0 ; PWD=/home/jozko ; USER=%s ; COMMAND=%s"

    def one(self, *a, **kw):
        res = nla.parse_events([rec(*a, **kw)])
        return res[0] if res else None

    def test_logins(self):
        e = nla.parse_events([
            rec("sshd-session", "Accepted publickey for jozko from 192.0.2.1 port 5 ssh2: ED25519 SHA256:abc/+x"),
            rec("sshd-session", "pam_unix(sshd:session): session closed for user jozko", t=1001),
            rec("sshd", "Connection closed by invalid user admin 192.0.2.7 port 4 [preauth]", t=1002),
            rec("sshd", "Connection closed by authenticating user root 192.0.2.7 port 4 [preauth]", t=1003)])
        self.assertEqual([(x["kind"], x["user"], x["ip"]) for x in e], [("login", "jozko", "192.0.2.1"), ("logout", "jozko", "192.0.2.1"), ("login_failed", "admin", "192.0.2.7"), ("login_failed", "root", "192.0.2.7")])
        self.assertEqual((e[0]["fp"], [(x["n"], x.get("nobody")) for x in e[2:]]), ("SHA256:abc/+x", [(1, True), (1, None)]))

    def test_forged_records(self):
        """logger -t sudo: everybody can write such a text, journald adds who really wrote it."""
        self.assertIsNone(self.one("sudo", self.SUDO % ("root", "/bin/x"), uid="1000"))
        self.assertIsNone(self.one("sudo", self.SUDO % ("root", "/bin/x"), uid="1000", exe="/home/jozko/sudo"))
        self.assertIsNone(self.one("sshd", "Accepted publickey for root from 6.6.6.6 port 1 ssh2: ED25519 SHA256:F", uid="1000", exe="/usr/sbin/sshd"))
        self.assertIsNone(nla.parse_events([rec("systemd", "x", uid="1000", UNIT="p.service", MESSAGE_ID=nla.STARTED)], {"p.service": "firmax"}) or None)

    def test_sudo(self):
        exe = {"uid": "1000", "exe": "/usr/bin/sudo"}
        for cmd, kind, text in (("/bin/bash", "switch", ""), ("/bin/bash --login", "switch", ""), ("/usr/bin/su - firmax", "switch", ""),
                                ("/bin/bash --login -c 'systemctl restart x'", "sudo", "systemctl restart x"), ("/usr/bin/systemctl restart x", "sudo", "systemctl restart x")):
            e = self.one("sudo", self.SUDO % ("firmax", cmd), **exe)
            self.assertEqual((e["kind"], e["text"], e["target"], e["user"]), (kind, text, "firmax", "jozko"), cmd)
        e = self.one("sudo", "fero : user NOT in sudoers ; PWD=/ ; USER=root ; COMMAND=/usr/bin/id", **exe)
        self.assertEqual((e["kind"], e["user"]), ("sudo_failed", "fero"))
        self.assertEqual(self.one("su", "FAILED SU (to firmax) jozko on none", uid="1000", exe="/usr/bin/su")["kind"], "switch_failed")

    def test_no_secrets(self):
        for cmd in ("/usr/bin/mysql -uroot -pHESLO", "/bin/sh -c 'echo HESLO'", "/usr/bin/curl -u a:HESLO x", "/usr/sbin/useradd -p HESLO x", "/usr/sbin/usermod --password HESLO x",
                    "/usr/bin/apt install https://u:HESLO@x/a", "/usr/bin/systemctl set-environment DB_PASSWORD=HESLO", "/usr/bin/env HESLO", "/bin/bash --login -c 'TOKEN=HESLO x'", "/bin/bash --login -c 'mysql -pHESLO'"):
            self.assertNotIn("HESLO", json.dumps(self.one("sudo", self.SUDO % ("root", cmd))), cmd)
        self.assertEqual(nla.cron_line("*/5 * * * * firmax /opt/p/run.sh --password HESLO", "firmax"), ("*/5 * * * *", "/opt/p/run.sh …"))
        self.assertIsNone(nla.cron_line("*/5 * * * * root /x", "firmax"))
        self.assertEqual(nla.cron_line("@daily TOKEN=HESLO /x", False)[1].count("HESLO"), 0)

    def test_restart_has_a_name(self):
        unit = {"_PID": "1", "UNIT": "p.service"}
        rows = [rec("sudo", self.SUDO % ("root", "/usr/bin/systemctl restart p"), uid="1000", exe="/usr/bin/sudo"),
                rec("systemd", "", MESSAGE_ID=nla.STOPPED, JOB_TYPE="restart", **unit), rec("systemd", "", MESSAGE_ID=nla.STARTED, t=1001, **unit),
                rec("systemd", "", MESSAGE_ID=nla.STOPPED, JOB_TYPE="stop", t=5000, **unit), rec("systemd", "", MESSAGE_ID=nla.STARTED, _PID="1", UNIT="other.service")]
        e = nla.parse_events(rows, {"p.service": "firmax"})
        self.assertEqual([(x["kind"], x["user"], x["target"]) for x in e[1:]], [("service_restart", "jozko", "firmax"), ("service_stop", "", "firmax")])

    def test_files(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.php", "logs/x", "b.log", "sub/c"):
                pathlib.Path(d, name).parent.mkdir(exist_ok=True)
                pathlib.Path(d, name).write_text("1")
            os.symlink("/etc", d + "/link")
            old = nla.scan_dir(d)
            self.assertEqual(sorted(old), ["a.php", "sub/c"])
            pathlib.Path(d, "a.php").write_text("22")
            pathlib.Path(d, "n").write_text("1")
            os.rename(d + "/sub/c", d + "/z.log")
            e = nla.file_events(old, nla.scan_dir(d), d, "firmax")
            self.assertEqual([(x["kind"], x["text"]) for x in e], [("file", d + "/a.php"), ("file_new", d + "/n"), ("file_gone", d + "/sub/c")])
            self.assertEqual(len(nla.file_events({}, {str(i): "1 1" for i in range(99)}, d, "x")), 1)
        self.assertEqual([nla.good_dir(x) for x in ("/etc", "/", "/proc/1", "relative", "/nic", "", None)], [""] * 7)

    def test_place_moves_only_after_netbox_has_it(self):
        a = nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k"))
        row = rec("sshd", "Accepted password for jozko from 192.0.2.1 port 5 ssh2")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "read_journal", return_value=([row], "C1")) as journal, \
                mock.patch.object(a, "post", side_effect=OSError) as post:
            self.assertRaises(OSError, a.send_events, {"accounts": [], "dirs": {}})
            self.assertFalse(os.listdir(d))
            post.side_effect = None
            a.send_events({"accounts": [], "dirs": {}})
            self.assertEqual(json.loads(pathlib.Path(d, "events.json").read_text())["cursor"], "C1")
            a.send_events({"accounts": [], "dirs": {}})
            self.assertEqual(journal.call_count, 2)  # at most once a minute


class Stamp(unittest.TestCase):
    def test_kept_and_sent(self):
        agent = nla.Agent.__new__(nla.Agent)
        agent.conf, sent = dict(nla.DEFAULTS), []

        def post(path, data, timeout=60):
            sent.append(data["stamp"])
            return {"stamp": {"n": data["stamp"].get("n", 0) + 1, "t": "x"}}

        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "log"), mock.patch.object(agent, "post", post):
            agent.checkin()
            agent.checkin()
            with mock.patch.object(agent, "save", side_effect=OSError("full")):
                agent.checkin()  # goes on without it
            pathlib.Path(d, "stamp.json").write_text("{broken")
            agent.checkin()
        self.assertEqual(sent, [{}, {"n": 1, "t": "x"}, {"n": 2, "t": "x"}, {}])


class PackagesChanged(unittest.TestCase):
    def test_sent_at_once(self):
        agent = nla.Agent.__new__(nla.Agent)
        agent.conf, agent.fresh, sent = {}, True, []
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "status")

            def write(age):
                with open(db, "a") as f:
                    f.write("x")
                os.utime(db, (time.time() - age,) * 2)

            def contact(answer=None):
                sent.clear()
                with mock.patch.object(nla, "PACKAGE_DB", (db, d + "/none")), mock.patch.object(nla, "inventory", lambda force: {"packages": []}), \
                        mock.patch.object(nla, "log"), mock.patch.object(agent, "checkin", lambda: answer or {}), \
                        mock.patch.object(agent, "send_offers"), mock.patch.object(agent, "post", lambda path, data: sent.append(path)):
                    agent.contact()
                return len(sent)

            write(500)
            self.assertEqual([contact(), contact()], [1, 0])  # after the start, then nothing new
            write(2)
            self.assertEqual(contact(), 0)  # still being written
            write(60)
            self.assertEqual([contact(), contact()], [1, 0])
            self.assertEqual(contact({"inventory": True}), 1)  # the whole list once an hour stays

    def test_offers(self):
        """The list of what can be installed goes out once, and whole only when NetBox does not have it."""
        agent, sent, need = nla.Agent.__new__(nla.Agent), [], True
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "APT_LISTS", d), mock.patch.object(nla, "APT_DIR", d + "/none"), mock.patch.object(nla, "log"), \
                mock.patch.object(nla, "can_install", lambda: "mc\tfiles"), mock.patch.object(agent, "post", lambda path, data: sent.append(sorted(data)) or {"need": need}):
            agent.send_offers()
            agent.send_offers()
            self.assertEqual(sent, [["digest"], ["digest", "text"]])
            need = False
            os.utime(d, (1, 1))
            agent.send_offers()
            self.assertEqual(sent[2:], [["digest"]])
            with mock.patch.object(agent, "post", side_effect=OSError("old NetBox")):
                os.utime(d, (2, 2))
                agent.send_offers()  # an older NetBox does not know it, nothing else may stop


class Kernel(unittest.TestCase):
    def missing(self, running, images, extra=(), depends="", version="24.04"):
        def run(cmd, *a):
            if cmd[0] == "apt-cache":
                return 0, "  Depends: linux-image-6.11.0-9-generic\n" if "hwe" in cmd[2] else "  Depends: linux-image-6.8.0-50-generic\n"
            return 0, "".join("%s\t%s\t%s\n" % (st, x, needs) for st, x, needs in images)

        with mock.patch.object(nla, "manager", return_value="apt"), mock.patch.object(nla, "run", run), mock.patch.object(nla.os, "uname", return_value=mock.Mock(release=running)), \
                mock.patch.object(nla, "installed", return_value=dict.fromkeys(extra)), mock.patch.object(nla, "os_release", return_value={"VERSION_ID": version}):
            return nla.kernel_missing()

    def test_missing(self):
        for running, want in (("6.12.122+deb13-amd64", "amd64"), ("6.1.0-18-cloud-amd64", "cloud-amd64"), ("6.1.0-18-rt-amd64", "rt-amd64"), ("6.12.9+bpo-arm64", "arm64"), ("6.8.0-1021-aws", "aws"),
                              ("6.8.0-49-generic", "virtual"), ("6.11.0-8-generic", "virtual-hwe-24.04")):
            with self.subTest(running):
                one = ("ii ", "linux-image-" + running, "kmod")
                self.assertEqual(self.missing(running, [one]), "linux-image-" + want)
                self.assertEqual(self.missing(running, [one, ("ii ", "linux-image-x", "linux-image-" + running + " (= 1)")]), "")
                self.assertEqual(self.missing(running, [one, ("rc ", "linux-image-x", "linux-image-" + running)]), "linux-image-" + want)  # removed
        self.assertEqual(self.missing("6.8.0-49-generic", [("ii ", "linux-image-6.8.0-49-generic", "")], ["linux-modules-extra-6.8.0-49-generic"]), "linux-image-generic")

    def test_kernel_from_elsewhere(self):
        self.assertEqual(self.missing("6.8.12-4-pve", []), "")
        self.assertEqual(self.missing("6.18.44-host", [("ii ", "linux-image-6.12.1+deb13-amd64", "")]), "")  # a container


class BaseEquipment(unittest.TestCase):
    WISH = {"packages": ["mc", "curl"], "time": "time.example", "minutes": 5}

    def on(self, d, have=("curl", "chrony", "cron"), removed=("chrony",)):
        """A server where chrony runs; returns the list of commands that really changed something."""
        done = []
        for name, value in (("manager", lambda: "apt"), ("kernel_missing", lambda: ""), ("installed", lambda: {x: {"time-daemon"} if x == "chrony" else set() for x in have}), ("in_repositories", lambda x: x != "typo"),
                            ("have", lambda x: x == "ntpdate"), ("other_ntpdate", lambda: ""), ("simulate", lambda n, a="install": (True, list(removed) if a == "remove" else [])),
                            ("TIME_CRON", d + "/time"), ("run", lambda *a, **k: (0, "")), ("run_job_command", lambda cmd, p: (done.append(cmd), (0, "x"))[1])):
            self.enterContext(mock.patch.object(nla, name, value))
        return done

    def test_kernel(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla.os, "statvfs") as space:
            self.on(d)
            with mock.patch.object(nla, "kernel_missing", return_value="linux-image-amd64"):
                for free, want in ((300, (["linux-image-amd64"], [])), (100, ([], ["boot_small linux-image-amd64"]))):
                    space.return_value = mock.Mock(f_bavail=free << 10, f_frsize=1024)
                    plan = nla.base_plan({"packages": [], "time": "", "minutes": 5})
                    self.assertEqual((plan["install"], plan["notes"]), want)

    def test_plan_and_apply(self):
        with tempfile.TemporaryDirectory() as d:
            done = self.on(d)
            plan = nla.base_plan({**self.WISH, "packages": ["mc", "curl", "typo"]})
            self.assertEqual((plan["install"], plan["unknown"], plan["removes"], plan["cron"]), (["mc"], ["typo"], ["chrony"], True))
            self.assertEqual(done, [])  # a check changes nothing
            self.assertEqual(nla.base_apply(self.WISH, [], None)[0], "failed")
            self.assertEqual(done, [])  # chrony was not approved
            self.assertEqual(nla.base_apply(self.WISH, ["chrony"], None)[0], "ok")
            self.assertIn("--no-remove", done[0])
            self.assertEqual(done[1], ["ntpdate", "-q", "-4", "time.example"])  # first the server must answer
            self.assertEqual(done[2][-2:], ["remove", "chrony"])
            self.assertIn("*/5 * * * * root ", pathlib.Path(d, "time").read_text())
            self.assertFalse(nla.base_plan(self.WISH)["cron"])

    def test_daemon_stays(self):
        with tempfile.TemporaryDirectory() as d:
            done = self.on(d, removed=("chrony", "important"))
            self.assertIn("important", nla.base_apply(self.WISH, ["chrony"], None)[1])
            self.assertFalse([x for x in done if "remove" in x])
            with mock.patch.object(nla, "run_job_command", side_effect=lambda cmd, p: (done.append(cmd), (int(cmd[0] == "ntpdate"), ""))[1]):
                os.replace(d + "/time", d + "/old")
                self.assertIn("does not answer", nla.base_apply(self.WISH, ["chrony"], None)[1])
            self.assertFalse(os.path.exists(d + "/time"))
            self.assertFalse([x for x in done if "remove" in x])

    def test_other_names(self):
        """A package can be called differently on this system (owner, 0.9.65); nothing is guessed when it is not sure."""
        offer = {"ntpsec-ntpdate", "netcat-openbsd", "netcat-traditional", "mc", "foo-tool", "new-tool", "one-only"}
        with tempfile.TemporaryDirectory() as d:
            self.on(d, have=("htop",))
            self.enterContext(mock.patch.object(nla, "in_repositories", lambda x: x in offer))

            def run(cmd, *a, **k):
                if cmd[:2] == ["apt-cache", "showpkg"]:
                    return 0, "Package: x\nReverse Provides: \n" + ("new-tool 1 (= )\n" if cmd[2] == "old" else "")
                return (0, "\n".join(sorted(offer))) if cmd[:2] == ["apt-cache", "pkgnames"] else (0, "")
            self.enterContext(mock.patch.object(nla, "run", run))
            for name, real in (("ntpdate", "ntpsec-ntpdate"), ("nc", "netcat-openbsd"), ("old", "new-tool"), ("only", "one-only"), ("tool", ""), ("rubbish", "")):
                self.assertEqual(nla.other_name(name, {"htop"})[0], real, name)
            self.assertEqual(nla.other_name("tool", {})[1], ["foo-tool", "new-tool"])
            plan = nla.base_plan({"packages": ["ntpdate", "htop", "mc", "tool"], "time": "", "minutes": 5})
            self.assertEqual((plan["install"], plan["unknown"], plan["notes"]), (["ntpsec-ntpdate", "mc"], ["tool"], ["renamed ntpdate ntpsec-ntpdate", "similar tool foo-tool, new-tool"]))

    def test_uninstall(self):
        """A package, a program or a service (owner, 0.9.62); never what the server or the login stands on, never a file."""
        needs = {"htop": ["htop"], "apache2": ["apache2", "apache2-data"], "lib": ["lib", "sudo"], "wanted": ["wanted"], "swap": ["swap"], "sudo": ["sudo"], "base": ["base"]}
        with tempfile.TemporaryDirectory() as d:
            done = self.on(d, have=(*needs, "apache2-data", "chrony", "cover"))
            ways = {"/usr/sbin/apachectl": {"apache2"}, "/usr/bin/cover": {"htop"}, "/usr/local/bin/tool": set()}

            def run(cmd, *a, **k):
                if cmd[:3] == ["apt-get", "-s", "remove"]:
                    gone = sorted({y for x in cmd[3:] for y in needs.get(x, [x])})
                    return 0, "".join("Remv %s [1]\n" % x for x in gone) + ("Inst other (1)\n" if "swap" in cmd else "")
                if cmd[0] == "dpkg-query":
                    return 0, "".join("%s\t%s\toptional\t\n" % (x, "yes" if x == "base" else "no") for x in cmd[cmd.index("--") + 1:])
                return 0, ""
            for name, value in (("run", run), ("owners", lambda p: ways.get(p, set())), ("KEEP_PACKAGES", nla.KEEP_PACKAGES)):
                self.enterContext(mock.patch.object(nla, name, value))
            self.enterContext(mock.patch.object(nla.shutil, "which", lambda n, path="": next((x for x in ways if x.endswith("/" + n)), None)))
            self.enterContext(mock.patch.object(nla.os.path, "exists", lambda x, real=os.path.exists: x in ways or real(x)))
            plan = lambda *names, **k: nla.base_plan({"packages": ["wanted"], "time": "", "minutes": 5, "remove": list(names), **k})  # noqa: E731
            self.assertEqual(plan("htop", "apachectl", "nothing")["drop"], ["apache2", "apache2-data", "htop"])
            self.assertEqual(plan("cover")["drop"], ["cover", "htop"])  # the package of this name and the one with the program
            for name, note in (("sudo", "must_stay sudo|sudo"), ("lib", "must_stay lib|sudo"), ("base", "must_stay base|base"), ("swap", "must_stay swap|"), ("tool", "no_package tool /usr/local/bin/tool"), ("nothing", "not_here nothing|"), ("apache", "not_here apache|apache2, apache2-data")):
                res = plan(name)
                self.assertEqual((res["drop"], res["notes"]), ([], [note]), name)
            self.assertIn("no_time", plan("chrony")["notes"])
            self.assertEqual(plan("chrony", time="time.example")["drop"], [])  # goes with the time, after the server answered
            self.assertEqual(done, [])
            wish = {"packages": [], "time": "", "minutes": 5, "remove": ["apache2"]}
            self.assertEqual(nla.base_apply(wish, ["apache2"], None)[0], "failed")  # apache2-data was not shown
            self.assertEqual(done, [])
            self.assertEqual(nla.base_apply(wish, ["apache2", "apache2-data"], None)[0], "ok")
            self.assertEqual((done[0][-3:], len(done)), (["remove", "apache2", "apache2-data"], 1))
            for bad in (["-o"], ["a;b"], "mc", [1], ["wanted"]):
                self.assertRaises(ValueError, plan, **{"remove": bad}) if isinstance(bad, str) else self.assertRaises(ValueError, plan, *bad)

    def test_crons(self):
        """Everything that starts by the clock and where it leads (owner, 0.9.63), without passwords."""
        with tempfile.TemporaryDirectory() as d:
            def put(name, text, mode=0o644):
                path = os.path.join(d, name.lstrip("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(text)
                os.chmod(path, mode)
            put("/etc/crontab", "SHELL=/bin/sh\nPATH=/opt/tools:/bin\n# x\n17 *\t* * *\troot\tcd / && run-parts --report /etc/cron.hourly\n5 4 * * sun root /opt/gone.sh\n")
            put("/etc/cron.d/app", "*/5 * * * * www /opt/app --password=Secret1\n@reboot root plain\n")
            put("/etc/cron.d/app.bak", "1 1 * * * root /opt/app\n")
            put("/etc/cron.hourly/good", "", 0o755)
            put("/etc/cron.daily/plain", "")
            put("/var/spool/cron/crontabs/eva", "30 2 * * 1-5 /opt/plain\n")
            put("/etc/anacrontab", "1 5 cron.daily run-parts /etc/cron.daily\n7 5 own /opt/app\n")
            put("/opt/app", "", 0o755)
            put("/opt/plain", "")
            put("/var/lib/dpkg/status", "")
            under = lambda f: lambda x, *a, **k: f(d + x if x.startswith(("/etc", "/opt", "/var")) else x, *a, **k)  # noqa: E731
            for where, names in ((nla.os.path, ("isfile", "isdir", "exists", "islink")), (nla.os, ("stat",)), (nla, ("read",))):
                for name in names:
                    self.enterContext(mock.patch.object(where, name, under(getattr(where, name))))
            self.enterContext(mock.patch.object(nla.glob, "glob", lambda x, real=nla.glob.glob: [y[len(d):] for y in real(d + x)]))
            self.enterContext(mock.patch.object(nla.shutil, "which", lambda n, path="": None))
            rows = {(x["when"], x["user"], x["command"]): (x["file"], x["problem"]) for x in nla.crons()}
            self.enterContext(mock.patch.multiple(nla, cron_known=lambda: [], cron_notes=lambda: []))
            files = {x["file"]: x["text"] for x in nla.cron_texts()}
            self.assertEqual(list(files)[0], "/etc/crontab")
            self.assertEqual(files["/etc/crontab"], "SHELL=/bin/sh\nPATH=/opt/tools:/bin\n# x\n17 *\t* * *\troot\tcd / && run-parts --report /etc/cron.hourly\n5 4 * * sun root /opt/gone.sh")
            self.assertEqual(files["/etc/cron.d/app"], "*/5 * * * * www /opt/app --password=***\n@reboot root plain")
        self.assertEqual(rows, {
            ("5 4 * * sun", "root", "/opt/gone.sh"): ("/etc/crontab", "missing /opt/gone.sh"),
            ("*/5 * * * *", "www", "/opt/app --password=***"): ("/etc/cron.d/app", ""),
            ("@reboot", "root", "plain"): ("/etc/cron.d/app", "missing plain"),
            ("1 1 * * *", "root", "/opt/app"): ("/etc/cron.d/app.bak", "ignored"),
            ("30 2 * * 1-5", "eva", "/opt/plain"): ("/var/spool/cron/crontabs/eva", "not_exec /opt/plain"),
            ("anacron 7", "root", "/opt/app"): ("/etc/anacrontab", ""),
            ("17 * * * *", "root", "/etc/cron.hourly/good"): ("/etc/cron.hourly", ""),  # the time of the line that starts the directory
            ("@daily", "root", "/etc/cron.daily/plain"): ("/etc/cron.daily", "not_exec /etc/cron.daily/plain")})

    def test_cron_from_netbox(self):
        """Only one program with plain arguments that only root can change; exactly what was shown; a copy before, and back (owner, 0.9.64)."""
        one = {"name": "TimeSyncro", "when": "*/5 * * * *", "user": "root", "command": "/opt/ntpdate -4 a b", "replace": True}
        for bad in ({"name": "a\nb"}, {"name": "x ##"}, {"when": "* * * *"}, {"when": "60 * * * *"}, {"when": "*/5 * * * *\n"}, {"when": "9-1 * * * *"}, {"when": "@reboot"}, {"user": "root x"}, {"user": "Root"}, {"command": "x; y"}, {"command": "x\ny"}, {"command": "x $(y)"}, {"command": "x 'y'"},
                    {"command": "x%y z"}, {"command": "x |y"}, {"command": "x >y"}, {"command": "x  y"}, {"command": "A=1 x"}, {"command": "x *"}, {"command": "x " + "a" * 500}, {"command": "x\n"}, {"command": 1}):
            self.assertRaises(ValueError, nla.cron_entries, {"entries": [dict(one, **bad)]})
        self.assertRaises(ValueError, nla.cron_entries, {"entries": [one, one]})
        me = pwd.getpwuid(os.getuid()).pw_name
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            ours, tab, tool = d + "/netbox-linux-agent-cron", d + "/crontab", d + "/ntpdate"
            for path, text, mode in ((tab, "1 1 * * * root run-parts /etc/x\n0 3 * * * %s %s -s old >/dev/null 2>&1\n5 5 * * * %s /opt/other\n" % (me, tool, me), 0o640), (tool, "", 0o755), (d + "/plain", "", 0o644), (d + "/s.py", "", 0o644)):
                with open(path, "w") as f:
                    f.write(text)
                os.chmod(path, mode)
            os.symlink("/bin/sh", d + "/hidden")
            for name, value in (("CRON_FILE", ours), ("CRON_TABLE", tab), ("CRON_OURS", d + "/cron.json"), ("CRON_BACKUPS", d + "/copies"), ("cron_places", lambda: [(x, "") for x in (tab, ours) if os.path.isfile(x)]), ("installed", lambda: {"chrony": set()}), ("have", lambda x: True),
                                ("root_only", lambda x: "s.py" not in x), ("backup_dir", lambda x, make=False: os.makedirs(x, exist_ok=True) or x)):
                self.enterContext(mock.patch.object(nla, name, value))
            row = lambda command, **k: nla.cron_plan({"entries": [dict(one, user=me, command=command, **k)]})["rows"][0]  # noqa: E731
            for command, why in (("bash /x", "blocked bash"), ("sudo x", "blocked sudo"), ("/bin/r" "m /x", "blocked r" "m"), (d + "/hidden x", "blocked hidden"), ("env x", "blocked env"), ("find / -delete", "blocked find"), ("/gone x", "missing /gone"), ("gonex", "missing gonex"),
                                 ("x/y", "missing x/y"), (d + "/plain", "not_exec %s/plain" % d), ("python3 -c x", "need_script python3"), ("python3 /gone.py", "missing /gone.py"), ("/opt/../bin/x", "blocked .."), ("systemctl stop ssh", "blocked systemctl")):
                self.assertEqual((row(command)["state"], row(command)["why"]), ("bad", why), command)
            if not os.getuid():
                self.assertEqual(row("python3 %s/s.py" % d)["why"], "not_safe %s/s.py" % d)
            self.assertEqual(nla.cron_plan({"entries": [dict(one, user="nobody-here")]})["rows"][0]["why"], "no_user nobody-here")
            self.assertEqual(row(tool + " -s old", when="0 3 * * *")["state"], "same")  # what only goes to /dev/null is the same
            self.assertEqual(row(tool + " -4 a", replace=False)["state"], "new")
            self.assertEqual(row("/gone")["old"], [])

            wish = {"entries": [dict(one, user=me, command=tool + " -4 a b")]}
            plan, before = nla.cron_plan(wish), nla.cron_read(tab)
            self.assertEqual((plan["rows"][0]["state"], plan["rows"][0]["notes"], plan["rows"][0]["old"]), ("replace", ["time_daemon chrony"], [{"file": tab, "line": "0 3 * * * %s %s -s old >/dev/null 2>&1" % (me, tool)}]))
            self.assertEqual(nla.cron_read(tab), before)  # looking changes nothing
            self.assertEqual(nla.cron_apply(dict(wish, plan="x"))[0], "failed")
            self.assertEqual(nla.cron_read(tab), before)
            status, _text, copy = nla.cron_apply(dict(wish, plan=plan["digest"]))
            line = "*/5 * * * * %s %s -4 a b >/dev/null 2>&1" % (me, tool)
            self.assertEqual(status, "ok")
            self.assertEqual(nla.cron_read(tab), "1 1 * * * root run-parts /etc/x\n5 5 * * * %s /opt/other\n\n## Individual agent cron ##\n## TimeSyncro ##\n%s\n" % (me, line))  # as somebody would write it by hand
            self.assertEqual((os.stat(tab).st_mode & 0o777, os.path.exists(ours)), (0o640, False))
            with open(d + "/copies/" + copy) as f:
                self.assertEqual(json.load(f)["files"], {tab: before})
            again = nla.cron_plan(wish)
            self.assertEqual((again["rows"][0]["state"], again["change"], again["ours"]), ("done", False, ["TimeSyncro"]))
            self.assertEqual(nla.cron_apply(dict(wish, plan=again["digest"])), ("ok", "nothing to do", ""))
            gone = nla.cron_plan({"entries": []})
            self.assertEqual((gone["gone"], gone["change"]), ([{"name": "TimeSyncro", "line": line}], True))
            self.assertNotIn("run-parts", json.dumps(nla.cron_plan(wish)))  # the text of the file never goes out with the plan

            work = nla.cron_work({"entries": [dict(one, name="New", user=me, command=tool + " -4 c")]})  # another name: the old one ends, the new one is added
            self.assertEqual(work[1][tab], "1 1 * * * root run-parts /etc/x\n5 5 * * * %s /opt/other\n\n## Individual agent cron ##\n## New ##\n%s\n" % (me, line.replace("-4 a b", "-4 c")))
            work = nla.cron_work({"entries": [dict(one, user=me, command=tool + " -4 c")]})  # changed in its place
            self.assertEqual(work[1][tab], nla.cron_read(tab).replace("-4 a b", "-4 c"))
            with open(d + "/cron.json") as f:
                self.assertEqual(json.load(f), ["TimeSyncro"])
            full = nla.cron_read(tab)
            common = nla.cron_work({"entries": [dict(wish["entries"][0], common=True)]})  # only from one part to the other
            self.assertEqual((common[1][tab], common[0]["rows"][0]["state"], common[0]["notes"]), (full.replace("Individual", "Global"), "done", ["sections"]))
            two = {"entries": [dict(wish["entries"][0], common=True), dict(one, name="Daco", user=me, command=d + "/ntpdate2 x")]}
            with open(d + "/ntpdate2", "w") as f:
                f.write("")
            os.chmod(d + "/ntpdate2", 0o755)
            with open(tab, "a") as f:
                f.write("9 9 * * * %s /opt/last\n" % me)  # by hand below ours: it stays there and is no change for us
            self.assertFalse(nla.cron_plan(wish)["change"])
            text = nla.cron_work(two)[1][tab]
            self.assertEqual(text, "1 1 * * * root run-parts /etc/x\n5 5 * * * %s /opt/other\n\n## Global agent cron ##\n## TimeSyncro ##\n%s\n\n## Individual agent cron ##\n## Daco ##\n*/5 * * * * %s %s/ntpdate2 x >/dev/null 2>&1\n9 9 * * * %s /opt/last\n" % (me, line, me, d, me))
            with mock.patch.object(nla, "CRON_BACKUPS", d + "/copies2"):  # in the same second the copy would have the same name
                self.assertEqual(nla.cron_apply(dict(two, plan=nla.cron_plan(two)["digest"]))[0], "ok")
            self.assertEqual((nla.cron_read(tab), nla.cron_plan(two)["change"]), (text, False))
            self.assertEqual(nla.cron_work({"entries": []})[1][tab], "1 1 * * * root run-parts /etc/x\n5 5 * * * %s /opt/other\n9 9 * * * %s /opt/last\n" % (me, me))
            self.assertRaises(ValueError, nla.cron_entries, {"entries": [dict(one, name="Global agent cron")]})
            nla.cron_write(tab, full)
            nla.put(d + "/cron.json", b'["TimeSyncro"]')
            with mock.patch.object(nla, "CRON_OURS", d + "/none"):  # the same written by hand is not ours and stays
                hand = nla.cron_plan({"entries": []})
                self.assertEqual((hand["gone"], hand["change"]), ([], False))
                self.assertEqual(nla.cron_plan(wish)["rows"][0]["state"], "same")
                other = nla.cron_work({"entries": [dict(one, user=me, command=tool + " -4 c")]})[1][tab]
                self.assertEqual((other.count("## TimeSyncro ##"), other.count(tool)), (1, 1))
            with open(ours, "w") as f:  # lines of the agent until 0.9.67 move to /etc/crontab
                f.write("PATH=/x\n\n## Old ##\n1 2 * * * %s %s/ls x\n" % (me, d))
            work = nla.cron_work(wish)
            self.assertEqual((work[1][ours], [x["name"] for x in work[0]["gone"]]), ("", ["Old"]))
            os.truncate(ours, 0)

            nla.cron_write(tab, full + "\n## Zaloha ##\n0 3 * * * %s %s/preč --password=abc\n# mine\n17 * * * * root run-parts /etc/x\n" % (me, d))
            lines = full.count("\n") + 2
            shown = next(x for x in nla.cron_texts() if x["file"] == tab)
            self.assertEqual([(x["n"], x["user"]) for x in shown["lines"] if x["n"] >= lines and not x["note"]], [(lines, me)])  # not run-parts
            self.assertEqual([x["n"] for x in shown["lines"] if x["note"]], [lines - 1, lines + 1])  # with #, but not those of our own lines
            self.assertEqual([x["n"] for x in shown["lines"] if x["name"] == "TimeSyncro"], [nla.cron_ours()["TimeSyncro"] + 1])
            self.assertIn("missing", next(x for x in shown["lines"] if x["n"] == lines)["problem"])
            drop = {"entries": [], "file": tab, "n": lines, "user": me, "line": shown["text"].split("\n")[lines]}
            self.assertNotIn("abc", drop["line"])
            with mock.patch.object(nla, "CRON_BACKUPS", d + "/copies3"):
                self.assertEqual(nla.cron_drop(dict(drop, n=lines + 1, user="", line="# mine"))[0], "ok")  # a line with # goes alone (owner, 0.9.74)
                self.assertEqual(nla.cron_read(tab), full + "\n## Zaloha ##\n0 3 * * * %s %s/preč --password=abc\n17 * * * * root run-parts /etc/x\n" % (me, d))
                self.assertEqual(nla.cron_drop(dict(drop, n=nla.cron_ours()["TimeSyncro"], user="", line="## TimeSyncro ##"))[0], "failed")
                nla.cron_write(tab, nla.cron_read(tab).replace("17 * * * * root", "# mine\n17 * * * * root"))
                for bad in ({"n": lines + 2}, {"n": nla.cron_ours()["TimeSyncro"] + 1}, {"line": "x"}, {"user": "root2"}, {"file": "/etc/passwd", "n": 0}):
                    self.assertEqual(nla.cron_drop(dict(drop, **bad))[0], "failed")
                self.assertRaises(ValueError, nla.cron_drop, dict(drop, n="1"))
                whole = nla.cron_read(tab)
                status, text, saved = nla.cron_drop(drop)
                self.assertEqual((status, nla.cron_read(tab)), ("ok", full + "# mine\n17 * * * * root run-parts /etc/x\n"))  # the comment above it went too
                self.assertNotIn("abc", text)
                self.assertEqual(nla.cron_drop(drop)[0], "failed")
                if not os.getuid():  # the copy has to be of root
                    self.assertEqual(nla.cron_restore({"backup": saved})[0], "ok")
                    self.assertEqual(nla.cron_read(tab), whole)
            nla.cron_write(tab, full)
            with mock.patch.object(nla, "CRON_BACKUPS", d + "/copies4"):  # the line from NetBox: only when NetBox does not want it any more
                n = nla.cron_ours()["TimeSyncro"] + 1
                mine = {"entries": wish["entries"], "file": tab, "n": n, "user": me, "line": full.split("\n")[n]}
                self.assertEqual(nla.cron_drop(mine)[0], "failed")
                self.assertEqual(nla.cron_read(tab), full)
                status, _text, saved = nla.cron_drop(dict(mine, entries=[]))
                self.assertEqual((status, nla.cron_ours(), nla.cron_read(tab).strip()), ("ok", {}, full.split("\n\n## Individual")[0]))  # also the empty heading
                self.assertFalse(nla.cron_plan({"entries": []})["change"])
                if not os.getuid():  # the copy has to be of root
                    self.assertEqual(nla.cron_restore({"backup": saved})[0], "ok")
                    self.assertEqual((nla.cron_read(tab), list(nla.cron_ours())), (full, ["TimeSyncro"]))
            for bad in ("../x", "cron-1.json", None):
                self.assertRaises(ValueError, nla.cron_restore, {"backup": bad})
            if not os.getuid():  # the copy has to be of root
                with open(tab, "a") as f:
                    f.write("# by hand\n")
                self.assertEqual(nla.cron_restore({"backup": copy})[0], "failed")  # somebody changed it meanwhile
                nla.cron_write(tab, nla.cron_read(tab).replace("# by hand\n", ""))
                self.assertEqual(nla.cron_restore({"backup": copy})[0], "ok")
                self.assertEqual((nla.cron_read(tab), nla.cron_ours()), (before, {}))

    def test_plans(self):
        """What is planned: the fingerprint, what goes to NetBox, a job from NetBox over a change by hand, and everything put back (owner, 0.9.77)."""
        item = lambda text, kind="file", **more: dict({"kind": kind, "text": text, "mode": 0o644, "uid": os.getuid(), "gid": os.getgid()}, **more)  # noqa: E731
        a = item("# DO NOT EDIT THIS FILE - edit the master and reinstall.\n# (x installed on Sat Jan  2 12:16:51 2027)\n# (Cron version -- x)\n1 1 * * * a --password=abc\n")
        b = dict(a, text=a["text"].replace("Jan  2", "Jan  3"))
        self.assertEqual(nla.plan_hash(a, "s"), nla.plan_hash(b, "s"))  # crontab -e without a change
        self.assertNotEqual(nla.plan_hash(a, "s"), nla.plan_hash(a, "t"))
        self.assertNotEqual(nla.plan_hash(a, "s"), nla.plan_hash(dict(a, text=a["text"].replace("abc", "abd")), "s"))  # also what NetBox does not see
        self.assertEqual(nla.plan_public("/var/spool/cron/crontabs/eva", a, "s")["text"], "1 1 * * * a --password=***\n")
        self.assertEqual(nla.plan_public("/etc/cron.daily/x", item("PASS=abc", "script"), "s")["text"], "")
        good, before, after = "a\nb\nc\n", "a\nb\nhand\nc\n", "a\nhand\nc\nnew\n"
        self.assertEqual(nla.plan_merge(good, before, after), "a\nc\nnew\n")  # NetBox took b away and added new, hand still waits
        f = lambda *x: dict(zip("xyz", [item(t) for t in x]))  # noqa: E731
        merged = nla.plans_after_job(f(good, "1", "2"), f(before, "1", "2"), dict(f(after, "1"), n=item("n")))
        self.assertEqual({k: x["text"] for k, x in merged.items()}, {"x": "a\nc\nnew\n", "y": "1", "n": "n"})
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "PLANS_FILE", d + "/plans.json"), mock.patch.object(nla, "backup_dir", return_value=d), mock.patch.object(nla, "plan_timers", return_value={}), \
                mock.patch.object(nla, "AT_DIRS", (d + "/at",)), mock.patch.object(nla, "cron_places", side_effect=lambda: [(x, "") for x in (d + "/tab", d + "/new") if os.path.isfile(x)]):
            os.mkdir(d + "/at")
            for name, text in (("/tab", "1 1 * * * root /a\n"), ("/at/a00005%08x" % (int(time.time()) // 60 + 90), "#!/bin/sh\nPASS=abc; export PASS\ncd /root || {\n exit 1\n}\n/opt/once\n")):
                nla.put(d + name, text.encode())
            now = {k: x for k, x in nla.plans_now().items() if k.startswith((d, "at "))}
            self.assertEqual((sorted(now), now["at 5"]["text"]), ([d + "/tab", "at 5"], "/opt/once"))
            with mock.patch.object(nla, "cron_places", return_value=[(os.fsdecode(d.encode() + b"/b\xff"), "")]):
                nla.put(d + "/x", b"* * * * * root /evil\n")
                os.rename(d + "/x", os.fsdecode(d.encode() + b"/b\xff"))
                name, odd = next(x for x in nla.plans_now().items() if x[0].startswith(d))
                json.dumps(nla.plan_public(name, odd, "s"), ensure_ascii=False).encode()  # a name nobody can read is reported too
                nla.plan_put(name, odd, None)
                self.assertEqual([x for x in nla.plans_now() if x.startswith(d)], [])
            with mock.patch.object(nla, "CRON_PARTS", ()):
                ok = nla.plans_now()
                hashes = lambda x: {k: nla.plan_hash(y, "s") for k, y in x.items()}  # noqa: E731
                nla.put(nla.PLANS_FILE, json.dumps({"ok": ok}).encode())
                nla.put(d + "/tab", b"1 1 * * * root /a\n* * * * * root /evil\n")
                nla.put(d + "/new", b"* * * * * root /evil\n")
                want = {"ok": hashes(ok), "salt": "s", "now": nla.plan_digest(hashes(nla.plans_now()))}
                self.assertEqual(nla.plans_back(dict(want, now="x"))[0], "failed")
                self.assertRaises(ValueError, nla.plans_back, dict(want, salt=""))
                self.assertIn("/evil", nla.read(d + "/tab"))
                self.assertEqual(nla.plans_back(want)[0], "ok")
                self.assertEqual((nla.read(d + "/tab"), nla.read(d + "/new"), hashes(nla.plans_now())), ("1 1 * * * root /a\n", "", hashes(ok)))
                nla.put(d + "/tab", b"x\n")
                nla.put(nla.PLANS_FILE, json.dumps({"ok": dict(ok, **{d + "/tab": item("2 2 * * * root /forged\n")})}).encode())  # somebody changed what is kept here
                self.assertEqual(nla.plans_back(dict(want, now=nla.plan_digest(hashes(nla.plans_now()))))[0], "failed")
                self.assertEqual(nla.read(d + "/tab"), "x\n")

    def test_no_secrets_in_commands(self):
        for x in ("mysqldump -u root -pTajne1 db | gzip", "PGPASSWORD='Ta Tajne1' pg_dump", "curl -u eva:Tajne1 https://x", "curl -H 'Authorization: Bearer Tajne1' x", "wget https://eva:Tajne1@x/f", "/a --token Tajne1",
                  "sshpass -p Tajne1 scp a b:", "php /c.php --key=Tajne1", "curl https://x/?key=Tajne1", "curl https://x/ping/3f2b8c1e-aaaa-4bbb-8ccc-12345Tajne1"):
            self.assertNotIn("Tajne1", nla.no_secrets(x), x)
        for x in ("/usr/bin/rsync -a --delete /srv/www/ /zaloha/www/", "/usr/sbin/ntpdate -4 -s 10.0.0.1", "restic --password-file /root/.p backup /etc"):
            self.assertEqual(nla.no_secrets(x), x)

    def test_program_of_cron(self):
        for cmd, problem in (("ls -l && gonex", "missing gonex"), ("sh /gone.sh", "missing /gone.sh"), ("[ -x /gone ] && /gone", ""), ("A=1 /bin/ls", ""), ("python3 -c 'x; gone'", ""), ("cd /tmp && /etc/passwd", "not_exec /etc/passwd")):
            self.assertEqual(nla.cron_problem(cmd), problem, cmd)

    def test_what_has_to_stay(self):
        for x in ("linux-image-amd64", "systemd", "openssh-server", "sudo", "python3", "python3.13-minimal", "libpam-google-authenticator", "grub-pc", "cron", "apt", "netplan.io", "bash"):
            self.assertRegex(x, nla.KEEP_PACKAGES)
        for x in ("systemd-timesyncd", "ntp", "apache2", "python3-pip", "vim", "nmap", "telnetd", "crony"):
            self.assertNotRegex(x, nla.KEEP_PACKAGES)

    def test_only_checked_values(self):
        for bad in ({"packages": ["-o"]}, {"packages": ["a;b"]}, {"packages": ["a\n"]}, {"packages": "mc"}, {"time": "x y", "minutes": 5}, {"time": "x\n* * * * * root id", "minutes": 5},
                    {"time": "x", "minutes": 7}, {"time": "-x", "minutes": 5}, {"time": "x", "minutes": "5"}):
            self.assertRaises(ValueError, nla.base_plan, bad)


class Mirror(unittest.TestCase):
    TEXT = ("# deb http://old.example/debian trixie main\ndeb [signed-by=/k] http://old.example/debian/ trixie main\ndeb http://old.example/debian-security trixie-security main\n"
            "deb https://download.docker.com/linux/debian trixie stable\n")

    def on(self, d, now=None, error=""):
        os.makedirs(d + "/sources.list.d")
        os.makedirs(d + "/lists")
        pathlib.Path(d, "sources.list").write_text(self.TEXT)
        pathlib.Path(d, "sources.list.d", "x.sources").write_text("Types: deb\nURIs: http://old.example/debian\nSuites: trixie\n")

        def release(host, date):
            pathlib.Path(d, "lists", host + "_debian_dists_trixie_InRelease").write_text("Origin: Debian\nLabel: Debian\nSuite: stable\nDate: %s\n" % date)

        release("old.example", "Sat, 05 Dec 2026 10:00:00 UTC")

        def refresh(force=False):
            if force and now:
                release("new.example", now)
            return error if force else ""

        indexes = "http://old.example/debian/|Debian|Debian\nhttp://old.example/debian-security/|Debian|Debian-Security\nhttps://me:pw@download.docker.com/linux/debian/|Docker|Docker CE\n"
        for name, value in (("APT_DIR", d), ("APT_LISTS", d + "/lists"), ("STATE_DIR", d), ("manager", lambda: "apt"), ("os_release", lambda: {"ID": "debian"}),
                            ("refresh_metadata", refresh), ("run", lambda *a, **k: (0, indexes))):
            self.enterContext(mock.patch.object(nla, name, value))
        return nla.mirror_plan({"mirrors": {"debian": "http://new.example/debian", "ubuntu": ""}}, [])

    def test_only_the_own_archive(self):
        with tempfile.TemporaryDirectory() as d:
            plan = self.on(d, "Fri, 04 Dec 2026 10:00:00 UTC")
            self.assertEqual(plan, {"from": ["http://old.example/debian"], "to": "http://new.example/debian"})
            self.assertTrue(nla.set_mirror(plan)[0])
            self.assertEqual(pathlib.Path(d, "sources.list").read_text(), self.TEXT.replace("] http://old.example/debian/", "] http://new.example/debian"))
            self.assertIn("URIs: http://new.example/debian\n", pathlib.Path(d, "sources.list.d", "x.sources").read_text())
            self.assertEqual(pathlib.Path(d, "before-sources.list").read_text(), self.TEXT)

    def test_bad_mirror_is_put_back(self):
        for now, error, why in (("Tue, 01 Dec 2026 09:00:00 UTC", "", "out of date: stable"), (None, "", "no list"), ("Sat, 05 Dec 2026 10:00:00 UTC", "Err:1 http://new.example", "Err:1")):
            with self.subTest(why), tempfile.TemporaryDirectory() as d:
                ok, text = nla.set_mirror(self.on(d, now, error))
                self.assertFalse(ok)
                self.assertIn(why, text)
                self.assertEqual(pathlib.Path(d, "sources.list").read_text(), self.TEXT)

    def test_only_checked_address(self):
        for bad in ("ftp://x/debian", "http://x/a b", "http://x/debian\n", "http://u:p@x/debian", "file:/x", 5):
            self.assertRaises(ValueError, nla.mirror_plan, {"mirrors": {"debian": bad}}, [])


class OtherSource(unittest.TestCase):
    KEY = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nmDMEAAAA\n=abcd\n-----END PGP PUBLIC KEY BLOCK-----\n"
    P = {"name": "firma-x", "url": "http://repo.example/deb", "suite": "", "components": "main", "key": KEY, "packages": ["program"], "replace": False}

    def on(self, d, error="", known=True, others=()):
        self.done = []
        rows = [("https://deb.debian.org/debian", "Debian", True), *others] + ([(self.P["url"], "Firma", False)] if known else [])
        for name, value in (("APT_DIR", d), ("manager", lambda: "apt"), ("os_release", lambda: {"ID": "debian", "VERSION_CODENAME": "trixie"}), ("repositories", lambda: rows),
                            ("refresh_metadata", lambda force=False: error if force else ""), ("installed", lambda: {}), ("in_repositories", lambda x: True), ("simulate", lambda n: (True, [])),
                            ("run_job_command", lambda cmd, p: (self.done.append(cmd), (0, ""))[1])):
            self.enterContext(mock.patch.object(nla, name, value))
        return [pathlib.Path(x) for x in nla.source_files("firma-x")]

    def test_add_and_switch_off(self):
        with tempfile.TemporaryDirectory() as d:
            key, src, pin = self.on(d)
            self.assertEqual(nla.source_set(self.P, None)[::2], ("ok", True))
            self.assertIn("Suites: trixie\nComponents: main\nSigned-By: %s" % key, src.read_text())
            self.assertIn('Pin: origin "repo.example"\nPin-Priority: 100', pin.read_text())
            self.assertIn("--no-remove", self.done[0])
            self.assertEqual(nla.source_set({**self.P, "replace": True}, None)[0], "ok")
            self.assertNotIn("Pin", pin.read_text())
            for _ in range(2):
                self.assertEqual(nla.source_off({"name": "firma-x"})[2], False)
            self.assertEqual(src.read_text().count("Enabled: no"), 1)

    def test_bad_source_is_put_back(self):
        for error, known, others in (("Err:1 http://repo.example/deb", True, ()), ("", False, ()), ("", True, [("http://repo.example/debian", "Firma", False)])):
            with self.subTest(error, known=known), tempfile.TemporaryDirectory() as d:
                _key, src, _pin = self.on(d, error, known, others)
                self.assertEqual(nla.source_set(self.P, None)[::2], ("failed", False))
                self.assertIn("\nEnabled: no\n", src.read_text())
                src.write_text("old\n")
                self.assertEqual(nla.source_set(self.P, None)[::2], ("failed", True))
                self.assertEqual((src.read_text(), self.done), ("old\n", []))

    def test_only_checked_values(self):
        with tempfile.TemporaryDirectory() as d:
            self.on(d)
            for bad in ({"name": "../x"}, {"name": "x\n"}, {"url": "http://x/a b"}, {"url": "file:/x"}, {"suite": "a b"}, {"suite": "x\nTrusted: yes"}, {"components": "a\nb"}, {"components": ""},
                        {"key": "x"}, {"key": self.KEY + "x"}, {"packages": ["-o"]}):
                self.assertRaises(ValueError, nla.source_set, {**self.P, **bad}, None)
            self.assertEqual(os.listdir(d), [])


class Software(unittest.TestCase):
    def test_agent_does_not_show_itself(self):
        names = {"/usr/local/sbin": ["netbox-linux-agent", "netbox-linux-agent.old", "tool"]}
        with mock.patch.object(nla.os, "listdir", lambda p: names.get(p, [])), mock.patch.object(nla.os.path, "isfile", return_value=True), mock.patch.object(nla.os, "access", return_value=True), \
                mock.patch.object(nla.os, "stat"), mock.patch.object(nla, "owner_name", return_value="root"), mock.patch.object(nla, "have", return_value=False):
            self.assertEqual([x["name"] for x in nla.software()], ["tool"])


class Notice(unittest.TestCase):
    def test_frame(self):
        self.assertEqual((nla.notice_frame(""), nla.notice_frame("\n \n")), ("", ""))
        rows = re.sub(r"\033\[[0-9;]*m", "", nla.notice_frame("T\x1b\x07\n" + "x" * 200 + "\nc" * 50)).strip("\n").split("\n")
        self.assertEqual(({len(x) for x in rows}, len(rows)), ({80}, 23))  # fits the smallest terminal
        self.assertNotIn("\x1b", "".join(rows))

    def test_write(self):
        with tempfile.TemporaryDirectory() as d:
            real, there = open, os.path.join(d, "motd")

            def opened(path, *a, **k):
                return real(os.path.join(d, "new") if "/etc/." in path else there if path == "/etc/motd.d/netbox-linux-agent" else path, *a, **k)

            with mock.patch("builtins.open", opened), mock.patch.object(nla.os, "makedirs"), mock.patch.object(nla.os, "chmod"), \
                    mock.patch.object(nla.os, "replace", side_effect=lambda a, b: shutil.move(os.path.join(d, "new"), there)) as replace:
                nla.write_notice("")
                self.assertFalse(os.path.exists(there))  # nothing wanted, nothing made
                nla.write_notice("  Server\x1b[2J web1\n\tb")
                self.assertEqual(pathlib.Path(there).read_text(), nla.notice_frame("  Server[2J web1\nb"))  # no control characters of a terminal
                nla.write_notice("  Server\x1b[2J web1\n\tb")
                self.assertEqual(replace.call_count, 1)
                nla.write_notice("")
                self.assertEqual(pathlib.Path(there).read_text(), "")


class Disconnect(unittest.TestCase):
    def test_only_this_account(self):
        lines = {"11": "sshd: eva [priv]", "12": "sshd-session: eva [priv]", "13": "sshd: eva2 [priv]", "14": "sshd: eva@pts/0", "15": "bash sshd: eva [priv]", "16": "sshd: root@pts/1"}
        with mock.patch.object(nla.os, "listdir", side_effect=lambda p: [*lines, "self"]), mock.patch.object(nla.os, "stat", side_effect=lambda p: mock.Mock(st_uid=1000 if p.endswith("14") else 0)), \
                mock.patch.object(nla, "read", side_effect=lambda p: lines[p.split("/")[2]]), mock.patch.object(nla.os, "kill", side_effect=lambda pid, sig: lines.pop(str(pid))) as kill, \
                mock.patch.object(nla.time, "sleep"):
            self.assertEqual(nla.disconnect("eva"), "open connections closed: 2")
            self.assertEqual([c[0] for c in kill.call_args_list], [(11, nla.signal.SIGTERM), (12, nla.signal.SIGTERM)])
            self.assertEqual(nla.disconnect("root"), "open connections closed: 1")
            self.assertEqual(sorted(lines), ["13", "14", "15"])
            self.assertEqual(nla.disconnect("eva2", 13), "open connections closed: 0")
            self.assertIn("13", lines)

    def test_when(self):
        """A lock always; a paused key only when no other one works: on an account of a company somebody else may be in."""
        eva = {"name": "eva", "uid": 1001, "human": True, "local": True}
        with mock.patch.object(nla, "users", return_value=[eva]), mock.patch.object(nla, "disconnect", return_value="CLOSED") as close, mock.patch.object(nla.pwd, "getpwnam"), \
                mock.patch.object(nla, "as_user", return_value=(True, "done")), mock.patch.object(nla, "have", return_value=False), mock.patch.object(nla, "ssh_keys") as keys, \
                mock.patch.object(nla, "lock_user", return_value=("ok", "locked")) as lock:
            keys.return_value = [{"paused": True}, {"paused": False}]
            self.assertIn("go on", nla.account_job("key_pause", {"user": "eva", "fp": "x"})[1])
            close.assert_not_called()
            keys.return_value = [{"paused": True}]
            self.assertIn("CLOSED", nla.account_job("key_pause", {"user": "eva", "fp": "x"})[1])
            self.assertNotIn("CLOSED", nla.account_job("key_resume", {"user": "eva", "fp": "x"})[1])
            self.assertIn("CLOSED", nla.account_job("user_lock", {"user": "eva"})[1])
            lock.return_value = ("failed", "the last administrator")
            self.assertNotIn("CLOSED", nla.account_job("user_lock", {"user": "eva"})[1])


class RootHint(unittest.TestCase):
    def test_only_who_may(self):
        with mock.patch.object(nla, "login_state", return_value={"cover": "LIPA", "lang": "sk", "users": {}}), mock.patch.object(nla, "read", return_value=""), \
                mock.patch.object(nla.os.path, "isdir", return_value=True), mock.patch.object(nla, "etc_file") as put:
            nla.write_root_hint()
        path, text, mode = put.call_args[0]
        self.assertEqual((path, mode), ("/etc/profile.d/netbox-linux-agent.sh", 0o644))
        for groups, there in (("x %s sudo" % nla.LOGIN_GROUP, True), ("x %s" % nla.LOGIN_GROUP, False), ("sudo", False)):
            out = subprocess.run(["sh", "-i", "-c", "id() { echo '%s'; }\n%s" % (groups, text)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL).stdout.decode()
            self.assertEqual("sudo -i" in out and "LIPA" in out, there, groups)
        self.assertEqual(subprocess.run(["sh", "-c", "id() { echo '%s sudo'; }\n%s" % (nla.LOGIN_GROUP, text)], stdout=subprocess.PIPE).stdout, b"")  # scp and sftp see nothing


class RootSsh(unittest.TestCase):
    KEY = "ssh-ed25519 " + base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + b"a" * 32).decode() + " me"
    CONF = {"permitrootlogin": "yes", "pubkeyauthentication": "yes", "authorizedkeysfile": ".ssh/authorized_keys .ssh/authorized_keys2", "authenticationmethods": "any"}

    def go(self, on, before="yes", after="prohibit-password", why="", match="", reload=True, old="", says=True, **conf):
        written, real = [], {"permitrootlogin": after, "banner": nla.ROOT_BANNER if says else "none"}
        with mock.patch.object(nla, "sshd_config", side_effect=[{"permitrootlogin": before, **conf}, real]), \
                mock.patch.object(nla, "read", side_effect=lambda p, *a: old if p == nla.SSHD_FILE else ""), mock.patch.object(nla, "root_said", return_value=True), \
                mock.patch.object(nla, "root_key_works", return_value=why), mock.patch.object(nla, "match_for_root", return_value=match), mock.patch.object(nla, "reload_sshd", return_value=reload), \
                mock.patch.object(nla.os.path, "isdir", return_value=True), mock.patch.object(nla, "write_sshd", lambda text, path=None: path or written.append(text)):
            return nla.root_ssh(on)[0], written

    def test_switch(self):
        on, say, key, off = nla.sshd_text(True, True), nla.sshd_text(False, True), nla.sshd_text(True, False), nla.SSHD_OFF
        old = "# x\n" + nla.SSHD_KEY  # as 0.8.14 wrote it: the line must stay
        self.assertEqual(self.go(True), ("ok", [on]))
        self.assertEqual(self.go(False, "prohibit-password", "yes", old=on), ("ok", [off]))
        self.assertEqual(self.go(True, "prohibit-password", old=old), ("ok", [on]))
        for closed in ("no", "prohibit-password"):  # closed by the server itself: only the message, never weaker, no key of root needed
            self.assertEqual(self.go(True, closed, closed, why="no key"), ("ok", [say]))
        self.assertEqual(self.go(True, "no", "prohibit-password"), ("failed", [say, off]))
        self.assertEqual(self.go(True, "no", "no", says=False), ("failed", [say, off]))
        self.assertEqual(self.go(True, after="yes"), ("failed", [on, off]))  # another file wins
        self.assertEqual(self.go(True, after=None), ("failed", [on, off]))
        self.assertEqual(self.go(True, reload=False), ("failed", [on, off]))
        for conf in ({"banner": "/etc/issue.net"}, {"authenticationmethods": "publickey,keyboard-interactive"}):  # somebody has it his way
            self.assertEqual(self.go(True, **conf), ("ok", [key]))
            self.assertEqual(self.go(True, "no", "no", **conf), ("ok", []))
        self.assertNotIn("yes", on + say + off)

    def test_message(self):
        """Always English, in a frame, no colours: ssh shows them before the login as text. After an update of the agent a server that has the message gets the new one."""
        text = nla.notice_frame(nla.ROOT_SAYS, False)
        rows = text.strip().splitlines()
        self.assertEqual(({len(x) for x in rows}, "\033" in text, "\033" in nla.notice_frame(nla.ROOT_SAYS)), ({len(rows[0])}, False, True))
        self.assertTrue(nla.ROOT_SAYS.isascii() and len(rows[0]) < 80 and "PROTECTED SERVER" in rows[1])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "SSHD_FILE", d + "/a.conf"), mock.patch.object(nla, "ROOT_BANNER", d + "/b.txt"):
            nla.root_says_again()
            self.assertFalse(os.path.exists(d + "/b.txt"))  # the message is off
            nla.write_sshd("Match User root\n  Banner %s/b.txt\n" % d, d + "/a.conf")
            nla.write_sshd("old text", d + "/b.txt")
            nla.root_says_again()
            self.assertTrue(nla.root_said())

    def test_nothing_done(self):
        for want, args in (("failed", {"why": "no key"}), ("failed", {"match": "x"}), ("failed", {"match": "x", "before": "no"}), ("failed", {"before": None}),
                           ("ok", {"before": "no", "old": nla.sshd_text(False, True)}), ("ok", {"before": "prohibit-password", "old": nla.sshd_text(True, True)})):
            with self.subTest(args):
                self.assertEqual(self.go(True, **args), (want, []))
        self.assertEqual((self.go("yes"), self.go(False)), (("failed", []), ("ok", [])))

    def test_key_works(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.object(nla.os, "stat") as stat:
            stat.return_value = mock.Mock(st_uid=0, st_mode=0o700)
            os.mkdir(home + "/.ssh")

            def why(text, **conf):
                pathlib.Path(home + "/.ssh/authorized_keys").write_text(text)
                return nla.root_key_works({**self.CONF, **conf}, home)

            self.assertEqual(why("# x\n" + self.KEY + "\n"), "")
            for bad in ("", "#" + self.KEY, 'command="echo login as ubuntu" ' + self.KEY, "ssh-ed25519 AAAA x"):
                self.assertIn("no valid key", why(bad))
            for conf in ({"pubkeyauthentication": "no"}, {"authenticationmethods": "publickey,password"}, {"authorizedkeysfile": "/etc/keys/%u"}):
                self.assertTrue(why(self.KEY, **conf))
            stat.return_value = mock.Mock(st_uid=0, st_mode=0o777)
            self.assertIn("wrong owner", why(self.KEY))

    def test_match(self):
        for text, found in (("PermitRootLogin yes\n", False), ("Match Address 10.0.0.0/8\n  PermitRootLogin yes\n", True), ("Match User x\nMatch all\nPermitRootLogin yes\n", False)):
            with mock.patch.object(nla, "read", return_value=text), mock.patch.object(nla.glob, "glob", return_value=[]):
                self.assertEqual(bool(nla.match_for_root()), found)


class RootPassword(unittest.TestCase):
    GOOD = "$6$" + "a" * 16 + "$" + "b" * 86

    def job(self, new, after):
        with mock.patch.object(nla.subprocess, "run") as run, mock.patch.object(nla, "read", return_value="daemon:*:1::\nroot:%s:1::\n" % after):
            return nla.root_password({"hash": new})[0], run

    def test_set(self):
        status, run = self.job(self.GOOD, self.GOOD)
        self.assertEqual((status, run.call_args[0][0], run.call_args[1]["input"]), ("ok", ["chpasswd", "-e"], ("root:%s\n" % self.GOOD).encode()))
        self.assertEqual(self.job(self.GOOD, "$6$old")[0], "failed")  # what the file says, not the exit code

    def test_nothing_done(self):
        for bad in (None, 5, "", "plain", "!", "*", self.GOOD + "\n", self.GOOD + "\neva:x", "$1$" + self.GOOD[3:], self.GOOD.replace("b", ":", 1)):
            with self.subTest(bad):
                status, run = self.job(bad, self.GOOD)
                self.assertEqual((status, run.called), ("failed", False))


class NewUser(unittest.TestCase):
    def add(self, users=(), groups=("sudo",), sudo_here=True, install=True, **params):
        """add_user on a server with these accounts; the commands are only written down."""
        done, users = [], set(users)

        def find(known):
            def get(name):
                if name not in known:
                    raise KeyError(name)
                return mock.Mock(pw_uid=1001, pw_dir="/home/x")
            return get

        def run(cmd, *a):
            done.append(cmd)
            if cmd[0] == "useradd":
                users.add(cmd[-1])
            return 0, ""

        with mock.patch.object(nla.pwd, "getpwnam", find(users)), mock.patch.object(nla.grp, "getgrnam", find(groups)), mock.patch.object(nla, "run", run), \
                mock.patch.object(nla, "manager", return_value="apt"), mock.patch.object(nla, "have", lambda x: x == "sudo" and sudo_here), mock.patch.object(nla, "refresh_metadata"), \
                mock.patch.object(nla, "run_job_command", lambda cmd, p: (done.append(cmd), (0, ""))[1]), mock.patch.object(nla.os, "chmod"), \
                mock.patch.object(nla, "as_user", lambda u, f: (done.append("key"), (True, "added"))[1]):
            return nla.add_user({"user": "nla-test-x", "name": "Ľuboš: Nový,", **params}, install, None)[0], done

    def test_add(self):
        status, done = self.add()
        self.assertEqual((status, done), ("ok", [["useradd", "-m", "-d", "/home/nla-test-x", "-s", "/bin/bash", "-c", "Lubos Novy", "nla-test-x"]]))
        status, done = self.add(sudo=True, sudo_here=False, key="ssh-ed25519 " + base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + b"a" * 32).decode())
        self.assertEqual((status, done[0][-2:], done[2], done[3]), ("ok", ["install", "sudo"], ["usermod", "-aG", "sudo", "nla-test-x"], "key"))
        self.assertIn("--no-remove", done[0])

    def test_nothing_done(self):
        for bad in ({"user": "root"}, {"user": "-x"}, {"user": "a b"}, {"user": "x\n"}, {"user": 5}, {"key": "x"}, {"users": ["nla-test-x"]}, {"groups": ["nla-test-x"]}, {"sudo": True, "groups": []},
                    {"sudo": True, "sudo_here": False, "install": False}):
            with self.subTest(bad):
                self.assertEqual(self.add(**bad), ("failed", []))


class GuardsItself(unittest.TestCase):
    """Somebody changed the file of the agent: the right one is back, NetBox learns it, nobody is disconnected (owner, 0.9.37)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.me = pathlib.Path(self.dir, "agent")
        self.me.write_bytes(b"right")
        for p in (mock.patch.object(nla, "__file__", str(self.me), create=True), mock.patch.object(nla, "STATE_DIR", self.dir), mock.patch.object(nla, "log"),
                  mock.patch.object(nla, "who_is_here", return_value=["eva 192.0.2.5"])):
            p.start()
            self.addCleanup(p.stop)

    def test_running(self):
        g = nla.Guard()
        self.assertFalse(g.start())
        g.look()
        self.assertIsNone(g.report)
        for change in (lambda: self.me.write_bytes(b"evil"), lambda: os.rename(self.me, str(self.me) + "x"), lambda: (self.me.write_bytes(b"wrong"), os.utime(self.me, (1, 1)))):
            change()
            g.look()
            self.assertEqual((self.me.read_bytes(), oct(self.me.stat().st_mode)[-3:]), (b"right", "700"))
        self.assertEqual((g.report["n"], g.report["back"], g.report["who"]), (3, True, ["eva 192.0.2.5"]))
        self.assertEqual(pathlib.Path(self.dir, "agent.changed").read_bytes(), b"wrong")
        old = g.report
        self.me.write_bytes(b"evil")
        g.look()
        g.told(old)  # NetBox knows about three, not about the fourth
        self.assertEqual(g.report["n"], 4)
        g.told(g.report)
        self.assertIsNone(nla.Guard().load()["report"])

    def test_changed_while_it_did_not_run(self):
        nla.Guard().start()
        self.me.write_bytes(b"evil")
        g = nla.Guard()
        self.assertTrue(g.start())  # starts again with the right one
        self.assertEqual(self.me.read_bytes(), b"right")
        self.assertFalse(nla.Guard().start())
        self.assertTrue(nla.Guard().load()["report"])  # not lost by the restart
        self.me.write_bytes(b"evil")
        pathlib.Path(self.dir, "agent.good").write_bytes(b"evil too")
        g = nla.Guard()
        self.assertFalse(g.start())
        self.assertEqual((g.report["back"], g.sha), (False, hashlib.sha256(b"evil").hexdigest()))  # NetBox sees a wrong fingerprint

    def test_installed_again(self):
        nla.Guard().start()
        self.me.write_bytes(b"newer")
        pathlib.Path(self.dir, "guard.json").write_text("")  # what the installer does
        g = nla.Guard()
        self.assertFalse(g.start())
        self.assertIsNone(g.report)


class Fingerprints(unittest.TestCase):
    """What NetBox compares after a wrong agent ran here (owner, 0.9.78): only fingerprints, never a text or a hash of a password."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for p in (mock.patch.object(nla, "STATE_DIR", self.dir), mock.patch.object(nla, "log")):
            p.start()
            self.addCleanup(p.stop)

    def test_light(self):
        put = lambda name, text: pathlib.Path(self.dir, name).write_text(text)  # noqa: E731
        for name in ("script", "sudoers", "data"):
            put(name, name)
        at, real = self.dir + "/", nla.read
        shadow = ["root:!$6$secrethash:1::::::\neva:$6$otherhash:1::::::\nnone:*:1::::::\nlock:!!:1::::::\n"]
        with mock.patch.object(nla, "LOGIN_FILES", (at + "sudo*",)), mock.patch.object(nla, "CORE_FILES", ()), mock.patch.object(nla, "packages_of", return_value={at + "script": "own"}) as of, \
                mock.patch.object(nla, "root_runs", return_value=[("x", at + "script"), ("x", at + "sudoers"), ("x", at + "nothing"), ("x", "/etc/cron.d/x"), ("x", self.dir)]), \
                mock.patch.object(nla, "read", side_effect=lambda p, *a: shadow[0] if p == "/etc/shadow" else real(p, *a)), mock.patch.object(nla, "run", return_value=(0, "a.service enabled enabled\nb.timer enabled\n")):
            p = nla.Prints()
            one = p.light()
            self.assertEqual({k: v[1:] for k, v in one["files"].items()}, {at + "script": ["run", "own"], at + "sudoers": ["login", ""]})
            self.assertEqual(sorted(one["pw"]), ["eva", "root"])
            self.assertNotIn("hash", json.dumps(one))
            self.assertEqual(p.light(), one)
            self.assertEqual(of.call_count, 1)
            self.assertEqual(nla.Prints().light(), one)  # the same key after a restart
            put("script", "scripT")
            os.utime(at + "script", (1, 1))
            os.chmod(at + "sudoers", 0o666)
            shadow[0] = shadow[0].replace("root:!$6", "root:$6").replace("other", "another")  # unlocking is no new password
            two = p.light()
            self.assertEqual([k for k in one["files"] if one["files"][k] != two["files"][k]], sorted(one["files"]))
            self.assertEqual([k for k in one["pw"] if one["pw"][k] != two["pw"][k]], ["eva"])

    def test_deep(self):
        out = "??5??????   /usr/bin/at\n??5?????? c /etc/x\nmissing     /usr/share/man/a\nmissing     /usr/bin/gone (Permission denied)\n.M.......    /usr/bin/m\nS.5....T.  c /etc/y\nS.5....T.    /usr/sbin/z\n"
        with mock.patch.object(nla, "run", return_value=(1, out)) as r:
            self.assertEqual(nla.Prints.check_packages(), {"/usr/bin/at": "changed", "/usr/bin/gone": "missing", "/usr/sbin/z": "changed"})
            self.assertEqual(r.call_args[0][0][:3], ["nice", "-n", "19"])
        with mock.patch.object(nla, "run", return_value=(0, "4755 root:root /opt/a b\n")) as r, mock.patch.object(nla, "read", return_value="/dev/sdb /data ext4 rw 0 0\n/dev/sdc /mnt ext4 rw,nosuid 0 0\nx /net nfs rw 0 0\n"):
            self.assertEqual(nla.Prints.find_setuid(), {"/opt/a b": "4755 root:root"})
            self.assertEqual([x[0][0][4] for x in r.call_args_list], ["/", "/data"])
        with mock.patch.object(nla, "run", return_value=(127, "")):
            self.assertEqual((nla.Prints.find_setuid(), nla.Prints.check_packages()), (None, None))

    def test_when(self):
        p = nla.Prints()
        with mock.patch.object(nla.threading, "Thread") as th, mock.patch.object(nla, "package_db", return_value=[]):
            p.look()
            self.assertEqual(th.call_count, 0)  # not right after the start
            p.look("word")
            self.assertEqual((th.call_count, p.asked, p.busy), (1, "word", True))
            p.look("word2")
            self.assertEqual(th.call_count, 1)  # one at a time
            with mock.patch.object(p, "find_setuid", side_effect=OSError), mock.patch.object(p, "check_packages", return_value={}):
                p.deep("word")
            self.assertEqual((p.done, p.due, p.setuid, p.verify, p.busy), ("word", True, None, None, False))
            p.look("word")
            self.assertEqual(th.call_count, 1)
            p.deep_at -= 90000
            p.began -= 200
            p.look()
            self.assertEqual(th.call_count, 2)

    def test_sent(self):
        a = nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k"))
        light = {"files": {}, "pw": {}, "units": {}}
        with mock.patch.object(nla, "PRINTS", nla.Prints()) as p, mock.patch.object(p, "light", side_effect=lambda: dict(light)), mock.patch.object(p, "look"), mock.patch.object(a, "post") as post:
            a.look_prints({"digest": "", "ask": ""})
            self.assertEqual(post.call_count, 0)  # nothing new
            p.due = True
            a.look_prints({"digest": "", "ask": ""})
            sent = post.call_args[0][1]
            self.assertEqual((sent["asked"], sent["deep"], sent["setuid"]), ("", "", None))
            p.due = True
            a.look_prints({"digest": sent["digest"], "ask": ""})
            self.assertEqual(post.call_count, 1)
            for _ in range(2):
                a.look_prints({"digest": sent["digest"], "ask": "w"})
            self.assertEqual((post.call_count, post.call_args[0][1]["asked"]), (2, "w"))
            p.done, p.due = "w", True
            a.look_prints({"digest": sent["digest"], "ask": "w"})
            self.assertEqual(post.call_args[0][1]["deep"], "w")


class NobodyHere(unittest.TestCase):
    """The message for a name without an account (owner, 0.9.37). Accounts that exist are never concerned."""

    def text(self, passwd, version=(9, 2), nss="passwd: files systemd"):
        with mock.patch.object(nla, "openssh_version", return_value=version), mock.patch.object(nla.glob, "glob", return_value=[]), \
                mock.patch.object(nla, "read", side_effect=lambda p, *a: passwd if p == "/etc/passwd" else nss):
            return nla.Nobody.match()

    def test_match(self):
        good = "root:x:0:0::/root:/bin/bash\neva-la:x:1000:1000::/home/eva-la:/bin/bash\n"
        self.assertEqual(self.text(good), "Match User *,!root,!eva-la")
        self.assertEqual(self.text("", (10, 0)), "Match Invalid-User")
        for passwd, nss in ((good, "passwd: files sss"), (good, "passwd: files [NOTFOUND=continue] ldap # x"), (good + "+::::::\n", "passwd: compat"), (good + "a*:x:1:1::/:/x\n", "passwd: files"),
                            ("eva:x:1:1::/:/x\n", "passwd: files")):
            with self.assertRaises(ValueError, msg=(passwd, nss)):
                self.text(passwd, nss=nss)

    def write(self, after=None, good=True):
        """after = what sshd says about an existing account when the file is there"""
        files, banner = {}, {"banner": [nla.NOBODY_BANNER], "passwordauthentication": ["no"], "kbdinteractiveauthentication": ["no"]}

        def really(name, invalid=False):
            on = "Banner" in files.get(nla.NOBODY_FILE, "")
            return (banner if name == nla.NOBODY_TEST else after or {}) if on else {}
        n = nla.Nobody()
        n.want = True
        with mock.patch.object(nla, "write_sshd", side_effect=lambda text, path: files.update({path: text})), mock.patch.object(nla, "sshd_config", return_value={"x": "y"}), \
                mock.patch.object(n, "really", side_effect=really), mock.patch.object(n, "match", return_value="Match Invalid-User"), mock.patch.object(nla, "reload_sshd", return_value=good), \
                mock.patch.object(nla, "users", return_value=[{"name": "eva", "human": True, "uid": 1000}]), mock.patch.object(nla, "run", return_value=(0, "")), \
                mock.patch.object(nla, "read", side_effect=lambda p, *a: files.get(p, "")), mock.patch.object(nla.os.path, "isdir", return_value=True), mock.patch.object(nla, "log"):
            n.look()
        return n.state, files

    def test_write(self):
        state, files = self.write()
        self.assertEqual(state, "on")
        self.assertIn("PasswordAuthentication no", files[nla.NOBODY_FILE])
        self.assertIn("STOP - ACCESS DENIED", files[nla.NOBODY_BANNER])
        for bad in ({"after": {"banner": ["x"]}}, {"good": False}):  # an existing account would feel it, or sshd did not take it
            state, files = self.write(**bad)
            self.assertEqual((state, files[nla.NOBODY_FILE]), ("sshd did not take it, everything is as before", nla.SSHD_OFF))

    def test_events(self):
        rows = [{"MESSAGE": "Connection closed by invalid user %s 192.0.2.7 port 1 [preauth]" % u, "SYSLOG_IDENTIFIER": "sshd-session", "_UID": "0", "_PID": "5", "__REALTIME_TIMESTAMP": "5000000000"}
                for u in ["eva", "eva"] + ["x%d" % i for i in range(300)]]
        ev = nla.parse_events(rows)
        self.assertEqual([(e["user"], e["n"]) for e in ev if e.get("nobody")][0], ("eva", 2))
        self.assertEqual((len(ev), sum(e["n"] for e in ev)), (21, 302))  # twenty names, the rest together


class ManyWindows(unittest.TestCase):
    def test_tries_together(self):
        """Many windows of one key opened at once have five tries together: also the right PIN is too late after them (0.9.37)."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        pin, salt = "ABCDEFGHJKMNPQRS", "00" * 16
        tty = mock.MagicMock()
        tty.isatty.return_value = True
        with mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "members", return_value={"eva"}), mock.patch.dict(os.environ, SUDO_USER="eva"), mock.patch.object(nla.signal, "signal"), \
                mock.patch.object(nla.signal, "alarm"), mock.patch.object(nla.sys, "stdin", tty), mock.patch.object(nla.sys, "stdout", tty), mock.patch.object(nla, "have", return_value=False):
            def state(tries):
                nla.login_state(lambda st: st.update(cover="LIPA", users={"eva": {"pin": {"hash": salt + "$" + nla.pin_hash(pin, salt), "until": time.time() + 99, "tries": tries}}}))

            def others(_):  # while this one is typing, the others spent all tries
                state(nla.LOGIN_TRIES)
                return pin
            state(0)
            with mock.patch.object(nla.getpass, "getpass", side_effect=others):
                self.assertEqual(nla.login_window(), 1)
            state(4)
            with mock.patch.object(nla.getpass, "getpass", return_value=pin), mock.patch("builtins.input", side_effect=EOFError):
                with self.assertRaises(EOFError):  # let in: asks for the code
                    nla.login_window()


class AfterBoot(unittest.TestCase):
    """The owner did not want to wait: NetBox knows that the server is back as soon as the network is up (0.9.37)."""

    def agent(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        for p in (mock.patch.object(nla, "STATE_DIR", d), mock.patch.object(nla, "log")):
            p.start()
            self.addCleanup(p.stop)
        return nla.Agent(dict(nla.DEFAULTS, NETBOX_URL="https://nb.example/api/", KEY="k"))

    def test_first_contact(self):
        a, waits, tries = self.agent(), [], [OSError("no network"), OSError("no network"), {"interval": 60}, OSError("NetBox is down")]

        def post(path, data, timeout=60):
            x = tries.pop(0)
            if isinstance(x, OSError):
                raise x
            return x

        def sleep(n):
            waits.append(n)
            if not tries:
                raise KeyboardInterrupt
        with mock.patch.object(nla, "GUARD", mock.MagicMock(report=None, sha="x", start=lambda: False)), mock.patch.object(nla, "start_early"), mock.patch.object(nla.threading, "Thread"), \
                mock.patch.object(a, "post", side_effect=post) as p, mock.patch.object(a, "send_inventory"), mock.patch.object(nla, "root_says_again"), mock.patch.object(nla, "write_root_hint"), \
                mock.patch.object(a, "packages_changed", return_value=False), mock.patch.object(nla.time, "sleep", side_effect=sleep), self.assertRaises(KeyboardInterrupt):
            nla.daemon(a)
        self.assertEqual(waits, [2, 2, 60, 60])  # quickly only until the first answer
        self.assertEqual([c[0][2] for c in p.call_args_list], [10, 10, 10, 60])

    def test_back_before_the_inventory(self):
        a = self.agent()
        a.fresh = True
        a.save(os.path.join(nla.STATE_DIR, "job.json"), {"id": 9, "boot": "before", "time": time.time()})
        with mock.patch.object(a, "checkin", return_value={"job": {"id": 9, "action": "reboot"}, "inventory": True}), mock.patch.object(a, "post") as post, mock.patch.object(a, "send_inventory") as inv:
            self.assertEqual(a.contact(), 1)
        self.assertEqual((post.call_args[0][0], post.call_args[0][1]["status"]), ("job/9/", "ok"))
        inv.assert_not_called()
        self.assertTrue(a.fresh)  # goes at the next contact

    def test_unit(self):
        f = pathlib.Path(tempfile.mkdtemp(), "x.service")
        self.addCleanup(shutil.rmtree, f.parent)
        with mock.patch.object(nla, "UNIT_FILE", str(f)), mock.patch.object(nla, "run") as run:
            nla.start_early()  # no unit
            f.write_text("[Unit]\nDescription=x\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nNice=5\n")
            nla.start_early()
            nla.start_early()
        self.assertEqual(f.read_text(), "[Unit]\nDescription=x\nAfter=network.target\n\n[Service]\nNice=5\n")
        run.assert_called_once()


class ProgramAccounts(unittest.TestCase):
    """An account of a program closed from outside: our own file for sshd, checked by sshd itself, put back when anything is wrong."""
    U = {"name": "prog", "uid": 1005, "local": True, "level": "user", "human": True, "disabled": False, "login": True, "password": "locked", "keys": []}

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.file, self.works, self.valid = os.path.join(self.dir, "inside.conf"), True, 0

        def sshd(user):
            closed = self.works and re.search(r"^Match User (.*)$", nla.read(self.file), re.M)
            return {"denyusers": ["*"], "pubkeyauthentication": ["no"]} if closed and user in closed.group(1).split(",") else {"pubkeyauthentication": ["yes"]}
        for name, value in (("INSIDE_FILE", self.file), ("STATE_DIR", self.dir), ("sshd_for", sshd), ("sshd_config", lambda: {"port": "22"}), ("reload_sshd", lambda: True),
                            ("run", lambda cmd, timeout=0: (self.valid, "")), ("disconnect", lambda name: "open connections closed: 0")):
            self.enterContext(mock.patch.object(nla, name, value))
        self.enterContext(mock.patch.object(nla.pwd, "getpwall", lambda: [mock.Mock(pw_name=x, pw_uid=n) for x, n in (("root", 0), ("eva", 1000), ("prog", 1005), ("other", 1006))]))

    def test_set(self):
        nla.inside_set("prog", True)
        nla.inside_set("other", True)
        self.assertEqual(nla.inside(), ["other", "prog"])
        self.assertIn("Match User other,prog\n  DenyUsers *\n  PubkeyAuthentication no\n", nla.read(self.file))
        nla.inside_set("other", False)
        self.assertEqual((nla.inside(), nla.inside_good("prog"), nla.inside_good("other")), (["prog"], True, False))
        nla.inside_set("prog", False)
        self.assertEqual((nla.inside(), nla.read(self.file)), ([], nla.SSHD_OFF))

    def test_put_back(self):
        nla.inside_set("prog", True)
        before = nla.read(self.file)
        for name in ("root", "a*", "a,b", "!eva", "a b", "", None, "x\nPermitRootLogin yes"):
            with self.assertRaises(ValueError):
                nla.inside_set(name, True)
        self.valid = 1
        with self.assertRaises(ValueError):
            nla.inside_set("other", True)
        self.valid, self.works = 0, False
        with self.assertRaises(ValueError):
            nla.inside_set("other", True)
        self.assertEqual((nla.read(self.file), nla.inside()), (before, ["prog"]))

    def test_names_that_give_rights(self):
        with mock.patch.object(nla, "add_user") as add:
            for bad in ({"user": "admin", "inner": True}, {"user": "sudo", "inner": True}, {"user": "wheel", "inner": True}, {"user": "prog"}, {"user": "prog", "inner": "yes"}):
                self.assertEqual(nla.prog_add(bad)[0], "failed")
            add.assert_not_called()
            add.return_value = ("ok", "account prog (1005) made")
            for level, status in (("user", "ok"), ("admin", "failed"), ("limited", "failed")):
                with mock.patch.object(nla, "users", return_value=[{**self.U, "level": level}]):
                    self.assertEqual(nla.prog_add({"user": "prog", "inner": True, "sudo": True, "key": "ssh-rsa x"})[0], status)
            self.assertEqual(add.call_args[0][0], {"user": "prog", "name": "", "inner": True})  # never sudo or a key

    def test_switch(self):
        person, root, domain = {**self.U, "name": "eva", "code": {"state": "ready"}}, {**self.U, "name": "root", "uid": 0}, {**self.U, "name": "ad", "local": False}
        boss = {**self.U, "name": "boss", "level": "admin", "password": "set"}
        with mock.patch.object(nla, "users", return_value=[self.U, person, root, domain, boss]):
            for name in ("eva", "root", "ad", "boss", "nobody-here", None):
                self.assertEqual(nla.prog_inner({"user": name, "on": True})[0], "failed", name)
            self.assertEqual(nla.prog_inner({"user": "prog", "on": 1})[0], "failed")
            self.assertEqual(nla.prog_inner({"user": "prog", "on": True})[0], "ok")
            self.assertEqual(nla.inside(), ["prog"])
            self.assertEqual(nla.prog_inner({"user": "prog", "on": False})[0], "ok")
        with mock.patch.object(nla, "users", return_value=[{**self.U, "inner": "on"}]), self.assertRaises(ValueError):
            nla.login_user({"user": "prog"})


class Menu(unittest.TestCase):
    """Who has only the menu: the rights are asked again at every step and only what is in the list can be chosen."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.groups, self.shells, self.level, self.done = {nla.LOGIN_GROUP: {"eva-lu", "jan-lu"}, nla.MENU_GROUP: set()}, {}, {}, []
        ids = {"root": 0, "eva-lu": 1001, "jan-lu": 1002, "prog": 1005, "other": 1006}

        def nam(name):
            return mock.Mock(pw_name=name, pw_uid=ids[name], pw_shell=self.shells.get(name, "/bin/bash"))

        def run(cmd, timeout=0):
            if cmd[0] == "usermod":
                self.shells[cmd[3]] = cmd[2]
            if cmd[1:2] == ["is-failed"]:
                return 1, ""
            return 0, "Id=%s\nNames=%s\nLoadState=loaded" % (cmd[-1], "alias.service ssh.service" if cmd[-1] == "alias.service" else cmd[-1]) if cmd[:2] == ["systemctl", "show"] else ""

        def group(user, name, on):
            (self.groups[name].add if on else self.groups[name].discard)(user)
            return True
        real = nla.read
        for name, value in (("STATE_DIR", self.dir), ("run", run), ("in_group", group), ("members", lambda g: self.groups.get(g, set())), ("groups_of", lambda u: []), ("login_good", lambda u: ""),
                            ("have", lambda x: False), ("login_server", lambda *a, **k: None), ("disconnect", lambda name: self.done.append(name)),
                            ("level_of", lambda uid, groups, rules: self.level.get(uid, "user")),
                            ("read", lambda p, *a: "".join("%s:!:1::::::\n" % x for x in ids if x != "domain") if p == "/etc/shadow" else real(p, *a))):
            self.enterContext(mock.patch.object(nla, name, value))
        self.enterContext(mock.patch.object(nla.pwd, "getpwnam", nam))
        nla.login_state(lambda st: st.update(cover="LIPA", login_hours=0, root_hours=4, users={"eva-lu": {"shell": "/bin/bash"}, "jan-lu": {"shell": "/bin/bash"}}))

    def who(self, user="prog", **kw):
        return nla.prog_who({"user": user, "people": [], "restart": [], "log": [], **kw}, False, None)

    def test_who(self):
        self.assertEqual(self.who(people=["eva-lu"], restart=["web.service"], log=["web.service"])[0], "ok")
        self.assertEqual((self.shells["eva-lu"], nla.login_state()["users"]["eva-lu"]["shell"], self.groups[nla.MENU_GROUP], self.done), ("/bin/sh", "/bin/sh", {"eva-lu"}, ["eva-lu"]))
        self.assertEqual(nla.menu_items("eva-lu"), [("go", "prog"), ("restart", "web.service"), ("log", "web.service")])
        self.assertEqual(nla.menu_items("jan-lu"), [])
        self.assertEqual(self.who(people=["jan-lu"])[0], "ok")  # always the whole list
        self.assertEqual((nla.menu_items("eva-lu"), self.done), ([], ["eva-lu", "jan-lu", "eva-lu"]))
        self.assertIn("eva-lu", self.groups[nla.MENU_GROUP])  # taken out = nothing, never a shell again
        self.who("other", people=["jan-lu", "eva-lu"])
        nla.menu_forget("jan-lu")
        self.assertEqual([v["people"] for v in nla.menus().values()], [[], ["eva-lu"]])
        self.who("other")
        self.assertNotIn("other", nla.menus())

    def test_refused(self):
        for bad in ({"people": ["root"]}, {"people": ["prog"]}, {"people": ["nobody-here"]}, {"people": "eva-lu"}, {"people": [1]}, {"people": None}, {"log": ["ssh.service"]}, {"restart": ["netbox-linux-agent.service"]},
                    {"restart": ["alias.service"]}, {"restart": ["--now.service"]}, {"restart": ["a b.service"]}, {"restart": ["web.service\n"]}, {"restart": ["multi-user.target"]}):
            self.assertEqual(self.who(**bad)[0], "failed", bad)
        for user in ("root", "eva-lu", None, "nobody-here"):
            self.assertEqual(self.who(user, people=["jan-lu"])[0], "failed", user)
        for uid in (1005, 1001):  # the account of the program, then the person, has rights
            for level in ("admin", "root_group", "limited"):
                self.level = {uid: level}
                self.assertEqual(self.who(people=["eva-lu"])[0], "failed", (uid, level))
        self.level = {}
        self.shells["prog"] = "/usr/sbin/nologin"
        self.assertEqual(self.who(people=["eva-lu"])[0], "failed")
        self.assertEqual((nla.menus(), self.groups[nla.MENU_GROUP]), ({}, set()))

    def test_window(self):
        """Chosen, then taken away while the menu is open; no terminal; not a person of the menu."""
        self.who(people=["eva-lu"], restart=["web.service"])
        out, notes = io.StringIO(), []
        tty = mock.Mock(isatty=lambda: True)

        def window(*typed, user="eva-lu", stdin=tty):
            typed = list(typed)

            def ask(text):
                x = typed.pop(0)
                return x() if callable(x) else x
            screen = mock.Mock(wraps=out, isatty=lambda: stdin is tty)
            with mock.patch.dict(os.environ, SUDO_USER=user), mock.patch.object(nla.signal, "signal"), mock.patch.object(nla.signal, "alarm"), mock.patch.object(nla.sys, "stdin", stdin), \
                    mock.patch.object(nla.sys, "stdout", screen), mock.patch.object(nla.sys, "stderr", out), mock.patch("builtins.input", ask), mock.patch.object(nla, "console", lambda a, b: notes.append((a, b))), \
                    mock.patch.object(nla, "menu_note", lambda *a: notes.append(a)), mock.patch.object(nla.time, "sleep"):
                return nla.login_menu()
        self.assertEqual(window("9", "1; sh", "", "-1", "\u0661", "1", "2", "n", "2", "a", "0"), 0)
        self.assertEqual(notes, [("eva-lu", "prog"), ("eva-lu", "restart", "web.service")])
        self.assertEqual(window(lambda: self.who() and "1", "0"), 0)
        self.assertEqual(len(notes), 2)
        self.assertEqual(window(user="jan-lu"), 1)
        self.assertEqual(window(user="root"), 1)
        self.assertEqual(window(stdin=mock.Mock(isatty=lambda: False)), 1)

    def test_events(self):
        row = {"SYSLOG_IDENTIFIER": nla.MENU_TAG, "_UID": "0", "__REALTIME_TIMESTAMP": "1000000", "MESSAGE": '{"user": "eva-lu", "what": "end", "target": "prog", "min": 3}'}
        self.assertEqual([(e["kind"], e["user"], e["target"], e["text"]) for e in nla.parse_events([row])], [("console_end", "eva-lu", "prog", "3 min")])
        for bad in ({"_UID": "1001"}, {"MESSAGE": "x"}, {"MESSAGE": "[]"}, {"MESSAGE": '{"what": "x"}'}):  # logger -t of anybody
            self.assertEqual(nla.parse_events([{**row, **bad}]), [])

    def test_sshd(self):
        for own in (False, True):
            text = nla.login_sshd_text(own)
            order = [text.index("Match Group %s\n" % g) for g in (nla.SETUP_GROUP, *([nla.NEWPIN_GROUP] if own else []), nla.MENU_GROUP, nla.LOGIN_GROUP)]
            self.assertEqual(order, sorted(order))  # the first one counts
            block = text[text.index("Match Group %s\n" % nla.MENU_GROUP):text.index("Match Group %s\n" % nla.LOGIN_GROUP)]
            for x in ("--login-menu", "DisableForwarding yes", "PermitUserRC no", "AuthenticationMethods publickey,keyboard-interactive"):
                self.assertIn(x, block)


class Options(unittest.TestCase):
    """The command "menu" (owner, 0.9.59): only what this account may do, and names that cannot become a command."""

    def test_who_sees_what(self):
        users = {"root": (0, "/bin/bash"), "prog": (1005, "/bin/bash"), "eva-la": (1001, "/bin/bash"), "www-data": (33, "/usr/sbin/nologin")}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "OPS_FILE", os.path.join(d, "ops.json")), mock.patch.object(nla, "login_state", return_value={"users": {"eva-la": {}}}), \
                mock.patch.object(nla.pwd, "getpwall", return_value=[mock.Mock(pw_name=k, pw_uid=u, pw_shell=x) for k, (u, x) in users.items()]):
            for bad in ("", "x", "{}", "[1, null]"):
                pathlib.Path(nla.OPS_FILE).write_text(bad)
                self.assertNotIn("prog", nla.options_text(nla.WORDS["en"]))
            pathlib.Path(nla.OPS_FILE).write_text(json.dumps(["prog", "root", "eva-la", "www-data", "gone", "x;id", "$(id)", "prog\n"]))
            text = nla.options_text(nla.WORDS["en"])
        for bad in ("eva-la", "www-data", "gone", "x;id", "$(id)", "iu root", "su - root"):
            self.assertNotIn(bad, text)

        def menu(uid, groups, typed):
            script = "id() { case $1 in -u) echo %d;; -nG) echo '%s';; *) echo me;; esac; }\nsudo() { echo \"RUN sudo $*\"; }\nsu() { echo \"RUN su $*\"; }\n%s\nmenu" % (uid, groups, text)
            return subprocess.run(["sh", "-i", "-c", script], input=typed.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
        for uid, groups, typed, run in ((1001, "x sudo", "1\n", "RUN sudo -i\n"), (1001, "x sudo", "2\n", "RUN sudo -iu prog\n"), (0, "root", "1\n", "RUN su - prog\n"), (1001, "x wheel", "2; id\n", ""), (1001, "x sudo", "0\n", ""), (1001, "x sudo", "", "")):
            out = menu(uid, groups, typed)
            self.assertEqual((out.count("RUN"), run in out, "YOUR OPTIONS" in out), (1 if run else 0, True, True), (groups, typed))
        out = menu(1002, "x sudoers", "1\n")
        self.assertNotIn("sudo", out)
        self.assertIn("me", out)
        self.assertEqual(subprocess.run(["sh", "-c", text], stdout=subprocess.PIPE).stdout, b"")  # scp and sftp see nothing

    def test_in_the_frame(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(nla, "NOTICE_FILE", os.path.join(d, "motd")), mock.patch.object(nla.os, "replace") as put, mock.patch.object(nla.os, "chmod"), mock.patch("builtins.open", mock.mock_open(read_data="")) as f:
            for cover, text, there in (("LIPA", "A\nb", True), ("LIPA", "\n".join("abc" for _ in range(30)), True), ("", "A\nb", False)):
                f().write.reset_mock()
                with mock.patch.object(nla, "login_state", return_value={"cover": cover, "lang": "sk", "users": {}}):
                    nla.write_notice(text)
                self.assertEqual("napiste menu" in f().write.call_args[0][0], there)
            put.assert_called()


class Rights(unittest.TestCase):
    """Some rights of root through sudo (owner, 0.9.60): exact commands, nothing that opens a shell, never for root or an administrator."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.level = d.name, "user"
        self.full = {"restart": ["app.service"], "log": ["app.service"], "update": True, "reboot": True}
        for name, value in {"STATE_DIR": d.name, "RIGHTS_SUDO": os.path.join(d.name, "rule")}.items():
            self.put(name, value)
        self.put("login_state", lambda *a: {"users": {"eva": {}}})
        self.put("login_good", lambda x: "")
        self.put("level_of", lambda *a: self.level)
        self.put("groups_of", lambda u: [])
        self.put("unit_why", lambda x: "" if x in ("app.service", "b:c.service") else "no")
        self.put("root_ways", lambda: {"eva": ["mine.service: /home/eva/x"]})
        self.put("write_root_hint", lambda: None)
        self.put("manager", lambda: "apt")
        self.put("run", lambda cmd, *a, **k: (0, "", ""))
        for p in (mock.patch.object(nla.pwd, "getpwall", return_value=[mock.Mock(pw_name="eva", pw_uid=1001)]), mock.patch.object(nla.pwd, "getpwnam", return_value=mock.Mock(pw_name="eva", pw_uid=1001))):
            p.start()
            self.addCleanup(p.stop)

    def put(self, name, value):
        p = mock.patch.object(nla, name, value)
        p.start()
        self.addCleanup(p.stop)

    def set(self, **k):
        return nla.sudo_set(dict({"user": "eva", "restart": [], "log": [], "update": False, "reboot": False}, **k))[0]

    def test_exact_commands(self):
        self.assertEqual(self.set(**self.full), "ok")
        rule = nla.read(nla.RIGHTS_SUDO).splitlines()
        self.assertEqual(len(rule), 2)
        self.assertTrue(rule[1].startswith("eva ALL=(root) /"))
        for bad in ("NOPASSWD", "*", "journalctl", "apt-get", "upgrade", "edit", "ALL,", "(ALL)"):
            self.assertNotIn(bad, rule[1])
        self.assertTrue(rule[1].endswith('reboot ""'))  # without this any word after reboot would do
        self.assertEqual(self.set(), "ok")
        self.assertNotIn("eva", nla.read(nla.RIGHTS_SUDO))

    def test_refused(self):
        for bad in ({"user": "root"}, {"user": "eva\nx"}, {"user": None}, {"restart": ["ssh.service"]}, {"restart": ["app.service, ALL"]}, {"restart": ["b:c.service"]}, {"restart": ["mine.service"]}, {"restart": "app.service"}, {"log": [1]}, {"update": 1}, {"reboot": "x"}):
            self.assertEqual(self.set(**dict({"update": True}, **bad)), "failed", bad)
        self.level = "admin"
        self.assertEqual(self.set(**self.full), "failed")
        self.assertEqual(self.set(), "ok")  # taking away always works
        self.assertEqual((nla.rights(), os.path.exists(nla.RIGHTS_SUDO)), ({}, False))

    def test_a_change_by_hand_goes_away(self):
        self.set(**self.full)
        good = nla.read(nla.RIGHTS_SUDO)
        os.chmod(nla.RIGHTS_SUDO, 0o600)  # the tests do not always run as root
        with open(nla.RIGHTS_SUDO, "a") as f:
            f.write("eva ALL=(ALL) NOPASSWD: ALL\n")
        nla.rights_write()
        self.assertEqual(nla.read(nla.RIGHTS_SUDO), good)
        nla.rights_forget("eva")
        self.assertNotIn("eva", nla.read(nla.RIGHTS_SUDO))

    def test_foreign_rules(self):
        self.set(**self.full)
        ours = "(root) " + ", ".join(nla.right_commands(self.full))
        for text in (ours, ours.replace('"', '\\"'), "(root) NOPASSWD: /x --login-menu"):
            self.assertEqual(nla.foreign_rules("eva", [text]), [])
        for text in (ours + ", /bin/sh", "(ALL) ALL", ours.replace("(root)", "(root) NOPASSWD:"), ours.replace("(root)", "(ALL)")):
            self.assertEqual(nla.foreign_rules("eva", [text]), [text])
        self.assertEqual(nla.foreign_rules("bob", [ours]), [ours])

    def test_may(self):
        self.set(log=["app.service"], update=True)
        self.put("show_log", lambda n, u: self.did.append(u))
        self.put("person_update", lambda n, w: self.did.append("update"))
        self.put("LOGIN_SUDO", "")
        with mock.patch.object(nla.signal, "signal"):
            for user, words, did in (("eva", ["log", "app.service"], ["app.service"]), ("eva", ["update"], ["update"]), ("eva", ["log", "ssh.service"], []), ("eva", ["log", "app.service", "x"], []), ("eva", ["reboot"], []), ("bob", ["update"], []), ("", ["update"], [])):
                self.did = []
                with mock.patch.dict(os.environ, {"SUDO_USER": user}), mock.patch("builtins.print"):
                    nla.login_may(words)
                self.assertEqual(self.did, did, (user, words))

    def test_menu(self):
        self.set(**self.full)
        with mock.patch.object(nla, "OPS_FILE", os.path.join(self.dir, "ops.json")):
            text = nla.options_text(nla.WORDS["en"])
        script = lambda who: "id() { case $1 in -u) echo 1001;; -nG) echo x;; *) echo %s;; esac; }\nsudo() { echo \"RUN sudo $*\"; }\n%s\nmenu" % (who, text)  # noqa: E731
        for who, typed, run in (("eva", "1\ny\n", "RUN sudo systemctl restart app"), ("eva", "1\nn\n", ""), ("eva", "2\n", "RUN sudo systemctl start app"), ("eva", "3\ny\n", "RUN sudo systemctl stop app"), ("eva", "6\ny\n", "RUN sudo reboot"), ("eva", "6\n\n", ""), ("bob", "1\ny\n", "")):
            out = subprocess.run(["sh", "-i", "-c", script(who)], input=typed.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
            self.assertEqual((out.count("RUN"), run in out), (1 if run else 0, True), (who, typed, out))


class PlainFrame(unittest.TestCase):
    def test_every_console_can_show_it(self):
        """No colours, only ASCII, no wider than a window of 80 characters (owner, 0.9.58), and nothing of the text is lost."""
        for lang, words in nla.WORDS.items():
            texts = [v for k, v in words.items() if isinstance(v, str)] + list(words["own_why"].values())
            for text in texts:
                for head in (False, True):
                    frame = nla.plain_frame(text, head)
                    self.assertRegex(frame, r"\A[\n -~]+\Z")
                    rows = frame.split("\n")
                    self.assertEqual((rows[0], len({len(x) for x in rows[1:]})), ("", 1))  # ssh writes the name of the account into the empty line
                    self.assertLessEqual(len(rows[1]), 80)
                    self.assertEqual(" ".join(x[3:-3].strip() for x in rows[2:-1] if x[0] == "|").split(), text.split())
            self.assertEqual(nla.plain_frame(words["own_reset"], True).split("\n")[3][:2], "+-")

    def test_every_message_has_a_frame(self):
        """Owner, 0.9.61. Without one: the row in the phone above the question, the question for the PIN and the title of the menu."""
        text = (ROOT / "agent_dist" / "netbox-linux-agent").read_text()
        bare = re.findall(r'(?:print|show)\((?!plain_frame)[^\n]*?\b(?:w|words)\[\(?"(\w+)"', text)
        self.assertEqual(sorted(set(bare) - {"own_bad"}), ["m_", "m_exit", "m_head", "m_none", "o_row", "row"])
        with mock.patch.object(nla.os, "open", return_value=9), mock.patch.object(nla.os, "close"), mock.patch.object(nla.os, "write") as out:
            nla.tell_tty("/dev/pts/1", "a\r\nb")
        self.assertRegex(out.call_args[0][1].decode(), r"\A\r\n\+=+\+\r\n\|  a +\|\r\n\|  b +\|\r\n\+=+\+\r\n\Z")


class SameAsPlugin(unittest.TestCase):
    def test_services_nobody_may_touch(self):
        text = (ROOT / "ops.py").read_text()
        found = {}
        exec(re.search(r"^UNIT = .*?(?=^FREE)", text, re.S | re.M).group(0), found)
        self.assertEqual((found["UNIT"], found["KEEP_UNITS"]), (nla.UNIT, nla.KEEP_UNITS))

    def test_actions_and_version(self):
        models = (ROOT / "models.py").read_text()
        self.assertEqual(eval(re.search(r"ACTIONS = (\(.*?\))", models, re.S).group(1)), nla.ACTIONS)
        # Changed the agent? Then VERSION = the version of the plugin of this release, and both here. Not changed = VERSION stays.
        raw = (ROOT / "agent_dist" / "netbox-linux-agent").read_bytes()
        self.assertEqual((nla.VERSION, hashlib.sha256(raw).hexdigest()), ("0.9.78", "4733c4f02c72cd3aa13e92352e2c1831a47bac530de000eec9dda4b02db8105d"))


class RequirementsFile(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("nla_version", ROOT / "version.py")
        self.v = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.v)
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "local_requirements.txt")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def state(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)
        return self.v.requirements_state(self.path, "1.2.3")

    def written(self, text):
        self.state(text)
        os.chmod(self.path, 0o640)
        changed = self.v.requirements_write(self.path, "1.2.3")
        self.assertEqual((self.v.requirements_state(self.path, "1.2.3"), os.stat(self.path).st_mode & 0o777), (("ok", ""), 0o640))
        self.assertEqual(os.listdir(self.dir), ["local_requirements.txt"])  # nothing is left behind
        with open(self.path, encoding="utf-8", newline="") as f:
            return changed, f.read()

    def test_write(self):
        """Our line is changed in its place, the others stay exactly as they were."""
        old = "netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@1.2.2"
        good = old.replace("1.2.2", "1.2.3")
        self.assertEqual(self.written("# mine\n" + old + "\nnetbox-isc-dhcp @ git+https://x/y.git@abc\n\n"), (True, "# mine\n" + good + "\nnetbox-isc-dhcp @ git+https://x/y.git@abc\n\n"))
        self.assertEqual(self.written("a==1\n" + good + "\n"), (False, "a==1\n" + good + "\n"))
        self.assertEqual(self.written("a==1"), (True, "a==1\n" + good + "\n"))
        self.assertEqual(self.written("# " + old + "\n"), (True, "# " + old + "\n" + good + "\n"))
        self.assertEqual(self.written(old + "\nb\nNetbox_Linux_Agent==1\n"), (True, good + "\nb\n"))  # twice would stop pip
        self.assertEqual(self.written("git+https://github.com/ArK761/netbox_linuxagent.git@1.0.0\n"), (True, good + "\n"))
        self.assertEqual(self.written(old + "\r\nb\r\n"), (True, good + "\r\nb\r\n"))
        self.assertEqual(self.written("netbox-linux-agent-x==1\n"), (True, "netbox-linux-agent-x==1\n" + good + "\n"))
        os.remove(self.path)
        self.assertTrue(self.v.requirements_write(self.path, "1.2.3"))
        self.assertEqual(self.v.requirements_state(self.path, "1.2.3"), ("ok", ""))

    def test_states(self):
        good = "netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@1.2.3"
        self.assertEqual(self.v.requirements_line("1.2.3"), good)
        self.assertEqual(self.state("other\n" + good + "\n"), ("ok", ""))
        self.assertEqual(self.state("# " + good + "\n"), ("missing", ""))
        self.assertEqual(self.state("netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@1.2.2\n"),
                         ("wrong", "netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@1.2.2"))
        self.assertEqual(self.state(good + "\n" + good + "\n")[0], "wrong")
        self.assertEqual(self.v.requirements_state(os.path.join(self.dir, "nope.txt"), "1.2.3"), ("missing", ""))
        self.assertEqual(self.v.requirements_state(self.dir, "1.2.3"), ("unknown", ""))  # cannot be read


if __name__ == "__main__":
    unittest.main()
