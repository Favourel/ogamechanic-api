import re
import logging
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import VINCacheRecord, UserVINReport

logger = logging.getLogger(__name__)

VIN_REGEX = re.compile(r'^[A-HJ-NPR-Z0-9]{17}$')


def normalize_vin(vin: str) -> str:
    return (vin or '').strip().upper()


def is_valid_vin(vin: str) -> bool:
    return bool(VIN_REGEX.match(normalize_vin(vin)))


class VehicleDatabasesError(Exception):
    """Raised when VehicleDatabases API fails with an unexpected error."""


class VehicleDatabasesService:
    """Service for fetching and caching VehicleDatabases VIN reports."""

    BASE_URL = 'https://api.vehicledatabases.com'
    ENDPOINTS = {
        'auction': 'auction',
        'title_check': 'title-check',
        'stolen_check': 'stolen-check',
        'sales_history': 'saleshistory',
    }

    @classmethod
    def _fetch_single_endpoint(cls, slug: str, vin: str, api_key: str) -> dict:
        url = f'{cls.BASE_URL}/{slug}/{vin}'
        headers = {'x-AuthKey': api_key}
        try:
            response = requests.get(url, headers=headers, timeout=20)
        except requests.RequestException as exc:
            raise VehicleDatabasesError(
                f'Network error calling VehicleDatabases {slug}: {exc}'
            ) from exc

        if response.status_code == 200:
            try:
                data = response.json()
                return data if isinstance(data, dict) else {'data': data}
            except ValueError:
                return {}

        # Per VehicleDatabases API contract, HTTP 400 means no records found (clean)
        if response.status_code == 400:
            return {}

        raise VehicleDatabasesError(
            f'VehicleDatabases {slug} returned HTTP {response.status_code}'
        )

    @classmethod
    def fetch_or_get_cached_report(cls, vin: str) -> dict:
        vin = normalize_vin(vin)
        cached = VINCacheRecord.objects.filter(vin=vin).first()
        if cached and cached.is_fresh():
            return cached.to_report_dict()

        api_key = getattr(settings, 'VEHICLE_DATABASES_API_KEY', '')
        if not api_key:
            raise VehicleDatabasesError('VEHICLE_DATABASES_API_KEY is not configured')

        results = {}
        with ThreadPoolExecutor(max_workers=len(cls.ENDPOINTS)) as executor:
            futures = {
                key: executor.submit(cls._fetch_single_endpoint, slug, vin, api_key)
                for key, slug in cls.ENDPOINTS.items()
            }
            for key, future in futures.items():
                results[key] = future.result()

        record, _ = VINCacheRecord.objects.update_or_create(
            vin=vin,
            defaults={
                'auction_data': results['auction'],
                'title_check_data': results['title_check'],
                'stolen_check_data': results['stolen_check'],
                'sales_history_data': results['sales_history'],
            },
        )
        return record.to_report_dict()


def unlock_vin_report_for_user(
    user,
    vin: str,
    reference: str,
    amount_ngn: Decimal,
) -> UserVINReport:
    """
    Idempotently unlock a paid VIN report for a user.
    Used by both the /verify/ endpoint and the Paystack charge.success webhook.
    """
    vin = normalize_vin(vin)

    with transaction.atomic():
        report_obj, _ = UserVINReport.objects.select_for_update().get_or_create(
            user=user,
            vin=vin,
        )
        if report_obj.is_paid and report_obj.paid_report_snapshot is not None:
            return report_obj

        combined_report = VehicleDatabasesService.fetch_or_get_cached_report(vin)
        report_obj.is_paid = True
        if reference:
            report_obj.payment_reference = reference
        report_obj.amount_paid = amount_ngn
        if not report_obj.paid_at:
            report_obj.paid_at = timezone.now()
        report_obj.paid_report_snapshot = combined_report
        report_obj.save()
        return report_obj


def handle_vin_history_webhook(data: dict) -> bool:
    """
    Process a Paystack charge.success webhook payload for a VIN history report.
    Returns True if handled, False otherwise.
    """
    from django.contrib.auth import get_user_model

    metadata = data.get('metadata') or {}
    if metadata.get('type') != 'vin_history_report':
        return False

    reference = data.get('reference')
    vin = normalize_vin(metadata.get('vin', ''))
    user_id = metadata.get('user_id')
    amount_kobo = data.get('amount', 0)
    expected_kobo = int(getattr(settings, 'VIN_REPORT_PRICE_NGN', 3000)) * 100

    if not reference or not is_valid_vin(vin) or not user_id:
        logger.warning('Invalid VIN webhook metadata: %s', metadata)
        return False

    if amount_kobo < expected_kobo:
        logger.warning(
            'VIN webhook amount %s < expected %s for ref %s',
            amount_kobo,
            expected_kobo,
            reference,
        )
        return False

    User = get_user_model()
    user = User.objects.filter(id=user_id).first()
    if not user:
        logger.warning('VIN webhook user %s not found', user_id)
        return False

    unlock_vin_report_for_user(
        user=user,
        vin=vin,
        reference=reference,
        amount_ngn=Decimal(amount_kobo) / Decimal(100),
    )
    return True
