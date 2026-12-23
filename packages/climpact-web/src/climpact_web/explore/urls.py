from django.urls import path

from climpact_web.explore import views

app_name = "explore"

urlpatterns = [
    path("", views.page, name="page"),
    path("stations.json", views.stations, name="stations"),
    path("places.json", views.places, name="places"),
    path("go", views.go, name="go"),
    path("suggest.json", views.suggest, name="suggest"),
    path("station/<str:station_id>", views.station, name="station"),
    path("station/<str:station_id>/make", views.make, name="make"),
]
