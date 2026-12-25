from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/state", views.api_state, name="api_state"),
    path("api/orebody", views.api_orebody, name="api_orebody"),
    path("api/tick", views.api_tick, name="api_tick"),
    path("api/command", views.api_command, name="api_command"),
    path("api/say", views.api_say, name="api_say"),
    path("api/click", views.api_click, name="api_click"),
    path("api/clicks/clear", views.api_clicks_clear, name="api_clicks_clear"),
    path("api/tool", views.api_tool, name="api_tool"),
    path("api/saves", views.api_saves, name="api_saves"),
    path("api/save", views.api_save, name="api_save"),
    path("api/load", views.api_load, name="api_load"),
    path("api/inbox", views.api_inbox, name="api_inbox"),
    path("api/inbox/ack", views.api_inbox_ack, name="api_inbox_ack"),
    path("api/dem/upload", views.api_dem_upload, name="api_dem_upload"),
    path("api/export/water.csv", views.api_export_water_csv, name="api_export_water_csv"),
    path("api/export/economics.csv", views.api_export_economics_csv, name="api_export_economics_csv"),
    path("api/export/report.md", views.api_export_report_md, name="api_export_report_md"),
    path("api/export/timeseries.csv", views.api_export_timeseries_csv, name="api_export_timeseries_csv"),
    path("api/export/bundle.zip", views.api_export_bundle_zip, name="api_export_bundle_zip"),
    path("api/export/student_lab.md", views.api_export_student_lab_md, name="api_export_student_lab_md"),
    path("api/cross_section", views.api_cross_section, name="api_cross_section"),
]
