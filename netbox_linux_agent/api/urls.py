from django.urls import path

from . import views

app_name = "netbox_linux_agent-api"
urlpatterns = [  # used only by the agent, access = key of the server
    path("agent/", views.IndexView.as_view(), name="agent"),
    path("agent/enroll/", views.EnrollView.as_view(), name="agent_enroll"),
    path("agent/self/", views.SelfView.as_view(), name="agent_self"),
    path("agent/checkin/", views.CheckinView.as_view(), name="agent_checkin"),
    path("agent/pins/", views.PinsView.as_view(), name="agent_pins"),
    path("agent/inventory/", views.InventoryView.as_view(), name="agent_inventory"),
    path("agent/plans/", views.PlansView.as_view(), name="agent_plans"),
    path("agent/prints/", views.PrintsView.as_view(), name="agent_prints"),
    path("agent/offers/", views.OffersView.as_view(), name="agent_offers"),
    path("agent/events/", views.EventsView.as_view()),
    path("agent/job/<int:pk>/", views.JobView.as_view(), name="agent_job"),
]
