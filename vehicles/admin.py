from django.contrib import admin
from .models import VINCacheRecord, UserVINReport


@admin.register(VINCacheRecord)
class VINCacheRecordAdmin(admin.ModelAdmin):
    list_display = ('vin', 'fetched_at')
    search_fields = ('vin',)
    readonly_fields = ('fetched_at',)


@admin.register(UserVINReport)
class UserVINReportAdmin(admin.ModelAdmin):
    list_display = ('vin', 'user', 'vehicle_title', 'is_paid', 'amount_paid', 'paid_at', 'checked_at')
    list_filter = ('is_paid', 'make', 'year')
    search_fields = ('vin', 'user__email', 'vehicle_title', 'payment_reference')
    readonly_fields = ('checked_at', 'paid_at')
