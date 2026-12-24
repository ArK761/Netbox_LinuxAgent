"""Agent API. Everything that comes from an agent is untrusted: checked, shortened and only then stored."""
import hashlib
import hmac
import json
import re
import zlib
from functools import lru_cache
from pathlib import Path

from django.contrib.auth.decorators import login_not_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from ..models import Job, Package, Server, Settings, hash_key
from ..services import clean_inventory

MAX_BODY = 30 * 1024 * 1024  # unpacked
MAX_OUTPUT = 200000
MAX_PENDING = 200


@lru_cache
def agent_script():
    """(bytes, sha256) of the agent bundled with this plugin version."""
    raw = (Path(__file__).parent.parent / "agent_dist" / "netbox-linux-agent").read_bytes()
    return raw, hashlib.sha256(raw).hexdigest()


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


def refusal(server):
    """Why this agent gets nothing ("" = it is approved)."""
    if server is None:
        return "unknown"
    if server.status != "approved":
        return server.status
    return "" if server.enabled else "disabled"


@method_decorator([csrf_exempt, login_not_required], name="dispatch")  # no session: access = X-Agent-Key
class AgentView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        self.server = Server.for_key(request.headers.get("X-Agent-Key", ""))
        reason = refusal(self.server)
        if reason:
            if self.server:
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
    """A new agent asks for approval. It gets nothing until the admin approves it, the token only keeps strangers out."""
    http_method_names = ["post"]

    def post(self, request):
        try:
            data = read_json(request)
        except BadRequest as e:
            return JsonResponse({"error": str(e)}, status=400)
        token, key = Settings.load().enroll_token, request.headers.get("X-Agent-Key", "")
        if not token or not hmac.compare_digest(token.encode(), str(data.get("token", "")).encode("utf-8", "replace")) or len(key) < 32:
            return JsonResponse({"error": "wrong token"}, status=403)
        srv = Server.for_key(key)
        if srv is None:
            if Server.objects.filter(status="pending").count() >= MAX_PENDING:
                return JsonResponse({"error": "too many waiting servers"}, status=429)
            host = re.sub(r"[^\w.-]", "", str(data.get("hostname", "")))[:80] or "linux"
            for n in range(1, 1000):
                name = host if n == 1 else f"{host}-{n}"
                if Server.objects.filter(name=name).exists():
                    continue
                try:
                    with transaction.atomic():
                        srv = Server.objects.create(
                            name=name, status="pending", key_hash=hash_key(key), ip=client_ip(request), last_seen=timezone.now(),
                            agent_version=str(data.get("version", ""))[:20],
                            system={"hostname": host, "os": str(data.get("os", "")).replace("\x00", "")[:200]})
                    break
                except IntegrityError:  # the same name or key a moment ago
                    srv = Server.for_key(key)
                    if srv:
                        break
            if srv is None:
                return JsonResponse({"error": "no free name"}, status=429)
        return JsonResponse({"reason": refusal(srv)})


class SelfView(AgentView):
    def post(self, request):
        return HttpResponse(agent_script()[0], content_type="application/octet-stream")


class CheckinView(AgentView):
    def post(self, request):
        data = read_json(request)
        st, srv = Settings.load(), self.server
        self.seen(agent_version=str(data.get("version", ""))[:20], allow_updates=bool(data.get("allow_updates", True)),
                  allow_self_update=bool(data.get("allow_self_update", False)), ip=client_ip(request))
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
            "job": {"id": job.pk, "action": job.action, "packages": job.packages,
                    **({"sha256": agent_script()[1]} if job.action == "update_agent" else {})} if job else None,
        })


class InventoryView(AgentView):
    def post(self, request):
        fields, packages = clean_inventory(read_json(request))
        with transaction.atomic():
            Server.objects.select_for_update().get(pk=self.server.pk)
            self.server.packages.all().delete()
            Package.objects.bulk_create([Package(server=self.server, **p) for p in packages], batch_size=1000)
            self.seen(last_inventory=timezone.now(), n_packages=len(packages), n_updates=sum(1 for p in packages if p["new_version"]),
                      n_security=sum(1 for p in packages if p["security"]), **fields)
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
        # only an active job of this very server; a finished one never changes
        n = self.server.jobs.filter(pk=pk, status__in=("sent", "running")).update(**fields)
        return JsonResponse({"saved": bool(n)})
