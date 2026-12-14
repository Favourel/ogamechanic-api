import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from mechanics.models import RepairRequest
from users.models import Role, User, UserVehicle
from .models import UserVINReport, VINCacheRecord

TEST_MIDDLEWARE = [m for m in settings.MIDDLEWARE if 'debug_toolbar' not in m]


@override_settings(
    STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage',
    WHITENOISE_MANIFEST_STRICT=False,
    MIDDLEWARE=TEST_MIDDLEWARE,
    VEHICLE_DATABASES_API_KEY='test-vdb-key',
    VIN_REPORT_PRICE_NGN=3000,
    PAYSTACK_SECRET_KEY='sk_test_secret',
)
class VINHistoryAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.primary_role, _ = Role.objects.get_or_create(
            name=Role.PRIMARY_USER, defaults={'description': 'Primary User'}
        )
        self.user = User.objects.create_user(
            email='driver@test.com',
            password='Password123!',
            first_name='Tunde',
            last_name='Bakare',
            phone_number='08011112222',
        )
        self.user.roles.add(self.primary_role)
        self.user.active_role = self.primary_role
        self.user.save()

        self.other_user = User.objects.create_user(
            email='other@test.com',
            password='Password123!',
            first_name='Ada',
            last_name='Obi',
            phone_number='08033334444',
        )
        self.other_user.roles.add(self.primary_role)
        self.other_user.active_role = self.primary_role
        self.other_user.save()

        self.valid_vin = '4T1B11HK5JU123456'
        self.client.force_authenticate(user=self.user)

    def test_search_records_report_and_returns_oga_repair_history(self):
        # Create a completed repair matched directly by vehicle_vin
        RepairRequest.objects.create(
            customer=self.other_user,
            service_type='diagnostics',
            vehicle_make='Toyota',
            vehicle_model='Camry',
            vehicle_year=2018,
            vehicle_vin=self.valid_vin.lower(),
            problem_description='Brake pad replacement',
            service_address='Lagos Island, Lagos',
            service_latitude=Decimal('6.454900'),
            service_longitude=Decimal('3.394700'),
            status='completed',
        )
        # Create a completed repair matched via linked user_vehicle__vin
        uv = UserVehicle.objects.create(
            user=self.other_user,
            vin=self.valid_vin,
            make='Toyota',
            model='Camry',
            year=2018,
        )
        RepairRequest.objects.create(
            customer=self.other_user,
            user_vehicle=uv,
            service_type='maintenance',
            vehicle_make='Toyota',
            vehicle_model='Camry',
            vehicle_year=2018,
            vehicle_vin='',
            problem_description='Oil change',
            service_address='Victoria Island, Lagos',
            service_latitude=Decimal('6.428100'),
            service_longitude=Decimal('3.421900'),
            status='completed',
        )

        res = self.client.post(
            '/api/v1/vehicles/vin-history/search/',
            {
                'vin': self.valid_vin.lower(),
                'vehicle_title': '2018 Toyota Camry',
                'make': 'TOYOTA',
                'model': 'Camry',
                'year': 2018,
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['status'])
        data = res.data['data']
        self.assertEqual(data['vin'], self.valid_vin)
        self.assertFalse(data['is_paid'])
        self.assertEqual(data['report_price'], 3000)
        self.assertEqual(data['currency'], 'NGN')
        self.assertIsNone(data['paid_report'])
        self.assertEqual(len(data['oga_repair_history']), 2)

        report = UserVINReport.objects.get(user=self.user, vin=self.valid_vin)
        self.assertEqual(report.vehicle_title, '2018 Toyota Camry')

    def test_search_rejects_invalid_vin(self):
        res = self.client.post(
            '/api/v1/vehicles/vin-history/search/',
            {'vin': 'INVALIDVIN123'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(res.data['status'])

    def test_my_reports_filtering_and_limit(self):
        UserVINReport.objects.create(
            user=self.user, vin=self.valid_vin, vehicle_title='2018 Toyota Camry', is_paid=False
        )
        UserVINReport.objects.create(
            user=self.user,
            vin='1HGCM82633A004352',
            vehicle_title='2003 Honda Accord',
            is_paid=True,
            amount_paid=Decimal('3000.00'),
            paid_at=timezone.now(),
            paid_report_snapshot={'auction': {}, 'title_check': {}, 'stolen_check': {}, 'sales_history': {}},
        )

        res_all = self.client.get('/api/v1/vehicles/vin-history/my-reports/')
        self.assertEqual(res_all.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_all.data['data']), 2)

        res_paid = self.client.get('/api/v1/vehicles/vin-history/my-reports/?paid_only=true')
        self.assertEqual(res_paid.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_paid.data['data']), 1)
        self.assertEqual(res_paid.data['data'][0]['vin'], '1HGCM82633A004352')

    @patch('vehicles.views.PaymentService.initialize_paystack_payment')
    def test_initiate_payment_and_already_paid_short_circuit(self, mock_init):
        mock_init.return_value = {
            'success': True,
            'data': {
                'authorization_url': 'https://checkout.paystack.com/test123',
                'reference': 'vin_4T1B11HK5JU123456_999',
            },
        }
        res = self.client.post(
            '/api/v1/vehicles/vin-history/initiate/',
            {'vin': self.valid_vin},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['data']['already_paid'])
        self.assertEqual(res.data['data']['authorization_url'], 'https://checkout.paystack.com/test123')
        self.assertEqual(res.data['data']['amount'], 3000)

        # Mark as paid and re-initiate -> should NOT call Paystack again
        report = UserVINReport.objects.get(user=self.user, vin=self.valid_vin)
        report.is_paid = True
        report.paid_report_snapshot = {'auction': {'status': 'clean'}}
        report.save()

        mock_init.reset_mock()
        res2 = self.client.post(
            '/api/v1/vehicles/vin-history/initiate/',
            {'vin': self.valid_vin},
            format='json',
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertTrue(res2.data['data']['already_paid'])
        self.assertEqual(res2.data['data']['paid_report'], {'auction': {'status': 'clean'}})
        mock_init.assert_not_called()

    @patch('vehicles.services.requests.get')
    @patch('vehicles.views.PaymentService.verify_paystack_payment')
    def test_verify_payment_fetches_vdb_treats_400_as_clean_and_caches(self, mock_verify, mock_vdb_get):
        mock_verify.return_value = {
            'success': True,
            'data': {
                'status': 'success',
                'amount': 300000,
                'metadata': {'type': 'vin_history_report', 'user_id': str(self.user.id), 'vin': self.valid_vin},
            },
        }

        def fake_vdb(url, headers=None, timeout=20):
            resp = MagicMock()
            if '/auction/' in url:
                resp.status_code = 200
                resp.json.return_value = {'lots': [{'odometer': 45000}]}
            else:
                # 400 means no negative/theft/title/sales records found
                resp.status_code = 400
            return resp

        mock_vdb_get.side_effect = fake_vdb

        res = self.client.post(
            '/api/v1/vehicles/vin-history/verify/',
            {'vin': self.valid_vin, 'reference': 'vin_ref_1'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['data']['is_paid'])
        self.assertEqual(res.data['data']['paid_report']['auction'], {'lots': [{'odometer': 45000}]})
        self.assertEqual(res.data['data']['paid_report']['title_check'], {})
        self.assertEqual(res.data['data']['paid_report']['stolen_check'], {})
        self.assertEqual(res.data['data']['paid_report']['sales_history'], {})
        self.assertEqual(mock_vdb_get.call_count, 4)

        # Idempotent second call with same user/VIN should not call VehicleDatabases again
        mock_vdb_get.reset_mock()
        mock_verify.reset_mock()
        res2 = self.client.post(
            '/api/v1/vehicles/vin-history/verify/',
            {'vin': self.valid_vin, 'reference': 'vin_ref_1'},
            format='json',
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        mock_vdb_get.assert_not_called()
        mock_verify.assert_not_called()

        # Different user verifying for the same VIN within 7 days uses VINCacheRecord (0 VDB calls)
        self.client.force_authenticate(user=self.other_user)
        mock_verify.return_value = {
            'success': True,
            'data': {
                'status': 'success',
                'amount': 300000,
                'metadata': {'type': 'vin_history_report', 'user_id': str(self.other_user.id), 'vin': self.valid_vin},
            },
        }
        res3 = self.client.post(
            '/api/v1/vehicles/vin-history/verify/',
            {'vin': self.valid_vin, 'reference': 'vin_ref_2'},
            format='json',
        )
        self.assertEqual(res3.status_code, status.HTTP_200_OK)
        mock_vdb_get.assert_not_called()

    def test_delete_unpaid_and_protect_paid(self):
        UserVINReport.objects.create(user=self.user, vin=self.valid_vin, is_paid=False)
        res = self.client.delete(f'/api/v1/vehicles/vin-history/my-reports/{self.valid_vin}/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(UserVINReport.objects.filter(user=self.user, vin=self.valid_vin).exists())

        UserVINReport.objects.create(user=self.user, vin=self.valid_vin, is_paid=True)
        res_paid = self.client.delete(f'/api/v1/vehicles/vin-history/my-reports/{self.valid_vin}/')
        self.assertEqual(res_paid.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(UserVINReport.objects.filter(user=self.user, vin=self.valid_vin).exists())

    @patch('vehicles.services.requests.get')
    def test_paystack_webhook_unlocks_vin_report(self, mock_vdb_get):
        resp = MagicMock()
        resp.status_code = 400
        mock_vdb_get.return_value = resp

        payload = {
            'event': 'charge.success',
            'data': {
                'reference': 'vin_webhook_ref_1',
                'amount': 300000,
                'metadata': {
                    'type': 'vin_history_report',
                    'user_id': str(self.user.id),
                    'vin': self.valid_vin,
                },
            },
        }
        body = json.dumps(payload).encode('utf-8')
        signature = hmac.new(
            b'sk_test_secret',
            body,
            hashlib.sha512,
        ).hexdigest()

        self.client.force_authenticate(user=None)
        res = self.client.post(
            '/api/v1/users/paystack/webhook/',
            data=body,
            content_type='application/json',
            HTTP_X_PAYSTACK_SIGNATURE=signature,
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        report = UserVINReport.objects.get(user=self.user, vin=self.valid_vin)
        self.assertTrue(report.is_paid)
        self.assertEqual(report.payment_reference, 'vin_webhook_ref_1')
        self.assertEqual(report.amount_paid, Decimal('3000.00'))
        self.assertIsNotNone(report.paid_report_snapshot)
