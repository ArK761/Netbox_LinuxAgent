"""Agent API. Everything that comes from an agent is untrusted: checked, shortened and only then stored."""
import ipaddress
import json
import re
import zlib

from django.contrib.auth.decorators import login_not_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from .. import audit, backups, events, guard, keylines, logins, offers, ops, ownpin, plans, restored, rootpw, snapshot
from ..agent_file import agent_script
from ..i18n import t
from ..models import AccountOwner, Caretaker, Job, Package, Person, Server, Settings, hash_key, Source, SourceOnServer
from ..services import clean_base, clean_cron, clean_inventory, link_to_netbox

MAX_BODY = 30 * 1024 * 1024  # unpacked
MAX_OUTPUT = 200000
MAX_PENDING = 100  # anybody in the network can ask, so the queue is limited
MAX_PENDING_IP = 5  # from one address, so nobody alone fills it
MAX_ENROLL = 64 * 1024  # who has no key yet sends only a name


def client_ip(request):
    from utilities.request import get_client_ip

    try:
        ip = get_client_ip(request)
    except ValueError:  # nonsense in a header
        ip = None
    return str(ip) if ip else None


class BadRequest(Exception):
    pass


def clean_problem(text):
    return re.sub(r"[^A-Za-z0-9 ._()/+-]", "", str(text or ""))[:200]


def network(ip):
    """One neighbour: an IPv4 address, or the /64 of IPv6 (there everybody has as many addresses as he likes)."""
    try:
        ip = ipaddress.ip_address(ip)
    except ValueError:
        return None
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ipaddress.ip_network(f"{ip}/{32 if ip.version == 4 else 64}", strict=False)


def read_json(request, limit=MAX_BODY):
    if int(request.META.get("CONTENT_LENGTH") or 0) > limit:
        raise BadRequest("too big")
    raw = request.body
    try:
        if request.headers.get("Content-Encoding") == "gzip":
            d = zlib.decompressobj(31)
            raw = d.decompress(raw, limit)
            if d.unconsumed_tail:
                raise BadRequest("too big")
        data = json.loads(raw.decode("utf-8", "replace").replace("\\u0000", ""))
    except (ValueError, zlib.error, RecursionError):
        raise BadRequest("not valid JSON")
    if not isinstance(data, dict):
        raise BadRequest("object expected")
    return data


def agent_key(request):
    """Authorization: Token <key>, like the ISC DHCP agent (NetBox_UserPIN lets only such API requests through)."""
    kind, _, key = request.headers.get("Authorization", "").partition(" ")
    return key.strip() if kind.lower() == "token" else request.headers.get("X-Agent-Key", "")  # the old header: agents up to 0.4.0


def refusal(server, machine):
    """Why this agent gets nothing ("" = everything is all right)."""
    if server is None:
        return "unknown"
    if server.status != "approved":
        return server.status
    if not server.enabled:
        return "disabled"
    return "machine" if server.machine and server.machine != machine else ""


@method_decorator([csrf_exempt, login_not_required], name="dispatch")  # no session: access = the key in Authorization: Token
class AgentView(View):
    http_method_names = ["post"]
    wrong_too = False  # also for an agent that is not the one NetBox gave (guard.py); the others save nothing from it and say nothing to it

    def dispatch(self, request, *args, **kwargs):
        self.server = Server.for_key(agent_key(request))
        self.machine = request.headers.get("X-Agent-Machine", "")[:64]
        reason = refusal(self.server, self.machine)
        if reason:
            if reason == "pending":
                self.seen()
            return JsonResponse({"error": "refused", "reason": reason}, status=403)
        if self.server.agent_wrong and not self.wrong_too:
            return JsonResponse({})
        try:
            return super().dispatch(request, *args, **kwargs)
        except BadRequest as e:
            return JsonResponse({"error": str(e)}, status=400)

    def seen(self, **fields):
        Server.objects.filter(pk=self.server.pk).update(last_seen=timezone.now(), **fields)


class IndexView(AgentView):
    wrong_too = True

    def post(self, request):
        return JsonResponse({"server": self.server.name})


@method_decorator([csrf_exempt, login_not_required], name="dispatch")
class EnrollView(View):
    """A new agent asks for approval, without any token. It gets nothing and stores nothing else until the admin approves it."""
    http_method_names = ["post"]

    def post(self, request):
        try:
            data = read_json(request, MAX_ENROLL)
        except BadRequest as e:
            return JsonResponse({"error": str(e)}, status=400)
        key, machine = agent_key(request), request.headers.get("X-Agent-Machine", "")[:64]
        if not re.match(r"^[A-Za-z0-9_-]{32,100}$", key):
            return JsonResponse({"error": "bad key"}, status=400)
        srv = Server.for_key(key)
        if srv is None:
            with transaction.atomic():
                Settings.objects.get_or_create(pk=1)
                Settings.objects.select_for_update().get(pk=1)  # one registration at a time: limit and names stay right
                Server.forget_waiting()
                here, waiting = network(client_ip(request)), list(Server.objects.filter(status="pending").values_list("ip", flat=True))
                if len(waiting) >= MAX_PENDING or sum(network(x) == here for x in waiting) >= MAX_PENDING_IP:
                    return JsonResponse({"reason": "too many servers wait for approval"})
                host = re.sub(r"[^A-Za-z0-9_.-]", "", str(data.get("hostname", "")))[:80] or "linux"
                srv = Server.objects.create(
                    name=Server.free_name(host), status="pending", key_hash=hash_key(key), machine=machine, ip=client_ip(request),
                    last_seen=timezone.now(), agent_version=str(data.get("version", ""))[:20],
                    system={"hostname": host, "os": str(data.get("os", "")).replace("\x00", "")[:200]})
            audit.log("enroll", srv, detail=f"{srv.ip} {srv.system['os']}")
        reason, fields = refusal(srv, machine), {"last_seen": timezone.now()}
        if srv.status == "rejected" or reason == "machine":
            return JsonResponse({"reason": reason})
        if not srv.last_inventory:  # the first part of the agent (install.sh) says why the whole one is not there yet
            srv.system["problem"] = clean_problem(data.get("problem"))
            fields["system"] = srv.system
        Server.objects.filter(pk=srv.pk).update(**fields)
        # approved: the token and the fingerprint of the whole agent, which is then downloaded from here
        return JsonResponse({"reason": reason} if reason else {"reason": "", "token": srv.next_token or None, "sha256": agent_script()[1]})


class SelfView(AgentView):
    wrong_too = True

    def post(self, request):
        raw, sha = agent_script()
        guard.given(self.server, sha)
        return HttpResponse(raw, content_type="application/octet-stream")


class CheckinView(AgentView):
    wrong_too = True

    def offer(self, srv, **only):
        """The job for the agent: sent / running are offered again until the result is here; the agent never runs the same job twice."""
        with transaction.atomic():
            job = srv.jobs.select_for_update().filter(status__in=Job.ACTIVE, **only).order_by("pk").first()
            if job and job.status == "queued":
                job.status, job.started = "sent", timezone.now()
                job.save(update_fields=["status", "started"])
        return {"id": job.pk, "action": job.action, "packages": job.packages, "params": keylines.params(job), **({"sha256": agent_script()[1]} if job.action == "update_agent" else {})} if job else None

    def post(self, request):
        data = read_json(request)
        st, srv = Settings.load(), self.server
        restore = restored.older(srv, data.get("stamp"))
        if not guard.check(srv, data, restore):  # another agent: only the right one goes there
            self.seen()
            return JsonResponse({"interval": 15, "inventory": False, "guard": True, "job": self.offer(srv, action="update_agent"), **({"stamp": restored.check(srv, data.get("stamp"))} if restore else {})})
        if self.machine and not srv.machine:  # first contact: from now on the token works only on this machine
            Server.objects.filter(pk=srv.pk, machine="").update(machine=self.machine)
        version = str(data.get("version", ""))[:20]
        if srv.agent_version and version != srv.agent_version:
            audit.log("seen_agent", srv, detail=f"{srv.agent_version} -> {version}")
        if bool(data.get("allow_accounts", False)) != srv.allow_accounts:
            audit.log("seen_accounts_on" if data.get("allow_accounts") else "seen_accounts_off", srv)
        self.seen(agent_version=str(data.get("version", ""))[:20], allow_updates=bool(data.get("allow_updates", True)),
                  allow_self_update=bool(data.get("allow_self_update", False)), allow_accounts=bool(data.get("allow_accounts", False)), ip=client_ip(request))
        stamp = restored.check(srv, data.get("stamp"))
        plans.mail_later(srv)
        age = (timezone.now() - srv.last_inventory).total_seconds() / 60 if srv.last_inventory else None
        return JsonResponse({
            "interval": st.interval,
            "stamp": stamp,
            "inventory": age is None or age >= st.inventory_minutes or snapshot.waiting(srv),
            "watch": events.watch(srv),
            "notice": st.notice(srv),
            "no_update": srv.no_update,  # a person with the right to update is refused too
            "ops": sorted(srv.frozen),  # for the command "menu" on the server
            "plans": plans.want(srv), "prints": snapshot.want(srv), "us": st.time_format == "us",
            "guard": True,  # the report about a changed file is saved
            "nobody": srv.testing and srv.accounts_on,  # the message for who has no account there; for now only test servers (owner)
            "own_pin": ownpin.on(srv), "pins": ownpin.exchange(srv, data.get("pins")),
            "token": srv.next_token or None,  # a new token made in NetBox: the agent saves it and uses it
            "job": self.offer(srv),
        })


class PinsView(AgentView):
    """The own PINs right now: somebody has just chosen one, or stands at the door with one chosen elsewhere a while ago."""

    def post(self, request):
        return JsonResponse(ownpin.exchange(self.server, read_json(request, MAX_ENROLL)))


class InventoryView(AgentView):
    def post(self, request):
        raw = read_json(request)
        fields, packages = clean_inventory(raw)
        with transaction.atomic():
            before = Server.objects.select_for_update().get(pk=self.server.pk)
            fields.update(ops.seen(before, fields["users"]))
            self.server.packages.all().delete()
            Package.objects.bulk_create([Package(server=self.server, **p) for p in packages], batch_size=1000)
            self.seen(last_inventory=timezone.now(), n_packages=sum(1 for p in packages if p["version"]), n_updates=sum(1 for p in packages if p["new_version"]),
                      n_security=sum(1 for p in packages if p["security"]), **fields)
        srv = Server.objects.get(pk=self.server.pk)
        if fields["cron_files"] and srv.cron_plan.get("digest") and srv.cron_plan.get("entries") != srv.cron_want() and not srv.active_job:  # the check is older than the wish or the plugin: only looks
            Job.objects.create(server=srv, action="cron_check", params={"entries": srv.cron_want()})
        snapshot.inventory(srv)
        keylines.remember(before.users, fields["users"], raw.get("users"))
        audit.log_changes(before, before.users, fields["users"])
        logins.changed(before, before.users, fields["users"])
        if 0 < fields["system"]["uptime"] < before.system.get("uptime", 0):
            audit.log("seen_reboot", before)
        try:
            with transaction.atomic():
                self.server.refresh_from_db()
                link_to_netbox(self.server)
        except IntegrityError:  # two servers with the same name at the same moment
            pass
        return JsonResponse({})


class PlansView(AgentView):
    """What is planned on the server: it is other than NetBox knows."""

    def post(self, request):
        return JsonResponse({"ok": plans.save(self.server, read_json(request))})


class PrintsView(AgentView):
    """Fingerprints of the files root runs, of the settings of logins and of the programs of the system."""

    def post(self, request):
        snapshot.save(self.server, read_json(request))
        return JsonResponse({})


class OffersView(AgentView):
    """What the server can install."""

    def post(self, request):
        data = read_json(request)
        return JsonResponse({"need": offers.save(self.server, data.get("digest"), data.get("text"))})


class EventsView(AgentView):
    """Logins, sudo, services, changed files and the programs of the companies."""

    def post(self, request):
        data = read_json(request)
        with transaction.atomic():
            Server.objects.select_for_update().get(pk=self.server.pk)  # the same batch twice at once
            n = events.save_events(self.server, data)
            events.save_programs(self.server, data)
        return JsonResponse({"saved": n})


def srv_busy(job):
    return job.server.jobs.filter(status__in=Job.ACTIVE).exists()


def source_state(job, on):
    """What the agent said about a source after its job."""
    source = Source.objects.filter(pk=job.params.get("source")).first()
    if source and on:
        SourceOnServer.objects.update_or_create(source=source, server_id=job.server_id, defaults={"params": job.params, "ok": job.status == "ok"})
    elif source:
        SourceOnServer.objects.filter(source=source, server_id=job.server_id).delete()


class JobView(AgentView):
    wrong_too = True  # only about the right agent for it

    def kernel(self, job, base):
        """Only the kernel package (KernelView). The agent sent the new list before this answer: is the package really there?"""
        from ..views import note_text

        srv, base = Server.objects.get(pk=self.server.pk), base if isinstance(base, dict) else {}
        if not srv.system.get("kernel_missing"):
            if srv.base.get("install"):
                srv.base["install"] = [x for x in srv.base["install"] if x != job.params["kernel"]]
                srv.save(update_fields=["base"])
        elif job.status == "ok":
            job.status, job.output = "failed", job.output + "\n" + ("; ".join(note_text(str(x)) for x in clean_base(base, {})["notes"]) or t("Balík sa nedá nainštalovať.", "The package cannot be installed."))
            job.save(update_fields=["status", "output"])

    def post(self, request, pk):
        data = read_json(request)
        status = data.get("status")
        if status not in ("running", "ok", "failed"):
            raise BadRequest("bad status")
        self.seen()
        fields = {"status": status, "output": str(data.get("output", "")).replace("\x00", "")[-MAX_OUTPUT:]}
        if status != "running":
            fields["finished"] = timezone.now()
        if self.server.agent_wrong and not self.server.jobs.filter(pk=pk, action="update_agent").exists():
            return JsonResponse({"saved": False})
        removes = data.get("removes")
        if status == "ok" and isinstance(removes, list):
            check = self.server.jobs.filter(pk=pk, action="dist_check", status__in=("sent", "running"))
            check.update(packages=[str(x)[:200] for x in removes[:2000]])
        # only an active job of this very server; a finished one never changes
        n = self.server.jobs.filter(pk=pk, status__in=("sent", "running")).update(**fields)
        if n and status != "running":
            job = self.server.jobs.get(pk=pk)
            if job.params.get("kernel"):
                self.kernel(job, data.get("base"))
            elif job.params.get("must"):  # the button Install on the page of cron
                srv = Server.objects.get(pk=self.server.pk)
                if status == "ok" and not srv.active_job:
                    Job.objects.create(server=srv, action="cron_check", user=job.user, params={"entries": srv.cron_want()})
            elif job.action in Job.BASE_ACTIONS and isinstance(data.get("base"), dict):
                base = clean_base(data["base"], job.params)
                Server.objects.filter(pk=self.server.pk).update(base=base)
                if job.action == "base_check":  # the job says what it found (owner, 0.9.75)
                    Job.objects.filter(pk=job.pk).update(plan={k: base[k] for k in ("install", "removes", "drop", "notes")})
            elif job.action in Job.CRON_ACTIONS and isinstance(data.get("base"), dict):
                said, srv = data["base"].get("cron"), Server.objects.get(pk=self.server.pk)
                copy = str(said.get("backup") or "")[:60] if isinstance(said, dict) and "backup" in said else None  # without a new one the last copy stays
                keep = "" if job.action == "cron_restore" and copy == "" else copy or srv.cron_plan.get("backup", "")
                Server.objects.filter(pk=srv.pk).update(cron_plan={**clean_cron(said, job.params), "backup": keep})
            if job.action == "plans_back" and not srv_busy(job) and job.server.cron_plan.get("digest"):  # cron is other than at its last check
                Job.objects.create(server=job.server, action="cron_check", params={"entries": job.server.cron_want()})
            logins.finished(job)
            if job.action != "user_delete":  # there it is known only to backups whose account it was
                logins.tell_owner(job)
            if job.action == "user_add" and (status == "ok" or job.output.startswith("account ")):  # the account is there also when its login failed
                person = Person.objects.filter(pk=job.params.get("person")).first()
                if person:
                    AccountOwner.objects.update_or_create(server=self.server, username=job.params["user"], defaults={"person": person, "service": False})
            if job.action in ("prog_add", "prog_inner", "prog_who"):
                ops.prog_done(job)
            if job.action == "user_leftover" and status == "ok":
                for model in (AccountOwner, Caretaker):
                    model.objects.filter(server=self.server, username=job.params["user"]).delete()
            if job.action == "user_delete" or job.action.startswith("backup_"):
                backups.finished(job, data.get("base"))
            if job.action == "reboot" and status == "ok":  # the list from the server comes a moment later
                Server.objects.filter(pk=self.server.pk).update(reboot_required=False)
            if job.action == "root_password":
                rootpw.finished(job)
            if job.action in Job.SOURCE_ACTIONS and isinstance(data.get("base"), dict):
                source_state(job, data["base"].get("source_on") is True)
            last = (job.output.strip().splitlines() or [""])[-1] if job.action not in ("dist_check", "base_check", "cron_check", "user_check") else ""
            audit.log("done_" + job.action, self.server, detail=f"#{pk} {last[:300]}", ok=job.status == "ok")
        return JsonResponse({"saved": bool(n)})
