"""The agent guards its own file (0.9.37): somebody changed it, it puts the right one back and says so. NetBox does not only believe it:
it remembers the fingerprints of the agents it gave to a server and compares at every contact. Nobody is disconnected (owner).
Who is a full root on the server can make the agent say anything, this finds a changed file and no clever root."""
from django.utils import timezone

from . import audit, mailer
from .i18n import stamp, t
from .models import Server, version_of
from .services import _i, _s, _strs

KEEP = 5


def given(server, sha):
    """This agent went to the server from here."""
    if sha not in server.agent_shas:
        server.agent_shas = [*server.agent_shas, sha][-KEEP:]
        Server.objects.filter(pk=server.pk).update(agent_shas=server.agent_shas)


def check(server, data):
    """At every contact."""
    from .agent_file import agent_script

    sha, report = _s(data.get("sha256"), 64), data.get("guard") if isinstance(data.get("guard"), dict) else None
    if not sha and version_of(str(data.get("version", ""))) < (0, 9, 37):
        return  # an older agent does not know it
    right = sha in server.agent_shas or sha == agent_script()[1]
    if right:
        given(server, sha)
    old = server.agent_alarm
    if right and not report:
        if old and not old["back"]:  # updated from here meanwhile
            Server.objects.filter(pk=server.pk).update(agent_alarm={**old, "back": True})
        return
    if not right and not report and old and not old["back"]:
        return  # said already, it goes on
    who, what = _strs((report or {}).get("who"), 20, 130), _s((report or {}).get("what"), 60)
    alarm = {"at": timezone.now().isoformat(), "who": who, "back": right}
    Server.objects.filter(pk=server.pk).update(agent_alarm=alarm)
    n = max(1, _i((report or {}).get("n")))
    here = f"{t('prihlásení vtedy', 'logged in at that time')}: {', '.join(who) or '—'}"
    state = t("správny je späť", "the right one is back") if right else t("NEOPRAVENÉ, na serveri beží iný agent", "NOT REPAIRED, another agent runs on the server")
    audit.log("seen_agent_changed", server, detail=f"{what} {n}× · {state} · {here}".strip(), ok=False)
    if not old:  # one mail, until somebody closes it
        tell(server, state, here)


def tell(server, state, here):
    from .backups import mail_people

    title = t(f"niekto zmenil súbor agenta na serveri {server.name}", f"somebody changed the file of the agent on the server {server.name}")
    text = "\n".join((f"{title}.", "", f"{t('Kedy', 'When')}: {stamp(timezone.now())}", f"{t('Stav', 'State')}: {state}", here, "",
                      t("Nikto nebol odpojený. Pozri Audit servera v NetBoxe a zisti, kto to bol.", "Nobody was disconnected. See the Audit of the server in NetBox and find out who it was."), ""))
    for u in mail_people():
        try:
            mailer.send(u.email, f"Linux Agent: {title}", text, server=server)
        except mailer.MailError as e:
            audit.log("code_mail_failed", server, detail=str(e), ok=False)
            break
