from django.urls import path

from . import views

urlpatterns = [
    path("servers/", views.ServersView.as_view(), name="servers"),
    path("servers/add/", views.InstallView.as_view(), name="install"),
    path("servers/<int:pk>/", views.ServerView.as_view(), name="server"),
    path("servers/<int:pk>/edit/", views.ServerEditView.as_view(), name="server_edit"),
    path("servers/<int:pk>/delete/", views.ServerDeleteView.as_view(), name="server_delete"),
    path("servers/<int:pk>/approve/", views.ServerApproveView.as_view(), name="server_approve"),
    path("servers/<int:pk>/token/", views.ServerTokenView.as_view(), name="server_token"),
    path("servers/<int:pk>/run/", views.RunView.as_view(), name="server_run"),
    path("servers/<int:pk>/<slug:tab>/", views.ServerView.as_view(), name="server_tab"),
    path("audit/", views.AuditView.as_view(), name="audit"),
    path("keys/", views.KeysView.as_view(), name="keys"),
    path("accounts/", views.AccountSwitchView.as_view(), name="account_switch"),
    path("accounts/<slug:action>/", views.AccountView.as_view(), name="account"),
    path("packages/", views.PackagesView.as_view(), name="packages"),
    path("jobs/", views.JobsView.as_view(), name="jobs"),
    path("jobs/<int:pk>/", views.JobView.as_view(), name="job"),
    path("jobs/<int:pk>/cancel/", views.JobCancelView.as_view(), name="job_cancel"),
    path("agent/fetch/", views.AgentFetchView.as_view(), name="agent_fetch"),
    path("settings/", views.SettingsView.as_view(), name="settings"),
]
