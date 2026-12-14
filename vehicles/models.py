import uuid
from datetime import timedelta
from django.conf import settings
from django.db import models
from django.utils import timezone


class VINCacheRecord(models.Model):
    """Global 7-day cache for VehicleDatabases responses to save API credits."""

    vin = models.CharField(max_length=17, unique=True, db_index=True)
    auction_data = models.JSONField(null=True, blank=True)
    title_check_data = models.JSONField(null=True, blank=True)
    stolen_check_data = models.JSONField(null=True, blank=True)
    sales_history_data = models.JSONField(null=True, blank=True)
    fetched_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-fetched_at']
        verbose_name = 'VIN Cache Record'
        verbose_name_plural = 'VIN Cache Records'

    def __str__(self):
        return f"{self.vin} (fetched {self.fetched_at:%Y-%m-%d})"

    def is_fresh(self, days: int = None) -> bool:
        ttl_days = days if days is not None else getattr(settings, 'VIN_CACHE_TTL_DAYS', 7)
        return self.fetched_at >= timezone.now() - timedelta(days=ttl_days)

    def to_report_dict(self) -> dict:
        return {
            'auction': self.auction_data if self.auction_data is not None else {},
            'title_check': self.title_check_data if self.title_check_data is not None else {},
            'stolen_check': self.stolen_check_data if self.stolen_check_data is not None else {},
            'sales_history': self.sales_history_data if self.sales_history_data is not None else {},
        }


class UserVINReport(models.Model):
    """Per-user VIN search history and paid report ownership."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='vin_reports',
    )
    vin = models.CharField(max_length=17, db_index=True)
    vehicle_title = models.CharField(max_length=120, blank=True, default='')
    make = models.CharField(max_length=100, blank=True, default='')
    model = models.CharField(max_length=100, blank=True, default='')
    year = models.PositiveIntegerField(null=True, blank=True)
    is_paid = models.BooleanField(default=False)
    payment_reference = models.CharField(
        max_length=100, null=True, blank=True, unique=True
    )
    amount_paid = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_report_snapshot = models.JSONField(null=True, blank=True)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-checked_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'vin'],
                name='unique_user_vin_report',
            )
        ]
        indexes = [
            models.Index(fields=['user', '-checked_at']),
            models.Index(fields=['user', 'is_paid']),
        ]
        verbose_name = 'User VIN Report'
        verbose_name_plural = 'User VIN Reports'

    def __str__(self):
        status = 'PAID' if self.is_paid else 'FREE'
        return f"{self.vin} - {self.user} ({status})"
