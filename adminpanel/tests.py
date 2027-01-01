from django.test import TestCase, override_settings
from django.conf import settings
from rest_framework.test import APIClient
from rest_framework import status
from users.models import User, Role, MechanicProfile, Wallet, BankAccount
from products.models import Category, Product, Order, OrderItem
from mechanics.models import RepairRequest
from decimal import Decimal


TEST_MIDDLEWARE = [m for m in settings.MIDDLEWARE if "debug_toolbar" not in m]


@override_settings(
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    WHITENOISE_MANIFEST_STRICT=False,
    MIDDLEWARE=TEST_MIDDLEWARE,
)
class AdminCategoryAndAccountManagementTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Create admin user
        self.admin_role, _ = Role.objects.get_or_create(
            name=Role.ADMIN, defaults={"description": "Admin"}
        )
        self.primary_role, _ = Role.objects.get_or_create(
            name=Role.PRIMARY_USER, defaults={"description": "Primary User"}
        )
        self.mechanic_role, _ = Role.objects.get_or_create(
            name=Role.MECHANIC, defaults={"description": "Mechanic"}
        )

        self.admin_user = User.objects.create_superuser(
            email="admin@test.com",
            password="AdminPassword123!",
            first_name="Admin",
            last_name="User",
        )
        self.admin_user.roles.add(self.admin_role)
        self.admin_user.is_staff = True
        self.admin_user.save()

        # Regular primary user
        self.primary_user = User.objects.create_user(
            email="customer@test.com",
            password="CustomerPass123!",
            first_name="John",
            last_name="Doe",
            phone_number="08012345678",
        )
        self.primary_user.roles.add(self.primary_role)
        self.primary_user.active_role = self.primary_role
        self.primary_user.save()

        # Mechanic user
        self.mechanic_user = User.objects.create_user(
            email="mechanic@test.com",
            password="MechanicPass123!",
            first_name="Mike",
            last_name="Fixer",
            phone_number="08087654321",
        )
        self.mechanic_user.roles.add(self.mechanic_role)
        self.mechanic_profile = MechanicProfile.objects.create(
            user=self.mechanic_user,
            location="12 Ikeja Way, Lagos",
            is_approved=True,
        )

        # Category
        self.category = Category.objects.create(
            name="Engine Parts",
            description="All engine components",
        )

        self.headers = {
            "HTTP_X_API_KEY": settings.X_API_KEY,
        }
        self.client.force_authenticate(user=self.admin_user)

    def test_get_categories_list(self):
        url = "/api/v1/admin/categories/"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res_data = response.json()
        self.assertTrue(res_data["status"])
        self.assertGreaterEqual(res_data["data"]["total_count"], 1)

    def test_get_category_detail(self):
        url = f"/api/v1/admin/categories/{self.category.pk}/"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res_data = response.json()
        self.assertTrue(res_data["status"])
        self.assertEqual(res_data["data"]["name"], "Engine Parts")

    def test_update_category_put(self):
        url = f"/api/v1/admin/categories/{self.category.pk}/"
        payload = {
            "requestType": "inbound",
            "data": {
                "name": "Engine & Transmission",
                "description": "Updated engine components and transmission parts",
            },
        }
        response = self.client.put(url, data=payload, format="json", **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Engine & Transmission")
        self.assertEqual(self.category.description, "Updated engine components and transmission parts")

    def test_update_category_patch(self):
        url = f"/api/v1/admin/categories/{self.category.pk}/"
        payload = {
            "requestType": "inbound",
            "data": {
                "description": "Patched description only",
            },
        }
        response = self.client.patch(url, data=payload, format="json", **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Engine Parts")
        self.assertEqual(self.category.description, "Patched description only")

    def test_delete_category_success(self):
        new_cat = Category.objects.create(name="Disposable Cat", description="temp")
        url = f"/api/v1/admin/categories/{new_cat.pk}/"
        response = self.client.delete(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Category.objects.filter(pk=new_cat.pk).exists())

    def test_delete_category_protected(self):
        # Product references category with on_delete=models.PROTECT
        product = Product.objects.create(
            name="Test Alternator",
            merchant=self.admin_user,
            category=self.category,
            price=Decimal("45000.00"),
        )
        url = f"/api/v1/admin/categories/{self.category.pk}/"
        response = self.client.delete(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        res_data = response.json()
        self.assertFalse(res_data["status"])
        self.assertIn("products associated with it", res_data["message"])

    def test_account_detail_view_path(self):
        # Add wallet & bank account
        Wallet.objects.create(user=self.primary_user, balance=Decimal("15000.00"), currency="NGN")
        BankAccount.objects.create(
            user=self.primary_user,
            account_name="John Doe",
            account_number="0123456789",
            bank_name="GTBank",
            bank_code="058",
        )

        # Create RepairRequest
        RepairRequest.objects.create(
            customer=self.primary_user,
            mechanic=self.mechanic_user,
            service_type="Brake Repair",
            vehicle_make="Toyota",
            vehicle_model="Corolla",
            vehicle_year=2018,
            problem_description="Brake pads worn out",
            service_address="Victoria Island, Lagos",
            service_latitude=Decimal("6.4281"),
            service_longitude=Decimal("3.4219"),
            status="completed",
            actual_cost=Decimal("25000.00"),
            estimated_cost=Decimal("25000.00"),
        )

        # Create Order with OrderItem
        product = Product.objects.create(
            name="Synthetic Oil 5W-30",
            merchant=self.admin_user,
            category=self.category,
            price=Decimal("18000.00"),
        )
        order = Order.objects.create(
            customer=self.primary_user,
            status="completed",
            payment_status="paid",
            total_amount=Decimal("36000.00"),
        )
        OrderItem.objects.create(
            order=order,
            product=product,
            quantity=2,
            price=Decimal("18000.00"),
        )

        url = f"/api/v1/admin/management/accounts/{self.primary_user.id}/"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]

        # Check user info
        self.assertEqual(data["user"]["email"], "customer@test.com")
        self.assertEqual(data["user"]["first_name"], "John")

        # Check action summaries
        mech_summary = data["action_summaries"]["mechanic_requests"]
        self.assertEqual(mech_summary["total_attempted"], 1)
        self.assertEqual(mech_summary["completed"], 1)
        self.assertEqual(mech_summary["total_spent"], 25000.0)

        prod_summary = data["action_summaries"]["product_orders"]
        self.assertEqual(prod_summary["total_orders"], 1)
        self.assertEqual(prod_summary["completed"], 1)
        self.assertEqual(prod_summary["total_items_purchased"], 2)
        self.assertEqual(prod_summary["total_spent"], 36000.0)

        # Check recent actions contain full details
        recent_repairs = data["recent_actions"]["mechanic_requests"]
        self.assertEqual(len(recent_repairs), 1)
        self.assertEqual(recent_repairs[0]["status"], "completed")
        self.assertEqual(recent_repairs[0]["vehicle"]["make"], "Toyota")
        self.assertEqual(recent_repairs[0]["problem_description"], "Brake pads worn out")
        self.assertEqual(recent_repairs[0]["mechanic"]["name"], "Mike Fixer")

        recent_orders = data["recent_actions"]["product_orders"]
        self.assertEqual(len(recent_orders), 1)
        self.assertEqual(recent_orders[0]["items_count"], 1)
        self.assertEqual(recent_orders[0]["items"][0]["product"]["name"], "Synthetic Oil 5W-30")
        self.assertEqual(recent_orders[0]["items"][0]["quantity"], 2)
        self.assertEqual(recent_orders[0]["items"][0]["subtotal"], 36000.0)

    def test_account_detail_query_param_delegation(self):
        # Test delegation via /management/accounts/?user_id=<id>
        url = f"/api/v1/admin/management/accounts/?user_id={self.primary_user.id}"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["user"]["id"], str(self.primary_user.id))

    def test_account_detail_section_filtering(self):
        # Section mechanic_requests
        url = f"/api/v1/admin/management/accounts/{self.primary_user.id}/?section=mechanic_requests"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertIn("repairs", data)
        self.assertIn("summary", data)

        # Section products
        url = f"/api/v1/admin/management/accounts/{self.primary_user.id}/?section=products"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertIn("orders", data)
        self.assertIn("summary", data)

    def test_create_category(self):
        url = "/api/v1/admin/categories/"
        payload = {
            "requestType": "inbound",
            "data": {
                "name": "Brakes & Suspension",
                "description": "High performance brake components",
            },
        }
        response = self.client.post(url, data=payload, format="json", **self.headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Category.objects.filter(name="Brakes & Suspension").exists())

    def test_merchant_provider_detail(self):
        from users.models import MerchantProfile
        from products.models import ProductReview

        merchant_role, _ = Role.objects.get_or_create(
            name=Role.MERCHANT, defaults={"description": "Merchant"}
        )
        merchant_user = User.objects.create_user(
            email="merchant@test.com",
            password="MerchantPass123!",
            first_name="Store",
            last_name="Owner",
            phone_number="08099887766",
        )
        merchant_user.roles.add(merchant_role)
        MerchantProfile.objects.create(
            user=merchant_user,
            store_name="Auto Store",
            cac_number="RC123456",
        )
        prod = Product.objects.create(
            name="Spark Plug",
            merchant=merchant_user,
            category=self.category,
            price=Decimal("5000.00"),
        )
        ord1 = Order.objects.create(
            customer=self.primary_user,
            status="completed",
            payment_status="paid",
            total_amount=Decimal("10000.00"),
        )
        OrderItem.objects.create(
            order=ord1,
            product=prod,
            quantity=2,
            price=Decimal("5000.00"),
        )
        ProductReview.objects.create(
            product=prod,
            user=self.primary_user,
            rating=5,
            comment="Great spark plugs!",
        )

        # Test activity=products
        url = f"/api/v1/admin/users/merchant/{merchant_user.id}/detail/?activity=products"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["kpis"]["total_products"], 1)
        self.assertEqual(data["kpis"]["total_orders"], 1)
        self.assertEqual(data["kpis"]["total_sales"], 10000.0)
        self.assertEqual(data["kpis"]["avg_rating"], 5.0)
        self.assertEqual(data["activities"]["type"], "products")
        self.assertEqual(len(data["activities"]["products"]), 1)

        # Test activity=orders
        url = f"/api/v1/admin/users/merchant/{merchant_user.id}/detail/?activity=orders"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["activities"]["type"], "orders")
        self.assertEqual(len(data["activities"]["orders"]), 1)

        # Test activity=reviews
        url = f"/api/v1/admin/users/merchant/{merchant_user.id}/detail/?activity=reviews"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["activities"]["type"], "reviews")
        self.assertEqual(len(data["activities"]["reviews"]), 1)

        # Test activity=activity_logs
        url = f"/api/v1/admin/users/merchant/{merchant_user.id}/detail/?activity=activity_logs"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["activities"]["type"], "activity_logs")

    def test_mechanic_provider_detail(self):
        from users.models import MechanicReview

        MechanicReview.objects.create(
            mechanic=self.mechanic_profile,
            user=self.primary_user,
            rating=4,
            comment="Good mechanic",
        )
        url = f"/api/v1/admin/users/mechanic/{self.mechanic_user.id}/detail/?activity=reviews"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["kpis"]["avg_rating"], 4.0)
        self.assertEqual(data["activities"]["type"], "reviews")
        self.assertEqual(len(data["activities"]["reviews"]), 1)

    def test_driver_provider_detail(self):
        from users.models import DriverProfile, DriverReview

        driver_role, _ = Role.objects.get_or_create(
            name=Role.DRIVER, defaults={"description": "Driver"}
        )
        driver_user = User.objects.create_user(
            email="driver@test.com",
            password="DriverPass123!",
            first_name="Speedy",
            last_name="Driver",
            phone_number="08011223344",
        )
        driver_user.roles.add(driver_role)
        driver_profile = DriverProfile.objects.create(
            user=driver_user,
            vehicle_type="car",
            license_number="LIC-12345",
        )
        DriverReview.objects.create(
            driver=driver_profile,
            user=self.primary_user,
            rating=5,
            comment="Excellent driving!",
        )
        url = f"/api/v1/admin/users/driver/{driver_user.id}/detail/?activity=reviews"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["kpis"]["avg_rating"], 5.0)
        self.assertEqual(data["activities"]["type"], "reviews")
        self.assertEqual(len(data["activities"]["reviews"]), 1)

    def test_vehicle_rental_provider_detail(self):
        from users.models import VehicleRentalProfile
        from rentals.models import RentalBooking, RentalReview
        from datetime import date, timedelta
        from decimal import Decimal

        rental_role, _ = Role.objects.get_or_create(
            name=Role.VEHICLE_RENTAL, defaults={"description": "Vehicle Rental"}
        )
        rental_user = User.objects.create_user(
            email="rental@test.com",
            password="RentalPass123!",
            first_name="Rental",
            last_name="Operator",
            phone_number="08099887766",
        )
        rental_user.roles.add(rental_role)
        VehicleRentalProfile.objects.create(
            user=rental_user,
            company_name="Swift Car Rentals",
            location="Lagos, Nigeria",
            cac_number="RC123456",
        )

        # Rental product
        rental_product = Product.objects.create(
            merchant=rental_user,
            name="2022 Toyota Prado",
            price=Decimal("150000.00"),
            is_rental=True,
        )

        # Rental booking
        booking = RentalBooking.objects.create(
            customer=self.primary_user,
            product=rental_product,
            start_date=date.today(),
            end_date=date.today() + timedelta(days=3),
            daily_rate=Decimal("150000.00"),
            total_amount=Decimal("450000.00"),
            status="completed",
            pickup_location="Victoria Island",
            return_location="Victoria Island",
        )

        # Rental review
        RentalReview.objects.create(
            rental=booking,
            customer=self.primary_user,
            rating=5,
            comment="Awesome car rental service!",
        )

        # Query reviews activity
        url = f"/api/v1/admin/users/vehicle-rental/{rental_user.id}/detail/?activity=reviews"
        response = self.client.get(url, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()["data"]
        self.assertEqual(data["profile"]["company_name"], "Swift Car Rentals")
        self.assertEqual(data["kpis"]["total_vehicles"], 1)
        self.assertEqual(data["kpis"]["total_bookings"], 1)
        self.assertEqual(data["kpis"]["completed_rentals"], 1)
        self.assertEqual(data["kpis"]["total_earnings"], 450000.0)
        self.assertEqual(data["kpis"]["avg_rating"], 5.0)
        self.assertEqual(data["activities"]["type"], "reviews")
        self.assertEqual(len(data["activities"]["reviews"]), 1)

        # Query bookings activity
        url_bookings = f"/api/v1/admin/users/vehicle-rental/{rental_user.id}/detail/?activity=bookings"
        response_bookings = self.client.get(url_bookings, **self.headers)
        self.assertEqual(response_bookings.status_code, status.HTTP_200_OK)
        data_alias = response_bookings.json()["data"]
        self.assertEqual(data_alias["activities"]["type"], "bookings")
        self.assertEqual(len(data_alias["activities"]["bookings"]), 1)
        self.assertEqual(data_alias["activities"]["bookings"][0]["product"]["name"], "2022 Toyota Prado")

        # Query vehicles activity
        url_vehicles = f"/api/v1/admin/users/vehicle-rental/{rental_user.id}/detail/?activity=vehicles"
        response_vehicles = self.client.get(url_vehicles, **self.headers)
        self.assertEqual(response_vehicles.status_code, status.HTTP_200_OK)
        data_vehicles = response_vehicles.json()["data"]
        self.assertEqual(data_vehicles["activities"]["type"], "vehicles")
        self.assertEqual(len(data_vehicles["activities"]["vehicles"]), 1)
        self.assertEqual(data_vehicles["activities"]["vehicles"][0]["name"], "2022 Toyota Prado")


class AdminProductRequestsAndTokenRefreshTests(TestCase):
    def setUp(self):
        from django.urls import reverse
        from rest_framework.test import APIClient
        from users.models import MerchantProfile, Role, User

        self.client = APIClient()
        self.headers = {"HTTP_X_API_KEY": settings.X_API_KEY}

        self.admin_user = User.objects.create_superuser(
            email="admin_pr@test.com",
            password="AdminPassword123!",
            first_name="Admin",
            last_name="User",
        )
        self.admin_user.is_staff = True
        self.admin_user.save()

        self.buyer = User.objects.create_user(
            email="buyer_pr@test.com",
            password="Password123!",
            first_name="Buyer",
            last_name="One",
            phone_number="08040000001",
        )
        self.merchant_role, _ = Role.objects.get_or_create(
            name=Role.MERCHANT, defaults={"description": "Merchant"}
        )
        self.merchant = User.objects.create_user(
            email="merchant_pr@test.com",
            password="Password123!",
            first_name="Seller",
            last_name="One",
            phone_number="08040000002",
        )
        self.merchant.roles.add(self.merchant_role)
        MerchantProfile.objects.create(
            user=self.merchant,
            store_name="Lagos Auto Hub",
            cac_number="CAC-PR-1",
            is_approved=True,
            is_active=True,
        )

    def test_staff_token_refresh(self):
        from django.urls import reverse
        from rest_framework_simplejwt.tokens import RefreshToken

        url = reverse("adminpanel:admin-token-refresh")

        # Staff refresh token succeeds
        staff_refresh = str(RefreshToken.for_user(self.admin_user))
        res = self.client.post(
            url,
            data={"refresh": staff_refresh},
            format="json",
            **self.headers,
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        body = res.json()
        self.assertTrue(body["status"])
        self.assertIn("access", body["data"])

        # Non-staff user refresh token is rejected with 403
        buyer_refresh = str(RefreshToken.for_user(self.buyer))
        res_non_staff = self.client.post(
            url,
            data={"refresh": buyer_refresh},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_non_staff.status_code, status.HTTP_403_FORBIDDEN)

        # Invalid refresh token returns 401
        res_invalid = self.client.post(
            url,
            data={"refresh": "not-a-valid-token"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_invalid.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_admin_product_requests_list_detail_and_moderate(self):
        from decimal import Decimal
        from django.urls import reverse
        from products.models import (
            Category,
            Product,
            ProductRequest,
            ProductRequestReply,
        )
        from users.models import Notification

        cat = Category.objects.create(name="Engine Parts")
        pr = ProductRequest.objects.create(
            requester=self.buyer,
            title="2019 Camry Alternator",
            description="Need original Denso alternator",
            category=cat,
            budget_min=Decimal("40000.00"),
            budget_max=Decimal("70000.00"),
            location_state="Lagos",
        )
        prod = Product.objects.create(
            merchant=self.merchant,
            category=cat,
            name="Denso Alternator 2019 Camry",
            price=Decimal("55000.00"),
            stock=3,
            is_active=True,
        )
        ProductRequestReply.objects.create(
            product_request=pr,
            seller=self.merchant,
            product=prod,
            note="Original Denso available",
        )

        # Non-staff forbidden
        self.client.force_authenticate(user=self.buyer)
        list_url = reverse("adminpanel:admin-product-request-list")
        self.assertEqual(
            self.client.get(list_url, **self.headers).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Staff list with filters
        self.client.force_authenticate(user=self.admin_user)
        res_list = self.client.get(
            f"{list_url}?status=open&category={cat.id}&search=Camry&limit=20&offset=0",
            **self.headers,
        )
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        list_data = res_list.json()["data"]
        self.assertEqual(list_data["total_count"], 1)
        item = list_data["results"][0]
        self.assertEqual(item["id"], str(pr.id))
        self.assertEqual(item["buyer"]["email"], self.buyer.email)
        self.assertEqual(item["offers_count"], 1)
        self.assertEqual(item["location"], "Lagos")

        # Detail with offers
        detail_url = reverse(
            "adminpanel:admin-product-request-detail", kwargs={"request_id": pr.id}
        )
        res_detail = self.client.get(detail_url, **self.headers)
        self.assertEqual(res_detail.status_code, status.HTTP_200_OK)
        detail_data = res_detail.json()["data"]
        self.assertEqual(len(detail_data["offers"]), 1)
        self.assertEqual(detail_data["offers"][0]["merchant_name"], "Lagos Auto Hub")
        self.assertEqual(detail_data["offers"][0]["price"], "55000.00")

        # Moderate / close with reason
        res_patch = self.client.patch(
            detail_url,
            data={"status": "closed", "reason": "Duplicate spam request"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_patch.status_code, status.HTTP_200_OK)
        self.assertEqual(res_patch.json()["data"]["status"], "closed")
        pr.refresh_from_db()
        self.assertEqual(pr.status, "closed")
        self.assertTrue(
            Notification.objects.filter(
                user=self.buyer,
                related_object_type="ProductRequest",
                related_object_id=pr.id,
            ).exists()
        )


@override_settings(
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    WHITENOISE_MANIFEST_STRICT=False,
    MIDDLEWARE=TEST_MIDDLEWARE,
)
class AdminP0P1SpecEndpointsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin_role, _ = Role.objects.get_or_create(
            name=Role.ADMIN, defaults={"description": "Admin"}
        )
        self.primary_role, _ = Role.objects.get_or_create(
            name=Role.PRIMARY_USER, defaults={"description": "Primary User"}
        )
        self.mechanic_role, _ = Role.objects.get_or_create(
            name=Role.MECHANIC, defaults={"description": "Mechanic"}
        )
        self.merchant_role, _ = Role.objects.get_or_create(
            name=Role.MERCHANT, defaults={"description": "Merchant"}
        )

        self.admin_user = User.objects.create_superuser(
            email="dispatch_admin@test.com",
            password="AdminPassword123!",
            first_name="Admin",
            last_name="Dispatch",
        )
        self.admin_user.roles.add(self.admin_role)
        self.admin_user.is_staff = True
        self.admin_user.save()

        self.customer = User.objects.create_user(
            email="repair_customer@test.com",
            password="CustomerPassword123!",
            first_name="Ada",
            last_name="Obi",
            phone_number="08011112222",
        )
        self.customer.roles.add(self.primary_role)
        self.customer.active_role = self.primary_role
        self.customer.save()

        self.near_mech = User.objects.create_user(
            email="near_mech@test.com",
            password="MechPassword123!",
            first_name="Near",
            last_name="Fixer",
            phone_number="08022223333",
        )
        self.near_mech.roles.add(self.mechanic_role)
        self.near_mech_profile = MechanicProfile.objects.create(
            user=self.near_mech,
            location="Kubwa, Abuja",
            lga="Bwari",
            latitude=Decimal("9.150000"),
            longitude=Decimal("7.320000"),
            is_approved=True,
            is_active=True,
        )

        self.far_mech = User.objects.create_user(
            email="far_mech@test.com",
            password="MechPassword123!",
            first_name="Far",
            last_name="Fixer",
            phone_number="08033334444",
        )
        self.far_mech.roles.add(self.mechanic_role)
        self.far_mech_profile = MechanicProfile.objects.create(
            user=self.far_mech,
            location="Victoria Island, Lagos",
            lga="Eti-Osa",
            latitude=Decimal("6.428100"),
            longitude=Decimal("3.421900"),
            is_approved=True,
            is_active=True,
        )

        self.headers = {"HTTP_X_API_KEY": settings.X_API_KEY}
        self.client.force_authenticate(user=self.admin_user)

    def test_site_domain_is_api_ogamechanic_org(self):
        self.assertEqual(settings.SITE_DOMAIN, "https://api.ogamechanic.org")

    def test_contact_message_patch_update(self):
        from users.models import ContactMessage

        msg = ContactMessage.objects.create(
            first_name="Grace",
            last_name="Uche",
            email="grace@example.com",
            contact_number="08099998888",
            message="Need help with my order",
        )
        url = f"/api/v1/admin/contact/messages/{msg.id}/update/"
        res = self.client.patch(
            url,
            data={"status": "resolved", "is_read": True, "admin_note": "Called customer"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        msg.refresh_from_db()
        self.assertEqual(msg.status, "resolved")
        self.assertTrue(msg.is_read)
        self.assertEqual(msg.response_notes, "Called customer")
        self.assertIsNotNone(msg.responded_at)

    def test_self_service_and_admin_account_deletion(self):
        # Self-service DELETE /api/v1/users/account/
        temp_user = User.objects.create_user(
            email="selfdelete@test.com",
            password="MyPassword123!",
            first_name="Self",
            last_name="Delete",
            phone_number="08055556666",
        )
        self.client.force_authenticate(user=temp_user)
        res = self.client.delete(
            "/api/v1/users/account/",
            data={"password": "MyPassword123!", "reason": "No longer needed"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        temp_user.refresh_from_db()
        self.assertFalse(temp_user.is_active)
        self.assertTrue(temp_user.email.startswith("deleted_"))
        self.assertEqual(temp_user.first_name, "Deleted")

        # Admin POST /api/v1/admin/users/<user_id>/delete/
        self.client.force_authenticate(user=self.admin_user)
        res_admin = self.client.post(
            f"/api/v1/admin/users/{self.customer.id}/delete/",
            data={"reason": "Email deletion request"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_active)
        self.assertTrue(self.customer.email.startswith("deleted_"))

    def test_repair_nearby_mechanics_and_admin_dispatch(self):
        repair = RepairRequest.objects.create(
            customer=self.customer,
            service_type="Battery Replacement",
            vehicle_make="Toyota",
            vehicle_model="Corolla",
            vehicle_year=2020,
            problem_description="Car will not crank",
            service_address="Kubwa Express, Abuja",
            service_latitude=Decimal("9.144000"),
            service_longitude=Decimal("7.314000"),
            status="pending",
            otp_code="123456",
        )

        # Nearby within 20 km -> only near_mech
        res_near = self.client.get(
            f"/api/v1/admin/management/repairs/{repair.id}/nearby-mechanics/?radius=20",
            **self.headers,
        )
        self.assertEqual(res_near.status_code, status.HTTP_200_OK)
        mechs = res_near.json()["data"]["mechanics"]
        self.assertEqual(len(mechs), 1)
        self.assertEqual(mechs[0]["user_id"], str(self.near_mech.id))
        self.assertLessEqual(mechs[0]["distance_km"], 20.0)

        # include_all=true -> returns both sorted nearest first
        res_all = self.client.get(
            f"/api/v1/admin/management/repairs/{repair.id}/nearby-mechanics/?include_all=true",
            **self.headers,
        )
        all_mechs = res_all.json()["data"]["mechanics"]
        self.assertEqual(len(all_mechs), 2)
        self.assertEqual(all_mechs[0]["user_id"], str(self.near_mech.id))

        # Assign mechanic
        res_assign = self.client.post(
            f"/api/v1/admin/management/repairs/{repair.id}/assign-mechanic/",
            data={
                "mechanic_id": str(self.near_mech.id),
                "estimated_cost": 15000,
                "note": "Dispatched by support",
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(res_assign.status_code, status.HTTP_200_OK)
        repair.refresh_from_db()
        self.assertEqual(repair.mechanic_id, self.near_mech.id)
        self.assertEqual(repair.status, "accepted")
        self.assertEqual(repair.estimated_cost, Decimal("15000.00"))

        # Repair detail GET
        res_detail = self.client.get(
            f"/api/v1/admin/management/mechanics/repairs/{repair.id}/",
            **self.headers,
        )
        self.assertEqual(res_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(res_detail.json()["data"]["mechanic"]["email"], self.near_mech.email)

    def test_product_is_rental_filter_soft_unlist_and_bulk_status(self):
        cat = Category.objects.create(name="Vehicles", description="Vehicles")
        p_sale = Product.objects.create(
            merchant=self.admin_user,
            category=cat,
            name="Brake Pad",
            price=Decimal("10000.00"),
            is_rental=False,
            is_active=True,
        )
        p_rental = Product.objects.create(
            merchant=self.admin_user,
            category=cat,
            name="2023 Audi A6 Rental",
            price=Decimal("50000.00"),
            is_rental=True,
            is_active=True,
        )

        # is_rental=true filter
        res_rent = self.client.get(
            "/api/v1/admin/management/ecommerce/?type=product&is_rental=true",
            **self.headers,
        )
        self.assertEqual(res_rent.status_code, status.HTTP_200_OK)
        self.assertEqual(res_rent.json()["data"]["total_count"], 1)
        self.assertEqual(res_rent.json()["data"]["products"][0]["id"], str(p_rental.id))

        # Single detail + soft unlist (requires reason)
        detail_url = f"/api/v1/admin/management/products/{p_sale.id}/"
        self.assertEqual(self.client.get(detail_url, **self.headers).status_code, 200)
        res_no_reason = self.client.patch(
            detail_url, data={"is_active": False}, format="json", **self.headers
        )
        self.assertEqual(res_no_reason.status_code, status.HTTP_400_BAD_REQUEST)

        res_unlist = self.client.patch(
            detail_url,
            data={"is_active": False, "reason": "Prohibited item"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_unlist.status_code, status.HTTP_200_OK)
        p_sale.refresh_from_db()
        self.assertFalse(p_sale.is_active)

        # Bulk restore
        res_bulk = self.client.post(
            "/api/v1/admin/management/products/bulk-status/",
            data={"product_ids": [str(p_sale.id)], "is_active": True},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_bulk.status_code, status.HTTP_200_OK)
        p_sale.refresh_from_db()
        self.assertTrue(p_sale.is_active)

    def test_withdrawal_list_and_reject_refund(self):
        from users.models import Transaction

        wallet = Wallet.objects.create(user=self.near_mech, balance=Decimal("5000.00"))
        tx = Transaction.objects.create(
            wallet=wallet,
            amount=Decimal("20000.00"),
            transaction_type="withdrawal",
            reference="WD-TEST-001",
            status="pending",
        )
        res_list = self.client.get("/api/v1/admin/management/withdrawals/?status=pending", **self.headers)
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        self.assertEqual(res_list.json()["data"]["total_count"], 1)

        res_reject = self.client.patch(
            f"/api/v1/admin/management/withdrawals/{tx.id}/",
            data={"action": "reject", "reason": "Invalid account name"},
            format="json",
            **self.headers,
        )
        self.assertEqual(res_reject.status_code, status.HTTP_200_OK)
        tx.refresh_from_db()
        wallet.refresh_from_db()
        self.assertEqual(tx.status, "cancelled")
        self.assertEqual(wallet.balance, Decimal("25000.00"))

