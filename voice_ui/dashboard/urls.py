from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.dashboard, name="home"),
    path("clinics/", views.clinics, name="clinics"),
    path("clinics/delete/", views.delete_clinic, name="delete_clinic"),
    path("start-server/", views.start_server, name="start_server"),
    path("call-single/", views.call_single, name="call_single"),
    path("upload-csv/", views.upload_csv, name="upload_csv"),
    path("refresh-clinics/", views.refresh_clinics, name="refresh_clinics"),
    path("refresh-logs/", views.refresh_logs, name="refresh_logs"),
]

