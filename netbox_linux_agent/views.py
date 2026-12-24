from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from .forms import ServerForm, SettingsForm
from .i18n import t
from .models import Job, Package, Server, Settings
from .version import __version__

TPL = "netbox_linux_agent/"


class PluginView(LoginRequiredMixin, PermissionRequiredMixin, View):
    perm = "view_server"

    def get_permission_required(self):
        return (f"netbox_linux_agent.{self.perm}",)


def page_of(request, rows, per=100):
    page = Paginator(rows, per).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    page.qs = params.urlencode() + "&" if params else ""
    return page


def install_commands(request, server):
    """The same three steps as the ISC DHCP agent: install, address, token."""
    url = request.build_absolute_uri(reverse("plugins-api:netbox_linux_agent-api:agent"))
    return [
        (t("Nainštaluj agenta", "Install the agent"),
         f"curl -fsSL https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/{__version__}/agent/install.sh | sudo bash"),
        (t("Nastav adresu NetBoxu", "Set the NetBox address"),
         f"sudo netbox-linux-agent --set-url {url}" + (" --set ALLOW_HTTP yes" if url.startswith("http://") else "")),
        (t("Nastav token tohto servera", "Set the token of this server"), f"sudo netbox-linux-agent --set-token {server.token_to_copy}"),
    ]


class ServersView(PluginView):
    def get(self, request):
        rows = list(Server.objects.all())
        return render(request, TPL + "servers.html", {
            "rows": rows,
            "n_old": sum(s.agent_old for s in rows), "version": __version__, "n_updates": sum(s.n_updates for s in rows), "n_security": sum(s.n_security for s in rows),
            "n_reboot": sum(s.reboot_required for s in rows), "n_offline": sum(not s.online for s in rows if s.enabled),
        })

    def post(self, request):
        """Bulk: the same job for every ticked server."""
        if not request.user.has_perm("netbox_linux_agent.add_job"):
            return self.handle_no_permission()
        action = request.POST.get("action")
        if action not in ("refresh", "update_all", "update_security", "update_agent"):
            raise Http404
        ids = [int(x) for x in request.POST.getlist("pk") if x.isdigit()]
        n = sum(1 for s in Server.objects.filter(pk__in=ids, enabled=True) if queue(s, action, [], request.user)[0])
        messages.success(request, t(f"Úlohy zaradené: {n} z {len(ids)}", f"Jobs queued: {n} of {len(ids)}"))
        return redirect("plugins:netbox_linux_agent:servers")


def queue(server, action, packages, user):
    """(job or None, why not). One active job per server."""
    if not server.enabled:
        return None, t("Server je vypnutý.", "The server is switched off.")
    if action != "refresh" and not server.allow_updates:
        return None, t("Aktualizácie sú na serveri zakázané (ALLOW_UPDATES=no).", "Updates are switched off on the server (ALLOW_UPDATES=no).")
    if action == "update_agent" and not server.allow_self_update:
        return None, t("Aktualizácia agenta je na serveri zakázaná (ALLOW_SELF_UPDATE=no) alebo je agent príliš starý.",
                       "The update of the agent is switched off on the server (ALLOW_SELF_UPDATE=no) or the agent is too old.")
    with transaction.atomic():
        Server.objects.select_for_update().get(pk=server.pk)
        if server.active_job:
            return None, t("Na serveri už jedna úloha beží alebo čaká.", "A job is already running or waiting on this server.")
        return Job.objects.create(server=server, action=action, packages=packages, user=user), ""


class ServerView(PluginView):
    TABS = ("overview", "updates", "packages", "software", "users", "services", "jobs")

    def get(self, request, pk, tab="overview"):
        if tab not in self.TABS:
            raise Http404
        srv = get_object_or_404(Server, pk=pk)
        q = request.GET.get("q", "").strip()
        ctx = {"server": srv, "tab": tab, "q": q, "job": srv.active_job, "all": request.GET.get("all") == "1"}
        if tab == "overview" and srv.token_to_copy and request.user.has_perm("netbox_linux_agent.change_server"):
            ctx["commands"] = install_commands(request, srv)
        if tab == "updates":
            ctx["rows"] = srv.packages.exclude(new_version="").order_by("-security", "name")
        elif tab == "packages":
            rows = srv.packages.all()
            if request.GET.get("manual") == "1":
                ctx["manual"], rows = True, rows.filter(manual=True)
            ctx["page"] = page_of(request, rows.filter(name__icontains=q) if q else rows)
        elif tab == "users":
            order = {"root": 0, "admin": 1, "root_group": 2, "limited": 3, "user": 4}
            ctx["rows"] = sorted((u for u in srv.users if ctx["all"] or u["human"] or u["level"] != "user"),
                                 key=lambda u: (order[u["level"]], u["uid"]))
        elif tab == "jobs":
            ctx["page"] = page_of(request, srv.jobs.select_related("user").defer("output"), 50)
        response = render(request, TPL + f"server_{tab}.html", ctx)
        if "commands" in ctx:
            response["Cache-Control"] = "no-store"  # the token is on the page
        return response


class ServerEditView(PluginView):
    def get_permission_required(self):
        return ("netbox_linux_agent.change_server" if "pk" in self.kwargs else "netbox_linux_agent.add_server",)

    def server(self):
        return get_object_or_404(Server, pk=self.kwargs["pk"]) if "pk" in self.kwargs else None

    def get(self, request, pk=None):
        return self.page(request, ServerForm(instance=self.server()))

    def post(self, request, pk=None):
        form = ServerForm(request.POST, instance=self.server())
        if not form.is_valid():
            return self.page(request, form)
        srv = form.save()
        if pk is None:
            srv.new_token(reset=True)
        return redirect(srv.get_absolute_url())

    def page(self, request, form):
        srv = form.instance if form.instance.pk else None
        return render(request, TPL + "form.html", {
            "form": form, "title": t("Upraviť server", "Edit server") if srv else t("Pridať server", "Add server"),
            "back": srv.get_absolute_url() if srv else reverse("plugins:netbox_linux_agent:servers")})


class ServerDeleteView(PluginView):
    perm = "delete_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        srv.delete()
        messages.success(request, t(f"Server {srv.name} bol zmazaný.", f"Server {srv.name} was deleted."))
        return redirect("plugins:netbox_linux_agent:servers")


class ServerTokenView(PluginView):
    """New token. rotate: the agent takes it over by itself. reset: the old one stops at once, the new one is set by hand."""
    perm = "change_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        reset = request.POST.get("do") == "reset" or not srv.key_hash
        srv.new_token(reset=reset)
        if not reset:
            messages.success(request, t("Nový token je pripravený, agent si ho prevezme pri najbližšom kontakte.",
                                        "The new token is ready, the agent takes it over at its next contact."))
        return redirect(srv.get_absolute_url())


class RunView(PluginView):
    perm = "add_job"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        action, packages = request.POST.get("action"), []
        if action not in Job.ACTIONS:
            raise Http404
        if action == "update_packages":
            packages = sorted(set(srv.packages.exclude(new_version="").filter(name__in=request.POST.getlist("package")).values_list("name", flat=True)))
            if not packages:
                messages.warning(request, t("Nie je vybraný žiadny balíček.", "No package is selected."))
                return redirect("plugins:netbox_linux_agent:server_tab", pk=pk, tab="updates")
        job, why = queue(srv, action, packages, request.user)
        if job is None:
            messages.error(request, why)
            return redirect(srv.get_absolute_url())
        if not request.user.has_perm("netbox_linux_agent.view_job"):
            return redirect(srv.get_absolute_url())
        return redirect("plugins:netbox_linux_agent:job", pk=job.pk)


class PackagesView(PluginView):
    """Which servers have a package (and in which version)."""

    def get(self, request):
        q, upd = request.GET.get("q", "").strip(), request.GET.get("updates") == "1"
        rows = Package.objects.none()
        if q or upd:
            rows = Package.objects.select_related("server").order_by("name", "server__name", "pk")
            rows = rows.filter(name__icontains=q) if q else rows
            rows = rows.exclude(new_version="") if upd else rows
        return render(request, TPL + "packages.html", {"q": q, "updates": upd, "page": page_of(request, rows)})


class JobsView(PluginView):
    perm = "view_job"

    def get(self, request):
        return render(request, TPL + "jobs.html", {"page": page_of(request, Job.objects.select_related("server", "user").defer("output"), 50)})


class JobView(PluginView):
    perm = "view_job"

    def get(self, request, pk):
        job = get_object_or_404(Job.objects.select_related("server", "user"), pk=pk)
        return render(request, TPL + "job.html", {"job": job, "active": job.status in Job.ACTIVE})


class JobCancelView(PluginView):
    """A waiting job is cancelled. A job the agent already took can be only closed here (server gone for good)."""
    perm = "add_job"

    def post(self, request, pk):
        job = get_object_or_404(Job, pk=pk)
        active = ("queued",) if job.server.online else Job.ACTIVE
        if not Job.objects.filter(pk=pk, status__in=active).update(status="cancelled", finished=timezone.now()):
            messages.error(request, t("Úlohu už prevzal agent, nedá sa zrušiť.", "The agent already took the job, it cannot be cancelled."))
        return redirect("plugins:netbox_linux_agent:job", pk=pk)


class SettingsView(PluginView):
    perm = "change_settings"

    def get(self, request):
        return self.page(request, SettingsForm(instance=Settings.load()))

    def post(self, request):
        form = SettingsForm(request.POST, instance=Settings.load())
        if not form.is_valid():
            return self.page(request, form)
        form.save()
        messages.success(request, t("Uložené.", "Saved."))
        return redirect("plugins:netbox_linux_agent:settings")

    def page(self, request, form):
        return render(request, TPL + "form.html", {"form": form, "title": t("Nastavenia", "Settings"),
                                                   "back": reverse("plugins:netbox_linux_agent:servers")})
