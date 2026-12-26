# NetBox Linux Agent: project notes (read first)

Owner: ArK761 (Slovak; answer in Slovak, short; when guiding, ONE step at a time). NetBox Community 4.7.7. Sister plugin: ArK761/NetBox_ISC-DHCP.

- Goal: see in NetBox what is on every Linux server (packages, available updates, software such as /opt/netbox, users + rights) and update it from there.
- Agent = `netbox_linux_agent/agent_dist/netbox-linux-agent`, one Python 3.6+ file, stdlib only, root, outbound only. Keep it 3.6 compatible.
- Agent API: `/api/plugins/linux-agent/agent/` checkin, inventory, self, job/<id>. Headers `Authorization: Token <key>` (like ISC DHCP; the owner runs NetBox_UserPIN, which refuses every anonymous /api/ request without it), `X-Agent-Machine`. Test releases together with NetBox_UserPIN.
- ENROLLMENT (owner's final decision, do not change): clean install command WITHOUT any token, no form, no certificate options -> agent appears in NetBox (enroll/, Server.status pending, temporary random key) -> admin clicks Potvrdiť -> NetBox makes a UNIQUE token (next_key) -> the agent downloads it at the next check-in and uses it (then only key_hash stays), bound to the machine. Rotation = the same way. Do not add things he did not ask for.
- SAFETY (owner): the agent must never delete directories or anything outside its own .new file, no rm / rmtree / shell; the installer deletes only its 3 named files; apt always --no-remove, the only exception is dist_upgrade (owner asked for it): dist_check shows what would be removed, the admin approves, the agent simulates again and removes only approved packages. tests/test_agent.py Safety guards it, never weaken it.
- Link to NetBox (owner: must be automatic): services.link_to_netbox after every inventory, by name, else by IP, one clear match only, never changes an existing link.
- Reboot (owner): the button exists ONLY when the server needs a reboot, never a plain reboot button; the agent checks it again itself. After its start the agent always sends a full inventory, so a manual reboot is seen at once. Debian does not flag a new kernel, newer_kernel() does.
- The reboot job stays running until the agent is back after a new boot (boot_id), meanwhile "Reštartuje sa…" and no other job.
- Users: EVERY account is shown, hidden are only those known to be made by the system or a package (system_accounts()) and without a login shell. Unknown = shown (librenms on a poller has nologin and a low UID). Plus domain users found by their home directory.
- The agent can be newer than the plugin (owner): "Skontrolovať novú verziu agenta" (agent_file.py) downloads only the agent file of the latest release, checks it and offers it; nothing is sent without a click. MIN_PLUGIN in the agent = the oldest plugin it works with: raise it ONLY when the agent needs a change in the plugin, then the owner must update the plugin. Releases always bump all versions; say to the owner whether the plugin update is needed.
- apt-mark hold: such a package is never offered, counted or updated, only shown as held (Package.held). Shown = exactly apt-mark showhold, also a held package that is not installed (version "").
- update_agent: agent downloads self/, checks sha256, runs the new file with --check, then replaces itself and re-execs. An agent older than the plugin is marked in the list: bump the agent VERSION together with version.py.
- ACTIONS are a fixed list in the agent AND in models.Job (a test compares them). Never add an action that runs a command text from NetBox.
- NetBox offers an active job at every check-in until it has the result; the agent saves the job first, so nothing runs twice.
- Data from agents is untrusted: goes through `services.clean_inventory`, templates never use `safe`.
- Texts: `{% t "sk" "en" %}` / `t("sk", "en")`, Slovak default.
- Migrations are committed, depend on old fixed names (never `__latest__`), never makemigrations on the server.
- Release: bump `version.py` AND `VERSION` in the agent and run both test suites. The agent command in NetBox uses the installed commit; bump the version in README too. Release: ALWAYS make it yourself with every finished version (standing order of the owner, do not ask), a new version number, or the current release updated in place when he says so (the workflow moves the tag): rewrite docs/RELEASE.md (first line "# <version>") and push to main; .github/workflows/release.yml creates the tag + release (approved by the owner; cloud sessions cannot do it directly).
- Not done yet: reboot from NetBox, apk / zypper / pacman.
- INSTALL / UPGRADE INSTRUCTIONS (owner's fixed form, ALWAYS with every release): ONE command (pip + migrate + restart) with the version tag, and ALWAYS remind him to update the line in `/opt/netbox/local_requirements.txt`:
  `sudo bash -c 'source /opt/netbox/venv/bin/activate && pip install --upgrade --force-reinstall --no-deps "git+https://github.com/ArK761/Netbox_LinuxAgent.git@<VERSION>" && cd /opt/netbox/netbox && python manage.py migrate netbox_linux_agent && systemctl restart netbox netbox-rq'`
  `netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@<VERSION>`
  First install only: `"netbox_linux_agent"` must be in PLUGINS before the command (migrate needs it).
