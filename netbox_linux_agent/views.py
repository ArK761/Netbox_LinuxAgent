from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from . import accounts, audit
from .agent_file import FetchError, fetch_latest
from .forms import ServerForm, SettingsForm
from .i18n import t
from .models import AuditEvent, Job, Package, Server, Settings

TPL = "netbox_linux_agent/"


class PluginView(LoginRequiredMixin, PermissionRequiredMixin, View):
    perm = "view_server"

    def get_permission_required(self):
        return (f"netbox_linux_agent.{self.perm}",)

    def has_permission(self):
        return super().has_permission() and (self.perm != "manage_server" or accounts.can_manage(self.request.user))

    def dispatch(self, request, *args, **kwargs):
        if self.has_permission() and (answer := accounts.entry_gate(request)):
            if request.method == "GET":
                return answer
            messages.info(request, t("Najprv zadaj PIN a potom to skús znova.", "Enter the PIN first, then try again."))
            return redirect("plugins:netbox_linux_agent:servers")
        return super().dispatch(request, *args, **kwargs)


def page_of(request, rows, per=100):
    page = Paginator(rows, per).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    page.qs = params.urlencode() + "&" if params else ""
    return page


def install_command(request, version):
    """One command, the same for every server, no token in it."""
    url = request.build_absolute_uri(reverse("plugins-api:netbox_linux_agent-api:agent"))
    return (f"curl -fsSL https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/{version}/agent/install.sh"
            f" | sudo bash -s -- --url {url}" + (" --allow-http" if url.startswith("http://") else ""))


class ServersView(PluginView):
    def get(self, request):
        rows, available = list(Server.objects.filter(status="approved")), Settings.load().agent_available
        held = dict(Package.objects.filter(held=True).order_by().values_list("server").annotate(Count("pk")))
        for s in rows:  # one query for all, not one for every server
            s.agent_available, s.n_held = available, held.get(s.pk, 0)
        return render(request, TPL + "servers.html", {
            "admin": accounts.can_manage(request.user), "rows": rows, "waiting": Server.objects.filter(status="pending"), "rejected": Server.objects.filter(status="rejected"),
            "n_old": sum(s.agent_old for s in rows), "version": available, "n_updates": sum(s.n_updates for s in rows), "n_security": sum(s.n_security for s in rows),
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
        rows = [s for s in Server.objects.filter(pk__in=ids, enabled=True) if action != "update_agent" or s.agent_old]
        n = sum(1 for s in rows if queue(s, action, [], request)[0])
        messages.success(request, t(f"Úlohy zaradené: {n} z {len(ids)}", f"Jobs queued: {n} of {len(ids)}"))
        return redirect("plugins:netbox_linux_agent:servers")


def queue(server, action, packages, request, params=None):
    """(job or None, why not). One active job per server."""
    if server.status != "approved" or not server.enabled:
        return None, t("Server je vypnutý.", "The server is switched off.")
    if action in Job.ACCOUNT_ACTIONS:
        if not (server.accounts_on and server.allow_accounts):
            return None, t("Správa účtov nie je na serveri zapnutá.", "Managing of accounts is not switched on for the server.")
    elif action != "refresh" and not server.allow_updates:
        return None, t("Aktualizácie sú na serveri zakázané (ALLOW_UPDATES=no).", "Updates are switched off on the server (ALLOW_UPDATES=no).")
    if action == "update_agent" and not server.allow_self_update:
        return None, t("Aktualizácia agenta je na serveri zakázaná (ALLOW_SELF_UPDATE=no) alebo je agent príliš starý.",
                       "The update of the agent is switched off on the server (ALLOW_SELF_UPDATE=no) or the agent is too old.")
    with transaction.atomic():
        Server.objects.select_for_update().get(pk=server.pk)
        if server.active_job:
            return None, t("Na serveri už jedna úloha beží alebo čaká.", "A job is already running or waiting on this server.")
        job = Job.objects.create(server=server, action=action, packages=packages, user=request.user, params=params or {})
        audit.log("job_" + action, server, request, f"#{job.pk} {job.detail}")
        return job, ""


class ServerView(PluginView):
    TABS = ("overview", "updates", "packages", "software", "users", "services", "jobs")

    def get(self, request, pk, tab="overview"):
        if tab not in self.TABS:
            raise Http404
        srv = get_object_or_404(Server, pk=pk)
        q = request.GET.get("q", "").strip()
        ctx = {"server": srv, "tab": tab, "q": q, "job": srv.active_job, "all": request.GET.get("all") == "1", "admin": accounts.can_manage(request.user)}
        if tab == "users" and not ctx["admin"]:
            raise Http404
        if tab == "updates":
            ctx["rows"] = srv.packages.exclude(new_version="").order_by("-security", "name")
            ctx["held"] = srv.packages.filter(held=True)
        elif tab == "packages":
            rows = srv.packages.exclude(version="")
            if request.GET.get("manual") == "1":
                ctx["manual"], rows = True, rows.filter(manual=True)
            ctx["page"] = page_of(request, rows.filter(name__icontains=q) if q else rows)
        elif tab == "users":
            ctx["accounts_on"] = accounts.switched_on()
            order = {"root": 0, "admin": 1, "root_group": 2, "limited": 3, "user": 4}
            ctx["rows"] = sorted((u for u in srv.users if ctx["all"] or u["human"] or u["level"] != "user"),
                                 key=lambda u: (order[u["level"]], u["uid"]))
        elif tab == "jobs":
            ctx["page"] = page_of(request, Job.seen_by(request.user).filter(server=srv).select_related("user").defer("output"), 50)
        return render(request, TPL + f"server_{tab}.html", ctx)


class InstallView(PluginView):
    """The install command, nothing else."""
    perm = "add_server"

    def get(self, request):
        return render(request, TPL + "install.html", {"command": install_command(request, Settings.load().agent_available)})


class ServerEditView(PluginView):
    perm = "change_server"

    def get(self, request, pk):
        return self.page(request, ServerForm(instance=get_object_or_404(Server, pk=pk)))

    def post(self, request, pk):
        form = ServerForm(request.POST, instance=get_object_or_404(Server, pk=pk))
        if not form.is_valid():
            return self.page(request, form)
        srv = form.save()
        audit.log("edit", srv, request, ", ".join(f"{x}: {form.cleaned_data[x]}" for x in form.changed_data))
        return redirect(srv.get_absolute_url())

    def page(self, request, form):
        return render(request, TPL + "form.html", {"form": form, "title": t("Upraviť server", "Edit server"),
                                                   "back": reverse("plugins:netbox_linux_agent:server", args=[form.instance.pk])})


class ServerDeleteView(PluginView):
    perm = "delete_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        audit.log("delete", None, request, srv.name)
        srv.delete()
        messages.success(request, t(f"Server {srv.name} bol zmazaný.", f"Server {srv.name} was deleted."))
        return redirect("plugins:netbox_linux_agent:servers")


class ServerApproveView(PluginView):
    """New agent: approve = NetBox makes its unique token and the agent downloads it. replace = it is a known server reinstalled."""
    perm = "change_server"

    def post(self, request, pk):
        do = request.POST.get("do")
        with transaction.atomic():
            srv = get_object_or_404(Server.objects.select_for_update().exclude(status="approved"), pk=pk)
            if do == "reject":
                srv.status = "rejected"
                srv.save(update_fields=["status"])
                audit.log("reject", srv, request)
                return redirect("plugins:netbox_linux_agent:servers")
            if do == "replace" and srv.same_host:
                new, srv = srv, srv.same_host
                key_hash, srv.machine, srv.last_inventory = new.key_hash, new.machine, None
                new.delete()
                srv.key_hash = key_hash
            elif do == "approve":
                srv.status = "approved"
            else:
                raise Http404
            srv.save()
            srv.new_token()
            audit.log("approve", srv, request, do if do == "replace" else "")
        messages.success(request, t(f"Server {srv.name} je potvrdený, token si stiahne sám.", f"Server {srv.name} is approved, it downloads its token by itself."))
        return redirect("plugins:netbox_linux_agent:servers")


class ServerTokenView(PluginView):
    """New token, the agent downloads it by itself; the old one ends when the new one is used."""
    perm = "change_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        srv.new_token()
        audit.log("token", srv, request)
        messages.success(request, t("Nový token je vygenerovaný, agent si ho stiahne sám.", "The new token is ready, the agent downloads it by itself."))
        return redirect(srv.get_absolute_url())


class RunView(PluginView):
    perm = "add_job"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        action, packages = request.POST.get("action"), []
        if action not in Job.ACTIONS or action in Job.ACCOUNT_ACTIONS:
            raise Http404
        if action == "update_packages":
            packages = sorted(set(srv.packages.exclude(new_version="").filter(name__in=request.POST.getlist("package")).values_list("name", flat=True)))
            if not packages:
                messages.warning(request, t("Nie je vybraný žiadny balíček.", "No package is selected."))
                return redirect("plugins:netbox_linux_agent:server_tab", pk=pk, tab="updates")
        if action in ("dist_check", "dist_upgrade") and (srv.system.get("manager") != "apt" or not srv.agent_can_all):
            raise Http404
        if action == "reboot" and (not srv.reboot_required or not srv.agent_can_all):
            messages.error(request, t("Tento server reštart nepotrebuje.", "This server does not need a reboot."))
            return redirect(srv.get_absolute_url())
        if action == "dist_upgrade":  # only what the admin saw in the check: the list comes from the database, not from the form
            check = srv.jobs.filter(action__in=("dist_check", "dist_upgrade")).order_by("-pk").first()
            if check is None or check.action != "dist_check" or check.status != "ok" or str(check.pk) != request.POST.get("check"):
                messages.error(request, t("Najprv spusti novú kontrolu dist-upgrade.", "Run a new dist-upgrade check first."))
                return redirect("plugins:netbox_linux_agent:server_tab", pk=pk, tab="updates")
            packages = check.packages
        job, why = queue(srv, action, packages, request)
        if job is None:
            messages.error(request, why)
            return redirect(srv.get_absolute_url())
        if action == "reboot" or not request.user.has_perm("netbox_linux_agent.view_job"):
            return redirect(srv.get_absolute_url())
        return redirect("plugins:netbox_linux_agent:job", pk=job.pk)


class AuditView(PluginView):
    """Who did what, what happened on the servers."""
    perm = "manage_server"

    def get(self, request):
        q, only = request.GET.get("q", "").strip(), request.GET.get("only", "")
        rows = AuditEvent.objects.select_related("server")
        if q:
            rows = rows.filter(Q(username__icontains=q) | Q(server_name__icontains=q) | Q(detail__icontains=q))
        if only == "people":
            rows = rows.exclude(username="")
        elif only == "servers":
            rows = rows.filter(code__startswith="seen_")
        elif only == "failed":
            rows = rows.filter(ok=False)
        return render(request, TPL + "audit.html", {"q": q, "only": only, "page": page_of(request, rows)})


class KeysView(PluginView):
    """All SSH keys of all servers: whose, where."""
    perm = "manage_server"

    def get(self, request):
        on = accounts.switched_on()
        if on and (answer := accounts.gate(request)):
            return answer
        return render(request, TPL + "keys.html", {"on": on, "keys": accounts.all_keys() if on else []})


class AccountBase(PluginView):
    """Administrator + fresh PIN, always."""
    perm = "manage_server"

    def dispatch(self, request, *args, **kwargs):
        if not self.has_permission():
            return self.handle_no_permission()
        if not accounts.switched_on():
            messages.error(request, t("Správa účtov je vypnutá (Nastavenia).", "Management of accounts is switched off (Settings)."))
            return redirect("plugins:netbox_linux_agent:servers")
        return accounts.gate(request) or super().dispatch(request, *args, **kwargs)


class AccountSwitchView(AccountBase):
    """On which servers NetBox may change SSH keys and users. Nothing has to be done on the servers."""

    def get(self, request):
        return render(request, TPL + "account_switch.html", {"rows": Server.objects.filter(status="approved")})

    def post(self, request):
        shown, ticked = request.POST.getlist("shown"), request.POST.getlist("pk")
        for srv in Server.objects.filter(status="approved"):
            on = str(srv.pk) in ticked
            if str(srv.pk) in shown and on != srv.accounts_on:
                Server.objects.filter(pk=srv.pk).update(accounts_on=on)
                audit.log("accounts_on" if on else "accounts_off", srv, request)
        messages.success(request, t("Uložené.", "Saved."))
        return redirect("plugins:netbox_linux_agent:keys")


class AccountView(AccountBase):
    """Add / remove an SSH key, lock / unlock a user, on one or more servers."""

    def dispatch(self, request, *args, **kwargs):
        if kwargs["action"] not in Job.ACCOUNT_ACTIONS:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, action, key="", chosen=None):
        user, fp = request.GET.get("user", ""), request.GET.get("fp", "")
        rows = [{"server": s, "user": u, "value": f"{s.pk}:{u['name']}"} for s, u in accounts.targets(action, user, fp)]
        server = request.GET.get("server", "")
        for r in rows:
            r["ticked"] = r["value"] in chosen if chosen is not None else str(r["server"].pk) == server
        return render(request, TPL + "account.html", {"action": action, "rows": rows, "user": user, "fp": fp, "key": key})

    def post(self, request, action):
        user, fp, key = request.GET.get("user", ""), request.GET.get("fp", ""), request.POST.get("key", "")
        chosen, params = request.POST.getlist("target"), {}
        rows = [(s, u) for s, u in accounts.targets(action, user, fp) if f"{s.pk}:{u['name']}" in chosen]
        try:
            if not rows:
                raise ValueError(t("Nie je vybraný žiadny server.", "No server is selected."))
            if action == "key_add":
                params["key"] = accounts.clean_key(key)
        except ValueError as e:
            messages.error(request, str(e))
            return self.get(request, action, key=key if "PRIVATE" not in key else "", chosen=chosen)
        if action == "key_remove":
            params["fp"] = fp
        jobs = []
        for srv, u in rows:
            job, why = queue(srv, action, [], request, {"user": u["name"], **params})
            if job:
                jobs.append(job)
            else:
                messages.error(request, f"{srv.name}: {why}")
        if len(jobs) == 1 and request.user.has_perm("netbox_linux_agent.view_job"):
            return redirect("plugins:netbox_linux_agent:job", pk=jobs[0].pk)
        if jobs:
            messages.success(request, t(f"Úlohy zaradené: {len(jobs)} z {len(rows)}", f"Jobs queued: {len(jobs)} of {len(rows)}"))
        return redirect("plugins:netbox_linux_agent:jobs")


class PackagesView(PluginView):
    """Which servers have a package (and in which version)."""

    def get(self, request):
        q, upd = request.GET.get("q", "").strip(), request.GET.get("updates") == "1"
        rows = Package.objects.none()
        if q or upd:
            rows = Package.objects.exclude(version="").select_related("server").order_by("name", "server__name", "pk")
            rows = rows.filter(name__icontains=q) if q else rows
            rows = rows.exclude(new_version="") if upd else rows
        return render(request, TPL + "packages.html", {"q": q, "updates": upd, "page": page_of(request, rows)})


class JobsView(PluginView):
    perm = "view_job"

    def get(self, request):
        return render(request, TPL + "jobs.html", {"page": page_of(request, Job.seen_by(request.user).select_related("server", "user").defer("output"), 50)})


class JobView(PluginView):
    perm = "view_job"

    def get(self, request, pk):
        job = get_object_or_404(Job.seen_by(request.user).select_related("server", "user"), pk=pk)
        return render(request, TPL + "job.html", {"job": job, "active": job.status in Job.ACTIVE})


class JobCancelView(PluginView):
    """A waiting job is cancelled. A job the agent already took can be only closed here (server gone for good)."""
    perm = "add_job"

    def post(self, request, pk):
        job = get_object_or_404(Job.seen_by(request.user), pk=pk)
        active = ("queued",) if job.server.online else Job.ACTIVE
        if not Job.objects.filter(pk=pk, status__in=active).update(status="cancelled", finished=timezone.now()):
            messages.error(request, t("Úlohu už prevzal agent, nedá sa zrušiť.", "The agent already took the job, it cannot be cancelled."))
        else:
            audit.log("cancel", job.server, request, f"#{pk} {job.action}")
        return redirect("plugins:netbox_linux_agent:job", pk=pk)


class AgentFetchView(PluginView):
    """Ask GitHub for a newer agent. The servers get it only after "Update the agent"."""
    perm = "change_settings"
    http_method_names = ["post"]

    def post(self, request):
        try:
            version = fetch_latest()
        except FetchError as e:
            messages.error(request, str(e))
        else:
            if version:
                audit.log("agent_fetch", None, request, version)
                messages.success(request, t(f"Agent {version} je stiahnutý. Označ servery a klikni Aktualizovať agenta.",
                                            f"Agent {version} is downloaded. Tick the servers and click Update the agent."))
            else:
                messages.info(request, t("Novšia verzia agenta nie je.", "There is no newer agent."))
        return redirect("plugins:netbox_linux_agent:servers")


class SettingsView(PluginView):
    perm = "change_settings"

    def get(self, request):
        return self.page(request, SettingsForm(instance=Settings.load(), user=request.user, initial=request.session.pop("linux_agent_settings", None)))

    def post(self, request):
        form = SettingsForm(request.POST, instance=Settings.load(), user=request.user)
        if not form.is_valid():
            return self.page(request, form)
        switches = {"pin_integration", "accounts_enabled"} & set(form.changed_data)
        if switches:  # on and off: both need the PIN
            if answer := accounts.gate(request):
                request.session["linux_agent_settings"] = {k: form.cleaned_data[k] for k in form.changed_data}
                messages.info(request, t("Po potvrdení PIN klikni ešte raz na Uložiť.", "After confirming the PIN click Save once more."))
                return answer
            if form.cleaned_data["pin_integration"] and not accounts.would_see(request.user):
                form.add_error("pin_integration", t("V NetBox_UserPIN nemáš prístup k oblasti Linux Agent, vymkol by si sa. Najprv si ho tam nechaj prideliť.",
                                                    "You have no access to the area Linux Agent in NetBox_UserPIN, you would lock yourself out. Get the access there first."))
                return self.page(request, form)
        form.save()
        if form.changed_data:
            audit.log("settings", None, request, ", ".join(f"{x}: {form.cleaned_data[x]}" for x in form.changed_data))
        if switches:
            accounts.area_changed()
            if form.cleaned_data["accounts_enabled"] and "accounts_enabled" in switches:
                return redirect("plugins:netbox_linux_agent:account_switch")
        messages.success(request, t("Uložené.", "Saved."))
        return redirect("plugins:netbox_linux_agent:settings")

    def page(self, request, form):
        return render(request, TPL + "form.html", {"form": form, "title": t("Nastavenia", "Settings"),
                                                   "back": reverse("plugins:netbox_linux_agent:servers")})
