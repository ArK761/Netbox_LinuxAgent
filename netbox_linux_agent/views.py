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
from .version import __version__, git_ref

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


def install_command(request, server):
    """The ready install command. The key is not in it: the installer asks for it, so it does not stay in the shell history."""
    url = request.build_absolute_uri(reverse("plugins-api:netbox_linux_agent-api:agent"))
    ref = git_ref()
    raw = f"https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/{ref}/agent/install.sh"
    opts = f"--ref {ref} --url {url}" + (" --allow-http" if url.startswith("http://") else "")
    return f"curl -fsSL {raw} | sudo bash -s -- {opts}"


class ServersView(PluginView):
    def get(self, request):
        rows = list(Server.objects.select_related("device", "virtual_machine"))
        return render(request, TPL + "servers.html", {
            "rows": rows, "n_updates": sum(s.n_updates for s in rows), "n_security": sum(s.n_security for s in rows),
            "n_reboot": sum(s.reboot_required for s in rows), "n_offline": sum(not s.online for s in rows if s.enabled),
        })

    def post(self, request):
        """Bulk: the same job for every ticked server."""
        if not request.user.has_perm("netbox_linux_agent.add_job"):
            return self.handle_no_permission()
        action = request.POST.get("action")
        if action not in ("refresh", "update_all", "update_security"):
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
        elif tab == "overview":
            ctx["command"] = install_command(request, srv)
            ctx["new_key"] = request.session.pop(f"linux_agent_key_{srv.pk}", "")  # shown once
        response = render(request, TPL + f"server_{tab}.html", ctx)
        if ctx.get("new_key"):
            response["Cache-Control"] = "no-store"
        return response


class ServerEditView(PluginView):
    def get_permission_required(self):
        return ("netbox_linux_agent.change_server" if "pk" in self.kwargs else "netbox_linux_agent.add_server",)

    def dispatch(self, request, *args, **kwargs):
        self.obj = get_object_or_404(Server, pk=kwargs["pk"]) if "pk" in kwargs else None
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, pk=None):
        return self.page(request, ServerForm(instance=self.obj))

    def post(self, request, pk=None):
        form = ServerForm(request.POST, instance=self.obj)
        if not form.is_valid():
            return self.page(request, form)
        srv = form.save()
        if self.obj is None:
            request.session[f"linux_agent_key_{srv.pk}"] = srv.new_key()
        return redirect(srv.get_absolute_url())

    def page(self, request, form):
        title = self.obj.name if self.obj else t("Pridať server", "Add server")
        return render(request, TPL + "form.html", {"form": form, "title": title, "back": self.obj.get_absolute_url() if self.obj else reverse("plugins:netbox_linux_agent:servers")})


class ServerDeleteView(PluginView):
    perm = "delete_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        srv.delete()
        messages.success(request, t(f"Server {srv.name} bol zmazaný.", f"Server {srv.name} was deleted."))
        return redirect("plugins:netbox_linux_agent:servers")


class ServerKeyView(PluginView):
    perm = "change_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        request.session[f"linux_agent_key_{srv.pk}"] = srv.new_key()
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
        return render(request, TPL + "form.html", {"form": form, "title": t("Nastavenia", "Settings") + f" · v{__version__}",
                                                   "back": reverse("plugins:netbox_linux_agent:servers")})
