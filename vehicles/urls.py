from django.urls import path
from . import views

app_name = 'vehicles'

urlpatterns = [
    path(
        'vin-history/search/',
        views.VINHistorySearchView.as_view(),
        name='vin-history-search',
    ),
    path(
        'vin-history/my-reports/',
        views.UserVINReportListView.as_view(),
        name='vin-history-my-reports',
    ),
    path(
        'vin-history/initiate/',
        views.VINHistoryInitiatePaymentView.as_view(),
        name='vin-history-initiate',
    ),
    path(
        'vin-history/verify/',
        views.VINHistoryVerifyPaymentView.as_view(),
        name='vin-history-verify',
    ),
    path(
        'vin-history/my-reports/<str:vin>/',
        views.UserVINReportDeleteView.as_view(),
        name='vin-history-delete',
    ),
]
