from rest_framework import status as http_status
from rest_framework.views import APIView
from rest_framework.permissions import IsAdminUser, AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.db.models import Sum, Count, F, DecimalField, ExpressionWrapper, Avg, Q
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek
from django.db import models
from django.utils import timezone
from django.contrib.auth import authenticate
from datetime import timedelta

from ogamechanic.modules.utils import (
    api_response,
    incoming_request_checks,
    get_incoming_request_checks,
)
from users.models import (
    User,
    Role,
    Notification,
    Wallet,
    Transaction,
    BankAccount,
    MerchantProfile,
    MechanicProfile,
    DriverProfile,
    RiderProfile,
    AreaOfSpecialization,
    VehicleRentalProfile,
)
from users.serializers import (
    MechanicProfileSerializer,
    DriverProfileSerializer,
    MerchantProfileSerializer,
    RiderProfileSerializer,
    CustomTokenObtainPairSerializer,
    PasswordResetSerializer,
    ContactMessageSerializer,
    ContactMessageAdminSerializer,
    EmailSubscriptionSerializer,
    AreaOfSpecializationSerializer,
    VehicleRentalProfileSerializer,
)
from users.views import (
    _compute_kyc,
    MERCHANT_KYC_REQUIRED_FIELDS,
    MECHANIC_KYC_REQUIRED_FIELDS,
    DRIVER_KYC_REQUIRED_FIELDS,
    RIDER_KYC_REQUIRED_FIELDS,
    VEHICLE_RENTAL_KYC_REQUIRED_FIELDS,
)
from mechanics.models import MechanicVehicleExpertise
from mechanics.serializers import (
    MechanicVehicleExpertiseSerializer,
    AdminMechanicVehicleExpertiseSerializer,
    AdminMechanicVehicleExpertiseCreateSerializer
)
from products.models import Order, OrderItem, ProductReview
from products.serializers import CategorySerializer
from users.services import NotificationService
import logging

logger = logging.getLogger(__name__)

# ============================================================================
# ADMIN AUTHENTICATION ENDPOINTS
# ============================================================================


class AdminLoginView(TokenObtainPairView):
    """
    Admin login endpoint - only allows users with admin/staff privileges
    """

    permission_classes = [AllowAny]
    serializer_class = CustomTokenObtainPairSerializer

    @swagger_auto_schema(
        operation_description="Admin login with email and password",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["requestType", "data"],
            properties={
                "requestType": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Type of request (inbound/outbound)",
                ),
                "data": openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    required=["email", "password"],
                    properties={
                        "email": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Admin email address"
                        ),
                        "password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Admin password"
                        ),
                    },
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Login successful",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "access": openapi.Schema(
                            type=openapi.TYPE_STRING, description="JWT access token"
                        ),
                        "refresh": openapi.Schema(
                            type=openapi.TYPE_STRING, description="JWT refresh token"
                        ),
                        "user": openapi.Schema(
                            type=openapi.TYPE_OBJECT, description="Admin user details"
                        ),
                    },
                ),
            ),
            400: "Bad Request",
            401: "Invalid credentials",
            403: "Not authorized - Admin access required",
        },
    )
    def post(self, request, *args, **kwargs):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        email = data.get("email")
        password = data.get("password")

        if not email or not password:
            return Response(
                api_response(
                    message="Email and password are required", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Authenticate user
        user = authenticate(request=request, email=email, password=password)

        if not user:
            return Response(
                api_response(
                    message="Invalid email or password", status=False),
                status=http_status.HTTP_401_UNAUTHORIZED,
            )

        # Check if user is admin or staff
        if not (user.is_staff or user.is_superuser):
            return Response(
                api_response(
                    message="Access denied. Admin privileges required.", status=False
                ),
                status=http_status.HTTP_403_FORBIDDEN,
            )

        # Check if account is active
        if not user.is_active:
            return Response(
                api_response(message="Account is inactive", status=False),
                status=http_status.HTTP_403_FORBIDDEN,
            )

        # Generate tokens
        request.data.update(data)
        response = super().post(request, *args, **kwargs)

        if response.status_code == 200:
            response_data = response.data
            response_data["user"] = {
                "id": str(user.id),
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_staff": user.is_staff,
                "is_superuser": user.is_superuser,
            }

            return Response(
                api_response(
                    message="Login successful", status=True, data=response_data
                )
            )

        return response


class AdminForgotPasswordView(APIView):
    """
    Admin forgot password - sends reset email to admin users only
    """

    permission_classes = [AllowAny]

    @swagger_auto_schema(
        operation_description="Request password reset for admin account",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["requestType", "data"],
            properties={
                "requestType": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Type of request (inbound/outbound)",
                ),
                "data": openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    required=["email"],
                    properties={
                        "email": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Admin email address"
                        ),
                    },
                ),
            },
        ),
        responses={
            200: "Password reset email sent",
            400: "Bad Request",
            403: "Not an admin account",
            404: "Email not found",
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        email = data.get("email")
        if not email:
            return Response(
                api_response(message="Email is required", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Check if user exists and is admin
        try:
            user = User.objects.get(email=email)

            if not (user.is_staff or user.is_superuser):
                return Response(
                    api_response(
                        message="This email is not associated with an admin account",  # noqa
                        status=False,
                    ),
                    status=http_status.HTTP_403_FORBIDDEN,
                )

            # Use the existing password reset serializer
            serializer = PasswordResetSerializer(data=data)
            serializer.is_valid(raise_exception=True)
            serializer.save()

            return Response(
                api_response(
                    message="Password reset email sent successfully", status=True
                )
            )

        except User.DoesNotExist:
            # Return generic message for security
            return Response(
                api_response(
                    message="If this email exists in our system, you will receive a password reset link",  # noqa
                    status=True,
                )
            )


class AdminResetPasswordView(APIView):
    """
    Admin reset password with token
    """

    permission_classes = [AllowAny]

    @swagger_auto_schema(
        operation_description="Reset admin password using token",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["requestType", "data"],
            properties={
                "requestType": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Type of request (inbound/outbound)",
                ),
                "data": openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    required=["token", "password", "confirm_password"],
                    properties={
                        "token": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Password reset token from email",
                        ),
                        "password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="New password"
                        ),
                        "confirm_password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Confirm new password"
                        ),
                    },
                ),
            },
        ),
        responses={
            200: "Password reset successful",
            400: "Bad Request",
            404: "Invalid or expired token",
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        token = data.get("token")
        password = data.get("password")
        confirm_password = data.get("confirm_password")

        if not all([token, password, confirm_password]):
            return Response(
                api_response(
                    message="Token, password and confirm_password are required",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if password != confirm_password:
            return Response(
                api_response(message="Passwords do not match", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Validate token and get user
        import jwt
        from django.conf import settings
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError

        try:
            # Decode JWT token
            payload = jwt.decode(
                token, settings.SECRET_KEY, algorithms=["HS256"])
            user = User.objects.get(id=payload["user_id"])

            # Verify user is admin
            if not (user.is_staff or user.is_superuser):
                return Response(
                    api_response(
                        message="This token is not valid for admin accounts",
                        status=False,
                    ),
                    status=http_status.HTTP_403_FORBIDDEN,
                )

            # Validate password
            validate_password(password)

            # Set new password
            user.set_password(password)
            user.save()

            return Response(
                api_response(
                    message="Password reset successful. You can now login with your new password",  # noqa
                    status=True,
                )
            )

        except (jwt.InvalidTokenError, User.DoesNotExist, ValidationError) as e:  # noqa
            print(f"Password reset error: {e}")
            return Response(
                api_response(
                    message="Invalid or expired reset token", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )


# ============================================================================
# ADMIN MANAGEMENT ENDPOINTS
# ============================================================================


class EcommerceManagementView(APIView):
    """
    Unified ecommerce management endpoint
    Query params: type=product|order|customer|category
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get ecommerce data (products, orders, customers, or categories)",
        manual_parameters=[
            openapi.Parameter(
                "type",
                openapi.IN_QUERY,
                description="Type of data (product, order, customer, category)",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search term",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by status (for orders)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "is_rental",
                openapi.IN_QUERY,
                description="Filter products by rental flag (true or false, for type=product)",
                type=openapi.TYPE_BOOLEAN,
            ),
        ],
        responses={200: openapi.Response("Ecommerce data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        data_type = request.query_params.get("type")
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        search = request.query_params.get("search", "")
        status_filter = request.query_params.get("status", "")
        is_rental_param = request.query_params.get("is_rental")

        if not data_type:
            return Response(
                api_response(
                    message="Query parameter 'type' is required (product, order, customer, category)",  # noqa
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if data_type == "product":
            return self._get_products(limit, offset, search, is_rental_param, request=request)
        elif data_type == "order":
            return self._get_orders(limit, offset, search, status_filter)
        elif data_type == "customer":
            return self._get_customers(limit, offset, search)
        elif data_type == "category":
            return self._get_categories(limit, offset, search)
        else:
            return Response(
                api_response(
                    message="Invalid type. Use: product, order, customer, or category",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

    def _get_products(self, limit, offset, search, is_rental_param=None, request=None):
        """Get products with optional search and is_rental filter"""
        from products.models import Product
        from products.serializers import ProductSerializer

        queryset = Product.objects.all()

        if is_rental_param is not None and str(is_rental_param).strip() != "":
            normalized = str(is_rental_param).strip().lower()
            if normalized in ("true", "1", "yes"):
                queryset = queryset.filter(is_rental=True)
            elif normalized in ("false", "0", "no"):
                queryset = queryset.filter(is_rental=False)

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
                | Q(sku__icontains=search)
            )

        total_count = queryset.count()
        products = queryset.select_related("merchant", "category")[
            offset: offset + limit
        ]  # noqa

        serializer = ProductSerializer(
            products,
            many=True,
            context={"request": request} if request is not None else {},
        )

        return Response(
            api_response(
                message="Products retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "products": serializer.data,
                },
            )
        )

    def _get_orders(self, limit, offset, search, status_filter):
        """Get orders with optional filters"""
        from products.models import Order
        from products.serializers import OrderSerializer

        queryset = Order.objects.all()

        if status_filter:
            queryset = queryset.filter(status=status_filter)

        if search:
            queryset = queryset.filter(
                Q(id__icontains=search)
                | Q(customer__email__icontains=search)
                | Q(customer__first_name__icontains=search)
                | Q(customer__last_name__icontains=search)
            )

        total_count = queryset.count()
        orders = queryset.select_related("customer").prefetch_related("items__product")[
            offset: offset + limit
        ]

        serializer = OrderSerializer(orders, many=True)

        return Response(
            api_response(
                message="Orders retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "orders": serializer.data,
                },
            )
        )

    def _get_customers(self, limit, offset, search):
        """Get customers (users who have placed orders)"""

        queryset = User.objects.filter(orders__isnull=False).distinct()

        if search:
            queryset = queryset.filter(
                Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(phone_number__icontains=search)
            )

        total_count = queryset.count()
        customers = queryset.annotate(
            total_orders=Count("orders"), total_spent=Sum("orders__total_amount")
        )[offset: offset + limit]

        customers_data = []
        for customer in customers:
            customers_data.append(
                {
                    "id": str(customer.id),
                    "email": customer.email,
                    "name": f"{customer.first_name} {customer.last_name}",
                    "phone_number": customer.phone_number,
                    "total_orders": customer.total_orders,
                    "total_spent": float(customer.total_spent or 0),
                    "date_joined": customer.date_joined.isoformat(),
                    "is_active": customer.is_active,
                }
            )

        return Response(
            api_response(
                message="Customers retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "customers": customers_data,
                },
            )
        )

    def _get_categories(self, limit, offset, search):
        """Get product categories with product counts and prices"""
        from products.models import Category

        queryset = Category.objects.annotate(
            product_count=Count("products"), total_price=Sum("products__price")
        )

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(description__icontains=search)
            )

        total_count = queryset.count()
        categories = queryset[offset: offset + limit]

        categories_data = []
        for category in categories:
            categories_data.append(
                {
                    "id": str(category.id),
                    "name": category.name,
                    "description": category.description,
                    "product_count": category.product_count,
                    "total_price": float(category.total_price or 0),
                    "is_active": getattr(category, "is_active", True),
                }
            )

        return Response(
            api_response(
                message="Categories retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "categories": categories_data,
                },
            )
        )


class AccountManagementView(APIView):
    """
    Unified account management endpoint
    Query params: type=mechanic|driver|merchant|bank|wallet|transaction|primary_user|vehicle_rental
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get account data (mechanic, driver, merchant, bank, wallet, transaction, primary_user, vehicle_rental)",
        manual_parameters=[
            openapi.Parameter(
                "type",
                openapi.IN_QUERY,
                description="Type of data (mechanic, driver, merchant, bank, wallet, transaction, primary_user, vehicle_rental)",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search term",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "approved",
                openapi.IN_QUERY,
                description="Filter by approval status (true/false)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "user_id",
                openapi.IN_QUERY,
                description="User ID to get detailed account & all performed actions data",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={200: openapi.Response("Account data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user_id = request.query_params.get("user_id") or request.query_params.get("id")
        if user_id:
            return AccountDetailManagementView().get(request, user_id=user_id)

        data_type = request.query_params.get("type")
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        search = request.query_params.get("search", "")
        approved = request.query_params.get("approved", "")

        if not data_type:
            return Response(
                api_response(
                    message="Query parameter 'type' is required (mechanic, driver, merchant, bank, wallet, transaction, primary_user, vehicle_rental) or provide 'user_id' for account details",  # noqa
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if data_type == "mechanic":
            return self._get_mechanic_profiles(limit, offset, search, approved)
        elif data_type == "driver":
            return self._get_driver_profiles(limit, offset, search, approved)
        elif data_type == "merchant":
            return self._get_merchant_profiles(limit, offset, search, approved)
        elif data_type == "bank":
            return self._get_bank_accounts(limit, offset, search)
        elif data_type == "wallet":
            return self._get_wallets(limit, offset, search)
        elif data_type == "transaction":
            return self._get_transactions(limit, offset, search)
        elif data_type == "primary_user":
            return self._get_primary_users(limit, offset, search, approved)
        elif data_type == "vehicle_rental":
            return self._get_vehicle_rental_profiles(limit, offset, search, approved)
        else:
            return Response(
                api_response(
                    message="Invalid type. Use: mechanic, driver, merchant, bank, wallet, transaction, primary_user, or vehicle_rental",  # noqa
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

    def _get_mechanic_profiles(self, limit, offset, search, approved):
        """Get mechanic profiles"""
        queryset = MechanicProfile.objects.all()

        if approved:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(business_name__icontains=search)
            )

        total_count = queryset.count()
        profiles = queryset.select_related("user")[offset: offset + limit]

        serializer = MechanicProfileSerializer(profiles, many=True)

        return Response(
            api_response(
                message="Mechanic profiles retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "mechanics": serializer.data,
                },
            )
        )

    def _get_driver_profiles(self, limit, offset, search, approved):
        """Get driver profiles"""
        queryset = DriverProfile.objects.all()

        if approved:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(license_number__icontains=search)
            )

        total_count = queryset.count()
        profiles = queryset.select_related("user")[offset: offset + limit]

        serializer = DriverProfileSerializer(profiles, many=True)

        return Response(
            api_response(
                message="Driver profiles retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "drivers": serializer.data,
                },
            )
        )

    def _get_merchant_profiles(self, limit, offset, search, approved):
        """Get merchant profiles"""
        from users.serializers import MerchantProfileSerializer

        queryset = MerchantProfile.objects.all()

        if approved:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(user__is_active=is_approved)

        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(business_name__icontains=search)
            )

        total_count = queryset.count()
        profiles = queryset.select_related("user")[offset: offset + limit]

        serializer = MerchantProfileSerializer(profiles, many=True)

        return Response(
            api_response(
                message="Merchant profiles retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "merchants": serializer.data,
                },
            )
        )

    def _get_bank_accounts(self, limit, offset, search):
        """Get bank accounts"""
        from users.models import BankAccount

        queryset = BankAccount.objects.all()

        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(account_name__icontains=search)
                | Q(account_number__icontains=search)
                | Q(bank_name__icontains=search)
            )

        total_count = queryset.count()
        accounts = queryset.select_related("user")[offset: offset + limit]

        accounts_data = []
        for account in accounts:
            accounts_data.append(
                {
                    "id": str(account.id),
                    "user": {
                        "id": str(account.user.id),
                        "email": account.user.email,
                        "name": f"{account.user.first_name} {account.user.last_name}",  # noqa
                    },
                    "account_name": account.account_name,
                    "account_number": account.account_number,
                    "bank_name": account.bank_name,
                    "bank_code": account.bank_code,
                    "is_verified": account.is_verified,
                    "created_at": account.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Bank accounts retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "bank_accounts": accounts_data,
                },
            )
        )

    def _get_wallets(self, limit, offset, search):
        """Get wallets"""
        from users.models import Wallet

        queryset = Wallet.objects.all()

        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
            )

        total_count = queryset.count()
        wallets = queryset.select_related("user")[offset: offset + limit]

        wallets_data = []
        for wallet in wallets:
            wallets_data.append(
                {
                    "id": str(wallet.id),
                    "user": {
                        "id": str(wallet.user.id),
                        "email": wallet.user.email,
                        "name": f"{wallet.user.first_name} {wallet.user.last_name}",  # noqa
                    },
                    "balance": float(wallet.balance),
                    "currency": wallet.currency,
                    "is_active": wallet.is_active,
                    "created_at": wallet.created_at.isoformat(),
                    "updated_at": wallet.updated_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Wallets retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "wallets": wallets_data,
                },
            )
        )

    def _get_transactions(self, limit, offset, search):
        """Get transactions"""
        from users.models import Transaction

        queryset = Transaction.objects.all()

        if search:
            queryset = queryset.filter(
                Q(wallet__user__email__icontains=search)
                | Q(wallet__user__first_name__icontains=search)
                | Q(wallet__user__last_name__icontains=search)
                | Q(reference__icontains=search)
                | Q(transaction_type__icontains=search)
            )

        total_count = queryset.count()
        transactions = queryset.select_related(
            "wallet__user")[offset: offset + limit]

        transactions_data = []
        for transaction in transactions:
            wallet = transaction.wallet
            wallet_user = wallet.user if wallet else None
            wallet_payload = (
                {
                    "id": str(wallet.id),
                    "user": (
                        {
                            "id": str(wallet_user.id),
                            "email": wallet_user.email,
                            "name": f"{wallet_user.first_name} {wallet_user.last_name}".strip(),
                        }
                        if wallet_user
                        else None
                    ),
                    "balance": float(wallet.balance or 0),
                }
                if wallet
                else None
            )
            transactions_data.append(
                {
                    "id": str(transaction.id),
                    "wallet": wallet_payload,
                    "amount": float(transaction.amount or 0),
                    "transaction_type": transaction.transaction_type,
                    "reference": transaction.reference,
                    "description": transaction.description,
                    "status": transaction.status,
                    "fee": float(transaction.fee or 0),
                    "metadata": transaction.metadata,
                    "created_at": transaction.created_at.isoformat() if transaction.created_at else None,
                    "updated_at": transaction.updated_at.isoformat() if transaction.updated_at else None,
                }
            )

        return Response(
            api_response(
                message="Transactions retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "transactions": transactions_data,
                },
            )
        )

    def _get_primary_users(self, limit, offset, search, approved):
        """Get primary users"""
        queryset = User.objects.filter(roles__name="primary_user")

        if approved:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_active=is_approved)

        if search:
            queryset = queryset.filter(
                Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(phone_number__icontains=search)
            )

        total_count = queryset.count()
        users = queryset[offset: offset + limit]

        users_data = []
        for user in users:
            users_data.append(
                {
                    "id": str(user.id),
                    "email": user.email,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "phone_number": user.phone_number,
                    "is_active": user.is_active,
                    "is_verified": user.is_verified,
                    "date_joined": user.date_joined.isoformat(),
                    "last_login": (
                        user.last_login.isoformat() if user.last_login else None
                    ),
                }
            )

        return Response(
            api_response(
                message="Primary users retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "primary_users": users_data,
                },
            )
        )

    def _get_vehicle_rental_profiles(self, limit, offset, search, approved):
        """Get vehicle rental profiles"""
        queryset = VehicleRentalProfile.objects.all()

        if approved:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(company_name__icontains=search)
            )

        total_count = queryset.count()
        profiles = queryset.select_related("user")[offset: offset + limit]

        serializer = VehicleRentalProfileSerializer(profiles, many=True)

        return Response(
            api_response(
                message="Vehicle rental profiles retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "profiles": serializer.data,
                },
            )
        )


class AccountDetailManagementView(APIView):
    """
    Detailed Account & Performed Actions endpoint for profiles in AccountManagementView.
    Accessible via:
    - GET /api/v1/admin/management/accounts/<uuid:user_id>/
    - GET /api/v1/admin/management/accounts/?user_id=<uuid>
    """
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Account Detail & Performed Actions",
        operation_description=(
            "Retrieve detailed profile information, KPIs, and all actions performed by a user "
            "(mechanic requests attempted with all statuses, products purchased with full item details, "
            "courier deliveries, rides, rentals, transactions, and activity logs)."
        ),
        manual_parameters=[
            openapi.Parameter(
                "user_id",
                openapi.IN_PATH,
                description="UUID of the user/account to retrieve",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "section",
                openapi.IN_QUERY,
                description="Section of actions to return (all, mechanic_requests, products, couriers, rides, rentals, transactions, activity_logs)",
                type=openapi.TYPE_STRING,
                enum=["all", "mechanic_requests", "products", "couriers", "rides", "rentals", "transactions", "activity_logs"],
                default="all",
            ),
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter actions by status (e.g. completed, pending, cancelled, paid)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "from",
                openapi.IN_QUERY,
                description="Filter actions from date (YYYY-MM-DD or ISO timestamp)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "to",
                openapi.IN_QUERY,
                description="Filter actions to date (YYYY-MM-DD or ISO timestamp)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search query across action records",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
        ],
        responses={200: openapi.Response("Account detail and performed actions")},
    )
    def get(self, request, user_id=None):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if not user_id:
            user_id = request.query_params.get("user_id") or request.query_params.get("id")

        if not user_id:
            return Response(
                api_response(
                    message="Query parameter 'user_id' or path parameter 'user_id' is required",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            user = (
                User.objects.prefetch_related("roles", "vehicles", "bank_accounts")
                .get(id=user_id)
            )
        except (User.DoesNotExist, ValueError):
            return Response(
                api_response(message="User not found", status=False),
                status=http_status.HTTP_404_NOT_FOUND,
            )

        section = request.query_params.get("section", "all").lower()
        status_filter = request.query_params.get("status")
        search = request.query_params.get("search", "")
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        start_dt, end_dt = self._parse_date_range(request)

        if section in ["mechanic_requests", "repairs"]:
            return self._get_mechanic_requests_section(
                user, request, status_filter, search, start_dt, end_dt, limit, offset
            )
        elif section in ["products", "orders"]:
            return self._get_products_section(
                user, request, status_filter, search, start_dt, end_dt, limit, offset
            )
        elif section in ["couriers", "deliveries"]:
            return self._get_couriers_section(
                user, request, status_filter, search, start_dt, end_dt, limit, offset
            )
        elif section in ["rides"]:
            return self._get_rides_section(
                user, request, status_filter, search, start_dt, end_dt, limit, offset
            )
        elif section in ["rentals"]:
            return self._get_rentals_section(
                user, request, status_filter, search, start_dt, end_dt, limit, offset
            )
        elif section in ["transactions", "wallet"]:
            return self._get_transactions_section(
                user, request, search, start_dt, end_dt, limit, offset
            )
        elif section in ["activity_logs"]:
            return self._get_activity_logs_section(
                user, request, search, start_dt, end_dt, limit, offset
            )
        else:
            return self._get_all_section(
                user, request, start_dt, end_dt, limit, offset
            )

    def _parse_date_range(self, request):
        from django.utils.dateparse import parse_datetime, parse_date

        from_param = request.query_params.get("from")
        to_param = request.query_params.get("to")

        start_dt = None
        end_dt = None

        if from_param:
            start_dt = parse_datetime(from_param)
            if start_dt is None:
                start_date = parse_date(from_param)
                if start_date is not None:
                    start_dt = timezone.make_aware(
                        timezone.datetime.combine(
                            start_date, timezone.datetime.min.time()
                        )
                    )

        if to_param:
            end_dt = parse_datetime(to_param)
            if end_dt is None:
                end_date = parse_date(to_param)
                if end_date is not None:
                    end_dt = timezone.make_aware(
                        timezone.datetime.combine(
                            end_date, timezone.datetime.max.time()
                        )
                    )

        return start_dt, end_dt

    def _serialize_user(self, user, request):
        profile_picture_url = None
        if getattr(user, "profile_picture", None):
            try:
                profile_picture_url = request.build_absolute_uri(user.profile_picture.url)
            except Exception:
                profile_picture_url = str(user.profile_picture.url)

        roles_list = [r.name for r in user.roles.all()]

        return {
            "id": str(user.id),
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "full_name": f"{user.first_name} {user.last_name}".strip() or user.email,
            "phone_number": getattr(user, "phone_number", None),
            "gender": getattr(user, "gender", None),
            "profile_picture": profile_picture_url,
            "is_active": user.is_active,
            "is_verified": user.is_verified,
            "roles": roles_list,
            "active_role": user.active_role.name if user.active_role else None,
            "date_joined": user.date_joined.isoformat() if user.date_joined else None,
            "last_login": user.last_login.isoformat() if user.last_login else None,
        }

    def _serialize_registered_vehicles(self, user):
        vehicles = []
        try:
            for v in user.vehicles.all():
                vehicles.append({
                    "id": str(v.id),
                    "make": v.make,
                    "model": v.model,
                    "year": v.year,
                    "license_plate": v.license_plate,
                    "vin": v.vin,
                    "created_at": v.created_at.isoformat() if v.created_at else None,
                })
        except Exception:
            pass
        return vehicles

    def _serialize_role_profiles(self, user):
        data = {}

        mechanic = getattr(user, "mechanic_profile", None)
        if mechanic:
            specs = []
            if hasattr(mechanic, "specializations"):
                specs = [s.name for s in mechanic.specializations.all()]
            elif hasattr(mechanic, "specialization"):
                specs = [s.name for s in mechanic.specialization.all()]

            data["mechanic_profile"] = {
                "id": str(mechanic.id),
                "business_name": getattr(mechanic, "business_name", None),
                "workshop_address": getattr(mechanic, "workshop_address", getattr(mechanic, "location", None)),
                "location": getattr(mechanic, "location", None),
                "is_approved": getattr(mechanic, "is_approved", False),
                "is_available": getattr(mechanic, "is_available", True),
                "years_of_experience": getattr(mechanic, "years_of_experience", None),
                "average_rating": float(getattr(mechanic, "average_rating", 0) or 0),
                "total_reviews": getattr(mechanic, "total_reviews", 0),
                "specializations": specs,
            }

        driver = getattr(user, "driver_profile", None)
        if driver:
            data["driver_profile"] = {
                "id": str(driver.id),
                "license_number": driver.license_number,
                "vehicle_make": getattr(driver, "vehicle_make", None),
                "vehicle_model": getattr(driver, "vehicle_model", None),
                "vehicle_year": getattr(driver, "vehicle_year", None),
                "license_plate": getattr(driver, "license_plate", None),
                "is_approved": driver.is_approved,
                "is_available": driver.is_available,
                "average_rating": float(driver.average_rating or 0),
                "total_trips": getattr(driver, "total_trips", 0),
            }

        merchant = getattr(user, "merchant_profile", None)
        if merchant:
            data["merchant_profile"] = {
                "id": str(merchant.id),
                "business_name": merchant.business_name,
                "business_address": getattr(merchant, "business_address", None),
                "is_approved": getattr(merchant, "is_approved", True),
            }

        rental = getattr(user, "vehicle_rental_profile", None)
        if rental:
            data["vehicle_rental_profile"] = {
                "id": str(rental.id),
                "company_name": rental.company_name,
                "company_address": rental.company_address,
                "is_approved": rental.is_approved,
            }

        return data

    def _serialize_financials(self, user):
        wallet = getattr(user, "wallet", None)
        wallet_info = None
        if wallet:
            wallet_info = {
                "id": str(wallet.id),
                "balance": float(wallet.balance),
                "currency": wallet.currency,
                "is_active": wallet.is_active,
            }

        bank_accounts = []
        try:
            for b in user.bank_accounts.all():
                bank_accounts.append({
                    "id": str(b.id),
                    "bank_name": b.bank_name,
                    "account_number": b.account_number,
                    "account_name": b.account_name,
                    "bank_code": b.bank_code,
                    "is_verified": b.is_verified,
                })
        except Exception:
            pass

        return {
            "wallet": wallet_info,
            "bank_accounts": bank_accounts,
        }

    def _compute_mechanic_requests_summary(self, user, start_dt, end_dt):
        try:
            from mechanics.models import RepairRequest

            repairs = RepairRequest.objects.filter(customer=user)
            if start_dt:
                repairs = repairs.filter(requested_at__gte=start_dt)
            if end_dt:
                repairs = repairs.filter(requested_at__lte=end_dt)

            total_spend_val = (
                repairs.filter(status="completed")
                .aggregate(total=Sum("actual_cost"))
                .get("total")
                or 0
            )

            last_req = repairs.order_by("-requested_at").values_list("requested_at", flat=True).first()

            return {
                "total_attempted": repairs.count(),
                "completed": repairs.filter(status="completed").count(),
                "in_progress": repairs.filter(status="in_progress").count(),
                "accepted": repairs.filter(status="accepted").count(),
                "pending": repairs.filter(status="pending").count(),
                "in_transit": repairs.filter(status="in_transit").count(),
                "arrived": repairs.filter(status="arrived").count(),
                "verify_completed": repairs.filter(status="verify_completed").count(),
                "cancelled": repairs.filter(status="cancelled").count(),
                "rejected": repairs.filter(status="rejected").count(),
                "total_spent": float(total_spend_val),
                "last_requested_at": last_req.isoformat() if last_req else None,
            }
        except Exception:
            return None

    def _compute_product_orders_summary(self, user, start_dt, end_dt):
        try:
            orders = Order.objects.filter(customer=user)
            if start_dt:
                orders = orders.filter(created_at__gte=start_dt)
            if end_dt:
                orders = orders.filter(created_at__lte=end_dt)

            total_spend_val = (
                orders.filter(status__in=["paid", "shipped", "completed"])
                .aggregate(total=Sum("total_amount"))
                .get("total")
                or 0
            )

            items_count = (
                OrderItem.objects.filter(order__customer=user)
                .aggregate(total=Sum("quantity"))
                .get("total")
                or 0
            )

            last_ord = orders.order_by("-created_at").values_list("created_at", flat=True).first()

            return {
                "total_orders": orders.count(),
                "total_items_purchased": int(items_count),
                "completed": orders.filter(status="completed").count(),
                "paid": orders.filter(status="paid").count(),
                "shipped": orders.filter(status="shipped").count(),
                "pending": orders.filter(status="pending").count(),
                "cancelled": orders.filter(status="cancelled").count(),
                "total_spent": float(total_spend_val),
                "last_order_at": last_ord.isoformat() if last_ord else None,
            }
        except Exception:
            return None

    def _compute_courier_deliveries_summary(self, user, start_dt, end_dt):
        try:
            from couriers.models import DeliveryRequest

            deliveries = DeliveryRequest.objects.filter(customer=user)
            if start_dt:
                deliveries = deliveries.filter(requested_at__gte=start_dt)
            if end_dt:
                deliveries = deliveries.filter(requested_at__lte=end_dt)

            total_spend_val = (
                deliveries.filter(payment_status="paid")
                .aggregate(total=Sum("total_fare"))
                .get("total")
                or 0
            )

            last_del = deliveries.order_by("-requested_at").values_list("requested_at", flat=True).first()

            return {
                "total_attempted": deliveries.count(),
                "delivered": deliveries.filter(status="delivered").count(),
                "active": deliveries.filter(status__in=["pending", "assigned", "picked_up", "in_transit"]).count(),
                "cancelled": deliveries.filter(status="cancelled").count(),
                "failed": deliveries.filter(status="failed").count(),
                "total_spent": float(total_spend_val),
                "last_requested_at": last_del.isoformat() if last_del else None,
            }
        except Exception:
            return None

    def _compute_rides_summary(self, user, start_dt, end_dt):
        try:
            from rides.models import Ride

            rides = Ride.objects.filter(customer=user)
            if start_dt:
                rides = rides.filter(requested_at__gte=start_dt)
            if end_dt:
                rides = rides.filter(requested_at__lte=end_dt)

            total_spend_val = (
                rides.filter(status="completed")
                .aggregate(total=Sum("fare"))
                .get("total")
                or 0
            )

            last_ride = rides.order_by("-requested_at").values_list("requested_at", flat=True).first()

            return {
                "total_attempted": rides.count(),
                "completed": rides.filter(status="completed").count(),
                "active": rides.filter(status__in=["requested", "accepted", "in_progress"]).count(),
                "cancelled": rides.filter(status="cancelled").count(),
                "total_spent": float(total_spend_val),
                "last_requested_at": last_ride.isoformat() if last_ride else None,
            }
        except Exception:
            return None

    def _compute_rentals_summary(self, user, start_dt, end_dt):
        try:
            from rentals.models import RentalBooking

            rentals = RentalBooking.objects.filter(customer=user)
            if start_dt:
                rentals = rentals.filter(booked_at__gte=start_dt)
            if end_dt:
                rentals = rentals.filter(booked_at__lte=end_dt)

            total_spend_val = (
                rentals.filter(status__in=["confirmed", "active", "completed"])
                .aggregate(total=Sum("total_amount"))
                .get("total")
                or 0
            )

            last_rental = rentals.order_by("-booked_at").values_list("booked_at", flat=True).first()

            return {
                "total_bookings": rentals.count(),
                "completed": rentals.filter(status="completed").count(),
                "active": rentals.filter(status__in=["confirmed", "active"]).count(),
                "cancelled": rentals.filter(status="cancelled").count(),
                "total_spent": float(total_spend_val),
                "last_booked_at": last_rental.isoformat() if last_rental else None,
            }
        except Exception:
            return None

    def _compute_activity_logs_summary(self, user, start_dt, end_dt):
        try:
            from users.models import UserActivityLog

            logs = UserActivityLog.objects.filter(user=user)
            if start_dt:
                logs = logs.filter(timestamp__gte=start_dt)
            if end_dt:
                logs = logs.filter(timestamp__lte=end_dt)

            last_log = logs.order_by("-timestamp").values_list("timestamp", flat=True).first()

            return {
                "total_logs": logs.count(),
                "last_activity_at": last_log.isoformat() if last_log else None,
            }
        except Exception:
            return None

    def _serialize_repair_request(self, r, request=None):
        categories_data = []
        try:
            for sc in r.service_categories.all():
                categories_data.append({"id": sc.id, "name": getattr(sc, "name", str(sc))})
        except Exception:
            pass

        mechanic_data = None
        if r.mechanic:
            mech_profile = getattr(r.mechanic, "mechanic_profile", None)
            mechanic_data = {
                "id": str(r.mechanic.id),
                "name": f"{r.mechanic.first_name} {r.mechanic.last_name}".strip() or r.mechanic.email,
                "email": r.mechanic.email,
                "phone_number": getattr(r.mechanic, "phone_number", None),
                "business_name": getattr(mech_profile, "business_name", None),
                "workshop_address": getattr(mech_profile, "workshop_address", None),
            }

        review_data = None
        try:
            from users.models import MechanicReview
            if r.mechanic and hasattr(r.mechanic, "mechanic_profile"):
                rev = MechanicReview.objects.filter(
                    mechanic=r.mechanic.mechanic_profile, user=r.customer
                ).first()
                if rev:
                    review_data = {
                        "id": str(rev.id),
                        "rating": rev.rating,
                        "comment": rev.comment,
                        "created_at": rev.created_at.isoformat() if rev.created_at else None,
                    }
        except Exception:
            pass

        return {
            "id": str(r.id),
            "status": r.status,
            "status_display": r.get_status_display() if hasattr(r, "get_status_display") else r.status,
            "priority": getattr(r, "priority", "medium"),
            "service_type": r.service_type,
            "service_categories": categories_data,
            "vehicle": {
                "make": r.vehicle_make,
                "model": r.vehicle_model,
                "year": r.vehicle_year,
                "vin": getattr(r, "vehicle_vin", None),
                "registration": getattr(r, "vehicle_registration", ""),
            },
            "problem_description": getattr(r, "problem_description", ""),
            "notes": getattr(r, "notes", ""),
            "service_address": getattr(r, "service_address", ""),
            "service_latitude": float(r.service_latitude) if getattr(r, "service_latitude", None) else None,
            "service_longitude": float(r.service_longitude) if getattr(r, "service_longitude", None) else None,
            "schedule": {
                "is_scheduled": getattr(r, "schedule", False),
                "preferred_date": r.preferred_date.isoformat() if getattr(r, "preferred_date", None) else None,
                "preferred_time_slot": getattr(r, "preferred_time_slot", None),
            },
            "costs": {
                "estimated_cost": float(r.estimated_cost) if r.estimated_cost else None,
                "actual_cost": float(r.actual_cost) if r.actual_cost else None,
            },
            "timeline": {
                "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
                "in_transit_at": r.in_transit_at.isoformat() if getattr(r, "in_transit_at", None) else None,
                "arrived_at": r.arrived_at.isoformat() if getattr(r, "arrived_at", None) else None,
                "started_at": r.started_at.isoformat() if getattr(r, "started_at", None) else None,
                "in_progress_at": r.in_progress_at.isoformat() if getattr(r, "in_progress_at", None) else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                "verify_completed_at": r.verify_completed_at.isoformat() if getattr(r, "verify_completed_at", None) else None,
                "cancelled_at": r.cancelled_at.isoformat() if getattr(r, "cancelled_at", None) else None,
                "rejected_at": r.rejected_at.isoformat() if getattr(r, "rejected_at", None) else None,
            },
            "cancellation_reason": getattr(r, "cancellation_reason", ""),
            "mechanic": mechanic_data,
            "review": review_data,
        }

    def _serialize_order(self, order, request=None):
        items_data = []
        for item in order.items.all():
            prod = item.product
            image_url = None
            if prod and prod.images.exists():
                first_img = prod.images.first()
                if first_img and first_img.image:
                    try:
                        image_url = request.build_absolute_uri(first_img.image.url) if request else str(first_img.image.url)
                    except Exception:
                        image_url = str(first_img.image.url)

            merchant_data = None
            if prod and prod.merchant:
                merch_prof = getattr(prod.merchant, "merchant_profile", None)
                merchant_data = {
                    "id": str(prod.merchant.id),
                    "name": f"{prod.merchant.first_name} {prod.merchant.last_name}".strip() or prod.merchant.email,
                    "business_name": getattr(merch_prof, "business_name", None),
                    "email": prod.merchant.email,
                }

            items_data.append({
                "id": item.id,
                "quantity": item.quantity,
                "unit_price": float(item.price) if item.price else 0,
                "subtotal": float(item.price * item.quantity) if item.price else 0,
                "product": {
                    "id": str(prod.id) if prod else None,
                    "name": prod.name if prod else None,
                    "description": getattr(prod, "description", "") if prod else "",
                    "category": prod.category.name if prod and prod.category else None,
                    "price": float(prod.price) if prod and hasattr(prod, "price") and prod.price else None,
                    "condition": getattr(prod, "condition", None) if prod else None,
                    "body_type": getattr(prod, "body_type", None) if prod else None,
                    "mileage": getattr(prod, "mileage", None) if prod else None,
                    "vin": getattr(prod, "vin", None) if prod else None,
                    "year": getattr(prod, "year", None) if prod else None,
                    "make": prod.make.name if prod and hasattr(prod, "make") and prod.make else None,
                    "model": prod.model.name if prod and hasattr(prod, "model") and prod.model else None,
                    "image": image_url,
                    "merchant": merchant_data,
                } if prod else None,
            })

        return {
            "id": str(order.id),
            "status": order.status,
            "status_display": order.get_status_display() if hasattr(order, "get_status_display") else order.status,
            "payment_status": order.payment_status,
            "payment_method": order.payment_method,
            "payment_reference": order.payment_reference,
            "total_amount": float(order.total_amount) if order.total_amount else 0,
            "items_count": len(items_data),
            "items": items_data,
            "timeline": {
                "created_at": order.created_at.isoformat() if order.created_at else None,
                "paid_at": order.paid_at.isoformat() if order.paid_at else None,
                "shipped_at": order.shipped_at.isoformat() if order.shipped_at else None,
                "completed_at": order.completed_at.isoformat() if order.completed_at else None,
                "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
                "updated_at": order.updated_at.isoformat() if order.updated_at else None,
            },
        }

    def _serialize_delivery(self, d, request=None):
        driver_data = None
        if d.driver:
            driver_data = {
                "id": str(d.driver.id),
                "name": f"{d.driver.first_name} {d.driver.last_name}".strip() or d.driver.email,
                "email": d.driver.email,
                "phone_number": getattr(d.driver, "phone_number", None),
            }

        return {
            "id": str(d.id),
            "status": d.status,
            "payment_status": getattr(d, "payment_status", None),
            "payment_method": getattr(d, "payment_method", None),
            "total_fare": float(d.total_fare) if d.total_fare else 0,
            "pickup_address": d.pickup_address,
            "delivery_address": d.delivery_address,
            "pickup_contact_name": getattr(d, "pickup_contact_name", ""),
            "timeline": {
                "requested_at": d.requested_at.isoformat() if d.requested_at else None,
                "assigned_at": d.assigned_at.isoformat() if getattr(d, "assigned_at", None) else None,
                "delivered_at": d.delivered_at.isoformat() if getattr(d, "delivered_at", None) else None,
            },
            "driver": driver_data,
        }

    def _serialize_ride(self, r, request=None):
        driver_data = None
        if r.driver:
            driver_data = {
                "id": str(r.driver.id),
                "name": f"{r.driver.first_name} {r.driver.last_name}".strip() or r.driver.email,
                "email": r.driver.email,
                "phone_number": getattr(r.driver, "phone_number", None),
            }

        return {
            "id": str(r.id),
            "status": r.status,
            "fare": float(r.fare) if r.fare else 0,
            "pickup_address": r.pickup_address,
            "dropoff_address": r.dropoff_address,
            "timeline": {
                "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                "accepted_at": r.accepted_at.isoformat() if getattr(r, "accepted_at", None) else None,
                "started_at": r.started_at.isoformat() if getattr(r, "started_at", None) else None,
                "completed_at": r.completed_at.isoformat() if getattr(r, "completed_at", None) else None,
            },
            "driver": driver_data,
        }

    def _serialize_rental(self, rb, request=None):
        product_info = None
        if rb.product:
            product_info = {
                "id": str(rb.product.id),
                "name": rb.product.name,
            }

        return {
            "id": str(rb.id),
            "status": rb.status,
            "booking_reference": rb.booking_reference,
            "start_date": rb.start_date.isoformat() if rb.start_date else None,
            "end_date": rb.end_date.isoformat() if rb.end_date else None,
            "daily_rate": float(rb.daily_rate) if rb.daily_rate else None,
            "total_amount": float(rb.total_amount) if rb.total_amount else None,
            "booked_at": rb.booked_at.isoformat() if rb.booked_at else None,
            "product": product_info,
        }

    def _serialize_transaction(self, t):
        return {
            "id": str(t.id),
            "amount": float(t.amount),
            "transaction_type": t.transaction_type,
            "reference": t.reference,
            "description": t.description,
            "status": t.status,
            "fee": float(t.fee) if getattr(t, "fee", None) else 0.0,
            "metadata": getattr(t, "metadata", None),
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        }

    def _serialize_activity_log(self, log):
        return {
            "id": str(log.id),
            "action": log.action,
            "category": log.category,
            "severity": log.severity,
            "success": getattr(log, "success", True),
            "description": log.description,
            "object_type": log.object_type,
            "object_id": log.object_id,
            "request_method": log.request_method,
            "request_path": log.request_path,
            "response_status": log.response_status,
            "timestamp": log.timestamp.isoformat() if log.timestamp else None,
        }

    def _get_all_section(self, user, request, start_dt, end_dt, limit, offset):
        from mechanics.models import RepairRequest
        from couriers.models import DeliveryRequest
        from rides.models import Ride
        from rentals.models import RentalBooking
        from users.models import UserActivityLog

        mechanic_summary = self._compute_mechanic_requests_summary(user, start_dt, end_dt)
        product_summary = self._compute_product_orders_summary(user, start_dt, end_dt)
        courier_summary = self._compute_courier_deliveries_summary(user, start_dt, end_dt)
        rides_summary = self._compute_rides_summary(user, start_dt, end_dt)
        rentals_summary = self._compute_rentals_summary(user, start_dt, end_dt)
        activity_summary = self._compute_activity_logs_summary(user, start_dt, end_dt)

        total_platform_spend = 0.0
        if mechanic_summary:
            total_platform_spend += mechanic_summary.get("total_spent", 0.0)
        if product_summary:
            total_platform_spend += product_summary.get("total_spent", 0.0)
        if courier_summary:
            total_platform_spend += courier_summary.get("total_spent", 0.0)
        if rides_summary:
            total_platform_spend += rides_summary.get("total_spent", 0.0)
        if rentals_summary:
            total_platform_spend += rentals_summary.get("total_spent", 0.0)

        # Recent mechanic requests
        recent_repairs = []
        try:
            repairs_qs = RepairRequest.objects.filter(customer=user).select_related(
                "mechanic", "customer", "mechanic__mechanic_profile"
            ).prefetch_related("service_categories").order_by("-requested_at")[:10]
            recent_repairs = [self._serialize_repair_request(r, request) for r in repairs_qs]
        except Exception:
            pass

        # Recent product orders
        recent_orders = []
        try:
            orders_qs = Order.objects.filter(customer=user).prefetch_related(
                "items__product__category",
                "items__product__make",
                "items__product__model",
                "items__product__merchant__merchant_profile",
                "items__product__images",
            ).order_by("-created_at")[:10]
            recent_orders = [self._serialize_order(o, request) for o in orders_qs]
        except Exception:
            pass

        # Recent courier deliveries
        recent_deliveries = []
        try:
            deliveries_qs = DeliveryRequest.objects.filter(customer=user).select_related("driver").order_by("-requested_at")[:5]
            recent_deliveries = [self._serialize_delivery(d, request) for d in deliveries_qs]
        except Exception:
            pass

        # Recent rides
        recent_rides = []
        try:
            rides_qs = Ride.objects.filter(customer=user).select_related("driver").order_by("-requested_at")[:5]
            recent_rides = [self._serialize_ride(r, request) for r in rides_qs]
        except Exception:
            pass

        # Recent rentals
        recent_rentals = []
        try:
            rentals_qs = RentalBooking.objects.filter(customer=user).select_related("product").order_by("-booked_at")[:5]
            recent_rentals = [self._serialize_rental(rb, request) for rb in rentals_qs]
        except Exception:
            pass

        # Recent transactions
        recent_transactions = []
        try:
            transactions_qs = Transaction.objects.filter(wallet__user=user).order_by("-created_at")[:10]
            recent_transactions = [self._serialize_transaction(t) for t in transactions_qs]
        except Exception:
            pass

        # Recent activity logs
        recent_logs = []
        try:
            logs_qs = UserActivityLog.objects.filter(user=user).order_by("-timestamp")[:10]
            recent_logs = [self._serialize_activity_log(log) for log in logs_qs]
        except Exception:
            pass

        financials = self._serialize_financials(user)
        financials["total_platform_spend"] = total_platform_spend

        return Response(
            api_response(
                message="Account details and performed actions retrieved successfully",
                status=True,
                data={
                    "user": self._serialize_user(user, request),
                    "registered_vehicles": self._serialize_registered_vehicles(user),
                    "role_profiles": self._serialize_role_profiles(user),
                    "financials": financials,
                    "action_summaries": {
                        "mechanic_requests": mechanic_summary,
                        "product_orders": product_summary,
                        "courier_deliveries": courier_summary,
                        "rides": rides_summary,
                        "rentals": rentals_summary,
                        "activity_logs": activity_summary,
                    },
                    "recent_actions": {
                        "mechanic_requests": recent_repairs,
                        "product_orders": recent_orders,
                        "courier_deliveries": recent_deliveries,
                        "rides": recent_rides,
                        "rentals": recent_rentals,
                        "transactions": recent_transactions,
                        "activity_logs": recent_logs,
                    },
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_mechanic_requests_section(
        self, user, request, status_filter, search, start_dt, end_dt, limit, offset
    ):
        from mechanics.models import RepairRequest

        queryset = RepairRequest.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if search:
            queryset = queryset.filter(
                Q(vehicle_make__icontains=search)
                | Q(vehicle_model__icontains=search)
                | Q(service_type__icontains=search)
                | Q(problem_description__icontains=search)
                | Q(service_address__icontains=search)
            )

        total_count = queryset.count()
        repairs = (
            queryset.select_related("mechanic", "customer", "mechanic__mechanic_profile")
            .prefetch_related("service_categories")
            .order_by("-requested_at")[offset: offset + limit]
        )

        items = [self._serialize_repair_request(r, request) for r in repairs]
        summary = self._compute_mechanic_requests_summary(user, start_dt, end_dt)

        return Response(
            api_response(
                message="Mechanic requests retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "repairs": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_products_section(
        self, user, request, status_filter, search, start_dt, end_dt, limit, offset
    ):
        queryset = Order.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if search:
            queryset = queryset.filter(
                Q(payment_reference__icontains=search)
                | Q(items__product__name__icontains=search)
            )

        total_count = queryset.distinct().count()
        orders = (
            queryset.distinct()
            .prefetch_related(
                "items__product__category",
                "items__product__make",
                "items__product__model",
                "items__product__merchant__merchant_profile",
                "items__product__images",
            )
            .order_by("-created_at")[offset: offset + limit]
        )

        items = [self._serialize_order(o, request) for o in orders]
        summary = self._compute_product_orders_summary(user, start_dt, end_dt)

        return Response(
            api_response(
                message="Product orders retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "orders": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_couriers_section(
        self, user, request, status_filter, search, start_dt, end_dt, limit, offset
    ):
        from couriers.models import DeliveryRequest

        queryset = DeliveryRequest.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if search:
            queryset = queryset.filter(
                Q(pickup_address__icontains=search)
                | Q(delivery_address__icontains=search)
                | Q(pickup_contact_name__icontains=search)
            )

        total_count = queryset.count()
        deliveries = queryset.select_related("driver").order_by("-requested_at")[offset: offset + limit]
        items = [self._serialize_delivery(d, request) for d in deliveries]
        summary = self._compute_courier_deliveries_summary(user, start_dt, end_dt)

        return Response(
            api_response(
                message="Courier deliveries retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "deliveries": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_rides_section(
        self, user, request, status_filter, search, start_dt, end_dt, limit, offset
    ):
        from rides.models import Ride

        queryset = Ride.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if search:
            queryset = queryset.filter(
                Q(pickup_address__icontains=search)
                | Q(dropoff_address__icontains=search)
            )

        total_count = queryset.count()
        rides = queryset.select_related("driver").order_by("-requested_at")[offset: offset + limit]
        items = [self._serialize_ride(r, request) for r in rides]
        summary = self._compute_rides_summary(user, start_dt, end_dt)

        return Response(
            api_response(
                message="Rides retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "rides": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_rentals_section(
        self, user, request, status_filter, search, start_dt, end_dt, limit, offset
    ):
        from rentals.models import RentalBooking

        queryset = RentalBooking.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(booked_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(booked_at__lte=end_dt)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if search:
            queryset = queryset.filter(
                Q(booking_reference__icontains=search)
                | Q(product__name__icontains=search)
            )

        total_count = queryset.count()
        rentals = queryset.select_related("product").order_by("-booked_at")[offset: offset + limit]
        items = [self._serialize_rental(rb, request) for rb in rentals]
        summary = self._compute_rentals_summary(user, start_dt, end_dt)

        return Response(
            api_response(
                message="Rentals retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "rentals": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_transactions_section(
        self, user, request, search, start_dt, end_dt, limit, offset
    ):
        queryset = Transaction.objects.filter(wallet__user=user)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)
        if search:
            queryset = queryset.filter(
                Q(reference__icontains=search)
                | Q(description__icontains=search)
                | Q(transaction_type__icontains=search)
            )

        total_count = queryset.count()
        transactions = queryset.order_by("-created_at")[offset: offset + limit]
        items = [self._serialize_transaction(t) for t in transactions]

        wallet = getattr(user, "wallet", None)
        wallet_info = None
        if wallet:
            wallet_info = {
                "id": str(wallet.id),
                "balance": float(wallet.balance),
                "currency": wallet.currency,
                "is_active": wallet.is_active,
            }

        return Response(
            api_response(
                message="Transactions retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "wallet": wallet_info,
                    "transactions": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )

    def _get_activity_logs_section(
        self, user, request, search, start_dt, end_dt, limit, offset
    ):
        from users.models import UserActivityLog

        queryset = UserActivityLog.objects.filter(user=user)
        if start_dt:
            queryset = queryset.filter(timestamp__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(timestamp__lte=end_dt)
        if search:
            queryset = queryset.filter(
                Q(action__icontains=search)
                | Q(description__icontains=search)
                | Q(category__icontains=search)
            )

        total_count = queryset.count()
        logs = queryset.order_by("-timestamp")[offset: offset + limit]
        items = [self._serialize_activity_log(log) for log in logs]

        return Response(
            api_response(
                message="Activity logs retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "activity_logs": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class MechanicManagementView(APIView):
    """
    Unified mechanic management endpoint
    Query params: type=repair|customer|expertise
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get mechanic data (repairs, customers, expertise)",
        manual_parameters=[
            openapi.Parameter(
                "type",
                openapi.IN_QUERY,
                description="Type of data (repair, customer, expertise)",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search term",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by status (for repairs)",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={200: openapi.Response("Mechanic management data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        data_type = request.query_params.get("type")
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        search = request.query_params.get("search", "")
        status_filter = request.query_params.get("status", "")

        if not data_type:
            return Response(
                api_response(
                    message="Query parameter 'type' is required (repair, customer, expertise)",  # noqa
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if data_type == "repair":
            return self._get_repair_requests(
                limit, offset, search, status_filter
            )  # noqa
        elif data_type == "customer":
            return self._get_mechanic_customers(limit, offset, search)
        elif data_type == "expertise":
            return self._get_vehicle_expertise(limit, offset, search)
        else:
            return Response(
                api_response(
                    message="Invalid type. Use: repair, customer, or expertise",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

    def _get_repair_requests(self, limit, offset, search, status_filter):
        """Get repair requests"""
        from mechanics.models import RepairRequest
        from mechanics.serializers import RepairRequestSerializer

        queryset = RepairRequest.objects.all()

        if status_filter:
            queryset = queryset.filter(status=status_filter)

        if search:
            queryset = queryset.filter(
                Q(customer__email__icontains=search)
                | Q(customer__first_name__icontains=search)
                | Q(customer__last_name__icontains=search)
                | Q(mechanic__email__icontains=search)
                | Q(problem_description__icontains=search)
            )

        total_count = queryset.count()
        repairs = queryset.select_related("customer", "mechanic")[
            offset: offset + limit
        ]

        serializer = RepairRequestSerializer(
            repairs, many=True, context={"request": self.request}
        )

        return Response(
            api_response(
                message="Repair requests retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "repairs": serializer.data,
                },
            )
        )

    def _get_mechanic_customers(self, limit, offset, search):
        """Get customers who have used mechanic services"""
        from mechanics.models import RepairRequest

        queryset = User.objects.filter(
            repair_requests__isnull=False).distinct()

        if search:
            queryset = queryset.filter(
                Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(phone_number__icontains=search)
            )

        total_count = queryset.count()
        customers = queryset.annotate(total_repairs=Count("repair_requests"))[
            offset: offset + limit
        ]

        customers_data = []
        for customer in customers:
            # Calculate total spent by summing repair costs
            total_spent = (
                RepairRequest.objects.filter(customer=customer).aggregate(
                    total=Sum("actual_cost")
                )["total"]
                or 0
            )

            customers_data.append(
                {
                    "id": str(customer.id),
                    "email": customer.email,
                    "name": f"{customer.first_name} {customer.last_name}",
                    "phone_number": customer.phone_number,
                    "total_repairs": customer.total_repairs,
                    "total_spent": float(total_spent),
                    "date_joined": customer.date_joined.isoformat(),
                    "is_active": customer.is_active,
                }
            )

        return Response(
            api_response(
                message="Mechanic customers retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "customers": customers_data,
                },
            )
        )

    def _get_vehicle_expertise(self, limit, offset, search):
        """Get mechanic vehicle expertise"""
        from mechanics.models import MechanicVehicleExpertise

        queryset = MechanicVehicleExpertise.objects.all()

        if search:
            queryset = queryset.filter(
                Q(mechanic__user__email__icontains=search)
                | Q(mechanic__user__first_name__icontains=search)
                | Q(mechanic__user__last_name__icontains=search)
                | Q(vehicle_make__name__icontains=search)
            )

        total_count = queryset.count()
        expertise = queryset.select_related("mechanic__user", "vehicle_make")[
            offset: offset + limit
        ]

        expertise_data = []
        for exp in expertise:
            expertise_data.append(
                {
                    "id": str(exp.id),
                    "mechanic": {
                        "id": str(exp.mechanic.id),
                        "user_id": str(exp.mechanic.user.id),
                        "email": exp.mechanic.user.email,
                        "name": f"{exp.mechanic.user.first_name} {exp.mechanic.user.last_name}",
                        "location": exp.mechanic.location,
                    },
                    "vehicle_make": {
                        "id": str(exp.vehicle_make.id),
                        "name": exp.vehicle_make.name,
                    },
                    "years_of_experience": exp.years_of_experience,
                    "certification_level": exp.certification_level,
                    "created_at": exp.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Vehicle expertise retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "expertise": expertise_data,
                },
            )
        )


class AdminCategoryCreateView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="List categories",
        operation_description="List all categories with optional search and pagination (admin only)",
        manual_parameters=[
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search by category name or description",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
        ],
        responses={200: CategorySerializer(many=True)},
    )
    def get(self, request):
        from products.models import Category

        search = request.query_params.get("search", "")
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))

        queryset = Category.objects.all().order_by("name")
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(description__icontains=search)
            )

        total_count = queryset.count()
        categories = queryset[offset: offset + limit]
        serializer = CategorySerializer(categories, many=True)

        return Response(
            api_response(
                message="Categories retrieved successfully.",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "categories": serializer.data,
                },
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Create category",
        operation_description="Create a new category (admin only)",
        request_body=CategorySerializer,
        responses={201: CategorySerializer(), 400: "Bad Request",
                   403: "Forbidden"},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)
        serializer = CategorySerializer(data=data)
        if serializer.is_valid():
            category = serializer.save()
            return Response(
                api_response(
                    message="Category created successfully.",
                    status=True,
                    data=CategorySerializer(category).data,
                ),
                status=201,
            )
        return Response(
            api_response(
                message=(
                    ", ".join(
                        [
                            f"{field}: {', '.join(errors)}"
                            for field, errors in serializer.errors.items()
                        ]  # noqa
                    )
                    if serializer.errors
                    else "Invalid data"
                ),
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )


class AdminCategoryDetailView(APIView):
    """
    Retrieve, update or delete a category (admin only).
    """
    permission_classes = [IsAdminUser]

    def _get_category(self, pk):
        from products.models import Category
        try:
            return Category.objects.get(pk=pk), None
        except Category.DoesNotExist:
            return None, Response(
                api_response(message="Category not found.", status=False),
                status=404,
            )

    @swagger_auto_schema(
        operation_summary="Get Category Details",
        operation_description="Retrieve details of a single category (admin only)",
        responses={200: CategorySerializer(), 404: "Not Found"},
    )
    def get(self, request, pk):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        category, err = self._get_category(pk)
        if err:
            return err

        serializer = CategorySerializer(category)
        return Response(
            api_response(
                message="Category retrieved successfully.",
                status=True,
                data=serializer.data,
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Update Category (Full)",
        operation_description="Update a category (admin only)",
        request_body=CategorySerializer,
        responses={200: CategorySerializer(), 400: "Bad Request", 404: "Not Found"},
    )
    def put(self, request, pk):
        category, err = self._get_category(pk)
        if err:
            return err

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        serializer = CategorySerializer(category, data=data)
        if serializer.is_valid():
            category = serializer.save()
            return Response(
                api_response(
                    message="Category updated successfully.",
                    status=True,
                    data=CategorySerializer(category).data,
                ),
                status=200,
            )
        return Response(
            api_response(
                message=(
                    ", ".join(
                        [
                            f"{field}: {', '.join(errors)}"
                            for field, errors in serializer.errors.items()
                        ]
                    )
                    if serializer.errors
                    else "Invalid data"
                ),
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )

    @swagger_auto_schema(
        operation_summary="Update Category (Partial)",
        operation_description="Partially update a category (admin only)",
        request_body=CategorySerializer,
        responses={200: CategorySerializer(), 400: "Bad Request", 404: "Not Found"},
    )
    def patch(self, request, pk):
        category, err = self._get_category(pk)
        if err:
            return err

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        serializer = CategorySerializer(category, data=data, partial=True)
        if serializer.is_valid():
            category = serializer.save()
            return Response(
                api_response(
                    message="Category updated successfully.",
                    status=True,
                    data=CategorySerializer(category).data,
                ),
                status=200,
            )
        return Response(
            api_response(
                message=(
                    ", ".join(
                        [
                            f"{field}: {', '.join(errors)}"
                            for field, errors in serializer.errors.items()
                        ]
                    )
                    if serializer.errors
                    else "Invalid data"
                ),
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )

    @swagger_auto_schema(
        operation_summary="Delete Category",
        operation_description="Delete a category (admin only)",
        responses={200: "Category deleted successfully", 400: "Bad Request", 404: "Not Found"},
    )
    def delete(self, request, pk):
        category, err = self._get_category(pk)
        if err:
            return err

        from django.db.models import ProtectedError
        try:
            category.delete()
            return Response(
                api_response(message="Category deleted successfully.", status=True),
                status=200,
            )
        except ProtectedError:
            return Response(
                api_response(
                    message="Cannot delete category because it has products associated with it. Please reassign or delete the products first.",
                    status=False,
                ),
                status=400,
            )


class AreaOfSpecializationManagementView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="List all areas of specialization with optional search",
        manual_parameters=[
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search by name or description",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={200: AreaOfSpecializationSerializer(many=True)},
    )
    def get(self, request):
        search = request.query_params.get("search", "")
        queryset = AreaOfSpecialization.objects.all().order_by("name")

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(description__icontains=search)
            )

        serializer = AreaOfSpecializationSerializer(queryset, many=True)
        return Response(
            api_response(
                message="Specializations retrieved successfully.",
                status=True,
                data=serializer.data,
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_description="Create a new area of specialization (admin only)",
        request_body=AreaOfSpecializationSerializer,
        responses={201: AreaOfSpecializationSerializer(), 400: "Bad Request"},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        serializer = AreaOfSpecializationSerializer(data=data)
        if serializer.is_valid():
            specialization = serializer.save()
            return Response(
                api_response(
                    message="Specialization created successfully.",
                    status=True,
                    data=AreaOfSpecializationSerializer(specialization).data,
                ),
                status=201,
            )
        return Response(
            api_response(
                message="Invalid data",
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )


class AreaOfSpecializationDetailView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Update an area of specialization (admin only)",
        request_body=AreaOfSpecializationSerializer,
        responses={200: AreaOfSpecializationSerializer(), 400: "Bad Request", 404: "Not Found"},
    )
    def put(self, request, pk):
        try:
            specialization = AreaOfSpecialization.objects.get(pk=pk)
        except AreaOfSpecialization.DoesNotExist:
            return Response(
                api_response(message="Specialization not found.", status=False),
                status=404,
            )

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        serializer = AreaOfSpecializationSerializer(specialization, data=data)
        if serializer.is_valid():
            specialization = serializer.save()
            return Response(
                api_response(
                    message="Specialization updated successfully.",
                    status=True,
                    data=AreaOfSpecializationSerializer(specialization).data,
                ),
                status=200,
            )
        return Response(
            api_response(
                message="Invalid data",
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )

    @swagger_auto_schema(
        operation_description="Delete an area of specialization (admin only)",
        responses={200: "Deleted successfully", 404: "Not Found"},
    )
    def delete(self, request, pk):
        try:
            specialization = AreaOfSpecialization.objects.get(pk=pk)
            specialization.delete()
            return Response(
                api_response(message="Specialization deleted successfully.", status=True),
                status=200,
            )
        except AreaOfSpecialization.DoesNotExist:
            return Response(
                api_response(message="Specialization not found.", status=False),
                status=404,
            )


class AdminMechanicExpertiseView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="List all mechanic vehicle expertise records (admin only)",
        manual_parameters=[
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search by mechanic email/name or vehicle make",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={200: MechanicVehicleExpertiseSerializer(many=True)},
    )
    def get(self, request):
        search = request.query_params.get("search", "")
        queryset = MechanicVehicleExpertise.objects.select_related(
            "mechanic__user", "vehicle_make"
        ).all()

        if search:
            queryset = queryset.filter(
                Q(mechanic__user__email__icontains=search)
                | Q(mechanic__user__first_name__icontains=search)
                | Q(mechanic__user__last_name__icontains=search)
                | Q(vehicle_make__name__icontains=search)
            )

        serializer = AdminMechanicVehicleExpertiseSerializer(queryset, many=True)
        return Response(
            api_response(
                message="Mechanic expertise retrieved successfully.",
                status=True,
                data=serializer.data,
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_description=(
            "Create one or more vehicle expertise records for a mechanic (admin only). "
            "Accepts a single object or a list of objects for bulk creation."
        ),
        request_body=AdminMechanicVehicleExpertiseCreateSerializer,
        responses={201: AdminMechanicVehicleExpertiseSerializer(), 400: "Bad Request"},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        # Support bulk creation
        is_many = isinstance(data, list)
        serializer = AdminMechanicVehicleExpertiseCreateSerializer(
            data=data, many=is_many
        )
        
        if serializer.is_valid():
            if is_many:
                expertises_data = serializer.validated_data
                
                new_expertises_data = []
                already_existing = []
                seen_pairs = set()

                for item in expertises_data:
                    mechanic = item["mechanic"]
                    vehicle_make = item["vehicle_make"]
                    pair = (mechanic.id, vehicle_make.id)
                    
                    if pair in seen_pairs:
                        continue # Skip duplicates within the list itself
                    seen_pairs.add(pair)

                    if MechanicVehicleExpertise.objects.filter(
                        mechanic=mechanic, 
                        vehicle_make=vehicle_make
                    ).exists():
                        already_existing.append(f"{mechanic.user.email} ({vehicle_make.name})")
                    else:
                        new_expertises_data.append(item)
                
                if not new_expertises_data:
                    return Response(
                        api_response(
                            message=f"Expertise already exists for: {', '.join(already_existing)}",
                            status=False,
                        ),
                        status=400,
                    )
                
                # Save only the new ones
                expertise_objects = []
                for item in new_expertises_data:
                    obj = MechanicVehicleExpertise.objects.create(**item)
                    expertise_objects.append(obj)
                
                response_data = AdminMechanicVehicleExpertiseSerializer(expertise_objects, many=True).data
                message = "Mechanic expertise created successfully."
                if already_existing:
                    message += f" (Skipped existing: {', '.join(already_existing)})"
            else:
                # Single object logic
                mechanic = serializer.validated_data.get("mechanic")
                vehicle_make = serializer.validated_data.get("vehicle_make")

                if MechanicVehicleExpertise.objects.filter(
                    mechanic=mechanic, vehicle_make=vehicle_make
                ).exists():
                    return Response(
                        api_response(
                            message="Expertise already exists for this mechanic and vehicle make.",
                            status=False,
                        ),
                        status=400,
                    )

                expertise = serializer.save()
                response_data = AdminMechanicVehicleExpertiseSerializer(expertise).data
                message = "Mechanic expertise created successfully."

            return Response(
                api_response(
                    message=message,
                    status=True,
                    data=response_data,
                ),
                status=201,
            )
            
        return Response(
            api_response(
                message="Invalid data",
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )


class AdminMechanicExpertiseDetailView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Update a mechanic vehicle expertise record (admin only)",
        request_body=AdminMechanicVehicleExpertiseCreateSerializer,
        responses={200: AdminMechanicVehicleExpertiseSerializer(), 400: "Bad Request", 404: "Not Found"},
    )
    def put(self, request, pk):
        try:
            expertise = MechanicVehicleExpertise.objects.get(pk=pk)
        except MechanicVehicleExpertise.DoesNotExist:
            return Response(
                api_response(message="Expertise not found.", status=False),
                status=404,
            )

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        serializer = AdminMechanicVehicleExpertiseCreateSerializer(expertise, data=data)
        if serializer.is_valid():
            expertise = serializer.save()
            return Response(
                api_response(
                    message="Mechanic expertise updated successfully.",
                    status=True,
                    data=AdminMechanicVehicleExpertiseSerializer(expertise).data,
                ),
                status=200,
            )
        return Response(
            api_response(
                message="Invalid data",
                status=False,
                errors=serializer.errors,
            ),
            status=400,
        )

    @swagger_auto_schema(
        operation_description="Delete a mechanic vehicle expertise record (admin only)",
        responses={200: "Deleted successfully", 404: "Not Found"},
    )
    def delete(self, request, pk):
        try:
            expertise = MechanicVehicleExpertise.objects.get(pk=pk)
            expertise.delete()
            return Response(
                api_response(message="Expertise deleted successfully.", status=True),
                status=200,
            )
        except MechanicVehicleExpertise.DoesNotExist:
            return Response(
                api_response(message="Expertise not found.", status=False),
                status=404,
            )


class PendingVerificationsView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description=(
            "List all pending verifications (mechanics, drivers, merchants) "
            "on a request type bases."
        ),
        manual_parameters=[
            openapi.Parameter(
                "request_type",
                openapi.IN_QUERY,
                description=(
                    "Request type (mechanics, drivers, merchants) " "if requested."
                ),
                type=openapi.TYPE_STRING,
            )
        ],
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "pending_mechanics": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                    ),
                    "pending_drivers": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                    ),
                    "pending_merchants": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT),
                    ),
                },
            )
        },
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        request_type = request.query_params.get("request_type")
        if not request_type:
            return Response(
                api_response(
                    message="Request type not provided.", status=False),
                status=400,
            )

        pending_mechanics = MechanicProfile.objects.filter(is_approved=False)
        pending_drivers = DriverProfile.objects.filter(is_approved=False)
        pending_merchants = MerchantProfile.objects.filter(
            user__is_active=False
        )  # noqa

        if request_type == "mechanics":
            mechanics_data = [
                {
                    "id": m.id,
                    "user": m.user.email,
                    "created_at": m.created_at,
                }
                for m in pending_mechanics
            ]
            return Response(
                api_response(
                    message="Pending mechanics retrieved successfully.",
                    status=True,
                    data={"pending_mechanics": mechanics_data},
                )
            )
        elif request_type == "drivers":
            drivers_data = [
                {
                    "id": d.id,
                    "user": d.user.email,
                    "created_at": d.created_at,
                }
                for d in pending_drivers
            ]
            return Response(
                api_response(
                    message="Pending drivers retrieved successfully.",
                    status=True,
                    data={"pending_drivers": drivers_data},
                )
            )
        elif request_type == "merchants":
            merchants_data = [
                {
                    "id": m.id,
                    "user": m.user.email,
                    "created_at": m.created_at,
                }
                for m in pending_merchants
            ]
            return Response(
                api_response(
                    message="Pending merchants retrieved successfully.",
                    status=True,
                    data={"pending_merchants": merchants_data},
                )
            )
        else:
            return Response(
                api_response(
                    message="Invalid request type.",
                    status=False,
                ),
                status=400,
            )


class UserActivationView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Activate, deactivate or disapprove a user account by role",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["user_id", "action"],
            properties={
                "user_id": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="ID of the user to activate/deactivate",
                ),
                "action": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["activate", "deactivate", "disapprove"],
                    description="Action to perform",
                ),
                "reason": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description=("Reason for deactivation/disapproval "
                                 "(required for disapproval, "
                                 "sent via email)"),
                ),
                "send_email": openapi.Schema(
                    type=openapi.TYPE_BOOLEAN,
                    description="Whether to send email notification (default: true)",
                    default=True,
                ),
            },
        ),
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    "message": openapi.Schema(type=openapi.TYPE_STRING),
                },
            ),
            400: "Bad Request",
            404: "User not found",
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        user_id = data.get("user_id")
        action = data.get("action")
        reason = data.get("reason", "")
        send_email = data.get("send_email", True)

        if not user_id or action not in ["activate", "deactivate", "disapprove"]:
            return Response(
                api_response(
                    message="user_id and action (activate/deactivate/disapprove) are required.",  # noqa
                    status=False,
                ),
                status=400,
            )

        try:
            user = User.objects.get(id=user_id)

            # Check if user has role-specific profiles
            user_profiles = []
            if user.roles.filter(name="merchant").exists():
                try:
                    user_profiles.append(("merchant", user.merchant_profile))
                except MerchantProfile.DoesNotExist:
                    pass

            if user.roles.filter(name="mechanic").exists():
                try:
                    user_profiles.append(("mechanic", user.mechanic_profile))
                except MechanicProfile.DoesNotExist:
                    pass

            if user.roles.filter(name="driver").exists():
                try:
                    user_profiles.append(("driver", user.driver_profile))
                except DriverProfile.DoesNotExist:
                    pass

            if user.roles.filter(name="rider").exists():
                try:
                    user_profiles.append(("rider", user.rider_profile))
                except RiderProfile.DoesNotExist:
                    pass

            if user.roles.filter(name="vehicle_rental").exists():
                try:
                    user_profiles.append(("vehicle_rental", user.vehicle_rental_profile))
                except VehicleRentalProfile.DoesNotExist:
                    pass

            if action == "activate":
                user.is_active = True
                user.save()

                # Activate role-specific profiles
                for role_name, profile in user_profiles:
                    if hasattr(profile, "is_active"):
                        profile.is_active = True
                    if hasattr(profile, "is_approved"):
                        profile.is_approved = True
                    profile.save()

                # Create notification
                NotificationService.create_notification(
                    user=user,
                    title="Account Activated",
                    message="Your account has been activated by an administrator.",  # noqa
                    notification_type="success",
                )

                # Send email if requested
                if send_email:
                    from users.services import send_account_status_email

                    send_account_status_email.delay(str(user.id), "activated")

                # Prepare response data with profile information
                response_data = {
                    "user_id": str(user.id),
                    "is_active": True,
                    "profiles": [],
                }

                for role_name, profile in user_profiles:
                    response_data["profiles"].append(
                        {
                            "role": role_name,
                            "profile_id": str(profile.id),
                            "is_approved": getattr(profile, "is_approved", None),
                            "is_active": getattr(profile, "is_active", None),
                        }
                    )

                return Response(
                    api_response(
                        message="User activated successfully.",
                        status=True,
                        data=response_data,
                    ),
                    status=200,
                )

            elif action == "deactivate":
                user.is_active = False
                user.save()

                # Deactivate role-specific profiles
                for role_name, profile in user_profiles:
                    if hasattr(profile, "is_active"):
                        profile.is_active = False
                    if hasattr(profile, "is_approved"):
                        profile.is_approved = False
                    profile.save()

                # Create notification
                message = (
                    "Your account has been deactivated by an administrator."  # noqa
                )
                if reason:
                    message += f" Reason: {reason}"

                NotificationService.create_notification(
                    user=user,
                    title="Account Deactivated",
                    message=message,
                    notification_type="warning",
                )

                # Send email if requested
                if send_email:
                    from users.services import send_account_status_email

                    send_account_status_email.delay(
                        str(user.id), "deactivated", reason)

                # Prepare response data with profile information
                response_data = {
                    "user_id": str(user.id),
                    "is_active": False,
                    "profiles": [],
                }

                for role_name, profile in user_profiles:
                    response_data["profiles"].append(
                        {
                            "role": role_name,
                            "profile_id": str(profile.id),
                            "is_approved": getattr(profile, "is_approved", None),
                            "is_active": getattr(profile, "is_active", None),
                        }
                    )

                return Response(
                    api_response(
                        message="User deactivated successfully.",
                        status=True,
                        data=response_data,
                    ),
                    status=200,
                )

            elif action == "disapprove":
                if not reason:
                    return Response(
                        api_response(
                            message="Reason is required for disapproval action.", 
                            status=False
                        ),
                        status=400,
                    )
                
                user.is_active = True
                user.save()

                # Disapprove role-specific profiles (set approved=False, active=True, disapproved=True)
                for role_name, profile in user_profiles:
                    if hasattr(profile, "is_approved"):
                        profile.is_approved = False
                    if hasattr(profile, "is_active"):
                        profile.is_active = True
                    if hasattr(profile, "disapproved"):
                        profile.disapproved = True
                    if hasattr(profile, "disapproval_reason"):
                        profile.disapproval_reason = reason
                    profile.save()

                # Create notification
                message = f"Your KYC verification has been disapproved. Reason: {reason}"
                NotificationService.create_notification(
                    user=user,
                    title="KYC Disapproved",
                    message=message,
                    notification_type="warning",
                )

                # Send email if requested
                if send_email:
                    from users.services import send_account_status_email

                    send_account_status_email.delay(
                        str(user.id), "disapproved", reason)

                # Prepare response data with profile information
                response_data = {
                    "user_id": str(user.id),
                    "is_active": True,
                    "disapproved": True,
                    "profiles": [],
                }

                for role_name, profile in user_profiles:
                    response_data["profiles"].append(
                        {
                            "role": role_name,
                            "profile_id": str(profile.id),
                            "is_approved": (
                                getattr(profile, "is_approved", None)
                            ),
                            "is_active": (
                                getattr(profile, "is_active", None)
                            ),
                            "disapproved": (
                                getattr(profile, "disapproved", None)
                            ),
                            "disapproval_reason": (
                                getattr(profile, "disapproval_reason", None)
                            ),
                        }
                    )

                return Response(
                    api_response(
                        message="User KYC disapproved successfully.",
                        status=True,
                        data=response_data,
                    ),
                    status=200,
                )

        except User.DoesNotExist:
            return Response(
                api_response(message="User not found.", status=False), 
                status=404
            )
        except Exception as e:
            return Response(
                api_response(
                    message=f"An error occurred: {str(e)}", status=False),
                status=500,
            )


class AdminNotificationView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Send notification to all users (admin only)",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["title", "message"],
            properties={
                "title": openapi.Schema(type=openapi.TYPE_STRING),
                "message": openapi.Schema(type=openapi.TYPE_STRING),
                "notification_type": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["info", "success", "warning", "error"],
                    default="info",
                ),
            },
        ),
        responses={201: openapi.Response("Notification sent successfully")},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        title = data.get("title")
        message = data.get("message")
        notification_type = data.get("notification_type", "info")

        if not title or not message:
            return Response(
                api_response(
                    message="Title and message are required", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Import service here to avoid circular imports
        from users.services import NotificationService

        # Get all active users
        users = User.objects.filter(is_active=True)

        # Create notifications for all users
        notifications = NotificationService.create_bulk_notifications(
            users=users,
            title=title,
            message=message,
            notification_type=notification_type,
        )

        return Response(
            api_response(
                message=f"Notification sent to {len(notifications)} users",
                status=True,
                data={"sent_count": len(notifications)},
            ),
            status=http_status.HTTP_201_CREATED,
        )


class RoleNotificationView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Send notification to users with specific role (admin only)",  # noqa
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["role", "title", "message"],
            properties={
                "role": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["customer", "merchant", "driver", "mechanic"],
                ),
                "title": openapi.Schema(type=openapi.TYPE_STRING),
                "message": openapi.Schema(type=openapi.TYPE_STRING),
                "notification_type": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["info", "success", "warning", "error"],
                    default="info",
                ),
            },
        ),
        responses={201: openapi.Response("Notification sent successfully")},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        role = data.get("role")
        title = data.get("title")
        message = data.get("message")
        notification_type = data.get("notification_type", "info")

        if not role or not title or not message:
            return Response(
                api_response(
                    message="Role, title, and message are required", status=False
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Import service here to avoid circular imports
        from users.services import NotificationService

        # Get users with specific role
        users = User.objects.filter(roles__name=role, is_active=True)

        # Get Role object
        from users.models import Role
        try:
            target_role = Role.objects.get(name=role)
        except Role.DoesNotExist:
            return Response(
                api_response(message=f"Role '{role}' not found", status=False),
                status=http_status.HTTP_404_NOT_FOUND,
            )

        # Create notifications for users with role
        notifications = NotificationService.create_bulk_notifications(
            users=users,
            title=title,
            message=message,
            notification_type=notification_type,
            role=target_role
        )

        return Response(
            api_response(
                message=f"Notification sent to {len(notifications)} {role}s",
                status=True,
                data={"sent_count": len(notifications)},
            ),
            status=http_status.HTTP_201_CREATED,
        )


# ============================================================================
# ANALYTICS ENDPOINTS (Model-free, computed on-the-fly)
# ============================================================================


class DashboardOverviewView(APIView):
    """
    Get essential dashboard overview metrics (12+ key values)
    Optimized to avoid redundant data available in other endpoints
    Supports period filtering: 7d, 30d, 90d, 1y, or all data (no filter)
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get essential dashboard overview metrics",
        manual_parameters=[
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, 1y, or omit for all data)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={
            200: openapi.Response(
                description="Essential dashboard overview metrics",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "period": openapi.Schema(type=openapi.TYPE_STRING),
                        "total_revenue": openapi.Schema(type=openapi.TYPE_NUMBER),
                        "total_users": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "active_users": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "total_orders": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "pending_tasks": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "conversion_rate": openapi.Schema(type=openapi.TYPE_NUMBER),
                        "avg_rating": openapi.Schema(type=openapi.TYPE_NUMBER),
                        "total_merchants": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "total_drivers": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "total_mechanics": openapi.Schema(type=openapi.TYPE_INTEGER),
                        "commission_earned": openapi.Schema(type=openapi.TYPE_NUMBER),
                        "cancellation_rate": openapi.Schema(type=openapi.TYPE_NUMBER),
                        "revenue_breakdown": openapi.Schema(type=openapi.TYPE_OBJECT),
                    },
                ),
            )
        },
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Parse period filter
        period = request.query_params.get("period", None)
        start_date = None
        if period:
            days = self._parse_period(period)
            start_date = timezone.now() - timedelta(days=days)

        # Apply date filter helper
        def apply_date_filter(queryset, date_field="created_at"):
            if start_date:
                filter_kwargs = {f"{date_field}__gte": start_date}
                return queryset.filter(**filter_kwargs)
            return queryset

        # ====================================================================
        # 1. TOTAL REVENUE - All services combined
        # ====================================================================
        total_revenue = 0
        revenue_breakdown = {}

        # E-commerce revenue
        ecommerce_revenue = (
            apply_date_filter(
                Order.objects.filter(
                    status__in=["paid", "shipped", "completed"])
            ).aggregate(total=Sum("total_amount"))["total"]
            or 0
        )
        revenue_breakdown["ecommerce"] = float(ecommerce_revenue)

        # Rides revenue
        rides_revenue = 0
        try:
            from rides.models import Ride

            rides_revenue = (
                apply_date_filter(
                    Ride.objects.filter(status="completed"), "requested_at"
                ).aggregate(total=Sum("fare"))["total"]
                or 0
            )
            revenue_breakdown["rides"] = float(rides_revenue)
        except ImportError:
            revenue_breakdown["rides"] = 0.0

        # Courier revenue
        courier_revenue = 0
        try:
            from couriers.models import DeliveryRequest

            courier_revenue = (
                apply_date_filter(
                    DeliveryRequest.objects.filter(
                        status="delivered"), "requested_at"
                ).aggregate(total=Sum("total_fare"))["total"]
                or 0
            )
            revenue_breakdown["couriers"] = float(courier_revenue)
        except ImportError:
            revenue_breakdown["couriers"] = 0.0

        # Mechanic revenue
        mechanic_revenue = 0
        try:
            from mechanics.models import RepairRequest

            mechanic_revenue = (
                apply_date_filter(
                    RepairRequest.objects.filter(
                        status="completed"), "requested_at"
                ).aggregate(total=Sum("actual_cost"))["total"]
                or 0
            )
            revenue_breakdown["mechanics"] = float(mechanic_revenue)
        except ImportError:
            revenue_breakdown["mechanics"] = 0.0

        # Rental revenue
        rental_revenue = 0
        try:
            from rentals.models import RentalBooking

            rental_revenue = (
                apply_date_filter(
                    RentalBooking.objects.filter(
                        status__in=["completed", "active"]),
                    "booked_at",
                ).aggregate(total=Sum("total_amount"))["total"]
                or 0
            )
            revenue_breakdown["rentals"] = float(rental_revenue)
        except ImportError:
            revenue_breakdown["rentals"] = 0.0

        total_revenue = sum(revenue_breakdown.values())

        # ====================================================================
        # 2. USER METRICS
        # ====================================================================
        total_users = User.objects.count()
        new_users = (
            apply_date_filter(
                User.objects, "date_joined").count() if start_date else 0
        )

        # Active users (logged in recently - last 30 days)
        thirty_days_ago = timezone.now() - timedelta(days=30)
        active_users = User.objects.filter(
            last_login__gte=thirty_days_ago).count()

        # ====================================================================
        # 3. SERVICE PROVIDER COUNTS
        # ====================================================================
        total_merchants = MerchantProfile.objects.count()
        total_mechanics = MechanicProfile.objects.count()
        total_drivers = DriverProfile.objects.count()

        # ====================================================================
        # 4. ORDERS/REQUESTS COUNT
        # ====================================================================
        total_orders = apply_date_filter(
            Order.objects.filter(status__in=["paid", "shipped", "completed"])
        ).count()

        # Add rides, deliveries, mechanics to total orders
        try:
            from rides.models import Ride

            total_orders += apply_date_filter(Ride.objects,
                                              "requested_at").count()
        except ImportError:
            pass

        try:
            from couriers.models import DeliveryRequest

            total_orders += apply_date_filter(
                DeliveryRequest.objects, "requested_at"
            ).count()
        except ImportError:
            pass

        try:
            from mechanics.models import RepairRequest

            total_orders += apply_date_filter(
                RepairRequest.objects, "requested_at"
            ).count()
        except ImportError:
            pass

        # ====================================================================
        # 5. PENDING TASKS
        # ====================================================================
        pending_tasks = 0

        # Pending orders
        pending_tasks += apply_date_filter(
            Order.objects.filter(status__in=["pending", "processing"])
        ).count()

        # Pending service requests
        try:
            from rides.models import Ride

            pending_tasks += apply_date_filter(
                Ride.objects.filter(
                    status__in=["initiated", "requested", "accepted"]),
                "requested_at",
            ).count()
        except ImportError:
            pass

        try:
            from couriers.models import DeliveryRequest

            pending_tasks += apply_date_filter(
                DeliveryRequest.objects.filter(
                    status__in=["pending", "assigned",
                                "picked_up", "in_transit"]
                ),
                "requested_at",
            ).count()
        except ImportError:
            pass

        try:
            from mechanics.models import RepairRequest

            pending_tasks += apply_date_filter(
                RepairRequest.objects.filter(status="pending"), "requested_at"
            ).count()
        except ImportError:
            pass

        # Pending approvals
        pending_tasks += MerchantProfile.objects.filter(
            is_approved=False).count()
        pending_tasks += DriverProfile.objects.filter(
            is_approved=False).count()
        pending_tasks += MechanicProfile.objects.filter(
            is_approved=False).count()

        # ====================================================================
        # 6. CONVERSION RATE
        # ====================================================================
        total_requests = 0
        completed_requests = 0

        # E-commerce conversion
        total_orders_all = apply_date_filter(Order.objects).count()
        completed_orders = apply_date_filter(
            Order.objects.filter(status__in=["paid", "shipped", "completed"])
        ).count()
        total_requests += total_orders_all
        completed_requests += completed_orders

        # Service conversions
        try:
            from rides.models import Ride

            rides_total = apply_date_filter(
                Ride.objects, "requested_at").count()
            rides_completed = apply_date_filter(
                Ride.objects.filter(status="completed"), "requested_at"
            ).count()
            total_requests += rides_total
            completed_requests += rides_completed
        except ImportError:
            pass

        try:
            from couriers.models import DeliveryRequest

            courier_total = apply_date_filter(
                DeliveryRequest.objects, "requested_at"
            ).count()
            courier_completed = apply_date_filter(
                DeliveryRequest.objects.filter(
                    status="delivered"), "requested_at"
            ).count()
            total_requests += courier_total
            completed_requests += courier_completed
        except ImportError:
            pass

        conversion_rate = (
            (completed_requests / total_requests * 100) if total_requests > 0 else 0
        )

        # ====================================================================
        # 7. AVERAGE RATING
        # ====================================================================
        avg_rating = 0.0
        rating_count = 0

        # Product ratings
        product_ratings = apply_date_filter(
            ProductReview.objects, "created_at"
        ).aggregate(avg=Avg("rating"), count=Count("id"))
        if product_ratings["count"]:
            avg_rating += float(product_ratings["avg"] or 0)
            rating_count += 1

        # Service ratings (ride ratings)
        try:
            from rides.models import RideRating

            ride_ratings = apply_date_filter(RideRating.objects, "rated_at").aggregate(
                avg=Avg("overall_rating"), count=Count("id")
            )
            if ride_ratings["count"]:
                avg_rating += float(ride_ratings["avg"] or 0)
                rating_count += 1
        except (ImportError, AttributeError):
            pass

        avg_rating = avg_rating / rating_count if rating_count > 0 else 0

        # ====================================================================
        # 8. COMMISSION EARNED
        # ====================================================================
        COMMISSION_RATE = 0.1  # 10% commission
        commission_earned = round(total_revenue * COMMISSION_RATE, 2)

        # ====================================================================
        # 9. CANCELLATION RATE
        # ====================================================================
        total_cancelled = 0
        total_all_requests = 0

        # Order cancellations
        total_all_requests += apply_date_filter(Order.objects).count()
        total_cancelled += apply_date_filter(
            Order.objects.filter(status="cancelled")
        ).count()

        # Service cancellations
        try:
            from rides.models import Ride

            rides_all = apply_date_filter(Ride.objects, "requested_at").count()
            rides_cancelled = apply_date_filter(
                Ride.objects.filter(status="cancelled"), "requested_at"
            ).count()
            total_all_requests += rides_all
            total_cancelled += rides_cancelled
        except ImportError:
            pass

        try:
            from couriers.models import DeliveryRequest

            courier_all = apply_date_filter(
                DeliveryRequest.objects, "requested_at"
            ).count()
            courier_cancelled = apply_date_filter(
                DeliveryRequest.objects.filter(
                    status="cancelled"), "requested_at"
            ).count()
            total_all_requests += courier_all
            total_cancelled += courier_cancelled
        except ImportError:
            pass

        cancellation_rate = (
            (total_cancelled / total_all_requests * 100)
            if total_all_requests > 0
            else 0
        )

        return Response(
            api_response(
                message="Dashboard overview retrieved successfully.",
                status=True,
                data={
                    "period": period or "all",
                    # Key Metrics (12+ essential values)
                    "total_revenue": round(total_revenue, 2),
                    "total_users": total_users,
                    "active_users": active_users,
                    "new_users": new_users,
                    "total_orders": total_orders,
                    "pending_tasks": pending_tasks,
                    "conversion_rate": round(conversion_rate, 2),
                    "avg_rating": round(avg_rating, 2),
                    "total_merchants": total_merchants,
                    "total_drivers": total_drivers,
                    "total_mechanics": total_mechanics,
                    "commission_earned": commission_earned,
                    "cancellation_rate": round(cancellation_rate, 2),
                    # Essential breakdown
                    "revenue_breakdown": revenue_breakdown,
                },
            )
        )

    def _parse_period(self, period):
        """Parse period string to days"""
        period_map = {
            "7d": 7,
            "30d": 30,
            "90d": 90,
            "1y": 365,
        }
        return period_map.get(period, 30)


class UserGrowthAnalyticsView(APIView):
    """Analytics focused on user growth over time"""

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get user growth analytics over time",
        manual_parameters=[
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, 1y)",
                type=openapi.TYPE_STRING,
                default="30d",
            ),
        ],
        responses={200: openapi.Response("User growth data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        period = request.query_params.get("period", "30d")
        days = self._parse_period(period)
        start_date = timezone.now() - timedelta(days=days)

        # Determine granularity based on period
        if period in ["7d", "30d"]:
            # Daily granularity for shorter periods
            user_growth = (
                User.objects.filter(date_joined__gte=start_date)
                .annotate(date=TruncDate("date_joined"))
                .values("date")
                .annotate(count=Count("id"))
                .order_by("date")
            )
        else:
            # Monthly granularity for longer periods
            user_growth = (
                User.objects.filter(date_joined__gte=start_date)
                .annotate(date=TruncMonth("date_joined"))
                .values("date")
                .annotate(count=Count("id"))
                .order_by("date")
            )

        return Response(
            api_response(
                message="User growth analytics retrieved successfully.",
                status=True,
                data={
                    "period": period,
                    "user_growth": list(user_growth),
                },
            )
        )

    def _parse_period(self, period):
        """Parse period string to days"""
        period_map = {
            "7d": 7,
            "30d": 30,
            "90d": 90,
            "1y": 365,
        }
        return period_map.get(period, 30)


class UserActivityAnalyticsView(APIView):
    """Analytics for tracking user activities over time with line chart data"""

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get user activity analytics with line chart data",
        manual_parameters=[
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, 1y)",
                type=openapi.TYPE_STRING,
                default="30d",
            ),
            openapi.Parameter(
                "action",
                openapi.IN_QUERY,
                description="Filter by specific action type",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "category",
                openapi.IN_QUERY,
                description="Filter by activity category",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "severity",
                openapi.IN_QUERY,
                description="Filter by severity level",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "period": openapi.Schema(type=openapi.TYPE_STRING),
                    "total_activities": openapi.Schema(type=openapi.TYPE_INTEGER),
                    "activity_timeline": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "date": openapi.Schema(type=openapi.TYPE_STRING),
                                "count": openapi.Schema(type=openapi.TYPE_INTEGER),
                            },
                        ),
                    ),
                    "action_breakdown": openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        additional_properties=openapi.Schema(
                            type=openapi.TYPE_INTEGER),
                    ),
                    "category_breakdown": openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        additional_properties=openapi.Schema(
                            type=openapi.TYPE_INTEGER),
                    ),
                    "severity_breakdown": openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        additional_properties=openapi.Schema(
                            type=openapi.TYPE_INTEGER),
                    ),
                    "top_users": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(type=openapi.TYPE_OBJECT),
                    ),
                },
            )
        },
    )
    def get(self, request):
        from users.models import UserActivityLog

        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        period = request.query_params.get("period", "30d")
        action_filter = request.query_params.get("action")
        category_filter = request.query_params.get("category")
        severity_filter = request.query_params.get("severity")

        days = self._parse_period(period)
        start_date = timezone.now() - timedelta(days=days)

        # Base queryset
        queryset = UserActivityLog.objects.filter(timestamp__gte=start_date)

        # Apply filters
        if action_filter:
            queryset = queryset.filter(action__icontains=action_filter)
        if category_filter:
            queryset = queryset.filter(category__icontains=category_filter)
        if severity_filter:
            queryset = queryset.filter(severity__iexact=severity_filter)

        # Total activities
        total_activities = queryset.count()

        # Activity timeline for line chart (grouped by date)
        activity_timeline = (
            queryset.annotate(date=TruncDate("timestamp"))
            .values("date")
            .annotate(count=Count("id"))
            .order_by("date")
        )

        # Action breakdown
        action_breakdown = (
            queryset.values("action")
            .annotate(count=Count("id"))
            .order_by("-count")[:10]
        )
        action_breakdown_dict = {
            item["action"]: item["count"] for item in action_breakdown
        }

        # Category breakdown
        category_breakdown = (
            queryset.values("category").annotate(
                count=Count("id")).order_by("-count")
        )
        category_breakdown_dict = {
            item["category"]: item["count"] for item in category_breakdown
        }

        # Severity breakdown
        severity_breakdown = (
            queryset.values("severity").annotate(
                count=Count("id")).order_by("-count")
        )
        severity_breakdown_dict = {
            item["severity"]: item["count"] for item in severity_breakdown
        }

        # Top users by activity count
        # top_users = (
        #     queryset
        #     .values("user__id", "user__email", "user__first_name", "user__last_name")
        #     .annotate(activity_count=Count("id"))
        #     .order_by("-activity_count")[:10]
        # )
        # top_users_data = [
        #     {
        #         "user_id": user["user__id"],
        #         "email": user["user__email"],
        #         "name": f"{user['user__first_name']} {user['user__last_name']}".strip(),
        #         "activity_count": user["activity_count"],
        #     }
        #     for user in top_users
        # ]

        return Response(
            api_response(
                message="User activity analytics retrieved successfully.",
                status=True,
                data={
                    "period": period,
                    "total_activities": total_activities,
                    "activity_timeline": list(activity_timeline),
                    "action_breakdown": action_breakdown_dict,
                    "category_breakdown": category_breakdown_dict,
                    "severity_breakdown": severity_breakdown_dict,
                    # "top_users": top_users_data,
                },
            )
        )

    def _parse_period(self, period):
        period_map = {"7d": 7, "30d": 30, "90d": 90, "1y": 365}
        return period_map.get(period, 30)


class ConsolidatedAnalyticsView(APIView):
    """Comprehensive analytics for sales, revenue, and merchant performance"""

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get comprehensive analytics including sales, revenue, and merchant performance",
        manual_parameters=[
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, 1y)",
                type=openapi.TYPE_STRING,
                default="30d",
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of top merchants/products to return",
                type=openapi.TYPE_INTEGER,
                default=10,
            ),
            openapi.Parameter(
                "type",
                openapi.IN_QUERY,
                description="Analytics type: sales, merchants, or all",
                type=openapi.TYPE_STRING,
                default="all",
            ),
        ],
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "sales_analytics": openapi.Schema(type=openapi.TYPE_OBJECT),
                    "merchant_analytics": openapi.Schema(type=openapi.TYPE_OBJECT),
                },
            )
        },
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Get parameters
        period = request.query_params.get("period", "30d")
        limit = int(request.query_params.get("limit", 10))
        analytics_type = request.query_params.get("type", "all")

        days = self._parse_period(period)
        start_date = timezone.now() - timedelta(days=days)
        paid_statuses = ["paid", "shipped", "completed"]

        response_data = {}

        # Include sales analytics
        if analytics_type in ["sales", "all"]:
            response_data["sales_analytics"] = self._get_sales_analytics(
                start_date, period, paid_statuses
            )

        # Include merchant analytics
        if analytics_type in ["merchants", "all"]:
            response_data["merchant_analytics"] = self._get_merchant_analytics(
                limit, paid_statuses
            )

        return Response(
            api_response(
                message="Analytics retrieved successfully.",
                status=True,
                data=response_data,
            )
        )

    def _get_sales_analytics(self, start_date, period, paid_statuses):
        """Get sales and revenue analytics"""

        # Basic metrics
        total_sales = Order.objects.filter(
            status__in=paid_statuses, created_at__gte=start_date
        ).count()

        # total_order_revenue = (
        #     Order.objects.filter(
        #         status__in=paid_statuses, created_at__gte=start_date
        #     ).aggregate(total=Sum("total_amount"))["total"]
        #     or 0
        # )

        # Order status breakdown
        order_status_counts = (
            Order.objects.filter(status__in=paid_statuses,
                                 created_at__gte=start_date)
            .values("status")
            .annotate(count=Count("id"))
        )
        status_breakdown = {
            item["status"]: item["count"] for item in order_status_counts
        }

        # Top selling products
        top_products = (
            OrderItem.objects.filter(
                order__status__in=paid_statuses, order__created_at__gte=start_date
            )
            .values("product__id", "product__name")
            .annotate(
                quantity_sold=Sum("quantity"),
                revenue=Sum(
                    ExpressionWrapper(
                        F("price") * F("quantity"),
                        output_field=DecimalField(
                            max_digits=12, decimal_places=2),
                    )
                ),
            )
            .order_by("-revenue")[:10]
        )
        top_products_data = [
            {
                "product_id": b["product__id"],
                "product_name": b["product__name"],
                "total_quantity": b["quantity_sold"],
                "total_sales": float(b["revenue"]),
            }
            for b in top_products
        ]

        # Build sales response
        sales_data = {
            "period": period,
            "total_sales": total_sales,
            # "total_order_revenue": float(total_order_revenue),
            "order_status_breakdown": status_breakdown,
            "top_products": top_products_data,
        }

        return sales_data

    def _get_merchant_analytics(self, limit, paid_statuses):
        """Get merchant performance analytics"""
        # Total merchants
        # total_merchants = MerchantProfile.objects.count()
        # active_merchants = MerchantProfile.objects.filter(
        #     user__is_active=True).count()

        # Top merchants by sales
        top_merchants = (
            OrderItem.objects.filter(order__status__in=paid_statuses)
            .values(
                "product__merchant__id",
                "product__merchant__email",
                "product__merchant__first_name",
                "product__merchant__last_name",
            )
            .annotate(
                total_sales=Sum(
                    ExpressionWrapper(
                        F("price") * F("quantity"),
                        output_field=DecimalField(
                            max_digits=12, decimal_places=2),
                    )
                ),
                total_orders=Count("order__id", distinct=True),
                total_products_sold=Sum("quantity"),
            )
            .order_by("-total_sales")[:limit]
        )

        top_merchants_data = [
            {
                "merchant_id": m["product__merchant__id"],
                "email": m["product__merchant__email"],
                "name": f"{m['product__merchant__first_name']} {m['product__merchant__last_name']}".strip(),
                "total_sales": float(m["total_sales"]),
                "total_orders": m["total_orders"],
                "total_products_sold": m["total_products_sold"] or 0,
            }
            for m in top_merchants
        ]

        return {
            # "total_merchants": total_merchants,
            # "active_merchants": active_merchants,
            "top_merchants_by_sales": top_merchants_data,
        }

    def _parse_period(self, period):
        period_map = {"7d": 7, "30d": 30, "90d": 90, "1y": 365}
        return period_map.get(period, 30)


class ServiceAnalyticsView(APIView):
    """Analytics for rides, couriers, rentals, and mechanic services"""

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get service analytics",
        manual_parameters=[
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, 1y)",
                type=openapi.TYPE_STRING,
                default="30d",
            ),
            openapi.Parameter(
                "service",
                openapi.IN_QUERY,
                description="Filter by specific service type (rides, couriers, rentals, mechanics)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={200: openapi.Response("Service analytics data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        period = request.query_params.get("period", "30d")
        service_type = request.query_params.get("service")
        days = self._parse_period(period)
        start_date = timezone.now() - timedelta(days=days)

        analytics_data = {
            "period": period,
        }

        # Only include requested service type
        if not service_type or service_type == "rides":
            analytics_data["rides"] = self._get_ride_analytics(start_date)

        if not service_type or service_type == "couriers":
            analytics_data["couriers"] = self._get_courier_analytics(
                start_date)

        if not service_type or service_type == "rentals":
            analytics_data["rentals"] = self._get_rental_analytics(start_date)

        if not service_type or service_type == "mechanics":
            analytics_data["mechanics"] = self._get_mechanic_analytics(
                start_date)

        # If specific service type requested, only return that
        if service_type and service_type in [
            "rides",
            "couriers",
            "rentals",
            "mechanics",
        ]:
            # Return only the requested service
            filtered_data = {service_type: analytics_data[service_type]}
            return Response(
                api_response(
                    message=f"{service_type.capitalize()} analytics retrieved successfully.",
                    status=True,
                    data=filtered_data,
                )
            )

        return Response(
            api_response(
                message="Service analytics retrieved successfully.",
                status=True,
                data=analytics_data,
            )
        )

    def _get_ride_analytics(self, start_date):
        """Get ride service analytics"""
        try:
            from rides.models import Ride

            rides = Ride.objects.filter(requested_at__gte=start_date)
            completed_rides = rides.filter(status="completed")

            total_revenue = completed_rides.aggregate(
                total=Sum("fare"))["total"] or 0

            avg_fare = completed_rides.aggregate(avg=Avg("fare"))["avg"] or 0

            # Rides by status
            status_breakdown = rides.values(
                "status").annotate(count=Count("id"))

            return {
                "total_rides": rides.count(),
                "completed_rides": completed_rides.count(),
                "total_revenue": float(total_revenue),
                "average_fare": float(avg_fare),
                "status_breakdown": {
                    item["status"]: item["count"] for item in status_breakdown
                },
                "completion_rate": (
                    (completed_rides.count() / rides.count() * 100)
                    if rides.count() > 0
                    else 0
                ),
            }
        except ImportError:
            return {"error": "Rides module not available"}

    def _get_courier_analytics(self, start_date):
        """Get courier service analytics"""
        try:
            from couriers.models import DeliveryRequest

            deliveries = DeliveryRequest.objects.filter(
                requested_at__gte=start_date)
            completed = deliveries.filter(status="delivered")

            total_revenue = completed.aggregate(
                total=Sum("total_fare"))["total"] or 0

            avg_fare = completed.aggregate(avg=Avg("total_fare"))["avg"] or 0

            status_breakdown = deliveries.values(
                "status").annotate(count=Count("id"))

            return {
                "total_deliveries": deliveries.count(),
                "completed_deliveries": completed.count(),
                "total_revenue": float(total_revenue),
                "average_fare": float(avg_fare),
                "status_breakdown": {
                    item["status"]: item["count"] for item in status_breakdown
                },
                "completion_rate": (
                    (completed.count() / deliveries.count() * 100)
                    if deliveries.count() > 0
                    else 0
                ),
            }
        except ImportError:
            return {"error": "Couriers module not available"}

    def _get_rental_analytics(self, start_date):
        """Get rental service analytics"""
        try:
            from rentals.models import RentalBooking
            from django.db.models import F, ExpressionWrapper, fields

            rentals = RentalBooking.objects.filter(booked_at__gte=start_date)
            completed = rentals.filter(status="completed")

            total_revenue = (
                rentals.filter(status__in=["completed", "active"]).aggregate(
                    total=Sum("total_amount")
                )["total"]
                or 0
            )

            # Calculate duration as difference between end_date and start_date
            avg_duration = completed.annotate(
                duration=ExpressionWrapper(
                    F("end_date") - F("start_date"), output_field=fields.DurationField()
                )
            ).aggregate(avg=Avg("duration"))["avg"]

            # Convert timedelta to days if not None
            avg_duration_days = avg_duration.days if avg_duration else 0

            status_breakdown = rentals.values(
                "status").annotate(count=Count("id"))

            return {
                "total_rentals": rentals.count(),
                "completed_rentals": completed.count(),
                "active_rentals": rentals.filter(status="active").count(),
                "total_revenue": float(total_revenue),
                "average_duration_days": float(avg_duration_days),
                "status_breakdown": {
                    item["status"]: item["count"] for item in status_breakdown
                },
            }
        except ImportError:
            return {"error": "Rentals module not available"}

    def _get_mechanic_analytics(self, start_date):
        """Get mechanic service analytics"""
        try:
            from mechanics.models import (
                RepairRequest,
                # TrainingSession
            )

            repairs = RepairRequest.objects.filter(
                requested_at__gte=start_date)
            # sessions = TrainingSession.objects.filter(
            #     created_at__gte=start_date)

            repair_status = repairs.values(
                "status").annotate(count=Count("id"))

            # session_status = sessions.values(
            #     "status").annotate(count=Count("id"))

            # Repair requests timeline for line chart (grouped by date)
            repair_timeline = (
                repairs.annotate(date=TruncDate("requested_at"))
                .values("date")
                .annotate(count=Count("id"))
                .order_by("date")
            )

            return {
                "total_repairs": repairs.count(),
                "completed_repairs": repairs.filter(status="completed").count(),
                "pending_repairs": repairs.filter(status="pending").count(),
                "repair_status_breakdown": {
                    item["status"]: item["count"] for item in repair_status
                },
                # "total_sessions": sessions.count(),
                # "active_sessions": sessions.filter(status="in_progress").count(),
                # "session_status_breakdown": {
                #     item["status"]: item["count"] for item in session_status
                # },
                "repair_timeline": list(repair_timeline),
            }
        except ImportError:
            return {"error": "Mechanics module not available"}

    def _parse_period(self, period):
        period_map = {"7d": 7, "30d": 30, "90d": 90, "1y": 365}
        return period_map.get(period, 30)


class RevenueAnalyticsView(APIView):
    """Comprehensive revenue analytics across all services with individual breakdowns"""

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get comprehensive revenue analytics with individual service breakdowns",
        manual_parameters=[
            openapi.Parameter(
                "start_date",
                openapi.IN_QUERY,
                description="Start date (YYYY-MM-DD format)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "end_date",
                openapi.IN_QUERY,
                description="End date (YYYY-MM-DD format)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, 1y) - ignored if start_date provided",
                type=openapi.TYPE_STRING,
                default="30d",
            ),
        ],
        responses={200: openapi.Response("Revenue analytics data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Parse date range
        start_date, end_date = self._parse_date_range(request)

        # Validate date range
        if start_date and end_date and start_date > end_date:
            return Response(
                api_response(
                    message="Start date cannot be after end date", status=False
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Get individual revenue sources
        revenue_sources = self._get_revenue_by_source(start_date, end_date)

        # Get individual timelines for each service
        period = request.query_params.get("period", "30d")
        revenue_timelines = self._get_revenue_timelines(
            start_date, end_date, period)

        # Calculate total revenue
        total_revenue = sum(revenue_sources.values())

        return Response(
            api_response(
                message="Revenue analytics retrieved successfully.",
                status=True,
                data={
                    "date_range": {
                        "start_date": start_date.isoformat() if start_date else None,
                        "end_date": end_date.isoformat() if end_date else None,
                    },
                    "total_revenue": round(total_revenue, 2),
                    "revenue_by_source": revenue_sources,
                    "revenue_timelines": revenue_timelines,
                },
            )
        )

    def _parse_date_range(self, request):
        """Parse date range from request parameters"""
        from datetime import datetime

        start_date_str = request.query_params.get("start_date")
        end_date_str = request.query_params.get("end_date")

        if start_date_str:
            try:
                start_date = datetime.strptime(
                    start_date_str, "%Y-%m-%d").date()
                start_date = timezone.make_aware(
                    datetime.combine(start_date, datetime.min.time())
                )
            except ValueError:
                return None, None
        else:
            # Use period-based calculation
            period = request.query_params.get("period", "30d")
            days = self._parse_period(period)
            start_date = timezone.now() - timedelta(days=days)

        if end_date_str:
            try:
                end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
                end_date = timezone.make_aware(
                    datetime.combine(end_date, datetime.max.time())
                )
            except ValueError:
                return None, None
        else:
            end_date = timezone.now()

        return start_date, end_date

    def _get_revenue_by_source(self, start_date, end_date):
        """Get revenue breakdown by individual service sources"""
        revenue_sources = {}

        # Product sales revenue
        product_revenue = (
            Order.objects.filter(
                created_at__gte=start_date,
                created_at__lte=end_date,
                status__in=["paid", "shipped", "completed"],
            ).aggregate(total=Sum("total_amount"))["total"]
            or 0
        )
        revenue_sources["products"] = float(product_revenue)

        # Rides revenue if available
        try:
            from rides.models import Ride

            rides_revenue = (
                Ride.objects.filter(
                    requested_at__gte=start_date,
                    requested_at__lte=end_date,
                    status="completed",
                ).aggregate(total=Sum("fare"))["total"]
                or 0
            )
            revenue_sources["rides"] = float(rides_revenue)
        except ImportError:
            revenue_sources["rides"] = 0.0

        # Courier revenue if available
        try:
            from couriers.models import DeliveryRequest

            courier_revenue = (
                DeliveryRequest.objects.filter(
                    requested_at__gte=start_date,
                    requested_at__lte=end_date,
                    status="delivered",
                ).aggregate(total=Sum("total_fare"))["total"]
                or 0
            )
            revenue_sources["couriers"] = float(courier_revenue)
        except ImportError:
            revenue_sources["couriers"] = 0.0

        # Rental revenue if available
        try:
            from rentals.models import RentalBooking

            rental_revenue = (
                RentalBooking.objects.filter(
                    booked_at__gte=start_date,
                    booked_at__lte=end_date,
                    status__in=["completed", "active"],
                ).aggregate(total=Sum("total_amount"))["total"]
                or 0
            )
            revenue_sources["rentals"] = float(rental_revenue)
        except ImportError:
            revenue_sources["rentals"] = 0.0

        return revenue_sources

    def _get_revenue_timelines(self, start_date, end_date, period):
        """Get individual revenue timelines for each service"""
        timelines = {}

        # Products timeline
        timelines["products"] = self._get_service_timeline(
            Order.objects.filter(status__in=["paid", "shipped", "completed"]),
            "created_at",
            "total_amount",
            start_date,
            end_date,
            period,
        )

        # Rides timeline if available
        try:
            from rides.models import Ride

            timelines["rides"] = self._get_service_timeline(
                Ride.objects.filter(status="completed"),
                "requested_at",
                "fare",
                start_date,
                end_date,
                period,
            )
        except ImportError:
            timelines["rides"] = []

        # Couriers timeline if available
        try:
            from couriers.models import DeliveryRequest

            timelines["couriers"] = self._get_service_timeline(
                DeliveryRequest.objects.filter(status="delivered"),
                "requested_at",
                "total_fare",
                start_date,
                end_date,
                period,
            )
        except ImportError:
            timelines["couriers"] = []

        # Rentals timeline if available
        try:
            from rentals.models import RentalBooking

            timelines["rentals"] = self._get_service_timeline(
                RentalBooking.objects.filter(
                    status__in=["completed", "active"]),
                "booked_at",
                "total_amount",
                start_date,
                end_date,
                period,
            )
        except ImportError:
            timelines["rentals"] = []

        return timelines

    def _get_service_timeline(
        self, queryset, date_field, amount_field, start_date, end_date, period
    ):
        """Generic method to get revenue timeline for any service"""
        filtered_queryset = queryset.filter(
            **{f"{date_field}__gte": start_date, f"{date_field}__lte": end_date}
        )

        # Determine granularity based on period
        if period in ["90d", "1y"]:
            # Monthly granularity for longer periods
            timeline = (
                filtered_queryset.annotate(period=TruncMonth(date_field))
                .values("period")
                .annotate(revenue=Sum(amount_field))
                .order_by("period")
            )
        elif period == "7d":
            # Daily granularity for short period
            timeline = (
                filtered_queryset.annotate(period=TruncDate(date_field))
                .values("period")
                .annotate(revenue=Sum(amount_field))
                .order_by("period")
            )
        else:  # 30d default - daily granularity
            timeline = (
                filtered_queryset.annotate(period=TruncDate(date_field))
                .values("period")
                .annotate(revenue=Sum(amount_field))
                .order_by("period")
            )

        return [
            {
                "period": item["period"].isoformat(),
                "revenue": float(item["revenue"] or 0),
            }
            for item in timeline
        ]

    def _parse_period(self, period):
        period_map = {"7d": 7, "30d": 30, "90d": 90, "1y": 365}
        return period_map.get(period, 30)


class TopPerformersView(APIView):
    """Analytics for top performing entities"""

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get top performers",
        manual_parameters=[
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of top items to return",
                type=openapi.TYPE_INTEGER,
                default=10,
            ),
            openapi.Parameter(
                "period",
                openapi.IN_QUERY,
                description="Time period (7d, 30d, 90d, all)",
                type=openapi.TYPE_STRING,
                default="30d",
            ),
        ],
        responses={200: openapi.Response("Top performers data")},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        limit = int(request.query_params.get("limit", 10))
        period = request.query_params.get("period", "30d")

        # Date filter
        if period != "all":
            days = self._parse_period(period)
            start_date = timezone.now() - timedelta(days=days)
            order_filter = Q(order__created_at__gte=start_date)
        else:
            order_filter = Q()

        # Top products by revenue
        top_products = (
            OrderItem.objects.filter(
                order__status__in=["paid", "shipped", "completed"])
            .filter(order_filter)
            .values("product__id", "product__name")
            .annotate(
                revenue=Sum(
                    ExpressionWrapper(
                        F("price") * F("quantity"),
                        output_field=DecimalField(
                            max_digits=12, decimal_places=2),
                    )
                ),
                quantity_sold=Sum("quantity"),
                order_count=Count("order__id", distinct=True),
            )
            .order_by("-revenue")[:limit]
        )

        # Top merchants
        top_merchants = (
            OrderItem.objects.filter(
                order__status__in=["paid", "shipped", "completed"])
            .filter(order_filter)
            .values(
                "product__merchant__id",
                "product__merchant__email",
                "product__merchant__first_name",
                "product__merchant__last_name",
            )
            .annotate(
                revenue=Sum(
                    ExpressionWrapper(
                        F("price") * F("quantity"),
                        output_field=DecimalField(
                            max_digits=12, decimal_places=2),
                    )
                ),
                order_count=Count("order__id", distinct=True),
            )
            .order_by("-revenue")[:limit]
        )

        # Top drivers (if available)
        top_drivers = []
        try:
            from rides.models import Ride

            driver_filter = Q(
                requested_at__gte=start_date) if period != "all" else Q()
            top_drivers = (
                Ride.objects.filter(status="completed")
                .filter(driver_filter)
                .values(
                    "driver__id",
                    "driver__email",
                    "driver__first_name",
                    "driver__last_name",
                )
                .annotate(total_rides=Count("id"), total_revenue=Sum("fare"))
                .order_by("-total_revenue")[:limit]
            )
            top_drivers = list(top_drivers)
        except ImportError:
            pass

        return Response(
            api_response(
                message="Top performers retrieved successfully.",
                status=True,
                data={
                    "period": period,
                    "top_products": list(top_products),
                    "top_merchants": list(top_merchants),
                    "top_drivers": top_drivers,
                },
            )
        )

    def _parse_period(self, period):
        period_map = {"7d": 7, "30d": 30, "90d": 90, "1y": 365}
        return period_map.get(period, 30)


class GeographicHeatMapView(APIView):
    """
    Geographic heat map showing locations of all user roles:
    - Merchants
    - Mechanics
    - Drivers
    - Active rides
    - Active deliveries
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get geographic data for map visualization with pagination",
        manual_parameters=[
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items per role (10, 20, 30, 50, 100)",
                type=openapi.TYPE_INTEGER,
                default=20,
            ),
            openapi.Parameter(
                "role",
                openapi.IN_QUERY,
                description="Filter by role (merchant, mechanic, driver, rides, deliveries, all)",
                type=openapi.TYPE_STRING,
                default="all",
            ),
            openapi.Parameter(
                "active_only",
                openapi.IN_QUERY,
                description="Show only active items (true/false)",
                type=openapi.TYPE_BOOLEAN,
                default="false",
            ),
        ],
        responses={
            200: openapi.Response(
                description="Geographic map data",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "merchants": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Items(type=openapi.TYPE_OBJECT),
                        ),
                        "mechanics": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Items(type=openapi.TYPE_OBJECT),
                        ),
                        "drivers": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Items(type=openapi.TYPE_OBJECT),
                        ),
                        "active_rides": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Items(type=openapi.TYPE_OBJECT),
                        ),
                        "active_deliveries": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Items(type=openapi.TYPE_OBJECT),
                        ),
                        "summary": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "total_locations": openapi.Schema(
                                    type=openapi.TYPE_INTEGER
                                ),
                                "role_counts": openapi.Schema(type=openapi.TYPE_OBJECT),
                            },
                        ),
                    },
                ),
            )
        },
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Parse parameters
        limit = self._parse_limit(request.query_params.get("limit", "20"))
        role_filter = request.query_params.get("role", "all").lower()
        active_only = request.query_params.get(
            "active_only", "false").lower() == "true"

        result = {}
        role_counts = {}

        # Get data based on role filter
        if role_filter in ["all", "merchant"]:
            result["merchants"], merchant_count = self._get_merchants(
                limit, active_only
            )
            role_counts["merchants"] = merchant_count

        if role_filter in ["all", "mechanic"]:
            result["mechanics"], mechanic_count = self._get_mechanics(
                limit, active_only
            )
            role_counts["mechanics"] = mechanic_count

        if role_filter in ["all", "driver"]:
            result["drivers"], driver_count = self._get_drivers(
                limit, active_only)
            role_counts["drivers"] = driver_count

        if role_filter in ["all", "rides"]:
            result["active_rides"], ride_count = self._get_active_rides(limit)
            role_counts["active_rides"] = ride_count

        if role_filter in ["all", "deliveries"]:
            result["active_deliveries"], delivery_count = self._get_active_deliveries(
                limit
            )
            role_counts["active_deliveries"] = delivery_count

        # Calculate summary
        total_locations = sum(role_counts.values())

        return Response(
            api_response(
                message="Geographic map data retrieved successfully.",
                status=True,
                data={
                    **result,
                    "summary": {
                        "total_locations": total_locations,
                        "role_counts": role_counts,
                    },
                },
            )
        )

    def _parse_limit(self, limit_str):
        """Parse and validate limit parameter"""
        try:
            limit = int(limit_str)
            # Allowed limits: 10, 20, 30, 50, 100
            allowed_limits = [10, 20, 30, 50, 100]
            return limit if limit in allowed_limits else 20
        except (ValueError, TypeError):
            return 20

    def _get_merchants(self, limit, active_only=False):
        """Get merchant locations"""
        try:
            from users.models import MerchantProfile

            queryset = MerchantProfile.objects.all()

            if active_only:
                # Filter for merchants with recent activity
                queryset = queryset.filter(
                    user__is_active=True,
                    updated_at__gte=timezone.now() - timedelta(days=7),
                )

            merchants = queryset.select_related("user")[:limit]

            merchant_data = []
            for merchant in merchants:
                # MerchantProfile has location (text) but no latitude/longitude
                if merchant.location or merchant.state:
                    merchant_data.append(
                        {
                            "id": str(merchant.id),
                            "user_id": str(merchant.user.id),
                            "name": f"{merchant.user.first_name} {merchant.user.last_name}",
                            "email": merchant.user.email,
                            "business_name": getattr(merchant, "business_name", "N/A"),
                            "location": {
                                "address": merchant.location or merchant.state,
                                "latitude": None,
                                "longitude": None,
                            },
                            "is_active": merchant.user.is_active,
                            "last_updated": merchant.updated_at.isoformat(),
                        }
                    )

            return merchant_data, len(merchant_data)
        except ImportError:
            return [], 0

    def _get_mechanics(self, limit, active_only=False):
        """Get mechanic locations"""
        try:
            from users.models import MechanicProfile

            queryset = MechanicProfile.objects.all()

            if active_only:
                # Filter for approved and recently active mechanics
                queryset = queryset.filter(
                    is_approved=True,
                    user__is_active=True,
                    updated_at__gte=timezone.now() - timedelta(days=7),
                )

            mechanics = queryset.select_related("user")[:limit]

            mechanic_data = []
            for mechanic in mechanics:
                if mechanic.latitude and mechanic.longitude:
                    mechanic_data.append(
                        {
                            "id": str(mechanic.id),
                            "user_id": str(mechanic.user.id),
                            "name": f"{mechanic.user.first_name} {mechanic.user.last_name}",
                            "email": mechanic.user.email,
                            "location": {
                                "latitude": float(mechanic.latitude),
                                "longitude": float(mechanic.longitude),
                                "address": mechanic.location,
                            },
                            "is_approved": mechanic.is_approved,
                            "is_active": mechanic.user.is_active,
                            "specialization": getattr(mechanic, "specialization", None),
                            "last_updated": mechanic.updated_at.isoformat(),
                        }
                    )

            return mechanic_data, len(mechanic_data)
        except ImportError:
            return [], 0

    def _get_drivers(self, limit, active_only=False):
        """Get driver locations"""
        try:
            from users.models import DriverProfile

            queryset = DriverProfile.objects.all()

            if active_only:
                # Filter for approved and recently active drivers
                queryset = queryset.filter(
                    is_approved=True,
                    user__is_active=True,
                    updated_at__gte=timezone.now() - timedelta(days=7),
                )

            drivers = queryset.select_related("user")[:limit]

            driver_data = []
            for driver in drivers:
                if driver.latitude and driver.longitude:
                    driver_data.append(
                        {
                            "id": str(driver.id),
                            "user_id": str(driver.user.id),
                            "name": f"{driver.user.first_name} {driver.user.last_name}",
                            "email": driver.user.email,
                            "location": {
                                "latitude": float(driver.latitude),
                                "longitude": float(driver.longitude),
                                "address": driver.location,
                            },
                            "is_approved": driver.is_approved,
                            "is_active": driver.user.is_active,
                            "vehicle_type": getattr(driver, "vehicle_type", None),
                            "last_updated": driver.updated_at.isoformat(),
                        }
                    )

            return driver_data, len(driver_data)
        except ImportError:
            return [], 0

    def _get_active_rides(self, limit):
        """Get active ride locations"""
        try:
            from rides.models import Ride

            rides = Ride.objects.filter(
                status__in=["accepted", "in_progress"]
            ).select_related("driver", "customer")[:limit]

            ride_data = []
            for ride in rides:
                # Use current location if available, otherwise pickup location
                lat = (
                    ride.current_latitude
                    if hasattr(ride, "current_latitude") and ride.current_latitude
                    else ride.pickup_latitude
                )
                lng = (
                    ride.current_longitude
                    if hasattr(ride, "current_longitude") and ride.current_longitude
                    else ride.pickup_longitude
                )

                if lat and lng:
                    ride_data.append(
                        {
                            "id": str(ride.id),
                            "type": "ride",
                            "status": ride.status,
                            "driver": {
                                "id": str(ride.driver.id) if ride.driver else None,
                                "name": (
                                    f"{ride.driver.first_name} {ride.driver.last_name}"
                                    if ride.driver
                                    else None
                                ),
                            },
                            "customer": {
                                "id": str(ride.customer.id) if ride.customer else None,
                                "name": (
                                    f"{ride.customer.first_name} {ride.customer.last_name}"
                                    if ride.customer
                                    else None
                                ),
                            },
                            "location": {
                                "latitude": float(lat),
                                "longitude": float(lng),
                            },
                            "pickup_location": {
                                "latitude": (
                                    float(ride.pickup_latitude)
                                    if ride.pickup_latitude
                                    else None
                                ),
                                "longitude": (
                                    float(ride.pickup_longitude)
                                    if ride.pickup_longitude
                                    else None
                                ),
                                "address": ride.pickup_address,
                            },
                            "dropoff_location": {
                                "latitude": (
                                    float(ride.dropoff_latitude)
                                    if ride.dropoff_latitude
                                    else None
                                ),
                                "longitude": (
                                    float(ride.dropoff_longitude)
                                    if ride.dropoff_longitude
                                    else None
                                ),
                                "address": ride.dropoff_address,
                            },
                            "fare": float(ride.fare) if ride.fare else 0,
                            "requested_at": (
                                ride.requested_at.isoformat()
                                if ride.requested_at
                                else None
                            ),
                        }
                    )

            return ride_data, len(ride_data)
        except ImportError:
            return [], 0

    def _get_active_deliveries(self, limit):
        """Get active delivery locations"""
        try:
            from couriers.models import DeliveryRequest

            deliveries = DeliveryRequest.objects.filter(
                status__in=["assigned", "picked_up", "in_transit"]
            ).select_related("driver", "customer")[:limit]

            delivery_data = []
            for delivery in deliveries:
                # Use current location if available, otherwise pickup location
                lat = (
                    delivery.current_latitude
                    if hasattr(delivery, "current_latitude")
                    and delivery.current_latitude
                    else delivery.pickup_latitude
                )
                lng = (
                    delivery.current_longitude
                    if hasattr(delivery, "current_longitude")
                    and delivery.current_longitude
                    else delivery.pickup_longitude
                )

                if lat and lng:
                    delivery_data.append(
                        {
                            "id": str(delivery.id),
                            "type": "delivery",
                            "status": delivery.status,
                            "driver": {
                                "id": (
                                    str(delivery.driver.id) if delivery.driver else None
                                ),
                                "name": (
                                    f"{delivery.driver.first_name} {delivery.driver.last_name}"
                                    if delivery.driver
                                    else None
                                ),
                            },
                            "customer": {
                                "id": (
                                    str(delivery.customer.id)
                                    if delivery.customer
                                    else None
                                ),
                                "name": (
                                    f"{delivery.customer.first_name} {delivery.customer.last_name}"
                                    if delivery.customer
                                    else None
                                ),
                            },
                            "location": {
                                "latitude": float(lat),
                                "longitude": float(lng),
                            },
                            "pickup_location": {
                                "latitude": (
                                    float(delivery.pickup_latitude)
                                    if delivery.pickup_latitude
                                    else None
                                ),
                                "longitude": (
                                    float(delivery.pickup_longitude)
                                    if delivery.pickup_longitude
                                    else None
                                ),
                                "address": delivery.pickup_address,
                            },
                            "dropoff_location": {
                                "latitude": (
                                    float(delivery.delivery_latitude)
                                    if delivery.delivery_latitude
                                    else None
                                ),
                                "longitude": (
                                    float(delivery.delivery_longitude)
                                    if delivery.delivery_longitude
                                    else None
                                ),
                                "address": delivery.delivery_address,
                            },
                            "total_fare": (
                                float(
                                    delivery.total_fare) if delivery.total_fare else 0
                            ),
                            "requested_at": (
                                delivery.requested_at.isoformat()
                                if delivery.requested_at
                                else None
                            ),
                        }
                    )

            return delivery_data, len(delivery_data)
        except ImportError:
            return [], 0


class OngoingActivitiesFeedView(APIView):
    """
    Real-time feed of ongoing activities including:
    - Active rides
    - Deliveries in progress
    - Mechanic visits
    - Recent transactions
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get real-time feed of ongoing activities",
        manual_parameters=[
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of activities to return per category",
                type=openapi.TYPE_INTEGER,
                default=20,
            ),
        ],
        responses={
            200: openapi.Response(
                description="Ongoing activities feed",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "activities": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Items(type=openapi.TYPE_OBJECT),
                        ),
                        "summary": openapi.Schema(type=openapi.TYPE_OBJECT),
                    },
                ),
            )
        },
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        limit = int(request.query_params.get("limit", 20))
        activities = []

        # ====================================================================
        # ACTIVE RIDES
        # ====================================================================
        try:
            from rides.models import Ride

            active_rides = (
                Ride.objects.filter(
                    status__in=["requested", "accepted", "in_progress"])
                .select_related("driver", "customer")
                .order_by("-requested_at")[:limit]
            )

            for ride in active_rides:
                activity = {
                    "id": str(ride.id),
                    "type": "ride",
                    "status": ride.status,
                    "title": f"Ride #{ride.id}",
                    "description": f"Ride {ride.status.replace('_', ' ')} by {ride.driver.first_name if ride.driver else 'Unassigned'}",
                    "driver": {
                        "id": str(ride.driver.id) if ride.driver else None,
                        "name": (
                            f"{ride.driver.first_name} {ride.driver.last_name}"
                            if ride.driver
                            else "Unassigned"
                        ),
                    },
                    "customer": {
                        "id": str(ride.customer.id) if ride.customer else None,
                        "name": (
                            f"{ride.customer.first_name} {ride.customer.last_name}"
                            if ride.customer
                            else None
                        ),
                    },
                    "pickup_address": ride.pickup_address,
                    "dropoff_address": ride.dropoff_address,
                    "fare": float(ride.fare) if ride.fare else 0,
                    "requested_at": (
                        ride.requested_at.isoformat() if ride.requested_at else None
                    ),
                    "accepted_at": (
                        ride.accepted_at.isoformat() if ride.accepted_at else None
                    ),
                    "timestamp": (
                        ride.requested_at.isoformat() if ride.requested_at else None
                    ),
                }
                activities.append(activity)
        except ImportError:
            pass

        # ====================================================================
        # ACTIVE DELIVERIES
        # ====================================================================
        try:
            from couriers.models import DeliveryRequest

            active_deliveries = (
                DeliveryRequest.objects.filter(
                    status__in=["pending", "assigned",
                                "picked_up", "in_transit"]
                )
                .select_related("driver", "customer")
                .order_by("-requested_at")[:limit]
            )
            for delivery in active_deliveries:
                activity = {
                    "id": str(delivery.id),
                    "type": "delivery",
                    "status": delivery.status,
                    "title": f"Delivery #{delivery.id}",
                    "description": f"Delivery {delivery.status.replace('_', ' ')} by {delivery.driver.first_name if delivery.driver else 'Unassigned'}",
                    "driver": {
                        "id": str(delivery.driver.id) if delivery.driver else None,
                        "name": (
                            f"{delivery.driver.first_name} {delivery.driver.last_name}"
                            if delivery.driver
                            else "Unassigned"
                        ),
                    },
                    "customer": {
                        "id": str(delivery.customer.id) if delivery.customer else None,
                        "name": (
                            f"{delivery.customer.first_name} {delivery.customer.last_name}"
                            if delivery.customer
                            else None
                        ),
                    },
                    "pickup_address": delivery.pickup_address,
                    "dropoff_address": delivery.dropoff_address,
                    "total_fare": (
                        float(delivery.total_fare) if delivery.total_fare else 0
                    ),
                    "requested_at": (
                        delivery.requested_at.isoformat()
                        if delivery.requested_at
                        else None
                    ),
                    "assigned_at": (
                        delivery.assigned_at.isoformat()
                        if delivery.assigned_at
                        else None
                    ),
                    "timestamp": (
                        delivery.requested_at.isoformat()
                        if delivery.requested_at
                        else None
                    ),
                }
                activities.append(activity)
        except ImportError:
            pass

        # ====================================================================
        # MECHANIC VISITS
        # ====================================================================
        try:
            from mechanics.models import RepairRequest

            active_repairs = (
                RepairRequest.objects.filter(
                    status__in=["pending", "accepted",
                                "in_transit", "in_progress"]
                )
                .select_related("mechanic", "customer")
                .order_by("-requested_at")[:limit]
            )

            for repair in active_repairs:
                # Get mechanic profile if available
                mechanic_profile = None
                mechanic_name = "Unassigned"
                mechanic_specialization = None

                if repair.mechanic:
                    mechanic_name = (
                        f"{repair.mechanic.first_name} {repair.mechanic.last_name}"
                    )
                    try:
                        mechanic_profile = repair.mechanic.mechanic_profile
                        if mechanic_profile and hasattr(
                            mechanic_profile, "specialization"
                        ):
                            mechanic_specialization = mechanic_profile.specialization
                    except:
                        pass

                activity = {
                    "id": str(repair.id),
                    "type": "mechanic_visit",
                    "status": repair.status,
                    "title": f"Mechanic Visit #{repair.id}",
                    "description": f"Repair {repair.status.replace('_', ' ')} by {mechanic_name}",
                    "mechanic": {
                        "id": str(repair.mechanic.id) if repair.mechanic else None,
                        "name": mechanic_name,
                        "specialization": mechanic_specialization,
                    },
                    "customer": {
                        "id": str(repair.customer.id) if repair.customer else None,
                        "name": (
                            f"{repair.customer.first_name} {repair.customer.last_name}"
                            if repair.customer
                            else None
                        ),
                    },
                    "service_type": repair.service_type,
                    "address": repair.service_address,
                    "estimated_cost": (
                        float(repair.estimated_cost) if repair.estimated_cost else 0
                    ),
                    "requested_at": (
                        repair.requested_at.isoformat() if repair.requested_at else None
                    ),
                    "accepted_at": (
                        repair.accepted_at.isoformat() if repair.accepted_at else None
                    ),
                    "timestamp": (
                        repair.requested_at.isoformat() if repair.requested_at else None
                    ),
                }
                activities.append(activity)
        except ImportError:
            pass

        # ====================================================================
        # RECENT ORDERS
        # ====================================================================
        recent_orders = (
            Order.objects.filter(status__in=["pending", "paid", "shipped"])
            .select_related("customer")
            .order_by("-created_at")[:limit]
        )

        for order in recent_orders:
            activity = {
                "id": str(order.id),
                "type": "order",
                "status": order.status,
                "title": f"Order #{order.id}",
                "description": f"Order {order.status} by {order.customer.first_name if order.customer else 'Guest'}",
                "customer": {
                    "id": str(order.customer.id) if order.customer else None,
                    "name": (
                        f"{order.customer.first_name} {order.customer.last_name}"
                        if order.customer
                        else "Guest"
                    ),
                },
                "total_amount": float(order.total_amount),
                "created_at": (
                    order.created_at.isoformat() if order.created_at else None
                ),
                "timestamp": order.created_at.isoformat() if order.created_at else None,
            }
            activities.append(activity)

        # ====================================================================
        # ACTIVE RENTALS
        # ====================================================================
        try:
            from rentals.models import RentalBooking

            active_rentals = (
                RentalBooking.objects.filter(
                    status__in=["pending", "confirmed", "active"]
                )
                .select_related("customer", "product")
                .order_by("-booked_at")[:limit]
            )
            for rental in active_rentals:
                activity = {
                    "id": str(rental.id),
                    "type": "rental",
                    "status": rental.status,
                    "title": f"Car Rental #{rental.id}",
                    "description": f"Rental {rental.status} by {rental.customer.first_name if rental.customer else 'Unknown'}",
                    "customer": {
                        "id": str(rental.customer.id) if rental.customer else None,
                        "name": (
                            f"{rental.customer.first_name} {rental.customer.last_name}"
                            if rental.customer
                            else None
                        ),
                    },
                    "car": {
                        "id": str(rental.car.id) if rental.car else None,
                        "name": (
                            f"{rental.car.make} {rental.car.model}"
                            if rental.car
                            else None
                        ),
                    },
                    "total_amount": (
                        float(rental.total_amount) if rental.total_amount else 0
                    ),
                    "start_date": (
                        rental.start_date.isoformat() if rental.start_date else None
                    ),
                    "end_date": (
                        rental.end_date.isoformat() if rental.end_date else None
                    ),
                    "booked_at": (
                        rental.booked_at.isoformat() if rental.booked_at else None
                    ),
                    "timestamp": (
                        rental.booked_at.isoformat() if rental.booked_at else None
                    ),
                }
                activities.append(activity)
        except ImportError:
            pass

        # Sort all activities by timestamp (most recent first)
        activities.sort(key=lambda x: x.get("timestamp", ""), reverse=True)

        # ====================================================================
        # SUMMARY STATISTICS
        # ====================================================================
        summary = {
            "total_activities": len(activities),
            "active_rides": len([a for a in activities if a["type"] == "ride"]),
            "active_deliveries": len(
                [a for a in activities if a["type"] == "delivery"]
            ),
            "active_mechanic_visits": len(
                [a for a in activities if a["type"] == "mechanic_visit"]
            ),
            "recent_orders": len([a for a in activities if a["type"] == "order"]),
            "active_rentals": len([a for a in activities if a["type"] == "rental"]),
            "timestamp": timezone.now().isoformat(),
        }

        return Response(
            api_response(
                message="Ongoing activities feed retrieved successfully.",
                status=True,
                data={
                    # Return only the requested limit
                    "activities": activities[:limit],
                    "summary": summary,
                },
            )
        )


# ============================================================================
# FEEDBACK MANAGEMENT ENDPOINTS
# ============================================================================


class ProductReviewManagementView(APIView):
    """
    View for managing product reviews
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get all product reviews with filtering options",
        manual_parameters=[
            openapi.Parameter(
                "rating",
                openapi.IN_QUERY,
                description="Filter by rating (1-5)",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "approved",
                openapi.IN_QUERY,
                description="Filter by approval status",
                type=openapi.TYPE_BOOLEAN,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of results to return",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Number of results to skip",
                type=openapi.TYPE_INTEGER,
            ),
        ],
        responses={200: "Product reviews retrieved successfully"},
    )
    def get(self, request):
        from products.models import ProductReview

        rating = request.query_params.get("rating")
        approved = request.query_params.get("approved")
        limit = int(request.query_params.get("limit", 20))
        offset = int(request.query_params.get("offset", 0))

        queryset = ProductReview.objects.all().select_related("user", "product")

        if rating:
            queryset = queryset.filter(rating=rating)
        if approved is not None:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        total_count = queryset.count()
        reviews = queryset[offset: offset + limit]

        # Serialize reviews
        review_data = []
        for review in reviews:
            review_data.append(
                {
                    "id": str(review.id),
                    "user": {
                        "id": str(review.user.id),
                        "email": review.user.email,
                        "full_name": review.user.get_full_name(),
                    },
                    "product": {
                        "id": str(review.product.id),
                        "name": review.product.name,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "is_approved": getattr(review, "is_approved", True),
                    "created_at": review.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Product reviews retrieved successfully",
                status=True,
                data={
                    "reviews": review_data,
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                },
            )
        )

    @swagger_auto_schema(
        operation_description="Approve or reject product review",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["review_id", "approved"],
            properties={
                "review_id": openapi.Schema(type=openapi.TYPE_STRING),
                "approved": openapi.Schema(type=openapi.TYPE_BOOLEAN),
            },
        ),
        responses={200: "Review status updated successfully"},
    )
    def post(self, request):
        from products.models import ProductReview

        review_id = request.data.get("review_id")
        approved = request.data.get("approved")

        if not review_id or approved is None:
            return Response(
                api_response(
                    message="review_id and approved are required", status=False
                ),
                status=400,
            )

        try:
            review = ProductReview.objects.get(id=review_id)
            review.is_approved = approved
            review.save()

            action = "approved" if approved else "rejected"
            return Response(
                api_response(
                    message=f"Product review {action} successfully",
                    status=True,
                    data={
                        "review_id": str(review.id),
                        "is_approved": review.is_approved,
                    },
                )
            )
        except ProductReview.DoesNotExist:
            return Response(
                api_response(message="Review not found", status=False), status=404
            )


class MerchantReviewManagementView(APIView):
    """
    View for managing merchant reviews
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get all merchant reviews with filtering options",
        manual_parameters=[
            openapi.Parameter(
                "rating",
                openapi.IN_QUERY,
                description="Filter by rating (1-5)",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "approved",
                openapi.IN_QUERY,
                description="Filter by approval status",
                type=openapi.TYPE_BOOLEAN,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of results to return",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Number of results to skip",
                type=openapi.TYPE_INTEGER,
            ),
        ],
        responses={200: "Mechanic reviews retrieved successfully"},
    )
    def get(self, request):
        # Assuming there's a MerchantReview model, adjust if needed
        from users.models import MechanicReview

        rating = request.query_params.get("rating")
        approved = request.query_params.get("approved")
        limit = int(request.query_params.get("limit", 20))
        offset = int(request.query_params.get("offset", 0))

        queryset = MechanicReview.objects.all().select_related("user", "mechanic")

        if rating:
            queryset = queryset.filter(rating=rating)
        if approved is not None:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        total_count = queryset.count()
        reviews = queryset[offset: offset + limit]

        review_data = []
        for review in reviews:
            review_data.append(
                {
                    "id": str(review.id),
                    "user": {
                        "id": str(review.user.id),
                        "email": review.user.email,
                        "full_name": review.user.get_full_name(),
                    },
                    "mechanic": {
                        "id": str(review.mechanic.id),
                        "name": review.mechanic.user.get_full_name()
                        or review.mechanic.user.email,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "is_approved": getattr(review, "is_approved", True),
                    "created_at": review.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Mechanic reviews retrieved successfully",
                status=True,
                data={
                    "reviews": review_data,
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                },
            )
        )

    @swagger_auto_schema(
        operation_description="Approve or reject mechanic review",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["review_id", "approved"],
            properties={
                "review_id": openapi.Schema(type=openapi.TYPE_STRING),
                "approved": openapi.Schema(type=openapi.TYPE_BOOLEAN),
            },
        ),
        responses={200: "Review status updated successfully"},
    )
    def post(self, request):
        from users.models import MechanicReview

        review_id = request.data.get("review_id")
        approved = request.data.get("approved")

        if not review_id or approved is None:
            return Response(
                api_response(
                    message="review_id and approved are required", status=False
                ),
                status=400,
            )

        try:
            review = MechanicReview.objects.get(id=review_id)
            if hasattr(review, "is_approved"):
                review.is_approved = approved
                review.save()

            action = "approved" if approved else "rejected"
            return Response(
                api_response(
                    message=f"Mechanic review {action} successfully",
                    status=True,
                    data={
                        "review_id": str(review.id),
                        "is_approved": getattr(review, "is_approved", True),
                    },
                )
            )
        except MechanicReview.DoesNotExist:
            return Response(
                api_response(message="Review not found", status=False), status=404
            )


class MechanicReviewManagementView(APIView):
    """
    View for managing mechanic reviews
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get all mechanic reviews with filtering options",
        manual_parameters=[
            openapi.Parameter(
                "rating",
                openapi.IN_QUERY,
                description="Filter by rating (1-5)",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "approved",
                openapi.IN_QUERY,
                description="Filter by approval status",
                type=openapi.TYPE_BOOLEAN,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of results to return",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Number of results to skip",
                type=openapi.TYPE_INTEGER,
            ),
        ],
        responses={200: "Mechanic reviews retrieved successfully"},
    )
    def get(self, request):
        from users.models import MechanicReview

        rating = request.query_params.get("rating")
        approved = request.query_params.get("approved")
        limit = int(request.query_params.get("limit", 20))
        offset = int(request.query_params.get("offset", 0))

        queryset = MechanicReview.objects.all().select_related("user", "mechanic__user")

        if rating:
            queryset = queryset.filter(rating=rating)
        if approved is not None:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        total_count = queryset.count()
        reviews = queryset[offset: offset + limit]

        review_data = []
        for review in reviews:
            review_data.append(
                {
                    "id": str(review.id),
                    "user": {
                        "id": str(review.user.id),
                        "email": review.user.email,
                        "full_name": review.user.get_full_name(),
                    },
                    "mechanic": {
                        "id": str(review.mechanic.id),
                        "name": review.mechanic.user.get_full_name()
                        or review.mechanic.user.email,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    # MechanicReview might not have is_approved
                    "is_approved": getattr(review, "is_approved", True),
                    "created_at": review.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Mechanic reviews retrieved successfully",
                status=True,
                data={
                    "reviews": review_data,
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                },
            )
        )

    @swagger_auto_schema(
        operation_description="Approve or reject mechanic review",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["review_id", "approved"],
            properties={
                "review_id": openapi.Schema(type=openapi.TYPE_STRING),
                "approved": openapi.Schema(type=openapi.TYPE_BOOLEAN),
            },
        ),
        responses={200: "Review status updated successfully"},
    )
    def post(self, request):
        from users.models import MechanicReview

        review_id = request.data.get("review_id")
        approved = request.data.get("approved")

        if not review_id or approved is None:
            return Response(
                api_response(
                    message="review_id and approved are required", status=False
                ),
                status=400,
            )

        try:
            review = MechanicReview.objects.get(id=review_id)
            if hasattr(review, "is_approved"):
                review.is_approved = approved
                review.save()

            action = "approved" if approved else "rejected"
            return Response(
                api_response(
                    message=f"Mechanic review {action} successfully",
                    status=True,
                    data={
                        "review_id": str(review.id),
                        "is_approved": getattr(review, "is_approved", True),
                    },
                )
            )
        except MechanicReview.DoesNotExist:
            return Response(
                api_response(message="Review not found", status=False), status=404
            )


class DriverReviewManagementView(APIView):
    """
    View for managing driver reviews
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get all driver reviews with filtering options",
        manual_parameters=[
            openapi.Parameter(
                "rating",
                openapi.IN_QUERY,
                description="Filter by rating (1-5)",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "approved",
                openapi.IN_QUERY,
                description="Filter by approval status",
                type=openapi.TYPE_BOOLEAN,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of results to return",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Number of results to skip",
                type=openapi.TYPE_INTEGER,
            ),
        ],
        responses={200: "Driver reviews retrieved successfully"},
    )
    def get(self, request):
        # Assuming there's a DriverReview model, adjust if needed
        from users.models import DriverReview

        rating = request.query_params.get("rating")
        approved = request.query_params.get("approved")
        limit = int(request.query_params.get("limit", 20))
        offset = int(request.query_params.get("offset", 0))

        queryset = DriverReview.objects.all().select_related("user", "driver__user")

        if rating:
            queryset = queryset.filter(rating=rating)
        if approved is not None:
            is_approved = approved.lower() == "true"
            queryset = queryset.filter(is_approved=is_approved)

        total_count = queryset.count()
        reviews = queryset[offset: offset + limit]

        review_data = []
        for review in reviews:
            review_data.append(
                {
                    "id": str(review.id),
                    "user": {
                        "id": str(review.user.id),
                        "email": review.user.email,
                        "full_name": review.user.get_full_name(),
                    },
                    "driver": {
                        "id": str(review.driver.id),
                        "name": review.driver.user.get_full_name()
                        or review.driver.user.email,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "is_approved": getattr(review, "is_approved", True),
                    "created_at": review.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Driver reviews retrieved successfully",
                status=True,
                data={
                    "reviews": review_data,
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                },
            )
        )

    @swagger_auto_schema(
        operation_description="Approve or reject driver review",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["review_id", "approved"],
            properties={
                "review_id": openapi.Schema(type=openapi.TYPE_STRING),
                "approved": openapi.Schema(type=openapi.TYPE_BOOLEAN),
            },
        ),
        responses={200: "Review status updated successfully"},
    )
    def post(self, request):
        from users.models import DriverReview

        review_id = request.data.get("review_id")
        approved = request.data.get("approved")

        if not review_id or approved is None:
            return Response(
                api_response(
                    message="review_id and approved are required", status=False
                ),
                status=400,
            )

        try:
            review = DriverReview.objects.get(id=review_id)
            if hasattr(review, "is_approved"):
                review.is_approved = approved
                review.save()

            action = "approved" if approved else "rejected"
            return Response(
                api_response(
                    message=f"Driver review {action} successfully",
                    status=True,
                    data={
                        "review_id": str(review.id),
                        "is_approved": getattr(review, "is_approved", True),
                    },
                )
            )
        except DriverReview.DoesNotExist:
            return Response(
                api_response(message="Review not found", status=False), status=404
            )


class AdminChatMessageView(APIView):
    """
    View for managing chat messages sent to admin
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get all chat messages sent to admin",
        manual_parameters=[
            openapi.Parameter(
                "room_id",
                openapi.IN_QUERY,
                description="Filter by specific chat room ID",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "read",
                openapi.IN_QUERY,
                description="Filter by read status",
                type=openapi.TYPE_BOOLEAN,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of results to return",
                type=openapi.TYPE_INTEGER,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Number of results to skip",
                type=openapi.TYPE_INTEGER,
            ),
        ],
        responses={200: "Chat messages retrieved successfully"},
    )
    def get(self, request):
        from communications.models import Message, ChatRoom
        from django.contrib.auth import get_user_model

        User = get_user_model()

        room_id = request.query_params.get("room_id")
        read_status = request.query_params.get("read")
        limit = int(request.query_params.get("limit", 20))
        offset = int(request.query_params.get("offset", 0))

        # Get admin users
        admin_users = User.objects.filter(is_staff=True)

        # Get chat rooms that include admin users
        admin_chat_rooms = ChatRoom.objects.filter(
            participants__in=admin_users
        ).distinct()

        # Filter by specific room if provided
        if room_id:
            try:
                specific_room = ChatRoom.objects.get(
                    id=room_id, participants__in=admin_users
                )
                admin_chat_rooms = ChatRoom.objects.filter(id=specific_room.id)
            except ChatRoom.DoesNotExist:
                return Response(
                    api_response(
                        message="Chat room not found or not accessible", status=False
                    ),
                    status=404,
                )

        # Get messages from these chat rooms
        queryset = (
            Message.objects.filter(
                chat_room__in=admin_chat_rooms,
                message_type__in=["text", "image", "file"],
            )
            .select_related("sender")
            .order_by("created_at")
        )

        if read_status is not None:
            is_read = read_status.lower() == "true"
            if is_read:
                queryset = queryset.filter(read_at__isnull=False)
            else:
                queryset = queryset.filter(read_at__isnull=True)

        total_count = queryset.count()
        messages = queryset[offset: offset + limit]

        message_data = []
        for message in messages:
            message_data.append(
                {
                    "id": str(message.id),
                    "chat_room": {
                        "id": str(message.chat_room.id),
                        "participants": [
                            {
                                "id": str(participant.id),
                                "email": participant.email,
                                "full_name": participant.get_full_name(),
                            }
                            for participant in message.chat_room.participants.all()
                        ],
                    },
                    "sender": {
                        "id": str(message.sender.id),
                        "email": message.sender.email,
                        "full_name": message.sender.get_full_name(),
                    },
                    "message": message.content,
                    "message_type": message.message_type,
                    "is_read": message.is_read,
                    "created_at": message.created_at.isoformat(),
                }
            )

        return Response(
            api_response(
                message="Chat messages retrieved successfully",
                status=True,
                data={
                    "messages": message_data,
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "room_id": room_id,
                },
            )
        )

    @swagger_auto_schema(
        operation_description="Mark chat message as read",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["message_id"],
            properties={
                "message_id": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={200: "Message marked as read successfully"},
    )
    def post(self, request):
        from communications.models import Message, ChatRoom
        from django.utils import timezone
        from django.contrib.auth import get_user_model

        User = get_user_model()

        message_id = request.data.get("message_id")

        if not message_id:
            return Response(
                api_response(message="message_id is required", status=False), status=400
            )

        try:
            # Get admin users
            admin_users = User.objects.filter(is_staff=True)

            # Get chat rooms that include admin users
            admin_chat_rooms = ChatRoom.objects.filter(
                participants__in=admin_users
            ).distinct()

            message = Message.objects.get(
                id=message_id,
                chat_room__in=admin_chat_rooms,
                message_type__in=["text", "image", "file"],
            )
            message.read_at = timezone.now()
            message.save()

            return Response(
                api_response(
                    message="Message marked as read successfully",
                    status=True,
                    data={"message_id": str(message.id),
                          "is_read": message.is_read},
                )
            )
        except Message.DoesNotExist:
            return Response(
                api_response(message="Message not found", status=False), status=404
            )

    @swagger_auto_schema(
        operation_description="Reply to user chat message",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["message_id", "reply"],
            properties={
                "message_id": openapi.Schema(type=openapi.TYPE_STRING),
                "reply": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={200: "Reply sent successfully"},
    )
    def put(self, request):
        from communications.models import Message, ChatRoom
        from django.contrib.auth import get_user_model

        User = get_user_model()

        message_id = request.data.get("message_id")
        reply = request.data.get("reply")

        if not message_id or not reply:
            return Response(
                api_response(
                    message="message_id and reply are required", status=False),
                status=400,
            )

        try:
            # Get admin users
            admin_users = User.objects.filter(is_staff=True)

            # Get chat rooms that include admin users
            admin_chat_rooms = ChatRoom.objects.filter(
                participants__in=admin_users
            ).distinct()

            original_message = Message.objects.get(
                id=message_id,
                chat_room__in=admin_chat_rooms,
                message_type__in=["text", "image", "file"],
            )

            # Create admin reply in the same chat room
            admin_user = request.user
            reply_message = Message.objects.create(
                chat_room=original_message.chat_room,
                sender=admin_user,
                content=reply,
                message_type="text",
            )

            return Response(
                api_response(
                    message="Reply sent successfully",
                    status=True,
                    data={
                        "original_message_id": str(original_message.id),
                        "reply_message_id": str(reply_message.id),
                        "reply": reply,
                    },
                )
            )
        except Message.DoesNotExist:
            return Response(
                api_response(
                    message="Original message not found", status=False),
                status=404,
            )


class ContactMessageListView(APIView):
    """
    API endpoint for admins to view and manage contact messages
    """

    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        """Check if user is admin"""
        if self.request.method in ["GET", "PUT", "PATCH"]:
            return [IsAuthenticated()]  # Allow authenticated users to view
        return [IsAuthenticated()]

    @swagger_auto_schema(
        operation_summary="List Contact Messages",
        operation_description="""
        **List all contact messages**

        This endpoint allows admins to view contact messages with filtering options.
        """,
        manual_parameters=[
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by status (pending, in_progress, resolved, closed)",
                type=openapi.TYPE_STRING,
                enum=["pending", "in_progress", "resolved", "closed"],
            ),
            openapi.Parameter(
                "is_read",
                openapi.IN_QUERY,
                description="Filter by read status (true/false)",
                type=openapi.TYPE_BOOLEAN,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search in name, email, or message content",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response(
                "Contact messages list", ContactMessageSerializer(many=True)
            ),
            401: "Unauthorized",
        },
    )
    def get(self, request):
        """
        List contact messages with filtering
        """
        from users.models import ContactMessage
        from django.db import models

        queryset = ContactMessage.objects.all()

        # Apply filters
        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        is_read_filter = request.query_params.get("is_read")
        if is_read_filter is not None:
            is_read = is_read_filter.lower() in ("true", "1", "yes")
            queryset = queryset.filter(is_read=is_read)

        search_query = request.query_params.get("search")
        if search_query:
            queryset = queryset.filter(
                models.Q(first_name__icontains=search_query)
                | models.Q(last_name__icontains=search_query)
                | models.Q(email__icontains=search_query)
                | models.Q(message__icontains=search_query)
                | models.Q(company_name__icontains=search_query)
            )

        # Order by creation date (newest first)
        queryset = queryset.order_by("-created_at")

        serializer = ContactMessageSerializer(queryset, many=True)
        return Response(
            api_response(
                message="Contact messages retrieved successfully",
                status=True,
                data=serializer.data,
            )
        )

    # @swagger_auto_schema(
    #     operation_summary="Update Contact Message",
    #     operation_description="""
    #     **Update contact message status**

    #     This endpoint allows admins to update contact message status and response notes.
    #     """,
    #     request_body=ContactMessageAdminSerializer,
    #     responses={
    #         200: openapi.Response("Contact message updated", ContactMessageSerializer),
    #         400: "Bad Request",
    #         404: "Not Found",
    #         401: "Unauthorized",
    #     },
    # )
    # def patch(self, request, message_id=None):
    # """
    # Update a specific contact message (status, notes, etc.)
    # """
    # from users.models import ContactMessage

    # if not message_id:
    #     return Response(
    #         api_response(message="Message ID is required", status=False),
    #         status=400
    #     )

    # try:
    #     message = ContactMessage.objects.get(id=message_id)
    # except ContactMessage.DoesNotExist:
    #     return Response(
    #         api_response(message="Contact message not found", status=False),
    #         status=404
    #     )

    # serializer = ContactMessageAdminSerializer(
    #     message,
    #     data=request.data,
    #     partial=True
    # )

    # if serializer.is_valid():
    #     updated_message = serializer.save()

    #     # Log the update
    #     logger.info(f"Contact message {message_id} updated by {request.user.email}")

    #     return Response(
    #         api_response(
    #             message="Contact message updated successfully",
    #             status=True,
    #             data=ContactMessageSerializer(updated_message).data
    #         )
    #     )

    # return Response(
    #     api_response(
    #         message="Validation failed",
    #         status=False,
    #         errors=serializer.errors
    #     ),
    #     status=400
    # )


class ContactMessageDetailView(APIView):
    """
    API endpoint for admins to view individual contact messages
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Contact Message Details",
        operation_description="""
        **Get detailed contact message information**

        This endpoint allows admins to view detailed information about a specific contact message.
        """,
        responses={
            200: openapi.Response("Contact message details", ContactMessageSerializer),
            404: "Not Found",
            401: "Unauthorized",
        },
    )
    def get(self, request, message_id):
        """
        Get a specific contact message
        """
        from users.models import ContactMessage

        try:
            message = ContactMessage.objects.get(id=message_id)
        except (ContactMessage.DoesNotExist, ValueError):
            return Response(
                api_response(
                    message="Contact message not found", status=False),
                status=404,
            )

        # Mark as read if not already read
        if not message.is_read:
            message.is_read = True
            message.save(update_fields=["is_read", "updated_at"])

        serializer = ContactMessageSerializer(message)
        return Response(
            api_response(
                message="Contact message retrieved successfully",
                status=True,
                data=serializer.data,
            )
        )


class ContactMessageUpdateView(APIView):
    """
    PATCH/PUT /api/v1/admin/contact/messages/<message_id>/update/
    Update a contact message's status, read state, or admin response note.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Update Contact Message",
        operation_description="Update contact message status, read state, and admin response note.",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "status": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["pending", "in_progress", "resolved", "closed"],
                ),
                "is_read": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                "admin_note": openapi.Schema(type=openapi.TYPE_STRING),
                "response_notes": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={
            200: openapi.Response("Contact message updated", ContactMessageSerializer),
            400: "Bad Request",
            404: "Not Found",
            401: "Unauthorized",
        },
    )
    def patch(self, request, message_id):
        return self._update_message(request, message_id)

    @swagger_auto_schema(
        operation_summary="Update Contact Message (PUT)",
        request_body=ContactMessageAdminSerializer,
        responses={
            200: openapi.Response("Contact message updated", ContactMessageSerializer),
            400: "Bad Request",
            404: "Not Found",
        },
    )
    def put(self, request, message_id):
        return self._update_message(request, message_id)

    def _update_message(self, request, message_id):
        from users.models import ContactMessage

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            message = ContactMessage.objects.get(id=message_id)
        except (ContactMessage.DoesNotExist, ValueError):
            return Response(
                api_response(message="Contact message not found", status=False),
                status=http_status.HTTP_404_NOT_FOUND,
            )

        raw_data = request.data
        if (
            isinstance(raw_data, dict)
            and "requestType" in raw_data
            and isinstance(raw_data.get("data"), dict)
        ):
            payload = dict(raw_data["data"])
        elif isinstance(raw_data, dict):
            payload = dict(raw_data)
        else:
            payload = {}

        # Map `admin_note` alias to `response_notes`
        if "admin_note" in payload and "response_notes" not in payload:
            payload["response_notes"] = payload.pop("admin_note")

        serializer = ContactMessageAdminSerializer(
            message,
            data=payload,
            partial=True,
        )
        if not serializer.is_valid():
            return Response(
                api_response(
                    message="Validation failed",
                    status=False,
                    data=serializer.errors,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        updated_message = serializer.save()
        if (
            updated_message.status in ("resolved", "closed")
            and not updated_message.responded_at
        ):
            updated_message.responded_at = timezone.now()
            updated_message.save(update_fields=["responded_at", "updated_at"])

        logger.info(
            f"Contact message {message_id} updated to '{updated_message.status}' by {request.user.email}"
        )

        serialized = ContactMessageSerializer(updated_message).data
        serialized["admin_note"] = updated_message.response_notes
        return Response(
            api_response(
                message="Contact message updated successfully",
                status=True,
                data=serialized,
            ),
            status=http_status.HTTP_200_OK,
        )


class PrimaryUserProfileSummaryView(APIView):
    permission_classes = [IsAdminUser]

    def _get_primary_user(self, user_id):
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return None, Response(
                api_response(message="User not found", status=False), status=404
            )

        if not user.roles.filter(name="primary_user").exists():
            return None, Response(
                api_response(
                    message="User is not a primary user", status=False),
                status=400,
            )

        return user, None

    def _parse_date_range(self, request):
        from django.utils.dateparse import parse_datetime, parse_date

        from_param = request.query_params.get("from")
        to_param = request.query_params.get("to")

        start_dt = None
        end_dt = None

        if from_param:
            start_dt = parse_datetime(from_param)
            if start_dt is None:
                start_date = parse_date(from_param)
                if start_date is not None:
                    start_dt = timezone.make_aware(
                        timezone.datetime.combine(
                            start_date, timezone.datetime.min.time()
                        )
                    )

        if to_param:
            end_dt = parse_datetime(to_param)
            if end_dt is None:
                end_date = parse_date(to_param)
                if end_date is not None:
                    end_dt = timezone.make_aware(
                        timezone.datetime.combine(
                            end_date, timezone.datetime.max.time()
                        )
                    )

        return start_dt, end_dt

    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        start_dt, end_dt = self._parse_date_range(request)

        summary = {
            "user": {
                "id": str(user.id),
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "phone_number": user.phone_number,
                "is_active": user.is_active,
                "is_verified": user.is_verified,
                "date_joined": (
                    user.date_joined.isoformat() if user.date_joined else None
                ),
                "last_login": user.last_login.isoformat() if user.last_login else None,
            },
            "patronage": {},
        }

        # Mechanic patronage
        try:
            from mechanics.models import RepairRequest

            repairs = RepairRequest.objects.filter(customer=user)
            if start_dt:
                repairs = repairs.filter(requested_at__gte=start_dt)
            if end_dt:
                repairs = repairs.filter(requested_at__lte=end_dt)

            summary["patronage"]["mechanic"] = {
                "total": repairs.count(),
                "pending": repairs.filter(status="pending").count(),
                "accepted": repairs.filter(status="accepted").count(),
                "in_progress": repairs.filter(status="in_progress").count(),
                "completed": repairs.filter(status="completed").count(),
                "cancelled": repairs.filter(status="cancelled").count(),
                "last_request_at": (
                    repairs.order_by("-requested_at")
                    .values_list("requested_at", flat=True)
                    .first()
                ),
            }
            if summary["patronage"]["mechanic"]["last_request_at"]:
                summary["patronage"]["mechanic"]["last_request_at"] = summary[
                    "patronage"
                ]["mechanic"]["last_request_at"].isoformat()
        except ImportError:
            summary["patronage"]["mechanic"] = None

        # Courier patronage
        try:
            from couriers.models import DeliveryRequest

            deliveries = DeliveryRequest.objects.filter(customer=user)
            if start_dt:
                deliveries = deliveries.filter(requested_at__gte=start_dt)
            if end_dt:
                deliveries = deliveries.filter(requested_at__lte=end_dt)

            summary["patronage"]["courier"] = {
                "total": deliveries.count(),
                "delivered": deliveries.filter(status="delivered").count(),
                "cancelled": deliveries.filter(status="cancelled").count(),
                "active": deliveries.filter(
                    status__in=["pending", "assigned",
                                "picked_up", "in_transit"]
                ).count(),
                "total_spend": float(
                    deliveries.filter(payment_status="paid")
                    .aggregate(total=Sum("total_fare"))
                    .get("total")
                    or 0
                ),
                "last_requested_at": (
                    deliveries.order_by("-requested_at")
                    .values_list("requested_at", flat=True)
                    .first()
                ),
            }
            if summary["patronage"]["courier"]["last_requested_at"]:
                summary["patronage"]["courier"]["last_requested_at"] = summary[
                    "patronage"
                ]["courier"]["last_requested_at"].isoformat()
        except ImportError:
            summary["patronage"]["courier"] = None

        # Rides patronage
        try:
            from rides.models import Ride

            rides = Ride.objects.filter(customer=user)
            if start_dt:
                rides = rides.filter(requested_at__gte=start_dt)
            if end_dt:
                rides = rides.filter(requested_at__lte=end_dt)

            summary["patronage"]["rides"] = {
                "total": rides.count(),
                "completed": rides.filter(status="completed").count(),
                "cancelled": rides.filter(status="cancelled").count(),
                "active": rides.filter(
                    status__in=["requested", "accepted", "in_progress"]
                ).count(),
                "total_spend": float(
                    rides.filter(status="completed")
                    .aggregate(total=Sum("fare"))
                    .get("total")
                    or 0
                ),
                "last_requested_at": (
                    rides.order_by("-requested_at")
                    .values_list("requested_at", flat=True)
                    .first()
                ),
            }
            if summary["patronage"]["rides"]["last_requested_at"]:
                summary["patronage"]["rides"]["last_requested_at"] = summary[
                    "patronage"
                ]["rides"]["last_requested_at"].isoformat()
        except ImportError:
            summary["patronage"]["rides"] = None

        # Rentals patronage
        try:
            from rentals.models import RentalBooking

            rentals = RentalBooking.objects.filter(customer=user)
            if start_dt:
                rentals = rentals.filter(booked_at__gte=start_dt)
            if end_dt:
                rentals = rentals.filter(booked_at__lte=end_dt)

            summary["patronage"]["rentals"] = {
                "total": rentals.count(),
                "completed": rentals.filter(status="completed").count(),
                "cancelled": rentals.filter(status="cancelled").count(),
                "active": rentals.filter(status__in=["confirmed", "active"]).count(),
                "total_spend": float(
                    rentals.filter(
                        status__in=["confirmed", "active", "completed"])
                    .aggregate(total=Sum("total_amount"))
                    .get("total")
                    or 0
                ),
                "last_booked_at": (
                    rentals.order_by("-booked_at")
                    .values_list("booked_at", flat=True)
                    .first()
                ),
            }
            if summary["patronage"]["rentals"]["last_booked_at"]:
                summary["patronage"]["rentals"]["last_booked_at"] = summary[
                    "patronage"
                ]["rentals"]["last_booked_at"].isoformat()
        except ImportError:
            summary["patronage"]["rentals"] = None

        # Product orders patronage
        try:
            orders = Order.objects.filter(customer=user)
            if start_dt:
                orders = orders.filter(created_at__gte=start_dt)
            if end_dt:
                orders = orders.filter(created_at__lte=end_dt)

            summary["patronage"]["products"] = {
                "total_orders": orders.count(),
                "completed": orders.filter(status="completed").count(),
                "cancelled": orders.filter(status="cancelled").count(),
                "total_spend": float(
                    orders.filter(status__in=["paid", "shipped", "completed"])
                    .aggregate(total=Sum("total_amount"))
                    .get("total")
                    or 0
                ),
                "last_order_at": (
                    orders.order_by("-created_at")
                    .values_list("created_at", flat=True)
                    .first()
                ),
            }
            if summary["patronage"]["products"]["last_order_at"]:
                summary["patronage"]["products"]["last_order_at"] = summary[
                    "patronage"
                ]["products"]["last_order_at"].isoformat()
        except Exception:
            summary["patronage"]["products"] = None

        return Response(
            api_response(
                message="Primary user profile summary retrieved successfully",
                status=True,
                data=summary,
            )
        )


class PrimaryUserProfileTabBaseView(PrimaryUserProfileSummaryView):
    permission_classes = [IsAdminUser]

    def _pagination(self, request):
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        return limit, offset

    def _serialize_user_brief(self, user):
        if user is None:
            return None
        return {
            "id": str(user.id),
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
        }


class PrimaryUserMechanicTabView(PrimaryUserProfileTabBaseView):
    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        from mechanics.models import RepairRequest

        start_dt, end_dt = self._parse_date_range(request)
        limit, offset = self._pagination(request)

        queryset = RepairRequest.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        search = request.query_params.get("search", "")
        if search:
            queryset = queryset.filter(
                Q(vehicle_make__icontains=search)
                | Q(vehicle_model__icontains=search)
                | Q(service_type__icontains=search)
                | Q(problem_description__icontains=search)
                | Q(service_address__icontains=search)
            )

        total_count = queryset.count()
        repairs = (
            queryset.select_related("mechanic", "customer", "mechanic__mechanic_profile")
            .prefetch_related("service_categories")
            .order_by("-requested_at")[offset: offset + limit]
        )

        items = []
        for r in repairs:
            categories_data = []
            try:
                for sc in r.service_categories.all():
                    categories_data.append({"id": sc.id, "name": getattr(sc, "name", str(sc))})
            except Exception:
                pass

            mechanic_data = None
            if r.mechanic:
                mech_profile = getattr(r.mechanic, "mechanic_profile", None)
                mechanic_data = {
                    "id": str(r.mechanic.id),
                    "name": f"{r.mechanic.first_name} {r.mechanic.last_name}".strip() or r.mechanic.email,
                    "email": r.mechanic.email,
                    "phone_number": getattr(r.mechanic, "phone_number", None),
                    "business_name": getattr(mech_profile, "business_name", None),
                    "workshop_address": getattr(mech_profile, "workshop_address", None),
                }

            review_data = None
            try:
                from users.models import MechanicReview
                if r.mechanic and hasattr(r.mechanic, "mechanic_profile"):
                    rev = MechanicReview.objects.filter(
                        mechanic=r.mechanic.mechanic_profile, user=r.customer
                    ).first()
                    if rev:
                        review_data = {
                            "id": str(rev.id),
                            "rating": rev.rating,
                            "comment": rev.comment,
                            "created_at": rev.created_at.isoformat() if rev.created_at else None,
                        }
            except Exception:
                pass

            items.append(
                {
                    "id": str(r.id),
                    "status": r.status,
                    "status_display": r.get_status_display() if hasattr(r, "get_status_display") else r.status,
                    "priority": getattr(r, "priority", "medium"),
                    "service_type": r.service_type,
                    "service_categories": categories_data,
                    "vehicle": {
                        "make": r.vehicle_make,
                        "model": r.vehicle_model,
                        "year": r.vehicle_year,
                        "vin": getattr(r, "vehicle_vin", None),
                        "registration": getattr(r, "vehicle_registration", ""),
                    },
                    "problem_description": getattr(r, "problem_description", ""),
                    "notes": getattr(r, "notes", ""),
                    "service_address": getattr(r, "service_address", ""),
                    "service_latitude": float(r.service_latitude) if getattr(r, "service_latitude", None) else None,
                    "service_longitude": float(r.service_longitude) if getattr(r, "service_longitude", None) else None,
                    "schedule": {
                        "is_scheduled": getattr(r, "schedule", False),
                        "preferred_date": r.preferred_date.isoformat() if getattr(r, "preferred_date", None) else None,
                        "preferred_time_slot": getattr(r, "preferred_time_slot", None),
                    },
                    "costs": {
                        "estimated_cost": float(r.estimated_cost) if r.estimated_cost else None,
                        "actual_cost": float(r.actual_cost) if r.actual_cost else None,
                    },
                    "timeline": {
                        "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                        "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
                        "in_transit_at": r.in_transit_at.isoformat() if getattr(r, "in_transit_at", None) else None,
                        "arrived_at": r.arrived_at.isoformat() if getattr(r, "arrived_at", None) else None,
                        "started_at": r.started_at.isoformat() if getattr(r, "started_at", None) else None,
                        "in_progress_at": r.in_progress_at.isoformat() if getattr(r, "in_progress_at", None) else None,
                        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                        "verify_completed_at": r.verify_completed_at.isoformat() if getattr(r, "verify_completed_at", None) else None,
                        "cancelled_at": r.cancelled_at.isoformat() if getattr(r, "cancelled_at", None) else None,
                        "rejected_at": r.rejected_at.isoformat() if getattr(r, "rejected_at", None) else None,
                    },
                    "cancellation_reason": getattr(r, "cancellation_reason", ""),
                    "mechanic": mechanic_data,
                    "review": review_data,
                }
            )

        all_user_repairs = RepairRequest.objects.filter(customer=user)
        if start_dt:
            all_user_repairs = all_user_repairs.filter(requested_at__gte=start_dt)
        if end_dt:
            all_user_repairs = all_user_repairs.filter(requested_at__lte=end_dt)

        summary = {
            "total_attempted": all_user_repairs.count(),
            "completed": all_user_repairs.filter(status="completed").count(),
            "in_progress": all_user_repairs.filter(status="in_progress").count(),
            "accepted": all_user_repairs.filter(status="accepted").count(),
            "pending": all_user_repairs.filter(status="pending").count(),
            "in_transit": all_user_repairs.filter(status="in_transit").count(),
            "arrived": all_user_repairs.filter(status="arrived").count(),
            "verify_completed": all_user_repairs.filter(status="verify_completed").count(),
            "cancelled": all_user_repairs.filter(status="cancelled").count(),
            "rejected": all_user_repairs.filter(status="rejected").count(),
            "total_spent": float(
                all_user_repairs.filter(status="completed").aggregate(total=Sum("actual_cost")).get("total") or 0
            ),
        }

        return Response(
            api_response(
                message="Primary user mechanic activities retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "repairs": items,
                },
            )
        )


class PrimaryUserCourierTabView(PrimaryUserProfileTabBaseView):
    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        from couriers.models import DeliveryRequest

        start_dt, end_dt = self._parse_date_range(request)
        limit, offset = self._pagination(request)

        queryset = DeliveryRequest.objects.filter(customer=user).select_related(
            "driver", "customer"
        )
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        total_count = queryset.count()
        deliveries = queryset.order_by("-requested_at")[offset: offset + limit]

        items = []
        for d in deliveries:
            items.append(
                {
                    "id": str(d.id),
                    "status": d.status,
                    "payment_status": d.payment_status,
                    "payment_method": d.payment_method,
                    "total_fare": float(d.total_fare) if d.total_fare else 0,
                    "requested_at": (
                        d.requested_at.isoformat() if d.requested_at else None
                    ),
                    "assigned_at": d.assigned_at.isoformat() if d.assigned_at else None,
                    "delivered_at": (
                        d.delivered_at.isoformat() if d.delivered_at else None
                    ),
                    "pickup_address": d.pickup_address,
                    "delivery_address": d.delivery_address,
                    "driver": self._serialize_user_brief(d.driver),
                }
            )

        return Response(
            api_response(
                message="Primary user courier activities retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "deliveries": items,
                },
            )
        )


class PrimaryUserRidesTabView(PrimaryUserProfileTabBaseView):
    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        from rides.models import Ride

        start_dt, end_dt = self._parse_date_range(request)
        limit, offset = self._pagination(request)

        queryset = Ride.objects.filter(customer=user).select_related(
            "driver", "customer"
        )
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        total_count = queryset.count()
        rides = queryset.order_by("-requested_at")[offset: offset + limit]

        items = []
        for r in rides:
            items.append(
                {
                    "id": str(r.id),
                    "status": r.status,
                    "fare": float(r.fare) if r.fare else 0,
                    "requested_at": (
                        r.requested_at.isoformat() if r.requested_at else None
                    ),
                    "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
                    "started_at": r.started_at.isoformat() if r.started_at else None,
                    "completed_at": (
                        r.completed_at.isoformat() if r.completed_at else None
                    ),
                    "pickup_address": r.pickup_address,
                    "dropoff_address": r.dropoff_address,
                    "driver": self._serialize_user_brief(r.driver),
                }
            )

        return Response(
            api_response(
                message="Primary user ride activities retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "rides": items,
                },
            )
        )


class PrimaryUserRentalsTabView(PrimaryUserProfileTabBaseView):
    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        from rentals.models import RentalBooking

        start_dt, end_dt = self._parse_date_range(request)
        limit, offset = self._pagination(request)

        queryset = RentalBooking.objects.filter(customer=user).select_related(
            "customer", "product"
        )
        if start_dt:
            queryset = queryset.filter(booked_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(booked_at__lte=end_dt)

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        total_count = queryset.count()
        rentals = queryset.order_by("-booked_at")[offset: offset + limit]

        items = []
        for rb in rentals:
            product = rb.product
            items.append(
                {
                    "id": str(rb.id),
                    "status": rb.status,
                    "booking_reference": rb.booking_reference,
                    "start_date": rb.start_date.isoformat() if rb.start_date else None,
                    "end_date": rb.end_date.isoformat() if rb.end_date else None,
                    "daily_rate": float(rb.daily_rate) if rb.daily_rate else None,
                    "total_amount": float(rb.total_amount) if rb.total_amount else None,
                    "booked_at": rb.booked_at.isoformat() if rb.booked_at else None,
                    "product": {
                        "id": str(product.id) if product else None,
                        "name": product.name if product else None,
                    },
                }
            )

        return Response(
            api_response(
                message="Primary user rental activities retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "rentals": items,
                },
            )
        )


class PrimaryUserProductsTabView(PrimaryUserProfileTabBaseView):
    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        start_dt, end_dt = self._parse_date_range(request)
        limit, offset = self._pagination(request)

        queryset = Order.objects.filter(customer=user)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        search = request.query_params.get("search", "")
        if search:
            queryset = queryset.filter(
                Q(payment_reference__icontains=search)
                | Q(items__product__name__icontains=search)
            )

        total_count = queryset.distinct().count()
        orders = (
            queryset.distinct()
            .prefetch_related(
                "items__product__category",
                "items__product__make",
                "items__product__model",
                "items__product__merchant__merchant_profile",
                "items__product__images",
            )
            .order_by("-created_at")[offset: offset + limit]
        )

        items = []
        for o in orders:
            order_items = []
            for item in o.items.all():
                prod = item.product
                image_url = None
                if prod and prod.images.exists():
                    first_img = prod.images.first()
                    if first_img and first_img.image:
                        try:
                            image_url = request.build_absolute_uri(first_img.image.url)
                        except Exception:
                            image_url = str(first_img.image.url)

                merchant_data = None
                if prod and prod.merchant:
                    merch_prof = getattr(prod.merchant, "merchant_profile", None)
                    merchant_data = {
                        "id": str(prod.merchant.id),
                        "name": f"{prod.merchant.first_name} {prod.merchant.last_name}".strip() or prod.merchant.email,
                        "business_name": getattr(merch_prof, "business_name", None),
                        "email": prod.merchant.email,
                    }

                order_items.append({
                    "id": item.id,
                    "quantity": item.quantity,
                    "unit_price": float(item.price) if item.price else 0,
                    "subtotal": float(item.price * item.quantity) if item.price else 0,
                    "product": {
                        "id": str(prod.id) if prod else None,
                        "name": prod.name if prod else None,
                        "description": getattr(prod, "description", "") if prod else "",
                        "category": prod.category.name if prod and prod.category else None,
                        "price": float(prod.price) if prod and hasattr(prod, "price") and prod.price else None,
                        "condition": getattr(prod, "condition", None) if prod else None,
                        "body_type": getattr(prod, "body_type", None) if prod else None,
                        "mileage": getattr(prod, "mileage", None) if prod else None,
                        "vin": getattr(prod, "vin", None) if prod else None,
                        "year": getattr(prod, "year", None) if prod else None,
                        "make": prod.make.name if prod and hasattr(prod, "make") and prod.make else None,
                        "model": prod.model.name if prod and hasattr(prod, "model") and prod.model else None,
                        "image": image_url,
                        "merchant": merchant_data,
                    } if prod else None,
                })

            items.append(
                {
                    "id": str(o.id),
                    "status": o.status,
                    "status_display": o.get_status_display() if hasattr(o, "get_status_display") else o.status,
                    "payment_status": o.payment_status,
                    "payment_method": o.payment_method,
                    "payment_reference": o.payment_reference,
                    "total_amount": float(o.total_amount) if o.total_amount else 0,
                    "items_count": len(order_items),
                    "items": order_items,
                    "timeline": {
                        "created_at": o.created_at.isoformat() if o.created_at else None,
                        "paid_at": o.paid_at.isoformat() if o.paid_at else None,
                        "shipped_at": o.shipped_at.isoformat() if o.shipped_at else None,
                        "completed_at": o.completed_at.isoformat() if o.completed_at else None,
                        "cancelled_at": o.cancelled_at.isoformat() if o.cancelled_at else None,
                        "updated_at": o.updated_at.isoformat() if o.updated_at else None,
                    },
                }
            )

        all_user_orders = Order.objects.filter(customer=user)
        if start_dt:
            all_user_orders = all_user_orders.filter(created_at__gte=start_dt)
        if end_dt:
            all_user_orders = all_user_orders.filter(created_at__lte=end_dt)

        total_spend_val = (
            all_user_orders.filter(status__in=["paid", "shipped", "completed"])
            .aggregate(total=Sum("total_amount"))
            .get("total")
            or 0
        )

        items_count_val = (
            OrderItem.objects.filter(order__customer=user)
            .aggregate(total=Sum("quantity"))
            .get("total")
            or 0
        )

        summary = {
            "total_orders": all_user_orders.count(),
            "total_items_purchased": int(items_count_val),
            "completed": all_user_orders.filter(status="completed").count(),
            "paid": all_user_orders.filter(status="paid").count(),
            "shipped": all_user_orders.filter(status="shipped").count(),
            "pending": all_user_orders.filter(status="pending").count(),
            "cancelled": all_user_orders.filter(status="cancelled").count(),
            "total_spent": float(total_spend_val),
        }

        return Response(
            api_response(
                message="Primary user product activities retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    "orders": items,
                },
            )
        )


class PrimaryUserActivityLogTabView(PrimaryUserProfileTabBaseView):
    def get(self, request, user_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user, error_response = self._get_primary_user(user_id)
        if error_response is not None:
            return error_response

        from users.models import UserActivityLog

        start_dt, end_dt = self._parse_date_range(request)
        limit, offset = self._pagination(request)

        queryset = UserActivityLog.objects.filter(user=user)
        if start_dt:
            queryset = queryset.filter(timestamp__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(timestamp__lte=end_dt)

        action_filter = request.query_params.get("action")
        category_filter = request.query_params.get("category")
        severity_filter = request.query_params.get("severity")

        if action_filter:
            queryset = queryset.filter(action__icontains=action_filter)
        if category_filter:
            queryset = queryset.filter(category__icontains=category_filter)
        if severity_filter:
            queryset = queryset.filter(severity__iexact=severity_filter)

        total_count = queryset.count()
        logs = queryset.order_by("-timestamp")[offset: offset + limit]

        items = []
        for log in logs:
            items.append(
                {
                    "id": str(log.id),
                    "action": log.action,
                    "category": log.category,
                    "severity": log.severity,
                    "success": log.success,
                    "description": log.description,
                    "object_type": log.object_type,
                    "object_id": log.object_id,
                    "request_method": log.request_method,
                    "request_path": log.request_path,
                    "response_status": log.response_status,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                    "metadata": log.metadata,
                }
            )

        return Response(
            api_response(
                message="Primary user activity logs retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "activity_logs": items,
                },
            )
        )


class EmailSubscriptionListView(APIView):
    """API endpoint for admins to view email subscribers"""

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="List Email Subscribers",
        operation_description="""
        **List all email subscribers**

        This endpoint allows admins to view email subscriptions with optional filtering.
        """,
        manual_parameters=[
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by status (active, unsubscribed)",
                type=openapi.TYPE_STRING,
                enum=["active", "unsubscribed"],
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search by email, first name, or last name",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response(
                "Subscribers list", EmailSubscriptionSerializer(many=True)
            ),
            401: "Unauthorized",
        },
    )
    def get(self, request):
        from users.models import EmailSubscription

        queryset = EmailSubscription.objects.all()

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        search_query = request.query_params.get("search")
        if search_query:
            queryset = queryset.filter(
                models.Q(email__icontains=search_query)
                | models.Q(first_name__icontains=search_query)
                | models.Q(last_name__icontains=search_query)
            )

        queryset = queryset.order_by("-subscribed_at")
        serializer = EmailSubscriptionSerializer(queryset, many=True)

        return Response(
            api_response(
                message="Subscribers retrieved successfully",
                status=True,
                data=serializer.data,
            )
        )

        # @swagger_auto_schema(
        #     operation_summary="Update Contact Message",
        #     operation_description="""
        #     **Update contact message details**

        #     This endpoint allows admins to update contact message status, response notes, etc.
        #     """,
        #     request_body=ContactMessageAdminSerializer,
        #     responses={
        #         200: openapi.Response("Contact message updated", ContactMessageSerializer),
        #         400: "Bad Request",
        #         404: "Not Found",
        #         401: "Unauthorized",
        #     },
        # )
        # def put(self, request, message_id):
        # """
        # Update a contact message
        # """
        # from users.models import ContactMessage

        # try:
        #     message = ContactMessage.objects.get(id=message_id)
        # except ContactMessage.DoesNotExist:
        #     return Response(
        #         api_response(
        #             message="Contact message not found", status=False),
        #         status=404,
        #     )

        # serializer = ContactMessageAdminSerializer(message, data=request.data)

        # if serializer.is_valid():
        #     updated_message = serializer.save()

        #     # Log the update
        #     logger.info(
        #         f"Contact message {message_id} updated by {request.user.email}")

        #     return Response(
        #         api_response(
        #             message="Contact message updated successfully",
        #             status=True,
        #             data=ContactMessageSerializer(updated_message).data,
        #         )
        #     )

        # return Response(
        #     api_response(
        #         message="Validation failed", status=False, errors=serializer.errors
        #     ),
        #     status=400,
        # )


class BaseProviderDetailView(APIView):
    """
    Base view for admin provider detail endpoints (Merchant, Mechanic, Driver).
    Provides common pagination and date filtering helpers.
    """
    permission_classes = [IsAdminUser]

    def _pagination(self, request):
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        return limit, offset

    def _parse_date_range(self, request):
        from django.utils import timezone
        from datetime import datetime

        start_dt = None
        end_dt = None

        start_date_str = request.query_params.get("from")
        end_date_str = request.query_params.get("to")

        if start_date_str:
            try:
                start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
                start_dt = timezone.make_aware(
                    datetime.combine(start_date, datetime.min.time())
                )
            except ValueError:
                pass

        if end_date_str:
            try:
                end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
                end_dt = timezone.make_aware(
                    datetime.combine(end_date, datetime.max.time())
                )
            except ValueError:
                pass

        return start_dt, end_dt


class MerchantProviderDetailView(BaseProviderDetailView):
    """
    Admin detailed view for merchant providers.
    Shows profile, KPIs, and provider activities.
    """

    @swagger_auto_schema(
        operation_summary="Get Merchant Provider Details",
        operation_description="""
        Retrieve detailed information about a merchant provider including profile, KPIs, and activities.
        """,
        manual_parameters=[
            openapi.Parameter(
                "activity",
                openapi.IN_QUERY,
                description="Type of activity to return: orders, products, reviews, activity_logs",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "from",
                openapi.IN_QUERY,
                description="Start date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "to",
                openapi.IN_QUERY,
                description="End date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response("Merchant provider details"),
            400: "Bad Request",
            404: "Not Found",
        },
    )
    def get(self, request, user_id):
        from uuid import UUID
        from users.models import User, MerchantProfile
        from products.models import Product, Order, ProductReview
        from users.serializers import MerchantProfileSerializer
        from django.db.models import Sum, Avg

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                api_response(message="User not found", status=False),
                status=404,
            )

        if not user.roles.filter(name="merchant").exists():
            return Response(
                api_response(message="User is not a merchant", status=False),
                status=400,
            )

        profile = getattr(user, "merchant_profile", None)
        if not profile:
            return Response(
                api_response(message="Merchant profile not found", status=False),
                status=404,
            )

        # Compute KPIs
        kpis = self._compute_merchant_kpis(user)

        # Get activity
        activity = request.query_params.get("activity")
        if not activity:
            return Response(
                api_response(message="activity query param is required", status=False),
                status=400,
            )

        activities_data = self._get_merchant_activities(user, activity, request)

        # Serialize profile
        profile_serializer = MerchantProfileSerializer(
            profile, context={"request": request}
        )

        return Response(
            api_response(
                message="Merchant provider details retrieved successfully",
                status=True,
                data={
                    "profile": profile_serializer.data,
                    "kpis": kpis,
                    "activities": activities_data,
                },
            )
        )

    def _compute_merchant_kpis(self, user):
        from products.models import Product, Order, ProductReview
        from django.db.models import Sum, Avg

        # Total products
        total_products = Product.objects.filter(merchant=user).count()

        # Total orders (distinct orders containing merchant's products)
        total_orders = (
            Order.objects.filter(items__product__merchant=user).distinct().count()
        )

        # Total sales
        total_sales = (
            Order.objects.filter(
                items__product__merchant=user,
                status__in=["paid", "shipped", "completed"],
            )
            .distinct()
            .aggregate(total=Sum("total_amount"))["total"]
            or 0
        )

        # Average rating
        avg_rating = (
            ProductReview.objects.filter(product__merchant=user).aggregate(
                avg=Avg("rating")
            )["avg"]
            or 0
        )

        # Last order date
        last_order = (
            Order.objects.filter(items__product__merchant=user)
            .order_by("-created_at")
            .first()
        )
        last_order_date = (
            last_order.created_at.isoformat() if last_order else None
        )

        return {
            "total_products": total_products,
            "total_orders": total_orders,
            "total_sales": float(total_sales),
            "avg_rating": float(avg_rating),
            "last_order_date": last_order_date,
        }

    def _get_merchant_activities(self, user, activity, request):
        if activity == "orders":
            return self._get_merchant_orders(user, request)
        elif activity == "products":
            return self._get_merchant_products(user, request)
        elif activity == "reviews":
            return self._get_merchant_reviews(user, request)
        elif activity == "activity_logs":
            return self._get_merchant_activity_logs(user, request)
        else:
            return {"error": "Invalid activity type"}

    def _get_merchant_orders(self, user, request):
        from products.models import Order
        from django.db.models import Sum

        queryset = Order.objects.filter(
            items__product__merchant=user
        ).distinct()

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        orders = queryset.order_by("-created_at")[offset : offset + limit]

        orders_data = []
        for order in orders:
            orders_data.append(
                {
                    "id": str(order.id),
                    "customer": {
                        "id": str(order.customer.id),
                        "name": f"{order.customer.first_name} {order.customer.last_name}".strip() or order.customer.email,
                        "email": order.customer.email,
                    },
                    "total_amount": float(order.total_amount),
                    "status": order.status,
                    "created_at": order.created_at.isoformat(),
                }
            )

        return {
            "type": "orders",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "orders": orders_data,
        }

    def _get_merchant_products(self, user, request):
        from products.models import Product

        queryset = Product.objects.filter(merchant=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        products = queryset.order_by("-created_at")[offset : offset + limit]

        products_data = []
        for product in products:
            products_data.append(
                {
                    "id": str(product.id),
                    "name": product.name,
                    "price": float(product.price),
                    "is_active": product.is_active,
                    "created_at": product.created_at.isoformat(),
                }
            )

        return {
            "type": "products",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "products": products_data,
        }

    def _get_merchant_reviews(self, user, request):
        from products.models import ProductReview

        queryset = ProductReview.objects.filter(product__merchant=user).select_related("user", "product")

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        reviews = queryset.order_by("-created_at")[offset: offset + limit]

        reviews_data = []
        for review in reviews:
            customer_user = review.user
            customer_name = f"{customer_user.first_name} {customer_user.last_name}".strip() or customer_user.email
            reviews_data.append(
                {
                    "id": str(review.id),
                    "customer": {
                        "id": str(customer_user.id),
                        "name": customer_name,
                        "email": customer_user.email,
                    },
                    "product": {
                        "id": str(review.product.id),
                        "name": review.product.name,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "created_at": review.created_at.isoformat(),
                }
            )

        return {
            "type": "reviews",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "reviews": reviews_data,
        }

    def _get_merchant_activity_logs(self, user, request):
        from users.models import UserActivityLog

        queryset = UserActivityLog.objects.filter(user=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(timestamp__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(timestamp__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        logs = queryset.order_by("-timestamp")[offset: offset + limit]

        logs_data = []
        for log in logs:
            logs_data.append(
                {
                    "id": str(log.id),
                    "action": log.action,
                    "category": log.category,
                    "severity": log.severity,
                    "success": log.success,
                    "description": log.description,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                }
            )

        return {
            "type": "activity_logs",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "activity_logs": logs_data,
        }


class MechanicProviderDetailView(BaseProviderDetailView):
    """
    Admin detailed view for mechanic providers.
    Shows profile, KPIs, and provider activities.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Mechanic Provider Details",
        operation_description="""
        Retrieve detailed information about a mechanic provider including profile, KPIs, and activities.
        """,
        manual_parameters=[
            openapi.Parameter(
                "activity",
                openapi.IN_QUERY,
                description="Type of activity to return: repairs, reviews, expertise, activity_logs",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "from",
                openapi.IN_QUERY,
                description="Start date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "to",
                openapi.IN_QUERY,
                description="End date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response("Mechanic provider details"),
            400: "Bad Request",
            404: "Not Found",
        },
    )
    def get(self, request, user_id):
        from users.models import User, MechanicProfile, MechanicReview
        from users.serializers import MechanicProfileSerializer
        from django.db.models import Sum, Avg

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                api_response(message="User not found", status=False),
                status=404,
            )

        if not user.roles.filter(name="mechanic").exists():
            return Response(
                api_response(message="User is not a mechanic", status=False),
                status=400,
            )

        profile = getattr(user, "mechanic_profile", None)
        if not profile:
            return Response(
                api_response(message="Mechanic profile not found", status=False),
                status=404,
            )

        # Compute KPIs
        kpis = self._compute_mechanic_kpis(user)

        # Get activity
        activity = request.query_params.get("activity")
        if not activity:
            return Response(
                api_response(message="activity query param is required", status=False),
                status=400,
            )

        activities_data = self._get_mechanic_activities(user, activity, request)

        # Serialize profile
        profile_serializer = MechanicProfileSerializer(
            profile, context={"request": request}
        )

        return Response(
            api_response(
                message="Mechanic provider details retrieved successfully",
                status=True,
                data={
                    "profile": profile_serializer.data,
                    "kpis": kpis,
                    "activities": activities_data,
                },
            )
        )

    def _compute_mechanic_kpis(self, user):
        from mechanics.models import RepairRequest
        from users.models import MechanicReview
        from django.db.models import Sum, Avg

        # Total repairs
        repairs = RepairRequest.objects.filter(mechanic=user)
        total_repairs = repairs.count()

        # Total earnings
        total_earnings = (
            repairs.filter(status="completed").aggregate(
                total=Sum("actual_cost")
            )["total"]
            or 0
        )

        # Average rating
        avg_rating = (
            MechanicReview.objects.filter(mechanic__user=user).aggregate(
                avg=Avg("rating")
            )["avg"]
            or 0
        )

        # Completion rate
        completed_repairs = repairs.filter(status="completed").count()
        completion_rate = (
            (completed_repairs / total_repairs * 100) if total_repairs > 0 else 0
        )

        # Last repair date
        last_repair = repairs.order_by("-requested_at").first()
        last_repair_date = (
            last_repair.requested_at.isoformat() if last_repair else None
        )

        return {
            "total_repairs": total_repairs,
            "total_earnings": float(total_earnings),
            "avg_rating": float(avg_rating),
            "completion_rate": float(completion_rate),
            "last_repair_date": last_repair_date,
        }

    def _get_mechanic_activities(self, user, activity, request):
        if activity == "repairs":
            return self._get_mechanic_repairs(user, request)
        elif activity == "reviews":
            return self._get_mechanic_reviews(user, request)
        elif activity == "expertise":
            return self._get_mechanic_expertise(user, request)
        elif activity == "activity_logs":
            return self._get_mechanic_activity_logs(user, request)
        else:
            return {"error": "Invalid activity type"}

    def _get_mechanic_repairs(self, user, request):
        from mechanics.models import RepairRequest

        queryset = RepairRequest.objects.filter(mechanic=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        repairs = queryset.order_by("-requested_at")[offset: offset + limit]

        repairs_data = []
        for repair in repairs:
            repairs_data.append(
                {
                    "id": str(repair.id),
                    "customer": {
                        "id": str(repair.customer.id),
                        "name": f"{repair.customer.first_name} {repair.customer.last_name}".strip() or repair.customer.email,
                    },
                    "vehicle_make": repair.vehicle_make,
                    "vehicle_model": repair.vehicle_model,
                    "problem_description": repair.problem_description,
                    "status": repair.status,
                    "estimated_cost": float(repair.estimated_cost) if repair.estimated_cost else None,
                    "actual_cost": float(repair.actual_cost) if repair.actual_cost else None,
                    "requested_at": repair.requested_at.isoformat(),
                    "completed_at": repair.completed_at.isoformat() if repair.completed_at else None,
                }
            )

        return {
            "type": "repairs",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "repairs": repairs_data,
        }

    def _get_mechanic_reviews(self, user, request):
        from users.models import MechanicReview

        queryset = MechanicReview.objects.filter(mechanic__user=user).select_related("user")

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        reviews = queryset.order_by("-created_at")[offset: offset + limit]

        reviews_data = []
        for review in reviews:
            customer_user = review.user
            customer_name = f"{customer_user.first_name} {customer_user.last_name}".strip() or customer_user.email
            reviews_data.append(
                {
                    "id": str(review.id),
                    "customer": {
                        "id": str(customer_user.id),
                        "name": customer_name,
                        "email": customer_user.email,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "created_at": review.created_at.isoformat(),
                }
            )

        return {
            "type": "reviews",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "reviews": reviews_data,
        }

    def _get_mechanic_expertise(self, user, request):
        # Return mechanic's bio as expertise
        profile = getattr(user, "mechanic_profile", None)
        expertise = profile.bio if profile and profile.bio else "No expertise information available."

        return {
            "type": "expertise",
            "expertise": expertise,
        }

    def _get_mechanic_activity_logs(self, user, request):
        from users.models import UserActivityLog

        queryset = UserActivityLog.objects.filter(user=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(timestamp__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(timestamp__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        logs = queryset.order_by("-timestamp")[offset: offset + limit]

        logs_data = []
        for log in logs:
            logs_data.append(
                {
                    "id": str(log.id),
                    "action": log.action,
                    "category": log.category,
                    "severity": log.severity,
                    "success": log.success,
                    "description": log.description,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                }
            )

        return {
            "type": "activity_logs",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "activity_logs": logs_data,
        }


class DriverProviderDetailView(BaseProviderDetailView):
    """
    Admin detailed view for driver providers.
    Shows profile, KPIs, and provider activities.
    """

    @swagger_auto_schema(
        operation_summary="Get Driver Provider Details",
        operation_description="""
        Retrieve detailed information about a driver provider including profile, KPIs, and activities.
        """,
        manual_parameters=[
            openapi.Parameter(
                "activity",
                openapi.IN_QUERY,
                description="Type of activity to return: rides, deliveries, reviews, activity_logs",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "from",
                openapi.IN_QUERY,
                description="Start date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "to",
                openapi.IN_QUERY,
                description="End date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response("Driver provider details"),
            400: "Bad Request",
            404: "Not Found",
        },
    )
    def get(self, request, user_id):
        from users.models import User, DriverProfile, DriverReview
        from users.serializers import DriverProfileSerializer
        from django.db.models import Sum, Avg

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                api_response(message="User not found", status=False),
                status=404,
            )

        if not (user.roles.filter(name="driver").exists() or user.roles.filter(name="rider").exists()):
            return Response(
                api_response(message="User is not a driver or rider", status=False),
                status=400,
            )

        profile = getattr(user, "driver_profile", None)
        if not profile:
            return Response(
                api_response(message="Driver profile not found", status=False),
                status=404,
            )

        # Compute KPIs
        kpis = self._compute_driver_kpis(user)

        # Get activity
        activity = request.query_params.get("activity")
        if not activity:
            return Response(
                api_response(message="activity query param is required", status=False),
                status=400,
            )

        activities_data = self._get_driver_activities(user, activity, request)

        # Serialize profile
        profile_serializer = DriverProfileSerializer(
            profile, context={"request": request}
        )

        return Response(
            api_response(
                message="Driver provider details retrieved successfully",
                status=True,
                data={
                    "profile": profile_serializer.data,
                    "kpis": kpis,
                    "activities": activities_data,
                },
            )
        )

    def _compute_driver_kpis(self, user):
        from rides.models import Ride
        from couriers.models import DeliveryRequest
        from users.models import DriverReview
        from django.db.models import Sum, Avg

        # Total rides
        rides = Ride.objects.filter(driver=user)
        total_rides = rides.count()

        # Total deliveries
        deliveries = DeliveryRequest.objects.filter(driver=user)
        total_deliveries = deliveries.count()

        # Total earnings
        total_earnings_rides = (
            rides.filter(status="completed").aggregate(
                total=Sum("fare")
            )["total"]
            or 0
        )
        total_earnings_deliveries = (
            deliveries.filter(status="delivered").aggregate(
                total=Sum("total_fare")
            )["total"]
            or 0
        )
        total_earnings = total_earnings_rides + total_earnings_deliveries

        # Average rating
        avg_rating = (
            DriverReview.objects.filter(driver__user=user).aggregate(
                avg=Avg("rating")
            )["avg"]
            or 0
        )

        # Completion rate
        completed_rides = rides.filter(status="completed").count()
        delivered_deliveries = deliveries.filter(status="delivered").count()
        total_activities = total_rides + total_deliveries
        completed_activities = completed_rides + delivered_deliveries
        completion_rate = (
            (completed_activities / total_activities * 100) if total_activities > 0 else 0
        )

        # Last activity date
        last_ride = rides.order_by("-requested_at").first()
        last_delivery = deliveries.order_by("-requested_at").first()
        last_activity_date = None
        if last_ride and last_delivery:
            last_activity_date = max(last_ride.requested_at, last_delivery.requested_at)
        elif last_ride:
            last_activity_date = last_ride.requested_at
        elif last_delivery:
            last_activity_date = last_delivery.requested_at
        last_activity_date = (
            last_activity_date.isoformat() if last_activity_date else None
        )

        return {
            "total_rides": total_rides,
            "total_deliveries": total_deliveries,
            "total_earnings": float(total_earnings),
            "avg_rating": float(avg_rating),
            "completion_rate": float(completion_rate),
            "last_activity_date": last_activity_date,
        }

    def _get_driver_activities(self, user, activity, request):
        if activity == "rides":
            return self._get_driver_rides(user, request)
        elif activity == "deliveries":
            return self._get_driver_deliveries(user, request)
        elif activity == "reviews":
            return self._get_driver_reviews(user, request)
        elif activity == "activity_logs":
            return self._get_driver_activity_logs(user, request)
        else:
            return {"error": "Invalid activity type"}

    def _get_driver_rides(self, user, request):
        from rides.models import Ride

        queryset = Ride.objects.filter(driver=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        rides = queryset.order_by("-requested_at")[offset: offset + limit]

        rides_data = []
        for ride in rides:
            rides_data.append(
                {
                    "id": str(ride.id),
                    "customer": {
                        "id": str(ride.customer.id),
                        "name": f"{ride.customer.first_name} {ride.customer.last_name}".strip() or ride.customer.email,
                    },
                    "fare": float(ride.fare) if ride.fare else 0,
                    "status": ride.status,
                    "pickup_address": ride.pickup_address,
                    "dropoff_address": ride.dropoff_address,
                    "requested_at": ride.requested_at.isoformat(),
                    "completed_at": ride.completed_at.isoformat() if ride.completed_at else None,
                }
            )

        return {
            "type": "rides",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "rides": rides_data,
        }

    def _get_driver_deliveries(self, user, request):
        from couriers.models import DeliveryRequest

        queryset = DeliveryRequest.objects.filter(driver=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(requested_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(requested_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        deliveries = queryset.order_by("-requested_at")[offset: offset + limit]

        deliveries_data = []
        for delivery in deliveries:
            deliveries_data.append(
                {
                    "id": str(delivery.id),
                    "customer": {
                        "id": str(delivery.customer.id),
                        "name": f"{delivery.customer.first_name} {delivery.customer.last_name}".strip() or delivery.customer.email,
                    },
                    "total_fare": float(delivery.total_fare) if delivery.total_fare else 0,
                    "status": delivery.status,
                    "pickup_address": delivery.pickup_address,
                    "delivery_address": delivery.delivery_address,
                    "requested_at": delivery.requested_at.isoformat(),
                    "delivered_at": delivery.delivered_at.isoformat() if delivery.delivered_at else None,
                }
            )

        return {
            "type": "deliveries",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "deliveries": deliveries_data,
        }

    def _get_driver_reviews(self, user, request):
        from users.models import DriverReview

        queryset = DriverReview.objects.filter(driver__user=user).select_related("user")

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        reviews = queryset.order_by("-created_at")[offset: offset + limit]

        reviews_data = []
        for review in reviews:
            customer_user = review.user
            customer_name = f"{customer_user.first_name} {customer_user.last_name}".strip() or customer_user.email
            reviews_data.append(
                {
                    "id": str(review.id),
                    "customer": {
                        "id": str(customer_user.id),
                        "name": customer_name,
                        "email": customer_user.email,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "created_at": review.created_at.isoformat(),
                }
            )

        return {
            "type": "reviews",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "reviews": reviews_data,
        }

    def _get_driver_activity_logs(self, user, request):
        from users.models import UserActivityLog

        queryset = UserActivityLog.objects.filter(user=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(timestamp__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(timestamp__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        logs = queryset.order_by("-timestamp")[offset: offset + limit]

        logs_data = []
        for log in logs:
            logs_data.append(
                {
                    "id": str(log.id),
                    "action": log.action,
                    "category": log.category,
                    "severity": log.severity,
                    "success": log.success,
                    "description": log.description,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                }
            )

        return {
            "type": "activity_logs",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "activity_logs": logs_data,
        }


class VehicleRentalProviderDetailView(BaseProviderDetailView):
    """
    Admin detailed view for vehicle rental providers.
    Shows profile, KPIs, and provider activities.
    """

    @swagger_auto_schema(
        operation_summary="Get Vehicle Rental Provider Details",
        operation_description="""
        Retrieve detailed information about a vehicle rental provider including profile, KPIs, and activities.
        """,
        manual_parameters=[
            openapi.Parameter(
                "activity",
                openapi.IN_QUERY,
                description="Type of activity to return: bookings, vehicles, reviews, activity_logs",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "from",
                openapi.IN_QUERY,
                description="Start date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "to",
                openapi.IN_QUERY,
                description="End date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response("Vehicle rental provider details"),
            400: "Bad Request",
            404: "Not Found",
        },
    )
    def get(self, request, user_id):
        from users.models import User, VehicleRentalProfile
        from users.serializers import VehicleRentalProfileSerializer

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                api_response(message="User not found", status=False),
                status=404,
            )

        if not (user.roles.filter(name="vehicle_rental").exists() or user.roles.filter(name="rental").exists()):
            return Response(
                api_response(message="User is not a vehicle rental provider", status=False),
                status=400,
            )

        profile = getattr(user, "vehicle_rental_profile", None)
        if not profile:
            return Response(
                api_response(message="Vehicle rental profile not found", status=False),
                status=404,
            )

        # Compute KPIs
        kpis = self._compute_vehicle_rental_kpis(user)

        # Get activity
        activity = request.query_params.get("activity")
        if not activity:
            return Response(
                api_response(message="activity query param is required", status=False),
                status=400,
            )

        activities_data = self._get_vehicle_rental_activities(user, activity, request)

        # Serialize profile
        profile_serializer = VehicleRentalProfileSerializer(
            profile, context={"request": request}
        )

        return Response(
            api_response(
                message="Vehicle rental provider details retrieved successfully",
                status=True,
                data={
                    "profile": profile_serializer.data,
                    "kpis": kpis,
                    "activities": activities_data,
                },
            )
        )

    def _compute_vehicle_rental_kpis(self, user):
        from products.models import Product
        from rentals.models import RentalBooking, RentalReview
        from django.db.models import Sum, Avg

        # Total rental vehicles
        total_vehicles = Product.objects.filter(merchant=user, is_rental=True).count()

        # Bookings for merchant's rental vehicles
        bookings = RentalBooking.objects.filter(product__merchant=user)
        total_bookings = bookings.count()

        # Active rentals
        active_rentals = bookings.filter(status__in=["active", "confirmed"]).count()

        # Completed rentals
        completed_rentals = bookings.filter(status="completed").count()

        # Total earnings
        total_earnings = (
            bookings.filter(status="completed").aggregate(
                total=Sum("total_amount")
            )["total"]
            or 0
        )

        # Average rating
        avg_rating = (
            RentalReview.objects.filter(rental__product__merchant=user).aggregate(
                avg=Avg("rating")
            )["avg"]
            or 0
        )

        # Last booking date
        last_booking = bookings.order_by("-booked_at").first()
        last_booking_date = (
            last_booking.booked_at.isoformat() if last_booking else None
        )

        return {
            "total_vehicles": total_vehicles,
            "total_bookings": total_bookings,
            "active_rentals": active_rentals,
            "completed_rentals": completed_rentals,
            "total_earnings": float(total_earnings),
            "avg_rating": float(avg_rating),
            "last_booking_date": last_booking_date,
        }

    def _get_vehicle_rental_activities(self, user, activity, request):
        if activity == "bookings":
            return self._get_rental_bookings(user, request)
        elif activity == "vehicles":
            return self._get_rental_vehicles(user, request)
        elif activity == "reviews":
            return self._get_rental_reviews(user, request)
        elif activity == "activity_logs":
            return self._get_rental_activity_logs(user, request)
        else:
            return {"error": "Invalid activity type"}

    def _get_rental_bookings(self, user, request):
        from rentals.models import RentalBooking

        queryset = RentalBooking.objects.filter(
            product__merchant=user
        ).select_related("customer", "product")

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(booked_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(booked_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        bookings = queryset.order_by("-booked_at")[offset : offset + limit]

        bookings_data = []
        for booking in bookings:
            customer_user = booking.customer
            customer_name = f"{customer_user.first_name} {customer_user.last_name}".strip() or customer_user.email
            bookings_data.append(
                {
                    "id": str(booking.id),
                    "booking_reference": booking.booking_reference,
                    "customer": {
                        "id": str(customer_user.id),
                        "name": customer_name,
                        "email": customer_user.email,
                    },
                    "product": {
                        "id": str(booking.product.id),
                        "name": booking.product.name,
                    },
                    "start_date": booking.start_date.isoformat() if booking.start_date else None,
                    "end_date": booking.end_date.isoformat() if booking.end_date else None,
                    "daily_rate": float(booking.daily_rate) if booking.daily_rate else 0,
                    "total_amount": float(booking.total_amount) if booking.total_amount else 0,
                    "status": booking.status,
                    "booked_at": booking.booked_at.isoformat() if booking.booked_at else None,
                }
            )

        return {
            "type": "bookings",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "bookings": bookings_data,
        }

    def _get_rental_vehicles(self, user, request):
        from products.models import Product

        queryset = Product.objects.filter(merchant=user, is_rental=True)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        products = queryset.order_by("-created_at")[offset : offset + limit]

        vehicles_data = []
        for product in products:
            vehicles_data.append(
                {
                    "id": str(product.id),
                    "name": product.name,
                    "price": float(product.price),
                    "availability": product.availability,
                    "is_active": product.is_active,
                    "views_count": getattr(product, "views_count", 0),
                    "unique_views_count": getattr(product, "unique_views_count", 0),
                    "created_at": product.created_at.isoformat(),
                }
            )

        return {
            "type": "vehicles",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "vehicles": vehicles_data,
        }

    def _get_rental_reviews(self, user, request):
        from rentals.models import RentalReview

        queryset = RentalReview.objects.filter(
            rental__product__merchant=user
        ).select_related("customer", "rental__product")

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(created_at__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(created_at__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        reviews = queryset.order_by("-created_at")[offset : offset + limit]

        reviews_data = []
        for review in reviews:
            customer_user = review.customer
            customer_name = f"{customer_user.first_name} {customer_user.last_name}".strip() or customer_user.email
            product = review.rental.product
            reviews_data.append(
                {
                    "id": str(review.id),
                    "customer": {
                        "id": str(customer_user.id),
                        "name": customer_name,
                        "email": customer_user.email,
                    },
                    "product": {
                        "id": str(product.id),
                        "name": product.name,
                    },
                    "rating": review.rating,
                    "comment": review.comment,
                    "created_at": review.created_at.isoformat(),
                }
            )

        return {
            "type": "reviews",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "reviews": reviews_data,
        }

    def _get_rental_activity_logs(self, user, request):
        from users.models import UserActivityLog

        queryset = UserActivityLog.objects.filter(user=user)

        # Date filter
        start_dt, end_dt = self._parse_date_range(request)
        if start_dt:
            queryset = queryset.filter(timestamp__gte=start_dt)
        if end_dt:
            queryset = queryset.filter(timestamp__lte=end_dt)

        # Pagination
        limit, offset = self._pagination(request)
        total_count = queryset.count()
        logs = queryset.order_by("-timestamp")[offset : offset + limit]

        logs_data = []
        for log in logs:
            logs_data.append(
                {
                    "id": str(log.id),
                    "action": log.action,
                    "category": log.category,
                    "severity": log.severity,
                    "success": log.success,
                    "description": log.description,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                }
            )

        return {
            "type": "activity_logs",
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "activity_logs": logs_data,
        }


class PendingKYCView(APIView):
    """
    Admin endpoint to get all users with pending KYC verification across all roles.
    Shows profiles that have submitted KYC but are not yet approved.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Pending KYC Verifications",
        operation_description="""
        **Get all users with submitted but unapproved KYC across all roles (merchant, mechanic, driver)**

        This endpoint returns all provider profiles that have submitted KYC documentation
        but are still pending admin approval. This helps admins identify accounts that need
        verification and activation.

        **Returned Data:**
        - User information (ID, email, name, phone)
        - Role type (merchant, mechanic, driver)
        - Profile details (partial - sensitive info hidden)
        - KYC completeness status
        - Submission date

        **Use Cases:**
        - Review pending account activations
        - Monitor KYC submission queue
        - Bulk approve/reject pending profiles
        """,
        manual_parameters=[
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of items to return",
                type=openapi.TYPE_INTEGER,
                default=50,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="Offset for pagination",
                type=openapi.TYPE_INTEGER,
                default=0,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Search by user email, name, or phone",
                type=openapi.TYPE_STRING,
            ),
            openapi.Parameter(
                "role",
                openapi.IN_QUERY,
                description="Filter by role (merchant, mechanic, driver)",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={
            200: openapi.Response(
                description="Pending KYC verifications retrieved successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN, example=True),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "total_count": openapi.Schema(type=openapi.TYPE_INTEGER),
                                "limit": openapi.Schema(type=openapi.TYPE_INTEGER),
                                "offset": openapi.Schema(type=openapi.TYPE_INTEGER),
                                "pending_kyc": openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Schema(
                                        type=openapi.TYPE_OBJECT,
                                        properties={
                                            "user_id": openapi.Schema(type=openapi.TYPE_STRING),
                                            "role": openapi.Schema(type=openapi.TYPE_STRING),
                                            "email": openapi.Schema(type=openapi.TYPE_STRING),
                                            "full_name": openapi.Schema(type=openapi.TYPE_STRING),
                                            "phone_number": openapi.Schema(type=openapi.TYPE_STRING),
                                            "profile_id": openapi.Schema(type=openapi.TYPE_INTEGER),
                                            "kyc_status": openapi.Schema(type=openapi.TYPE_OBJECT),
                                            "submitted_at": openapi.Schema(type=openapi.TYPE_STRING, format="date-time"),
                                            "is_approved": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                                        }
                                    )
                                ),
                            }
                        ),
                    }
                ),
            ),
            401: "Unauthorized - Admin access required",
        },
    )
    def get(self, request):
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        search = request.query_params.get("search", "").strip()
        role_filter = request.query_params.get("role", "").strip()

        # Collect all pending profiles
        pending_profiles = []

        # Query each profile type for unapproved profiles
        if not role_filter or role_filter == "merchant":
            merchant_profiles = MerchantProfile.objects.filter(is_approved=False).select_related("user")
            for profile in merchant_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "merchant",
                    "user": profile.user,
                    "kyc_fields": MERCHANT_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "mechanic":
            mechanic_profiles = MechanicProfile.objects.filter(is_approved=False).select_related("user")
            for profile in mechanic_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "mechanic",
                    "user": profile.user,
                    "kyc_fields": MECHANIC_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "driver":
            driver_profiles = DriverProfile.objects.filter(is_approved=False).select_related("user")
            for profile in driver_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "driver",
                    "user": profile.user,
                    "kyc_fields": DRIVER_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "rider":
            rider_profiles = RiderProfile.objects.filter(is_approved=False).select_related("user")
            for profile in rider_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "rider",
                    "user": profile.user,
                    "kyc_fields": RIDER_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "vehicle_rental":
            rental_profiles = VehicleRentalProfile.objects.filter(is_approved=False).select_related("user")
            for profile in rental_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "vehicle_rental",
                    "user": profile.user,
                    "kyc_fields": VEHICLE_RENTAL_KYC_REQUIRED_FIELDS,
                })

        complete_pending_profiles = pending_profiles  # Initialize with all pending profiles

        # Apply search filter if provided
        if search:
            search_lower = search.lower()
            complete_pending_profiles = [
                item for item in pending_profiles
                if (
                    search_lower in item["user"].email.lower() or
                    search_lower in (item["user"].first_name or "").lower() or
                    search_lower in (item["user"].last_name or "").lower() or
                    search_lower in (item["user"].phone_number or "").lower()
                )
            ]

        # Apply role filter if provided
        if role_filter:
            complete_pending_profiles = [
                item for item in complete_pending_profiles
                if item["role"] == role_filter
            ]

        # Filter to only include profiles with complete KYC
        final_pending_profiles = []
        for item in complete_pending_profiles:
            profile = item["profile"]
            kyc_fields = item["kyc_fields"]
            kyc_status = _compute_kyc(profile, kyc_fields)
            if not kyc_status["missing_fields"]:
                final_pending_profiles.append(item)

        pending_profiles = final_pending_profiles

        # Total count after filters
        total_count = len(pending_profiles)

        # Apply pagination
        paginated_profiles = pending_profiles[offset:offset + limit]

        # Format response data
        pending_kyc_data = []
        for item in paginated_profiles:
            profile = item["profile"]
            user = item["user"]
            role = item["role"]
            kyc_fields = item["kyc_fields"]

            # Compute KYC status
            kyc_status = _compute_kyc(profile, kyc_fields)

            # Serialize full profile data for admin review
            if role == "merchant":
                serializer = MerchantProfileSerializer(profile, context={'request': request})
            elif role == "mechanic":
                serializer = MechanicProfileSerializer(profile, context={'request': request})
            elif role == "driver":
                serializer = DriverProfileSerializer(profile, context={'request': request})
            elif role == "rider":
                serializer = RiderProfileSerializer(profile, context={'request': request})
            elif role == "vehicle_rental":
                serializer = VehicleRentalProfileSerializer(profile, context={'request': request})
            profile_data = serializer.data
            pending_kyc_data.append({
                "user_id": str(user.id),
                "role": role,
                "email": user.email,
                "full_name": f"{user.first_name} {user.last_name}".strip(),
                "phone_number": user.phone_number,
                "profile_data": profile_data,
                "kyc_status": kyc_status,
            })

        return Response(
            api_response(
                message="Pending KYC verifications retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "pending_kyc": pending_kyc_data,
                },
            )
        )


class DetailPendingKYCView(APIView):
    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Pending KYC Details",
        operation_description="""
        **Get detailed KYC information for a specific user**
        
        This endpoint returns comprehensive KYC details for a specific user including:
        - Full profile information with all documents
        - KYC completeness status and missing fields
        - User details and contact information
        - Approval status history
        - Document URLs for admin review
        
        **Use Cases:**
        - Detailed review of individual KYC submissions
        - Document verification and validation
        - Decision making for approval/rejection
        """,
        manual_parameters=[
            openapi.Parameter(
                "user_id",
                openapi.IN_PATH,
                description="User ID to get KYC details for",
                type=openapi.TYPE_STRING,
                required=True,
            ),
            openapi.Parameter(
                "role",
                openapi.IN_QUERY,
                description="Optional role filter (merchant, mechanic, driver, rider) to get specific profile",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={
            200: openapi.Response(
                description="KYC details retrieved successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN, example=True),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "user_id": openapi.Schema(type=openapi.TYPE_STRING),
                                "role": openapi.Schema(type=openapi.TYPE_STRING),
                                "email": openapi.Schema(type=openapi.TYPE_STRING),
                                "full_name": openapi.Schema(type=openapi.TYPE_STRING),
                                "phone_number": openapi.Schema(type=openapi.TYPE_STRING),
                                "profile_data": openapi.Schema(type=openapi.TYPE_OBJECT),
                                "kyc_status": openapi.Schema(type=openapi.TYPE_OBJECT),
                                "submission_history": openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Schema(type=openapi.TYPE_OBJECT)
                                ),
                            }
                        ),
                    }
                ),
            ),
            404: "User or profile not found",
            401: "Unauthorized - Admin access required",
        },
    )
    def get(self, request, user_id=None):
        """
        Get detailed KYC information for a specific user.
        
        If user_id is provided, returns details for that specific user.
        If no user_id, returns list of all pending KYC (existing functionality).
        """
        if user_id:
            return self._get_user_kyc_details(request, user_id)
        else:
            return self._get_pending_kyc_list(request)

    def _get_user_kyc_details(self, request, user_id):
        """Get detailed KYC information for a specific user."""
        try:
            user = User.objects.get(id=user_id)
            
            # Find user's profile(s)
            user_profiles = []
            if hasattr(user, 'merchant_profile'):
                user_profiles.append(("merchant", user.merchant_profile, MERCHANT_KYC_REQUIRED_FIELDS))
            if hasattr(user, 'mechanic_profile'):
                user_profiles.append(("mechanic", user.mechanic_profile, MECHANIC_KYC_REQUIRED_FIELDS))
            if hasattr(user, 'driver_profile'):
                user_profiles.append(("driver", user.driver_profile, DRIVER_KYC_REQUIRED_FIELDS))
            if hasattr(user, 'rider_profile'):
                user_profiles.append(("rider", user.rider_profile, RIDER_KYC_REQUIRED_FIELDS))
            if hasattr(user, 'vehicle_rental_profile'):
                user_profiles.append(("vehicle_rental", user.vehicle_rental_profile, VEHICLE_RENTAL_KYC_REQUIRED_FIELDS))
            
            # Filter by role if specified
            role_filter = request.query_params.get("role", "").strip()
            if role_filter:
                user_profiles = [profile for profile in user_profiles if profile[0] == role_filter]
            
            if not user_profiles:
                return Response(
                    api_response(
                        message="No profile found for this user" + (f" with role '{role_filter}'" if role_filter else ""),
                        status=False
                    ),
                    status=404,
                )
            
            # Return details for each profile the user has
            profiles_data = []
            for role, profile, kyc_fields in user_profiles:
                # Compute KYC status
                kyc_status = _compute_kyc(profile, kyc_fields)
                
                # Serialize full profile data
                if role == "merchant":
                    serializer = MerchantProfileSerializer(profile, context={'request': request})
                elif role == "mechanic":
                    serializer = MechanicProfileSerializer(profile, context={'request': request})
                elif role == "driver":
                    serializer = DriverProfileSerializer(profile, context={'request': request})
                elif role == "rider":
                    serializer = RiderProfileSerializer(profile, context={'request': request}) 
                elif role == "vehicle_rental":
                    serializer = VehicleRentalProfileSerializer(profile, context={'request': request})
                
                profile_data = serializer.data
                
                profiles_data.append({
                    "role": role,
                    "profile_id": str(profile.id),
                    "profile_data": profile_data,
                    "kyc_status": kyc_status,
                    "is_approved": getattr(profile, 'is_approved', False),
                    "is_active": getattr(profile, 'is_active', True),
                    "disapproved": getattr(profile, 'disapproved', False),
                    "disapproval_reason": getattr(profile, 'disapproval_reason', None),
                    "created_at": profile.created_at.isoformat(),
                    "updated_at": profile.updated_at.isoformat(),
                })
            
            return Response(
                api_response(
                    message="KYC details retrieved successfully",
                    status=True,
                    data={
                        "user_id": str(user.id),
                        "email": user.email,
                        "full_name": f"{user.first_name} {user.last_name}".strip(),
                        "phone_number": user.phone_number,
                        "is_active": user.is_active,
                        "date_joined": user.date_joined.isoformat(),
                        "profiles": profiles_data,
                    },
                ),
                status=200,
            )
            
        except User.DoesNotExist:
            return Response(
                api_response(
                    message="User not found",
                    status=False
                ),
                status=404,
            )
        except Exception as e:
            return Response(
                api_response(
                    message=f"An error occurred: {str(e)}",
                    status=False
                ),
                status=500,
            )

    def _get_pending_kyc_list(self, request):
        """Get list of all pending KYC (existing functionality)."""
        limit = int(request.query_params.get("limit", 50))
        offset = int(request.query_params.get("offset", 0))
        search = request.query_params.get("search", "").strip()
        role_filter = request.query_params.get("role", "").strip()

        # Collect all pending profiles
        pending_profiles = []

        # Query each profile type for unapproved profiles
        if not role_filter or role_filter == "merchant":
            merchant_profiles = MerchantProfile.objects.filter(is_approved=False).select_related("user")
            for profile in merchant_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "merchant",
                    "user": profile.user,
                    "kyc_fields": MERCHANT_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "mechanic":
            mechanic_profiles = MechanicProfile.objects.filter(is_approved=False).select_related("user")
            for profile in mechanic_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "mechanic",
                    "user": profile.user,
                    "kyc_fields": MECHANIC_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "driver":
            driver_profiles = DriverProfile.objects.filter(is_approved=False).select_related("user")
            for profile in driver_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "driver",
                    "user": profile.user,
                    "kyc_fields": DRIVER_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "rider":
            rider_profiles = RiderProfile.objects.filter(is_approved=False).select_related("user")
            for profile in rider_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "rider",
                    "user": profile.user,
                    "kyc_fields": RIDER_KYC_REQUIRED_FIELDS,
                })

        if not role_filter or role_filter == "vehicle_rental":
            rental_profiles = VehicleRentalProfile.objects.filter(is_approved=False).select_related("user")
            for profile in rental_profiles:
                pending_profiles.append({
                    "profile": profile,
                    "role": "vehicle_rental",
                    "user": profile.user,
                    "kyc_fields": VEHICLE_RENTAL_KYC_REQUIRED_FIELDS,
                })

        complete_pending_profiles = pending_profiles  # Initialize with all pending profiles

        # Apply search filter if provided
        if search:
            search_lower = search.lower()
            complete_pending_profiles = [
                item for item in pending_profiles
                if (
                    search_lower in item["user"].email.lower() or
                    search_lower in (item["user"].first_name or "").lower() or
                    search_lower in (item["user"].last_name or "").lower() or
                    search_lower in (item["user"].phone_number or "").lower()
                )
            ]

        # Apply role filter if provided
        if role_filter:
            complete_pending_profiles = [
                item for item in complete_pending_profiles
                if item["role"] == role_filter
            ]

        # Filter to only include profiles with complete KYC
        final_pending_profiles = []
        for item in complete_pending_profiles:
            profile = item["profile"]
            kyc_fields = item["kyc_fields"]
            kyc_status = _compute_kyc(profile, kyc_fields)
            if not kyc_status["missing_fields"]:
                final_pending_profiles.append(item)

        pending_profiles = final_pending_profiles

        # Total count after filters
        total_count = len(pending_profiles)

        # Apply pagination
        paginated_profiles = pending_profiles[offset:offset + limit]

        # Format response data
        pending_kyc_data = []
        for item in paginated_profiles:
            profile = item["profile"]
            user = item["user"]
            role = item["role"]
            kyc_fields = item["kyc_fields"]

            # Compute KYC status
            kyc_status = _compute_kyc(profile, kyc_fields)

            # Serialize full profile data for admin review
            if role == "merchant":
                serializer = MerchantProfileSerializer(profile, context={'request': request})
            elif role == "mechanic":
                serializer = MechanicProfileSerializer(profile, context={'request': request})
            elif role == "rider":
                serializer = RiderProfileSerializer(profile, context={'request': request})
            elif role == "vehicle_rental":
                serializer = VehicleRentalProfileSerializer(profile, context={'request': request})
            profile_data = serializer.data

            pending_kyc_data.append({
                "user_id": str(user.id),
                "role": role,
                "email": user.email,
                "full_name": f"{user.first_name} {user.last_name}".strip(),
                "phone_number": user.phone_number,
                "profile_data": profile_data,
                "kyc_status": kyc_status,
            })

        return Response(
            api_response(
                message="Pending KYC verifications retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "pending_kyc": pending_kyc_data,
                },
            )
        )


class AdminTokenRefreshView(APIView):
    """
    Refresh JWT access token for staff/admin users.
    Accepts `{ "refresh": "<token>" }` (or `{ "requestType": "inbound", "data": { "refresh": "<token>" } }`).
    """

    permission_classes = [AllowAny]

    @swagger_auto_schema(
        operation_description="Refresh JWT token for staff/admin users",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["refresh"],
            properties={
                "refresh": openapi.Schema(
                    type=openapi.TYPE_STRING, description="JWT refresh token"
                ),
            },
        ),
        responses={
            200: openapi.Response(description="Token refreshed successfully"),
            400: "Bad Request",
            401: "Invalid or expired refresh token",
            403: "Not authorized - Staff access required",
        },
    )
    def post(self, request):
        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        raw_data = request.data
        if (
            isinstance(raw_data, dict)
            and "requestType" in raw_data
            and isinstance(raw_data.get("data"), dict)
        ):
            payload = raw_data["data"]
        else:
            payload = raw_data

        refresh_token_str = payload.get("refresh") if isinstance(payload, dict) else None
        if not refresh_token_str:
            return Response(
                api_response(message="Refresh token is required", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        from rest_framework_simplejwt.exceptions import TokenError
        from rest_framework_simplejwt.serializers import TokenRefreshSerializer
        from rest_framework_simplejwt.tokens import RefreshToken

        try:
            token_obj = RefreshToken(refresh_token_str)
            user_id = token_obj.get("user_id")
            staff_user = User.objects.filter(id=user_id, is_active=True).first()
            if not staff_user or not (staff_user.is_staff or staff_user.is_superuser):
                return Response(
                    api_response(
                        message="Access denied. Staff privileges required.",
                        status=False,
                    ),
                    status=http_status.HTTP_403_FORBIDDEN,
                )

            serializer = TokenRefreshSerializer(data={"refresh": refresh_token_str})
            serializer.is_valid(raise_exception=True)
        except TokenError:
            return Response(
                api_response(message="Invalid or expired refresh token", status=False),
                status=http_status.HTTP_401_UNAUTHORIZED,
            )
        except Exception:
            return Response(
                api_response(message="Invalid or expired refresh token", status=False),
                status=http_status.HTTP_401_UNAUTHORIZED,
            )

        return Response(
            api_response(
                message="Token refreshed successfully",
                status=True,
                data=serializer.validated_data,
            ),
            status=http_status.HTTP_200_OK,
        )


def _serialize_admin_product_request(pr, request=None, include_offers=False):
    """Serialize a ProductRequest for the Admin Dashboard."""
    from products.serializers import _build_abs_image_url

    buyer = pr.requester
    ref_images = []
    for img in pr.images.all():
        url = _build_abs_image_url(img.image, request=request)
        if url:
            ref_images.append(url)
    if pr.reference_images:
        ref_images.extend(pr.reference_images)

    effective_status = (
        "expired"
        if pr.status == "open" and pr.expires_at <= timezone.now()
        else pr.status
    )

    offers_count = getattr(pr, "offers_count_val", None)
    if offers_count is None:
        offers_count = pr.replies.count()

    data = {
        "id": str(pr.id),
        "title": pr.title,
        "description": pr.description,
        "category": (
            {"id": pr.category.id, "name": pr.category.name}
            if pr.category
            else None
        ),
        "vehicle_make": pr.vehicle_make,
        "vehicle_model": pr.vehicle_model,
        "vehicle_year": pr.vehicle_year,
        "vehicle_vin": pr.vehicle_vin,
        "condition": pr.condition,
        "budget_min": str(pr.budget_min) if pr.budget_min is not None else None,
        "budget_max": str(pr.budget_max) if pr.budget_max is not None else None,
        "status": effective_status,
        "location": pr.location_state,
        "location_state": pr.location_state,
        "reference_images": ref_images,
        "buyer": {
            "id": str(buyer.id),
            "first_name": buyer.first_name,
            "last_name": buyer.last_name,
            "email": buyer.email,
            "phone_number": buyer.phone_number,
        },
        "offers_count": offers_count,
        "expires_at": pr.expires_at.isoformat() if pr.expires_at else None,
        "created_at": pr.created_at.isoformat() if pr.created_at else None,
        "updated_at": pr.updated_at.isoformat() if pr.updated_at else None,
    }

    if include_offers:
        offers = []
        replies = (
            pr.replies.select_related("seller", "seller__merchant_profile", "product")
            .order_by("-created_at")
        )
        for reply in replies:
            seller = reply.seller
            mp = getattr(seller, "merchant_profile", None)
            merchant_name = (
                mp.store_name
                if mp and mp.store_name
                else (seller.get_full_name() or seller.email)
            )
            offers.append({
                "id": str(reply.id),
                "merchant_name": merchant_name,
                "merchant_user_id": str(seller.id),
                "product_id": str(reply.product_id),
                "product_name": reply.product.name,
                "price": str(reply.product.price),
                "message": reply.note,
                "status": "active" if reply.product.is_active else "inactive",
                "created_at": reply.created_at.isoformat() if reply.created_at else None,
            })
        data["offers"] = offers

    return data


class AdminProductRequestListView(APIView):
    """
    GET /api/v1/admin/management/product-requests/
    List, filter, and search buyer Product Requests for the Admin Dashboard.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="List buyer product requests for admin moderation",
        manual_parameters=[
            openapi.Parameter("status", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("category", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("search", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("limit", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
            openapi.Parameter("offset", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=0),
        ],
        responses={200: openapi.Response("Product requests list")},
    )
    def get(self, request):
        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        from django.db.models import Count
        from products.models import ProductRequest

        try:
            limit = min(max(int(request.query_params.get("limit", 20)), 1), 100)
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except (ValueError, TypeError):
            return Response(
                api_response(message="Invalid limit or offset.", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        queryset = (
            ProductRequest.objects.select_related("category", "requester")
            .prefetch_related("images")
            .annotate(offers_count_val=Count("replies", distinct=True))
            .order_by("-created_at")
        )

        req_status = request.query_params.get("status")
        if req_status:
            req_status = req_status.strip().lower()
            now = timezone.now()
            if req_status == "open":
                queryset = queryset.filter(status="open", expires_at__gt=now)
            elif req_status == "expired":
                queryset = queryset.filter(
                    Q(status="expired") | Q(status="open", expires_at__lte=now)
                )
            elif req_status in ("fulfilled", "closed"):
                queryset = queryset.filter(status=req_status)
            else:
                return Response(
                    api_response(
                        message="Invalid status filter. Use: open, fulfilled, closed, or expired.",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        category = request.query_params.get("category")
        if category:
            cat_val = category.strip()
            if cat_val.isdigit():
                cat_id = int(cat_val)
                queryset = queryset.filter(
                    Q(category_id=cat_id) | Q(category__parent_category_id=cat_id)
                )
            else:
                queryset = queryset.filter(category__name__icontains=cat_val)

        search = request.query_params.get("search")
        if search:
            s = search.strip()
            queryset = queryset.filter(
                Q(title__icontains=s)
                | Q(description__icontains=s)
                | Q(vehicle_make__icontains=s)
                | Q(vehicle_model__icontains=s)
                | Q(vehicle_vin__icontains=s)
                | Q(location_state__icontains=s)
                | Q(requester__email__icontains=s)
                | Q(requester__first_name__icontains=s)
                | Q(requester__last_name__icontains=s)
            )

        total_count = queryset.count()
        items = [
            _serialize_admin_product_request(pr, request=request, include_offers=False)
            for pr in queryset[offset : offset + limit]
        ]

        return Response(
            api_response(
                message="Product requests retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "results": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminProductRequestDetailView(APIView):
    """
    GET   /api/v1/admin/management/product-requests/{id}/
    PATCH /api/v1/admin/management/product-requests/{id}/
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_description="Get product request details and seller offers",
        responses={200: openapi.Response("Product request detail")},
    )
    def get(self, request, request_id):
        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        from django.shortcuts import get_object_or_404
        from products.models import ProductRequest

        pr = get_object_or_404(
            ProductRequest.objects.select_related("category", "requester").prefetch_related("images"),
            id=request_id,
        )
        return Response(
            api_response(
                message="Product request details retrieved successfully",
                status=True,
                data=_serialize_admin_product_request(pr, request=request, include_offers=True),
            ),
            status=http_status.HTTP_200_OK,
        )

    @swagger_auto_schema(
        operation_description="Moderate or update status of a product request",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["status"],
            properties={
                "status": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="open, fulfilled, closed, or expired",
                ),
                "reason": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Optional moderation reason",
                ),
            },
        ),
        responses={200: openapi.Response("Product request updated")},
    )
    def patch(self, request, request_id):
        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        raw_data = request.data
        if (
            isinstance(raw_data, dict)
            and "requestType" in raw_data
            and isinstance(raw_data.get("data"), dict)
        ):
            payload = raw_data["data"]
        else:
            payload = raw_data

        new_status = payload.get("status") if isinstance(payload, dict) else None
        reason = (payload.get("reason") or "").strip() if isinstance(payload, dict) else ""

        if new_status not in ("open", "fulfilled", "closed", "expired"):
            return Response(
                api_response(
                    message="Invalid status. Allowed values: open, fulfilled, closed, expired.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        from django.shortcuts import get_object_or_404
        from products.models import ProductRequest

        pr = get_object_or_404(
            ProductRequest.objects.select_related("category", "requester").prefetch_related("images"),
            id=request_id,
        )
        pr.status = new_status
        pr.save(update_fields=["status", "updated_at"])

        if new_status == "closed" and reason:
            try:
                NotificationService.create_notification(
                    user=pr.requester,
                    title="Product Request Closed",
                    message=f'Your product request "{pr.title}" was closed by an admin: {reason}',
                    notification_type="warning",
                    related_object=pr,
                    related_object_type="ProductRequest",
                )
            except Exception as exc:
                logger.warning(f"Failed to send moderation notification: {exc}")

        return Response(
            api_response(
                message="Product request updated successfully",
                status=True,
                data=_serialize_admin_product_request(pr, request=request, include_offers=True),
            ),
            status=http_status.HTTP_200_OK,
        )


def _extract_admin_payload(request):
    """Unwrap either raw JSON dict or `{requestType: 'inbound', data: {...}}`."""
    raw_data = request.data
    if (
        isinstance(raw_data, dict)
        and "requestType" in raw_data
        and isinstance(raw_data.get("data"), dict)
    ):
        return raw_data["data"]
    return raw_data if isinstance(raw_data, dict) else {}


class AdminUserDeleteView(APIView):
    """
    POST /api/v1/admin/users/<user_id>/delete/
    Admin-initiated account deletion & PII anonymization (App Store / Play Store compliance).
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Admin Delete & Anonymize User Account",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "reason": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Audit reason for deleting this user account",
                ),
            },
        ),
        responses={
            200: openapi.Response("User account permanently deleted"),
            400: "Bad Request / Blocked by open obligations",
            403: "Forbidden",
            404: "User not found",
        },
    )
    def post(self, request, user_id):
        from django.shortcuts import get_object_or_404
        from users.account_deletion import (
            AccountDeletionBlockedError,
            anonymize_and_delete_user_account,
        )

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        target_user = get_object_or_404(User, id=user_id)
        if target_user.id == request.user.id:
            return Response(
                api_response(
                    message="Admins cannot delete their own account from this endpoint.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        if target_user.is_superuser and not request.user.is_superuser:
            return Response(
                api_response(
                    message="Only a superuser can delete another superuser account.",
                    status=False,
                ),
                status=http_status.HTTP_403_FORBIDDEN,
            )

        payload = _extract_admin_payload(request)
        reason = (payload.get("reason") or "").strip()

        try:
            result = anonymize_and_delete_user_account(
                target_user,
                reason=reason,
                actor=request.user,
            )
        except AccountDeletionBlockedError as exc:
            return Response(
                api_response(message=str(exc), status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            api_response(
                message="User account has been permanently deleted and anonymized.",
                status=True,
                data=result,
            ),
            status=http_status.HTTP_200_OK,
        )


def _serialize_admin_repair_detail(repair, request=None):
    """Build a rich, refresh-safe repair request payload for the Admin Dashboard."""
    from mechanics.models import ServiceType, VehicleMake
    from mechanics.serializers import (
        RepairProblemResolveSerializer,
        parse_admin_dispatch_metadata,
    )

    dispatch_meta = parse_admin_dispatch_metadata(repair.notes)

    service_type_name = repair.service_type
    if service_type_name and str(service_type_name).isdigit():
        st = ServiceType.objects.filter(id=int(service_type_name)).first()
        if st:
            service_type_name = st.name
    elif not service_type_name:
        cat_names = list(repair.service_categories.values_list("name", flat=True))
        if cat_names:
            service_type_name = ", ".join(cat_names)

    vehicle_make_name = repair.vehicle_make
    if vehicle_make_name and str(vehicle_make_name).isdigit():
        vm = VehicleMake.objects.filter(id=int(vehicle_make_name)).first()
        if vm:
            vehicle_make_name = vm.name

    vehicle_model_name = repair.vehicle_model
    if vehicle_model_name and str(vehicle_model_name).isdigit():
        vmod = VehicleMake.objects.filter(id=int(vehicle_model_name)).first()
        if vmod:
            vehicle_model_name = vmod.name

    customer = repair.customer
    mechanic = repair.mechanic

    problem_resolves = []
    if hasattr(repair, "problem_resolutions"):
        problem_resolves = RepairProblemResolveSerializer(
            repair.problem_resolutions.all(),
            many=True,
            context={"request": request} if request is not None else {},
        ).data

    return {
        "id": str(repair.id),
        "status": repair.status,
        "status_display": repair.get_status_display(),
        "priority": repair.priority,
        "service_type": repair.service_type,
        "service_type_name": service_type_name,
        "service_categories": [
            {"id": sc.id, "name": sc.name}
            for sc in repair.service_categories.all()
        ],
        "vehicle_make": repair.vehicle_make,
        "vehicle_make_name": vehicle_make_name,
        "vehicle_model": repair.vehicle_model,
        "vehicle_model_name": vehicle_model_name,
        "vehicle_year": repair.vehicle_year,
        "vehicle_vin": repair.vehicle_vin,
        "vehicle_registration": repair.vehicle_registration,
        "problem_description": repair.problem_description,
        "notes": repair.notes,
        "assigned_by_admin": dispatch_meta["assigned_by_admin"],
        "assigned_by_admin_name": dispatch_meta["assigned_by_admin_name"],
        "admin_dispatch_note": dispatch_meta["admin_dispatch_note"],
        "service_address": repair.service_address,
        "service_latitude": (
            float(repair.service_latitude)
            if repair.service_latitude is not None
            else None
        ),
        "service_longitude": (
            float(repair.service_longitude)
            if repair.service_longitude is not None
            else None
        ),
        "estimated_cost": (
            str(repair.estimated_cost)
            if repair.estimated_cost is not None
            else None
        ),
        "initial_estimated_cost": (
            str(repair.initial_estimated_cost)
            if repair.initial_estimated_cost is not None
            else None
        ),
        "actual_cost": (
            str(repair.actual_cost)
            if repair.actual_cost is not None
            else None
        ),
        "payment_method": getattr(repair, "payment_method", None),
        "payment_status": getattr(repair, "payment_status", None),
        "cancellation_reason": repair.cancellation_reason,
        "customer": {
            "id": str(customer.id),
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "email": customer.email,
            "phone_number": customer.phone_number,
        },
        "mechanic": (
            {
                "id": str(mechanic.id),
                "first_name": mechanic.first_name,
                "last_name": mechanic.last_name,
                "email": mechanic.email,
                "phone_number": mechanic.phone_number,
            }
            if mechanic
            else None
        ),
        "problem_resolves": problem_resolves,
        "requested_at": repair.requested_at.isoformat() if repair.requested_at else None,
        "accepted_at": repair.accepted_at.isoformat() if repair.accepted_at else None,
        "in_transit_at": repair.in_transit_at.isoformat() if repair.in_transit_at else None,
        "arrived_at": repair.arrived_at.isoformat() if repair.arrived_at else None,
        "started_at": repair.started_at.isoformat() if repair.started_at else None,
        "in_progress_at": repair.in_progress_at.isoformat() if repair.in_progress_at else None,
        "completed_at": repair.completed_at.isoformat() if repair.completed_at else None,
        "verify_completed_at": (
            repair.verify_completed_at.isoformat()
            if repair.verify_completed_at
            else None
        ),
        "cancelled_at": repair.cancelled_at.isoformat() if repair.cancelled_at else None,
        "rejected_at": repair.rejected_at.isoformat() if repair.rejected_at else None,
    }


class AdminRepairRequestDetailView(APIView):
    """
    GET   /api/v1/admin/management/mechanics/repairs/<repair_id>/
    PATCH /api/v1/admin/management/mechanics/repairs/<repair_id>/
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Single Repair Request Detail",
        responses={200: openapi.Response("Repair request details"), 404: "Not Found"},
    )
    def get(self, request, repair_id):
        from django.shortcuts import get_object_or_404
        from mechanics.models import RepairRequest

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        repair = get_object_or_404(
            RepairRequest.objects.select_related("customer", "mechanic").prefetch_related(
                "service_categories", "problem_resolutions"
            ),
            id=repair_id,
        )
        return Response(
            api_response(
                message="Repair request details retrieved successfully",
                status=True,
                data=_serialize_admin_repair_detail(repair, request=request),
            ),
            status=http_status.HTTP_200_OK,
        )

    @swagger_auto_schema(
        operation_summary="Cancel or Override Repair Request Status",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["status"],
            properties={
                "status": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["cancelled", "pending", "completed"],
                ),
                "reason": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={200: openapi.Response("Repair request updated")},
    )
    def patch(self, request, repair_id):
        from django.shortcuts import get_object_or_404
        from mechanics.models import RepairRequest

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        repair = get_object_or_404(
            RepairRequest.objects.select_related("customer", "mechanic").prefetch_related(
                "service_categories", "problem_resolutions"
            ),
            id=repair_id,
        )
        payload = _extract_admin_payload(request)
        new_status = (payload.get("status") or "").strip().lower()
        reason = (payload.get("reason") or "").strip()

        allowed_statuses = {"cancelled", "pending", "completed"}
        if new_status not in allowed_statuses:
            return Response(
                api_response(
                    message=f"Invalid status. Allowed values: {', '.join(sorted(allowed_statuses))}.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if repair.status == "completed" and new_status == "cancelled":
            return Response(
                api_response(
                    message="Cannot cancel a repair request that is already completed.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        repair.status = new_status
        if new_status == "cancelled":
            repair.cancelled_at = timezone.now()
            if reason:
                repair.cancellation_reason = reason
        elif new_status == "completed" and not repair.completed_at:
            repair.completed_at = timezone.now()
        repair.save()

        logger.info(
            "Admin %s updated RepairRequest %s status to '%s' (reason=%s)",
            request.user.email,
            repair.id,
            new_status,
            reason or "(none)",
        )

        if new_status == "cancelled":
            try:
                NotificationService.create_notification(
                    user=repair.customer,
                    title="Repair Request Cancelled",
                    message=(
                        f"Your repair request was cancelled by support."
                        + (f" Reason: {reason}" if reason else "")
                    ),
                    notification_type="repair_status",
                    related_object=repair,
                    related_object_type="RepairRequest",
                )
            except Exception as exc:
                logger.warning(f"Failed to notify customer on admin cancel: {exc}")

        return Response(
            api_response(
                message="Repair request updated successfully",
                status=True,
                data=_serialize_admin_repair_detail(repair, request=request),
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminRepairNearbyMechanicsView(APIView):
    """
    GET /api/v1/admin/management/repairs/<repair_id>/nearby-mechanics/
    Returns approved, active mechanics filtered and sorted by Haversine distance (km)
    from the repair request's coordinates.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="List Nearby Mechanics for Repair Request (Sorted by Distance)",
        manual_parameters=[
            openapi.Parameter(
                "radius",
                openapi.IN_QUERY,
                description="Maximum distance in km (default: 20)",
                type=openapi.TYPE_NUMBER,
                default=20,
            ),
            openapi.Parameter(
                "include_all",
                openapi.IN_QUERY,
                description="Include all approved mechanics sorted by distance (default: false)",
                type=openapi.TYPE_BOOLEAN,
                default=False,
            ),
            openapi.Parameter(
                "search",
                openapi.IN_QUERY,
                description="Filter by mechanic name, email, phone, location, or LGA",
                type=openapi.TYPE_STRING,
            ),
        ],
        responses={200: openapi.Response("Nearby mechanics list")},
    )
    def get(self, request, repair_id):
        from django.db.models import Avg
        from django.shortcuts import get_object_or_404
        from mechanics.models import RepairRequest
        from ogamechanic.modules.location_service import LocationService

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        repair = get_object_or_404(RepairRequest, id=repair_id)

        try:
            radius_km = float(request.query_params.get("radius", 20))
            if radius_km <= 0:
                raise ValueError()
        except (ValueError, TypeError):
            return Response(
                api_response(message="Invalid radius value.", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        include_all = str(
            request.query_params.get("include_all", "false")
        ).strip().lower() in ("true", "1", "yes")
        search = (request.query_params.get("search") or "").strip()

        has_repair_coords = (
            repair.service_latitude is not None
            and repair.service_longitude is not None
        )
        repair_lat = float(repair.service_latitude) if has_repair_coords else None
        repair_lon = float(repair.service_longitude) if has_repair_coords else None

        queryset = (
            MechanicProfile.objects.filter(
                is_approved=True,
                is_active=True,
                user__is_active=True,
            )
            .exclude(user_id=repair.customer_id)
            .select_related("user")
            .prefetch_related("specializations", "vehicle_expertise__vehicle_make")
            .annotate(avg_rating_val=Avg("reviews__rating"))
        )

        if search:
            queryset = queryset.filter(
                Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(user__email__icontains=search)
                | Q(user__phone_number__icontains=search)
                | Q(location__icontains=search)
                | Q(lga__icontains=search)
            )

        # Precompute busy mechanic user IDs in one query
        busy_mechanic_ids = set(
            RepairRequest.objects.filter(
                mechanic__isnull=False,
                status__in=["accepted", "in_transit", "arrived", "in_progress"],
            ).values_list("mechanic_id", flat=True)
        )

        results = []
        for mp in queryset:
            distance_km = None
            if (
                has_repair_coords
                and mp.latitude is not None
                and mp.longitude is not None
            ):
                raw_dist = LocationService.haversine_distance(
                    repair_lat,
                    repair_lon,
                    float(mp.latitude),
                    float(mp.longitude),
                )
                distance_km = round(float(raw_dist), 1)

            if not include_all:
                if distance_km is None or distance_km > radius_km:
                    continue

            has_active = mp.user_id in busy_mechanic_ids
            spec_names = [s.name for s in mp.specializations.all()]
            vehicle_makes = list(
                dict.fromkeys(
                    ve.vehicle_make.name
                    for ve in mp.vehicle_expertise.all()
                    if ve.vehicle_make
                )
            )
            rating_val = getattr(mp, "avg_rating_val", None)

            results.append(
                {
                    "id": mp.id,
                    "user_id": str(mp.user_id),
                    "first_name": mp.user.first_name,
                    "last_name": mp.user.last_name,
                    "email": mp.user.email,
                    "phone_number": mp.user.phone_number,
                    "location": mp.location,
                    "lga": mp.lga,
                    "distance_km": distance_km,
                    "rating": round(float(rating_val), 1) if rating_val is not None else None,
                    "has_active_repair_request": has_active,
                    "specializations": spec_names,
                    "vehicle_makes": vehicle_makes,
                }
            )

        # Sort nearest first; tie-break by availability (available mechanics first),
        # placing mechanics with unknown coordinates at the bottom.
        results.sort(
            key=lambda item: (
                item["distance_km"] is None,
                item["distance_km"] if item["distance_km"] is not None else 1e9,
                item["has_active_repair_request"],
            )
        )

        return Response(
            api_response(
                message="Nearby mechanics retrieved successfully",
                status=True,
                data={
                    "repair_id": str(repair.id),
                    "radius_km": radius_km,
                    "include_all": include_all,
                    "total_count": len(results),
                    "mechanics": results,
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminRepairAssignMechanicView(APIView):
    """
    POST /api/v1/admin/management/repairs/<repair_id>/assign-mechanic/
    Assign or reassign an approved mechanic to a repair request and notify both parties.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Assign or Reassign Mechanic to Repair Request",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["mechanic_id"],
            properties={
                "mechanic_id": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Mechanic user UUID or MechanicProfile integer ID",
                ),
                "estimated_cost": openapi.Schema(
                    type=openapi.TYPE_NUMBER,
                    description="Optional estimated cost override",
                ),
                "note": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Optional internal dispatch note",
                ),
            },
        ),
        responses={
            200: openapi.Response("Mechanic assigned successfully"),
            400: "Invalid mechanic or repair status",
            404: "Repair request or mechanic not found",
        },
    )
    def post(self, request, repair_id):
        from decimal import Decimal, InvalidOperation
        from django.shortcuts import get_object_or_404
        from mechanics.models import RepairRequest
        from users.models import Role

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        repair = get_object_or_404(
            RepairRequest.objects.select_related("customer", "mechanic"),
            id=repair_id,
        )

        if repair.status not in ("pending", "accepted"):
            return Response(
                api_response(
                    message=(
                        f"Cannot assign a mechanic when repair status is '{repair.status}'. "
                        "Only 'pending' or 'accepted' repair requests can be assigned."
                    ),
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        payload = _extract_admin_payload(request)
        mechanic_id = payload.get("mechanic_id")
        if not mechanic_id:
            return Response(
                api_response(message="mechanic_id is required.", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Accept either MechanicProfile integer ID or User UUID
        mechanic_profile = None
        if str(mechanic_id).isdigit():
            mechanic_profile = (
                MechanicProfile.objects.select_related("user")
                .filter(id=int(mechanic_id))
                .first()
            )
        if mechanic_profile is None:
            try:
                mechanic_profile = (
                    MechanicProfile.objects.select_related("user")
                    .filter(user_id=mechanic_id)
                    .first()
                )
            except Exception:
                mechanic_profile = None

        if mechanic_profile is None:
            return Response(
                api_response(message="Mechanic not found.", status=False),
                status=http_status.HTTP_404_NOT_FOUND,
            )

        mechanic_user = mechanic_profile.user
        if not (
            mechanic_profile.is_approved
            and mechanic_profile.is_active
            and mechanic_user.is_active
        ):
            return Response(
                api_response(
                    message="Selected mechanic must be approved and active.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if mechanic_user.id == repair.customer_id:
            return Response(
                api_response(
                    message="Cannot assign the customer as their own mechanic.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        estimated_cost_raw = payload.get("estimated_cost")
        if estimated_cost_raw is not None and str(estimated_cost_raw).strip() != "":
            try:
                estimated_cost_val = Decimal(str(estimated_cost_raw))
                if estimated_cost_val < 0:
                    raise InvalidOperation()
                repair.estimated_cost = estimated_cost_val
            except (InvalidOperation, ValueError):
                return Response(
                    api_response(
                        message="estimated_cost must be a valid non-negative number.",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        note = (payload.get("note") or "").strip()

        # Assign (or reassign) mechanic and always record admin dispatch attribution
        repair.mechanic = mechanic_user
        repair.status = "accepted"
        repair.accepted_at = timezone.now()
        admin_label = request.user.get_full_name() or request.user.email
        dispatch_line = (
            f"[Admin Dispatch by {admin_label}]: {note}"
            if note
            else f"[Admin Dispatch by {admin_label}]"
        )
        repair.notes = (
            f"{repair.notes}\n{dispatch_line}".strip()
            if repair.notes
            else dispatch_line
        )
        repair.save()
        repair.notified_mechanics.add(mechanic_user)

        mechanic_name = mechanic_user.get_full_name() or mechanic_user.email
        customer_name = repair.customer.get_full_name() or repair.customer.email

        # Notify customer
        try:
            otp_text = (
                f" Please provide them with this OTP code to start the repair: {repair.otp_code}"
                if repair.otp_code
                else ""
            )
            NotificationService.create_notification(
                user=repair.customer,
                title="Mechanic Assigned to Your Request",
                message=(
                    f"{mechanic_name} has been assigned to your repair request by support. "
                    f"They will contact you shortly.{otp_text}"
                ),
                notification_type="success",
                related_object=repair,
                related_object_type="RepairRequest",
            )
        except Exception as exc:
            logger.warning(f"Failed to notify customer on admin dispatch: {exc}")

        # Notify assigned mechanic
        try:
            mechanic_role, _ = Role.objects.get_or_create(name=Role.MECHANIC)
            NotificationService.create_notification(
                user=mechanic_user,
                title="New Repair Request Assigned",
                message=(
                    f"Support assigned you to a repair request from {customer_name} "
                    f"at {repair.service_address}. Open the app to view details and head over."
                ),
                notification_type="repair_status",
                role=mechanic_role,
                related_object=repair,
                related_object_type="RepairRequest",
            )
        except Exception as exc:
            logger.warning(f"Failed to notify mechanic on admin dispatch: {exc}")

        logger.info(
            "Admin %s assigned mechanic %s to RepairRequest %s (note=%s)",
            request.user.email,
            mechanic_user.email,
            repair.id,
            note or "(none)",
        )

        return Response(
            api_response(
                message="Mechanic assigned to repair request successfully",
                status=True,
                data={
                    "id": str(repair.id),
                    "status": repair.status,
                    "estimated_cost": (
                        str(repair.estimated_cost)
                        if repair.estimated_cost is not None
                        else None
                    ),
                    "accepted_at": (
                        repair.accepted_at.isoformat() if repair.accepted_at else None
                    ),
                    "assigned_by_admin": True,
                    "assigned_by_admin_name": admin_label,
                    "admin_dispatch_note": note or None,
                    "mechanic": {
                        "id": str(mechanic_user.id),
                        "first_name": mechanic_user.first_name,
                        "last_name": mechanic_user.last_name,
                        "email": mechanic_user.email,
                        "phone_number": mechanic_user.phone_number,
                    },
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminProductDetailModerationView(APIView):
    """
    GET   /api/v1/admin/management/products/<product_id>/
    PATCH /api/v1/admin/management/products/<product_id>/
    Refresh-safe product detail and reversible soft-unlist/archive/restore (NO hard DELETE).
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Get Single Product Detail (Admin)",
        responses={200: openapi.Response("Product detail"), 404: "Not Found"},
    )
    def get(self, request, product_id):
        from django.shortcuts import get_object_or_404
        from products.models import Product
        from products.serializers import ProductSerializer

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        product = get_object_or_404(
            Product.objects.select_related("merchant", "category"),
            id=product_id,
        )
        return Response(
            api_response(
                message="Product retrieved successfully",
                status=True,
                data=ProductSerializer(product, context={"request": request}).data,
            ),
            status=http_status.HTTP_200_OK,
        )

    @swagger_auto_schema(
        operation_summary="Soft-Unlist, Archive, or Restore Product (Admin)",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "is_active": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                "availability": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["in_stock", "reserved", "sold"],
                ),
                "reason": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={200: openapi.Response("Product updated")},
    )
    def patch(self, request, product_id):
        from django.shortcuts import get_object_or_404
        from products.models import Product
        from products.serializers import ProductSerializer

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        product = get_object_or_404(
            Product.objects.select_related("merchant", "category"),
            id=product_id,
        )
        payload = _extract_admin_payload(request)
        reason = (payload.get("reason") or "").strip()

        updated_fields = []
        if "is_active" in payload:
            new_active = bool(payload["is_active"])
            if not new_active and not reason:
                return Response(
                    api_response(
                        message="A reason is required when unlisting/archiving a product.",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )
            product.is_active = new_active
            updated_fields.append("is_active")

        if "availability" in payload and payload["availability"] is not None:
            avail = str(payload["availability"]).strip()
            valid_avail = {c[0] for c in Product.AVAILABILITY_CHOICES}
            if avail not in valid_avail:
                return Response(
                    api_response(
                        message=f"Invalid availability. Allowed: {', '.join(sorted(valid_avail))}.",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )
            product.availability = avail
            updated_fields.append("availability")

        if not updated_fields:
            return Response(
                api_response(
                    message="Provide at least one field to update (is_active or availability).",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        product.save(update_fields=updated_fields + ["updated_at"])

        logger.info(
            "Admin %s moderated Product %s | fields=%s | is_active=%s | reason=%s",
            request.user.email,
            product.id,
            updated_fields,
            product.is_active,
            reason or "(none)",
        )

        if "is_active" in updated_fields and not product.is_active and product.merchant:
            try:
                NotificationService.create_notification(
                    user=product.merchant,
                    title="Product Listing Unlisted",
                    message=(
                        f'Your listing "{product.name}" was unlisted by an admin. '
                        f"Reason: {reason}"
                    ),
                    notification_type="warning",
                    related_object=product,
                    related_object_type="Product",
                )
            except Exception as exc:
                logger.warning(f"Failed to notify merchant on product unlist: {exc}")

        return Response(
            api_response(
                message="Product updated successfully",
                status=True,
                data=ProductSerializer(product, context={"request": request}).data,
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminProductBulkStatusView(APIView):
    """
    POST /api/v1/admin/management/products/bulk-status/
    Guardrailed reversible bulk soft-unlist / restore (max 25 items per call).
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Bulk Soft-Unlist or Restore Products (Max 25)",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["product_ids", "is_active"],
            properties={
                "product_ids": openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Schema(type=openapi.TYPE_STRING),
                ),
                "is_active": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                "reason": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={200: openapi.Response("Products updated")},
    )
    def post(self, request):
        from products.models import Product

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        payload = _extract_admin_payload(request)
        product_ids = payload.get("product_ids")
        if not isinstance(product_ids, list) or len(product_ids) == 0:
            return Response(
                api_response(
                    message="product_ids must be a non-empty list of product IDs.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        if len(product_ids) > 25:
            return Response(
                api_response(
                    message="Bulk status updates are capped at 25 products per request.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        if "is_active" not in payload:
            return Response(
                api_response(message="is_active is required.", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        is_active = bool(payload["is_active"])
        reason = (payload.get("reason") or "").strip()
        if not is_active and not reason:
            return Response(
                api_response(
                    message="A reason is required when bulk-unlisting products.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        import uuid as uuid_lib

        validated_ids = []
        for pid in product_ids:
            try:
                validated_ids.append(uuid_lib.UUID(str(pid)))
            except (ValueError, TypeError, AttributeError):
                return Response(
                    api_response(
                        message=f"Invalid product ID format: {pid}",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        qs = Product.objects.filter(id__in=validated_ids)
        matched_ids = [str(pid) for pid in qs.values_list("id", flat=True)]
        updated_count = qs.update(is_active=is_active, updated_at=timezone.now())

        logger.info(
            "Admin %s bulk-updated %d products | is_active=%s | reason=%s | ids=%s",
            request.user.email,
            updated_count,
            is_active,
            reason or "(none)",
            matched_ids,
        )

        return Response(
            api_response(
                message=f"{updated_count} products updated successfully",
                status=True,
                data={
                    "updated_count": updated_count,
                    "product_ids": matched_ids,
                },
            ),
            status=http_status.HTTP_200_OK,
        )


def _serialize_admin_withdrawal(tx):
    """Serialize a withdrawal Transaction for the Admin Withdrawals queue."""
    from users.models import BankAccount

    user = tx.wallet.user if tx.wallet else None
    meta = tx.metadata if isinstance(tx.metadata, dict) else {}

    bank_info = None
    if meta.get("bank_name") or meta.get("account_number"):
        bank_info = {
            "bank_name": meta.get("bank_name"),
            "account_number": meta.get("account_number"),
            "account_name": meta.get("account_name"),
        }
    elif user is not None:
        acct = BankAccount.objects.filter(user=user).order_by("-is_default", "-id").first()
        if acct:
            bank_info = {
                "bank_name": acct.bank_name,
                "account_number": acct.account_number,
                "account_name": acct.account_name,
            }

    return {
        "id": tx.id,
        "reference": tx.reference,
        "amount": str(tx.amount),
        "fee": str(tx.fee),
        "net_amount": str(tx.net_amount),
        "status": tx.status,
        "failure_reason": meta.get("failure_reason") or meta.get("rejection_reason"),
        "user": (
            {
                "id": str(user.id),
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "role": user.active_role.name if user.active_role else None,
            }
            if user
            else None
        ),
        "bank_account": bank_info,
        "created_at": tx.created_at.isoformat() if tx.created_at else None,
        "updated_at": tx.updated_at.isoformat() if tx.updated_at else None,
    }


class AdminWithdrawalListView(APIView):
    """
    GET /api/v1/admin/management/withdrawals/
    List and filter withdrawal/payout requests across the platform.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="List Withdrawals / Payouts (Admin)",
        manual_parameters=[
            openapi.Parameter("status", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("search", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("limit", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
            openapi.Parameter("offset", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=0),
        ],
        responses={200: openapi.Response("Withdrawals list")},
    )
    def get(self, request):
        from users.models import Transaction

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            limit = min(max(int(request.query_params.get("limit", 20)), 1), 100)
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except (ValueError, TypeError):
            return Response(
                api_response(message="Invalid limit or offset.", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        queryset = (
            Transaction.objects.filter(transaction_type="withdrawal")
            .select_related("wallet", "wallet__user", "wallet__user__active_role")
            .order_by("-created_at")
        )

        status_filter = (request.query_params.get("status") or "").strip().lower()
        if status_filter:
            if status_filter == "rejected":
                queryset = queryset.filter(status__in=["cancelled", "failed"])
            else:
                queryset = queryset.filter(status=status_filter)

        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(reference__icontains=search)
                | Q(wallet__user__email__icontains=search)
                | Q(wallet__user__first_name__icontains=search)
                | Q(wallet__user__last_name__icontains=search)
            )

        total_count = queryset.count()
        items = [_serialize_admin_withdrawal(tx) for tx in queryset[offset : offset + limit]]

        return Response(
            api_response(
                message="Withdrawals retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "withdrawals": items,
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminWithdrawalActionView(APIView):
    """
    PATCH /api/v1/admin/management/withdrawals/<withdrawal_id>/
    Approve or reject a pending withdrawal (atomically refunds wallet on reject).
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="Approve or Reject Withdrawal (Admin)",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["action"],
            properties={
                "action": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=["approve", "reject"],
                ),
                "reason": openapi.Schema(type=openapi.TYPE_STRING),
            },
        ),
        responses={200: openapi.Response("Withdrawal updated")},
    )
    def patch(self, request, withdrawal_id):
        from django.db import transaction as db_transaction
        from django.shortcuts import get_object_or_404
        from users.models import Transaction

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        tx = get_object_or_404(
            Transaction.objects.select_related("wallet", "wallet__user"),
            id=withdrawal_id,
            transaction_type="withdrawal",
        )
        if tx.status not in ("pending", "processing"):
            return Response(
                api_response(
                    message=f"Withdrawal is already '{tx.status}' and cannot be modified.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        payload = _extract_admin_payload(request)
        action = (payload.get("action") or "").strip().lower()
        reason = (payload.get("reason") or "").strip()

        if action not in ("approve", "reject"):
            return Response(
                api_response(
                    message="Invalid action. Allowed values: approve, reject.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        if action == "reject" and not reason:
            return Response(
                api_response(
                    message="A reason is required when rejecting a withdrawal.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        with db_transaction.atomic():
            meta = dict(tx.metadata) if isinstance(tx.metadata, dict) else {}
            meta["reviewed_by"] = request.user.email
            meta["reviewed_at"] = timezone.now().isoformat()

            if action == "approve":
                tx.status = "completed"
                if reason:
                    meta["approval_note"] = reason
                tx.metadata = meta
                tx.save(update_fields=["status", "metadata", "updated_at"])
            else:
                tx.status = "cancelled"
                meta["failure_reason"] = reason
                tx.metadata = meta
                tx.save(update_fields=["status", "metadata", "updated_at"])
                if tx.wallet is not None:
                    tx.wallet.credit(
                        tx.amount,
                        description=f"Refund for rejected withdrawal {tx.reference or tx.id}: {reason}",
                    )

        if tx.wallet and tx.wallet.user:
            try:
                NotificationService.create_notification(
                    user=tx.wallet.user,
                    title=(
                        "Withdrawal Approved"
                        if action == "approve"
                        else "Withdrawal Rejected"
                    ),
                    message=(
                        f"Your withdrawal of {tx.amount} has been approved."
                        if action == "approve"
                        else f"Your withdrawal of {tx.amount} was rejected ({reason}) and refunded to your wallet."
                    ),
                    notification_type="success" if action == "approve" else "warning",
                )
            except Exception as exc:
                logger.warning(f"Failed to notify user on withdrawal action: {exc}")

        return Response(
            api_response(
                message=f"Withdrawal {action}d successfully",
                status=True,
                data=_serialize_admin_withdrawal(tx),
            ),
            status=http_status.HTTP_200_OK,
        )


class AdminRentalBookingListView(APIView):
    """
    GET /api/v1/admin/management/rentals/bookings/
    Global oversight of all car rental bookings across the platform.
    """

    permission_classes = [IsAdminUser]

    @swagger_auto_schema(
        operation_summary="List All Rental Bookings (Admin)",
        manual_parameters=[
            openapi.Parameter("status", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("search", openapi.IN_QUERY, type=openapi.TYPE_STRING),
            openapi.Parameter("limit", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
            openapi.Parameter("offset", openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=0),
        ],
        responses={200: openapi.Response("Rental bookings list")},
    )
    def get(self, request):
        from products.serializers import _build_abs_image_url
        from rentals.models import RentalBooking

        status_, err_msg = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=err_msg, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            limit = min(max(int(request.query_params.get("limit", 20)), 1), 100)
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except (ValueError, TypeError):
            return Response(
                api_response(message="Invalid limit or offset.", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        queryset = (
            RentalBooking.objects.select_related(
                "customer",
                "product",
                "product__merchant",
                "product__merchant__merchant_profile",
            )
            .prefetch_related("product__images")
            .order_by("-booked_at")
        )

        status_filter = (request.query_params.get("status") or "").strip().lower()
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(booking_reference__icontains=search)
                | Q(product__name__icontains=search)
                | Q(customer__email__icontains=search)
                | Q(customer__first_name__icontains=search)
                | Q(customer__last_name__icontains=search)
                | Q(product__merchant__email__icontains=search)
            )

        total_count = queryset.count()
        bookings = []
        for booking in queryset[offset : offset + limit]:
            product = booking.product
            first_img = product.images.first() if product else None
            img_url = (
                _build_abs_image_url(first_img.image, request=request)
                if first_img and first_img.image
                else None
            )
            merchant = product.merchant if product else None
            mp = getattr(merchant, "merchant_profile", None) if merchant else None

            bookings.append(
                {
                    "id": str(booking.id),
                    "booking_reference": booking.booking_reference,
                    "status": booking.status,
                    "start_date": booking.start_date.isoformat() if booking.start_date else None,
                    "end_date": booking.end_date.isoformat() if booking.end_date else None,
                    "daily_rate": str(booking.daily_rate),
                    "total_amount": str(booking.total_amount),
                    "pickup_location": booking.pickup_location,
                    "return_location": booking.return_location,
                    "vehicle": (
                        {
                            "id": str(product.id),
                            "name": product.name,
                            "image": img_url,
                        }
                        if product
                        else None
                    ),
                    "customer": (
                        {
                            "id": str(booking.customer.id),
                            "first_name": booking.customer.first_name,
                            "last_name": booking.customer.last_name,
                            "email": booking.customer.email,
                        }
                        if booking.customer
                        else None
                    ),
                    "merchant": (
                        {
                            "id": str(merchant.id),
                            "business_name": (
                                mp.store_name
                                if mp and mp.store_name
                                else (merchant.get_full_name() or merchant.email)
                            ),
                            "email": merchant.email,
                        }
                        if merchant
                        else None
                    ),
                    "created_at": booking.booked_at.isoformat() if booking.booked_at else None,
                }
            )

        return Response(
            api_response(
                message="Rental bookings retrieved successfully",
                status=True,
                data={
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "bookings": bookings,
                },
            ),
            status=http_status.HTTP_200_OK,
        )
