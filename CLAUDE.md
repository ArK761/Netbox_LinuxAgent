# NetBox Linux Agent: project notes (read first)

Owner: ArK761 (Slovak; answer in Slovak, short; when guiding, ONE step at a time). NetBox Community 4.7.7. Sister plugin: ArK761/NetBox_ISC-DHCP.

- Goal: see in NetBox what is on every Linux server (packages, available updates, software such as /opt/netbox, users + rights) and update it from there.
- Agent = `netbox_linux_agent/agent_dist/netbox-linux-agent`, one Python 3.6+ file, stdlib only, root, outbound only. Keep it 3.6 compatible.
- Agent API: `/api/plugins/linux-agent/agent/` checkin, inventory, job/<id>. Header `X-Agent-Key`, one key per server, made by the AGENT, only its sha256 is stored.
- Enrollment like Wazuh (owner): install command (same for all, with Settings.enroll_token) -> enroll/ -> Server.status pending -> admin approves (check code = first 16 hex of the key hash) -> data. Not approved = 403 + reason.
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
