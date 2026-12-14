from decimal import Decimal
from datetime import timedelta
from django.test import TestCase, override_settings
from django.conf import settings
from django.utils import timezone
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework import status
from users.models import User, Role, MerchantProfile, Notification
from products.models import (
    Product,
    ProductView,
    Category,
    ProductRequest,
    ProductRequestReply,
)
from products.view_tracker import record_product_view
from products.tasks import expire_stale_product_requests
from django.core.files.uploadedfile import SimpleUploadedFile
from unittest.mock import patch

TEST_MIDDLEWARE = [m for m in settings.MIDDLEWARE if "debug_toolbar" not in m]


@override_settings(
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    WHITENOISE_MANIFEST_STRICT=False,
    MIDDLEWARE=TEST_MIDDLEWARE,
)
class ProductViewTrackingTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.factory = APIRequestFactory()

        # Roles
        self.merchant_role, _ = Role.objects.get_or_create(
            name=Role.MERCHANT, defaults={"description": "Merchant"}
        )
        self.customer_role, _ = Role.objects.get_or_create(
            name=Role.PRIMARY_USER, defaults={"description": "Primary User"}
        )
        self.admin_role, _ = Role.objects.get_or_create(
            name=Role.ADMIN, defaults={"description": "Admin"}
        )

        # Merchant
        self.merchant = User.objects.create_user(
            email="vendor@test.com",
            password="VendorPass123!",
            first_name="Victor",
            last_name="Vendor",
            phone_number="08012345671",
        )
        self.merchant.roles.add(self.merchant_role)

        # Second merchant
        self.other_merchant = User.objects.create_user(
            email="other_vendor@test.com",
            password="VendorPass123!",
            first_name="Oscar",
            last_name="Other",
            phone_number="08012345672",
        )
        self.other_merchant.roles.add(self.merchant_role)

        # Customer 1
        self.customer1 = User.objects.create_user(
            email="customer1@test.com",
            password="CustomerPass123!",
            first_name="Alice",
            last_name="Smith",
            phone_number="08012345673",
        )
        self.customer1.roles.add(self.customer_role)

        # Customer 2
        self.customer2 = User.objects.create_user(
            email="customer2@test.com",
            password="CustomerPass123!",
            first_name="Bob",
            last_name="Jones",
            phone_number="08012345674",
        )
        self.customer2.roles.add(self.customer_role)

        # Admin
        self.admin_user = User.objects.create_superuser(
            email="admin@test.com",
            password="AdminPass123!",
            first_name="Admin",
            last_name="Root",
        )
        self.admin_user.roles.add(self.admin_role)
        self.admin_user.is_staff = True
        self.admin_user.save()

        # Product
        self.product = Product.objects.create(
            merchant=self.merchant,
            name="2020 Honda Civic",
            price=Decimal("12000000.00"),
            is_active=True,
        )

        self.headers = {
            "HTTP_X_API_KEY": settings.X_API_KEY,
        }

    def test_record_product_view_first_view(self):
        """First view increments views_count, unique_views_count, and creates ProductView."""
        request = self.factory.get("/")
        request.user = self.customer1
        request.META["REMOTE_ADDR"] = "192.168.1.50"
        request.META["HTTP_USER_AGENT"] = "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0)"

        success, reason = record_product_view(self.product, request)
        self.assertTrue(success)
        self.assertEqual(reason, "new_unique_view")

        self.product.refresh_from_db()
        self.assertEqual(self.product.views_count, 1)
        self.assertEqual(self.product.unique_views_count, 1)

        view_entry = ProductView.objects.get(product=self.product, user=self.customer1)
        self.assertEqual(view_entry.view_count, 1)
        self.assertEqual(view_entry.ip_address, "192.168.1.50")

    def test_record_product_view_self_view_suppressed(self):
        """Vendor viewing their own product is ignored."""
        request = self.factory.get("/")
        request.user = self.merchant
        request.META["REMOTE_ADDR"] = "192.168.1.50"

        success, reason = record_product_view(self.product, request)
        self.assertFalse(success)
        self.assertEqual(reason, "self_view")

        self.product.refresh_from_db()
        self.assertEqual(self.product.views_count, 0)
        self.assertEqual(self.product.unique_views_count, 0)
        self.assertEqual(ProductView.objects.count(), 0)

    def test_record_product_view_bot_detected_suppressed(self):
        """Requests from web bots / crawlers are ignored."""
        request = self.factory.get("/")
        request.user = self.customer1
        request.META["REMOTE_ADDR"] = "66.249.66.1"
        request.META["HTTP_USER_AGENT"] = "Googlebot/2.1 (+http://www.google.com/bot.html)"

        success, reason = record_product_view(self.product, request)
        self.assertFalse(success)
        self.assertEqual(reason, "bot_detected")

        self.product.refresh_from_db()
        self.assertEqual(self.product.views_count, 0)

    def test_record_product_view_cooldown(self):
        """Repeat views within cooldown are ignored, after cooldown they increment."""
        request = self.factory.get("/")
        request.user = self.customer1
        request.META["REMOTE_ADDR"] = "192.168.1.50"
        request.META["HTTP_USER_AGENT"] = "Mozilla/5.0"

        # 1st view
        success1, _ = record_product_view(self.product, request, cooldown_minutes=15)
        self.assertTrue(success1)

        # Immediate 2nd view (should be ignored due to cooldown)
        success2, reason2 = record_product_view(self.product, request, cooldown_minutes=15)
        self.assertFalse(success2)
        self.assertEqual(reason2, "cooldown_active")

        self.product.refresh_from_db()
        self.assertEqual(self.product.views_count, 1)
        self.assertEqual(self.product.unique_views_count, 1)

        # Fast forward time beyond cooldown
        view_entry = ProductView.objects.get(product=self.product, user=self.customer1)
        ProductView.objects.filter(id=view_entry.id).update(
            last_viewed_at=timezone.now() - timedelta(minutes=20)
        )

        # 3rd view after cooldown
        success3, reason3 = record_product_view(self.product, request, cooldown_minutes=15)
        self.assertTrue(success3)
        self.assertEqual(reason3, "repeat_view_incremented")

        self.product.refresh_from_db()
        view_entry.refresh_from_db()
        self.assertEqual(self.product.views_count, 2)
        self.assertEqual(self.product.unique_views_count, 1)  # Unique viewers remains 1
        self.assertEqual(view_entry.view_count, 2)

    def test_record_product_view_guest_tracking(self):
        """Guest views with IP address are recorded properly."""
        from django.contrib.auth.models import AnonymousUser

        request = self.factory.get("/")
        request.user = AnonymousUser()
        request.META["HTTP_X_FORWARDED_FOR"] = "102.89.23.4, 172.68.10.1"
        request.META["HTTP_USER_AGENT"] = "Mozilla/5.0"

        success, reason = record_product_view(self.product, request)
        self.assertTrue(success)
        self.assertEqual(reason, "new_unique_view")

        self.product.refresh_from_db()
        self.assertEqual(self.product.views_count, 1)
        self.assertEqual(self.product.unique_views_count, 1)

        view_entry = ProductView.objects.get(product=self.product, ip_address="102.89.23.4")
        self.assertIsNone(view_entry.user)
        self.assertEqual(view_entry.view_count, 1)

    def test_product_detail_view_records_view_and_returns_counts(self):
        """Calling product detail view tracks view and returns views_count in serializer."""
        self.client.force_authenticate(user=self.customer1)
        url = reverse('products:product-detail', kwargs={'id': self.product.id})
        response = self.client.get(url, **self.headers)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertIn("views_count", data)
        self.assertIn("unique_views_count", data)
        self.assertEqual(data["views_count"], 1)
        self.assertEqual(data["unique_views_count"], 1)

        # Check DB
        self.product.refresh_from_db()
        self.assertEqual(self.product.views_count, 1)
        self.assertEqual(self.product.unique_views_count, 1)

    def test_product_viewers_endpoint_authorization(self):
        """Product owner and admin can view viewers; others receive 403; unauth receives 401."""
        url = reverse('products:product-viewers', kwargs={'id': self.product.id})

        # 1. Unauthenticated -> 401
        res_unauth = self.client.get(url, **self.headers)
        self.assertEqual(res_unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        # 2. Other merchant -> 403
        self.client.force_authenticate(user=self.other_merchant)
        res_forbidden = self.client.get(url, **self.headers)
        self.assertEqual(res_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Regular customer -> 403
        self.client.force_authenticate(user=self.customer1)
        res_customer = self.client.get(url, **self.headers)
        self.assertEqual(res_customer.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Product owner (merchant) -> 200
        self.client.force_authenticate(user=self.merchant)
        res_owner = self.client.get(url, **self.headers)
        self.assertEqual(res_owner.status_code, status.HTTP_200_OK)

        # 5. Admin / staff -> 200
        self.client.force_authenticate(user=self.admin_user)
        res_admin = self.client.get(url, **self.headers)
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)

    def test_product_viewers_endpoint_data_and_pagination(self):
        """Product viewers endpoint returns accurate metrics and customer details."""
        # Create views for customer1, customer2, and a guest
        ProductView.objects.create(
            product=self.product,
            user=self.customer1,
            ip_address="192.168.1.1",
            view_count=5,
        )
        ProductView.objects.create(
            product=self.product,
            user=self.customer2,
            ip_address="192.168.1.2",
            view_count=2,
        )
        ProductView.objects.create(
            product=self.product,
            user=None,
            ip_address="192.168.1.99",
            view_count=3,
        )
        # Update product denormalized counts
        Product.objects.filter(id=self.product.id).update(
            views_count=10,
            unique_views_count=3,
        )

        self.client.force_authenticate(user=self.merchant)
        url = reverse('products:product-viewers', kwargs={'id': self.product.id}) + "?limit=10&offset=0"
        response = self.client.get(url, **self.headers)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]

        self.assertEqual(data["product_id"], str(self.product.id))
        self.assertEqual(data["product_name"], "2020 Honda Civic")
        self.assertEqual(data["total_views"], 10)
        self.assertEqual(data["unique_viewers_count"], 3)
        self.assertEqual(data["registered_customers_count"], 2)
        self.assertEqual(data["guest_viewers_count"], 1)
        self.assertEqual(data["total_registered_viewers"], 2)
        self.assertEqual(len(data["viewers"]), 2)

        emails = [v["email"] for v in data["viewers"]]
        self.assertIn("customer1@test.com", emails)
        self.assertIn("customer2@test.com", emails)

    def test_merchant_analytics_view_analytics(self):
        """MerchantAnalyticsView includes view_analytics with total views and top products."""
        # Setup views on product
        Product.objects.filter(id=self.product.id).update(
            views_count=42,
            unique_views_count=18,
        )

        self.client.force_authenticate(user=self.merchant)
        url = reverse('products:merchant-analytics')
        response = self.client.get(url, **self.headers)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertIn("view_analytics", data)
        self.assertEqual(data["view_analytics"]["total_product_views"], 42)
        self.assertEqual(data["view_analytics"]["total_unique_viewers"], 18)
        self.assertTrue(len(data["view_analytics"]["top_viewed_products"]) >= 1)
        self.assertEqual(data["view_analytics"]["top_viewed_products"][0]["name"], "2020 Honda Civic")


@override_settings(
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    WHITENOISE_MANIFEST_STRICT=False,
    MIDDLEWARE=TEST_MIDDLEWARE,
)
class ProductRequestFeatureTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.merchant_role, _ = Role.objects.get_or_create(
            name=Role.MERCHANT, defaults={"description": "Merchant"}
        )
        self.customer_role, _ = Role.objects.get_or_create(
            name=Role.PRIMARY_USER, defaults={"description": "Primary User"}
        )

        self.buyer = User.objects.create_user(
            email="buyer_req@test.com",
            password="Password123!",
            first_name="Emmanuel",
            last_name="Okafor",
            phone_number="08020000001",
        )
        self.buyer.roles.add(self.customer_role)

        self.other_buyer = User.objects.create_user(
            email="other_buyer_req@test.com",
            password="Password123!",
            first_name="Chidi",
            last_name="Nwosu",
            phone_number="08020000002",
        )
        self.other_buyer.roles.add(self.customer_role)

        self.merchant1 = User.objects.create_user(
            email="seller1_req@test.com",
            password="Password123!",
            first_name="Auto",
            last_name="One",
            phone_number="08020000003",
        )
        self.merchant1.roles.add(self.merchant_role)
        MerchantProfile.objects.create(
            user=self.merchant1,
            store_name="AutoParts Lagos",
            cac_number="CAC-1001",
            is_approved=True,
            is_active=True,
            is_subscribed=True,
        )

        self.merchant2 = User.objects.create_user(
            email="seller2_req@test.com",
            password="Password123!",
            first_name="Auto",
            last_name="Two",
            phone_number="08020000004",
        )
        self.merchant2.roles.add(self.merchant_role)
        MerchantProfile.objects.create(
            user=self.merchant2,
            store_name="Abuja Spares",
            cac_number="CAC-1002",
            is_approved=True,
            is_active=True,
            is_subscribed=True,
        )

        self.category = Category.objects.create(name="Spare Parts")
        self.sub_category = Category.objects.create(
            name="Brake Pads", parent_category=self.category
        )

        self.product1 = Product.objects.create(
            merchant=self.merchant1,
            category=self.sub_category,
            name="Honda Accord 2017 Akebono Front Brake Pads",
            price=Decimal("38000.00"),
            stock=5,
            is_active=True,
        )
        self.product1b = Product.objects.create(
            merchant=self.merchant1,
            category=self.sub_category,
            name="Honda Accord 2017 OEM Front Brake Pads",
            price=Decimal("42000.00"),
            stock=3,
            is_active=True,
        )
        self.product1c = Product.objects.create(
            merchant=self.merchant1,
            category=self.sub_category,
            name="Honda Accord 2017 Bosch Front Brake Pads",
            price=Decimal("35000.00"),
            stock=4,
            is_active=True,
        )
        self.product1d = Product.objects.create(
            merchant=self.merchant1,
            category=self.sub_category,
            name="Honda Accord 2017 Brembo Front Brake Pads",
            price=Decimal("50000.00"),
            stock=2,
            is_active=True,
        )
        self.product2 = Product.objects.create(
            merchant=self.merchant2,
            category=self.sub_category,
            name="Accord 2017 Ceramic Brake Pads",
            price=Decimal("31000.00"),
            stock=8,
            is_active=True,
        )

        self.list_create_url = reverse("products:product-request-list-create")
        self.headers = {"HTTP_X_API_KEY": settings.X_API_KEY}

    def _make_image(self, name="part.gif"):
        gif_bytes = (
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00"
            b"\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00"
            b"\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        )
        return SimpleUploadedFile(name, gif_bytes, content_type="image/gif")

    def test_create_product_request_and_notify_sellers(self):
        self.client.force_authenticate(user=self.buyer)
        with patch("products.views._safe_notify_sellers") as mock_notify:
            with self.captureOnCommitCallbacks(execute=True):
                res = self.client.post(
                    self.list_create_url,
                    data={
                        "title": "2017 Honda Accord Front Brake Pads",
                        "description": "Need original Akebono or OEM front brake pads",
                        "category_id": self.category.id,
                        "vehicle_make": "Honda",
                        "vehicle_model": "Accord",
                        "vehicle_year": 2017,
                        "vehicle_vin": "1HGCR2F83HA000000",
                        "condition": "new",
                        "budget_min": "25000.00",
                        "budget_max": "45000.00",
                        "location_state": "Lagos",
                    },
                    format="json",
                )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        body = res.json()
        self.assertTrue(body["status"])
        self.assertEqual(body["data"]["status"], "open")
        self.assertEqual(body["data"]["replies_count"], 0)
        self.assertEqual(body["data"]["requester_name"], "Emmanuel O.")
        mock_notify.assert_called_once_with(body["data"]["id"])

    def test_create_product_request_multipart_image_limit(self):
        self.client.force_authenticate(user=self.buyer)
        res_fail = self.client.post(
            self.list_create_url,
            data={
                "title": "Headlamp",
                "uploaded_images[]": [
                    self._make_image("1.gif"),
                    self._make_image("2.gif"),
                    self._make_image("3.gif"),
                    self._make_image("4.gif"),
                ],
            },
            format="multipart",
        )
        self.assertEqual(res_fail.status_code, status.HTTP_400_BAD_REQUEST)

        res_ok = self.client.post(
            self.list_create_url,
            data={
                "title": "Headlamp",
                "uploaded_images[]": [
                    self._make_image("1.gif"),
                    self._make_image("2.gif"),
                ],
            },
            format="multipart",
        )
        self.assertEqual(res_ok.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(res_ok.json()["data"]["images"]), 2)

    def test_list_scope_mine_and_marketplace_filters(self):
        pr_lagos = ProductRequest.objects.create(
            requester=self.buyer,
            title="2017 Honda Accord Brake Pads",
            category=self.category,
            location_state="Lagos",
        )
        ProductRequest.objects.create(
            requester=self.buyer,
            title="Expired Request",
            status="open",
            expires_at=timezone.now() - timedelta(days=1),
        )
        ProductRequest.objects.create(
            requester=self.merchant1,
            title="Merchant Own Request",
            location_state="Abuja",
        )

        # Buyer cannot browse marketplace scope
        self.client.force_authenticate(user=self.buyer)
        res_forbidden = self.client.get(f"{self.list_create_url}?scope=marketplace")
        self.assertEqual(res_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Buyer mine scope sees both of their own requests
        res_mine = self.client.get(f"{self.list_create_url}?scope=mine")
        self.assertEqual(res_mine.status_code, status.HTTP_200_OK)
        self.assertEqual(res_mine.json()["data"]["count"], 2)

        # Seller marketplace scope excludes expired and own requests, supports filters
        self.client.force_authenticate(user=self.merchant1)
        res_mkt = self.client.get(
            f"{self.list_create_url}?scope=marketplace&state=Lagos&search=Accord&category_id={self.category.id}"
        )
        self.assertEqual(res_mkt.status_code, status.HTTP_200_OK)
        results = res_mkt.json()["data"]["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], str(pr_lagos.id))

    def test_strict_reply_privacy_between_buyer_and_rival_sellers(self):
        pr = ProductRequest.objects.create(
            requester=self.buyer,
            title="2017 Honda Accord Brake Pads",
            category=self.category,
            location_state="Lagos",
        )

        # Merchant 1 replies
        self.client.force_authenticate(user=self.merchant1)
        reply_url = reverse("products:product-request-reply-create", kwargs={"id": pr.id})
        r1 = self.client.post(
            reply_url,
            data={"product_id": str(self.product1.id), "note": "OEM in Lagos"},
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)

        # Buyer received notification
        self.assertTrue(
            Notification.objects.filter(
                user=self.buyer,
                related_object_type="ProductRequest",
                related_object_id=pr.id,
            ).exists()
        )

        # Merchant 2 replies
        self.client.force_authenticate(user=self.merchant2)
        r2 = self.client.post(
            reply_url,
            data={"product_id": str(self.product2.id), "note": "Ceramic in Abuja"},
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED)

        detail_url = reverse("products:product-request-detail", kwargs={"id": pr.id})

        # Buyer sees ALL 2 replies
        self.client.force_authenticate(user=self.buyer)
        buyer_detail = self.client.get(detail_url)
        self.assertEqual(buyer_detail.status_code, status.HTTP_200_OK)
        buyer_data = buyer_detail.json()["data"]
        self.assertTrue(buyer_data["is_owner"])
        self.assertEqual(buyer_data["replies_count"], 2)
        self.assertEqual(len(buyer_data["replies"]), 2)

        # Merchant 1 sees ONLY Merchant 1's reply
        self.client.force_authenticate(user=self.merchant1)
        m1_detail = self.client.get(detail_url)
        self.assertEqual(m1_detail.status_code, status.HTTP_200_OK)
        m1_data = m1_detail.json()["data"]
        self.assertFalse(m1_data["is_owner"])
        self.assertEqual(len(m1_data["replies"]), 1)
        self.assertEqual(m1_data["replies"][0]["seller"]["id"], str(self.merchant1.id))

        # Merchant 2 sees ONLY Merchant 2's reply
        self.client.force_authenticate(user=self.merchant2)
        m2_detail = self.client.get(detail_url)
        self.assertEqual(m2_detail.status_code, status.HTTP_200_OK)
        m2_data = m2_detail.json()["data"]
        self.assertEqual(len(m2_data["replies"]), 1)
        self.assertEqual(m2_data["replies"][0]["seller"]["id"], str(self.merchant2.id))

        # Unrelated buyer gets 403
        self.client.force_authenticate(user=self.other_buyer)
        other_detail = self.client.get(detail_url)
        self.assertEqual(other_detail.status_code, status.HTTP_403_FORBIDDEN)

    def test_reply_guards_duplicate_cap_ownership_and_closed_status(self):
        pr = ProductRequest.objects.create(
            requester=self.buyer,
            title="Brake Pads",
            category=self.category,
        )
        reply_url = reverse("products:product-request-reply-create", kwargs={"id": pr.id})

        # Non-seller cannot reply
        self.client.force_authenticate(user=self.other_buyer)
        res = self.client.post(
            reply_url, data={"product_id": str(self.product1.id)}, format="json"
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Seller cannot attach another seller's product
        self.client.force_authenticate(user=self.merchant1)
        res = self.client.post(
            reply_url, data={"product_id": str(self.product2.id)}, format="json"
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Duplicate product on same request rejected
        self.assertEqual(
            self.client.post(
                reply_url, data={"product_id": str(self.product1.id)}, format="json"
            ).status_code,
            status.HTTP_201_CREATED,
        )
        self.assertEqual(
            self.client.post(
                reply_url, data={"product_id": str(self.product1.id)}, format="json"
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Max 3 replies per seller per request
        self.assertEqual(
            self.client.post(
                reply_url, data={"product_id": str(self.product1b.id)}, format="json"
            ).status_code,
            status.HTTP_201_CREATED,
        )
        self.assertEqual(
            self.client.post(
                reply_url, data={"product_id": str(self.product1c.id)}, format="json"
            ).status_code,
            status.HTTP_201_CREATED,
        )
        res_4th = self.client.post(
            reply_url, data={"product_id": str(self.product1d.id)}, format="json"
        )
        self.assertEqual(res_4th.status_code, status.HTTP_400_BAD_REQUEST)

        # Owner updates status to fulfilled -> further replies rejected
        status_url = reverse("products:product-request-status-update", kwargs={"id": pr.id})
        self.client.force_authenticate(user=self.merchant1)
        self.assertEqual(
            self.client.patch(status_url, data={"status": "fulfilled"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(user=self.buyer)
        res_status = self.client.patch(status_url, data={"status": "fulfilled"}, format="json")
        self.assertEqual(res_status.status_code, status.HTTP_200_OK)
        self.assertEqual(res_status.json()["data"]["status"], "fulfilled")

        self.client.force_authenticate(user=self.merchant2)
        res_closed = self.client.post(
            reply_url, data={"product_id": str(self.product2.id)}, format="json"
        )
        self.assertEqual(res_closed.status_code, status.HTTP_400_BAD_REQUEST)

    def test_product_create_with_product_request_id_shortcut(self):
        pr = ProductRequest.objects.create(
            requester=self.buyer,
            title="Need 2018 Camry Alternator",
            category=self.category,
        )
        self.client.force_authenticate(user=self.merchant1)
        create_url = reverse("products:product-list-create")
        res = self.client.post(
            create_url,
            data={
                "requestType": "inbound",
                "data": {
                    "category_id": self.category.id,
                    "sub_category_id": self.sub_category.id,
                    "name": "2018 Toyota Camry OEM Alternator",
                    "description": "Brand new OEM alternator",
                    "price": "85000.00",
                    "currency": "NGN",
                    "availability": "in_stock",
                    "stock": 2,
                    "delivery_option": "nationwide",
                    "condition": "new",
                    "product_request_id": str(pr.id),
                    "reply_note": "Ready for dispatch",
                },
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        product_id = res.json()["data"]["id"]
        self.assertTrue(
            ProductRequestReply.objects.filter(
                product_request=pr,
                seller=self.merchant1,
                product_id=product_id,
                note="Ready for dispatch",
            ).exists()
        )

    def test_expire_stale_product_requests_task(self):
        stale = ProductRequest.objects.create(
            requester=self.buyer,
            title="Old Request",
            status="open",
            expires_at=timezone.now() - timedelta(hours=1),
        )
        fresh = ProductRequest.objects.create(
            requester=self.buyer,
            title="Fresh Request",
            status="open",
            expires_at=timezone.now() + timedelta(days=5),
        )
        count = expire_stale_product_requests()
        self.assertEqual(count, 1)
        stale.refresh_from_db()
        fresh.refresh_from_db()
        self.assertEqual(stale.status, "expired")
        self.assertEqual(fresh.status, "open")
