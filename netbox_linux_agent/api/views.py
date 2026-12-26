"""Agent API. Everything that comes from an agent is untrusted: checked, shortened and only then stored."""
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

from .. import audit
from ..agent_file import agent_script
from ..models import Job, Package, Server, Settings, hash_key
from ..services import clean_inventory, link_to_netbox

MAX_BODY = 30 * 1024 * 1024  # unpacked
MAX_OUTPUT = 200000
MAX_PENDING = 100  # anybody in the network can ask, so the queue is limited


def client_ip(request):
    from utilities.request import get_client_ip

    ip = get_client_ip(request)
    return str(ip) if ip else None


class BadRequest(Exception):
    pass


def read_json(request):
    raw = request.body
    try:
        if request.headers.get("Content-Encoding") == "gzip":
            d = zlib.decompressobj(31)
            raw = d.decompress(raw, MAX_BODY)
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

    def dispatch(self, request, *args, **kwargs):
        self.server = Server.for_key(agent_key(request))
        self.machine = request.headers.get("X-Agent-Machine", "")[:64]
        reason = refusal(self.server, self.machine)
        if reason:
            if reason == "pending":
                self.seen()
            return JsonResponse({"error": "refused", "reason": reason}, status=403)
        try:
            return super().dispatch(request, *args, **kwargs)
        except BadRequest as e:
            return JsonResponse({"error": str(e)}, status=400)

    def seen(self, **fields):
        Server.objects.filter(pk=self.server.pk).update(last_seen=timezone.now(), **fields)


class IndexView(AgentView):
    def post(self, request):
        return JsonResponse({"server": self.server.name})


@method_decorator([csrf_exempt, login_not_required], name="dispatch")
class EnrollView(View):
    """A new agent asks for approval, without any token. It gets nothing and stores nothing else until the admin approves it."""
    http_method_names = ["post"]

    def post(self, request):
        try:
            data = read_json(request)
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
                if Server.objects.filter(status="pending").count() >= MAX_PENDING:
                    return JsonResponse({"reason": "too many servers wait for approval"})
                host = re.sub(r"[^A-Za-z0-9_.-]", "", str(data.get("hostname", "")))[:80] or "linux"
                srv = Server.objects.create(
                    name=Server.free_name(host), status="pending", key_hash=hash_key(key), machine=machine, ip=client_ip(request),
                    last_seen=timezone.now(), agent_version=str(data.get("version", ""))[:20],
                    system={"hostname": host, "os": str(data.get("os", "")).replace("\x00", "")[:200]})
            audit.log("enroll", srv, detail=f"{srv.ip} {srv.system['os']}")
        return JsonResponse({"reason": refusal(srv, machine)})


class SelfView(AgentView):
    def post(self, request):
        return HttpResponse(agent_script()[0], content_type="application/octet-stream")


class CheckinView(AgentView):
    def post(self, request):
        data = read_json(request)
        st, srv = Settings.load(), self.server
        if self.machine and not srv.machine:  # first contact: from now on the token works only on this machine
            Server.objects.filter(pk=srv.pk, machine="").update(machine=self.machine)
        version = str(data.get("version", ""))[:20]
        if srv.agent_version and version != srv.agent_version:
            audit.log("seen_agent", srv, detail=f"{srv.agent_version} -> {version}")
        if bool(data.get("allow_accounts", False)) != srv.allow_accounts:
            audit.log("seen_accounts_on" if data.get("allow_accounts") else "seen_accounts_off", srv)
        self.seen(agent_version=str(data.get("version", ""))[:20], allow_updates=bool(data.get("allow_updates", True)),
                  allow_self_update=bool(data.get("allow_self_update", False)), allow_accounts=bool(data.get("allow_accounts", False)), ip=client_ip(request))
        # sent / running are offered again until the result is here; the agent never runs the same job twice
        with transaction.atomic():
            job = srv.jobs.select_for_update().filter(status__in=Job.ACTIVE).order_by("pk").first()
            if job and job.status == "queued":
                job.status, job.started = "sent", timezone.now()
                job.save(update_fields=["status", "started"])
        age = (timezone.now() - srv.last_inventory).total_seconds() / 60 if srv.last_inventory else None
        return JsonResponse({
            "interval": st.interval,
            "inventory": age is None or age >= st.inventory_minutes,
            "token": srv.next_key or None,  # a new token made in NetBox: the agent saves it and uses it
            "job": {"id": job.pk, "action": job.action, "packages": job.packages, "params": job.params,
                    **({"sha256": agent_script()[1]} if job.action == "update_agent" else {})} if job else None,
        })


class InventoryView(AgentView):
    def post(self, request):
        fields, packages = clean_inventory(read_json(request))
        with transaction.atomic():
            before = Server.objects.select_for_update().get(pk=self.server.pk)
            self.server.packages.all().delete()
            Package.objects.bulk_create([Package(server=self.server, **p) for p in packages], batch_size=1000)
            self.seen(last_inventory=timezone.now(), n_packages=sum(1 for p in packages if p["version"]), n_updates=sum(1 for p in packages if p["new_version"]),
                      n_security=sum(1 for p in packages if p["security"]), **fields)
        audit.log_changes(before, before.users, fields["users"])
        if 0 < fields["system"]["uptime"] < before.system.get("uptime", 0):
            audit.log("seen_reboot", before)
        try:
            with transaction.atomic():
                self.server.refresh_from_db()
                link_to_netbox(self.server)
        except IntegrityError:  # two servers with the same name at the same moment
            pass
        return JsonResponse({})


class JobView(AgentView):
    def post(self, request, pk):
        data = read_json(request)
        status = data.get("status")
        if status not in ("running", "ok", "failed"):
            raise BadRequest("bad status")
        self.seen()
        fields = {"status": status, "output": str(data.get("output", "")).replace("\x00", "")[-MAX_OUTPUT:]}
        if status != "running":
            fields["finished"] = timezone.now()
        removes = data.get("removes")
        if status == "ok" and isinstance(removes, list):
            check = self.server.jobs.filter(pk=pk, action="dist_check", status__in=("sent", "running"))
            check.update(packages=[str(x)[:200] for x in removes[:2000]])
        # only an active job of this very server; a finished one never changes
        n = self.server.jobs.filter(pk=pk, status__in=("sent", "running")).update(**fields)
        if n and status != "running":
            job = self.server.jobs.get(pk=pk)
            last = (job.output.strip().splitlines() or [""])[-1] if job.action not in ("dist_check",) else ""
            audit.log("done_" + job.action, self.server, detail=f"#{pk} {last[:300]}", ok=status == "ok")
        return JsonResponse({"saved": bool(n)})
