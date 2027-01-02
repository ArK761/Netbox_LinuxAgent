import hashlib
import re
import zoneinfo
from datetime import date as Date
from datetime import datetime, time, timedelta
from urllib.parse import quote, urlencode

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from . import access, accounts, audit, backups, companies, envelope, keylines, logins, mailer, offers, ops, ownpin, persons, plans, restored, rootpw, snapshot, times
from .agent_file import FetchError, fetch_latest
from .forms import (BaseEquipmentForm, BaseOwnForm, CalendarForm, CaretakerForm, CronForm, EnvelopeForm, HoursForm, MailForm, OwnerForm, PersonForm, PersonKeyForm, PersonMailForm, PersonTextsForm, ServerForm, SettingsForm, SourceForm, RootPasswordForm,
                    mirror_url, mirrors)
from .i18n import clock, date, stamp, t
from .models import PIN_MANY, AccessTime, AccountBackup, AccountOwner, AuditEvent, Caretaker, Company, CompanyAccount, CronEntry, Job, KeyOwner, Package, Person, RootPassword, Server, Settings, Source, version_key, version_of
from .version import __version__
from .templatetags.linux_agent import action as action_name

TPL = "netbox_linux_agent/"


@method_decorator(never_cache, name="dispatch")  # keys and persons must not stay in the browser
class PluginView(LoginRequiredMixin, PermissionRequiredMixin, View):
    perm = "view_server"

    def get_permission_required(self):
        return (f"netbox_linux_agent.{self.perm}",)

    def has_permission(self):
        return super().has_permission() and (self.perm != "manage_server" or accounts.can_manage(self.request.user))

    def server(self, pk, **kwargs):
        """The server when this user may see it, otherwise 404: that it exists is not said either."""
        return get_object_or_404(accounts.servers_of(self.request.user), pk=pk, **kwargs)

    def dispatch(self, request, *args, **kwargs):
        answer = self.gated(request, *args, **kwargs)
        if request.method == "GET" and "X-Linux-Agent-Live" in request.headers:
            # The open page asks by itself (base.html). UserPIN restarts its timer at every request, so the session goes
            # back to what is saved: otherwise a page left open would keep the PIN unlocked for ever.
            request.session.__dict__.pop("_session_cache", None)
            request.session.modified = False
        return answer

    def gated(self, request, *args, **kwargs):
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
    """One command, the same for every server also a bare one, no token in it."""
    url = request.build_absolute_uri(reverse("plugins-api:netbox_linux_agent-api:agent"))
    # a bare server: Debian has no curl, and no sudo when root has a password ($(command -v sudo) is then empty)
    return ("command -v curl >/dev/null || { $(command -v sudo) apt-get update; $(command -v sudo) apt-get install -y curl; }; "
            f"curl -fsSL https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/{version}/agent/install.sh"
            f" | $(command -v sudo) bash -s -- --url {url}" + (" --allow-http" if url.startswith("http://") else ""))


class ServersView(PluginView):
    """Production servers; the test ones have their own page and are never counted here."""
    testing, page = False, "servers"

    def get(self, request):
        servers, available = accounts.servers_of(request.user), Settings.load().agent_available
        rows = list(servers.filter(status="approved", testing=self.testing))
        held = dict(Package.objects.filter(held=True).order_by().values_list("server").annotate(Count("pk")))
        for s in rows:  # one query for all, not one for every server
            s.agent_available, s.n_held = available, held.get(s.pk, 0)
        return render(request, TPL + "servers.html", {
            "admin": accounts.can_manage(request.user), "rows": rows, "testing": self.testing,
            "waiting": servers.filter(status="pending") if not self.testing else [], "rejected": servers.filter(status="rejected") if not self.testing else [],
            "known": servers.filter(status="approved").order_by("name").only("pk", "name") if not self.testing else [],
            "others": servers.filter(status="approved", testing=False).order_by("name") if self.testing else [],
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
        rows = [s for s in accounts.servers_of(request.user).filter(pk__in=ids, enabled=True) if action != "update_agent" or s.agent_old]
        skipped = [s.name for s in rows if s.no_update] if action in Job.UPDATE_ACTIONS else []
        n = sum(1 for s in rows if s.name not in skipped and queue(s, action, [], request)[0])
        if skipped:
            messages.warning(request, t("Vynechané, majú zapnuté NEAKTUALIZOVAŤ: ", "Skipped, DO NOT UPDATE is on: ") + ", ".join(skipped))
        messages.success(request, t(f"Úlohy zaradené: {n} z {len(ids)}", f"Jobs queued: {n} of {len(ids)}"))
        return redirect(f"plugins:netbox_linux_agent:{self.page}")


def queue(server, action, packages, request, params=None, line=False, confirmed=False, ended=False):
    """(job or None, why not). One active job per server; line = wait behind it (keys of an ended person, more users of one server at once);
    confirmed = PIN + 2FA (cron and uninstalling: the PIN) were entered for this action; ended = the key of an ended person, the only thing that may happen to a frozen account."""
    whole = request is None or accounts.can_manage(request.user)
    if not whole and not accounts.servers_of(request.user).filter(pk=server.pk).exists():
        return None, t("Na tento server nemáš právo.", "You have no right to this server.")
    if server.status != "approved" or not server.enabled:
        return None, t("Server je vypnutý.", "The server is switched off.")
    if server.agent_wrong and action != "update_agent" and not line:  # what waits in the line goes only to the right agent
        return None, t("Na serveri beží iný agent, NetBox mu nič neposiela. Počkaj, kým bude späť správny.", "Another agent runs on the server, NetBox sends nothing to it. Wait until the right one is back.")
    if action in Job.ACCOUNT_ACTIONS:
        if not (server.accounts_on and server.allow_accounts):
            return None, t("Správa účtov nie je na serveri zapnutá.", "Managing of accounts is not switched on for the server.")
    elif action != "refresh" and not server.allow_updates:
        return None, t("Aktualizácie sú na serveri zakázané (ALLOW_UPDATES=no).", "Updates are switched off on the server (ALLOW_UPDATES=no).")
    if action == "update_agent" and not server.allow_self_update:
        return None, t("Aktualizácia agenta je na serveri zakázaná (ALLOW_SELF_UPDATE=no) alebo je agent príliš starý.",
                       "The update of the agent is switched off on the server (ALLOW_SELF_UPDATE=no) or the agent is too old.")
    with transaction.atomic():
        now = Server.objects.select_for_update().get(pk=server.pk)
        if now.no_update and action in Job.UPDATE_ACTIONS:
            return None, t("Server má zapnuté NEAKTUALIZOVAŤ: ", "DO NOT UPDATE is on: ") + now.no_update_reason
        if action in Job.TEST_ACTIONS and not now.testing:
            return None, t("Zatiaľ to ide iba na testovacích serveroch.", "For now it works only on test servers.")
        if action in Job.ACCOUNT_ACTIONS and action not in ops.FREE and (params or {}).get("user") in now.frozen and not (ended and action == "key_pause" or confirmed and action in ("prog_inner", "prog_who")):
            return None, t("Prevádzkový účet je zamrazený. Najprv ho odomkni na záložke s kladivkom.", "The operational account is frozen. Unlock it first in the tab with the hammer.")
        if action in ("user_delete", "user_leftover", "backup_open", "backup_restore", "backup_delete", "prog_add", "prog_inner", "prog_who", "sudo_set", "cron_apply", "cron_restore", "cron_drop", "plans_back") and not confirmed:
            return None, t("Treba PIN a 2FA.", "PIN and 2FA are needed.")
        if action == "base_apply" and (params or {}).get("remove") and now.base.get("drop") and not confirmed:  # uninstalling (owner, 0.9.62; on all servers since 0.9.70)
            return None, t("Treba PIN.", "The PIN is needed.")
        if server.active_job and not line:
            return None, t("Na serveri už jedna úloha beží alebo čaká.", "A job is already running or waiting on this server.")
        base = now.base if action == "base_apply" and now.base.get("params") == params else {}
        job = Job.objects.create(server=server, action=action, packages=packages, user=request.user, params=params or {}, plan={"install": base["install"], "cron": base["cron"], "mirror": base.get("mirror", {}).get("to", "")} if base else {})
        if not whole and not Job.objects.restrict(request.user, "add").filter(pk=job.pk).exists():  # a constraint of the NetBox permission
            job.delete()
            return None, t("Na túto úlohu nemáš právo.", "You have no right to this job.")
        audit.log("job_" + action, server, request, f"#{job.pk} {job.detail}")
        return job, ""


class ServerView(PluginView):
    TABS = ("overview", "updates", "packages", "software", "users", "services", "jobs", "audit")

    def get(self, request, pk, tab="overview"):
        if tab not in self.TABS:
            raise Http404
        srv = self.server(pk)
        q = request.GET.get("q", "").strip()
        ctx = {"server": srv, "tab": tab, "q": q, "job": srv.active_job, "all": request.GET.get("all") == "1", "admin": accounts.can_manage(request.user)}
        if ctx["admin"]:
            ctx["restored"] = restored.differences(srv)
        if tab in ("users", "audit") and not ctx["admin"]:
            raise Http404
        if tab == "updates":
            ctx["rows"] = srv.packages.exclude(new_version="").order_by("-security", "name")
            ctx["held"] = srv.packages.filter(held=True)
        elif tab == "packages":
            rows = srv.packages.exclude(version="", held=False)  # a held package that is not installed is shown too (owner, 0.9.27)
            if request.GET.get("manual") == "1":
                ctx["manual"], rows = True, rows.filter(manual=True)
            ctx["page"] = page_of(request, rows.filter(name__icontains=q) if q else rows)
        elif tab == "users":  # joined with Access in 0.9.30; only without managing of accounts it is shown here, to read
            if accounts.switched_on() and srv.status == "approved":
                return redirect("plugins:netbox_linux_agent:access", pk=pk)
            ctx.update(access.everybody(srv))
        elif tab == "audit":  # the small audit, only this server (owner); the big one is AuditView
            ctx["only"] = request.GET.get("only", "")
            ctx["page"] = page_of(request, audit_filter(audit_of(srv).select_related("person"), q, ctx["only"]))
        elif tab == "jobs":
            ctx["page"] = page_of(request, Job.seen_by(request.user).filter(server=srv).select_related("user").defer("output"), 50)
        return render(request, TPL + f"server_{tab}.html", ctx)


class InstallView(PluginView):
    """The install command, nothing else."""
    perm = "manage_server"

    def get(self, request):
        return render(request, TPL + "install.html", {"command": install_command(request, max(Settings.load().agent_available, __version__, key=version_key))})


class ServerEditView(PluginView):
    perm = "manage_server"

    def get(self, request, pk):
        return self.page(request, ServerForm(instance=get_object_or_404(Server, pk=pk), user=request.user))

    def post(self, request, pk):
        form = ServerForm(request.POST, instance=get_object_or_404(Server, pk=pk), user=request.user)
        if not form.is_valid():
            return self.page(request, form)
        if "no_update" in form.changed_data:
            form.instance.no_update_since = timezone.now() if form.instance.no_update else None
        with transaction.atomic():
            Server.objects.select_for_update().get(pk=pk)  # queue() waits for the same lock
            srv = form.save()
            if srv.no_update:  # what the agent did not take yet is not going to run
                for job in srv.jobs.filter(status="queued", action__in=Job.UPDATE_ACTIONS):
                    job.status, job.finished = "cancelled", timezone.now()
                    job.save(update_fields=["status", "finished"])
                    audit.log("cancel", srv, request, f"#{job.pk} {job.action}")
        audit.log("edit", srv, request, ", ".join(f"{x}: {form.cleaned_data[x]}" for x in form.changed_data))
        return redirect(srv.get_absolute_url())

    def page(self, request, form):
        return render(request, TPL + "form.html", {"form": form, "srv": form.instance, "title": t("Upraviť server", "Edit server"),
                                                   "back": reverse("plugins:netbox_linux_agent:server", args=[form.instance.pk])})


class TestingView(ServersView):
    """Test servers: the same table, and which servers they are."""
    testing, page = True, "testing"

    def post(self, request):
        if "mark" not in request.POST and "unmark" not in request.POST:
            return super().post(request)
        if not accounts.can_manage(request.user):
            return self.handle_no_permission()
        on = "mark" in request.POST
        pk = request.POST["mark" if on else "unmark"]
        srv = get_object_or_404(Server, status="approved", pk=pk if pk.isdecimal() else 0)
        if srv.testing != on:
            Server.objects.filter(pk=srv.pk).update(testing=on)
            audit.log("edit", srv, request, f"testing: {on}")
        return redirect("plugins:netbox_linux_agent:testing")


class ServerNoUpdateView(PluginView):
    """After half a year: the reason is still true."""
    perm = "manage_server"
    http_method_names = ["post"]

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, no_update=True)
        Server.objects.filter(pk=pk).update(no_update_since=timezone.now())
        audit.log("no_update_ok", srv, request, srv.no_update_reason)
        return redirect("plugins:netbox_linux_agent:server_tab", pk=pk, tab="updates")


class ServerDeleteView(PluginView):
    perm = "manage_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk)
        if why := accounts.confirm_server(request):
            audit.log("server_refused", srv, request, "delete", ok=False)
            messages.error(request, why)
            return redirect(srv.get_absolute_url())
        audit.log("delete", None, request, srv.name)
        srv.delete()
        messages.success(request, t(f"Server {srv.name} bol zmazaný.", f"Server {srv.name} was deleted."))
        return redirect("plugins:netbox_linux_agent:testing" if srv.testing else "plugins:netbox_linux_agent:servers")


class ServerApproveView(PluginView):
    """New agent: approve = NetBox makes its unique token and the agent downloads it. replace = it is a known server reinstalled.
    Only the managers of the servers and with the PIN: whoever does it decides which machine gets the jobs and the keys."""
    perm = "manage_server"

    def post(self, request, pk):
        do = request.POST.get("do")
        if do in ("approve", "replace") and (why := accounts.confirm_server(request)):
            audit.log("server_refused", get_object_or_404(Server, pk=pk), request, do, ok=False)
            messages.error(request, why)
            return redirect("plugins:netbox_linux_agent:servers")
        with transaction.atomic():
            srv = get_object_or_404(Server.objects.select_for_update().exclude(status="approved"), pk=pk)
            if do == "reject":
                srv.status = "rejected"
                srv.save(update_fields=["status"])
                audit.log("reject", srv, request)
                return redirect("plugins:netbox_linux_agent:servers")
            if do == "replace":  # the record stays with everything it has, only the token is new
                old = request.POST.get("old", "")
                new, srv = srv, get_object_or_404(Server.objects.select_for_update().filter(status="approved"), pk=old if old.isdecimal() else 0)
                if srv.online:  # two machines cannot be one server: a reinstalled one is silent
                    messages.error(request, t(f"Server {srv.name} žije, nie je preinštalovaný. Naposledy sa ozval {stamp(srv.last_seen)}.",
                                              f"The server {srv.name} is alive, it was not installed again. Its last contact was {stamp(srv.last_seen)}."))
                    audit.log("server_refused", srv, request, f"{new.name} {new.ip}: replace", ok=False)
                    return redirect("plugins:netbox_linux_agent:servers")
                srv.restored, srv.stamp = restored.remember(srv, "new"), 0
                key_hash, srv.machine, srv.last_inventory = new.key_hash, new.machine, None
                new.delete()
                srv.key_hash = key_hash
                rootpw.reinstalled(srv)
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
    perm = "manage_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        srv.new_token()
        audit.log("token", srv, request)
        messages.success(request, t("Nový token je vygenerovaný, agent si ho stiahne sám.", "The new token is ready, the agent downloads it by itself."))
        return redirect(srv.get_absolute_url())


class RunView(PluginView):
    perm = "add_job"

    def post(self, request, pk):
        srv = self.server(pk)
        action, packages = request.POST.get("action"), []
        if action not in Job.ACTIONS or action in Job.ACCOUNT_ACTIONS + Job.BASE_ACTIONS + Job.CRON_ACTIONS + Job.SOURCE_ACTIONS:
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
        tab = request.GET.get("tab", "") if action in ("refresh", "reboot", "update_agent") else "updates"
        return redirect("plugins:netbox_linux_agent:server_tab", pk=pk, tab=tab) if tab in ServerView.TABS[1:] else redirect(srv.get_absolute_url())  # LiveView shows it there


class RestoredView(PluginView):
    """Closes the message that the server was restored."""
    perm = "manage_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        if srv.restored:
            Server.objects.filter(pk=pk).update(restored={})
            audit.log("restored_closed", srv, request)
        return redirect(srv.get_absolute_url())


class AlarmView(PluginView):
    """Closes the message that somebody changed the file of the agent; while a wrong agent runs there or the server is being compared it stays.
    What is different on the server is accepted only with the PIN (owner, 0.9.78)."""
    perm = "manage_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        if srv.compared:
            if not srv.compared["ready"]:
                messages.error(request, t("Server sa ešte porovnáva, chvíľu počkaj.", "The server is still being compared, wait a moment."))
            elif why := accounts.confirm(request, second=False):
                audit.log("changed_refused", srv, request, ok=False)
                messages.error(request, why)
            elif isinstance(rows := snapshot.accept(srv, request.POST.get("seen", "")), str):
                messages.error(request, rows)
            else:
                for x in rows[:50]:
                    audit.log("changed_ok", srv, request, snapshot.short(x))
                audit.log("alarm_closed", srv, request)
                messages.success(request, t("Zmeny sú akceptované. Na serveri sa nič nemenilo.", "The changes are accepted. Nothing was changed on the server."))
        elif srv.agent_alarm.get("back"):
            Server.objects.filter(pk=pk).update(agent_alarm={})
            audit.log("alarm_closed", srv, request)
        return redirect(srv.get_absolute_url())


class KernelView(PluginView):
    """The missing package that brings new kernels, one click and nothing else of the basic equipment."""
    perm = "manage_server"

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        if name := srv.system.get("kernel_missing"):
            why = queue(srv, "base_apply", [], request, {"packages": [], "time": "", "minutes": 5, "mirrors": {}, "kernel": name})[1]
            if why:
                messages.error(request, why)
        return redirect(srv.get_absolute_url())


class LiveView(PluginView):
    """What is running now, for the strip on the top of the pages (base.html). ids = jobs the page already shows, also when they have ended."""
    MOST = 8

    def get(self, request):
        ids = [int(x) for x in request.GET.get("ids", "").split(",")[:50] if x.isdecimal()]
        rows, server = Job.seen_by(request.user), request.GET.get("server", "")
        rows = rows.filter(server=server) if server.isdecimal() else rows.filter(user=request.user)
        fresh = {} if server.isdecimal() else {"created__gt": timezone.now() - timedelta(minutes=10)}  # a job for a server that is off would hang in the lists for ever
        active = rows.filter(status__in=Job.ACTIVE, **fresh).order_by("pk").values_list("pk", flat=True)[:self.MOST]
        jobs = rows.filter(pk__in={*active, *ids}).select_related("server").order_by("pk")
        return JsonResponse({"jobs": [self.row(request, job, not server.isdecimal()) for job in jobs], "state": self.state(server, accounts.servers_of(request.user))})

    @staticmethod
    def state(server, servers):
        """Changes when an agent sent something new or went off: then the page draws its parts again."""
        rows = servers.filter(pk=server) if server.isdecimal() else servers.exclude(status="rejected")
        limit = timezone.now() - timedelta(seconds=max(180, 3 * Settings.load().interval))  # as Server.online
        text = repr([(*row, bool(seen and seen > limit)) for *row, seen in rows.order_by("pk").values_list("pk", "status", "testing", "last_inventory", "last_seen")])
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    @staticmethod
    def row(request, job, with_name):
        end, look = job.status not in Job.ACTIVE, job.action in ("dist_check", "dist_upgrade")
        if job.status == "queued":
            srv = job.server
            left = max(1, int((srv.last_seen - timezone.now()).total_seconds()) + Settings.load().interval) if srv.online else 0
            state = t(f"čaká, agent sa ozve do {left} s", f"waiting, the agent reports in {left} s") if left else t("čaká, server je offline", "waiting, the server is offline")
        else:
            state = {"ok": t("hotovo", "done"), "failed": t("nepodarilo sa", "failed"), "cancelled": t("zrušené", "cancelled")}.get(
                job.status, t("server sa reštartuje", "the server is rebooting") if job.action == "reboot" else t("beží", "running"))
        lines = [x for x in job.output.splitlines() if x.strip()]
        name = t("Doplnenie jadra", "Install the kernel package") if job.params.get("kernel") else action_name(job.action)
        return {"id": job.pk, "title": (f"{job.server.name}: " if with_name else "") + name + (f": {job.detail[:150]}" if job.detail else ""), "state": state, "end": end,
                "color": {"ok": "success", "failed": "danger", "cancelled": "secondary"}.get(job.status, "info"), "gone": job.status in ("ok", "cancelled") and not (look and job.status == "ok"),
                "text": lines[-1][:300] if lines and job.status in ("running", "failed") else "", "link": t("Pozrieť výsledok", "See the result") if end else t("Podrobnosti", "Details"),
                "url": reverse("plugins:netbox_linux_agent:job", args=[job.pk]) if request.user.has_perm("netbox_linux_agent.view_job") else ""}


def audit_of(server):
    """The small audit: what happened on this server, and what concerns no single server but a person with an account here (her mails, key, PIN)."""
    people = AccountOwner.objects.filter(server=server, service=False).values("person")
    return AuditEvent.objects.filter(Q(server=server) | Q(server=None, server_name="", person__in=people))


def audit_filter(rows, q, only):
    """The same search and choice for the big audit and the one of a server."""
    if q:
        rows = rows.filter(Q(username__icontains=q) | Q(server_name__icontains=q) | Q(detail__icontains=q) | Q(account__icontains=q) | Q(target__icontains=q)
                           | Q(person__name__icontains=q) | Q(person_login__icontains=q))
    if only == "people":
        rows = rows.exclude(username="", person=None)
    elif only == "servers":
        rows = rows.filter(Q(code__startswith="seen_") | Q(code__startswith="ev_"))
    elif only == "logins":
        rows = rows.filter(Q(code__in=("ev_login", "ev_logout", "ev_login_failed", "ev_switch", "ev_switch_failed", "ev_console", "ev_console_end")) | Q(code__startswith="seen_code_"))
    elif only == "failed":
        rows = rows.filter(Q(ok=False) | Q(code="seen_code_blocked"))
    return rows


class AuditView(PluginView):
    """Who did what, what happened on the servers."""
    perm = "manage_server"

    def get(self, request):
        get = {k: request.GET.get(k, "").strip() for k in ("q", "only", "company", "person", "server", "since", "until")}
        q, only, rows = get["q"], get["only"], AuditEvent.objects.select_related("server", "person")
        if get["company"].isdecimal() and (company := Company.objects.filter(pk=get["company"]).first()):
            rows = companies.history(company).select_related("server", "person")
        for name in ("person", "server"):
            if get[name].isdecimal():
                rows = rows.filter(**{name: get[name]})
        if since := parse_day(get["since"]):
            rows = rows.filter(created__gte=since)
        if until := parse_day(get["until"]):
            rows = rows.filter(created__lt=until + timedelta(days=1))
        return render(request, TPL + "audit.html", {
            **get, "page": page_of(request, audit_filter(rows, q, only)), "companies": Company.objects.all(), "persons": Person.objects.all(), "servers": Server.objects.filter(status="approved")})


def parse_day(text):
    try:
        return timezone.make_aware(datetime.strptime(text, "%Y-%m-%d"))
    except (ValueError, OverflowError):
        return None


class KeysView(PluginView):
    """All SSH keys of all servers: whose, where."""
    perm = "manage_server"

    def get(self, request):
        on = accounts.switched_on()
        keys = accounts.all_keys() if on else []
        able = {(s.pk, u["name"]) for s, u in accounts.targets("key_add")} if on else set()
        for k in keys:
            k["rows"] = [{"server": s, "user": u, "paused": paused, "frozen": u in s.frozen, "value": f"{s.pk}:{u}", "able": (s.pk, u) in able,
                          "can": "resume" if paused else "pause" if paused is False else ""} for s, u, paused in k["places"]]
            k["n_servers"], k["n_paused"] = len({s.pk for s, u, p in k["places"]}), sum(1 for x in k["places"] if x[2])
        return render(request, TPL + "keys.html", {"on": on, "keys": keys})


class AccountBase(PluginView):
    """Administrator + PIN, always."""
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


class AccountsHereView(AccountBase):
    """The same switch for one server only, from its own page. GET = back from the PIN or the code from the phone."""

    def get(self, request, pk):
        return render(request, TPL + "accounts_here.html", {"server": get_object_or_404(Server, pk=pk, status="approved")})

    def post(self, request, pk):
        srv, on = get_object_or_404(Server, pk=pk, status="approved"), request.POST.get("on") == "1"
        if on != srv.accounts_on:
            Server.objects.filter(pk=pk).update(accounts_on=on)
            audit.log("accounts_on" if on else "accounts_off", srv, request)
        return redirect("plugins:netbox_linux_agent:access", pk=pk)


class AccountView(AccountBase):
    """Add / remove an SSH key, lock / unlock a user, on one or more servers."""

    def dispatch(self, request, *args, **kwargs):
        if kwargs["action"] not in Job.ACCOUNT_ACTIONS or kwargs["action"].startswith(("user_add", "user_check", "user_delete", "user_leftover", "backup_", "root_", "login_", "sys_", "prog_", "sudo_")):
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    @staticmethod
    def targets(request, action, user, fp):
        """?server= : opened from the page of a server, so only that one is here."""
        server = request.GET.get("server", "")
        return [(s, u) for s, u in accounts.targets(action, user, fp) if not server or str(s.pk) == server]

    def get(self, request, action, key="", chosen=None, person="", service=False, known=""):
        user, fp = request.GET.get("user", ""), request.GET.get("fp", "")
        rows = [{"server": s, "user": u, "value": f"{s.pk}:{u['name']}"} for s, u in self.targets(request, action, user, fp)]
        server = request.GET.get("server", "")
        for r in rows:
            r["ticked"] = r["value"] in chosen if chosen is not None else str(r["server"].pk) == server
        back = at_account(server, user) if user and any(str(r["server"].pk) == server for r in rows) else reverse("plugins:netbox_linux_agent:keys")
        return render(request, TPL + "account.html", {"back": back,
            "action": action, "rows": rows, "user": user, "fp": fp, "key": key, "service": service, "person": str(person or request.GET.get("person", "")),
            "known": known or fp, "offer": keylines.offer() if action == "key_add" else [], "nobody": action == "key_add" and fp and not KeyOwner.objects.filter(fp=fp).exists(), "persons": Person.objects.filter(ended=None) if action == "key_add" else []})

    def post(self, request, action):
        user, fp, key = request.GET.get("user", ""), request.GET.get("fp", ""), request.POST.get("key", "")
        chosen, params = request.POST.getlist("target"), {}
        person, service, known = request.POST.get("person", ""), "service" in request.POST, request.POST.get("known", "")
        rows = [(s, u) for s, u in self.targets(request, action, user, fp) if f"{s.pk}:{u['name']}" in chosen]
        try:
            if not rows:
                raise ValueError(t("Nie je vybraný žiadny server.", "No server is selected."))
            if action == "key_add":
                if known:  # already on another server: the job has only its fingerprint, the agent gets the key itself
                    k = next((k for k in keylines.offer() if k["fp"] == known and not k["why"]), None)
                    if k is None:
                        raise ValueError(t("Tento kľúč sa preniesť nedá.", "This key cannot be carried."))
                    params, key_fp = {"known": True, "fp": known, "comment": k["comment"]}, known
                else:
                    params["key"] = accounts.clean_key(key)
                    key_fp = accounts.key_info(params["key"])["fp"]
                owner = Person.objects.filter(pk=person if person.isdecimal() else 0, ended=None).first()
                if owner is None:
                    raise ValueError(t("Vyber, komu kľúč patrí.", "Choose whose key it is."))
                now = KeyOwner.objects.filter(fp=key_fp).select_related("person").first()
                if now and now.person_id != owner.pk:
                    raise ValueError(t(f"Tento kľúč už patrí: {now.person}.", f"This key already belongs to: {now.person}."))
                if now and now.mailed:
                    raise ValueError(t("Kľúč poslaný osobe mailom sa na server pridá až spolu s kódom z mobilu (verzia 0.9.0).",
                                       "A key mailed to a person goes to a server only together with the code from the phone (version 0.9.0)."))
        except ValueError as e:
            messages.error(request, str(e))
            return self.get(request, action, key=key if "PRIVATE" not in key else "", chosen=chosen, person=person, service=service, known=known)
        if action in ("key_remove", "key_pause", "key_resume"):
            params["fp"] = fp
        jobs, queued = [], set()
        for srv, u in rows:
            # more users of one server ticked: the next ones wait behind the first
            job, why = queue(srv, action, [], request, {"user": u["name"], **params}, line=srv.pk in queued)
            if job:
                jobs.append(job)
                queued.add(srv.pk)
            else:
                messages.error(request, f"{srv.name}: {why}")
        if jobs and action == "key_add" and (now is None or now.service != service):
            KeyOwner.objects.update_or_create(fp=key_fp, defaults={"person": owner, "service": service})
            audit.log("owner", None, request, f"{key_fp} -> {owner.login}{' (' + t('služba', 'service') + ')' if service else ''}")
        if len(jobs) == 1:
            return redirect(at_account(jobs[0].server_id, jobs[0].params["user"]))
        if jobs:
            messages.success(request, t(f"Úlohy zaradené: {len(jobs)} z {len(rows)}", f"Jobs queued: {len(jobs)} of {len(rows)}"))
        return redirect("plugins:netbox_linux_agent:jobs")


def at_account(pk, name):
    """The tab Access with this account unfolded; a frozen account is in the tab with the hammer."""
    tab = "ops" if Server.objects.filter(pk=pk, frozen__has_key=name).exists() else "access"
    return f"{reverse(f'plugins:netbox_linux_agent:{tab}', args=[pk])}#acc-{quote(name, safe='')}"


class AccountOnServer(AccountBase):
    """A page about one account of one server (?user=)."""

    def dispatch(self, request, *args, **kwargs):
        self.srv = get_object_or_404(Server, pk=kwargs["pk"], status="approved") if self.has_permission() else None
        self.user = request.GET.get("user", "")
        if self.srv and self.user not in {u["name"] for u in self.srv.users} | set(self.srv.frozen) | set(self.srv.caretakers.values_list("username", flat=True)):
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def back(self):
        return next_page(self.request) or at_account(self.srv.pk, self.user)


class CaretakersView(AccountOnServer):
    """Who looks after the account: departments, and who of their people is the main one or solves and adds things (owner, 0.9.54). Every click is saved at once."""

    def rows(self):
        return Caretaker.objects.filter(server=self.srv, username=self.user)

    def care(self):
        return companies.caretakers(server=self.srv, username=self.user).get((self.srv.pk, self.user))

    def people(self, request, care):
        """Only whom this administrator may see in NetBox."""
        from tenancy.models import Contact

        people = companies.care_people(care)
        seen = set(Contact.objects.restrict(request.user, "view").filter(pk__in=[p["pk"] for p in people]).values_list("pk", flat=True))
        return [p for p in people if p["pk"] in seen]

    def get(self, request, pk):
        care = self.care()
        form = CaretakerForm(user=request.user)
        chosen = care["pks"] if care else set()
        return render(request, TPL + "caretakers.html", {"server": self.srv, "user": self.user, "back": self.back(), "care": care, "people": self.people(request, care),
                                                         "groups": sorted(((g.pk, form.fields["groups"].label_from_instance(g), g.pk in chosen) for g in form.fields["groups"].queryset), key=lambda x: x[1].lower())})

    def post(self, request, pk):
        with transaction.atomic():
            Server.objects.select_for_update().get(pk=self.srv.pk)
            role = next((x for x in ("main", "works") if x in request.POST), "")
            if role:
                p = next((p for p in self.people(request, self.care()) if str(p["pk"]) == request.POST[role]), None)
                if p is None:
                    raise Http404
                if role == "main":  # only one
                    self.rows().filter(role="main").delete()
                self.rows().filter(contact=p["pk"]).delete()
                if p["role"] != role:  # the second click takes it away
                    Caretaker.objects.create(server=self.srv, username=self.user, contact_id=p["pk"], role=role)
            else:
                form = CaretakerForm(request.POST, user=request.user)
                if not form.is_valid():
                    raise Http404
                # what this administrator may not see in NetBox stays as it is
                self.rows().filter(group__in=form.fields["groups"].queryset).delete()
                Caretaker.objects.bulk_create([Caretaker(server=self.srv, username=self.user, group=g) for g in form.cleaned_data["groups"]])
                care = self.care() if self.rows().exclude(group=None).exists() else None
                stay = [p["pk"] for p in companies.care_people(care) if p["role"]]
                self.rows().filter(group=None).exclude(contact__in=stay).delete()  # their department is gone from here
            audit.log("caretakers", self.srv, request, f"{self.user}: {companies.care_text(self.care())}")
        return redirect(request.get_full_path())


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class DeleteAccountView(AccountOnServer):
    """First the agent only looks what the account is connected with, then PIN + 2FA, a backup and the deletion."""

    def checked(self):
        return Job.objects.filter(server=self.srv, action="user_check", params__user=self.user, created__gte=timezone.now() - timedelta(hours=1)).order_by("-pk").first()

    def get(self, request, pk, folder=""):
        u = next((x for x in self.srv.users if x["name"] == self.user), None)
        if u is None or not accounts.may_delete(self.srv, u):
            messages.warning(request, t(f"Účet {self.user} sa zmazať nedá.", f"The account {self.user} cannot be deleted."))
            return redirect("plugins:netbox_linux_agent:access", pk=pk)
        job = self.checked()
        res = backups.links(job.output if job and job.status == "ok" else "")
        deleting = Job.objects.filter(server=self.srv, action="user_delete", params__user=self.user, status__in=Job.ACTIVE).exists()
        return render(request, TPL + "account_delete.html", {"fresh": backups.fresh(self.srv, self.user), "owner": Settings.load().mail_owner and AccountOwner.objects.filter(server=self.srv, username=self.user, service=False).select_related("person").first(), "srv": self.srv, "only": self.srv.pk, "user": self.user, "check": job, "waiting": deleting or bool(job and job.status in Job.ACTIVE),
                                                              "ready": bool(job and job.status == "ok" and not res["stop"]), "res": res, "size": res["size"] * 1024, "dir": folder or backups.DIR,
                                                              "back": at_account(pk, self.user), "mail_to": backups.mail_people(request.user)})

    def post(self, request, pk):
        u = next((x for x in self.srv.users if x["name"] == self.user), None)
        if u and request.POST.get("do") == "leftover" and accounts.may_sweep(self.srv, u):  # the bin right at the line, PIN + 2FA (owner, 0.9.76)
            if why := accounts.confirm(request):
                audit.log("critical_refused", self.srv, request, f"user_leftover {self.user}", ok=False)
            else:
                why = queue(self.srv, "user_leftover", [], request, {"user": self.user}, confirmed=True)[1]
            if why:
                messages.error(request, why)
            return redirect("plugins:netbox_linux_agent:access", pk=pk)
        if u is None or not accounts.may_delete(self.srv, u):
            raise Http404
        if request.POST.get("do") == "check":
            why = queue(self.srv, "user_check", [], request, {"user": self.user})[1]
            if why:
                messages.error(request, why)
            return redirect(request.get_full_path())
        job, folder, fresh = self.checked(), request.POST.get("dir", ""), request.POST.get("do") == "fresh"
        try:
            if fresh:
                if not backups.fresh(self.srv, self.user):
                    raise ValueError(t("Bez zálohy sa tento účet zmazať nedá.", "This account cannot be deleted without a backup."))
            elif not job or job.status != "ok" or backups.links(job.output)["stop"]:
                raise ValueError(t("Najprv nechaj agenta skontrolovať väzby.", "First let the agent check the connections."))
            folder = "" if fresh else backups.good_dir(folder)
            if why := accounts.confirm(request):
                audit.log("critical_refused", self.srv, request, f"user_delete {self.user}", ok=False)
                raise ValueError(why)
        except ValueError as e:
            messages.error(request, str(e))
            return self.get(request, pk, folder)
        with transaction.atomic():
            rec = backups.new(self.srv, self.user, request, "" if fresh else job.output)
            why = queue(self.srv, "user_delete", [], request, {"user": self.user, "backup": rec.pk, **({"fresh": True} if fresh else {"dir": folder})}, confirmed=True)[1]
            if why:
                transaction.set_rollback(True)
        if why:
            messages.error(request, why)
        return redirect("plugins:netbox_linux_agent:access", pk=pk)


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class BackupView(AccountBase):
    """One backup of a deleted account: where it is, decrypt it, bring the account back, delete the backup."""

    def rec(self, pk, number):
        return get_object_or_404(AccountBackup.objects.exclude(path="").select_related("server", "person"), pk=number, server=pk)

    def get(self, request, pk, number):
        rec = self.rec(pk, number)
        jobs = Job.objects.filter(server=rec.server, action="backup_list", params__backup=rec.pk)
        if not rec.files and not jobs.exists():  # a backup made by 0.9.7: the agent reads the list by itself, it changes nothing
            queue(rec.server, "backup_list", [], request, {"backup": rec.pk, "user": rec.username})
        rows, (level, own) = rec.files.get("files", []), backups.advice(rec)
        return render(request, TPL + "backup.html", {"b": rec, "back": reverse("plugins:netbox_linux_agent:access", args=[pk]) + "#la-backups", "advice": level, "mail_to": backups.mail_people(request.user), "reading": jobs.filter(status__in=Job.ACTIVE).exists(), "own": own, "srv": rec.server, "only": pk, "scripts": [x for x in rows if x[2]], "others": [x for x in rows if not x[2] and x[0].startswith("/home/")],
                                                     "outside": [x for x in rows if not x[2] and not x[0].startswith("/home/")],
                                                     "more": rec.files.get("total", 0) - len(rows), "res": backups.links(rec.report)})

    def post(self, request, pk, number):
        rec, action = self.rec(pk, number), backups.ACTIONS.get(request.POST.get("do"))
        if not action:
            raise Http404
        why = "" if action == "backup_list" else accounts.confirm(request)  # looking needs only the PIN of the page (owner, 0.9.10)
        if why:
            audit.log("critical_refused", rec.server, request, f"{action} {rec.username}", ok=False)
        else:
            why = queue(rec.server, action, [], request, {"backup": rec.pk, "user": rec.username}, confirmed=True)[1]
        if why:
            messages.error(request, why)
            return self.get(request, pk, number)
        return redirect("plugins:netbox_linux_agent:access", pk=pk) if action == "backup_delete" else redirect(request.path)


class ImportantView(AccountBase):
    """All important accounts: the operational ones and those somebody looks after."""

    def get(self, request):
        q, group = request.GET.get("q", "").strip().lower(), request.GET.get("group", "")
        who, paths, inside = companies.caretakers(), companies.group_paths(), None
        if group.isdecimal() and int(group) in paths:  # with everything under it
            inside = {pk for pk, path in paths.items() if path == paths[int(group)] or path.startswith(paths[int(group)] + " / ")}
        company = {(a.server_id, a.username): a.company for a in CompanyAccount.objects.select_related("company")}
        rows = []
        for srv in Server.objects.filter(status="approved").order_by("name"):
            there = {u["name"] for u in srv.users}
            for name in sorted(set(srv.frozen) | {u for s, u in who if s == srv.pk} | {u for s, u in company if s == srv.pk}):
                row = {"server": srv, "user": name, "frozen": name in srv.frozen, "who": who.get((srv.pk, name)), "company": company.get((srv.pk, name)), "gone": name not in there}
                if inside is not None and not inside & (row["who"]["pks"] if row["who"] else set()):
                    continue
                if q and q not in " ".join([srv.name, name, str(row["company"] or ""), *(row["who"]["groups"] if row["who"] else []), *(x["name"] for x in companies.care_people(row["who"]))]).lower():
                    continue
                rows.append(row)
        return render(request, TPL + "important.html", {"rows": rows, "q": request.GET.get("q", ""), "group": group, "groups": sorted(paths.items(), key=lambda x: x[1].lower())})


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class OpsView(AccountBase):
    """The tab with the hammer (ops.py): frozen accounts of programs, and what does not fit on the accounts of the system."""

    def get(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        return render(request, TPL + "server_ops.html", {"server": srv, "tab": "ops", "job": srv.active_job, "admin": True, "rows": self.rows(srv), "found": ops.found(srv), "checked": ops.checked(srv), "no_fix": ops.why_no_fix(srv), "no_prog": ops.why_no_prog(srv), "no_who": ops.why_no_who(srv), "old": ops.old_agent(srv)})

    @staticmethod
    def rows(srv):
        care, whose = companies.caretakers(server=srv), {o.username: o for o in srv.account_owners.select_related("person")}
        for r in (rows := ops.rows(srv)):
            u = r["u"] or {}
            r["u"] = {**u, "name": r["name"], "care": care.get((srv.pk, r["name"])), "owner": whose.get(r["name"]), "key_rows": u.get("keys", []), "gone": not u,
                      "live_keys": ", ".join(k.get("comment") or k["fp"] for k in u.get("keys", []) if not k.get("paused"))}
        return rows

    def post(self, request, pk):
        srv, name, do = get_object_or_404(Server, pk=pk, status="approved"), request.GET.get("user", ""), request.POST.get("do")
        why = ""
        if do == "thaw" and (why := accounts.confirm(request)):
            audit.log("critical_refused", srv, request, name, ok=False)
        elif do == "fix":
            params = ops.fix_params(srv, name, request)
            why = ops.why_no_fix(srv) or (queue(srv, "sys_fix", [], request, params)[1] if params else t("Na účte sa medzitým niečo zmenilo, pozri ho znova.", "Something changed on the account meanwhile, look at it again."))
        elif do in ("inner_on", "inner_off"):
            why = ops.why_no_prog(srv) or ("" if name in srv.frozen else t("Najprv označ účet ako prevádzkový.", "Mark the account as operational first.")) or accounts.confirm(request)
            if not why:
                with transaction.atomic():
                    job, why = queue(srv, "prog_inner", [], request, {"user": name, "on": do == "inner_on"}, confirmed=True)
                    if job and do == "inner_off":
                        ops.opening(srv, name)
        elif do in ("freeze", "thaw", "ignore"):
            with transaction.atomic():
                why = getattr(ops, do)(srv, name, request) or ""
        else:
            raise Http404
        if why:
            messages.error(request, why)
        elif do == "freeze":
            messages.success(request, t(f"Účet {name} je zamrazený, nájdeš ho na záložke s kladivkom.", f"The account {name} is frozen, it is in the tab with the hammer now."))
            return redirect("plugins:netbox_linux_agent:access", pk=pk)
        return redirect("plugins:netbox_linux_agent:ops", pk=pk) if do in ("ignore", "fix") else redirect(at_account(pk, name))


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class ProgramAddView(AccountBase):
    """A new account of a program (owner, 0.9.56): no password, no key, no rights, frozen from the start; only from inside unless chosen otherwise."""

    def page(self, request, srv, name="", about="", inner=True, chosen=None):
        return render(request, TPL + "program_add.html", {"server": srv, "name": name, "about": about, "inner": inner, "why": ops.why_no_prog(srv), "no_who": ops.why_no_who(srv), **ops.choices(srv, chosen or {}),
                                                          "back": reverse("plugins:netbox_linux_agent:ops", args=[srv.pk])})

    def get(self, request, pk):
        return self.page(request, get_object_or_404(Server, pk=pk, status="approved"))

    def post(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        name, about, inner = request.POST.get("name", "").strip().lower(), " ".join(request.POST.get("about", "").split())[:60], "inner" in request.POST
        who, bad = ({}, "") if ops.why_no_who(srv) else ops.chosen(srv, request.POST, {})
        why = ops.why_no_prog(srv) or ops.bad_name(srv, name) or bad or accounts.confirm(request)
        if not why:
            note = "; ".join(x for x in (t("iba zvnútra", "only from inside") if inner else t("aj zvonka", "also from outside"), ops.note(who)) if x)
            why = queue(srv, "prog_add", [], request, {"user": name, "name": about, "inner": inner, "note": note, **({"who": who} if any(who.values()) else {})}, confirmed=True)[1]
        if why:
            messages.error(request, why)
            return self.page(request, srv, name, about, inner, who)
        return redirect("plugins:netbox_linux_agent:ops", pk=pk)


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class ProgramWhoView(AccountBase):
    """Who may enter an operational account from the menu and what else those people may do (owner, 0.9.57)."""

    def page(self, request, srv, name, chosen=None):
        u = next((x for x in srv.users if x["name"] == name), None)
        if u is None or name not in srv.frozen:
            raise Http404
        return render(request, TPL + "program_who.html", {"server": srv, "name": name, "u": u, "why": ops.why_no_who(srv), **ops.choices(srv, chosen or u.get("console") or {}), "back": at_account(srv.pk, name)})

    def get(self, request, pk):
        return self.page(request, get_object_or_404(Server, pk=pk, status="approved"), request.GET.get("user", ""))

    def post(self, request, pk):
        srv, name = get_object_or_404(Server, pk=pk, status="approved"), request.GET.get("user", "")
        u = next((x for x in srv.users if x["name"] == name), None)
        if u is None or name not in srv.frozen:
            raise Http404
        who, bad = ops.chosen(srv, request.POST, u.get("console") or {})
        why = ops.why_no_who(srv) or bad or accounts.confirm(request)
        if not why:
            why = queue(srv, "prog_who", [], request, {"user": name, **who, "note": ops.note(who) or t("nikto", "nobody")}, confirmed=True)[1]
        if why:
            messages.error(request, why)
            return self.page(request, srv, name, who)
        return redirect(at_account(pk, name))


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class RootSshView(AccountBase):
    """The switch at root in the tab Access: root over SSH only with a key and the message for who tries it. Back to what the server had itself:
    PIN and 2FA, it makes the server weaker."""

    def get(self, request, pk):
        return redirect(at_account(pk, "root"))

    def post(self, request, pk):
        srv, on = get_object_or_404(Server, pk=pk, status="approved"), "on" in request.POST
        why = rootpw.ready(srv, (0, 9, 28)) or ("" if on else accounts.confirm(request))
        if not why:
            why = queue(srv, "root_ssh", [], request, {"user": "root", "on": on})[1]
        if why:
            messages.error(request, why)
        else:
            messages.success(request, t("Nastavuje sa, hotové je do minúty.", "Being set, it is done within a minute."))
        return redirect("plugins:netbox_linux_agent:access", pk=pk)


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp"), sensitive_variables()], name="dispatch")
class EnvelopeView(AccountBase):
    """The tab of one server: print the password of root for a safe, who may see it, and who gets the mails until it is there."""
    KEY = "linux_agent_envelope"

    def dispatch(self, request, *args, **kwargs):
        if request.method == "GET" and accounts.switched_on() and not accounts.can_manage(request.user) and rootpw.may_see(request.user).filter(server_id=kwargs["pk"]).exists():
            return EnvelopeMineView.as_view()(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def can_show(self, request, pk):
        """Only who made it, for a while, and until it is confirmed. Then or later the page RootPasswordShowView, with 2FA."""
        rec, sure = RootPassword.objects.filter(server_id=pk).first(), request.session.get(self.KEY) or {}
        return bool(rec and rootpw.chosen(request.user).filter(pk=rec.pk).exists() and rec.envelope and rec.secret and not rec.stored and not rec.pending and sure.get("server") == pk and sure.get("until", 0) > timezone.now().timestamp())

    def get(self, request, pk, form=None, viewers=None):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        rec, sheet, can = RootPassword.objects.filter(server=srv).first(), "", self.can_show(request, pk)
        if can and "X-Linux-Agent-Live" not in request.headers and request.session.pop(self.KEY + "_once", None) == pk:  # one PIN = shown once
            from netbox_user_pin.crypto import DecryptionError

            try:
                sheet = envelope.password(rec)
                audit.log("envelope_shown", srv, request)
            except DecryptionError:
                messages.error(request, t("Heslo sa nedá rozšifrovať, vytvor novú obálku.", "The password cannot be decrypted, make a new envelope."))
        response = render(request, TPL + "server_envelope.html", {
            "server": srv, "tab": "envelope", "job": srv.active_job, "admin": True, "rec": rec, "state": envelope.state(rec), "text": envelope.text(envelope.state(rec), rec), "why": rootpw.ready(srv),
            "mine": rootpw.chosen(request.user).filter(server=srv).exists(), "viewers": viewers or RootPasswordForm(initial={"users": rec.users.all(), "groups": rec.groups.all()} if rec else {}),
            "form": form or EnvelopeForm(initial={"mail_to": rec.mail_to.all()} if rec else {}), "sheet": sheet, "can_show": can, "people": envelope.people(rec) if rec else [], "qr": envelope.qr(sheet) if sheet else ""})
        response["Referrer-Policy"] = "same-origin"  # not no-referrer: the browser then sends Origin: null and every button fails (CSRF)
        return response

    def post(self, request, pk):
        srv, do = get_object_or_404(Server, pk=pk, status="approved"), request.POST.get("do")
        if do == "people":
            form = EnvelopeForm(request.POST)
            if not form.is_valid():
                return self.get(request, pk, form)
            RootPassword.objects.get_or_create(server=srv)[0].mail_to.set(form.cleaned_data["mail_to"])
            audit.log("envelope_people", srv, request, ", ".join(u.username for u in form.cleaned_data["mail_to"]) or "—")
            messages.success(request, t("Uložené.", "Saved."))
        elif do == "viewers":
            form = RootPasswordForm(request.POST)
            if not form.is_valid() or (why := accounts.confirm(request)):
                if form.is_valid():
                    messages.error(request, why)
                return self.get(request, pk, viewers=form)
            with transaction.atomic():
                Server.objects.select_for_update().get(pk=pk)
                rec = RootPassword.objects.select_for_update().get_or_create(server=srv)[0]
                before = {str(x) for x in (*rec.users.all(), *rec.groups.all())}
                rec.users.set(form.cleaned_data["users"])
                rec.groups.set(form.cleaned_data["groups"])
                after = {str(x) for x in (*rec.users.all(), *rec.groups.all())}
                if before != after:
                    audit.log("root_viewers", srv, request, ", ".join(sorted(after)) or "—")
            messages.success(request, t("Uložené.", "Saved."))
            if before != after and (problem := envelope.viewers(rec, request.user, sorted(after - before), sorted(before - after))):
                messages.warning(request, problem)
            if envelope.state(rec) == "left":
                messages.warning(request, t("Pozor: ", "Careful: ") + envelope.text("left", rec) + ".")
        elif do in ("make", "again"):  # again = somebody saw it on the screen: one click, who made it confirmed PIN and 2FA a while ago
            if do == "again" and not self.can_show(request, pk):
                raise Http404
            why = rootpw.ready(srv) or ("" if rootpw.chosen(request.user).filter(server=srv).exists() else t(
                "Obálku vytvorí iba ten, kto môže vidieť heslo. Najprv sa pridaj do zoznamu.", "Only who may see the password makes an envelope. Add yourself to the list first."))
            why = why or ("" if do == "again" else accounts.confirm(request))
            if not why:
                with transaction.atomic():
                    Server.objects.select_for_update().get(pk=pk)
                    rec = RootPassword.objects.select_for_update().get_or_create(server=srv)[0]
                    job, why = queue(srv, "root_password", [], request, rootpw.new(rec))
                    if job:
                        rec.envelope, rec.made = True, timezone.now()
                        rec.save()
                        request.session[self.KEY] = {"server": pk, "until": (timezone.now() + envelope.PRINT).timestamp()}
                        if do == "again":
                            audit.log("envelope_leaked", srv, request, f"#{job.pk}")
            if why:
                messages.error(request, why)
            elif problem := envelope.made(rec, request.user):
                messages.warning(request, t("Mail o novej obálke sa neposlal. ", "The mail about the new envelope was not sent. ") + problem)
        elif do == "show" and self.can_show(request, pk):
            if why := accounts.confirm(request, second=False):
                messages.error(request, why)
            else:
                request.session[self.KEY + "_once"] = pk
        elif do == "show":
            get_object_or_404(rootpw.may_see(request.user), server=srv)
            if why := accounts.confirm(request):
                messages.error(request, why)
            else:
                request.session["linux_agent_root_once"] = pk
                return redirect("plugins:netbox_linux_agent:root_password_show", pk=pk)
        elif do == "stored":
            with transaction.atomic():
                rec = get_object_or_404(RootPassword.objects.select_for_update(), pk__in=[x.pk for x in rootpw.chosen(request.user)], server=srv, envelope=True, stored=None, pending=[])
                rec.stored, rec.stored_by, rec.seen, rec.told = timezone.now(), request.user.username, None, None
                rec.save()
            request.session.pop(self.KEY, None)
            audit.log("envelope_stored", srv, request)
            if problem := envelope.stored(rec, request.user):
                messages.warning(request, t("Mail o uložení obálky sa neposlal. ", "The mail about the stored envelope was not sent. ") + problem)
        else:
            raise Http404
        return redirect("plugins:netbox_linux_agent:envelope", pk=pk)


class EnvelopeMineView(PluginView):
    """The same tab for a chosen person who is no administrator: only the button to show it."""

    def get(self, request, pk):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        rec = RootPassword.objects.get(server=srv)
        return render(request, TPL + "server_envelope.html", {"server": srv, "tab": "envelope", "job": srv.active_job, "admin": False, "mine": True, "rec": rec,
                                                              "state": envelope.state(rec), "text": envelope.text(envelope.state(rec), rec)})


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_variables(), name="get")
class RootPasswordShowView(PluginView):
    """Show it: only a chosen person, after PIN and 2FA, every time again. An administrator gives them on the tab, below the warning.
    Others are asked by NetBox_UserPIN: it takes every POST as a change and who only looks has no right for it."""

    def get(self, request, pk):
        from netbox_user_pin import service
        from netbox_user_pin.crypto import DecryptionError
        from netbox_user_pin.mixins import step_up_gate

        rec = rootpw.may_see(request.user).filter(server_id=pk).select_related("server").first() if accounts.switched_on() else None
        if rec is None:
            raise Http404
        once = request.session.pop("linux_agent_root_once", None) == pk
        if not once and accounts.can_manage(request.user):
            return redirect("plugins:netbox_linux_agent:envelope", pk=pk)
        if not once and not service.has_2fa(request.user):
            messages.error(request, t("Bez 2FA sa to nedá. Najprv si ju zapni v UserPIN (Môj PIN).", "This is not possible without 2FA. Switch it on in UserPIN (My PIN) first."))
            return redirect("plugins:netbox_linux_agent:envelope", pk=pk)
        if not once and request.session.get("linux_agent_root_show", 0) < timezone.now().timestamp() - 180:  # the PIN every time, not once for 5 minutes
            service.end_step_up(request)
            request.session["linux_agent_root_show"] = timezone.now().timestamp()
        if not once and (answer := step_up_gate(request)):
            return answer
        request.session.pop("linux_agent_root_show", None)
        service.end_step_up(request)
        try:
            rows = rootpw.show(rec)
        except DecryptionError:
            audit.log("root_shown", rec.server, request, ok=False)
            messages.error(request, t("Heslo sa nedá rozšifrovať, zmenil sa šifrovací kľúč UserPIN. Vygeneruj nové.", "The password cannot be decrypted, the encryption key of UserPIN has changed. Make a new one."))
            return redirect("plugins:netbox_linux_agent:envelope", pk=pk)
        audit.log("root_shown", rec.server, request, ok=True)
        printing = accounts.can_manage(request.user) and not rec.stored and not rec.pending  # not in the safe yet: the same sheet to print it
        if not printing:
            envelope.seen(rec, request.user)
        response = render(request, TPL + "root_password_show.html", {"server": rec.server, "tab": "envelope", "job": rec.server.active_job, "admin": accounts.can_manage(request.user), "rows": rows, "changed": rec.changed, "rec": rec, "stored": rec.stored,
                                                                            "sheet": rows[0][0] if printing else "", "qr": envelope.qr(rows[0][0]) if printing else ""})
        response["Referrer-Policy"] = "same-origin"  # not no-referrer: the browser then sends Origin: null and every button fails (CSRF)
        return response


@method_decorator([never_cache, sensitive_post_parameters("pin", "otp")], name="dispatch")
class RightsView(AccountOnServer):
    """Some rights of root for one person through sudo, never root itself (owner, 0.9.60)."""

    def page(self, request, now=None):
        u = next((x for x in self.srv.users if x["name"] == self.user), None)
        if u is None:
            raise Http404
        now = now or u.get("rights") or {}
        return render(request, TPL + "rights.html", {"server": self.srv, "u": u, "now": now, "why": ops.why_no_rights(self.srv, u), "units": ops.choices(self.srv, now)["units"], "back": at_account(self.srv.pk, self.user)})

    def get(self, request, pk):
        return self.page(request)

    def post(self, request, pk):
        u = next((x for x in self.srv.users if x["name"] == self.user), None)
        if u is None:
            raise Http404
        want, bad = ops.rights_chosen(self.srv, request.POST, u.get("rights") or {})
        why = ops.why_no_rights(self.srv, u) or bad or accounts.confirm(request)
        if not why:
            why = queue(self.srv, "sudo_set", [], request, {"user": self.user, **want, "note": ops.rights_note(want) or t("žiadne", "none")}, confirmed=True)[1]
        if why:
            messages.error(request, why)
            return self.page(request, want)
        return redirect(at_account(pk, self.user))


@method_decorator([never_cache, sensitive_post_parameters()], name="dispatch")
class AccessView(AccountBase):
    """The tab of one server (access.py)."""
    ACTIONS = ("create", "root_on", "root_off", "login_on", "login_reset", "login_unblock", "hours", "own_many")

    def dispatch(self, request, *args, **kwargs):
        if self.has_permission() and accounts.can_manage(request.user) and not accounts.switched_on():
            return redirect("plugins:netbox_linux_agent:server_tab", pk=kwargs["pk"], tab="users")  # the same list, only to read
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, pk, form=None, plan=None):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        q, group, who = (request.GET.get(x, "").strip() for x in ("q", "group", "person"))
        person = Person.objects.filter(pk=who if who.isdecimal() else 0).first()
        ctx = {"server": srv, "tab": "access", "job": srv.active_job, "admin": True, "accounts_on": True, **access.everybody(srv), "pin_many": Settings.load().pin_history, "pin_choices": range(PIN_MANY[0], PIN_MANY[1] + 1),
               "pin_old": version_of(srv.agent_version) < (0, 9, 50), "plan": plan, "was": {x: request.GET.get(x, "") for x in ("by", "login", "level")}, "person": person, "why": access.why_new(srv, person) if person else "", "base": access.base_of(person) if person else "",
               "choices": access.choices(srv, person) if person else [], "mail_login": persons.mail_login(person) if person else "",
               "add": not person and not plan and "add" in request.GET, "q": q, "group": group, "form": form or HoursForm(instance=srv), "here": request.path,
               "making": Job.objects.filter(server=srv, status__in=Job.ACTIVE, action="user_add").exists(), "backups": srv.backups.exclude(path="").select_related("person")}
        if ctx["add"]:
            source = Settings.load().people_from
            ctx["tree"], ctx["many"] = companies.people_tree(request.user, q, group, source in ("contacts", "both")) if source else ([], False)
            ctx["groups"] = companies.group_tree(request.user) if source in ("contacts", "both") else []
            users = persons.candidates(request, q, group if ctx["groups"] else "")[0][:200]
            if users:
                ctx["tree"] = [{"group": t("Používatelia NetBoxu", "Users of NetBox"), "pad": 1}, *({"user": u, "pad": 3} for u in users)] + ctx["tree"]
            has = {}
            for r in ctx["people"]:
                has.setdefault(r["p"].email, []).append(r["a"].username)
            for r in ctx["tree"]:
                if r.get("person"):
                    names = r["has"] = has.get(r["person"].email, [])
                    r["both"] = {x[-3:] for x in names} >= {"-la", "-lu"}
        return render(request, TPL + "server_access.html", ctx)

    def post(self, request, pk):
        srv, do = get_object_or_404(Server, pk=pk, status="approved"), request.POST.get("do")
        if do not in self.ACTIONS:
            raise Http404
        number = lambda name: int(request.POST[name]) if request.POST.get(name, "").isdecimal() else 0  # noqa: E731
        back = redirect("plugins:netbox_linux_agent:access", pk=pk)
        if do == "hours":
            return self.hours(request, srv) or back
        if do == "create":
            p, level = get_object_or_404(Person, pk=number("person"), ended=None), request.POST.get("level")
            form_page = redirect(f"{reverse('plugins:netbox_linux_agent:access', args=[pk])}?person={p.pk}")
            if level not in ("user", "root"):
                messages.error(request, t("Vyber, čo človek smie.", "Choose what the person may do."))
                return redirect(f"{reverse('plugins:netbox_linux_agent:access', args=[pk])}?person={p.pk}")
            plan = None
            with transaction.atomic():
                asked, (p, why) = p, self.login(request, srv, p, "la" if level == "root" else "lu")
                if not why and "sure" not in request.POST:  # first only what would be made, nothing is saved (owner, 0.9.14)
                    servers = p.key_servers
                    why = mailer.problem()
                    plan = {"person": asked.pk, "name": p.name, "email": p.email, "phone": p.phone, "login": p.login, "root": level == "root", "level": level, "key": p.key_name, "own": p.own_key,
                            "servers": servers, "by": request.POST.get("by", ""), "typed": request.POST.get("login", "")}
                    plan["back"] = urlencode({"person": asked.pk, "by": plan["by"], "login": plan["typed"], "level": level})
                    transaction.set_rollback(True)
            if why:
                messages.error(request, why)
                return form_page
            if plan:
                return self.get(request, pk, plan=plan)
            why = self.make(request, srv, p, level == "root")
            if not why:
                messages.success(request, t(f"Vytvára sa účet {p.login}. Keď pri ňom bude „čaká na telefonát“, zavolaj mu.", f"Making the account {p.login}. When it says “waits for the call”, call the person."))
        else:
            a = get_object_or_404(AccountOwner.objects.select_related("person"), pk=number("account"), server=srv, service=False)
            if do == "own_many":
                self.many(request, a.person, request.POST.get("many", ""))
                return redirect(at_account(pk, a.username))
            why = self.change(request, srv, a, do)
        if why:
            messages.error(request, why)
        return back

    @staticmethod
    def many(request, p, value):
        """How many last PINs must not come again, for this account on all its servers; "" = by Settings (owner, 0.9.50)."""
        low, high, _usual = PIN_MANY
        if p.ended or value and not (value.isdecimal() and low <= int(value) <= high):
            messages.error(request, t(f"Vyber číslo {low} až {high}.", f"Choose a number from {low} to {high}."))
            return
        new = int(value) if value else None
        if new != p.pin_history:
            Person.objects.filter(pk=p.pk).update(pin_history=new)
            audit.log("own_pin_many", None, request, f"{p.login}: {new or t('podľa Nastavení', 'by Settings')}", person=p)
        messages.success(request, t("Uložené. Platí na všetkých serveroch, kde je tento účet, do minúty.", "Saved. It works on all servers with this account within a minute."))

    @staticmethod
    def login(request, server, p, kind):
        """The login of this kind (-la, -lu) of the human; it can be corrected until the first account is made. Returns (person, why not)."""
        if why := access.why_new(server, p):
            return None, why
        base = access.base_of(p) or (persons.mail_login(p) if request.POST.get("by") == "mail" else persons.base_login(request.POST.get("login", "").strip()) or p.login_shown)
        if not base:
            return None, t("Zadaj interné číslo človeka v organizácii alebo použi jeho mail.", "Write the internal number of the person in the organization or use the mail.")
        with transaction.atomic():
            list(Person.objects.select_for_update().filter(email=p.email, ended=None))
            who = access.target(p, kind) or Person(name=p.name, email=p.email, phone=p.phone, user=p.user, contact=p.contact, source=p.source)
            old, full = who.login, f"{base}-{kind}"
            if old != full and not (who.kind == kind and who.login_fixed):
                who.kind = kind
                form = PersonForm({"name": p.name, "phone": p.phone, "login": base}, instance=who)
                if not form.is_valid():
                    return None, " ".join(e for errors in form.errors.values() for e in errors)
                persons.forget_key(who)
                who = form.save()
                audit.log("person_edit" if old else "person_add", None, request, f"{who.login}: {old} -> {who.login}" if old else who.login)
        if access.here(server, who.login):
            return None, t(f"Účet {who.login} už na serveri je.", f"The account {who.login} is already on the server.")
        return who, ""

    @staticmethod
    def make(request, server, person, root):
        """Without a key she gets the PIN and the key by mail first; when a mail does not go, nothing is made. Returns why not."""
        why = access.why_new(server, person)
        why = why or mailer.problem()
        if not why and root and server.no_update and not Package.objects.filter(server=server, name="sudo").exists():
            why = t("sudo tam nie je a server má NEAKTUALIZOVAŤ", "sudo is not there and the server has DO NOT UPDATE")
        if why:
            return why
        try:
            logins.cover(server)
            if not person.own_key and not person.key_servers:
                with transaction.atomic():
                    person = Person.objects.select_for_update().get(pk=person.pk)
                    persons.forget_key(person)
                    persons.send_pin(person)
                    persons.send_key(person)
                audit.log("person_pin", None, request, person.login, person=person)
                audit.log("person_key", None, request, f"{person.login} {person.fp}", person=person)
            else:
                persons.one_pin(person, "server" if person.key_servers else "again")
        except (ValueError, mailer.MailError) as e:
            if isinstance(e, mailer.MailError):  # after the rollback, so it stays
                audit.log("mail_failed", None, request, f"{person.login}: {e}", ok=False, person=person)
            return str(e)
        return queue(server, "user_add", [], request, {"user": person.login, "name": person.name, "person": person.pk, "sudo": root, "key": "", "login": logins.params(server, person)})[1]

    def change(self, request, srv, a, do):
        p, name = a.person, a.username
        if do == "root_on" and p.kind == "lu" and name == p.login:
            return t(f"Účet {name} nikdy nejde do roota. Vytvor človeku účet {p.base}-la.", f"The account {name} never becomes root. Make the account {p.base}-la for the person.")
        if do in ("root_on", "root_off"):
            return queue(srv, "login_root", [], request, {"user": name, "on": do == "root_on"})[1]
        if do == "login_unblock":
            return queue(srv, "login_unblock", [], request, {"user": name})[1]
        if do == "login_reset":
            why = queue(srv, "login_reset", [], request, {"user": name})[1]
            if not why and not p.ended:
                try:
                    persons.one_pin(p, "2fa", [srv.cover] if srv.cover else [])
                except (ValueError, mailer.MailError) as e:
                    audit.log("mail_failed", srv, request, f"Reset 2FA, {p.login}: {e}", ok=False, person=p)
                    return t(f"Starý kód končí, ale mail s novým aktivačným kódom neodišiel: {e}", f"The old code ends, but the mail with the new activation code was not sent: {e}")
                messages.success(request, t("Starý kód prestane platiť do minúty a človeku ide mail s novým aktivačným kódom. Potom daj Zavolať mu.",
                                            "The old code ends within a minute and a mail with a new activation code goes out. Then choose Call."))
            return why
        if p.ended:
            return t("prístup tohto človeka je ukončený", "the access of this person has ended")
        try:
            return logins.why_not(srv, p) or queue(srv, "login_on", [], request, {"user": name, **logins.params(srv, p)})[1]
        except ValueError as e:
            return str(e)

    def hours(self, request, srv):
        form = HoursForm(request.POST, instance=srv)
        if not form.is_valid():
            return self.get(request, srv.pk, form)
        form.save()
        audit.log("login_hours", srv, request, f"{srv.login_hours} h, root {srv.root_hours} h")
        if logins.used(srv):
            if why := queue(srv, "login_set", [], request, logins.settings(srv), line=True)[1]:
                messages.error(request, why)
                return None
        messages.success(request, t("Uložené.", "Saved."))
        return None


class CalendarView(AccountBase):
    """When one account may log in: the rule, single days switched on or off ahead, and longer right now (times.py)."""
    HOURS = (1, 2, 4, 8)

    def account(self, pk, number):
        srv = get_object_or_404(Server, pk=pk, status="approved")
        return srv, get_object_or_404(AccountOwner.objects.select_related("person"), pk=number, server=srv, service=False)

    def get(self, request, pk, number, form=None):
        srv, a = self.account(pk, number)
        row = AccessTime.objects.filter(account=a).first() or times.new(a)
        today = timezone.now().astimezone(zoneinfo.ZoneInfo(row.zone)).date()
        shown, first = re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", request.GET.get("month", "")), today.replace(day=1)
        if shown:
            first = Date(int(shown[1]), int(shown[2]), 1)
        step = lambda n: f"{first.year + (first.month - 1 + n) // 12}-{(first.month - 1 + n) % 12 + 1:02}"  # noqa: E731
        return render(request, TPL + "calendar.html", {
            "server": srv, "a": a, "p": a.person, "row": row, "job": srv.active_job, "form": form or CalendarForm(instance=row), "why": times.why_not(srv), "state": times.status(a), "zones": times.zones(),
            "months": times.months(row, first.year, first.month) if row.on else [], "days": [t(*x) for x in times.DAYS], "before": step(-3) if first > today.replace(day=1) else "", "after": step(3), "month": step(0), "hours": self.HOURS,
            "known": times.holidays_known(), "own": (row.start, row.end) if row.mode == "week" else (time(8), time(16)), "back": at_account(pk, a.username)})

    def post(self, request, pk, number):
        srv, a = self.account(pk, number)
        do, why, mail = request.POST.get("do"), times.why_not(srv), ""
        month = request.GET.get("month", "")
        back = redirect(reverse("plugins:netbox_linux_agent:calendar", args=[pk, number]) + (f"?month={month}" if re.fullmatch(r"20\d\d-\d\d", month) else ""))
        if do not in ("rule", "off", "days_on", "days_off", "days_back", "longer"):
            raise Http404
        if not logins.state(srv, a.username):
            why = why or t("Účet ešte nemá kód z mobilu.", "The account has no code from the phone yet.")
        if why:
            messages.error(request, why)
            return back
        with transaction.atomic():
            AccountOwner.objects.select_for_update().get(pk=a.pk)
            row = AccessTime.objects.filter(account=a).first() or times.new(a)
            if do == "rule":
                form = CalendarForm(request.POST, instance=row)
                if not form.is_valid():
                    return self.get(request, pk, number, form)
                row = form.save(commit=False)
                row.on, row.extra_from, row.extra_to = True, None, None
                mail = t(f"Prihlásiť sa môžete: {times.rule(row)}.", f"You can log in: {times.rule(row)}.")
            elif not row.on:
                why = t("Najprv ulož kalendár.", "Save the calendar first.")
            elif do == "off":
                row.on, row.extra_from, row.extra_to = False, None, None
                mail = t("Účet už nie je viazaný na kalendár, prihlásiť sa môžete kedykoľvek.", "The account is not bound to a calendar any more, you can log in at any time.")
            elif do == "longer":
                why, mail = self.longer(row, request.POST.get("hours", ""))
            else:
                why, mail = self.days(row, do, request.POST)
            if not why:
                times.tidy(row)
                row.save()
                why = queue(srv, "login_time", [], request, times.params(row, mail), line=True)[1]
            if why:
                transaction.set_rollback(True)
        if why:
            messages.error(request, why)
        else:
            messages.success(request, t("Uložené, server to má do minúty.", "Saved, the server has it in a minute."))
        return back

    def longer(self, row, hours):
        """From now, or from the end of the window that is open. Returns (why not, mail)."""
        if hours not in map(str, self.HOURS):
            return t("Vyber, o koľko hodín.", "Choose how many hours."), ""
        now = timezone.now()
        window = next((w for w in times.windows(row, now=now) if w[0] <= now < w[1]), None)
        if window and window[1] - now > timedelta(days=30):
            return t("Účet je otvorený ešte dlho, predĺžiť ho netreba.", "The account is open for long, there is nothing to make longer."), ""
        if not (row.extra_from and row.extra_from <= now < row.extra_to):
            row.extra_from = now
        row.extra_to = (window[1] if window else now) + timedelta(hours=int(hours))
        end = row.extra_to.astimezone(zoneinfo.ZoneInfo(row.zone))
        return "", t(f"Teraz máte otvorené do {date(end)} {clock(end)}.", f"It is open now until {date(end)} {clock(end)}.")

    @staticmethod
    def days(row, do, data):
        """Several days at once. Returns (why not, mail)."""
        chosen = []
        for x in data.getlist("day")[:400]:
            try:
                chosen.append(Date.fromisoformat(x))
            except ValueError:
                pass
        if not chosen:
            return t("Označ v kalendári aspoň jeden deň.", "Mark at least one day in the calendar."), ""
        own = []
        if do == "days_on":
            try:
                own = ["00:00", "00:00"] if data.get("whole") else [time.fromisoformat(data.get(x, "")).strftime("%H:%M") for x in ("from", "to")]
            except ValueError:
                return t("Zadaj hodiny od – do.", "Write the hours from – to."), ""
        for day in chosen:
            if do == "days_back":
                row.special.pop(day.isoformat(), None)
            else:
                row.special[day.isoformat()] = own
        many = ", ".join(date(x) for x in sorted(chosen)[:40]) + (" …" if len(chosen) > 40 else "")
        if do == "days_off":
            text = t("vypnuté", "switched off")
        elif do == "days_back":
            text = t("znova podľa pravidla", "by the rule again") + f" ({times.rule(row)})"
        else:
            text = t("otvorené celý deň", "open all day") if own[0] == own[1] == "00:00" else t("otvorené ", "open ") + " – ".join(clock(time.fromisoformat(x)) for x in own)
        return "", f"{many}: {text}."


class PersonsView(AccountBase):
    """Who has access and where. New access is given at the server, tab Access."""

    def get(self, request):
        q = request.GET.get("q", "").strip()
        rows = Person.objects.select_related("user", "contact").prefetch_related("accounts__server")
        if q:
            rows = rows.filter(Q(name__icontains=q) | Q(login__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q) | Q(accounts__server__name__icontains=q)).distinct()
        rows = sorted(rows, key=lambda p: p.ended is not None)
        for p in rows:
            p.warnings = persons.warnings(p)
            levels = {(a.server_id, u["name"]): u["level"] for a in p.accounts.all() for u in a.server.users if u["name"] == a.username}
            p.places = [(a.server, a.username, levels.get((a.server_id, a.username)) == "admin") for a in p.accounts.all() if not a.service]
        return render(request, TPL + "persons.html", {"rows": rows, "q": q, "problem": mailer.problem()})


def next_page(request):
    """Where a new person was needed (adding or assigning a key); only these pages."""
    path = request.GET.get("next", "")
    if re.fullmatch(re.escape(reverse("plugins:netbox_linux_agent:servers")) + r"\d+/access/", path):
        return path
    return path if path.startswith((reverse("plugins:netbox_linux_agent:owner"), reverse("plugins:netbox_linux_agent:account", args=["key_add"]), reverse("plugins:netbox_linux_agent:companies"),
                                     reverse("plugins:netbox_linux_agent:important"))) and url_has_allowed_host_and_scheme(path, allowed_hosts=None) else ""


class PersonChooseView(AccountBase):
    """A person is chosen from NetBox: users or contacts. Who is not there yet is made as a contact first."""

    def get(self, request):
        q, group = (request.GET.get(x, "").strip() for x in ("q", "group"))
        users, contacts = persons.candidates(request, q, group)
        contacts, tree = list(contacts.prefetch_related("groups")[:200]), companies.group_tree(request.user)
        for c in contacts:
            c.where = companies.contact_groups(c, tree)
        return render(request, TPL + "person_choose.html", {
            "q": q, "group": group, "next": next_page(request), "groups": tree, "users": users[:200], "contacts": contacts})


class PersonAddView(AccountBase):
    def person(self, request, source, pk):
        """A new Person filled from NetBox. The same human as a user and as a contact (the same mail) is linked to both."""
        users, contacts = persons.candidates(request)
        user = contact = None
        if source == "user":
            user = get_object_or_404(users, pk=pk)
        else:
            contact = get_object_or_404(contacts, pk=pk)
        users, contacts = persons.candidates(request, every=True)
        email = ((user or contact).email or "").lower()
        if email:
            twins = list((contacts if user else users).filter(email__iexact=email)[:2])
            if len(twins) == 1:
                user, contact = user or twins[0], contact or twins[0]
        name = (user.get_full_name() if user else "") or (contact.name if contact else "") or (user.username if user else "")
        return Person(source=source, user=user, contact=contact, name=contact.name if source == "contact" else name, email=email,  # the login stays empty, the administrator writes it (owner, 0.9.12)
                      phone=contact.phone.strip() if contact else "")

    def get(self, request, source, pk):
        return self.page(request, PersonForm(instance=self.person(request, source, pk)))

    def post(self, request, source, pk):
        form = PersonForm(request.POST, instance=self.person(request, source, pk))
        if not form.is_valid():
            return self.page(request, form)
        with transaction.atomic():
            persons.release(form.instance.user, form.instance.contact)
            p = form.save()
        audit.log("person_add", None, request, p.login, person=p)
        tell(request, t(f"Nová osoba: {p}", f"New person: {p}"))
        if back := next_page(request):
            path, _, query = back.partition("?")
            params = QueryDict(query, mutable=True)
            params["person"] = p.pk
            return redirect(f"{path}?{params.urlencode()}")
        return redirect(p.get_absolute_url())

    def page(self, request, form):
        return render(request, TPL + "form.html", {"form": form, "title": t("Nová osoba", "New person"), "back": reverse("plugins:netbox_linux_agent:person_choose") + (f"?{urlencode({'next': next_page(request)})}" if next_page(request) else "")})


def tell(request, what, extra=()):
    """Information for the other administrators; when it fails, the work is done anyway."""
    if why := persons.tell_admins(request, f"Linux Agent: {what}", f"{what}\n\n{t('Spravil', 'Done by')}: {request.user.username}\nNetBox: {request.get_host()}\n", extra):
        messages.warning(request, t("Oznámenie ostatným správcom sa neposlalo. ", "The notice for the other administrators was not sent. ") + why)


@method_decorator([never_cache, sensitive_post_parameters("half", "pin")], name="dispatch")
class PersonView(AccountBase):
    """Everything about one person; the actions are fixed buttons."""
    ACTIONS = ("send_pin", "new_pin", "send_key", "restart", "own_reset", "key_new", "key_guide", "call", "end", "reopen")
    CALL = "linux_agent_call"  # the first half matched: the second one is shown for a while

    @staticmethod
    def at(request):
        """?at= : opened from an account of this server, so the arrow leads back there."""
        at = request.GET.get("at", "")
        return f"?at={at}" if at.isdecimal() else ""

    @staticmethod
    def making(p):
        return Job.objects.filter(status__in=Job.ACTIVE, action__in=("user_add", "login_on", "login_reset"), params__user=p.login).exists()

    @sensitive_variables("second")
    def second_half(self, request, p):
        """(second half, servers that are still waited for, servers that refused). The person gets it when the servers wait for her PIN."""
        call = request.session.get(self.CALL) or {}
        if call.get("person") != p.pk or call.get("until", 0) < timezone.now().timestamp() or not p.pin_second:
            return "", [], []
        jobs = list(Job.objects.filter(pk__in=call["jobs"]).select_related("server"))
        wait, bad = [j.server.name for j in jobs if j.status in Job.ACTIVE], [j.server.name for j in jobs if j.status in ("failed", "cancelled")] + call.get("bad", [])
        return "" if wait else persons.second_half(p), wait, bad

    @sensitive_variables("second")
    def get(self, request, pk):
        p = get_object_or_404(Person.objects.select_related("user", "contact"), pk=pk)
        second, wait, bad = self.second_half(request, p)
        known = {(o.server_id, o.username) for o in p.accounts.all()}
        back = next((at_account(*x) for x in sorted(known) if self.at(request) == f"?at={x[0]}"), reverse("plugins:netbox_linux_agent:persons"))
        same = [(s, u["name"]) for s in Server.objects.filter(status="approved") for u in s.users
                if u["name"] == p.login and u["uid"] and (s.pk, u["name"]) not in known]
        keys = {k["fp"]: k for k in accounts.all_keys()}
        taken = {(o.server_id, o.username) for o in AccountOwner.objects.filter(username=p.login)}
        return render(request, TPL + "person.html", {"back": back, 
            "p": p, "only_pin": p.pub_key and (p.own_key or (bool(p.pin_told) or not p.pin_valid) and any(c.get("state") in ("setup", "open") for _, c in logins.places(p))), "again": [a.server.name for a in logins.restartable(p)], "done": bool(p.pin_told) and (p.pin_told < timezone.now() - persons.SHOWN or bool(logins.restartable(p)) and not any(c.get("state") in ("setup", "open") for _, c in logins.places(p))), "twins": p.twins, "second": second, "second_wait": wait, "second_bad": bad, "second_nowhere": bool(second) and not request.session[self.CALL]["jobs"], "making": self.making(p), "warnings": persons.warnings(p), "problem": mailer.problem(), "accounts": logins.places(p),
            "same": [x for x in same if (x[0].pk, x[1]) not in taken], "keys": [(o, keys.get(o.fp)) for o in p.keys.order_by("pk")], "places": persons.key_places(p), "others": persons.other_keys(p),
            "contact": Settings.load().admin_contact})

    @sensitive_variables("second")
    def post(self, request, pk):
        do = request.POST.get("do")
        if do not in self.ACTIONS:
            raise Http404
        if do == "call" and self.making(get_object_or_404(Person, pk=pk)):  # the PIN would miss the server
            messages.warning(request, t("Účet sa na serveri ešte pripravuje. Počkaj, kým pri ňom bude „čaká na telefonát“, a potom over prvú polovicu.",
                                        "The account is still being prepared on the server. Wait until it says “waits for the call” and then check the first half."))
            return redirect(reverse("plugins:netbox_linux_agent:person", args=[pk]) + self.at(request))
        if do == "restart":
            p, srv = get_object_or_404(Person, pk=pk, ended=None), request.GET.get("server", "")
            why = accounts.confirm(request, second=False)  # not by mistake (owner, 0.9.21)
            if why:
                audit.log("critical_refused", None, request, f"reset {p.login}", ok=False)
            if why := why or self.restart(request, p):
                messages.error(request, why)
                if srv.isdecimal():  # back to where the button was
                    return redirect("plugins:netbox_linux_agent:access", pk=int(srv))
            else:
                messages.success(request, t("Konto je resetované, odišli tri maily: čo zmazať, prvá polovica aktivačného kódu a kľúč. Do minúty bude účet čakať na telefonát, potom tu over prvú polovicu aktivačného kódu.",
                                            "The account is reset, three mails were sent: what to delete, the first half of the activation code and the key. Within a minute it waits for the call, then check the first half of the activation code here."))
            return redirect(reverse("plugins:netbox_linux_agent:person", args=[pk]) + self.at(request) + "#la-top")
        if do == "own_reset":
            p, srv = get_object_or_404(Person, pk=pk, ended=None), request.GET.get("server", "")
            if why := accounts.confirm(request, second=False):
                audit.log("critical_refused", None, request, f"reset PIN {p.login}", ok=False)
                messages.error(request, why)
            else:
                audit.log("own_pin_reset", None, request, p.login, person=p)
                messages.success(request, t("PIN do minúty prestane platiť a otvorené spojenia sa odpoja. Nový si človek zvolí pri najbližšom prihlásení, kľúč aj kód z mobilu ostávajú.",
                                            "The PIN ends within a minute and open connections are closed. The person chooses a new one at the next login, the key and the code from the phone stay."))
                if why := ownpin.reset(p):
                    messages.warning(request, t(f"Mail človeku neodišiel, povedz mu to: {why}", f"The mail was not sent, tell the person: {why}"))
            return redirect(at_account(int(srv), p.login) if srv.isdecimal() else reverse("plugins:netbox_linux_agent:person", args=[pk]) + self.at(request))
        if do in ("key_new", "key_guide"):
            p, srv = get_object_or_404(Person, pk=pk, ended=None), request.GET.get("server", "")
            why = accounts.confirm(request, second=False) if do == "key_new" else ""  # the guide has no secret in it and changes nothing
            if why:
                audit.log("critical_refused", None, request, f"new key {p.login}", ok=False)
            why = why or (self.replace_key(request, p) if do == "key_new" else self.guide(request, p))
            if why:
                messages.error(request, why)
            elif do == "key_guide":
                messages.success(request, t(f"Návod odišiel na {p.email}. Kľúč v ňom nie je.", f"The guide was sent to {p.email}. There is no key in it."))
            else:
                messages.success(request, t(f"Nový kľúč odišiel na {p.email}. Starý prestane platiť do pár minút, kód z mobilu aj PIN ostávajú.",
                                            f"The new key was sent to {p.email}. The old one ends within a few minutes, the code from the phone and the PIN stay."))
            return redirect(at_account(int(srv), p.login) if srv.isdecimal() else reverse("plugins:netbox_linux_agent:person", args=[pk]) + self.at(request))
        with transaction.atomic():
            p = get_object_or_404(Person.objects.select_for_update(), pk=pk)
            if p.ended and do != "reopen":
                raise Http404
            try:
                if do == "new_pin" and p.pub_key:
                    persons.send_pin(p, keep=True)
                    audit.log("person_new_pin", None, request, p.login, person=p)
                    messages.success(request, t("Prvá polovica nového aktivačného kódu je odoslaná. Kľúč ostáva ten istý.", "The first half of the new activation code was sent. The key stays the same."))
                elif do == "send_pin":
                    persons.send_pin(p)
                    audit.log("person_pin", None, request, p.login, person=p)
                    messages.success(request, t("Prvá polovica aktivačného kódu je odoslaná. Vznikol nový kľúč.", "The first half of the activation code was sent. A new key was made."))
                elif do == "send_key":
                    persons.send_key(p)
                    audit.log("person_key", None, request, f"{p.login} {p.fp}", person=p)
                    messages.success(request, t("Kľúč je odoslaný.", "The key was sent."))
                elif do == "call":
                    before = p.verified
                    second, why = persons.check_first_half(p, request.POST.get("half", ""))
                    audit.log("person_call", None, request, p.login, ok=bool(second), person=p)
                    if second:
                        if not before:
                            audit.log("person_verified", None, request, p.login, person=p)
                    else:
                        messages.error(request, why)
                elif do == "reopen" and p.ended:
                    persons.reopen(p)
                    audit.log("person_reopen", None, request, p.login, person=p)
            except ValueError as e:  # reopen
                messages.error(request, str(e))
                return redirect(p.get_absolute_url() + self.at(request))
            except mailer.MailError as e:
                audit.log({"send_pin": "person_pin", "new_pin": "person_new_pin", "send_key": "person_key"}[do], None, request, p.login, ok=False)
                messages.error(request, str(e))
        if do == "call" and second:
            self.allow(request, p, re.sub(r"[\s-]", "", request.POST["half"]).upper() + second)
        elif do == "send_pin":
            self.new_key(request, p)
        elif do == "end":
            for x in [p, *p.twins]:  # the human ends, not one login
                self.end(request, x)
        elif do == "reopen":
            tell(request, t(f"Osoba je znova otvorená: {p}", f"Person opened again: {p}"))
        return redirect(p.get_absolute_url() + self.at(request) + "#la-top")  # without it the browser keeps #la-call and stays below the result

    def restart(self, request, p):
        """As if the account was new, but it and its files stay (owner, 0.9.20): the old code ends, a new PIN and key go out, all keys
        that were on the account are removed, the mail must be verified again. All or nothing. Returns why not."""
        where = logins.restartable(p)
        if not where:
            return t("Tento účet sa resetovať nedá.", "This account cannot be reset.")
        if self.making(p):
            return t("Na serveri sa s týmto účtom ešte pracuje, skús to o chvíľu.", "The server is still working with this account, try it in a while.")
        if why := mailer.problem():
            return why
        why = ""
        try:
            with transaction.atomic():
                for a in where:  # first the old code: from now on the old key opens nothing
                    if why := queue(a.server, "login_reset", [], request, {"user": a.username}, line=True)[1]:
                        raise ValueError(f"{a.server.name}: {why}")
                p = Person.objects.select_for_update().get(pk=p.pk)
                ownpin.forget(p)
                p.verified = None  # the call verifies it again, as with a new account; send_pin saves it
                persons.send_reset(p, sorted({a.server.cover for a in where if a.server.cover}))
                persons.send_pin(p, kind="reset")
                persons.send_key(p, reset=True)
                for a in where:
                    why = queue(a.server, "login_on", [], request, {"user": a.username, **logins.params(a.server, p)}, line=True)[1]
                    for fp in dict.fromkeys(k["fp"] for u in a.server.users if u["name"] == a.username for k in u.get("keys") or []):  # every old key, also a paused one
                        why = why or queue(a.server, "key_remove", [], request, {"user": a.username, "fp": fp}, line=True)[1]
                    if why:
                        raise ValueError(f"{a.server.name}: {why}")
                audit.log("person_pin", None, request, p.login, person=p)
                audit.log("person_key", None, request, f"{p.login} {p.fp}", person=p)
        except (ValueError, mailer.MailError) as e:
            if isinstance(e, mailer.MailError):  # after the rollback, so it stays
                audit.log("mail_failed", None, request, f"{p.login}: {e}", ok=False, person=p)
            return str(e)
        return ""

    @staticmethod
    def guide(request, p):
        if p.own_key or not p.pub_key:
            return t("Tento človek nemá kľúč z NetBoxu.", "This person has no key from NetBox.")
        try:
            persons.send_guide(p)
        except mailer.MailError as e:
            audit.log("mail_failed", None, request, f"{p.login}: {e}", ok=False, person=p)
            return str(e)
        return ""

    @sensitive_variables("files")
    def replace_key(self, request, p):
        """Only the key changes (owner, 0.9.42): the new one goes to every account where she logs in with a code, all her old ones leave it.
        All or nothing. Where else her old key works, it is said and stays. Returns why not."""
        where = logins.restartable(p)
        if not where or not p.pub_key:
            return t("Tomuto účtu sa kľúč vymeniť nedá.", "The key of this account cannot be changed.")
        if self.making(p):
            return t("Na serveri sa s týmto účtom ešte pracuje, skús to o chvíľu.", "The server is still working with this account, try it in a while.")
        if why := mailer.problem():
            return why
        try:
            with transaction.atomic():
                p = Person.objects.select_for_update().get(pk=p.pk)
                old, mine = {p.fp, *p.keys.filter(service=False).values_list("fp", flat=True)}, {(a.server_id, a.username) for a in where}
                left = [f"{s.name}/{name}" for s, name, _ in persons.key_places(p) if (s.pk, name) not in mine]
                files = persons.replace_key(p)
                for a in where:
                    why = queue(a.server, "login_on", [], request, {"user": a.username, **logins.params(a.server, p)}, line=True)[1]
                    for fp in dict.fromkeys(k["fp"] for u in a.server.users if u["name"] == a.username for k in u.get("keys") or [] if k["fp"] in old):  # also a paused one
                        why = why or queue(a.server, "key_remove", [], request, {"user": a.username, "fp": fp}, line=True)[1]
                    if why:
                        raise ValueError(f"{a.server.name}: {why}")
                persons.send_new_key(p, files, sorted({a.server.cover for a in where if a.server.cover}))
                audit.log("key_new", None, request, f"{p.login} {p.fp}", person=p)
        except (ValueError, mailer.MailError) as e:
            if isinstance(e, mailer.MailError):  # after the rollback, so it stays
                audit.log("mail_failed", None, request, f"{p.login}: {e}", ok=False, person=p)
            return str(e)
        if left:
            messages.warning(request, t("Starý kľúč ostal ešte tu, odober ho ručne: ", "The old key is still here, remove it by hand: ") + ", ".join(dict.fromkeys(left)))
        return ""

    @staticmethod
    def new_key(request, p):
        """The new key goes to the servers where the person logs in with a code; the old one stays there until the admin pauses it."""
        for a, code in logins.places(p):
            if code and not a.service:
                try:
                    why = queue(a.server, "login_on", [], request, {"user": a.username, **logins.params(a.server, p)}, line=True)[1]
                except ValueError as e:
                    why = str(e)
                if why:
                    messages.error(request, t(f"{a.server.name}: nový kľúč sa nepridal, {why}", f"{a.server.name}: the new key was not added, {why}"))

    @sensitive_variables("pin")
    def allow(self, request, p, pin):
        """The call: every server that waits for the first login of this person allows it for 24 hours."""
        jobs, bad = [], []
        for a, code in logins.places(p):
            if not a.service and code.get("state") in ("setup", "open", "broken"):
                job, why = queue(a.server, "login_pin", [], request, logins.pin_params(a.username, pin), line=True)
                if job:
                    jobs.append(job.pk)
                else:
                    bad.append(f"{a.server.name} ({why})")
        request.session[self.CALL] = {"person": p.pk, "until": timezone.now().timestamp() + 300, "jobs": jobs, "bad": bad}

    def end(self, request, p):
        """Pause her keys on every server; accounts and services go on."""
        places = persons.key_places(p)
        with transaction.atomic():
            persons.end(Person.objects.select_for_update().get(pk=p.pk))
        audit.log("person_end", None, request, p.login, person=p)
        done, able = 0, {(s.pk, u["name"], fp) for fp in {x[2] for x in places} for s, u in accounts.targets("key_pause", fp=fp, frozen=True)}
        left = []
        for srv, name, fp in places:
            job, why = queue(srv, "key_pause", [], request, {"user": name, "fp": fp}, line=True, ended=True) if (srv.pk, name, fp) in able else \
                (None, t("na serveri nie je zapnutá správa účtov alebo má starého agenta", "managing of accounts is off there or its agent is old"))
            if job:
                done += 1
                with transaction.atomic():
                    ops.left(srv, name, fp)
            else:
                left.append(f"{srv.name}/{name} ({why})")
        messages.success(request, t(f"Osoba je ukončená. Pozastavuje sa kľúčov: {done}.", f"The person is ended. Keys being paused: {done}."))
        if left:
            messages.error(request, t("Tieto kľúče treba pozastaviť ručne: ", "Pause these keys by hand: ") + ", ".join(left))
        tell(request, t(f"Osoba je ukončená: {p}", f"Person ended: {p}"))


class PersonFormView(AccountBase):
    """edit (name, phone, format; login before the first account) / mail (must be verified again) / key (own public key)"""

    def make(self, p, what, data=None):
        return {"edit": lambda: PersonForm(data, instance=p), "mail": lambda: PersonMailForm(data, person=p), "key": lambda: PersonKeyForm(data)}[what]()

    def get(self, request, pk, what):
        return self.page(request, get_object_or_404(Person, pk=pk, ended=None), what)

    def post(self, request, pk, what):
        old = ""
        with transaction.atomic():
            p = get_object_or_404(Person.objects.select_for_update(), pk=pk, ended=None)
            name, login, servers = p.name, p.login, []
            form = self.make(p, what, request.POST)
            if form.is_valid() and what == "key":
                try:
                    persons.set_own_key(p, form.cleaned_data["key"])
                    audit.log("person_own_key", None, request, f"{p.login} {p.fp}", person=p)
                except ValueError as e:
                    form.add_error("key", str(e))
            if not form.is_valid():
                return self.page(request, p, what, form)
            if what == "edit":
                if p.login != login and p.accounts.filter(username=login).exists():
                    if servers := self.wrong_login(request, p, login):
                        form.save()
                    else:
                        return redirect("plugins:netbox_linux_agent:person", pk=pk)
                else:
                    if p.login != login:
                        persons.forget_key(p)
                    form.save()
                p.twins.update(name=p.name, phone=p.phone)  # the same human
                audit.log("person_edit", None, request, f"{p.login}: " + ", ".join(f"{name} -> {p.name}" if x == "name" else f"{login} -> {p.login}" if x == "login" else x for x in form.changed_data))
            elif what == "mail":
                old = persons.change_mail(p, form.cleaned_data["email"])
                audit.log("person_mail", None, request, p.login, person=p)
        if old:
            tell(request, t(f"Zmenený mail osoby: {p}. Ak ste o zmenu nežiadali, ihneď volajte správcu: {Settings.load().admin_contact}",
                            f"Mail of a person changed: {p}. If you did not ask for it, call the administrator at once: {Settings.load().admin_contact}"), [old])
        if servers:
            messages.success(request, t(f"Login je {p.login}. Účet {login} sa na serveri blokuje, o chvíľu vytvor nový.", f"The login is {p.login}. The account {login} is being locked on the server, make the new one in a moment."))
            return redirect(f"{reverse('plugins:netbox_linux_agent:access', args=[servers[0]])}?person={p.pk}")
        messages.success(request, t("Uložené.", "Saved."))
        return redirect(p.get_absolute_url())

    @staticmethod
    def wrong_login(request, p, login):
        """Nobody has used the account yet (access.unused, checked by the form): it is locked on the servers, never deleted, and belongs to nobody.
        The unused key and PIN are forgotten, new ones go out with the new account. Returns the servers, [] = refused and nothing changed."""
        servers = []
        for a in list(p.accounts.filter(username=login).select_related("server")):
            for action, params in (("login_root", {"user": login, "on": False}), ("user_lock", {"user": login})):  # the agent never locks the only administrator
                why = queue(a.server, action, [], request, params, line=True)[1]
                if why:
                    transaction.set_rollback(True)
                    messages.error(request, f"{a.server.name}: {why}")
                    return []
            servers.append(a.server_id)
            a.delete()
        persons.forget_key(p)
        return servers

    def page(self, request, p, what, form=None):
        title = {"edit": t("Upraviť osobu", "Edit person"), "mail": t("Zmeniť mail", "Change the mail"), "key": t("Vlastný kľúč", "Own key")}[what]
        return render(request, TPL + "form.html", {"form": form or self.make(p, what), "title": f"{title}: {Person.objects.get(pk=p.pk)}", "back": p.get_absolute_url()})


class PersonTextsView(AccountBase):
    """Texts of the mails, contact of the administrator."""

    def get(self, request):
        return self.page(request, PersonTextsForm(instance=Settings.load()))

    def post(self, request):
        old = Settings.load()
        form = PersonTextsForm(request.POST, instance=Settings.load())
        if not form.is_valid():
            return self.page(request, form)
        new = form.save()
        audit.log("person_texts", None, request, ", ".join(f for f in form.fields if getattr(old, f) != getattr(new, f)))
        messages.success(request, t("Uložené.", "Saved."))
        return redirect("plugins:netbox_linux_agent:persons")

    def page(self, request, form):
        return render(request, TPL + "form.html", {"form": form, "title": t("Maily osobám", "Mails for persons"), "back": reverse("plugins:netbox_linux_agent:persons")})


class OwnerView(AccountBase):
    """Whose is this key (?fp=) or account (?server=&user=). Nothing changes on the server."""

    def what(self, request):
        fp, server, user = (request.GET.get(x, "") for x in ("fp", "server", "user"))
        if fp:
            if fp not in {k["fp"] for k in accounts.all_keys()} and not KeyOwner.objects.filter(fp=fp).exists():
                raise Http404
            return KeyOwner, {"fp": fp}, fp, None, reverse("plugins:netbox_linux_agent:keys")
        srv = get_object_or_404(Server, pk=server if server.isdigit() else 0, status="approved")
        if user not in {u["name"] for u in srv.users}:
            raise Http404
        return AccountOwner, {"server": srv, "username": user}, f"{srv.name} / {user}", srv, at_account(srv.pk, user)

    def get(self, request):
        model, key, title, srv, back = self.what(request)
        now = model.objects.filter(**key).select_related("person").first()
        if now and model is KeyOwner:  # one key = one person: first the old one must be cancelled
            return render(request, TPL + "key_owner.html", {"o": now, "title": title, "back": back})
        first = {"person": request.GET.get("person") or (now.person_id if now else None), "service": bool(now and now.service)}
        return self.page(request, OwnerForm(initial=first), title, back)

    def post(self, request):
        model, key, title, srv, back = self.what(request)
        if model is KeyOwner:
            return self.key(request, key["fp"], back)
        form = OwnerForm(request.POST)
        if not form.is_valid():
            return self.page(request, form, title, back)
        person, service = form.cleaned_data["person"], form.cleaned_data["service"]
        if person and not service and key["username"] in srv.frozen:  # a frozen account of a person would be a way around
            form.add_error("service", t("Toto je prevádzkový účet programu. Zaškrtni, že je to služba.", "This is an operational account of a program. Tick that it is a service."))
            return self.page(request, form, title, back)
        if person:
            model.objects.update_or_create(**key, defaults={"person": person, "service": service})
        else:
            model.objects.filter(**key).delete()
        audit.log("owner", srv, request, f"{key['username']} -> {person.login if person else '—'}{' (' + t('služba', 'service') + ')' if person and service else ''}")
        messages.success(request, t("Uložené.", "Saved."))
        return redirect(back)

    def key(self, request, fp, back):
        """One key = one person. Another person only after the first one is cancelled."""
        with transaction.atomic():
            now = KeyOwner.objects.select_for_update().filter(fp=fp).select_related("person").first()
            if "cancel" in request.POST and now:
                if now.mailed:
                    messages.error(request, t("Tento kľúč vytvoril NetBox pre túto osobu, nedá sa prideliť inému.", "NetBox made this key for this person, it cannot be given to another."))
                    return redirect(back)
                p = now.person
                if p.own_key and p.fp == fp:
                    Person.objects.filter(pk=p.pk).update(pub_key="", own_key=False)
                now.delete()
                audit.log("owner", None, request, f"{fp}: {p.login} -> —")
                messages.success(request, t("Priradenie je zrušené, kľúč nepatrí nikomu.", "The key belongs to nobody now."))
                return redirect(back)
            if now:
                messages.error(request, t(f"Tento kľúč už patrí: {now.person}.", f"This key already belongs to: {now.person}."))
                return redirect(back)
            form = OwnerForm(request.POST)
            if form.is_valid() and not form.cleaned_data["person"]:
                form.add_error("person", t("Vyber, komu kľúč patrí.", "Choose whose key it is."))
            if not form.is_valid():
                return self.page(request, form, fp, back)
            person, service = form.cleaned_data["person"], form.cleaned_data["service"]
            KeyOwner.objects.create(fp=fp, person=person, service=service)
        audit.log("owner", None, request, f"{fp} -> {person.login}{' (' + t('služba', 'service') + ')' if service else ''}")
        messages.success(request, t("Uložené.", "Saved."))
        return redirect(back)

    def page(self, request, form, title, back):
        key_from = list(dict.fromkeys(s.name for k in accounts.all_keys() if k["fp"] == request.GET.get("fp") for s, _u, _p in k["places"]))
        return render(request, TPL + "form.html", {"form": form, "title": t("Komu patrí", "Whose it is") + ": " + title, "back": back, "choose_person": True, "key_from": key_from})


class CompaniesView(AccountBase):
    """Companies = contact groups; a new one is chosen from the groups of NetBox."""

    def groups(self, request):
        from tenancy.models import ContactGroup

        return ContactGroup.objects.restrict(request.user, "view").exclude(pk__in=Company.objects.exclude(group=None).values("group"))

    def get(self, request):
        rows = list(Company.objects.select_related("group").prefetch_related("accounts__server"))
        for c in rows:
            c.n_people, c.last = companies.people(c).filter(ended=None).count(), companies.history(c).first()
            c.servers = sorted({a.server.name for a in c.accounts.all()})
        return render(request, TPL + "companies.html", {"rows": rows, "groups": self.groups(request)})

    def post(self, request):
        pk = request.POST.get("group", "")
        group = get_object_or_404(self.groups(request), pk=pk if pk.isdecimal() else 0)
        c = Company.objects.create(name=group.name, group=group)
        audit.log("company_add", None, request, c.name)
        return redirect(c.get_absolute_url())


class CompanyView(AccountBase):
    """People, programs and history of one company. Nothing is changed on the servers."""

    def get(self, request, pk, dirs=None):
        c = get_object_or_404(Company.objects.select_related("group"), pk=pk)
        contacts = list(companies.contacts(c, request))
        people = {}
        for p in companies.people(c).prefetch_related("accounts__server"):
            people.setdefault(p.contact_id, []).append(p)  # -la and -lu
        last = companies.last_logins([p.pk for ps in people.values() for p in ps])
        rows = [{"contact": x, "p": p, "last": last.get(p.pk) if p else None} for x in contacts for p in people.get(x.pk, [None])]
        taken = set(CompanyAccount.objects.values_list("server_id", "username"))
        choices = [(f"{s.pk}:{u['name']}", f"{s.name} · {u['name']}") for s in Server.objects.filter(status="approved") for u in s.users
                   if u["uid"] and u["human"] and (s.pk, u["name"]) not in taken]
        accounts_, care = list(c.accounts.select_related("server")), companies.caretakers(server__company_accounts__company=c)
        for a in accounts_:
            a.care = care.get((a.server_id, a.username))
            a.dirs_text, a.frozen = "\n".join(a.dirs), a.username in a.server.frozen
            a.old_agent = a.server.agent_version and version_of(a.server.agent_version) < (0, 8, 3)
        return render(request, TPL + "company.html", {"c": c, "rows": rows, "choices": choices, "accounts": accounts_,
                                                      "history": companies.history(c).select_related("server", "person")[:30]})

    def post(self, request, pk):
        c, do = get_object_or_404(Company, pk=pk), request.POST.get("do")
        if do == "delete":
            audit.log("company_delete", None, request, c.name)
            c.delete()
            return redirect("plugins:netbox_linux_agent:companies")
        try:
            if do == "add":
                server, _, name = request.POST.get("account", "").partition(":")
                srv = Server.objects.filter(pk=server if server.isdecimal() else 0, status="approved").first()
                if srv is None or name not in {u["name"] for u in srv.users if u["uid"]}:
                    raise ValueError(t("Vyber účet zo zoznamu.", "Choose an account from the list."))
                dirs = companies.clean_dirs(request.POST.get("dirs", ""))
                if not CompanyAccount.objects.get_or_create(server=srv, username=name, defaults={"company": c, "dirs": dirs})[1]:
                    raise ValueError(t("Tento účet už patrí firme.", "This account already belongs to a company."))
                audit.log("company_account", srv, request, f"{name} -> {c.name}")
                with transaction.atomic():
                    ops.freeze(srv, name, request)  # it runs programs; an account of a person stays as it is
            else:
                pk_ = request.POST.get("pk", "")
                a = get_object_or_404(c.accounts.select_related("server"), pk=pk_ if pk_.isdecimal() else 0)
                if do == "dirs":
                    a.dirs = companies.clean_dirs(request.POST.get("dirs", ""))
                    a.save(update_fields=["dirs"])
                    audit.log("company_dirs", a.server, request, f"{a.username}: {', '.join(a.dirs) or '—'}")
                elif do == "remove":
                    audit.log("company_account", a.server, request, f"{a.username} -> —")
                    a.delete()
                else:
                    raise Http404
            messages.success(request, t("Uložené. Údaje prídu pri najbližších kontaktoch agenta.", "Saved. The data come with the next contacts of the agent."))
        except ValueError as e:
            messages.error(request, str(e))
        return redirect(c.get_absolute_url())


class BaseEquipmentView(PluginView):
    """Basic equipment: one wish for all servers. First the agent looks and reports, then the administrator approves, on one server or on more."""
    perm = "manage_server"

    @staticmethod
    def here(servers):
        """What can be uninstalled is offered too: packages and services of these servers."""
        names = {n: f"{n} – {x[:80]}" if x else n for n, x in Package.objects.filter(server__in=servers).order_by("name").values_list("name", "summary").distinct()[:20000]}
        for srv in servers:
            for x in srv.services:
                names.setdefault(x["name"].removesuffix(".service"), x["name"].removesuffix(".service") + " – " + t("služba", "a service"))
        return [(k, v) for k, v in names.items() if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9+._-]{0,99}", k)]

    @staticmethod
    def one(pk):
        """The server of the tab, None = the page of all."""
        return get_object_or_404(Server, pk=pk, status="approved") if pk else None

    def get(self, request, pk=None, form=None):
        common, only = Settings.load().base_params, self.one(pk)
        servers, rows = [only] if only else list(Server.objects.filter(status="approved", enabled=True).order_by("testing", "name")), []
        for srv in servers:
            want = srv.base_want(common)
            b = srv.base if srv.base.get("params") == want else {}
            own = srv.base_own
            rows.append({"server": srv, "b": b, "job": srv.active_job, "old": version_of(srv.agent_version) < ((0, 9, 62) if want.get("remove") else (0, 8, 8)),
                         "own": bool(own or srv.mirror),
                         "lacks": bool(b and (b.get("unknown") or b.get("conflicts") or any(x.split()[0] in NOT_DONE for x in b.get("notes", [])))), "todo": bool(b and (b["install"] or b["removes"] or b.get("drop") or b["cron"] or b.get("mirror"))), "absent": any(x.startswith("not_here ") for x in b.get("notes", [])), "notes": [note_text(x) for x in b.get("notes", [])]})
        if not form:
            here, url = self.here(servers), offers.known(servers) and reverse("plugins:netbox_linux_agent:" + ("server_offers" if only else "offers"), args=[only.pk] if only else [])
            form = BaseOwnForm(common=common, here=here, url=url, initial={"minutes": common["minutes"], **only.base_own, "mirror": only.mirror}) if only else BaseEquipmentForm(instance=Settings.load(), here=here, url=url)
        if only:
            return render(request, TPL + "server_equipment.html", {"server": only, "tab": "base", "job": only.active_job, "admin": True, "form": form, "rows": rows, "common": common})
        return render(request, TPL + "base_equipment.html", {"form": form, "rows": rows, "mirrors": mirrors()})

    def post(self, request, pk=None):
        do, back, only = request.POST.get("do"), request.get_full_path(), self.one(pk)
        if do == "save" and not only:
            form = BaseEquipmentForm(request.POST, instance=Settings.load(), here=self.here(list(Server.objects.filter(status="approved", enabled=True))))
            if not form.is_valid():
                return self.get(request, pk, form)
            st = form.save()
            audit.log("base_settings", None, request, f"{st.base_debian or '—'} · {st.base_ubuntu or '—'} · {st.base_packages} · - {st.base_remove or '—'} · {st.base_time or '—'} · {st.base_minutes}")
            messages.success(request, t("Uložené. Na serveroch sa zatiaľ nič nezmenilo, najprv ich skontroluj.", "Saved. Nothing has changed on the servers yet, check them first."))
            return redirect(back)
        if do == "own" and only:
            form = BaseOwnForm(request.POST, common=Settings.load().base_params, here=self.here([only]), initial=only.base_own)
            if not form.is_valid():
                return self.get(request, pk, form)
            only.base_own, only.mirror = form.own(), form.cleaned_data["mirror"]
            only.save(update_fields=["base_own", "mirror"])
            audit.log("base_settings", only, request, " · ".join(x for x in (only.mirror, *(f"{k}: {' '.join(v) if isinstance(v, list) else v}" for k, v in only.base_own.items())) if x) or "—")
            want = only.base_want(Settings.load().base_params)
            job, why = queue(only, "base_check", [], request, want) if version_of(only.agent_version) >= ((0, 9, 62) if want.get("remove") else (0, 8, 8)) else (None, t("Najprv aktualizuj agenta.", "Update the agent first."))
            if job:  # looking changes nothing, so it starts by itself
                messages.success(request, t("Uložené. Agent zisťuje, čo sa zmení. Potom daj Použiť.", "Saved. The agent looks what will change. Then choose Apply."))
            else:
                messages.warning(request, t("Uložené, ale server sa neskontroloval: ", "Saved, but the server was not checked: ") + why)
            return redirect(back)
        if do not in ("check", "apply"):
            raise Http404
        common, n = Settings.load().base_params, 0
        pks, right = [only.pk] if only else [x for x in request.POST.getlist("pk") if x.isdecimal()], None
        for srv in Server.objects.filter(status="approved", pk__in=pks):
            want = srv.base_want(common)
            if version_of(srv.agent_version) < ((0, 9, 62) if want.get("remove") else (0, 8, 8)):
                job, why = None, t("Najprv aktualizuj agenta.", "Update the agent first.")
            elif do == "apply" and srv.base.get("params") != want:
                job, why = None, t("Najprv server skontroluj.", "Check the server first.")
            else:  # what may be removed comes from the check in the database, never from the form
                gone = srv.base["removes"] + srv.base.get("drop", []) if do == "apply" else []
                if do == "apply" and srv.base.get("drop") and right is None:  # asked once for all the servers
                    right = accounts.confirm(request, second=False)  # only the PIN (owner, 0.9.71)
                job, why = (None, right) if do == "apply" and srv.base.get("drop") and right else queue(srv, "base_" + do, gone, request, want, confirmed=right == "")
            n += bool(job)
            if job is None:
                messages.error(request, f"{srv.name}: {why}")
        if n:
            messages.success(request, t(f"Úlohy zaradené: {n}. Výsledok sa tu ukáže, keď sa agenti ozvú (do minúty).", f"Jobs queued: {n}. The result is shown here when the agents report (in a minute)."))
        elif not pks:
            messages.error(request, t("Nie je vybraný žiadny server.", "No server is selected."))
        return redirect(back)


class CronView(PluginView):
    """Cron from NetBox (owner, 0.9.64): the lines, and what would change on the servers. With a server it is its tab, with the files of cron as they are."""
    perm, AGENT = "manage_server", (0, 9, 69)

    @classmethod
    def row(cls, srv):
        want = srv.cron_want()
        b = srv.cron_plan if srv.cron_plan.get("entries") == want and srv.cron_plan.get("digest") and "ours" in srv.cron_plan else {}
        return {"server": srv, "want": want, "b": b, "job": srv.active_job, "old": version_of(srv.agent_version) < cls.AGENT, "backup": srv.cron_plan.get("backup", "")}

    def get(self, request, pk=None):
        if pk:
            srv = get_object_or_404(Server, pk=pk, status="approved")
            r, entries = self.row(srv), srv.cron_entries_here()
            if r["b"]:  # one line for one name
                r["b"] = {**r["b"], "rows": [{**x, "entry": next((y for y in entries if y.name == x["name"]), None)} for x in r["b"]["rows"]]}
            return render(request, TPL + "server_cron.html", {"server": srv, "tab": "cron", "job": srv.active_job, "admin": True, "r": r, "plans": plans.page(srv), "problems": [x for x in srv.crons if x["problem"] and x["file"] not in {f["file"] for f in srv.cron_files if f.get("lines")}],
                                                              "files": [{"file": f["file"], "lines": self.lines(srv, f, entries)} for f in sorted(srv.cron_files, key=lambda x: x["file"] != "/etc/crontab")], "entries": entries})
        rows = [self.row(x) for x in Server.objects.filter(status="approved", enabled=True).order_by("-testing", "name")]
        entries = CronEntry.objects.filter(only=None).prefetch_related("servers")  # here only the common ones, the own ones are at their servers (owner, 0.9.68)
        common = {r["server"].pk for r in rows if any(x.everywhere for x in entries)} | {y.pk for x in entries for y in x.servers.all()}
        own = set(CronEntry.objects.exclude(only=None).values_list("only", flat=True))
        return render(request, TPL + "cron.html", {"entries": entries, "rows": [r for r in rows if r["server"].pk in common or r["server"].cron_ours and not r["server"].pk in own or r["b"].get("gone")]})

    @staticmethod
    def lines(srv, f, entries):
        """[{text, n, kind, entry, problem}] of one file (owner, 0.9.73). kind: common and own = from NetBox, old = by hand or nobody wants it
        any more, note = with #, "" = nothing to delete here."""
        known, names, rows = {x["n"]: x for x in f.get("lines", [])}, {x.name: x for x in entries}, []
        for n, text in enumerate(f["text"].split("\n")):
            x = known.get(n)
            entry = names.get(x["name"]) if x and x["name"] else None
            kind = "" if not x or x["user"] in srv.frozen and not entry else "note" if x.get("note") else "old" if not entry else "own" if entry.only_id else "common"
            rows.append({"text": text, "n": n, "kind": kind, "entry": entry, "problem": x["problem"] if x else ""})
        return rows

    def drop(self, request, srv):
        """Delete one line: what it is comes from the database, the page sends only which one. A common one is deleted only in the menu Cron."""
        n, _, path = request.POST["drop"].partition(":")
        f = next((x for x in srv.cron_files if x["file"] == path), None)
        row = next((x for x in self.lines(srv, f, srv.cron_entries_here()) if str(x["n"]) == n and x["kind"] in ("own", "old", "note")), None) if f else None
        if not row:
            return t("Ten riadok sa tu zmazať nedá.", "That line cannot be deleted here.")
        if why := accounts.confirm(request, second=False):
            audit.log("cron_refused", srv, request, "drop", ok=False)
            return why
        entry = row["entry"]
        user = next(x["user"] for x in f["lines"] if x["n"] == row["n"])
        want = [x for x in srv.cron_want() if not entry or x["name"] != entry.name]
        job, why = queue(srv, "cron_drop", [], request, {"entries": want, "file": path, "n": row["n"], "user": user, "line": row["text"]}, confirmed=True)
        if job and entry:  # the own one of this server ends in NetBox too
            audit.log("cron_deleted", srv, request, f"{entry.name} · {entry.when} {entry.user} {entry.command}")
            entry.delete()
        return why

    def planned(self, request, srv, do, seen):
        """The red mark (plans.py): accept what was changed on the server, or put everything back. Only the PIN (owner, 0.9.77)."""
        if why := accounts.confirm(request, second=False):
            audit.log("cron_refused", srv, request, do, ok=False)
            return messages.error(request, why)
        if do == "plans_ok":
            rows = plans.accept(srv, seen)
            if isinstance(rows, str):
                return messages.error(request, rows)
            for x in rows[:50]:
                audit.log("plans_ok", srv, request, plans.short(x))
            return messages.success(request, t("Zmena je akceptovaná. Na serveri sa nič nemenilo.", "The change is accepted. Nothing was changed on the server."))
        params = plans.back_params(srv, seen)
        why = t("Medzitým sa to zmenilo znova, pozri si to ešte raz.", "It has changed again meanwhile, look at it once more.") if not params else queue(srv, "plans_back", [], request, params, confirmed=True)[1]
        messages.error(request, why) if why else messages.success(request, t("Vracia sa späť. Výsledok sa tu ukáže sám.", "Being put back. The result is shown here by itself."))

    @classmethod
    def check(cls, request, servers):
        """Looking changes nothing, so it starts by itself after saving."""
        return sum(bool(queue(s, "cron_check", [], request, {"entries": s.cron_want()})[0]) for s in servers if version_of(s.agent_version) >= cls.AGENT)

    def post(self, request, pk=None):
        do, n = request.POST.get("do"), 0
        if name := request.POST.get("install"):  # one click: the missing program is installed, then cron is looked at again (JobView)
            number, _, name = name.partition(":")
            srv = get_object_or_404(Server.objects.filter(pk=pk) if pk else Server, pk=int(number) if number.isdecimal() else 0, status="approved")
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9+._-]{0,99}", name):
                raise Http404
            why = t("Najprv aktualizuj agenta.", "Update the agent first.") if version_of(srv.agent_version) < (0, 9, 65) else queue(srv, "base_apply", [], request, {"packages": [name], "time": "", "minutes": 5, "mirrors": {}, "must": True})[1]
            if why:
                messages.error(request, f"{srv.name}: {why}")
            else:
                messages.success(request, t("Inštaluje sa. Výsledok sa tu ukáže sám.", "Being installed. The result is shown here by itself."))
            return redirect(request.get_full_path())
        if pk and request.POST.get("drop"):
            if why := self.drop(request, get_object_or_404(Server, pk=pk, status="approved")):
                messages.error(request, why)
            else:
                messages.success(request, t("Maže sa. Výsledok sa tu ukáže sám.", "Being deleted. The result is shown here by itself."))
            return redirect(request.get_full_path())
        if pk and do in ("plans_ok", "plans_back"):
            self.planned(request, get_object_or_404(Server, pk=pk, status="approved"), do, request.POST.get("now", ""))
            return redirect(request.get_full_path())
        if do not in ("check", "apply", "restore"):
            raise Http404
        pks = [pk] if pk else [x for x in request.POST.getlist("pk") if x.isdecimal()]
        servers = list(Server.objects.filter(status="approved", pk__in=pks))
        if not servers:
            messages.error(request, t("Nie je vybraný žiadny server.", "No server is selected."))
        elif do != "check" and (why := accounts.confirm(request, second=False)):  # only the PIN (owner, 0.9.68)
            audit.log("cron_refused", servers[0] if pk else None, request, do, ok=False)
            messages.error(request, why)
            servers = []
        for srv in servers:
            r, params = self.row(srv), {"entries": srv.cron_want()}
            if r["old"]:
                why = t("Najprv aktualizuj agenta.", "Update the agent first.")
            elif do == "apply" and not r["b"]:
                why = t("Najprv server skontroluj.", "Check the server first.")
            elif do == "restore" and not r["backup"]:
                why = t("Nie je čo vrátiť.", "There is nothing to put back.")
            else:
                params.update({"plan": r["b"]["digest"]} if do == "apply" else {"backup": r["backup"]} if do == "restore" else {})
                job, why = queue(srv, "cron_" + do, [], request, params, confirmed=do != "check")
                n += bool(job)
            if why:
                messages.error(request, f"{srv.name}: {why}")
        if n:
            messages.success(request, t("Zaradené. Výsledok sa tu ukáže do minúty.", "Queued. The result is shown here in a minute."))
        return redirect(request.get_full_path())


class CronEntryView(PluginView):
    """One line of cron: a common one, or the own one of the server whose tab opened it (?server=). Saving changes nothing on the servers."""
    perm = "manage_server"

    def one(self, request, entry):
        """The server it is only for."""
        here = request.GET.get("server", "")
        return entry.only if entry else get_object_or_404(Server, pk=int(here) if here.isdecimal() else 0, status="approved") if here else None

    def get(self, request, pk=None, form=None):
        entry = get_object_or_404(CronEntry, pk=pk) if pk else None
        only = self.one(request, entry)
        return render(request, TPL + "cron_entry.html", {"entry": entry, "only": only, "form": form or CronForm(instance=entry, only=only, initial={} if entry else {"everywhere": True})})

    def post(self, request, pk=None):
        entry, do = get_object_or_404(CronEntry, pk=pk) if pk else None, request.POST.get("do")
        only, everyone = self.one(request, entry), Server.objects.filter(status="approved", enabled=True)
        its = lambda x: {x.only_id} if x.only_id else set((everyone if x.everywhere else everyone.filter(cron_entries=x)).values_list("pk", flat=True))  # noqa: E731
        touched = its(entry) if entry else set()
        if do == "delete" and entry:
            audit.log("cron_deleted", only, request, f"{entry.name} · {entry.when} {entry.user} {entry.command}")
            entry.delete()
        elif do == "save":
            form = CronForm(request.POST, instance=entry, only=only)
            if not form.is_valid():
                return self.get(request, pk, form)
            form.instance.only = only
            entry = form.save()
            touched |= its(entry)
            audit.log("cron_saved", only, request, f"{entry.name} · {entry.when} {entry.user} {entry.command} · " + (only.name if only else t("všetky servery", "all servers") if entry.everywhere else ", ".join(x.name for x in entry.servers.all())))
            for x in [] if only else entry.beaten():  # the common one is stronger (owner, 0.9.68)
                audit.log("cron_deleted", x.only, request, f"{x.name} · {x.when} {x.user} {x.command} · " + t(f"nahradil ho spoločný {entry.name}", f"the common {entry.name} took its place"))
                messages.warning(request, t(f"{x.only.name}: vlastný {x.name} nahradil spoločný {entry.name}.", f"{x.only.name}: the common {entry.name} took the place of its own {x.name}."))
                x.delete()
        else:
            raise Http404
        CronView.check(request, everyone.filter(pk__in=touched))
        messages.success(request, t("Uložené. Na serveroch sa zatiaľ nič nezmenilo. Agent zisťuje, čo sa zmení, potom daj Použiť.", "Saved. Nothing has changed on the servers yet. The agent looks what will change, then choose Apply."))
        return redirect("plugins:netbox_linux_agent:server_cron", only.pk) if only else redirect("plugins:netbox_linux_agent:cron")


class OffersView(PluginView):
    """What is offered while typing: only what the servers can install."""
    perm = "manage_server"

    def get(self, request, pk=None):
        servers = Server.objects.filter(status="approved", enabled=True)
        return JsonResponse({"rows": offers.find(servers.filter(pk=pk) if pk else servers, request.GET.get("q", "")[:60])})


class SourcesView(AccountBase):
    def get(self, request):
        return render(request, TPL + "sources.html", {"rows": Source.objects.prefetch_related("places__server")})


class SourceView(AccountBase):
    """One other source of packages. Whoever owns it can install anything on the server, so it is added only with PIN + 2FA."""

    def get(self, request, pk=None, form=None):
        source = get_object_or_404(Source, pk=pk) if pk else None
        places = {p.server_id: p for p in source.places.all()} if source else {}
        rows = [{"server": s, "on": places.get(s.pk), "changed": s.pk in places and places[s.pk].params != source.params, "job": s.active_job,
                 "old": version_of(s.agent_version) < (0, 8, 9)}
                for s in Server.objects.filter(status="approved", enabled=True).order_by("testing", "name") if s.system.get("manager") == "apt"] if source else []
        return render(request, TPL + "source.html", {"source": source, "form": form or SourceForm(instance=source), "rows": rows})

    def post(self, request, pk=None):
        source, do = get_object_or_404(Source, pk=pk) if pk else None, request.POST.get("do")
        if do == "save":
            form = SourceForm(request.POST, instance=source)
            if not form.is_valid():
                return self.get(request, pk, form)
            source = form.save()
            audit.log("source_saved", None, request, f"{source.name} · {source.url} · {source.fingerprint}")
            messages.success(request, t("Uložené. Na serveroch sa zatiaľ nič nezmenilo.", "Saved. Nothing has changed on the servers yet."))
            return redirect(source.get_absolute_url())
        if source is None or do not in ("set", "off", "delete"):
            raise Http404
        if do == "delete":
            if source.places.exists() or Job.objects.filter(action__in=Job.SOURCE_ACTIONS, status__in=Job.ACTIVE, params__source=source.pk).exists():
                messages.error(request, t("Najprv ho vypni na všetkých serveroch.", "Switch it off on all servers first."))
                return redirect(source.get_absolute_url())
            audit.log("source_deleted", None, request, source.name)
            source.delete()
            return redirect("plugins:netbox_linux_agent:sources")
        servers = list(Server.objects.filter(status="approved", pk__in=[x for x in request.POST.getlist("pk") if x.isdecimal()]))
        if not servers:
            messages.error(request, t("Nie je vybraný žiadny server.", "No server is selected."))
            return redirect(source.get_absolute_url())
        if do == "set" and (why := accounts.confirm(request)):
            audit.log("source_refused", None, request, source.name, ok=False)
            messages.error(request, why)
            return redirect(source.get_absolute_url())
        n = 0
        for srv in servers:
            if version_of(srv.agent_version) < (0, 8, 9):
                job, why = None, t("Najprv aktualizuj agenta.", "Update the agent first.")
            else:
                job, why = queue(srv, "source_" + do, [], request, source.params)
            n += bool(job)
            if job is None:
                messages.error(request, f"{srv.name}: {why}")
        if n:
            messages.success(request, t(f"Úlohy zaradené: {n}. Výsledok sa tu ukáže, keď sa agenti ozvú (do minúty).", f"Jobs queued: {n}. The result is shown here when the agents report (in a minute)."))
        return redirect(source.get_absolute_url())


# notes that say a wish was not fulfilled: no green "it has everything" with them
NOT_DONE = ("time_only_apt", "mirror_arch", "mirror_none", "boot_small", "no_ntpdate", "similar", "must_stay", "no_package", "remove_only_apt")


def note_text(note):
    code, _, rest = note.partition(" ")
    name, _, why = rest.partition("|")
    return {
        "time_only_apt": t("čas cez ntpdate ide iba na Debiane a Ubuntu", "the time with ntpdate is only for Debian and Ubuntu"),
        "mirror_arch": t("zrkadlo sa nemení, tento procesor má vlastný archív", "the mirror stays, this processor has its own archive"),
        "mirror_none": t("server nemá vlastný archív distribúcie medzi zdrojmi, zrkadlo niet kde zmeniť", "the server has no archive of the distribution in its sources, there is no mirror to change"),
        "boot_small": t(f"{rest} sa nenainštaluje, na /boot je menej ako 200 MB voľného miesta", f"{rest} is not installed, /boot has less than 200 MB free"),
        "container": t("kontajner, čas má od hostiteľa", "a container, it has the time of its host"),
        "no_ntpdate": t("ntpdate nie je v repozitári", "ntpdate is not in the repositories"),
        "cron_exists": t(f"ntpdate už je v crone: {rest}, druhý sa nepridá", f"ntpdate is already in cron: {rest}, no second one is added"),
        "renamed": t(f"{rest.replace(' ', ' sa tu volá ', 1)}", f"{rest.replace(' ', ' is called here ', 1)}"),
        "similar": t(f"{rest.replace(' ', ' tu nie je, podobné: ', 1)}", f"{rest.replace(' ', ' is not here, similar: ', 1)}"),
        "must_stay": t(f"{name} sa neodinštaluje" + (f", server potrebuje: {why}" if why else ", závisia od neho iné balíky"), f"{name} is not uninstalled" + (f", the server needs: {why}" if why else ", other packages need it")),
        "not_here": t(f"{name} na serveri nie je" + (f", sú tam: {why}" if why else ""), f"{name} is not on the server" + (f", there are: {why}" if why else "")),
        "no_package": t(f"{rest.replace(' ', ': ', 1)} nepatrí žiadnemu balíku, agent súbory nemaže", f"{rest.replace(' ', ': ', 1)} belongs to no package, the agent deletes no files"),
        "remove_only_apt": t("odinštalovanie ide iba na Debiane a Ubuntu", "uninstalling is only for Debian and Ubuntu"),
        "no_time": t("POZOR: serveru nebude nič nastavovať čas, kódy z mobilu časom prestanú sedieť", "WARNING: nothing will set the time of the server, codes from the phone stop working after a while"),
        "gives_time": t("POZOR: tento server možno dáva čas iným (port 123)", "WARNING: this server may give the time to others (port 123)"),
    }.get(code, note)


class PackagesView(PluginView):
    """Which servers have a package (and in which version)."""

    def get(self, request):
        q, upd = request.GET.get("q", "").strip(), request.GET.get("updates") == "1"
        rows = Package.objects.none()
        if q or upd:
            rows = Package.objects.filter(server__in=accounts.servers_of(request.user)).exclude(version="").select_related("server").order_by("name", "server__name", "pk")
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
        if not accounts.can_manage(request.user) and not Job.objects.restrict(request.user, "add").filter(pk=pk).exists():
            raise Http404
        active = ("queued",) if job.server.online else Job.ACTIVE
        if not Job.objects.filter(pk=pk, status__in=active).update(status="cancelled", finished=timezone.now()):
            messages.error(request, t("Úlohu už prevzal agent, nedá sa zrušiť.", "The agent already took the job, it cannot be cancelled."))
        else:
            audit.log("cancel", job.server, request, f"#{pk} {job.action}")
            if job.action == "root_password":
                rootpw.finished(Job.objects.get(pk=pk), taken=job.status != "queued")
        return redirect("plugins:netbox_linux_agent:job", pk=pk)


class AgentFetchView(PluginView):
    """Ask GitHub for a newer agent. The servers get it only after "Update the agent"."""
    perm = "manage_server"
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


@method_decorator([never_cache, sensitive_post_parameters("password"), sensitive_variables()], name="dispatch")
class MailView(AccountBase):
    """The mail server of the plugin, a test and who gets the notices."""

    def get(self, request, form=None):
        now = mailer.current()
        return render(request, TPL + "mail.html", {"form": form or MailForm(instance=Settings.load()), "now": {k: v for k, v in now.items() if k != "secret"}, "problem": mailer.problem(),
                                                   "pin": bool(mailer.pin_mail()), "to": request.POST.get("to", request.user.email)})

    def post(self, request):
        do, st = request.POST.get("do"), Settings.load()
        if do == "save":
            form = MailForm(request.POST, instance=st)
            if not form.is_valid():
                return self.get(request, form)
            form.save()
            audit.log("mail", None, request, ", ".join(x if x in ("password", "mail_admins") else f"{x}: {form.cleaned_data[x]}" for x in form.changed_data))
            messages.success(request, t("Uložené.", "Saved."))
        elif do == "take":
            if why := mailer.take_over(st):
                messages.error(request, why)
            else:
                audit.log("mail", None, request, "UserPIN")
                messages.success(request, t("Prevzaté z UserPIN.", "Taken from UserPIN."))
        elif do == "test":
            to = request.POST.get("to", "").strip()
            try:
                validate_email(to)
                mailer.send(to, t("Linux Agent: skúšobný mail", "Linux Agent: a test mail"), t("Mail z Linux Agenta funguje.\n", "The mail of Linux Agent works.\n"))
                messages.success(request, t(f"Skúšobný mail odišiel na {to}.", f"The test mail was sent to {to}."))
            except ValidationError:
                messages.error(request, t("Zadaj správnu mailovú adresu.", "Enter a right mail address."))
            except mailer.MailError as e:
                audit.log("mail_failed", None, request, f"{to}: {e}", ok=False)
                messages.error(request, str(e))
        else:
            raise Http404
        return redirect("plugins:netbox_linux_agent:mail")


class SettingsView(PluginView):
    perm = "manage_server"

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
