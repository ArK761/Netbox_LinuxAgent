"""Agent API. Everything that comes from an agent is untrusted: checked, shortened and only then stored."""
import json
import zlib

from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from ..models import Job, Package, Server, Settings
from ..services import clean_inventory

MAX_BODY = 30 * 1024 * 1024  # unpacked
MAX_OUTPUT = 200000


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


@method_decorator([csrf_exempt, login_not_required], name="dispatch")  # no session: access = X-Agent-Key
class AgentView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        self.server = Server.for_key(request.headers.get("X-Agent-Key", ""))
        if self.server is None:
            return JsonResponse({"error": "unknown key"}, status=403)
        try:
            return super().dispatch(request, *args, **kwargs)
        except BadRequest as e:
            return JsonResponse({"error": str(e)}, status=400)

    def seen(self, **fields):
        Server.objects.filter(pk=self.server.pk).update(last_seen=timezone.now(), **fields)


class IndexView(AgentView):
    def post(self, request):
        return JsonResponse({"server": self.server.name})


class CheckinView(AgentView):
    def post(self, request):
        from utilities.request import get_client_ip

        data = read_json(request)
        st, srv = Settings.load(), self.server
        ip = get_client_ip(request)
        self.seen(agent_version=str(data.get("version", ""))[:20], allow_updates=bool(data.get("allow_updates", True)),
                  ip=str(ip) if ip else None)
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
            "job": {"id": job.pk, "action": job.action, "packages": job.packages} if job else None,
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
