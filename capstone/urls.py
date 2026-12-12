from django.urls import path

from capstone import views


urlpatterns = [
    path("", views.index),
    path("app.css", views.asset, {"filename": "app.css"}),
    path("app.js", views.asset, {"filename": "app.js"}),
    path("healthz", views.health),
    path("api/session", views.session),
    path("api/forecast-lab", views.forecast_lab),
    path("api/pilot/publish", views.pilot_publish),
    path("api/pilot/queue", views.pilot_queue),
    path("api/account/register", views.account, {"action": "register"}),
    path("api/account/login", views.account, {"action": "login"}),
    path("api/account/logout", views.account, {"action": "logout"}),
    path("api/sample", views.sample),
    path("api/analyze", views.upload),
    path("api/suggest-window", views.window_suggestion),
    path("api/history", views.history),
    path("api/history/<uuid:analysis_id>", views.saved_analysis),
    path("api/benchmark", views.benchmark),
]
