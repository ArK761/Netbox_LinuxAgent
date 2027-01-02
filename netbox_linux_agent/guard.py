"""The agent guards its own file (0.9.37): somebody changed it, it puts the right one back and says so. NetBox does not only believe it: it compares
the fingerprint at every contact. Right is only the last agent NetBox gave to the server (owner, 0.9.78); the one before it only until the new one was
seen running there, so an update that fails is no alarm. While another agent runs there, nothing is saved from it and nothing is sent but the right
agent, by itself. Nobody is disconnected (owner). Who is a full root on the server can make the agent say anything, this finds a changed file and no clever root."""
from datetime import timedelta

from django.utils import timezone

from . import audit, mailer, snapshot
from .i18n import stamp, t
from .models import Job, Server, version_of
from .services import _i, _s, _strs

KEEP = 5


def given(server, sha):
    """This agent went to the server from here."""
    if server.agent_shas[-1:] != [sha]:
        server.agent_shas = [*(x for x in server.agent_shas if x != sha), sha][-KEEP:]
        Server.objects.filter(pk=server.pk).update(agent_shas=server.agent_shas)


def running(server, sha):
    """The right agent runs there: everything older is not right any more."""
    shas = server.agent_shas if sha in server.agent_shas else [*server.agent_shas, sha]
    shas = shas[shas.index(sha):]
    if (shas, sha) != (server.agent_shas, server.agent_sha):
        server.agent_shas, server.agent_sha = shas, sha
        Server.objects.filter(pk=server.pk).update(agent_shas=shas, agent_sha=sha)


def check(server, data, restore=False):
    """At every contact. restore = the server went back in time. False = a wrong agent, nothing may be saved from it."""
    from .agent_file import agent_script

    sha, report = _s(data.get("sha256"), 64), data.get("guard") if isinstance(data.get("guard"), dict) else None
    if not sha and not server.agent_sha and version_of(str(data.get("version", ""))) < (0, 9, 37):
        return True  # an older agent does not know it, and there was no newer one yet
    right = bool(sha) and (sha in server.agent_shas or sha == agent_script()[1])
    if right:
        running(server, sha)
        if server.agent_wrong or server.agent_alarm and not server.agent_alarm["back"]:
            returned(server)
        if report:
            alarm(server, report, True, data)
        return True
    if not server.agent_wrong:
        alarm(server, report or {}, False, data, restore)
    heal(server)
    return False


def alarm(server, report, right, data, restore=False):
    old, who, what = server.agent_alarm, _strs(report.get("who"), 20, 130), _s(report.get("what"), 60)
    snapshot.begin(server)
    now = {"at": timezone.now().isoformat(), "who": who, "back": right, "version": _s(data.get("version"), 20), "old": restore,
           "data": old["data"] if old.get("data") else server.last_inventory.isoformat() if server.last_inventory else ""}
    server.agent_alarm, server.agent_wrong = now, not right
    Server.objects.filter(pk=server.pk).update(agent_alarm=now, agent_wrong=not right)
    if not right:  # what it said about a running job cannot be believed, and the right agent must not do it for the second time
        for job in server.jobs.filter(status__in=("sent", "running")).exclude(action="update_agent"):
            Job.objects.filter(pk=job.pk).update(status="failed", finished=timezone.now(), output=t("Agent na serveri medzitým nesedel, výsledok NetBox neprijal. Skontroluj server.", "The agent on the server was a wrong one meanwhile, NetBox did not take the result. Check the server."))
            audit.log("done_" + job.action, server, detail=f"#{job.pk}", ok=False)
    n = max(1, _i(report.get("n")))
    here = f"{t('prihlásení vtedy', 'logged in at that time')}: {', '.join(who) or '—'}"
    state = t("správny je späť", "the right one is back") if right else t("server je obnovený zo starej zálohy a má starého agenta", "the server was restored from an old copy and has an old agent") if restore else t("na serveri beží iný agent", "another agent runs on the server")
    if not right:
        state += t(f" ({now['version'] or '?'}), NetBox mu posiela správneho", f" ({now['version'] or '?'}), NetBox sends the right one")
    audit.log("seen_agent_changed", server, detail=(f"{what} {n}× · " if right else "") + f"{state} · {here}", ok=False)
    if not old:  # one mail, until somebody closes it
        tell(server, state, here, restore)


def returned(server):
    """The right agent is back after a wrong one."""
    server.agent_wrong, server.agent_alarm = False, {**server.agent_alarm, "back": True}
    Server.objects.filter(pk=server.pk).update(agent_wrong=False, agent_alarm=server.agent_alarm)
    server.jobs.filter(action="update_agent", user=None, status__in=Job.ACTIVE).update(status="ok", finished=timezone.now())
    snapshot.again(server)
    audit.log("seen_agent_back", server)


def heal(server):
    """The right agent goes there by itself, without a click (owner). When it is not taken, again in an hour; a new case does not wait."""
    jobs = server.jobs.filter(action="update_agent")
    if not jobs.filter(status__in=Job.ACTIVE).exists() and not jobs.filter(user=None, created__gt=max(server.alarm_at, timezone.now() - timedelta(hours=1))).exists():
        job = Job.objects.create(server=server, action="update_agent")
        audit.log("job_update_agent", server, detail=f"#{job.pk}")


def tell(server, state, here, restore):
    from .backups import mail_people

    title = t(f"server {server.name} je obnovený zo starej zálohy", f"the server {server.name} was restored from an old copy") if restore else t(f"niekto zmenil súbor agenta na serveri {server.name}", f"somebody changed the file of the agent on the server {server.name}")
    text = "\n".join((f"{title}.", "", f"{t('Kedy', 'When')}: {stamp(timezone.now())}", f"{t('Stav', 'State')}: {state}", here, "",
                      t("Nikto nebol odpojený. Kým tam nie je správny agent, NetBox z tohto servera nič neukladá a nič mu neposiela.", "Nobody was disconnected. Until the right agent is there, NetBox saves nothing from this server and sends nothing to it."),
                      t("Potom server porovná s posledným dobrým stavom. Výsledok nájdeš pri serveri.", "Then it compares the server with the last good state. The result is at the server."), ""))
    for u in mail_people():
        try:
            mailer.send(u.email, f"Linux Agent: {title}", text, server=server)
        except mailer.MailError as e:
            audit.log("code_mail_failed", server, detail=str(e), ok=False)
            break
