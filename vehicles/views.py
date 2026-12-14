import time
import uuid
import logging
from decimal import Decimal
from django.conf import settings
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from mechanics.models import RepairRequest
from mechanics.serializers import RepairRequestListSerializer
from ogamechanic.modules.payment_service import PaymentService

from .models import UserVINReport
from .serializers import (
    VINSearchSerializer,
    VINInitiateSerializer,
    VINVerifySerializer,
    UserVINReportSerializer,
)
from .services import (
    VehicleDatabasesError,
    normalize_vin,
    unlock_vin_report_for_user,
)
from .throttling import VINSearchThrottle, VINPaymentThrottle

logger = logging.getLogger(__name__)

VIN_CALLBACK_URL = 'ogamechanic://vin-payment-callback'


def _envelope(ok: bool, message: str, data=None, http_status: int = status.HTTP_200_OK):
    return Response(
        {'status': ok, 'message': message, 'data': data},
        status=http_status,
    )


def _get_report_price_ngn() -> int:
    return int(getattr(settings, 'VIN_REPORT_PRICE_NGN', 3000))


class VINHistorySearchView(APIView):
    """Log a free VIN search and return Oga Mechanic repair history + paid status."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [VINSearchThrottle]

    def post(self, request):
        serializer = VINSearchSerializer(data=request.data)
        if not serializer.is_valid():
            return _envelope(False, 'Validation failed', serializer.errors, status.HTTP_400_BAD_REQUEST)

        validated = serializer.validated_data
        vin = validated['vin']

        report_obj, created = UserVINReport.objects.get_or_create(
            user=request.user,
            vin=vin,
        )
        # Update metadata if provided (also bumps checked_at via auto_now=True)
        for field in ('vehicle_title', 'make', 'model', 'year'):
            if field in validated and validated[field] not in (None, ''):
                setattr(report_obj, field, validated[field])
        report_obj.save()

        repairs = (
            RepairRequest.objects.filter(
                Q(vehicle_vin__iexact=vin) | Q(user_vehicle__vin__iexact=vin),
                status='completed',
            )
            .select_related('customer', 'mechanic', 'user_vehicle')
            .prefetch_related('problem_resolutions', 'notified_mechanics', 'service_categories')
            .distinct()
            .order_by('-requested_at')
        )
        repair_history = RepairRequestListSerializer(
            repairs, many=True, context={'request': request}
        ).data

        return _envelope(
            True,
            'VIN check recorded',
            {
                'vin': vin,
                'is_paid': report_obj.is_paid,
                'report_price': _get_report_price_ngn(),
                'currency': 'NGN',
                'oga_repair_history': repair_history,
                'paid_report': report_obj.paid_report_snapshot if report_obj.is_paid else None,
            },
        )


class UserVINReportListView(APIView):
    """Fetch the authenticated user's VIN search and purchased reports history."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = UserVINReport.objects.filter(user=request.user).order_by('-checked_at')

        paid_only = request.query_params.get('paid_only', '').lower()
        if paid_only in ('true', '1', 'yes'):
            queryset = queryset.filter(is_paid=True)

        try:
            limit = int(request.query_params.get('limit', 20))
        except (TypeError, ValueError):
            limit = 20
        limit = max(1, min(limit, 100))

        reports = queryset[:limit]
        data = UserVINReportSerializer(reports, many=True).data
        return _envelope(True, 'VIN reports fetched', data)


class VINHistoryInitiatePaymentView(APIView):
    """Initialize Paystack payment for a full VIN report (or return if already paid)."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [VINPaymentThrottle]

    def post(self, request):
        serializer = VINInitiateSerializer(data=request.data)
        if not serializer.is_valid():
            return _envelope(False, 'Validation failed', serializer.errors, status.HTTP_400_BAD_REQUEST)

        vin = serializer.validated_data['vin']

        existing = UserVINReport.objects.filter(
            user=request.user, vin=vin, is_paid=True
        ).first()
        if existing and existing.paid_report_snapshot is not None:
            return _envelope(
                True,
                'Report already unlocked',
                {
                    'already_paid': True,
                    'paid_report': existing.paid_report_snapshot,
                },
            )

        price_ngn = _get_report_price_ngn()
        reference = f'vin_{vin}_{int(time.time())}_{uuid.uuid4().hex[:6]}'

        paystack_resp = PaymentService.initialize_paystack_payment(
            email=request.user.email,
            amount=Decimal(price_ngn),
            reference=reference,
            callback_url=VIN_CALLBACK_URL,
            metadata={
                'type': 'vin_history_report',
                'user_id': str(request.user.id),
                'vin': vin,
            },
        )

        if not paystack_resp.get('success'):
            return _envelope(
                False,
                paystack_resp.get('message', 'Failed to initialize Paystack payment'),
                paystack_resp.get('data'),
                status.HTTP_502_BAD_GATEWAY,
            )

        paystack_data = paystack_resp.get('data', {})
        auth_url = paystack_data.get('authorization_url')
        returned_ref = paystack_data.get('reference') or reference

        report_obj, _ = UserVINReport.objects.get_or_create(
            user=request.user,
            vin=vin,
        )
        if not report_obj.is_paid:
            report_obj.payment_reference = returned_ref
            report_obj.save(update_fields=['payment_reference', 'checked_at'])

        return _envelope(
            True,
            'Payment initialized',
            {
                'already_paid': False,
                'authorization_url': auth_url,
                'reference': returned_ref,
                'amount': price_ngn,
                'currency': 'NGN',
            },
        )


class VINHistoryVerifyPaymentView(APIView):
    """Verify Paystack payment and return cached or fresh VehicleDatabases report."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [VINPaymentThrottle]

    def post(self, request):
        serializer = VINVerifySerializer(data=request.data)
        if not serializer.is_valid():
            return _envelope(False, 'Validation failed', serializer.errors, status.HTTP_400_BAD_REQUEST)

        vin = serializer.validated_data['vin']
        reference = serializer.validated_data['reference']

        # Idempotent fast-path: if already paid & unlocked for this user/VIN, return immediately
        existing = UserVINReport.objects.filter(
            user=request.user,
            vin=vin,
            is_paid=True,
        ).first()
        if existing and existing.paid_report_snapshot is not None:
            return _envelope(
                True,
                'Payment verified and report unlocked',
                {
                    'vin': vin,
                    'is_paid': True,
                    'paid_at': existing.paid_at,
                    'paid_report': existing.paid_report_snapshot,
                },
            )

        verify_resp = PaymentService.verify_paystack_payment(reference)
        if not verify_resp.get('success'):
            return _envelope(
                False,
                verify_resp.get('message', 'Paystack verification failed'),
                verify_resp.get('data'),
                status.HTTP_400_BAD_REQUEST,
            )

        paystack_data = verify_resp.get('data', {})
        if paystack_data.get('status') != 'success':
            return _envelope(
                False,
                f"Payment not successful (status: {paystack_data.get('status')})",
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        price_ngn = _get_report_price_ngn()
        expected_kobo = price_ngn * 100
        paid_kobo = paystack_data.get('amount', 0)
        if paid_kobo < expected_kobo:
            return _envelope(
                False,
                'Paid amount is less than the required report price',
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        metadata = paystack_data.get('metadata') or {}
        meta_vin = normalize_vin(metadata.get('vin', ''))
        if meta_vin and meta_vin != vin:
            return _envelope(
                False,
                'Payment reference does not match the requested VIN',
                None,
                status.HTTP_400_BAD_REQUEST,
            )
        meta_user_id = metadata.get('user_id')
        if meta_user_id and str(meta_user_id) != str(request.user.id):
            return _envelope(
                False,
                'Payment reference does not belong to the authenticated user',
                None,
                status.HTTP_403_FORBIDDEN,
            )

        try:
            report_obj = unlock_vin_report_for_user(
                user=request.user,
                vin=vin,
                reference=reference,
                amount_ngn=Decimal(paid_kobo) / Decimal(100),
            )
        except VehicleDatabasesError as exc:
            logger.error('VehicleDatabases lookup failed for VIN %s: %s', vin, exc)
            return _envelope(
                False,
                'Unable to fetch vehicle history report right now. Please try again.',
                None,
                status.HTTP_502_BAD_GATEWAY,
            )

        return _envelope(
            True,
            'Payment verified and report unlocked',
            {
                'vin': vin,
                'is_paid': True,
                'paid_at': report_obj.paid_at,
                'paid_report': report_obj.paid_report_snapshot,
            },
        )


class UserVINReportDeleteView(APIView):
    """Delete an unpaid recent VIN search for the authenticated user."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, vin):
        normalized = normalize_vin(vin)
        report_obj = UserVINReport.objects.filter(
            user=request.user,
            vin=normalized,
        ).first()
        if not report_obj:
            return _envelope(
                False,
                'VIN report not found',
                None,
                status.HTTP_404_NOT_FOUND,
            )

        if report_obj.is_paid:
            return _envelope(
                False,
                'Paid VIN reports cannot be deleted',
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        report_obj.delete()
        return _envelope(True, 'Recent VIN search removed', None)
