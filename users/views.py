 # flake8: noqa: E501,W293
from users.serializers import MerchantSubscriptionInitSerializer
import logging
import traceback
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import models
from rest_framework import status as http_status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from rest_framework import viewsets, mixins
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from dj_rest_auth.registration.views import SocialLoginView
from .serializers import (
    UserSerializer,
    ChangePasswordSerializer,
    PasswordResetSerializer,
    NotificationSerializer,
    EmailVerificationSerializer,
    MerchantProfileSerializer,
    MechanicProfileSerializer,
    DriverProfileSerializer,
    RiderProfileSerializer,
    DriverLocationUpdateSerializer,
    StepOneRoleSelectionSerializer,
    StepTwoPrimaryUserInfoSerializer,
    StepTwoDriverSubRoleSerializer,
    StepTwoDriverInfoSerializer,
    StepTwoMechanicInfoSerializer,
    StepTwoMerchantInfoSerializer,
    StepThreeEmailVerificationSerializer,
    StepFourPrimaryUserCarDetailsSerializer,
    StepFourDriverDetailsSerializer,
    StepFourMerchantDetailsSerializer,
    StepFourMechanicDetailsSerializer,
    StepFivePasswordSerializer,
    CustomTokenObtainPairSerializer,
    ContactMessageCreateSerializer,
    EmailSubscriptionCreateSerializer,
    ContactMessageSerializer,
    EmailSubscriptionSerializer,
    MerchantSubscriptionInitResponseSerializer,
    VehicleRentalProfileSerializer,
    StepFourVehicleRentalDetailsSerializer,
    NINVerificationRequestSerializer,
    NINVerificationRecordSerializer,
    NINStatusResponseSerializer,
    GoogleAuthSerializer,
)
from users.didit_service import DiditVerificationService
from users.services import NotificationService
from django.core.files.storage import default_storage
from ogamechanic.modules.utils import (
    api_response,
    incoming_request_checks,
    get_incoming_request_checks,
)
from ogamechanic.modules.paginations import CustomLimitOffsetPagination
from .throttling import UserRateThrottle, AuthRateThrottle
import jwt
from django.conf import settings
from ogamechanic.modules.exceptions import raise_serializer_error_msg

# from ogamechanic.modules.email_validation import DisposableEmailValidator
from users.models import UserActivityLog

# from .services import NotificationService
from django.utils import timezone
from rest_framework import parsers
from rest_framework import permissions
from .serializers import MechanicReviewSerializer
from .models import MechanicReview
from .serializers import DriverReviewSerializer
from .models import DriverReview
from .models import Device
from .models import (
    Notification,
    Wallet,
    Transaction,
    BankAccount,
    Role,
    DriverProfile,
    RiderProfile,
    MerchantProfile,
    MechanicProfile,
    VehicleRentalProfile,
    UserVehicle,
    UserVehicleImage,
    NINVerification,
)
from .serializers import (
    WalletSerializer,
    TransactionSerializer,
    TransactionListSerializer,
    BankAccountSerializer,
    BankAccountCreateSerializer,
    WalletTopUpSerializer,
    WalletWithdrawalSerializer,
    PaystackWebhookSerializer,
    RoleSerializer,
    UserEarningsSerializer,
    WithdrawalTransactionSerializer,
    UserVehicleSerializer,
    UserVehicleSwaggerSerializer,
)


logger = logging.getLogger(__name__)


def _is_missing_kyc_value(value):
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    # Handle Managers and QuerySets
    if hasattr(value, "exists"):
        return not value.exists()
    return False


def _compute_kyc(profile, required_fields):
    if profile is None:
        return {
            "profile_exists": False,
            "is_complete": False,
            "missing_fields": list(required_fields),
            "missing_count": len(required_fields),
        }

    missing = []
    for field in required_fields:
        if not hasattr(profile, field):
            missing.append(field)
            continue

        value = getattr(profile, field)

        if _is_missing_kyc_value(value):
            missing.append(field)
            continue

        if hasattr(value, "name") and _is_missing_kyc_value(value.name):
            missing.append(field)

    return {
        "profile_exists": True,
        "is_complete": len(missing) == 0,
        "missing_fields": missing,
        "missing_count": len(missing),
        "nin_is_verified": getattr(profile, "nin_is_verified", False),
    }


def _compute_kyc_from_dict(profile_dict, required_fields):
    if profile_dict is None:
        return {
            "profile_exists": False,
            "is_complete": False,
            "missing_fields": list(required_fields),
            "missing_count": len(required_fields),
            "nin_is_verified": False,
        }

    missing = []
    for field in required_fields:
        if field not in profile_dict:
            missing.append(field)
            continue
        value = profile_dict.get(field)
        if _is_missing_kyc_value(value):
            missing.append(field)

    return {
        "profile_exists": True,
        "is_complete": len(missing) == 0,
        "missing_fields": missing,
        "missing_count": len(missing),
        "nin_is_verified": profile_dict.get("nin_is_verified", False),
    }


MERCHANT_KYC_REQUIRED_FIELDS = [
    "location",
    "state",
    "lga",
    "store_name",
    # "cac_number",
    # "cac_document",
    "selfie",
    "nin_number",
]

VEHICLE_RENTAL_KYC_REQUIRED_FIELDS = [
    "location",
    "company_name",
    # "cac_number",
    # "cac_document",
    "selfie",
    "nin_number",
]

MECHANIC_KYC_REQUIRED_FIELDS = [
    "location",
    "latitude",
    "longitude",
    "selfie",
    "nin_number",
    # "vehicle_expertise",
]

DRIVER_KYC_REQUIRED_FIELDS = [
    "full_name",
    "phone_number",
    "city",
    "date_of_birth",
    "gender",
    "state",
    "location",
    "latitude",
    "longitude",
    "selfie",
    "license_number",
    "license_issue_date",
    "license_expiry_date",
    "license_front_image",
    "license_back_image",
    "vin",
    "vehicle_name",
    "plate_number",
    "vehicle_model",
    "vehicle_color",
    "vehicle_photo_front",
    "vehicle_photo_back",
    "vehicle_photo_right",
    "vehicle_photo_left",
    "government_id_front",
    "government_id_back",
    "vehicle_type",
    "vehicle_registration_number",
    "insurance_document",
    "nin_number",
]

RIDER_KYC_REQUIRED_FIELDS = [
    "full_name",
    "phone_number",
    "date_of_birth",
    "gender",
    "city",
    "state",
    "location",
    "latitude",
    "longitude",
    "selfie",
    "ride_photo_front",
    "ride_photo_back",
    "government_id_front",
    "government_id_back",
    "nin_number",
]

User = get_user_model()


# UserRegistrationView has been removed in favor of StepByStepRegistrationView
# All new user registration should use the step-by-step flow at /api/users/register/step/<step>/  # noqa


class UserRegistrationView(APIView):
    """
    Unified user registration endpoint.

    This endpoint provides a simple, single-step registration flow for users.
    It creates a user account with basic information and assigns a role.

    **Features:**
    - Single API call registration
    - Email validation and verification
    - Password strength validation
    - Role assignment
    - Automatic JWT token generation
    - Email verification code sent automatically

    **Required Fields:**
    - email: Valid email address
    - password: Strong password (min 8 chars, uppercase, lowercase, number)
    - confirm_password: Must match password
    - first_name: User's first name
    - last_name: User's last name
    - phone_number: Valid phone number
    - role: Role name (primary_user, driver, merchant, mechanic)

    **Response:**
    - Returns JWT access and refresh tokens
    - Returns user information
    - Sends verification email with code
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_summary="Register New User",
        operation_description="""
        Register a new user account with basic information.
        
        **Process:**
        1. Validates all input data
        2. Checks if email is already registered
        3. Creates user account with provided information
        4. Assigns selected role to user
        5. Sends email verification code
        6. Returns JWT tokens for immediate login
        
        **Password Requirements:**
        - Minimum 8 characters
        - At least one uppercase letter
        - At least one lowercase letter
        - At least one number
        - At least one special character
        
        **Phone Number Format:**
        - Nigerian phone numbers accepted
        - Format: 080XXXXXXXX or +234XXXXXXXXXX
        
        **Role Selection:**
        - Accepted roles: primary_user, driver, merchant, mechanic
        
        **Note:** After registration, users with roles like merchant, mechanic,
        or driver will need to complete their profile using the respective
        profile management endpoints.
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=[
                "email",
                "password",
                "confirm_password",
                "first_name",
                "last_name",
                "phone_number",
                "role",
            ],
            properties={
                "email": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    format="email",
                    description="Valid email address",
                    example="user@example.com",
                ),
                "password": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    format="password",
                    description="Strong password (min 8 chars)",
                    example="SecurePass123!",
                ),
                "confirm_password": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    format="password",
                    description="Must match password",
                    example="SecurePass123!",
                ),
                "first_name": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="User first name",
                    example="John",
                ),
                "last_name": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="User last name",
                    example="Doe",
                ),
                "phone_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Valid Nigerian phone number",
                    example="08012345678",
                ),
                "role": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Role name (primary_user, driver, merchant, mechanic)",
                    example="primary_user",
                ),
            },
        ),
        responses={
            201: openapi.Response(
                description="User registered successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Registration successful! Verification email sent.",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "access": openapi.Schema(
                                    type=openapi.TYPE_STRING,
                                    description="JWT access token",
                                ),
                                "refresh": openapi.Schema(
                                    type=openapi.TYPE_STRING,
                                    description="JWT refresh token",
                                ),
                                "user": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "id": openapi.Schema(type=openapi.TYPE_STRING),
                                        "email": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "first_name": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "last_name": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "phone_number": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "role": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "is_verified": openapi.Schema(
                                            type=openapi.TYPE_BOOLEAN
                                        ),
                                    },
                                ),
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Invalid input data",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING, example="Validation error"
                        ),
                        "errors": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            description="Field-specific validation errors",
                        ),
                    },
                ),
            ),
            409: openapi.Response(
                description="User already exists",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User with this email already exists",
                        ),
                    },
                ),
            ),
            429: openapi.Response(
                description="Too many requests",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Rate limit exceeded. Please try again later.",
                        ),
                    },
                ),
            ),
        },
    )
    def post(self, request):
        """Handle user registration"""
        try:
            # Extract data from request
            data = request.data

            # Validate required fields
            required_fields = [
                "email",
                "password",
                "confirm_password",
                "first_name",
                "last_name",
                "phone_number",
                "role",
            ]

            missing_fields = [
                field
                for field in required_fields
                if field not in data or not data.get(field)
            ]

            if missing_fields:
                return Response(
                    api_response(
                        message=(
                            f"Missing required fields: " f"{', '.join(missing_fields)}"
                        ),
                        status=False,
                        errors={"missing_fields": missing_fields},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Extract and validate data
            email = data.get("email", "").lower().strip()
            password = data.get("password")
            confirm_password = data.get("confirm_password")
            first_name = data.get("first_name", "").strip()
            last_name = data.get("last_name", "").strip()
            phone_number = data.get("phone_number", "").strip()
            role_name = data.get("role", "").lower().strip()

            # Validate email format
            try:
                from django.core.validators import (
                    validate_email as django_validate_email,
                )

                django_validate_email(email)
            except ValidationError:
                return Response(
                    api_response(
                        message="Invalid email format",
                        status=False,
                        errors={"email": ["Enter a valid email address"]},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Check if user already exists
            if User.objects.filter(email=email).exists():
                return Response(
                    api_response(
                        message="User with this email already exists",
                        status=False,
                        errors={"email": ["This email is already registered"]},
                    ),
                    status=http_status.HTTP_409_CONFLICT,
                )

            # Validate password match
            if password != confirm_password:
                return Response(
                    api_response(
                        message="Passwords do not match",
                        status=False,
                        errors={"confirm_password": ["Passwords must match"]},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Validate password strength
            try:
                validate_password(password)
            except ValidationError as e:
                return Response(
                    api_response(
                        message="Password does not meet requirements",
                        status=False,
                        errors={"password": list(e.messages)},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Validate and format phone number
            try:
                from ogamechanic.modules.utils import format_phone_number

                formatted_phone = format_phone_number(phone_number)
            except Exception as e:
                return Response(
                    api_response(
                        message="Invalid phone number format",
                        status=False,
                        errors={"phone_number": [str(e)]},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Validate role
            valid_roles = ["primary_user", "driver", "merchant", "mechanic", "rider", "vehicle_rental"]
            if role_name not in valid_roles:
                return Response(
                    api_response(
                        message="Invalid role selected",
                        status=False,
                        errors={
                            "role": [
                                f"Role must be one of: {', '.join(valid_roles)}"
                            ]
                        },
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            try:
                role = Role.objects.get(name=role_name)
            except Role.DoesNotExist:
                return Response(
                    api_response(
                        message=f"Role '{role_name}' not found in database",
                        status=False,
                        errors={"role": ["Role does not exist"]},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Create user
            user_data = {
                "email": email,
                "first_name": first_name,
                "last_name": last_name,
                "phone_number": formatted_phone,
                "is_active": True,
                "is_verified": False,  # User needs to verify email
            }

            # Create the user
            user = User.objects.create_user(password=password, **user_data)

            # Assign role
            user.roles.add(role)
            user.active_role = role
            user.save()

            # Generate verification code
            import random
            from django.core.cache import cache

            verification_code = str(random.randint(100000, 999999))

            # Store verification code in cache (expires in 15 minutes)
            cache_key = f"email_verification_{email}"
            cache.set(cache_key, verification_code, timeout=900)  # 15 min

            # Log verification code
            logger.info(f"Verification code for {email}: {verification_code}")
            print(f"Verification code for {email}: {verification_code}")

            # Send verification email
            try:
                from .tasks import send_step_by_step_verification_email

                send_step_by_step_verification_email.delay(email, verification_code)
            except Exception as e:
                logger.error(f"Failed to send verification email: {e}")

            # Generate JWT tokens
            refresh = RefreshToken.for_user(user)
            access_token = str(refresh.access_token)
            refresh_token = str(refresh)

            # Prepare response data
            user_data_response = {
                "id": str(user.id),
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "phone_number": user.phone_number,
                "role": role.name,
                "is_verified": user.is_verified,
            }

            # Log user activity
            try:
                UserActivityLog.objects.create(
                    user=user,
                    action="user_registered",
                    details=f"User registered with role: {role.name}",
                )
            except Exception as e:
                logger.error(f"Failed to log user activity: {e}")

            return Response(
                api_response(
                    message=(
                        "Registration successful! "
                        "A 6-digit verification code has been sent to your email."
                    ),
                    status=True,
                    data={
                        "access": access_token,
                        "refresh": refresh_token,
                        "user": user_data_response,
                        "verification_required": True,
                        "verification_info": {
                            "message": (
                                "Please verify your email using the code sent. "
                                "Code expires in 15 minutes."
                            ),
                            "verify_endpoint": "/api/users/verify-email-code/",
                            "resend_endpoint": "/api/users/resend-verification-code/",
                        },
                    },
                ),
                status=http_status.HTTP_201_CREATED,
            )

        except Exception as e:
            logger.error(f"Registration error: {str(e)}\n{traceback.format_exc()}")
            return Response(
                api_response(message=f"Registration failed: {str(e)}", status=False),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class GoogleLogin(APIView):
    """
    Google Authentication (Sign Up & Login) endpoint.

    Allows mobile and web clients to sign up or log in using Google.
    Accepts:
      - `id_token` (recommended for Google Sign-In SDK / Identity Services)
      - `credential` (used by Google One Tap)
      - `access_token` (Google OAuth2 access token)
      - `code` (Google OAuth2 authorization code)
      - `role` (optional, for new signups: 'primary_user', 'driver', 'rider', 'mechanic', 'merchant', 'vehicle_rental')
      - `phone_number` (optional, for new signups)

    Returns JWT access & refresh tokens, user profile data, and whether the account was newly created.
    """

    permission_classes = [AllowAny]
    throttle_classes = []

    @swagger_auto_schema(
        operation_summary="Google Sign Up & Login",
        operation_description=(
            "Authenticate or register a user using Google OAuth/Identity Services.\n\n"
            "Clients should send the `id_token` (or `credential` from Google One Tap, or `access_token`).\n"
            "For new users, `role` can be provided (defaults to `primary_user`)."
        ),
        request_body=GoogleAuthSerializer,
        responses={
            200: openapi.Response(
                description="Google login successful (existing user)",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "access": openapi.Schema(type=openapi.TYPE_STRING),
                                "refresh": openapi.Schema(type=openapi.TYPE_STRING),
                                "is_new_user": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN
                                ),
                                "user": openapi.Schema(
                                    type=openapi.TYPE_OBJECT
                                ),
                            },
                        ),
                    },
                ),
            ),
            201: openapi.Response(
                description="Google sign up successful (new user created)",
            ),
            400: "Invalid Google token, missing fields, or invalid role",
            403: "User account is disabled",
        },
    )
    def post(self, request, *args, **kwargs):
        # Extract payload: handle both direct JSON and wrapped {"data": {...}}
        raw_data = request.data
        if (
            isinstance(raw_data, dict)
            and "data" in raw_data
            and isinstance(raw_data["data"], dict)
        ):
            payload = raw_data["data"]
        else:
            payload = raw_data

        serializer = GoogleAuthSerializer(data=payload)
        if not serializer.is_valid():
            return Response(
                api_response(
                    message="Validation error",
                    status=False,
                    errors=serializer.errors,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data
        id_token_str = (
            validated_data.get("id_token")
            or validated_data.get("credential")
        )
        access_token_str = validated_data.get("access_token")
        code = validated_data.get("code")
        redirect_uri = validated_data.get("redirect_uri")
        role_name = validated_data.get("role", "primary_user")
        phone_number = validated_data.get("phone_number")

        from users.google_auth_service import (
            verify_google_token,
            exchange_code_for_tokens,
            authenticate_or_register_google_user,
        )

        # Exchange authorization code if provided
        if not id_token_str and not access_token_str and code:
            try:
                tokens = exchange_code_for_tokens(
                    code, redirect_uri=redirect_uri
                )
                id_token_str = tokens.get("id_token")
                access_token_str = tokens.get("access_token")
            except Exception as e:
                return Response(
                    api_response(
                        message=f"Failed to exchange Google authorization code: {str(e)}",
                        status=False,
                        errors={"code": [str(e)]},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        token_to_verify = id_token_str or access_token_str

        # Verify token with Google
        try:
            google_info = verify_google_token(token_to_verify)
        except Exception as e:
            return Response(
                api_response(
                    message=f"Invalid Google token: {str(e)}",
                    status=False,
                    errors={"token": [str(e)]},
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Authenticate or register user
        try:
            user, is_new_user = authenticate_or_register_google_user(
                google_info=google_info,
                role_name=role_name,
                phone_number=phone_number,
            )
        except PermissionDenied as e:
            return Response(
                api_response(message=str(e), status=False),
                status=http_status.HTTP_403_FORBIDDEN,
            )
        except Exception as e:
            return Response(
                api_response(
                    message=f"Google authentication failed: {str(e)}",
                    status=False,
                    errors={"error": [str(e)]},
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Generate JWT tokens
        refresh = RefreshToken.for_user(user)
        access_jwt = str(refresh.access_token)
        refresh_jwt = str(refresh)

        # Log user activity
        try:
            UserActivityLog.objects.create(
                user=user,
                action="google_signup" if is_new_user else "google_login",
                description=(
                    f"User {'signed up' if is_new_user else 'logged in'} via Google "
                    f"(email: {user.email}, role: {user.active_role.name if user.active_role else 'none'})"
                ),
                ip_address=request.META.get("REMOTE_ADDR"),
                object_type="User",
                object_id=str(user.id),
                severity="low",
            )
        except Exception as log_err:
            logger.warning(
                f"Failed to log user activity for Google auth: {log_err}"
            )

        # Return standardized response
        response_data = {
            "access": access_jwt,
            "refresh": refresh_jwt,
            "user": UserSerializer(user).data,
            "is_new_user": is_new_user,
        }

        success_message = (
            "Google sign up successful"
            if is_new_user
            else "Google login successful"
        )
        status_code = (
            http_status.HTTP_201_CREATED
            if is_new_user
            else http_status.HTTP_200_OK
        )

        return Response(
            api_response(
                message=success_message,
                status=True,
                data=response_data,
            ),
            status=status_code,
        )



class VerifyEmailCodeView(APIView):
    """
    Verify email using 6-digit code sent during registration.

    This endpoint allows users to verify their email address using the
    6-digit verification code sent to their email during registration.

    **Required Fields:**
    - email: The email address to verify
    - code: The 6-digit verification code

    **Response:**
    - Success message if code is valid
    - Error message if code is invalid or expired
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_summary="Verify Email with Code",
        operation_description="""
        Verify user email address using the 6-digit code sent during registration.
        
        **Process:**
        1. User receives 6-digit code via email after registration
        2. User submits email and code to this endpoint
        3. System validates the code
        4. If valid, marks user's email as verified
        
        **Code Expiration:**
        - Verification codes expire after 15 minutes
        - Request a new code if expired
        
        **Note:** Users can still use the API with unverified email,
        but some features may be restricted until verification.
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["email", "code"],
            properties={
                "email": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    format="email",
                    description="Email address to verify",
                    example="user@example.com",
                ),
                "code": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="6-digit verification code",
                    example="123456",
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Email verified successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Email verified successfully!",
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Invalid or expired code",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Invalid or expired verification code",
                        ),
                    },
                ),
            ),
            404: openapi.Response(
                description="User not found",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User with this email not found",
                        ),
                    },
                ),
            ),
        },
    )
    def post(self, request):
        """Verify email with 6-digit code"""
        try:
            from django.core.cache import cache

            # Extract data
            email = request.data.get("email", "").lower().strip()
            code = request.data.get("code", "").strip()

            # Validate required fields
            if not email or not code:
                return Response(
                    api_response(
                        message="Email and code are required",
                        status=False,
                        errors={
                            "missing_fields": [
                                f for f in ["email", "code"] if not request.data.get(f)
                            ]
                        },
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Check if user exists
            try:
                user = User.objects.get(email=email)
            except User.DoesNotExist:
                return Response(
                    api_response(
                        message="User with this email not found", status=False
                    ),
                    status=http_status.HTTP_404_NOT_FOUND,
                )

            # Check if already verified
            if user.is_verified:
                return Response(
                    api_response(message="Email is already verified", status=True),
                    status=http_status.HTTP_200_OK,
                )

            # Get stored verification code from cache
            cache_key = f"email_verification_{email}"
            stored_code = cache.get(cache_key)

            if not stored_code:
                return Response(
                    api_response(
                        message=(
                            "Verification code expired or not found. "
                            "Please request a new code."
                        ),
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Verify code
            if code != stored_code:
                return Response(
                    api_response(message="Invalid verification code", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Mark user as verified
            user.is_verified = True
            user.save()

            # Delete the verification code from cache
            cache.delete(cache_key)

            # Log activity
            try:
                UserActivityLog.objects.create(
                    user=user,
                    action="email_verified",
                    details="Email verified successfully",
                )
            except Exception as e:
                logger.error(f"Failed to log verification activity: {e}")

            return Response(
                api_response(message="Email verified successfully!", status=True),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(
                f"Email verification error: {str(e)}\n{traceback.format_exc()}"
            )
            return Response(
                api_response(message=f"Verification failed: {str(e)}", status=False),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ResendVerificationCodeView(APIView):
    """
    Resend verification code to user's email.

    This endpoint allows users to request a new verification code
    if their previous code expired or was lost.

    **Required Fields:**
    - email: The email address to send code to

    **Response:**
    - Success message with new code sent
    - Error if user not found or already verified
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_summary="Resend Verification Code",
        operation_description="""
        Request a new verification code to be sent to the email address.
        
        **Use Cases:**
        - Previous code expired (15 minutes)
        - Code was not received
        - Code was lost
        
        **Rate Limiting:**
        - Subject to rate limiting to prevent abuse
        - Wait a few minutes between requests
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["email"],
            properties={
                "email": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    format="email",
                    description="Email address to send code to",
                    example="user@example.com",
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Verification code sent",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Verification code sent to your email",
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Email already verified",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Email is already verified",
                        ),
                    },
                ),
            ),
            404: openapi.Response(description="User not found"),
        },
    )
    def post(self, request):
        """Resend verification code"""
        try:
            from django.core.cache import cache
            import random

            # Extract email
            email = request.data.get("email", "").lower().strip()

            if not email:
                return Response(
                    api_response(message="Email is required", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Check if user exists
            try:
                user = User.objects.get(email=email)
            except User.DoesNotExist:
                return Response(
                    api_response(
                        message="User with this email not found", status=False
                    ),
                    status=http_status.HTTP_404_NOT_FOUND,
                )

            # Check if already verified
            if user.is_verified:
                return Response(
                    api_response(message="Email is already verified", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Generate new verification code
            verification_code = str(random.randint(100000, 999999))

            # Store in cache (expires in 15 minutes)
            cache_key = f"email_verification_{email}"
            cache.set(cache_key, verification_code, timeout=900)

            # Log verification code
            logger.info(f"New verification code for {email}: {verification_code}")
            print(f"New verification code for {email}: {verification_code}")

            # Send verification email
            try:
                from .tasks import send_step_by_step_verification_email

                send_step_by_step_verification_email.delay(email, verification_code)
            except Exception as e:
                logger.error(f"Failed to send verification email: {e}")

            return Response(
                api_response(
                    message="Verification code sent to your email", status=True
                ),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(f"Resend code error: {str(e)}\n{traceback.format_exc()}")
            return Response(
                api_response(
                    message=f"Failed to resend code: {str(e)}",
                    status=False,
                    errors={"error": [str(e)]},
                ),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class SwitchRoleView(APIView):
    """
    Allow authenticated users to add/switch to a new role.

    After switching to a new role, users must complete the role-specific
    verification/registration process (e.g., create merchant/mechanic/driver profile).
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [UserRateThrottle]

    @swagger_auto_schema(
        operation_summary="Add/Switch User Role",
        operation_description="""
        Add a new role to user account or switch active role.
        
        **Process:**
        1. User requests to add/switch to a new role
        2. System validates the role
        3. Role is added to user's roles (if not already present)
        4. Active role is switched to the new role
        5. User must complete role-specific profile setup
        
        **Available Roles:**
        - primary_user: Regular user
        - driver: Driver/Rider
        - merchant: Merchant/Seller
        - mechanic: Mechanic/Service provider
        - vehicle_rental: Vehicle Rental Provider
        
        **Next Steps After Role Switch:**
        - **merchant**: Complete profile at `/api/users/profile/merchant/`
        - **mechanic**: Complete profile at `/api/users/profile/mechanic/`
        - **driver**: Complete profile at `/api/users/profile/driver/`
        - **vehicle_rental**: Complete profile at `/api/users/profile/vehicle-rental/`
        - **primary_user**: No additional setup required
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["role"],
            properties={
                "role": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Role name to switch to",
                    example="merchant",
                    enum=["primary_user", "driver", "merchant", "mechanic", "vehicle_rental"],
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Role switched successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Role switched to merchant successfully",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "current_role": openapi.Schema(
                                    type=openapi.TYPE_STRING, example="merchant"
                                ),
                                "all_roles": openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Schema(type=openapi.TYPE_STRING),
                                ),
                                "profile_required": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN, example=True
                                ),
                                "profile_endpoint": openapi.Schema(
                                    type=openapi.TYPE_STRING,
                                    example="/api/users/profile/merchant/",
                                ),
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(description="Invalid role"),
            401: openapi.Response(description="Authentication required"),
        },
    )
    def post(self, request):
        """Switch user role"""
        try:
            user = request.user
            role_name = request.data.get("role", "").lower().strip()

            if not role_name:
                return Response(
                    api_response(message="Role is required", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Validate role
            valid_roles = ["primary_user", "driver", "merchant", "mechanic", 'rider', 'vehicle_rental']
            if role_name not in valid_roles:
                return Response(
                    api_response(
                        message="Invalid role selected",
                        status=False,
                        errors={
                            "role": [f'Role must be one of: {", ".join(valid_roles)}']
                        },
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Get role object J
            try:
                role = Role.objects.get(name=role_name)
            except Role.DoesNotExist:
                return Response(
                    api_response(
                        message=f"Role '{role_name}' not found in database",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Check if user already has this role
            role_added = False
            print(f"User {user.email} switching to role {role_name}")
            print(
                f"User current roles: {[r.name for r in user.roles.all()]}"
            )

            if not user.roles.filter(id=role.id).exists():
                user.roles.add(role)
                role_added = True
                print(f"Role {role_name} added to user {user.email}")

                # Create basic profile for newly added role
                if role_name == "merchant":
                    from users.models import MerchantProfile
                    profile, created = MerchantProfile.objects.get_or_create(user=user)
                    print(
                        f"Merchant profile for user {user.email}: created={created}"
                    )
                elif role_name == "mechanic":
                    from users.models import MechanicProfile
                    profile, created = MechanicProfile.objects.get_or_create(user=user)
                    print(
                        f"Mechanic profile for user {user.email}: created={created}"
                    )
                elif role_name == "driver":
                    from users.models import DriverProfile
                    profile, created = DriverProfile.objects.get_or_create(user=user)
                    print(
                        f"Driver profile for user {user.email}: created={created}"
                    )
                elif role_name == "rider":
                    from users.models import RiderProfile
                    profile, created = RiderProfile.objects.get_or_create(user=user)
                    print(
                        f"Rider profile for user {user.email}: created={created}"
                    )
                elif role_name == "vehicle_rental":
                    from users.models import VehicleRentalProfile
                    profile, created = VehicleRentalProfile.objects.get_or_create(user=user)
                    print(
                        f"Vehicle rental profile for user {user.email}: created={created}"
                    )
            else:
                print(f"User {user.email} already has role {role_name}")

            # Switch active role
            user.active_role = role
            user.save()

            # Check if profile exists for this role
            profile_required = False
            profile_endpoint = None
            profile_exists = False

            if role_name == "merchant":
                profile_exists = hasattr(user, "merchant_profile")
                profile_required = not profile_exists
                profile_endpoint = "/api/users/profile/merchant/"
                print(f"Merchant profile exists for {user.email}: {profile_exists}")

                # Create basic merchant profile if it doesn't exist (fallback)
                if not profile_exists:
                    from users.models import MerchantProfile
                    MerchantProfile.objects.create(user=user)
                    profile_exists = True
                    print(f"Fallback: Created merchant profile for user {user.email}")

            elif role_name == "mechanic":
                profile_exists = hasattr(user, "mechanic_profile")
                profile_required = not profile_exists
                profile_endpoint = "/api/users/profile/mechanic/"
                print(f"Mechanic profile exists for {user.email}: {profile_exists}")

                # Create basic mechanic profile if it doesn't exist (fallback)
                if not profile_exists:
                    from users.models import MechanicProfile
                    MechanicProfile.objects.create(user=user)
                    profile_exists = True
                    print(f"Fallback: Created mechanic profile for user {user.email}")

            elif role_name == "driver":
                profile_exists = hasattr(user, "driver_profile")
                profile_required = not profile_exists
                profile_endpoint = "/api/users/profile/driver/"
                logger.info(f"Driver profile exists for {user.email}: {profile_exists}")

                # Create basic driver profile if it doesn't exist (fallback)
                if not profile_exists:
                    from users.models import DriverProfile
                    DriverProfile.objects.create(user=user)
                    profile_exists = True
                    logger.info(f"Fallback: Created driver profile for user {user.email}")
            
            elif role_name == "vehicle_rental":
                profile_exists = hasattr(user, "vehicle_rental_profile")
                profile_required = not profile_exists
                profile_endpoint = "/api/users/profile/vehicle-rental/"
                logger.info(f"Vehicle rental profile exists for {user.email}: {profile_exists}")

                if not profile_exists:
                    from users.models import VehicleRentalProfile
                    VehicleRentalProfile.objects.create(user=user)
                    profile_exists = True
                    logger.info(f"Fallback: Created vehicle rental profile for user {user.email}")

            elif role_name == "rider":
                profile_exists = hasattr(user, "rider_profile")
                profile_required = not profile_exists
                profile_endpoint = "/api/users/profile/rider/"
                logger.info(f"Rider profile exists for {user.email}: {profile_exists}")

                # Create basic driver profile if it doesn't exist (fallback)
                if not profile_exists:
                    from users.models import RiderProfile
                    RiderProfile.objects.create(user=user)
                    profile_exists = True
                    logger.info(f"Fallback: Created rider profile for user {user.email}")

            # Role-specific KYC
            kyc = None
            if role_name == "merchant":
                kyc = _compute_kyc(
                    getattr(user, "merchant_profile", None),
                    MERCHANT_KYC_REQUIRED_FIELDS,
                )
            elif role_name == "mechanic":
                kyc = _compute_kyc(
                    getattr(user, "mechanic_profile", None),
                    MECHANIC_KYC_REQUIRED_FIELDS,
                )
            elif role_name == "driver":
                kyc = _compute_kyc(
                    getattr(user, "driver_profile", None),
                    DRIVER_KYC_REQUIRED_FIELDS,
                )

            elif role_name == "rider":
                kyc = _compute_kyc(
                    getattr(user, "rider_profile", None),
                    RIDER_KYC_REQUIRED_FIELDS,
                )
            elif role_name == "vehicle_rental":
                kyc = _compute_kyc(
                    getattr(user, "vehicle_rental_profile", None),
                    VEHICLE_RENTAL_KYC_REQUIRED_FIELDS,
                )

            # Log activity
            try:
                action = "role_added" if role_added else "role_switched"
                UserActivityLog.objects.create(
                    user=user,
                    action=action,
                    description=f"User switched to role: {role_name}",
                )
            except Exception as e:
                logger.error(f"Failed to log role switch: {e}")

            # Get all user roles
            all_roles = [r.name for r in user.roles.all()]

            message = f"Role switched to {role_name} successfully"
            if role_added:
                message = f"Role {role_name} added and activated successfully"

            # Update message based on profile status
            if role_added and profile_exists:
                message += f". {role_name.capitalize()} profile created. Please complete your profile details."
            elif profile_required and profile_exists:
                message += f". {role_name.capitalize()} profile created. Please complete your profile details."
            elif profile_required:
                message += f". Please complete your {role_name} profile."

            return Response(
                api_response(
                    message=message,
                    status=True,
                    data={
                        "current_role": role_name,
                        "all_roles": all_roles,
                        "profile_required": profile_required,
                        "profile_endpoint": profile_endpoint,
                        "profile_exists": profile_exists,
                        "kyc": kyc,
                    },
                ),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(f"Role switch error: {str(e)}\n{traceback.format_exc()}")
            return Response(
                api_response(message=f"Failed to switch role: {str(e)}", status=False),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class MerchantFollowView(APIView):
    """
    Follow/Unfollow merchants and check follow status.
    """

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Follow/Unfollow Merchant",
        operation_description="""
        Follow or unfollow a merchant.
        
        **Actions:**
        - `follow`: Start following a merchant
        - `unfollow`: Stop following a merchant
        
        **Use Cases:**
        - Users can follow merchants to get updates
        - Users can unfollow merchants they no longer want to track
        - Cannot follow yourself
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["merchant_id", "action"],
            properties={
                "merchant_id": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="UUID of the merchant to follow/unfollow",
                    example="123e4567-e89b-12d3-a456-426614174000",
                ),
                "action": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Action to perform",
                    example="follow",
                    enum=["follow", "unfollow"],
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Action completed successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Successfully followed merchant",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "is_following": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN, example=True
                                ),
                                "followers_count": openapi.Schema(
                                    type=openapi.TYPE_INTEGER, example=150
                                ),
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(description="Invalid request"),
            404: openapi.Response(description="Merchant not found"),
        },
    )
    def post(self, request):
        """Follow or unfollow a merchant"""
        try:
            from products.models import FollowMerchant

            user = request.user
            merchant_id = request.data.get("merchant_id")
            action = request.data.get("action", "").lower()

            # Validate inputs
            if not merchant_id or not action:
                return Response(
                    api_response(
                        message="merchant_id and action are required", status=False
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            if action not in ["follow", "unfollow"]:
                return Response(
                    api_response(
                        message="Action must be 'follow' or 'unfollow'", status=False
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Get merchant user
            try:
                merchant = User.objects.get(id=merchant_id)
            except User.DoesNotExist:
                return Response(
                    api_response(message="Merchant not found", status=False),
                    status=http_status.HTTP_404_NOT_FOUND,
                )

            # Check if merchant has merchant role
            if not merchant.roles.filter(name="merchant").exists():
                return Response(
                    api_response(message="User is not a merchant", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Cannot follow yourself
            if user.id == merchant.id:
                return Response(
                    api_response(message="You cannot follow yourself", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Perform action
            if action == "follow":
                follow, created = FollowMerchant.objects.get_or_create(
                    user=user, merchant=merchant
                )
                if created:
                    message = "Successfully followed merchant"
                else:
                    message = "You are already following this merchant"
            else:  # unfollow
                deleted_count = FollowMerchant.objects.filter(
                    user=user, merchant=merchant
                ).delete()[0]

                if deleted_count > 0:
                    message = "Successfully unfollowed merchant"
                else:
                    message = "You were not following this merchant"

            # Get updated follow status
            is_following = FollowMerchant.objects.filter(
                user=user, merchant=merchant
            ).exists()

            # Get followers count
            followers_count = FollowMerchant.objects.filter(merchant=merchant).count()

            return Response(
                api_response(
                    message=message,
                    status=True,
                    data={
                        "is_following": is_following,
                        "followers_count": followers_count,
                    },
                ),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(f"Follow merchant error: {str(e)}\n{traceback.format_exc()}")
            return Response(
                api_response(
                    message=f"Failed to process request: {str(e)}", status=False
                ),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @swagger_auto_schema(
        operation_summary="Check if Following Merchant",
        operation_description="""
        Check if the authenticated user is following a specific merchant.
        
        **Query Parameters:**
        - `merchant_id`: UUID of the merchant to check
        
        **Returns:**
        - Follow status (true/false)
        - Merchant's total followers count
        - Merchant basic info
        """,
        manual_parameters=[
            openapi.Parameter(
                "merchant_id",
                openapi.IN_QUERY,
                description="UUID of the merchant",
                type=openapi.TYPE_STRING,
                required=True,
            )
        ],
        responses={
            200: openapi.Response(
                description="Follow status retrieved",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "is_following": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN, example=True
                                ),
                                "followers_count": openapi.Schema(
                                    type=openapi.TYPE_INTEGER, example=150
                                ),
                                "merchant_info": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "id": openapi.Schema(type=openapi.TYPE_STRING),
                                        "email": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "first_name": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "last_name": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                    },
                                ),
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(description="Invalid request"),
            404: openapi.Response(description="Merchant not found"),
        },
    )
    def get(self, request):
        """Check if user is following a merchant"""
        try:
            from products.models import FollowMerchant

            user = request.user
            merchant_id = request.query_params.get("merchant_id")

            if not merchant_id:
                return Response(
                    api_response(message="merchant_id is required", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Get merchant user
            try:
                merchant = User.objects.get(id=merchant_id)
            except User.DoesNotExist:
                return Response(
                    api_response(message="Merchant not found", status=False),
                    status=http_status.HTTP_404_NOT_FOUND,
                )

            # Check if merchant has merchant role
            if not merchant.roles.filter(name="merchant").exists():
                return Response(
                    api_response(message="User is not a merchant", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Check follow status
            is_following = FollowMerchant.objects.filter(
                user=user, merchant=merchant
            ).exists()

            # Get followers count
            followers_count = FollowMerchant.objects.filter(merchant=merchant).count()

            return Response(
                api_response(
                    message="Follow status retrieved successfully",
                    status=True,
                    data={
                        "is_following": is_following,
                        "followers_count": followers_count,
                        "merchant_info": {
                            "id": str(merchant.id),
                            "email": merchant.email,
                            "first_name": merchant.first_name,
                            "last_name": merchant.last_name,
                        },
                    },
                ),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(
                f"Check follow status error: {str(e)}\n{traceback.format_exc()}"
            )
            return Response(
                api_response(
                    message=f"Failed to check follow status: {str(e)}", status=False
                ),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class VehicleRentalProfileManagementView(APIView):
    """
    Comprehensive vehicle rental profile management API.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

    @swagger_auto_schema(
        operation_summary="View Vehicle Rental Profile",
        operation_description="""
        Retrieve the vehicle rental profile for the authenticated user or another user by UUID.
        """,
        manual_parameters=[
            openapi.Parameter(
                "rental_user_uuid",
                openapi.IN_QUERY,
                description="UUID of the user whose rental profile you wish to view",
                type=openapi.TYPE_STRING,
            )
        ],
        responses={
            200: VehicleRentalProfileSerializer(),
            404: "Not Found",
        },
    )
    def get(self, request):
        from uuid import UUID
        from users.models import User

        rental_user_uuid = request.query_params.get("rental_user_uuid")
        is_staff = getattr(request.user, "is_staff", False)

        if not rental_user_uuid:
            target_user = request.user
            if not (target_user.active_role and target_user.active_role.name == "vehicle_rental"):
                return Response(
                    api_response(
                        message="Your active role must be 'vehicle_rental' to view your profile.",
                        status=False,
                    ),
                    status=403,
                )
        else:
            try:
                UUID(rental_user_uuid)
                target_user = User.objects.get(id=rental_user_uuid)
            except (ValueError, User.DoesNotExist):
                return Response(
                    api_response(message="User not found or invalid UUID.", status=False),
                    status=404,
                )

        rental_profile = getattr(target_user, "vehicle_rental_profile", None)
        if not rental_profile:
            return Response(
                api_response(message="Vehicle rental profile not found.", status=False),
                status=404,
            )

        is_requester_owner = request.user.id == target_user.id
        kyc = _compute_kyc(rental_profile, VEHICLE_RENTAL_KYC_REQUIRED_FIELDS)

        if not rental_profile.is_approved and not (is_staff or is_requester_owner):
            # Return restricted profile
            data = {
                "id": str(rental_profile.id),
                "user": str(target_user.id),
                "company_name": rental_profile.company_name,
                "location": rental_profile.location,
                "is_approved": rental_profile.is_approved,
            }
            return Response(api_response(message="Profile retrieved.", status=True, data=data), status=200)

        serializer = VehicleRentalProfileSerializer(rental_profile, context={"request": request})
        return Response(
            api_response(
                message="Profile retrieved successfully.",
                status=True,
                data={
                    "vehicle_rental_profile": serializer.data,
                    "kyc": kyc,
                },
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Create Vehicle Rental Profile",
        request_body=VehicleRentalProfileSerializer,
        responses={201: VehicleRentalProfileSerializer(), 400: "Bad Request"},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)
        
        user = request.user
        if not (user.active_role and user.active_role.name == "vehicle_rental"):
            return Response(
                api_response(message="Active role must be 'vehicle_rental'.", status=False),
                status=400,
            )

        if hasattr(user, "vehicle_rental_profile"):
            return Response(
                api_response(message="Profile already exists.", status=False),
                status=400,
            )

        serializer = VehicleRentalProfileSerializer(data=data, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=user)
            return Response(
                api_response(message="Profile created.", status=True, data=serializer.data),
                status=201,
            )
        return Response(api_response(message="Invalid data.", status=False, errors=serializer.errors), status=400)

    @swagger_auto_schema(
        operation_summary="Update Vehicle Rental Profile",
        request_body=VehicleRentalProfileSerializer,
        responses={200: VehicleRentalProfileSerializer(), 400: "Bad Request"},
    )
    def put(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        user = request.user
        if not hasattr(user, "vehicle_rental_profile"):
            return Response(api_response(message="Profile not found.", status=False), status=404)

        serializer = VehicleRentalProfileSerializer(
            user.vehicle_rental_profile, data=data, partial=True, context={"request": request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(
                api_response(message="Profile updated.", status=True, data=serializer.data),
                status=200,
            )
        return Response(api_response(message="Invalid data.", status=False, errors=serializer.errors), status=400)


class MerchantProfileManagementView(APIView):
    """
    Comprehensive merchant profile management API.

    Provides POST and PUT endpoints for creating and updating merchant profiles.  # noqa
    Requires user to have merchant role before creating/updating profile.

    Use Cases:
    - Complete profile after simplified registration (/api/users/register/)
    - Complete profile after switching to merchant role (/api/users/switch-role/)
    - Update existing merchant profiles
    - Create profiles for users who added merchant role later

    **Workflow:**
    1. Register with merchant role OR switch to merchant role
    2. Complete merchant profile using this endpoint (POST)
    3. Update profile as needed (PUT)
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

    @swagger_auto_schema(
        operation_summary="View Merchant Profile",
        operation_description="""
        **Retrieve a merchant profile.**

        This endpoint allows you to fetch a merchant's profile by user UUID, 
        or your own merchant profile if no UUID is provided.

        **How it works:**
        - If `merchant_user_uuid` is provided in the query params, attempts 
        to retrieve that user's merchant profile (if one exists).
        - If not provided, fetches the merchant profile for the currently 
        authenticated user (if one exists).

        **Permissions:**
        - Profile owners, staff, and any authenticated user can view merchant profiles.  # noqa
        - If viewing someone else's profile, only public merchant profile information is returned.  # noqa
        - Profiles that are not approved may return less information to non-admins or non-owners.

        **Parameters (Query):**
        - `merchant_user_uuid` (optional): The user's UUID whose merchant profile you wish to view.

        **Returns:**
        - Merchant profile data, or appropriate error if profile/user not found.
        """,
        manual_parameters=[],
        responses={
            200: openapi.Response(
                description="Merchant profile retrieved successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Merchant profile retrieved successfully.",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "has_merchant_profile": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN,
                                    description="Indicates if user has a merchant profile",
                                ),
                                "merchant_profile": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "id": openapi.Schema(
                                            type=openapi.TYPE_INTEGER, description="Profile ID"
                                        ),
                                        "user": openapi.Schema(
                                            type=openapi.TYPE_STRING, description="User UUID"
                                        ),
                                        "location": openapi.Schema(type=openapi.TYPE_STRING),
                                        "lga": openapi.Schema(type=openapi.TYPE_STRING),
                                        "cac_number": openapi.Schema(type=openapi.TYPE_STRING),
                                        "cac_document": openapi.Schema(
                                            type=openapi.TYPE_STRING,
                                            description="URL to CAC document",
                                        ),
                                        "selfie": openapi.Schema(
                                            type=openapi.TYPE_STRING,
                                            description="URL to selfie",
                                        ),
                                        "state": openapi.Schema(
                                            type=openapi.TYPE_STRING
                                        ),
                                        "is_approved": openapi.Schema(
                                            type=openapi.TYPE_BOOLEAN, example=False
                                        ),
                                        "created_at": openapi.Schema(
                                            type=openapi.TYPE_STRING, format="date-time"
                                        ),
                                        "updated_at": openapi.Schema(
                                            type=openapi.TYPE_STRING, format="date-time"
                                        ),
                                    },
                                ),
                            },
                        ),
                    },
                ),
            ),
            404: openapi.Response(
                description="Merchant profile or user not found",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Merchant profile not found.",
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Invalid request or user does not have a merchant profile",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User does not have a merchant profile.",
                        ),
                    },
                ),
            ),
            401: openapi.Response(description="Authentication required"),
        },
    )
    def get(self, request):
        from uuid import UUID
        from users.models import User

        merchant_user_uuid = request.query_params.get("merchant_user_uuid")
        is_staff = getattr(request.user, "is_staff", False)

        is_own_profile = not bool(merchant_user_uuid)
        if is_own_profile:
            target_user = request.user

            if not (
                target_user.active_role and target_user.active_role.name == "merchant"
            ):
                return Response(
                    api_response(
                        message="Your active role must be 'merchant' to view your merchant profile.",
                        status=False,
                        data={
                            "suggestion": "Use /api/users/switch-role/ to switch to the merchant role"
                        },
                    ),
                    status=403,
                )
        else:
            try:
                UUID(merchant_user_uuid)
            except Exception:
                return Response(
                    api_response(
                        message="Invalid merchant_user_uuid.",
                        status=False,
                    ),
                    status=400,
                )

            try:
                target_user = User.objects.get(id=merchant_user_uuid)
            except User.DoesNotExist:
                return Response(
                    api_response(message="User not found.", status=False),
                    status=404,
                )

        has_merchant_role = target_user.roles.filter(name="merchant").exists()
        if not has_merchant_role:
            return Response(
                api_response(
                    message="User does not have a merchant role.",
                    status=False,
                ),
                status=400,
            )

        merchant_profile = getattr(target_user, "merchant_profile", None)
        if not merchant_profile:
            return Response(
                api_response(message="Merchant profile not found.", status=False),
                status=404,
            )

        is_requester_owner = request.user.id == target_user.id

        kyc = _compute_kyc(merchant_profile, MERCHANT_KYC_REQUIRED_FIELDS)

        if not merchant_profile.is_approved and not (is_staff or is_requester_owner):
            public_profile = {
                "id": str(merchant_profile.id),
                "user": str(target_user.id),
                "location": merchant_profile.location,
                "lga": merchant_profile.lga,
                "selfie": (
                    request.build_absolute_uri(merchant_profile.selfie.url)
                    if getattr(merchant_profile, "selfie", None)
                    and hasattr(merchant_profile.selfie, "url")
                    else None
                ),
                "is_approved": merchant_profile.is_approved,
                "created_at": (
                    merchant_profile.created_at.isoformat()
                    if merchant_profile.created_at
                    else None
                ),
                "updated_at": (
                    merchant_profile.updated_at.isoformat()
                    if merchant_profile.updated_at
                    else None
                ),
            }
            return Response(
                api_response(
                    message="Merchant profile retrieved successfully.",
                    status=True,
                    data={
                        "has_merchant_profile": True,
                        "merchant_profile": public_profile,
                        "kyc": _compute_kyc_from_dict(
                            public_profile,
                            MERCHANT_KYC_REQUIRED_FIELDS,
                        ),
                        "restricted": True,
                    },
                ),
                status=200,
            )

        serializer = MerchantProfileSerializer(
            merchant_profile, context={"request": request}
        )
        return Response(
            api_response(
                message="Merchant profile retrieved successfully.",
                status=True,
                data={
                    "has_merchant_profile": True,
                    "merchant_profile": serializer.data,
                    "kyc": kyc,
                    "restricted": False,
                },
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Create Merchant Profile",
        operation_description="""
        **Create a new merchant profile for authenticated user**
        
        **Requirements:**
        - User must be authenticated
        - User must have 'merchant' role
        - User must not already have a merchant profile
        
        **Profile Fields:**
        - **location**: Business location/address (required)
        - **store_name**: Store name (optional)
        - **lga**: Local Government Area (required)
        - **cac_number**: Corporate Affairs Commission number (required)
        - **cac_document**: CAC registration document upload (required)
        - **selfie**: Live photo of merchant for verification (required)
        - **state**: State (optional)
        
        **File Upload Requirements:**
        - **cac_document**: PDF, JPG, JPEG, PNG (max size varies)
        - **selfie**: JPG, JPEG, PNG only (for facial verification)
        
        **Validation:**
        - All required fields must be provided
        - Files must be valid formats
        - CAC number format validation
        - Location and LGA must be valid Nigerian locations
        
        **Process Flow:**
        1. User registers with merchant role OR switches to merchant role
        2. User calls this endpoint to complete merchant profile
        3. Profile created and awaits admin approval
        4. User can start using merchant features once approved
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=[
                "location",
                "lga",
                "cac_number",
                "cac_document",
                "selfie",
            ],  # noqa
            properties={
                "store_name": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Store name (optional)",
                    example="Ade's Auto Parts",
                ),
                "location": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Business location/address in Nigeria",
                    example="Victoria Island, Lagos",
                ),
                "lga": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Local Government Area",
                    example="Eti-Osa",
                ),
                "cac_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Corporate Affairs Commission registration number",  # noqa
                    example="RC123456",
                ),
                "cac_document": openapi.Schema(
                    type=openapi.TYPE_FILE,
                    description="CAC registration certificate (PDF/Image)",
                ),
                "selfie": openapi.Schema(
                    type=openapi.TYPE_FILE,
                    description="Live photo of merchant for verification (Image only)",  # noqa
                ),
                "state": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="State (optional)",
                    example="Lagos",
                ),
            },
        ),
        responses={
            201: openapi.Response(
                description="Merchant profile created successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Merchant profile created successfully.",
                        ),  # noqa
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "id": openapi.Schema(
                                    type=openapi.TYPE_INTEGER, description="Profile ID"
                                ),  # noqa
                                "user": openapi.Schema(
                                    type=openapi.TYPE_STRING, description="User UUID"
                                ),  # noqa
                                "location": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "lga": openapi.Schema(type=openapi.TYPE_STRING),  # noqa
                                "cac_number": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "is_approved": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN, example=False
                                ),  # noqa
                                "created_at": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date-time"
                                ),  # noqa
                                "updated_at": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date-time"
                                ),  # noqa
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Invalid request data or user doesn't have merchant role",  # noqa
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User must have merchant role to create merchant profile.",  # noqa
                        ),
                        "errors": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            description="Field-specific validation errors",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "suggestion": openapi.Schema(
                                    type=openapi.TYPE_STRING,
                                    example="Use /api/users/switch-role/ to add merchant role",  # noqa
                                )
                            },
                        ),
                    },
                ),
            ),
            401: openapi.Response(description="Authentication required"),
            409: openapi.Response(
                description="Merchant profile already exists",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Merchant profile already exists. Use PUT to update or delete this profile first.",  # noqa
                        ),
                    },
                ),
            ),
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user

        # Check if user's active role is merchant
        if not (user.active_role and user.active_role.name == "merchant"):
            return Response(
                api_response(
                    message="User's active role must be 'merchant' to create a merchant profile.",  # noqa
                    status=False,
                    data={
                        "suggestion": "Use /api/users/switch-role/ to switch to the merchant role"
                    },  # noqa
                ),
                status=400,
            )

        if hasattr(user, "merchant_profile"):
            return Response(
                api_response(
                    message="Merchant profile already exists. Use PUT to update or delete this profile first.",  # noqa
                    status=False,
                ),
                status=400,
            )

        serializer = MerchantProfileSerializer(data=data, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=user)
            return Response(
                api_response(
                    message="Merchant profile created successfully.",
                    status=True,
                    data=serializer.data,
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

    @swagger_auto_schema(
        operation_summary="Update Merchant Profile",
        operation_description="""
        **Update an existing merchant profile for authenticated user**
        
        **Requirements:**
        - User must be authenticated
        - User must have 'merchant' role
        - User must already have a merchant profile
        
        **Update Features:**
        - Partial updates supported (only send fields to update)
        - File uploads supported for document/selfie updates
        - All profile fields can be updated
        
        **Profile Fields (all optional for updates):**
        - **store_name**: Store name
        - **location**: Business location/address
        - **lga**: Local Government Area
        - **cac_number**: Corporate Affairs Commission number
        - **cac_document**: New CAC registration document upload
        - **selfie**: New live photo of merchant
        - **state**: State
        
        **File Upload Requirements:**
        - **cac_document**: PDF, JPG, JPEG, PNG (max size varies)
        - **selfie**: JPG, JPEG, PNG only (for facial verification)
        
        **Use Cases:**
        - Update business information
        - Upload new/updated documents
        - Change business address or location
        - Update CAC information
        - Replace verification selfie
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=[],
            properties={
                "store_name": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Store name (optional)",
                    example="Ade's Auto Parts",
                ),
                "location": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Business location/address in Nigeria",
                    example="Lekki Phase 1, Lagos",
                ),
                "lga": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Local Government Area",
                    example="Eti-Osa",
                ),
                "cac_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Corporate Affairs Commission registration number",  # noqa
                    example="RC654321",
                ),
                "cac_document": openapi.Schema(
                    type=openapi.TYPE_FILE,
                    description="Updated CAC registration certificate (PDF/Image)",  # noqa
                ),
                "selfie": openapi.Schema(
                    type=openapi.TYPE_FILE,
                    description="Updated live photo of merchant for verification",  # noqa
                ),
                "state": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Updated state",
                    example="Lagos",
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Merchant profile updated successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Merchant profile updated successfully.",
                        ),  # noqa
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "id": openapi.Schema(
                                    type=openapi.TYPE_INTEGER, description="Profile ID"
                                ),  # noqa
                                "user": openapi.Schema(
                                    type=openapi.TYPE_STRING, description="User UUID"
                                ),  # noqa
                                "location": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "lga": openapi.Schema(type=openapi.TYPE_STRING),  # noqa
                                "cac_number": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "is_approved": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN
                                ),  # noqa
                                "created_at": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date-time"
                                ),  # noqa
                                "updated_at": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date-time"
                                ),  # noqa
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Invalid request data or user doesn't have merchant role",  # noqa
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User must have merchant role to update merchant profile.",  # noqa
                        ),
                        "errors": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            description="Field-specific validation errors",  # noqa
                        ),
                    },
                ),
            ),
            401: openapi.Response(description="Authentication required"),
            404: openapi.Response(
                description="Merchant profile not found",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Merchant profile does not exist. Create one first.",  # noqa
                        ),
                    },
                ),
            ),
        },
    )
    def put(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user
        is_staff = getattr(request.user, "is_staff", False)

        # Check if user's active role is merchant
        if not (user.active_role and user.active_role.name == "merchant"):
            return Response(
                api_response(
                    message="User's active role must be 'merchant' to update a merchant profile.",  # noqa
                    status=False,
                ),
                status=400,
            )

        if not hasattr(user, "merchant_profile"):
            return Response(
                api_response(
                    message="Merchant profile does not exist. Create one first.",  # noqa
                    status=False,
                ),
                status=404,
            )

        serializer = MerchantProfileSerializer(
            user.merchant_profile, data=data, partial=True, context={"request": request}
        )
        if serializer.is_valid():
            updated_profile = serializer.save()

            old_docs = {
                'cac_document': user.merchant_profile.cac_document,
                'selfie': user.merchant_profile.selfie,
            }
            if not is_staff and any(getattr(updated_profile, field) != old_docs[field] for field in old_docs):
                updated_profile.is_approved = False
                updated_profile.save(update_fields=['is_approved'])

            kyc = _compute_kyc(updated_profile, MERCHANT_KYC_REQUIRED_FIELDS)

            return Response(
                api_response(
                    message="Merchant profile updated successfully.",
                    status=True,
                    data={
                        "has_merchant_profile": True,
                        "merchant_profile": MerchantProfileSerializer(updated_profile, context={"request": request}).data,
                        "kyc": kyc,
                    },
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


class RiderProfileManagementView(APIView):
    """
    Manage rider profiles - create, update, or complete rider profile.
    Added: Support to view rider profile by user ID (public/production-ready).

    Use Cases:
    - Complete profile for users who registered via step-by-step flow
    - Update existing rider profiles
    - Create profiles for users who added rider role later
    - Retrieve rider profile by user id

    Note: For new user registration, use step-by-step registration flow.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

    @swagger_auto_schema(
        operation_summary="View Rider Profile",
        operation_description="""
        **Retrieve the rider (passenger/customer) profile for the authenticated user**

        **Requirements:**
        - User must be authenticated
        - User must have 'rider' role
        - User must already have a rider profile
        """,
        responses={200: RiderProfileSerializer(many=True)},
    )
    def get(self, request):
        from uuid import UUID
        from users.models import User

        rider_user_uuid = request.query_params.get("id")
        is_staff = getattr(request.user, "is_staff", False)

        is_own_profile = not bool(rider_user_uuid)
        if is_own_profile:
            target_user = request.user

            if not (
                target_user.active_role and target_user.active_role.name == "rider"
            ):
                return Response(
                    api_response(
                        message="Your active role must be 'rider' to view your rider profile.",
                        status=False,
                        data={
                            "suggestion": "Use /api/users/switch-role/ to switch to the rider role"
                        },
                    ),
                    status=403,
                )
        else:
            try:
                UUID(rider_user_uuid)
            except Exception:
                return Response(
                    api_response(message="Invalid id.", status=False),
                    status=400,
                )

            try:
                target_user = User.objects.get(id=rider_user_uuid)
            except User.DoesNotExist:
                return Response(
                    api_response(message="User not found.", status=False),
                    status=404,
                )

        has_rider_role = target_user.roles.filter(name="rider").exists()
        if not has_rider_role:
            return Response(
                api_response(
                    message="User does not have a rider role.",
                    status=False,
                ),
                status=400,
            )

        rider_profile = getattr(target_user, "rider_profile", None)
        if not rider_profile:
            return Response(
                api_response(
                    message="Rider profile not found.",
                    status=False,
                    data={"has_rider_profile": False},
                ),
                status=404,
            )

        is_requester_owner = request.user.id == target_user.id
        kyc = _compute_kyc(rider_profile, RIDER_KYC_REQUIRED_FIELDS)

        if not rider_profile.is_approved and not (is_staff or is_requester_owner):
            public_profile = {
                "id": str(rider_profile.id),
                "user": str(target_user.id),
                "location": getattr(rider_profile, "location", None),
                "city": getattr(rider_profile, "city", None),
                "state": getattr(rider_profile, "state", None),
                "selfie": (
                    request.build_absolute_uri(rider_profile.selfie.url)
                    if getattr(rider_profile, "selfie", None)
                    and hasattr(rider_profile.selfie, "url")
                    else None
                ),
                "is_approved": rider_profile.is_approved,
                "created_at": (
                    rider_profile.created_at.isoformat()
                    if getattr(rider_profile, "created_at", None)
                    else None
                ),
                "updated_at": (
                    rider_profile.updated_at.isoformat()
                    if getattr(rider_profile, "updated_at", None)
                    else None
                ),
            }
            return Response(
                api_response(
                    message="Rider profile retrieved successfully.",
                    status=True,
                    data={
                        "has_rider_profile": True,
                        "rider_profile": public_profile,
                        "kyc": _compute_kyc_from_dict(
                            public_profile,
                            RIDER_KYC_REQUIRED_FIELDS,
                        ),
                        "restricted": True,
                    },
                ),
                status=200,
            )

        serializer = RiderProfileSerializer(
            rider_profile, context={"request": request}
        )
        return Response(
            api_response(
                message="Rider profile retrieved successfully.",
                status=True,
                data={
                    "has_rider_profile": True,
                    "rider_profile": serializer.data,
                    "kyc": kyc,
                    "restricted": False,
                },
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Create Rider Profile",
        operation_description="""
        **Create a rider (passenger/customer) profile for authenticated user**

        **Requirements:**
        - User must be authenticated
        - User must have 'rider' role
        - User must not already have a rider profile

        **Fields:**
        - full_name (optional)
        - phone_number (optional)
        - location (optional)
        - selfie (file, optional)
        - government_id_front/government_id_back (file, optional)
        """,
        request_body=RiderProfileSerializer,
        responses={201: RiderProfileSerializer},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user

        if not user.roles.filter(name="rider").exists():
            return Response(
                api_response(
                    message="You must have a rider role to create rider profile.",
                    status=False,
                ),
                status=403,
            )

        if hasattr(user, "rider_profile"):
            return Response(
                api_response(
                    message="Rider profile already exists. Use PUT to update.",
                    status=False,
                ),
                status=400,
            )

        serializer = RiderProfileSerializer(data=data, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=user)
            return Response(
                api_response(
                    message="Rider profile created successfully.",
                    status=True,
                    data=serializer.data,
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

    @swagger_auto_schema(
        operation_summary="Update Rider Profile",
        operation_description="""
        **Update an existing rider (passenger/customer) profile for the authenticated user**

        **Requirements:**
        - User must be authenticated
        - User must have 'rider' role
        - User must already have a rider profile
        """,
        request_body=RiderProfileSerializer,
        responses={200: RiderProfileSerializer},
    )
    def put(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user
        is_staff = getattr(request.user, "is_staff", False)

        if not user.roles.filter(name="rider").exists():
            return Response(
                api_response(
                    message="You must have a rider role to update rider profile.",
                    status=False,
                ),
                status=403,
            )

        rider_profile = getattr(user, "rider_profile", None)
        if not rider_profile:
            return Response(
                api_response(
                    message="Rider profile does not exist. Create one first.",
                    status=False,
                ),
                status=404,
            )

        serializer = RiderProfileSerializer(
            rider_profile,
            data=data,
            partial=True,
            context={"request": request},
        )
        if serializer.is_valid():
            updated_profile = serializer.save()
            old_docs = {
                'selfie': rider_profile.selfie,
                'government_id_front': rider_profile.government_id_front,
                'government_id_back': rider_profile.government_id_back,
                'govt_id_type': rider_profile.govt_id_type,
            }

            if not is_staff and any(
                getattr(updated_profile, field) != old_docs[field]
                for field in old_docs
            ):
                updated_profile.is_approved = False
                updated_profile.save(update_fields=['is_approved'])

            kyc = _compute_kyc(updated_profile, RIDER_KYC_REQUIRED_FIELDS)

            return Response(
                api_response(
                    message="Rider profile updated successfully..",
                    status=True,
                    data={
                        "has_rider_profile": True,
                        "rider_profile": RiderProfileSerializer(updated_profile, context={"request": request}).data,
                        "kyc": kyc,
                    },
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


class MechanicProfileManagementView(APIView):
    """
    Manage mechanic profiles - create, update, or complete mechanic profile.
    Added: Support to view mechanic profile by user ID (public/production-ready).

    Use Cases:
    - Complete profile for users who registered via step-by-step flow
    - Update existing mechanic profiles
    - Create profiles for users who added mechanic role later
    - Retrieve mechanic profile by user id

    Note: For new user registration, use step-by-step registration flow.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

    @swagger_auto_schema(
        operation_summary="View Mechanic Profile",
        operation_description="""
        Retrieve the mechanic profile.

        **Scenarios:**
        - If `id` query parameter is provided (and valid), returns mechanic profile for the user with that id.
        - If `id` is omitted, returns mechanic profile for the authenticated user.

        **Requirements (when querying by user ID):**
        - If the mechanic profile is public, any authenticated user may view it (change as appropriate).
        - If not found, returns 404.

        **Returns:**
        - All mechanic profile fields for the selected user
        """,
        manual_parameters=[],
        responses={200: MechanicProfileSerializer()},
    )
    def get(self, request):
        from uuid import UUID
        from users.models import User

        mechanic_user_uuid = request.query_params.get("id")
        is_staff = getattr(request.user, "is_staff", False)

        is_own_profile = not bool(mechanic_user_uuid)
        if is_own_profile:
            target_user = request.user

            if not (
                target_user.active_role and target_user.active_role.name == "mechanic"
            ):
                return Response(
                    api_response(
                        message="Your active role must be 'mechanic' to view your mechanic profile.",
                        status=False,
                        data={
                            "suggestion": "Use /api/users/switch-role/ to switch to the mechanic role"
                        },
                    ),
                    status=403,
                )
        else:
            try:
                UUID(mechanic_user_uuid)
            except Exception:
                return Response(
                    api_response(message="Invalid id.", status=False),
                    status=400,
                )

            try:
                target_user = User.objects.get(id=mechanic_user_uuid)
            except User.DoesNotExist:
                return Response(
                    api_response(message="User not found.", status=False),
                    status=404,
                )

        has_mechanic_role = target_user.roles.filter(name="mechanic").exists()
        if not has_mechanic_role:
            return Response(
                api_response(
                    message="User does not have a mechanic role.",
                    status=False,
                ),
                status=400,
            )

        mechanic_profile = getattr(target_user, "mechanic_profile", None)
        if not mechanic_profile:
            return Response(
                api_response(
                    message="Mechanic profile not found.",
                    status=False,
                    data={"has_mechanic_profile": False},
                ),
                status=404,
            )

        is_requester_owner = request.user.id == target_user.id

        kyc = _compute_kyc(mechanic_profile, MECHANIC_KYC_REQUIRED_FIELDS)

        if not mechanic_profile.is_approved and not (is_staff or is_requester_owner):
            public_profile = {
                "id": str(mechanic_profile.id),
                "user": str(target_user.id),
                "location": mechanic_profile.location,
                "lga": mechanic_profile.lga,
                "profile_picture": (
                    request.build_absolute_uri(mechanic_profile.profile_picture.url)
                    if getattr(mechanic_profile, "profile_picture", None)
                    and hasattr(mechanic_profile.profile_picture, "url")
                    else None
                ),
                "is_approved": mechanic_profile.is_approved,
                "created_at": (
                    mechanic_profile.created_at.isoformat()
                    if mechanic_profile.created_at
                    else None
                ),
                "updated_at": (
                    mechanic_profile.updated_at.isoformat()
                    if mechanic_profile.updated_at
                    else None
                ),
            }
            return Response(
                api_response(
                    message="Mechanic profile retrieved successfully.",
                    status=True,
                    data={
                        "has_mechanic_profile": True,
                        "mechanic_profile": public_profile,
                        "kyc": _compute_kyc_from_dict(
                            public_profile,
                            MECHANIC_KYC_REQUIRED_FIELDS,
                        ),
                        "restricted": True,
                    },
                ),
                status=200,
            )

        serializer = MechanicProfileSerializer(
            mechanic_profile, context={"request": request}
        )

        return Response(
            api_response(
                message="Mechanic profile retrieved successfully.",
                status=True,
                data={
                    "has_mechanic_profile": True,
                    "mechanic_profile": serializer.data,
                    "kyc": kyc,
                    "restricted": False,
                },
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Update Mechanic Profile",
        operation_description="Update mechanic profile details and documents.",
        request_body=MechanicProfileSerializer,
        responses={
            200: MechanicProfileSerializer(),
            400: "Bad Request",
            403: "Forbidden",
            404: "Not Found",
        },
    )
    def put(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        logging.info("data: ", data)
        user = request.user
        is_staff = getattr(request.user, "is_staff", False)

        # Check if user's active role is mechanic (for own updates)
        if not (user.active_role and user.active_role.name == "mechanic") and not is_staff:
            return Response(
                api_response(
                    message="User's active role must be 'mechanic' to update mechanic profile, or user must be staff.",
                    status=False,
                ),
                status=403,
            )

        mechanic_profile = getattr(user, "mechanic_profile", None)
        if not mechanic_profile:
            return Response(
                api_response(
                    message="Mechanic profile not found.",
                    status=False,
                    data={"has_mechanic_profile": False},
                ),
                status=404,
            )

        serializer = MechanicProfileSerializer(
            mechanic_profile, data=data, partial=True, context={"request": request}
        )

        if serializer.is_valid():
            updated_profile = serializer.save()

            old_docs = {
                'cac_document': mechanic_profile.cac_document,
            }
            if not is_staff and any(getattr(updated_profile, field) != old_docs[field] for field in old_docs):
                updated_profile.is_approved = False
                updated_profile.save(update_fields=['is_approved'])

            kyc = _compute_kyc(updated_profile, MECHANIC_KYC_REQUIRED_FIELDS)

            return Response(
                api_response(
                    message="Mechanic profile updated successfully.",
                    status=True,
                    data={
                        "has_mechanic_profile": True,
                        "mechanic_profile": MechanicProfileSerializer(updated_profile, context={"request": request}).data,
                        "kyc": kyc,
                    },
                ),
                status=200,
            )

        return Response(
            api_response(
                message="Validation failed", status=False, errors=serializer.errors
            ),
            status=400,
        )

    @swagger_auto_schema(
        operation_summary="Create Mechanic Profile",
        operation_description="Complete mechanic profile with documents and details. Use step-by-step registration for new mechanic accounts.",  # noqa
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=[
                "location",
                "lga",
                "cac_number",
                "cac_document",
                "selfie",
            ],  # noqa
            properties={
                "location": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Business location/address in Nigeria",
                    example="Ikeja, Lagos",
                ),
                "lga": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Local Government Area",
                    example="Ikeja",
                ),
                "cac_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Corporate Affairs Commission registration number",  # noqa
                    example="RC789012",
                ),
                "cac_document": openapi.Schema(
                    type=openapi.TYPE_FILE,
                    description="CAC registration certificate (PDF/Image)",
                ),
                "selfie": openapi.Schema(
                    type=openapi.TYPE_FILE,
                    description="Live photo of mechanic for verification (Image only)",  # noqa
                ),
            },
        ),
        responses={
            201: openapi.Response("Mechanic profile created successfully"),
            400: openapi.Response(
                "Bad Request - Invalid data or user doesn't have mechanic role"
            ),  # noqa
            409: openapi.Response("Conflict - Mechanic profile already exists"),
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user

        # Check if user's active role is mechanic
        if not (user.active_role and user.active_role.name == "mechanic"):
            return Response(
                api_response(
                    message="User's active role must be 'mechanic' to create a mechanic profile.",  # noqa
                    status=False,
                    data={
                        "suggestion": "Use /api/users/switch-role/ to switch to the mechanic role"
                    },  # noqa
                ),
                status=400,
            )

        if hasattr(user, "mechanic_profile"):
            return Response(
                api_response(
                    message="Mechanic profile already exists. Use PUT to update.",
                    status=False,
                ),
                status=400,
            )

        serializer = MechanicProfileSerializer(data=data, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=user)
            return Response(
                api_response(
                    message="Mechanic profile completed. Awaiting admin approval.",  # noqa
                    status=True,
                    data=serializer.data,
                )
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


class DriverProfileManagementView(APIView):
    """
    Manage driver profiles - create, update, or complete driver profile.

    Use Cases:
    - Complete profile for users who registered via step-by-step flow
    - Update existing driver profiles
    - Create profiles for users who added driver/rider role later

    Note: For new user registration, use step-by-step registration flow.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

    @swagger_auto_schema(
        operation_summary="View Driver Profile",
        operation_description="""
        **Retrieve the driver profile for the authenticated user**

        **Requirements:**
        - User must be authenticated
        - User must have 'driver' role
        - User must already have a driver profile

        **Returns:**
        - All driver profile fields for the authenticated user
        """,
        responses={200: DriverProfileSerializer(many=True)},
    )
    def get(self, request):
        from uuid import UUID
        from users.models import User

        driver_user_uuid = request.query_params.get("driver_user_uuid")
        is_staff = getattr(request.user, "is_staff", False)

        is_own_profile = not bool(driver_user_uuid)
        if is_own_profile:
            target_user = request.user

            if not (
                target_user.active_role
                and target_user.active_role.name in ["driver"]
            ):
                return Response(
                    api_response(
                        message=(
                            "Your active role must be 'driver' to view your driver profile."
                        ),
                        status=False,
                        data={
                            "suggestion": (
                                "Use /api/users/switch-role/ to switch to the driver role"
                            )
                        },
                    ),
                    status=403,
                )
        else:
            try:
                UUID(driver_user_uuid)
            except Exception:
                return Response(
                    api_response(message="Invalid driver_user_uuid.", status=False),
                    status=400,
                )

            try:
                target_user = User.objects.get(id=driver_user_uuid)
            except User.DoesNotExist:
                return Response(
                    api_response(message="User not found.", status=False),
                    status=404,
                )

        has_driver_role = (
            target_user.roles.filter(name="driver").exists()
        )
        if not has_driver_role:
            return Response(
                api_response(
                    message="User does not have a driver role.",
                    status=False,
                ),
                status=400,
            )

        driver_profile = getattr(target_user, "driver_profile", None)
        if not driver_profile:
            return Response(
                api_response(
                    message="Driver profile not found.",
                    status=False,
                    data={"has_driver_profile": False},
                ),
                status=404,
            )

        is_requester_owner = request.user.id == target_user.id

        kyc = _compute_kyc(driver_profile, DRIVER_KYC_REQUIRED_FIELDS)

        if not driver_profile.is_approved and not (is_staff or is_requester_owner):
            public_profile = {
                "id": str(driver_profile.id),
                "user": str(target_user.id),
                "city": getattr(driver_profile, "city", None),
                "location": getattr(driver_profile, "location", None),
                "profile_picture": (
                    request.build_absolute_uri(driver_profile.profile_picture.url)
                    if getattr(driver_profile, "profile_picture", None)
                    and hasattr(driver_profile.profile_picture, "url")
                    else None
                ),
                "is_approved": driver_profile.is_approved,
                "created_at": (
                    driver_profile.created_at.isoformat()
                    if getattr(driver_profile, "created_at", None)
                    else None
                ),
                "updated_at": (
                    driver_profile.updated_at.isoformat()
                    if getattr(driver_profile, "updated_at", None)
                    else None
                ),
            }
            return Response(
                api_response(
                    message="Driver profile retrieved successfully.",
                    status=True,
                    data={
                        "has_driver_profile": True,
                        "driver_profile": public_profile,
                        "kyc": _compute_kyc_from_dict(
                            public_profile,
                            DRIVER_KYC_REQUIRED_FIELDS,
                        ),
                        "restricted": True,
                    },
                ),
                status=200,
            )

        serializer = DriverProfileSerializer(
            driver_profile, context={"request": request}
        )
        return Response(
            api_response(
                message="Driver profile retrieved successfully.",
                status=True,
                data={
                    "has_driver_profile": True,
                    "driver_profile": serializer.data,
                    "kyc": kyc,
                    "restricted": False,
                },
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_summary="Create Driver Profile",
        operation_description="""
        **Create a comprehensive driver profile for authenticated user**
        
        **Requirements:**
        - User must be authenticated
        - User must have 'driver' role
        - User must not already have a driver profile
        
        **Comprehensive Profile Fields:**
        
        **Personal Information (Required):**
        - **full_name**: Complete legal name
        - **phone_number**: Contact phone number
        - **city**: City of operation
        - **date_of_birth**: Date of birth for age verification
        - **gender**: Gender identification
        - **address**: Complete home address
        - **location**: Operating location/area
        
        **License Information (Required):**
        - **license_number**: Driver's license number
        - **license_issue_date**: License issue date
        - **license_expiry_date**: License expiry date
        - **license_front_image**: Front side of license (image)
        - **license_back_image**: Back side of license (image)
        
        **Vehicle Information (Required):**
        - **vin**: Vehicle Identification Number
        - **vehicle_name**: Vehicle brand/name
        - **plate_number**: License plate number
        - **vehicle_model**: Complete vehicle model info
        - **vehicle_color**: Vehicle color
        
        **Vehicle Photos (Required - 4 angles):**
        - **vehicle_photo_front**: Front view of vehicle
        - **vehicle_photo_back**: Rear view of vehicle
        - **vehicle_photo_right**: Right side view
        - **vehicle_photo_left**: Left side view
        
        **Banking Information:**
        Bank details are managed separately via the BankAccount endpoints.
        Use `/api/users/bank-accounts/` to add and verify a bank account.
        
        **File Upload Requirements:**
        - **License images**: JPG, JPEG, PNG only
        - **Vehicle photos**: JPG, JPEG, PNG only
        - All images should be clear and readable
        - Maximum file size limits apply
        
        **Validation:**
        - Age verification (must be 18+)
        - License validity check
        - VIN format validation
        - Bank account format validation
        - Image quality requirements
        
        **Process Flow:**
        1. User completes step-by-step registration with driver role
        2. User calls this endpoint to complete comprehensive driver profile
        3. Profile created and awaits admin approval
        4. User can start using driver features once approved
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=[
                "full_name",
                "phone_number",
                "city",
                "date_of_birth",
                "gender",
                "address",
                "location",
                "license_number",
                "license_issue_date",
                "license_expiry_date",
                "license_front_image",
                "license_back_image",
                "vin",
                "vehicle_name",
                "plate_number",
                "vehicle_model",
                "vehicle_color",
                "vehicle_photo_front",
                "vehicle_photo_back",
                "vehicle_photo_right",
                "vehicle_photo_left",
            ],  # noqa
            properties={
                "full_name": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Complete legal name as on license",
                    example="John Doe Adebayo",
                ),
                "phone_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Contact phone number",
                    example="+2348012345678",
                ),
                "city": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Primary city of operation",
                    example="Lagos",
                ),
                "date_of_birth": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Date of birth (YYYY-MM-DD)",
                    format="date",
                    example="1990-05-15",
                ),
                "gender": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Gender identification",
                    enum=["male", "female", "other", "prefer_not_to_say"],
                    example="male",
                ),
                "address": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Complete home address",
                    example="123 Main Street, Ikeja, Lagos",
                ),
                "location": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Primary operating location",
                    example="Victoria Island, Lagos",
                ),
                "license_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Driver's license number",
                    example="LAG123456789",
                ),
                "license_issue_date": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="License issue date (YYYY-MM-DD)",
                    format="date",
                    example="2020-01-15",
                ),
                "license_expiry_date": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="License expiry date (YYYY-MM-DD)",
                    format="date",
                    example="2025-01-15",
                ),
                "license_front_image": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Front side of driver's license"
                ),
                "license_back_image": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Back side of driver's license"
                ),
                "vin": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Vehicle Identification Number",
                    example="1HGBH41JXMN109186",
                ),
                "vehicle_name": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Vehicle brand/name",
                    example="Toyota Camry",
                ),
                "plate_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="License plate number",
                    example="LAG-123-AB",
                ),
                "vehicle_model": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Complete vehicle model information",
                    example="2018 Toyota Camry LE",
                ),
                "vehicle_color": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Vehicle color",
                    example="Silver",
                ),
                "vehicle_photo_front": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Front view of vehicle"
                ),
                "vehicle_photo_back": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Rear view of vehicle"
                ),
                "vehicle_photo_right": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Right side view of vehicle"
                ),
                "vehicle_photo_left": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Left side view of vehicle"
                ),
            },
        ),
        responses={
            201: openapi.Response(
                description="Driver profile created successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Driver profile completed successfully. Awaiting admin approval.",  # noqa
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "id": openapi.Schema(
                                    type=openapi.TYPE_INTEGER, description="Profile ID"
                                ),  # noqa
                                "user": openapi.Schema(
                                    type=openapi.TYPE_STRING, description="User UUID"
                                ),  # noqa
                                "full_name": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "license_number": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "vehicle_model": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "plate_number": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "is_approved": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN, example=False
                                ),  # noqa
                                "created_at": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date-time"
                                ),  # noqa
                                "updated_at": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date-time"
                                ),  # noqa
                            },
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="Invalid request data or user doesn't have driver/rider role",  # noqa
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User must have driver or rider role to create driver profile.",  # noqa
                        ),
                        "errors": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            description="Field-specific validation errors",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "suggestion": openapi.Schema(
                                    type=openapi.TYPE_STRING,
                                    example="Use step-by-step registration to add driver role",  # noqa
                                )
                            },
                        ),
                    },
                ),
            ),
            401: openapi.Response(description="Authentication required"),
            409: openapi.Response(
                description="Driver profile already exists",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Driver profile already exists. Use PUT to update.",  # noqa
                        ),
                    },
                ),
            ),
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user

        # Check if user's active role is driver or rider
        if not (user.active_role and user.active_role.name in ["driver", "rider"]):
            return Response(
                api_response(
                    message="Your active role must be 'driver' or 'rider' to create a driver profile.",  # noqa
                    status=False,
                    data={
                        "suggestion": "Use /api/users/switch-role/ to switch to the driver or rider role"
                    },  # noqa
                ),
                status=403,
            )

        if hasattr(user, "driver_profile"):
            return Response(
                api_response(
                    message="Driver profile already exists. Use PUT to update.",  # noqa
                    status=False,
                ),
                status=400,
            )

        serializer = DriverProfileSerializer(data=data, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=user)
            return Response(
                api_response(
                    message=(
                        "Driver profile completed successfully. "
                        "Awaiting admin approval."
                    ),
                    status=True,
                    data=serializer.data,
                )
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

    @swagger_auto_schema(
        operation_summary="Update Driver Profile",
        operation_description="""
        **Update an existing driver profile for the authenticated user**
        
        **Requirements:**
        - User must be authenticated
        - User's active role must be 'driver'
        - User must already have a driver profile
        
        **Update Features:**
        - Partial updates supported (only send fields to update)
        - File uploads supported for document/photo updates
        """,
        request_body=DriverProfileSerializer,
        responses={
            200: openapi.Response(
                "Driver profile updated successfully", DriverProfileSerializer
            ),
            400: "Bad Request - Invalid data",
            403: "Forbidden - Active role is not driver",
            404: "Not Found - Driver profile does not exist",
        },
    )
    def put(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        user = request.user
        is_staff = getattr(request.user, "is_staff", False)

        if not (user.active_role and user.active_role.name in ["driver"]):
            return Response(
                api_response(
                    message="Your active role must be 'driver' to update your driver profile.",
                    status=False,
                    data={
                        "suggestion": "Use /api/users/switch-role/ to switch to the driver role"
                    },
                ),
                status=403,
            )

        if not hasattr(user, "driver_profile"):
            return Response(
                api_response(
                    message="Driver profile does not exist. Create one first.",
                    status=False,
                ),
                status=404,
            )

        serializer = DriverProfileSerializer(
            user.driver_profile,
            data=data,
            partial=True,
            context={"request": request},
        )
        if serializer.is_valid():
            updated_profile = serializer.save()
            driver_profile = user.driver_profile
            old_docs = {
                'license_front_image': driver_profile.license_front_image,
                'license_back_image': driver_profile.license_back_image,
                'vehicle_photo_front': driver_profile.vehicle_photo_front,
                'vehicle_photo_back': driver_profile.vehicle_photo_back,
                'vehicle_photo_right': driver_profile.vehicle_photo_right,
                'vehicle_photo_left': driver_profile.vehicle_photo_left,
                'government_id_front': driver_profile.government_id_front,
                'government_id_back': driver_profile.government_id_back,
                'driver_license': driver_profile.driver_license,
                'vehicle_photo': driver_profile.vehicle_photo,
                'insurance_document': driver_profile.insurance_document,
            }
            if not is_staff and any(getattr(updated_profile, field) != old_docs[field] for field in old_docs):
                updated_profile.is_approved = False
                updated_profile.save(update_fields=['is_approved'])

            kyc = _compute_kyc(updated_profile, DRIVER_KYC_REQUIRED_FIELDS)

            return Response(
                api_response(
                    message="Driver profile updated successfully.",
                    status=True,
                    data={
                        "has_driver_profile": True,
                        "driver_profile": DriverProfileSerializer(updated_profile, context={"request": request}).data,
                        "kyc": kyc,
                    },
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


class LoginView(TokenObtainPairView):
    """
    View for user login using JWT authentication with email or phone number.
    """

    permission_classes = [AllowAny]
    serializer_class = CustomTokenObtainPairSerializer
    # throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_description=(
            "Login to get JWT tokens and user details " "using email or phone number"
        ),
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
                    required=["password"],
                    properties={
                        "email": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description=(
                                "User's email address "
                                "(optional if phone_number provided)"
                            ),
                        ),
                        "phone_number": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description=(
                                "User's phone number " "(optional if email provided)"
                            ),
                        ),
                        "password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="User's password"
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
                            type=openapi.TYPE_OBJECT, description="User details"
                        ),
                    },
                ),
            ),
            400: "Bad Request",
            401: "Invalid credentials",
            403: "Admin users cannot login via this endpoint",
            423: "Account locked",
            # 429: "Too Many Requests"
        },
    )
    def post(self, request, *args, **kwargs):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Create a new request with the credentials
        request.data.update(data)
        response = super().post(request, *args, **kwargs)

        if response.status_code == 200:
            # Get the user from the authentication
            from django.contrib.auth import authenticate

            user = authenticate(
                request=request,
                email=data.get("email"),
                phone_number=data.get("phone_number"),
                password=data.get("password"),
            )

            if user:
                # Check if user is admin/staff/superuser
                if user.is_staff or user.is_superuser:
                    return Response(
                        api_response(
                            message="Admin users cannot login via this endpoint",
                            status=False,
                        ),
                        status=http_status.HTTP_403_FORBIDDEN,
                    )

                # Reset failed attempts if any
                if (
                    hasattr(user, "failed_login_attempts")
                    and user.failed_login_attempts > 0
                ):
                    user.failed_login_attempts = 0
                    user.locked_until = None
                    user.save()

                user_data = UserSerializer(user).data

                # Add user details to response
                response_data = response.data
                response_data["user"] = user_data

            # Log successful login
            if user:
                identifier = data.get("email") or data.get("phone_number")
                UserActivityLog.objects.create(
                    user=user,
                    action="login",
                    description=f"Login attempt (identifier: {identifier})",
                    ip_address=request.META.get("REMOTE_ADDR"),
                    object_type="User",
                    object_id=user.id,
                    severity="low",
                )

            return Response(
                api_response(
                    message="Login successful", status=True, data=response_data
                )
            )

        return response


class TokenRefreshView(TokenRefreshView):
    """
    View for refreshing JWT tokens.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_description="Refresh JWT token",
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
            200: openapi.Response(
                description="Token refresh successful",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "access": openapi.Schema(
                            type=openapi.TYPE_STRING, description="New JWT access token"
                        ),
                    },
                ),
            ),
            400: "Bad Request",
            401: "Invalid token",
            429: "Too Many Requests",
        },
    )
    def post(self, request, *args, **kwargs):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            return Response(
                api_response(
                    message="Token refresh successful", status=True, data=response.data
                )
            )
        return Response(
            api_response(message="Invalid token", status=False),
            status=http_status.HTTP_401_UNAUTHORIZED,
        )


class PasswordResetRequestView(APIView):
    """
    View for requesting password reset.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_description="Request password reset",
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
                            type=openapi.TYPE_STRING, description="User's email address"
                        ),
                    },
                ),
            },
        ),
        responses={
            200: "Password reset email sent",
            400: "Bad Request",
            429: "Too Many Requests",
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        serializer = PasswordResetSerializer(data=data)
        serializer.is_valid(raise_exception=True) or (
            raise_serializer_error_msg(errors=serializer.errors)
        )

        serializer.save()

        return Response(
            api_response(message="Password reset email sent successfully", status=True)
        )
        # serializer = PasswordResetSerializer(data=data)

        # if serializer.is_valid():
        #     print(serializer)
        #     serializer.save()
        #     return Response(
        #         api_response(
        #             message="Password reset email sent successfully",
        #             status=True
        #         )
        #     )

        # return Response(
        #     api_response(
        #         message="Invalid data",
        #         status=False,
        #         data=serializer.errors
        #     ),
        #     status=http_status.HTTP_400_BAD_REQUEST
        # )


class PasswordResetConfirmView(APIView):
    """
    View for confirming password reset.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_description="Confirm password reset",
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
                        "token": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Password reset token"
                        ),
                        "password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="New password"
                        ),
                        "password_confirm": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Confirm new password"
                        ),
                    },
                ),
            },
        ),
        responses={
            200: "Password reset successful",
            400: "Bad Request",
            429: "Too Many Requests",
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
        password_confirm = data.get("password_confirm")

        if password != password_confirm:
            return Response(
                api_response(message="Passwords do not match", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            # Validate password
            validate_password(password)

            # Verify token and get user
            from users.models import PasswordResetToken
            reset_token = PasswordResetToken.objects.filter(token=token, is_used=False).first()
            
            if not reset_token or not reset_token.is_valid():
                return Response(
                    api_response(message="Invalid or expired token", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )
            
            user = reset_token.user

            # Update password
            user.set_password(password)
            user.save()
            
            # Mark token as used
            reset_token.is_used = True
            reset_token.save()

            return Response(
                api_response(message="Password reset successful", status=True)
            )
        except ValidationError as e:
            return Response(
                api_response(
                    message="Invalid password",
                    status=False,
                    data={"errors": list(e.messages)},
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        except User.DoesNotExist:
            return Response(
                api_response(message="Invalid or expired token", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )


class ChangePasswordView(APIView):
    """
    View for changing user password.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [UserRateThrottle]

    @swagger_auto_schema(
        operation_description="Change user password",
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
                    properties={
                        "old_password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Current password"
                        ),
                        "new_password": openapi.Schema(
                            type=openapi.TYPE_STRING, description="New password"
                        ),
                        "new_password_confirm": openapi.Schema(
                            type=openapi.TYPE_STRING, description="Confirm new password"
                        ),
                    },
                    required=[
                        "old_password",
                        "new_password",
                        "new_password_confirm",
                    ],  # noqa
                ),
            },
        ),
        responses={
            200: "Password changed successfully",
            400: "Bad Request",
            401: "Unauthorized",
            429: "Too Many Requests",
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        serializer = ChangePasswordSerializer(data=data)
        if serializer.is_valid():
            user = request.user
            if not user.check_password(serializer.validated_data["old_password"]):
                return Response(
                    api_response(message="Invalid old password", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            try:
                validate_password(serializer.validated_data["new_password"], user)
            except ValidationError as e:
                return Response(
                    api_response(
                        message="Invalid password",
                        status=False,
                        data={"errors": list(e.messages)},
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            user.set_password(serializer.validated_data["new_password"])
            user.save()
            return Response(
                api_response(message="Password changed successfully", status=True)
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
            status=http_status.HTTP_400_BAD_REQUEST,
        )


class LogoutView(APIView):
    """
    View for user logout.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [UserRateThrottle]

    @swagger_auto_schema(
        operation_description="Logout and blacklist the refresh token",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["refresh"],
            properties={
                "refresh": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="JWT refresh token to blacklist",
                ),
            },
        ),
        responses={
            200: "Logout successful",
            400: "Bad Request",
            401: "Unauthorized",
            429: "Too Many Requests",
        },
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            refresh_token = data.get("refresh")
            token = RefreshToken(refresh_token)
            token.blacklist()
            return Response(api_response(message="Logout successful", status=True))
        except Exception:
            return Response(
                api_response(message="Invalid token", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = CustomLimitOffsetPagination

    @swagger_auto_schema(
        operation_description="Get a paginated list of notifications "
        "for the authenticated user.",
        manual_parameters=[
            openapi.Parameter(
                "is_read",
                openapi.IN_QUERY,
                description="Filter by read status",  # noqa
                type=openapi.TYPE_BOOLEAN,
                required=False,
            ),
            openapi.Parameter(
                "category",
                openapi.IN_QUERY,
                description="Filter by category (admin_chat, general, user_chat)",  # noqa
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "limit",
                openapi.IN_QUERY,
                description="Number of results to return per page",
                type=openapi.TYPE_INTEGER,
                required=False,
            ),
            openapi.Parameter(
                "offset",
                openapi.IN_QUERY,
                description="The initial index from which to return the results",
                type=openapi.TYPE_INTEGER,
                required=False,
            ),
        ],
        responses={200: NotificationSerializer(many=True)},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Filter notifications by authenticated user and their active role
        active_role = getattr(request.user, "active_role", None)
        active_role_name = active_role.name if active_role else None

        logger.info(
            f"Fetching notifications for user {request.user.id} "
            f"with active_role: {active_role_name} -- {active_role}"
        )

        notifications = Notification.objects.filter(user=request.user)

        # Filter by active role if user has one
        if active_role:
            # Base filter: notifications for this user and (this role or no role)
            role_filter = models.Q(role=active_role) | models.Q(role__isnull=True)
            notifications = notifications.filter(role_filter)

            # Defensive fix for legacy untagged notifications:
            # If active_role is primary_user, exclude notifications that look like they belong to other roles
            if active_role.name == 'primary_user':
                notifications = notifications.exclude(
                    models.Q(role__isnull=True) & 
                    (
                        models.Q(title__icontains='Repair') | 
                        models.Q(message__icontains='Repair') |
                        models.Q(title__icontains='Ride') |
                        models.Q(message__icontains='Ride')
                    )
                )
            logger.info(
                f"Filtered notifications by role: {active_role_name}. "
                f"Count: {notifications.count()}"
            )
        else:
            logger.warning(
                f"User {request.user.id} has no active_role set. "
                f"Showing all notifications."
            )

        notifications = notifications.order_by("-created_at")

        # Filter by category if provided
        category = request.query_params.get("category")
        if category:
            if category == "admin_chat":
                notifications = notifications.filter(notification_type="support_chat")
            elif category == "user_chat":
                # Assuming 'chat' or 'user_chat' is used for peer-to-peer chats
                notifications = notifications.filter(
                    models.Q(notification_type="chat") | 
                    models.Q(notification_type="user_chat")
                )
            elif category == "general":
                # General notifications are those that are NOT chat-related
                notifications = notifications.exclude(
                    notification_type__in=["support_chat", "chat", "user_chat"]
                )

        is_read = request.query_params.get("is_read")
        if is_read is not None:
            is_read = is_read.lower() == "true"
            notifications = notifications.filter(is_read=is_read)

        notification_type = request.query_params.get("type")
        if notification_type:
            notifications = notifications.filter(notification_type=notification_type)
        paginator = self.pagination_class()
        paginated_notifications = paginator.paginate_queryset(notifications, request)
        serializer = NotificationSerializer(paginated_notifications, many=True)
        response = paginator.get_paginated_response(serializer.data)

        return Response(
            api_response(
                message="Notifications retrieved successfully",
                status=True,
                data=response.data,
            )
        )


class NotificationDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get a specific notification.",
        responses={200: NotificationSerializer()},
    )
    def get(self, request, notification_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        active_role = getattr(request.user, "active_role", None)
        try:
            # Filter by authenticated user and their active role
            queryset = Notification.objects.filter(user=request.user)
            if active_role:
                queryset = queryset.filter(
                    models.Q(role=active_role) | models.Q(role__isnull=True)
                )

            notification = queryset.get(id=notification_id)
            serializer = NotificationSerializer(notification)
            return Response(
                api_response(
                    message="Notification retrieved successfully",
                    status=True,
                    data=serializer.data,
                )
            )
        except Notification.DoesNotExist:
            return Response(
                api_response(message="Notification not found", status=False),
                status=http_status.HTTP_404_NOT_FOUND,
            )

    @swagger_auto_schema(
        operation_description="Mark notification as read.",
        responses={200: NotificationSerializer()},
    )
    def patch(self, request, notification_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        active_role = getattr(request.user, "active_role", None)
        try:
            # Filter by authenticated user and their active role
            queryset = Notification.objects.filter(user=request.user)
            if active_role:
                queryset = queryset.filter(
                    models.Q(role=active_role) | models.Q(role__isnull=True)
                )

            notification = queryset.get(id=notification_id)
            notification.mark_as_read()
            serializer = NotificationSerializer(notification)
            return Response(
                api_response(
                    message="Notification marked as read",
                    status=True,
                    data=serializer.data,
                )
            )
        except Notification.DoesNotExist:
            return Response(
                api_response(message="Notification not found", status=False),
                status=http_status.HTTP_404_NOT_FOUND,
            )


class NotificationMarkAllReadView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Mark all user notifications as read.",
        responses={200: openapi.Response("All notifications marked as read")},
    )
    def post(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        active_role = getattr(request.user, "active_role", None)
        queryset = Notification.objects.filter(user=request.user, is_read=False)
        if active_role:
            queryset = queryset.filter(
                models.Q(role=active_role) | models.Q(role__isnull=True)
            )

        updated_count = queryset.update(is_read=True, read_at=timezone.now())
        return Response(
            api_response(
                message=f"Marked {updated_count} notifications as read",
                status=True,
                data={"updated_count": updated_count},
            )
        )


class DeviceRegistrationView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Register a device for push notifications",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["fcm_token"],
            properties={
                "fcm_token": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Firebase Cloud Messaging token",
                ),
            },
        ),
        responses={201: openapi.Response("Device registered successfully")},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        fcm_token = request.data.get("fcm_token")
        if not fcm_token:
            return Response(
                api_response(message="FCM token is required", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Create or update device
        device, created = Device.objects.get_or_create(
            fcm_token=fcm_token, defaults={"user": request.user, "is_active": True}
        )

        if not created:
            # Update existing device
            device.user = request.user
            device.is_active = True
            device.save()

        return Response(
            api_response(
                message="Device registered successfully",
                status=True,
                data={"device_id": str(device.id)},
            ),
            status=http_status.HTTP_201_CREATED,
        )

    @swagger_auto_schema(
        operation_description="Unregister a device for push notifications",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["fcm_token"],
            properties={
                "fcm_token": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Firebase Cloud Messaging token",
                ),
            },
        ),
        responses={200: openapi.Response("Device unregistered successfully")},
    )
    def delete(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        fcm_token = request.data.get("fcm_token")
        if not fcm_token:
            return Response(
                api_response(message="FCM token is required", status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Deactivate device
        Device.objects.filter(fcm_token=fcm_token, user=request.user).update(
            is_active=False
        )

        return Response(
            api_response(message="Device unregistered successfully", status=True)
        )


class EmailVerificationAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    @swagger_auto_schema(
        operation_description="Verify a user's email address using a verification token.",  # noqa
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
                    properties={
                        "token": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="The email verification token sent to the user's email.",  # noqa
                        ),
                    },
                    example={"token": "your-verification-token"},
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Email verified successfully.",
                examples={
                    "application/json": {
                        "message": "Email verified successfully.",
                        "status": True,
                    }
                },
            ),
            400: openapi.Response(
                description="Invalid token or bad request.",
                examples={
                    "application/json": {
                        "message": "Invalid or expired token.",
                        "status": False,
                    }
                },
            ),
        },
    )
    def post(self, request):
        """
        Verify a user's email address using a verification token.

        Expects a POST request with a 'token' in the body.
        """
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        serializer = EmailVerificationSerializer(data=data)
        if serializer.is_valid():
            serializer.save()
            return Response(
                api_response(message="Email verified successfully.", status=True),
                status=http_status.HTTP_200_OK,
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
            status=http_status.HTTP_400_BAD_REQUEST,
        )


class MechanicReviewListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = CustomLimitOffsetPagination

    @swagger_auto_schema(
        operation_description="List reviews for a mechanic. Get the MechanicProfile from the User UUID.",
        responses={200: MechanicReviewSerializer(many=True)},
    )
    def get(self, request, user_id):
        # Get the MechanicProfile from the User UUID
        try:
            from users.models import User

            mechanic_user = User.objects.get(id=user_id)
            mechanic_profile = getattr(mechanic_user, "mechanic_profile", None)
            if not mechanic_profile:
                return Response(
                    api_response(
                        message="User does not have a mechanic profile.",
                        status=False,
                    ),
                    status=404,
                )
        except User.DoesNotExist:
            return Response(
                api_response(
                    message="Mechanic not found.",
                    status=False,
                ),
                status=404,
            )

        reviews = (
            MechanicReview.objects.filter(mechanic=mechanic_profile)
            .select_related("mechanic", "mechanic__user", "repair_request")
            .order_by("-created_at")
        )
        paginator = self.pagination_class()
        paginated_reviews = paginator.paginate_queryset(reviews, request)
        serializer = MechanicReviewSerializer(paginated_reviews, many=True)
        return Response(
            api_response(
                message="Mechanic reviews retrieved successfully.",
                status=True,
                data=serializer.data,
            ),
            status=200,
        )

    @swagger_auto_schema(
        operation_description="Create a review for a mechanic. Get the MechanicProfile from the User UUID.",
        request_body=MechanicReviewSerializer,
        responses={201: MechanicReviewSerializer()},
    )
    def post(self, request, user_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=400,
            )

        # Get the MechanicProfile from the User UUID
        try:
            from users.models import User, MechanicReview

            mechanic_user = User.objects.get(id=user_id)
            mechanic_profile = getattr(mechanic_user, "mechanic_profile", None)
            if not mechanic_profile:
                return Response(
                    api_response(
                        message="User does not have a mechanic profile.",
                        status=False,
                    ),
                    status=404,
                )
            # Only allow reviewing of approved mechanics
            if not getattr(mechanic_profile, "is_approved", False):
                return Response(
                    api_response(
                        message="You can only review an approved mechanic.",
                        status=False,
                    ),
                    status=403,
                )
        except User.DoesNotExist:
            return Response(
                api_response(
                    message="Mechanic not found.",
                    status=False,
                ),
                status=404,
            )

        # Check if user has already reviewed this mechanic
        if MechanicReview.objects.filter(
            user=request.user, mechanic=mechanic_profile
        ).exists():
            return Response(
                api_response(
                    message="You have already reviewed this mechanic.",
                    status=False,
                ),
                status=400,
            )

        # Optional repair_request linkage
        repair_request = None
        req_id = data.pop("request_id", None) or data.pop("repair_request_id", None)
        if req_id:
            from uuid import UUID
            from mechanics.models import RepairRequest
            try:
                req_uuid = UUID(str(req_id))
                repair_request = RepairRequest.objects.get(id=req_uuid)
            except (ValueError, TypeError, RepairRequest.DoesNotExist):
                return Response(
                    api_response(
                        message="Invalid or non-existent request_id.",
                        status=False,
                    ),
                    status=400,
                )

        # Remove user_id from data if present (it's in the URL)
        data.pop("user_id", None)

        serializer = MechanicReviewSerializer(
            data=data,
            context={"request": request},
        )
        if serializer.is_valid():
            # Use the MechanicProfile's ID (integer) instead of UUID
            serializer.save(
                user=request.user,
                mechanic=mechanic_profile,
                repair_request=repair_request,
            )
            return Response(
                api_response(
                    message="Review created successfully.",
                    status=True,
                    data=serializer.data,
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


class MechanicReviewDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Update or delete a mechanic review",
        request_body=MechanicReviewSerializer,
        responses={200: MechanicReviewSerializer()},
    )
    def put(self, request, user_id, pk):
        # Use the same incoming_request_checks as in the POST logic
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=400,
            )

        # Get the MechanicProfile from the User UUID
        from users.models import MechanicReview, User

        try:
            mechanic_user = User.objects.get(id=user_id)
            mechanic_profile = getattr(mechanic_user, "mechanic_profile", None)
            if not mechanic_profile:
                return Response(
                    api_response(
                        message="User does not have a mechanic profile.", status=False
                    ),
                    status=404,
                )
        except User.DoesNotExist:
            return Response(
                api_response(message="Mechanic not found.", status=False), status=404
            )

        # Get the MechanicReview, ensure ownership
        try:
            review = MechanicReview.objects.get(
                pk=pk,
                mechanic=mechanic_profile,  # Use mechanic object, not mechanic_id with UUID
                user=request.user,
            )
        except MechanicReview.DoesNotExist:
            return Response(
                api_response(message="Review not found.", status=False), status=404
            )

        # Remove mechanic_id and user from data if present (since those can't be updated)
        data.pop("mechanic", None)
        data.pop("mechanic_id", None)
        data.pop("user", None)
        data.pop("user_id", None)

        # Validate mechanic profile is still reviewable/approved (like in the POST)
        if not getattr(mechanic_profile, "is_approved", False):
            return Response(
                api_response(
                    message="You can only update a review for an approved mechanic.",
                    status=False,
                ),
                status=403,
            )

        serializer = MechanicReviewSerializer(
            review,
            data=data,
            partial=True,
            context={"request": request},
        )
        if serializer.is_valid():
            serializer.save()
            return Response(
                api_response(
                    message="Review updated successfully.",
                    status=True,
                    data=serializer.data,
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

    def delete(self, request, user_id, pk):
        # Get the MechanicProfile from the User UUID
        from users.models import MechanicReview, User

        try:
            mechanic_user = User.objects.get(id=user_id)
            mechanic_profile = getattr(mechanic_user, "mechanic_profile", None)
            if not mechanic_profile:
                return Response(
                    api_response(
                        message="User does not have a mechanic profile.", status=False
                    ),
                    status=404,
                )
        except User.DoesNotExist:
            return Response(
                api_response(message="Mechanic not found.", status=False), status=404
            )

        try:
            review = MechanicReview.objects.get(
                pk=pk,
                mechanic=mechanic_profile,  # Use mechanic object, not mechanic_id with UUID
                user=request.user,
            )
        except MechanicReview.DoesNotExist:
            return Response(
                api_response(message="Review not found.", status=False), status=404
            )
        review.delete()
        return Response(
            api_response(message="Review deleted successfully.", status=True),
            status=200,
        )


class DriverReviewListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="List and create reviews for a driver",
        responses={200: DriverReviewSerializer(many=True)},
    )
    def get(self, request, driver_id):
        # Get the DriverProfile from the User UUID
        try:
            from users.models import User

            driver_user = User.objects.get(id=driver_id)
            driver_profile = getattr(driver_user, "driver_profile", None)
            if not driver_profile:
                return Response(
                    api_response(
                        message="User does not have a driver profile.",
                        status=False,
                    ),
                    status=404,
                )
        except User.DoesNotExist:
            return Response(
                api_response(
                    message="Driver not found.",
                    status=False,
                ),
                status=404,
            )

        reviews = DriverReview.objects.filter(driver=driver_profile).order_by(
            "-created_at"
        )
        serializer = DriverReviewSerializer(reviews, many=True)
        return Response(
            api_response(
                message="Driver reviews retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description="Create a review for a specific driver.",
        request_body=DriverReviewSerializer,
        responses={
            201: DriverReviewSerializer,
            400: "Bad Request",
            403: "Forbidden",
            404: "Not Found",
        },
    )
    def post(self, request, driver_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        # Get the DriverProfile from the User UUID
        try:
            from users.models import User, DriverReview

            driver_user = User.objects.get(id=driver_id)
            driver_profile = getattr(driver_user, "driver_profile", None)
            if not driver_profile:
                return Response(
                    api_response(
                        message="User does not have a driver profile.",
                        status=False,
                    ),
                    status=404,
                )
            # Only allow reviewing of approved drivers
            if not getattr(driver_profile, "is_approved", False):
                return Response(
                    api_response(
                        message="You can only review an approved driver.",
                        status=False,
                    ),
                    status=403,
                )
        except User.DoesNotExist:
            return Response(
                api_response(
                    message="Driver not found.",
                    status=False,
                ),
                status=404,
            )

        # Check if user has already reviewed this driver
        if DriverReview.objects.filter(
            user=request.user, driver=driver_profile
        ).exists():
            return Response(
                api_response(
                    message="You have already reviewed this driver.",
                    status=False,
                ),
                status=400,
            )

        # Remove driver_id from data if present (it's in the URL)
        data.pop("driver_id", None)

        serializer = DriverReviewSerializer(data=data, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=request.user, driver=driver_profile)
            return Response(
                api_response(
                    message="Review created successfully.",
                    status=True,
                    data=serializer.data,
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


class DriverReviewDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Update or delete a driver review",
        request_body=DriverReviewSerializer,
        responses={200: DriverReviewSerializer()},
    )
    def put(self, request, driver_id, pk):
        # Get the DriverProfile from the User UUID
        from users.models import User, DriverReview

        try:
            driver_user = User.objects.get(id=driver_id)
            driver_profile = getattr(driver_user, "driver_profile", None)
            if not driver_profile:
                return Response(
                    api_response(
                        message="User does not have a driver profile.", status=False
                    ),
                    status=404,
                )
        except User.DoesNotExist:
            return Response(
                api_response(message="Driver not found.", status=False), status=404
            )

        # Get the DriverReview, ensure ownership
        try:
            review = DriverReview.objects.get(
                pk=pk,
                driver=driver_profile,  # Use driver object, not driver_id with UUID
                user=request.user,
            )
        except DriverReview.DoesNotExist:
            return Response(
                api_response(message="Review not found.", status=False), status=404
            )

        # Validate driver profile is still reviewable/approved
        if not getattr(driver_profile, "is_approved", False):
            return Response(
                api_response(
                    message="You can only update a review for an approved driver.",
                    status=False,
                ),
                status=403,
            )

        # Remove driver_id and user from data if present (since those can't be updated)
        data = request.data.copy() if hasattr(request, "data") else {}
        data.pop("driver", None)
        data.pop("driver_id", None)
        data.pop("user", None)
        data.pop("user_id", None)

        serializer = DriverReviewSerializer(
            review, data=data, partial=True, context={"request": request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(
                api_response(
                    message="Review updated successfully.",
                    status=True,
                    data=serializer.data,
                )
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

    @swagger_auto_schema(
        operation_description="Delete a review for a driver by its ID (pk) and the driver's user ID (driver_id). Only allows the author to delete their own review.",
        responses={
            200: openapi.Response(
                description="Review deleted successfully.",
                examples={
                    "application/json": {
                        "message": "Review deleted successfully.",
                        "status": True,
                        "data": {},
                    }
                },
            ),
            404: openapi.Response(
                description="Driver or review not found.",
                examples={
                    "application/json": {
                        "message": "Review not found.",
                        "status": False,
                    }
                },
            ),
        },
    )
    def delete(self, request, driver_id, pk):
        """
        Delete a review for a driver.
        """
        from users.models import User, DriverReview

        try:
            driver_user = User.objects.get(id=driver_id)
            driver_profile = getattr(driver_user, "driver_profile", None)
            if not driver_profile:
                return Response(
                    api_response(
                        message="User does not have a driver profile.", status=False
                    ),
                    status=404,
                )
        except User.DoesNotExist:
            return Response(
                api_response(message="Driver not found.", status=False), status=404
            )

        try:
            review = DriverReview.objects.get(
                pk=pk,
                driver=driver_profile,  # Use driver object, not driver_id with UUID
                user=request.user,
            )
        except DriverReview.DoesNotExist:
            return Response(
                api_response(message="Review not found.", status=False), status=404
            )
        review.delete()
        return Response(
            api_response(message="Review deleted successfully.", status=True, data={})
        )


class DriverLocationUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description=("Update driver current location (latitude, longitude)"),
        request_body=DriverLocationUpdateSerializer,
        responses={200: DriverLocationUpdateSerializer()},
    )
    def patch(self, request):
        user = request.user
        if not hasattr(user, "driver_profile"):
            return Response(
                api_response(message="User is not a driver.", status=False), status=403
            )
        serializer = DriverLocationUpdateSerializer(
            user.driver_profile, data=request.data, partial=True
        )
        if serializer.is_valid():
            serializer.save()
            return Response(
                api_response(
                    message="Driver location updated successfully.",
                    status=True,
                    data=serializer.data,
                )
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


class BankAccountListCreateView(APIView):
    """List and create bank accounts."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="List user's bank accounts",
        responses={200: BankAccountSerializer(many=True)},
    )
    def get(self, request):
        """List user's bank accounts."""
        bank_accounts = BankAccount.objects.filter(
            user=request.user, is_active=True
        ).order_by("-created_at")

        serializer = BankAccountSerializer(bank_accounts, many=True)
        return Response(
            api_response(
                message="Bank accounts retrieved successfully",
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description="Add a new bank account",
        request_body=BankAccountCreateSerializer,
        responses={201: BankAccountSerializer()},
    )
    def post(self, request):
        """Create a new bank account."""
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)
        serializer = BankAccountCreateSerializer(
            data=data, context={"request": request}
        )
        if serializer.is_valid():
            bank_account = serializer.save(user=request.user)

            if not BankAccount.objects.filter(
                user=request.user, is_default=True, is_active=True
            ).exists():
                bank_account.is_default = True
                bank_account.save(update_fields=["is_default"])

            # Verify account with Paystack
            self._verify_bank_account(bank_account)

            response_serializer = BankAccountSerializer(bank_account)
            return Response(
                api_response(
                    message="Bank account added successfully",
                    status=True,
                    data=response_serializer.data,
                ),
                status=201,
            )
        return Response(
            api_response(message=serializer.errors, status=False), status=400
        )

    def _verify_bank_account(self, bank_account):
        """Verify bank account with Paystack."""
        from django.conf import settings
        import requests
        import logging

        logger = logging.getLogger(__name__)

        try:
            # Verify account number
            response = requests.get(
                "https://api.paystack.co/bank/resolve",
                params={
                    "account_number": bank_account.account_number,
                    "bank_code": bank_account.bank_code,
                },
                headers={
                    "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"
                },  # noqa
                timeout=30,
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("status"):
                    bank_account.account_name = data["data"]["account_name"]
                    bank_account.is_verified = True
                    bank_account.save()
                else:
                    logger.error(
                        "Paystack bank resolve returned status false for bank_account_id=%s: %s",
                        getattr(bank_account, "id", None),
                        data,
                    )
            else:
                logger.error(
                    "Paystack bank resolve failed for bank_account_id=%s (status %s): %s",
                    getattr(bank_account, "id", None),
                    response.status_code,
                    response.text,
                )
        except requests.RequestException:
            logger.exception(
                "Network error verifying bank account with Paystack for bank_account_id=%s",
                getattr(bank_account, "id", None),
            )
        except Exception:
            logger.exception(
                "Unexpected error verifying bank account with Paystack for bank_account_id=%s",
                getattr(bank_account, "id", None),
            )


class BanksListView(APIView):
    """List available banks from Paystack."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get list of available banks with codes",
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    "message": openapi.Schema(type=openapi.TYPE_STRING),
                    "data": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "name": openapi.Schema(type=openapi.TYPE_STRING),
                                "slug": openapi.Schema(type=openapi.TYPE_STRING),
                                "code": openapi.Schema(type=openapi.TYPE_STRING),
                                "longcode": openapi.Schema(type=openapi.TYPE_STRING),
                                "gateway": openapi.Schema(type=openapi.TYPE_STRING),
                                "pay_with_bank": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                                "active": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                                "country": openapi.Schema(type=openapi.TYPE_STRING),
                                "currency": openapi.Schema(type=openapi.TYPE_STRING),
                                "type": openapi.Schema(type=openapi.TYPE_STRING),
                                "id": openapi.Schema(type=openapi.TYPE_INTEGER),
                                "createdAt": openapi.Schema(type=openapi.TYPE_STRING),
                                "updatedAt": openapi.Schema(type=openapi.TYPE_STRING),
                            },
                        ),
                    ),
                },
            )
        },
    )
    def get(self, request):
        """Get list of banks from Paystack."""
        from django.conf import settings
        from django.core.cache import cache
        import requests

        # Check cache first
        cache_key = "paystack_banks_list"
        cached_data = cache.get(cache_key)
        if cached_data:
            return Response(
                api_response(
                    message="Banks retrieved from cache",
                    status=True,
                    data=cached_data,
                )
            )

        try:
            response = requests.get(
                "https://api.paystack.co/bank",
                headers={
                    "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"
                },
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("status"):
                    # Cache the banks data for 24 hours
                    cache.set(cache_key, data["data"], timeout=86400)
                    return Response(
                        api_response(
                            message="Banks retrieved successfully",
                            status=True,
                            data=data["data"],
                        )
                    )
                else:
                    return Response(
                        api_response(
                            message="Failed to retrieve banks",
                            status=False,
                        ),
                        status=400,
                    )
            else:
                return Response(
                    api_response(
                        message="Failed to retrieve banks from Paystack",
                        status=False,
                    ),
                    status=400,
                )
        except Exception as e:
            return Response(
                api_response(
                    message=f"An error occurred: {str(e)}",
                    status=False,
                ),
                status=500,
            )


class BankNameEnquiryView(APIView):
    """Resolve bank account name from account number and bank code."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Resolve account name from account number and bank code",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["account_number", "bank_code"],
            properties={
                "account_number": openapi.Schema(
                    type=openapi.TYPE_STRING, description="Account number to resolve"
                ),
                "bank_code": openapi.Schema(
                    type=openapi.TYPE_STRING, description="Bank code for the account"
                ),
            },
        ),
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    "message": openapi.Schema(type=openapi.TYPE_STRING),
                    "data": openapi.Schema(
                        type=openapi.TYPE_OBJECT,
                        properties={
                            "account_number": openapi.Schema(type=openapi.TYPE_STRING),
                            "account_name": openapi.Schema(type=openapi.TYPE_STRING),
                            "bank_code": openapi.Schema(type=openapi.TYPE_STRING),
                        },
                    ),
                },
            )
        },
    )
    def post(self, request):
        """Resolve account name using Paystack."""
        from django.conf import settings
        import requests
        import logging

        logger = logging.getLogger(__name__)

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=400)

        account_number = data.get("account_number")
        bank_code = data.get("bank_code")

        if not account_number or not bank_code:
            return Response(
                api_response(
                    message="account_number and bank_code are required",
                    status=False,
                ),
                status=400,
            )

        try:
            response = requests.get(
                "https://api.paystack.co/bank/resolve",
                params={
                    "account_number": account_number,
                    "bank_code": bank_code,
                },
                headers={
                    "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"
                },
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("status"):
                    account_data = data["data"]
                    return Response(
                        api_response(
                            message="Account resolved successfully",
                            status=True,
                            data={
                                "account_number": account_number,
                                "account_name": account_data["account_name"],
                                "bank_code": bank_code,
                            },
                        )
                    )
                else:
                    logger.error(f"Paystack account resolution failed: {data}")
                    return Response(
                        api_response(
                            message="Unable to verify account details. Please check your account number and bank.",
                            status=False,
                        ),
                        status=400,
                    )
            else:
                if response.status_code == 404:
                    logger.error(f"Paystack API error (status 404): Invalid bank code or account details - {response.text}")
                    return Response(
                        api_response(
                            message="Invalid bank code or account details. Please check your bank code and account number.",
                            status=False,
                        ),
                        status=400,
                    )
                else:
                    logger.error(f"Paystack API error (status {response.status_code}): {response.text}")
                    return Response(
                        api_response(
                            message="Account verification service is temporarily unavailable. Please try again later.",
                            status=False,
                        ),
                        status=400,
                    )
        except requests.RequestException as e:
            logger.exception(f"Network error during Paystack account resolution: {e}")
            return Response(
                api_response(
                    message="Account verification service is temporarily unavailable. Please try again later.",
                    status=False,
                ),
                status=500,
            )
        except Exception as e:
            logger.exception(f"Unexpected error during account resolution: {e}")
            return Response(
                api_response(
                    message="An unexpected error occurred. Please try again.",
                    status=False,
                ),
                status=500,
            )


class NINVerificationView(APIView):
    """
    Verify a user's National Identification Number (NIN) against the
    National Identity Management Commission (NIMC) database via Didit.
    """

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Verify National Identification Number (NIN)",
        operation_description=(
            "Verify an 11-digit Nigerian National Identification Number (NIN) via Didit's "
            "authoritative NIMC lookup service. Upon successful verification, the user's active "
            "or specified profile (mechanic, merchant, driver, rider, vehicle_rental) will have "
            "its NIN recorded and marked as verified."
        ),
        request_body=NINVerificationRequestSerializer,
        responses={
            200: openapi.Response(
                description="NIN successfully verified",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "verification_id": openapi.Schema(type=openapi.TYPE_STRING),
                                "status": openapi.Schema(type=openapi.TYPE_STRING),
                                "nin_masked": openapi.Schema(type=openapi.TYPE_STRING),
                                "updated_profiles": openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Schema(type=openapi.TYPE_STRING),
                                ),
                                "verified_at": openapi.Schema(type=openapi.TYPE_STRING),
                            },
                        ),
                    },
                ),
            ),
            400: "Bad Request / Verification Failure",
            500: "Internal Server Error",
        },
    )
    def post(self, request):
        if isinstance(request.data, dict) and "requestType" in request.data:
            status_, data = incoming_request_checks(request)
            if not status_:
                return Response(
                    api_response(message=data, status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )
        else:
            data = request.data

        serializer = NINVerificationRequestSerializer(data=data)
        if not serializer.is_valid():
            return Response(
                api_response(
                    message="Invalid input data.",
                    status=False,
                    errors=serializer.errors,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        validated_data = serializer.validated_data
        nin_number = validated_data["nin_number"]

        first_name = (validated_data.get("first_name") or user.first_name or "").strip()
        last_name = (validated_data.get("last_name") or user.last_name or "").strip()
        date_of_birth = validated_data.get("date_of_birth") or user.date_of_birth

        if not first_name or not last_name:
            return Response(
                api_response(
                    message="First name and last name are required for NIN verification. Please provide them or update your profile.",
                    status=False,
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Target role
        requested_role = validated_data.get("role")
        if requested_role:
            target_role = requested_role.lower().strip()
        elif user.active_role:
            target_role = user.active_role.name.lower()
        else:
            target_role = None

        # Call Didit Verification Service
        result = DiditVerificationService.verify_nin(
            nin=nin_number,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            vendor_data=str(user.id),
        )

        is_success = result.get("success", False)
        status_code = result.get("status", "FAILED")
        request_id = result.get("request_id")
        response_data = result.get("data", {})
        message = result.get("message", "NIN verification completed.")

        # Persist audit record in NINVerification
        verification_record = NINVerification.objects.create(
            user=user,
            nin_number=nin_number,
            status=NINVerification.STATUS_VERIFIED if is_success else NINVerification.STATUS_FAILED,
            request_id=request_id,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            role=target_role,
            response_data=response_data if isinstance(response_data, dict) else {},
            error_message=message if not is_success else None,
            verified_at=timezone.now() if is_success else None,
        )

        if not is_success:
            return Response(
                api_response(
                    message=message,
                    status=False,
                    data={
                        "verification_id": str(verification_record.id),
                        "status": status_code,
                        "request_id": request_id,
                    },
                ),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Update profiles on success
        now = timezone.now()
        updated_profiles = []

        profile_map = {
            "mechanic": "mechanic_profile",
            "merchant": "merchant_profile",
            "driver": "driver_profile",
            "rider": "rider_profile",
            "vehicle_rental": "vehicle_rental_profile",
        }

        if target_role and target_role in profile_map:
            profile_attr = profile_map[target_role]
            profile_instance = getattr(user, profile_attr, None)
            if profile_instance:
                profile_instance.nin_number = nin_number
                profile_instance.nin_is_verified = True
                profile_instance.nin_verified_at = now
                profile_instance.save(update_fields=["nin_number", "nin_is_verified", "nin_verified_at"])
                updated_profiles.append(target_role)
        else:
            for role_name, profile_attr in profile_map.items():
                profile_instance = getattr(user, profile_attr, None)
                if profile_instance:
                    profile_instance.nin_number = nin_number
                    profile_instance.nin_is_verified = True
                    profile_instance.nin_verified_at = now
                    profile_instance.save(update_fields=["nin_number", "nin_is_verified", "nin_verified_at"])
                    updated_profiles.append(role_name)

        # Update user names if previously blank
        user_updates = []
        if not user.first_name and first_name:
            user.first_name = first_name
            user_updates.append("first_name")
        if not user.last_name and last_name:
            user.last_name = last_name
            user_updates.append("last_name")
        if user_updates:
            user.save(update_fields=user_updates)

        # Send in-app notification
        try:
            NotificationService.create_notification(
                user=user,
                title="NIN Verified",
                message="Your National Identification Number (NIN) has been successfully verified.",
                notification_type="success",
            )
        except Exception as e:
            logging.getLogger(__name__).warning("Could not send notification for NIN verification: %s", e)

        return Response(
            api_response(
                message=message,
                status=True,
                data={
                    "verification_id": str(verification_record.id),
                    "status": "verified",
                    "nin_masked": verification_record.masked_nin,
                    "updated_profiles": updated_profiles,
                    "verified_at": now.isoformat(),
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class NINStatusView(APIView):
    """
    Get the authenticated user's current NIN verification status across all profiles.
    """

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Get NIN Verification Status",
        operation_description="Returns the authenticated user's NIN verification status, masked NIN, and recent verification history.",
        responses={
            200: openapi.Response(
                description="NIN Verification Status",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "is_nin_verified": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                                "verified_nin": openapi.Schema(type=openapi.TYPE_STRING),
                                "verified_at": openapi.Schema(type=openapi.TYPE_STRING),
                                "active_role": openapi.Schema(type=openapi.TYPE_STRING),
                                "profiles": openapi.Schema(type=openapi.TYPE_OBJECT),
                                "recent_verifications": openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_OBJECT)),
                            },
                        ),
                    },
                ),
            ),
        },
    )
    def get(self, request):
        user = request.user
        recent_verifications = NINVerification.objects.filter(user=user).order_by("-created_at")[:5]

        latest_verified = (
            NINVerification.objects.filter(user=user, status=NINVerification.STATUS_VERIFIED)
            .order_by("-verified_at")
            .first()
        )

        profile_map = {
            "mechanic": "mechanic_profile",
            "merchant": "merchant_profile",
            "driver": "driver_profile",
            "rider": "rider_profile",
            "vehicle_rental": "vehicle_rental_profile",
        }

        profiles_status = {}
        for role_name, attr_name in profile_map.items():
            profile = getattr(user, attr_name, None)
            if profile:
                masked = None
                if profile.nin_number and len(profile.nin_number) >= 4:
                    masked = f"*******{profile.nin_number[-4:]}"
                elif profile.nin_number:
                    masked = "*******"

                profiles_status[role_name] = {
                    "has_profile": True,
                    "nin_number": masked,
                    "nin_is_verified": getattr(profile, "nin_is_verified", False),
                    "nin_verified_at": (
                        profile.nin_verified_at.isoformat()
                        if getattr(profile, "nin_verified_at", None)
                        else None
                    ),
                }

        record_serializer = NINVerificationRecordSerializer(recent_verifications, many=True)

        return Response(
            api_response(
                message="NIN status retrieved successfully.",
                status=True,
                data={
                    "is_nin_verified": user.is_nin_verified,
                    "verified_nin": latest_verified.masked_nin if latest_verified else None,
                    "verified_at": (
                        latest_verified.verified_at.isoformat()
                        if latest_verified and latest_verified.verified_at
                        else None
                    ),
                    "active_role": user.active_role.name if user.active_role else None,
                    "profiles": profiles_status,
                    "recent_verifications": record_serializer.data,
                },
            ),
            status=http_status.HTTP_200_OK,
        )


class BankAccountDetailView(APIView):
    """Retrieve, update, and delete bank account."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get bank account details",
        responses={200: BankAccountSerializer()},
    )
    def get(self, request, pk):
        """Get bank account details."""
        try:
            bank_account = BankAccount.objects.get(id=pk, user=request.user)
            serializer = BankAccountSerializer(bank_account)
            return Response(
                api_response(
                    message="Bank account details retrieved",
                    status=True,
                    data=serializer.data,
                )
            )
        except BankAccount.DoesNotExist:
            return Response(
                api_response(message="Bank account not found", status=False), status=404
            )

    @swagger_auto_schema(
        operation_description="Update bank account",
        request_body=BankAccountSerializer,
        responses={200: BankAccountSerializer()},
    )
    def patch(self, request, pk):
        """Update bank account."""
        try:
            bank_account = BankAccount.objects.get(id=pk, user=request.user)
            serializer = BankAccountSerializer(
                bank_account, data=request.data, partial=True
            )
            if serializer.is_valid():
                updated = serializer.save()

                if getattr(updated, "is_default", False):
                    BankAccount.objects.filter(user=request.user).exclude(
                        id=updated.id
                    ).update(is_default=False)
                return Response(
                    api_response(
                        message="Bank account updated successfully",
                        status=True,
                        data=serializer.data,
                    )
                )
            return Response(
                api_response(message=serializer.errors, status=False), status=400
            )
        except BankAccount.DoesNotExist:
            return Response(
                api_response(message="Bank account not found", status=False), status=404
            )

    @swagger_auto_schema(operation_description="Delete bank account")
    def delete(self, request, pk):
        """Delete bank account."""
        try:
            bank_account = BankAccount.objects.get(id=pk, user=request.user)
            bank_account.is_active = False
            bank_account.save()
            return Response(
                api_response(message="Bank account deleted successfully", status=True)
            )
        except BankAccount.DoesNotExist:
            return Response(
                api_response(message="Bank account not found", status=False), status=404
            )


class WalletDetailView(APIView):
    """Get wallet details and balance."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get wallet details and balance",
        responses={200: WalletSerializer()},
    )
    def get(self, request):
        """Get wallet details."""
        wallet, created = Wallet.objects.get_or_create(user=request.user)
        serializer = WalletSerializer(wallet)
        return Response(
            api_response(
                message="Wallet details retrieved successfully",
                status=True,
                data=serializer.data,
            )
        )


class TransactionListView(APIView):
    """List user's transactions."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="List user's transactions with filtering",
        manual_parameters=[
            openapi.Parameter(
                "transaction_type",
                openapi.IN_QUERY,
                description="Filter by transaction type",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by transaction status",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "start_date",
                openapi.IN_QUERY,
                description="Filter from date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "end_date",
                openapi.IN_QUERY,
                description="Filter to date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={200: TransactionListSerializer(many=True)},
    )
    def get(self, request):
        """List user's transactions with filtering."""
        wallet, _ = Wallet.objects.get_or_create(user=request.user)
        transactions = wallet.transactions.all()

        # Apply filters
        transaction_type = request.query_params.get("transaction_type")
        if transaction_type:
            transactions = transactions.filter(
                transaction_type=transaction_type
            )  # noqa

        status = request.query_params.get("status")
        if status:
            transactions = transactions.filter(status=status)

        start_date = request.query_params.get("start_date")
        if start_date:
            transactions = transactions.filter(created_at__date__gte=start_date)  # noqa

        end_date = request.query_params.get("end_date")
        if end_date:
            transactions = transactions.filter(created_at__date__lte=end_date)

        # Pagination
        paginator = CustomLimitOffsetPagination()
        paginated_transactions = paginator.paginate_queryset(transactions, request)

        serializer = TransactionListSerializer(
            paginated_transactions, many=True
        )  # noqa
        return paginator.get_paginated_response(serializer.data)


class WithdrawalListView(APIView):
    """List user's withdrawal transactions."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="List user's withdrawal transactions",
        manual_parameters=[
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by transaction status",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "start_date",
                openapi.IN_QUERY,
                description="Filter from date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "end_date",
                openapi.IN_QUERY,
                description="Filter to date (YYYY-MM-DD)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={200: WithdrawalTransactionSerializer(many=True)},
    )
    def get(self, request):
        """List user's withdrawal transactions."""
        wallet, _ = Wallet.objects.get_or_create(user=request.user)
        withdrawals = wallet.transactions.filter(transaction_type="withdrawal")

        status = request.query_params.get("status")
        if status:
            withdrawals = withdrawals.filter(status=status)

        start_date = request.query_params.get("start_date")
        if start_date:
            withdrawals = withdrawals.filter(created_at__date__gte=start_date)

        end_date = request.query_params.get("end_date")
        if end_date:
            withdrawals = withdrawals.filter(created_at__date__lte=end_date)

        paginator = CustomLimitOffsetPagination()
        paginated_withdrawals = paginator.paginate_queryset(withdrawals, request)

        serializer = WithdrawalTransactionSerializer(
            paginated_withdrawals, many=True
        )
        return paginator.get_paginated_response(serializer.data)


class UserEarningsView(APIView):
    """Get consolidated earnings across all user roles."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get consolidated earnings for all user roles",
        responses={200: UserEarningsSerializer()},
    )
    def get(self, request):
        """Get consolidated earnings for all user roles."""
        from products.models import Order
        from mechanics.models import RepairRequest
        from rides.models import Ride
        from django.db.models import Sum

        user = request.user
        roles = [role.name for role in user.roles.all()]
        data = {"total_combined_earnings": 0, "currency": "NGN"}

        # Merchant Earnings
        if "merchant" in roles:
            from products.models import OrderItem
            from django.db.models import F

            # Aggregate earnings from order items of merchant's products in completed orders
            completed_items = OrderItem.objects.filter(
                product__merchant=user,
                order__status="completed"
            )
            
            total_earnings = completed_items.aggregate(
                total=Sum(F("price") * F("quantity"), output_field=models.DecimalField())
            )["total"] or 0
            
            pending_items = OrderItem.objects.filter(
                product__merchant=user,
                order__status__in=["paid", "shipped"]
            )
            
            pending_earnings = pending_items.aggregate(
                total=Sum(F("price") * F("quantity"), output_field=models.DecimalField())
            )["total"] or 0

            completed_count = Order.objects.filter(
                items__product__merchant=user,
                status="completed"
            ).distinct().count()

            data["merchant_earnings"] = {
                "total_earnings": total_earnings,
                "pending_earnings": pending_earnings,
                "completed_tasks": completed_count
            }
            data["total_combined_earnings"] += total_earnings


        # Mechanic Earnings
        if "mechanic" in roles:
            completed_repairs = RepairRequest.objects.filter(
                mechanic=user,
                status__in=["verify_completed", "completed"],
                payment_status="paid"
            )
            
            total_earnings = completed_repairs.aggregate(
                total=Sum("net_earnings")
            )["total"] or 0
            if total_earnings == 0:
                total_earnings = completed_repairs.aggregate(
                    total=Sum("actual_cost")
                )["total"] or 0
            
            pending_repairs = RepairRequest.objects.filter(
                mechanic=user,
                status__in=["accepted", "in_transit", "arrived", "in_progress", "completed"]
            ).exclude(payment_status="paid")
            
            pending_earnings = pending_repairs.aggregate(
                total=Sum("actual_cost")
            )["total"] or 0

            data["mechanic_earnings"] = {
                "total_earnings": total_earnings,
                "pending_earnings": pending_earnings,
                "completed_tasks": completed_repairs.count()
            }
            data["total_combined_earnings"] += total_earnings

        # Driver Earnings
        if "driver" in roles:
            # Use total_earnings from profile as the source of truth if available
            profile = getattr(user, "driver_profile", None)
            total_earnings = 0
            if profile:
                total_earnings = profile.total_earnings or 0
            else:
                # Fallback to summing completed rides
                completed_rides = Ride.objects.filter(
                    driver=user,
                    status="completed"
                )
                total_earnings = completed_rides.aggregate(
                    total=Sum("fare")
                )["total"] or 0

            completed_count = Ride.objects.filter(
                driver=user,
                status="completed"
            ).count()

            pending_earnings = Ride.objects.filter(
                driver=user,
                status__in=["accepted", "in_progress"]
            ).aggregate(
                total=Sum("fare")
            )["total"] or 0

            data["driver_earnings"] = {
                "total_earnings": total_earnings,
                "pending_earnings": pending_earnings,
                "completed_tasks": completed_count
            }
            data["total_combined_earnings"] += total_earnings

        return Response(
            api_response(
                message="Earnings retrieved successfully",
                status=True,
                data=data
            )
        )



class WalletTopUpView(APIView):
    """Top up wallet balance."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Top up wallet balance",
        request_body=WalletTopUpSerializer,
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    "payment_reference": openapi.Schema(type=openapi.TYPE_STRING),
                    "payment_url": openapi.Schema(type=openapi.TYPE_STRING),
                    "amount": openapi.Schema(type=openapi.TYPE_NUMBER),
                },
            )
        },
    )
    def post(self, request):
        """Top up wallet balance."""
        serializer = WalletTopUpSerializer(data=request.data)
        if serializer.is_valid():
            amount = serializer.validated_data["amount"]
            payment_method = serializer.validated_data["payment_method"]

            wallet, _ = Wallet.objects.get_or_create(user=request.user)

            # Check transaction limits
            can_transact, message = wallet.can_transact(amount)
            if not can_transact:
                return Response(api_response(message=message, status=False), status=400)

            if payment_method == "paystack":
                return self._initiate_paystack_payment(request, wallet, amount)
            elif payment_method == "bank_transfer":
                return self._initiate_bank_transfer(
                    request, wallet, amount, serializer.validated_data
                )  # noqa

        return Response(
            api_response(message=serializer.errors, status=False), status=400
        )

    def _initiate_paystack_payment(self, request, wallet, amount):
        """Initiate Paystack payment for wallet top-up."""
        from django.conf import settings
        import requests
        import uuid

        # Create transaction record
        transaction = Transaction.objects.create(
            wallet=wallet,
            amount=amount,
            transaction_type="top_up",
            status="pending",
            reference=f"TOPUP_{uuid.uuid4().hex[:8].upper()}",
            description="Wallet top-up via Paystack",
        )

        # Initialize Paystack payment
        headers = {
            "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "email": request.user.email,
            "amount": int(amount * 100),  # Paystack expects kobo
            "reference": transaction.reference,
            "callback_url": f"{settings.PAYSTACK_CALLBACK_URL}/wallet/topup/",
            "metadata": {
                "transaction_id": str(transaction.id),
                "wallet_id": str(wallet.id),
                "user_id": str(request.user.id),
            },
        }

        try:
            response = requests.post(
                "https://api.paystack.co/transaction/initialize",
                json=payload,
                headers=headers,
            )

            if response.status_code == 200:
                data = response.json().get("data", {})
                return Response(
                    api_response(
                        message="Payment initialized successfully",
                        status=True,
                        data={
                            "payment_reference": data.get("reference"),
                            "payment_url": data.get("authorization_url"),
                            "amount": amount,
                            "transaction_id": str(transaction.id),
                        },
                    )
                )
            else:
                transaction.mark_as_failed("Paystack initialization failed")
                return Response(
                    api_response(message="Failed to initialize payment", status=False),
                    status=400,
                )
        except Exception as e:
            transaction.mark_as_failed(str(e))
            return Response(
                api_response(message="Payment initialization error", status=False),
                status=500,
            )

    def _initiate_bank_transfer(self, request, wallet, amount, data):
        """Initiate bank transfer for wallet top-up."""
        bank_account_id = data.get("bank_account_id")

        try:
            bank_account = BankAccount.objects.get(
                id=bank_account_id, user=request.user, is_active=True
            )
        except BankAccount.DoesNotExist:
            return Response(
                api_response(message="Invalid bank account", status=False), status=400
            )

        # Create transaction record
        transaction = Transaction.objects.create(
            wallet=wallet,
            amount=amount,
            transaction_type="top_up",
            status="pending",
            reference=f"BANK_TRANSFER_{uuid.uuid4().hex[:8].upper()}",  # noqa
            description=f"Bank transfer to {bank_account.get_display_name()}",
        )

        return Response(
            api_response(
                message="Bank transfer initiated",
                status=True,
                data={
                    "transaction_id": str(transaction.id),
                    "amount": amount,
                    "bank_account": BankAccountSerializer(bank_account).data,
                    "reference": transaction.reference,
                },
            )
        )


class WalletWithdrawalView(APIView):
    """Withdraw from wallet to bank account."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Withdraw from wallet to bank account",
        request_body=WalletWithdrawalSerializer,
        responses={200: TransactionSerializer()},
    )
    def post(self, request):
        """Withdraw from wallet to bank account."""
        import uuid

        serializer = WalletWithdrawalSerializer(data=request.data)
        if serializer.is_valid():
            amount = serializer.validated_data["amount"]
            bank_account_id = serializer.validated_data.get("bank_account_id")
            description = serializer.validated_data.get(
                "description", "Wallet withdrawal"
            )  # noqa

            wallet, _ = Wallet.objects.get_or_create(user=request.user)

            # Check if user has sufficient balance
            if wallet.balance < amount:
                return Response(
                    api_response(message="Insufficient wallet balance", status=False),
                    status=400,
                )

            if bank_account_id:
                try:
                    bank_account = BankAccount.objects.get(
                        id=bank_account_id, user=request.user, is_active=True
                    )
                except BankAccount.DoesNotExist:
                    return Response(
                        api_response(message="Invalid bank account", status=False),
                        status=400,
                    )
            else:
                bank_account = (
                    BankAccount.objects.filter(
                        user=request.user, is_active=True, is_default=True
                    )
                    .order_by("-created_at")
                    .first()
                )
                if not bank_account:
                    bank_account = (
                        BankAccount.objects.filter(
                            user=request.user, is_active=True
                        )
                        .order_by("-created_at")
                        .first()
                    )
                if not bank_account:
                    return Response(
                        api_response(
                            message=(
                                "No active bank account found. Please add a bank account before withdrawing."
                            ),
                            status=False,
                        ),
                        status=400,
                    )

            # Create withdrawal transaction
            transaction = Transaction.objects.create(
                wallet=wallet,
                amount=amount,
                transaction_type="withdrawal",
                status="pending",
                reference=f"WITHDRAWAL_{uuid.uuid4().hex[:8].upper()}",
                description=description,
                metadata={
                    "bank_account_id": str(bank_account.id),
                    "bank_name": bank_account.bank_name,
                    "account_number": bank_account.account_number,
                },
            )

            # Process withdrawal (in production, this would integrate with Paystack transfer API)  # noqa
            try:
                # For now, we'll simulate the withdrawal process
                # In production, this would call Paystack's transfer API
                transaction.mark_as_processing()

                # Simulate processing delay
                import time

                time.sleep(1)

                # Mark as completed (in production, this would be done via webhook)  # noqa
                transaction.mark_as_completed()
                wallet.debit(
                    amount, f"Withdrawal to {bank_account.get_display_name()}"
                )  # noqa

                return Response(
                    api_response(
                        message="Withdrawal initiated successfully",
                        status=True,
                        data=TransactionSerializer(transaction).data,
                    )
                )
            except Exception as e:
                transaction.mark_as_failed(str(e))
                return Response(
                    api_response(message="Withdrawal failed", status=False), status=500
                )

        return Response(
            api_response(message=serializer.errors, status=False), status=400
        )


class MerchantSubscriptionInitView(APIView):
    """Initialize Paystack payment for merchant subscription."""

    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Initialize Merchant Subscription Payment",
        operation_description=(
            "Initializes a Paystack payment session for a merchant's monthly subscription fee (₦15,000). "
            "Returns a Paystack authorization URL and a transaction reference. "
            "After successful completion of payment on the Paystack page, the merchant's profile "
            "will be updated automatically via webhooks."
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['requestType', 'data'],
            properties={
                'requestType': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Type of request (e.g., 'inbound')",
                    example="inbound"
                ),
                'data': openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'callback_url': openapi.Schema(
                            type=openapi.TYPE_STRING, 
                            format=openapi.FORMAT_URI,
                            description="Optional custom callback URL after successful payment."
                        ),
                        'plan': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            default="monthly",
                            description="Subscription plan (currently only 'monthly' is supported)."
                        ),
                    }
                )
            }
        ),
        responses={
            200: openapi.Response(
                description="Subscription payment initialized successfully",
                schema=MerchantSubscriptionInitResponseSerializer
            ),
            400: openapi.Response(
                description="Bad Request - Initialization failed",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'message': openapi.Schema(type=openapi.TYPE_STRING, example="Failed to initialize subscription payment"),
                        'status': openapi.Schema(type=openapi.TYPE_BOOLEAN, example=False),
                    }
                )
            ),
            403: openapi.Response(
                description="Forbidden - User is not a merchant",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'message': openapi.Schema(type=openapi.TYPE_STRING, example="Only merchants can subscribe."),
                        'status': openapi.Schema(type=openapi.TYPE_BOOLEAN, example=False),
                    }
                )
            ),
            500: openapi.Response(
                description="Internal Server Error",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'message': openapi.Schema(type=openapi.TYPE_STRING, example="Payment initialization error: ..."),
                        'status': openapi.Schema(type=openapi.TYPE_BOOLEAN, example=False),
                    }
                )
            ),
        },
        # tags=["Subscription"]
    )
    def post(self, request):
        """Initialize merchant subscription payment."""
        from django.conf import settings
        from users.models import MerchantProfile, Transaction
        import requests
        import uuid

        # Standard check for incoming request wrapper
        status_, incoming_data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=incoming_data, status=False),
                status=400
            )

        # Ensure user has a valid role for subscription
        active_role = getattr(request.user, 'active_role', None)
        allowed_roles = ['merchant', 'mechanic', 'vehicle_rental']
        if not active_role or active_role.name not in allowed_roles:
            return Response(
                api_response(message="Your current role does not support subscriptions.", status=False),
                status=403
            )

        serializer = MerchantSubscriptionInitSerializer(data=incoming_data)
        if not serializer.is_valid():
            return Response(
                api_response(message=serializer.errors, status=False),
                status=400
            )

        custom_callback = serializer.validated_data.get('callback_url')
        amount = 15000  # Monthly fee of ₦15,000
        reference = f"SUB_{uuid.uuid4().hex[:8].upper()}"

        # Create a pending transaction record for the ledger
        transaction_obj = Transaction.objects.create(
            amount=amount,
            transaction_type="subscription",
            status="pending",
            reference=reference,
            description="Monthly Merchant Subscription Fee",
            # We don't link a wallet here as it's an external payment
        )

        # Initialize Paystack payment
        headers = {
            "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
        }
        
        callback_url = custom_callback or f"{settings.PAYSTACK_CALLBACK_URL}/merchant/subscription/"
        
        payload = {
            "email": request.user.email,
            "amount": int(amount * 100),  # Paystack expects kobo
            "reference": reference,
            "callback_url": callback_url,
            "metadata": {
                "subscription_payment": True,
                "user_id": str(request.user.id),
                "transaction_id": str(transaction_obj.id),
                "amount": amount,
            },
        }

        try:
            response = requests.post(
                "https://api.paystack.co/transaction/initialize",
                json=payload,
                headers=headers,
            )

            if response.status_code == 200:
                data = response.json().get("data", {})
                return Response(
                    api_response(
                        message="Subscription payment initialized successfully",
                        status=True,
                        data={
                            "payment_reference": data.get("reference"),
                            "payment_url": data.get("authorization_url"),
                            "amount": amount,
                            "transaction_id": str(transaction_obj.id),
                        },
                    )
                )
            else:
                transaction_obj.status = 'failed'
                transaction_obj.save()
                return Response(
                    api_response(message="Failed to initialize subscription payment", status=False),
                    status=400,
                )
        except Exception as e:
            transaction_obj.status = 'failed'
            transaction_obj.save()
            return Response(
                api_response(message=f"Payment initialization error: {str(e)}", status=False),
                status=500,
            )


class PaystackWebhookView(APIView):
    """Handle Paystack webhooks for wallet transactions."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @swagger_auto_schema(
        operation_description="Handle Paystack webhooks",
        request_body=PaystackWebhookSerializer,
        responses={
            200: openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={"status": openapi.Schema(type=openapi.TYPE_STRING)},
            )
        },
    )
    def post(self, request):
        """Handle Paystack webhooks."""
        from django.conf import settings
        import hmac
        import hashlib

        # Verify webhook signature
        signature = request.headers.get("X-Paystack-Signature")
        if not signature:
            return Response({"status": "error"}, status=400)

        # Verify signature
        expected_signature = hmac.new(
            settings.PAYSTACK_SECRET_KEY.encode("utf-8"), request.body, hashlib.sha512
        ).hexdigest()

        if not hmac.compare_digest(signature, expected_signature):
            return Response({"status": "error"}, status=400)

        # Process webhook
        event = request.data.get("event")
        data = request.data.get("data", {})
        reference = data.get("reference")

        if event == "charge.success" and reference:
            try:
                from django.db import transaction

                with transaction.atomic():
                    metadata = data.get("metadata") or {}
                    # Handle VIN history report payment
                    if metadata.get("type") == "vin_history_report":
                        from vehicles.services import handle_vin_history_webhook

                        handle_vin_history_webhook(data)
                    # Handle wallet top-up
                    elif reference.startswith("TOPUP_"):
                        self._handle_wallet_topup(data)
                    # Handle subscription payment
                    elif reference.startswith("SUB_"):
                        self._handle_subscription_payment(data)
                    # Handle repair payment
                    elif reference.startswith("REPAIR_"):
                        self._handle_repair_payment(data)
                    # Handle order payment
                    else:
                        self._handle_order_payment(data)
            except Exception as e:
                from django.utils.log import logger

                logger.error(f"Webhook processing error: {e}")
                return Response({"status": "error"}, status=500)

        return Response({"status": "success"})

    def _handle_subscription_payment(self, data):
        """Handle subscription payment webhook for various roles."""
        reference = data.get("reference")
        metadata = data.get("metadata", {})
        user_id = metadata.get("user_id")
        transaction_id = metadata.get("transaction_id")

        if not user_id:
            return

        try:
            from users.models import User, MerchantProfile, MechanicProfile, VehicleRentalProfile, Transaction, Role
            from django.utils import timezone
            from datetime import timedelta
            from users.services import NotificationService

            user = User.objects.get(id=user_id)
            profile = None
            role_name = ""
            benefit_msg = ""
            
            # Identify which profile to update based on active role or existing profiles
            # In a multi-role system, we check the profile corresponding to the payment context if possible, 
            # or use the user's active role.
            if hasattr(user, 'merchant_profile'):
                profile = user.merchant_profile
                role_name = Role.MERCHANT
                benefit_msg = "You now have unlimited product uploads for the next 30 days!"
            elif hasattr(user, 'mechanic_profile'):
                profile = user.mechanic_profile
                role_name = Role.MECHANIC
                benefit_msg = "Your professional mechanic profile is now active for the next 30 days!"
            elif hasattr(user, 'vehicle_rental_profile'):
                profile = user.vehicle_rental_profile
                role_name = Role.VEHICLE_RENTAL
                benefit_msg = "Your vehicle rental profile is now active for the next 30 days!"

            if profile:
                # Update subscription status
                profile.is_subscribed = True
                # Set expiry to 30 days from now (Monthly)
                profile.subscription_expires_at = timezone.now() + timedelta(days=30)
                profile.subscription_payment_reference = reference
                profile.save()

                # Update transaction status in ledger
                if transaction_id:
                    try:
                        transaction = Transaction.objects.get(id=transaction_id)
                        transaction.status = 'completed'
                        transaction.save()
                    except Transaction.DoesNotExist:
                        logger.warning(f"Transaction {transaction_id} not found during subscription success")

                # Send notification
                role_obj, _ = Role.objects.get_or_create(name=role_name)
                NotificationService.create_notification(
                    user=user,
                    title="Subscription Successful",
                    message=f"Your monthly subscription has been activated. {benefit_msg}",
                    notification_type="success",
                    role=role_obj
                )
            else:
                logger.error(f"No suitable profile found for user_id={user_id} during subscription processing")

        except User.DoesNotExist:
            logger.error(f"User not found for user_id={user_id} during subscription processing")
        except Exception as e:
            logger.error(f"Error processing subscription payment for reference {reference}: {e}")

    def _handle_wallet_topup(self, data):
        """Handle wallet top-up webhook."""
        reference = data.get("reference")
        amount = data.get("amount", 0) / 100  # Convert from kobo to naira

        try:
            transaction = Transaction.objects.select_for_update().get(
                reference=reference, status="pending"
            )

            if transaction.transaction_type == "top_up":
                transaction.mark_as_completed()
                transaction.wallet.credit(amount, "Wallet top-up via Paystack")  # noqa

                # Send notification
                self._send_topup_notification(transaction)
        except Transaction.DoesNotExist:
            pass

    def _handle_order_payment(self, data):
        """Handle order payment webhook."""
        from products.models import Order

        reference = data.get("reference")

        try:
            order = Order.objects.select_for_update().get(payment_reference=reference)
            if order.payment_status != "paid":
                order.payment_status = "paid"
                order.status = "paid"
                order.paid_at = timezone.now()
                order.save()
        except Order.DoesNotExist:
            pass

    def _handle_repair_payment(self, data):
        """Handle repair request payment webhook."""
        from mechanics.models import RepairRequest
        from users.services import NotificationService, MechanicNotificationService
        from decimal import Decimal

        reference = data.get("reference")
        metadata = data.get("metadata", {})
        repair_id = metadata.get("repair_request_id")

        try:
            if repair_id:
                repair_request = RepairRequest.objects.select_for_update().get(id=repair_id)
            else:
                repair_request = RepairRequest.objects.select_for_update().get(payment_reference=reference)

            if repair_request.payment_status != "paid":
                amount_paid = Decimal(str(data.get("amount", 0))) / Decimal("100")
                expected_cost = Decimal(str(repair_request.actual_cost or 0))

                if amount_paid >= expected_cost:
                    repair_request.complete_payment('online', reference=reference)

                    if repair_request.mechanic:
                        NotificationService.create_notification(
                            user=repair_request.mechanic,
                            title="Repair Earnings Credited",
                            message=(
                                f"Payment received for Repair #{str(repair_request.id)[:8]}. "
                                f"Net earnings of {repair_request.net_earnings} NGN credited to your wallet "
                                f"(10% commission: {repair_request.platform_commission} NGN)."
                            ),
                            notification_type="success",
                            related_object=repair_request,
                            related_object_type="RepairRequest"
                        )

                    NotificationService.create_notification(
                        user=repair_request.customer,
                        title="Repair Payment Confirmed",
                        message=(
                            f"Payment of {repair_request.actual_cost} NGN for Repair #{str(repair_request.id)[:8]} completed successfully. "
                            f"Your order is verified and completed. Please rate your mechanic!"
                        ),
                        notification_type="success",
                        related_object=repair_request,
                        related_object_type="RepairRequest"
                    )

                    MechanicNotificationService.repair_status_updated(repair_request)
        except RepairRequest.DoesNotExist:
            pass
        except Exception as e:
            from django.utils.log import logger
            logger.error(f"Error processing repair payment webhook for {reference}: {e}")

    def _send_topup_notification(self, transaction):
        """Send top-up notification to user."""
        from users.services import NotificationService

        NotificationService.create_notification(
            user=transaction.wallet.user,
            title="Wallet Top-up Successful",
            message=f"Your wallet has been credited with {transaction.amount} NGN",  # noqa
            notification_type="success",
        )


class RoleManagementView(APIView):
    """
    View for managing user roles and active role switching.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [UserRateThrottle]

    @swagger_auto_schema(
        operation_description="Switch active role or manage user roles",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "active_role_id": openapi.Schema(
                    type=openapi.TYPE_INTEGER,
                    description="ID of the role to set as active",
                ),
                "add_roles": openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Schema(type=openapi.TYPE_INTEGER),
                    description="Role IDs to add to user",
                ),
                "remove_roles": openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Schema(type=openapi.TYPE_INTEGER),
                    description="Role IDs to remove from user",
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Role management successful", schema=UserSerializer()
            ),
            400: "Bad Request",
            401: "Unauthorized",
            429: "Too Many Requests",
        },
    )
    def put(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        active_role_id = data.get("active_role_id")
        add_roles = data.get("add_roles", [])
        remove_roles = data.get("remove_roles", [])

        # Validate active role
        if active_role_id:
            try:
                new_active_role = Role.objects.get(id=active_role_id)
                if new_active_role not in user.roles.all():
                    return Response(
                        api_response(
                            message=(
                                "You can only set a role as active if you have "  # noqa
                                "that role."
                            ),
                            status=False,
                        ),
                        status=http_status.HTTP_400_BAD_REQUEST,
                    )
                user.active_role = new_active_role
            except Role.DoesNotExist:
                return Response(
                    api_response(message="Invalid role ID.", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        # Handle role additions
        if add_roles:
            try:
                roles_to_add = Role.objects.filter(id__in=add_roles)
                user.roles.add(*roles_to_add)
            except Exception as e:
                return Response(
                    api_response(message=f"Error adding roles: {str(e)}", status=False),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        # Handle role removals
        if remove_roles:
            try:
                roles_to_remove = Role.objects.filter(id__in=remove_roles)
                # Check if trying to remove active role
                if user.active_role in roles_to_remove:
                    return Response(
                        api_response(
                            message=(
                                "You cannot remove your active role. "
                                "Please set a different active role first."
                            ),
                            status=False,
                        ),
                        status=http_status.HTTP_400_BAD_REQUEST,
                    )
                user.roles.remove(*roles_to_remove)
            except Exception as e:
                return Response(
                    api_response(
                        message=f"Error removing roles: {str(e)}", status=False
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        user.save()

        return Response(
            api_response(
                message="Role management successful",
                status=True,
                data=UserSerializer(user).data,
            )
        )

    @swagger_auto_schema(
        operation_description="Get user's current roles and active role",
        responses={
            200: openapi.Response(
                description="User roles retrieved successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "roles": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Schema(
                                type=openapi.TYPE_OBJECT,
                                properties={
                                    "id": openapi.Schema(
                                        type=openapi.TYPE_INTEGER
                                    ),  # noqa
                                    "name": openapi.Schema(
                                        type=openapi.TYPE_STRING
                                    ),  # noqa
                                    "description": openapi.Schema(
                                        type=openapi.TYPE_STRING
                                    ),  # noqa
                                },
                            ),
                        ),
                        "active_role": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "id": openapi.Schema(type=openapi.TYPE_INTEGER),  # noqa
                                "name": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                                "description": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),  # noqa
                            },
                        ),
                    },
                ),
            ),
            401: "Unauthorized",
        },
    )
    def get(self, request):
        user = request.user
        roles_data = RoleSerializer(user.roles.all(), many=True).data
        active_role_data = (
            RoleSerializer(user.active_role).data if user.active_role else None
        )  # noqa

        return Response(
            api_response(
                message="User roles retrieved successfully",
                status=True,
                data={"roles": roles_data, "active_role": active_role_data},
            )
        )


class RoleListView(APIView):
    """
    API to retrieve all available user roles for registration and display.

    This endpoint provides a list of all roles that users can select during
    the registration process. Essential for populating role selection dropdowns
    in the frontend.
    """

    permission_classes = [AllowAny]  # Allow public access for registration

    @swagger_auto_schema(
        operation_summary="Get Available User Roles",
        operation_description="""
        **Retrieve all available user roles for registration**
        
        **Purpose:**
        - Provides list of all user roles available in the system
        - Used by frontend for role selection dropdowns
        - Essential for step 1 of registration process
        
        **Available Roles:**
        - **primary_user**: Basic users who may have cars (formerly customer)
        - **driver**: Professional drivers providing ride services
        - **rider**: Users who need ride services (sub-role of driver)
        - **merchant**: Business users selling products/services
        - **mechanic**: Service providers offering mechanical services
        - **vehicle_rental**: Vehicle rental providers
        - **developer**: System administrators and developers
        
        **Usage in Registration:**
        1. Frontend calls this endpoint to get available roles
        2. User selects desired role from the list
        3. Role ID is used in step 1 of registration process
        4. Role determines subsequent registration steps and requirements
        
        **Response Format:**
        Returns an array of role objects, each containing:
        - **id**: Unique role identifier (use this in registration)
        - **name**: Role system name (e.g., 'primary_user', 'driver')
        - **description**: Human-readable role description
        
        **Frontend Implementation Notes:**
        - Cache this data as roles rarely change
        - Use role.id for API calls, role.description for UI display
        - Filter roles based on your app's requirements if needed
        - Consider role-specific UI flows based on selected role
        """,
        responses={
            200: openapi.Response(
                description="Roles retrieved successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN,
                            example=True,
                            description="Success status",
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Roles retrieved successfully",
                            description="Success message",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            description="Array of available roles",
                            items=openapi.Schema(
                                type=openapi.TYPE_OBJECT,
                                properties={
                                    "id": openapi.Schema(
                                        type=openapi.TYPE_INTEGER,
                                        example=1,
                                        description="Unique role identifier",
                                    ),
                                    "name": openapi.Schema(
                                        type=openapi.TYPE_STRING,
                                        example="primary_user",
                                        description="Role system name",
                                    ),
                                    "description": openapi.Schema(
                                        type=openapi.TYPE_STRING,
                                        example="Primary User",
                                        description="Human-readable role description",  # noqa
                                    ),
                                },
                                required=["id", "name", "description"],
                            ),
                        ),
                    },
                    required=["status", "message", "data"],
                ),
                examples={
                    "application/json": {
                        "status": True,
                        "message": "Roles retrieved successfully",
                        "data": [
                            {
                                "id": 1,
                                "name": "primary_user",
                                "description": "Primary User",
                            },  # noqa
                            {
                                "id": 2,
                                "name": "driver",
                                "description": "Driver",
                            },  # noqa
                            {"id": 3, "name": "rider", "description": "Rider"},  # noqa
                            {
                                "id": 4,
                                "name": "merchant",
                                "description": "Merchant",
                            },  # noqa
                            {
                                "id": 5,
                                "name": "mechanic",
                                "description": "Mechanic",
                            },  # noqa
                        ],
                    }
                },
            ),
            500: openapi.Response(
                description="Internal server error",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),  # noqa
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="An error occurred while retrieving roles",
                        ),
                    },
                ),
            ),
        },
    )
    def get(self, request):
        """Get all available roles."""
        try:
            roles = Role.objects.all().order_by("id")
            roles_data = RoleSerializer(roles, many=True).data

            return Response(
                api_response(
                    message="Roles retrieved successfully", status=True, data=roles_data
                )
            )
        except Exception as e:
            return Response(
                api_response(message=f"Error retrieving roles: {str(e)}", status=False),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# class StepByStepRegistrationView(APIView):
#     """
#     Comprehensive step-by-step user registration process.

#     This API handles user registration through 5 distinct steps:
#     1. Role selection (primary_user, driver, merchant, mechanic)
#     2. User information collection (role-specific)
#     3. Email verification with 6-digit code
#     4. Role-specific details collection
#     5. Password setup and account creation

#     The process uses Django sessions to maintain state between steps.
#     Each step validates previous steps and guides users to the next step.

#     **Image/File Upload Format:**
#     For any step that requires uploading images or files (such as license images, selfies, CAC documents, vehicle photos, etc.), # noqa
#     you MUST send the request as `multipart/form-data` (not JSON).
#     All image and file fields should be sent as file uploads in the form-data body,
#     while other fields (strings, numbers, etc.) can be sent as regular form fields.

#     - For steps that do NOT require file/image uploads, you may use JSON.
#     - For steps that require file/image uploads (e.g., step 4 for driver, merchant, mechanic), use `multipart/form-data` and include files in the request.
#     - In Swagger UI, use the "Try it out" button and select "multipart/form-data" for these steps.

#     Example for step 4 (driver):
#       - Content-Type: multipart/form-data
#       - Fields:
#         - full_name: John Driver
#         - license_front_image: (file upload)
#         - license_back_image: (file upload)
#         - vehicle_photo_front: (file upload)
#         - ... (other fields as text or file as appropriate)
#     """

#     permission_classes = [AllowAny]
#     throttle_classes = [AuthRateThrottle]
#     parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

#     @swagger_auto_schema(
#         operation_summary="Step-by-Step User Registration",
#         operation_description="""
#         Multi-step registration process for different user roles.

#         **Steps Overview**
#         1. Role selection (`primary_user`, `driver`, `merchant`, `mechanic`)
#         2. User information collection (role-specific)
#         3. Email verification with 6-digit code
#         4. Role-specific details (may include file uploads)
#         5. Password setup and account creation

#         **Important Notes**
#         - For steps **without files**: send `application/json`
#         - For steps **with files (e.g., selfies, license, CAC docs)**: send `multipart/form-data` # noqa
#         - Always include:  
#         - `requestType`: must be `"inbound"`  
#         - `data`: step-specific payload
#         """,
#         request_body=openapi.Schema(
#             type=openapi.TYPE_OBJECT,
#             properties={
#                 "requestType": openapi.Schema(
#                     type=openapi.TYPE_STRING,
#                     description="Request type identifier (must be 'inbound')",
#                     example="inbound",
#                 ),
#                 "data": openapi.Schema(
#                     type=openapi.TYPE_OBJECT,
#                     description="Step-specific data payload",
#                     example={
#                         "step_1": {"role_id": 1},
#                         "step_2_primary_user": {
#                             "first_name": "John",
#                             "last_name": "Doe",
#                             "email": "john@example.com",
#                             "phone_number": "08012345678",
#                         },
#                         "step_2_driver_sub_role": {"sub_role": "driver"},
#                         "step_2_driver_info": {
#                             "email": "driver@example.com",
#                             "phone_number": "08012345678",
#                             "city": "Lagos",
#                         },  # noqa
#                         "step_2_merchant_mechanic": {
#                             "first_name": "Jane",
#                             "last_name": "Smith",
#                             "email": "jane@example.com",
#                             "phone_number": "08087654321",
#                         },  # noqa
#                         "step_3": {
#                             "email": "john@example.com",
#                             "verification_code": "123456",
#                         },  # noqa
#                         "step_4_primary_user": {
#                             "has_car": True,
#                             "car_make": "Toyota",
#                             "car_model": "Corolla",
#                             "car_year": 2020,
#                             "license_plate": "ABC123",
#                         },
#                         # For step_4_driver, step_4_merchant, step_4_mechanic: # All image/file fields must be sent as file uploads in multipart/form-data # noqa
#                         "step_4_driver": {
#                             "full_name": "John Driver",
#                             "date_of_birth": "1990-01-01",
#                             "gender": "male",
#                             "address": "123 Street",
#                             "location": "Lagos",
#                             "license_number": "LIC123",
#                             "license_issue_date": "2015-01-01",
#                             "license_expiry_date": "2025-01-01",
#                             "license_front_image": "(file upload)",
#                             "license_back_image": "(file upload)",
#                             "vin": "VIN123",
#                             "vehicle_name": "Toyota",
#                             "plate_number": "ABC123",
#                             "vehicle_model": "Corolla",
#                             "vehicle_color": "Red",
#                             "vehicle_photo_front": "(file upload)",
#                             "vehicle_photo_back": "(file upload)",
#                             "vehicle_photo_right": "(file upload)",
#                             "vehicle_photo_left": "(file upload)",
#                             "bank_name": "GTBank",
#                             "account_number": "0123456789",
#                         },  # noqa
#                         "step_4_merchant": {
#                             "location": "Lagos",
#                             "lga": "Ikeja",
#                             "cac_number": "CAC123",
#                             "cac_document": "(file upload)",
#                             "selfie": "(file upload)",
#                         },
#                         "step_4_mechanic": {
#                             "location": "Lagos",
#                             "lga": "Ikeja",
#                             "cac_number": "CAC123",
#                             "cac_document": "(file upload)",
#                             "selfie": "(file upload)",
#                             "govt_id_type": "(choice)",
#                             "government_id_front": "(file upload)",
#                             "government_id_back": "(file upload)",
#                             # "vehicle_make_ids": [1, 2],
#                             "expertise_details": [
#                                 {
#                                     "vehicle_make_id": 1,
#                                     "years_of_experience": 5,
#                                     "certification_level": "advanced",
#                                 },
#                                 {
#                                     "vehicle_make_id": 2,
#                                     "years_of_experience": 2,
#                                     "certification_level": "basic",
#                                 },
#                             ],
#                         },  # noqa
#                         "step_5": {
#                             "password": "strongpassword",
#                             "confirm_password": "strongpassword",
#                         },  # noqa
#                     },
#                 ),
#             },
#             required=["requestType", "data"],
#         ),
#         responses={
#             200: openapi.Response(description="Step completed successfully"),
#             201: openapi.Response(
#                 description="Registration completed successfully (step 5)"
#             ),
#             400: openapi.Response(
#                 description="Invalid request data or step requirements not met"
#             ),
#             429: openapi.Response(
#                 description="Too many requests - rate limited"
#             ),  # noqa
#         },
#     )
#     def post(self, request, step):
#         """Handle different steps of registration"""

#         if step == 1:
#             return self.step_one_role_selection(request)
#         elif step == 2:
#             return self.step_two_user_info(request)
#         elif step == 3:
#             return self.step_three_email_verification(request)
#         elif step == 4:
#             return self.step_four_details(request)
#         elif step == 5:
#             return self.step_five_password_setup(request)
#         else:
#             logger.critical(f"Stepbystep registration post: {traceback.format_exc()}")

#             return Response(
#                 api_response(message="Invalid step number", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#     def step_one_role_selection(self, request):
#         """Step 1: Role selection"""
#         status_, data = incoming_request_checks(request)
#         if not status_:
#             return Response(
#                 api_response(message=data, status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         serializer = StepOneRoleSelectionSerializer(data=data)
#         if serializer.is_valid():
#             role = serializer.validated_data["role_id"]

#             # Store role selection in session
#             request.session["registration_role_id"] = role.id
#             request.session["registration_step"] = 1

#             return Response(
#                 api_response(
#                     message="Role selected successfully",
#                     status=True,
#                     data={"role_id": role.id, "role_name": role.name, "next_step": 2},
#                 )
#             )

#         return Response(
#             api_response(
#                 message="Invalid role selection", status=False, errors=serializer.errors
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def step_two_user_info(self, request):
#         """Step 2: User information based on role"""
#         role_id = request.session.get("registration_role_id")
#         if not role_id:
#             return Response(
#                 api_response(message="Please select a role first", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         try:
#             role = Role.objects.get(id=role_id)
#         except Role.DoesNotExist:
#             return Response(
#                 api_response(message="Invalid role", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         status_, data = incoming_request_checks(request)
#         if not status_:
#             return Response(
#                 api_response(message=data, status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         # Handle driver's special case - sub-role selection first
#         if role.name == "driver":
#             # Check if this is sub-role selection or driver info
#             if "sub_role" in data:
#                 return self.step_two_driver_sub_role(request, data)
#             elif "email" in data:
#                 return self.step_two_driver_info(request, data)
#             else:
#                 return Response(
#                     api_response(
#                         message="Please select driver or rider first", status=False
#                     ),
#                     status=http_status.HTTP_400_BAD_REQUEST,
#                 )

#         # Choose serializer based on role
#         if role.name == "primary_user":
#             serializer = StepTwoPrimaryUserInfoSerializer(data=data)
#         elif role.name == "mechanic":
#             serializer = StepTwoMechanicInfoSerializer(data=data)
#         elif role.name == "merchant":
#             serializer = StepTwoMerchantInfoSerializer(data=data)
#         else:
#             return Response(
#                 api_response(message="Invalid role for registration", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         if serializer.is_valid():
#             # Store user info in session
#             request.session["registration_user_info"] = (
#                 serializer.validated_data
#             )  # noqa
#             request.session["registration_step"] = 2

#             # Send verification email
#             email = serializer.validated_data["email"]
#             verification_code = self.generate_verification_code()
#             request.session["verification_code"] = verification_code
#             request.session["verification_email"] = email

#             # Send email
#             self.send_verification_email(email, verification_code)
#             print(f"{verification_code} for {email}")
#             logger.info(f"{verification_code} for {email}")

#             return Response(
#                 api_response(
#                     message="User info saved. Verification code sent to email.",  # noqa
#                     status=True,
#                     data={"next_step": 3},
#                 )
#             )

#         logger.critical(
#             f"step_two_user_info: {serializer.errors}\n {traceback.format_exc()}"
#         )  # noqa
#         return Response(
#             api_response(
#                 message="Invalid user information",
#                 status=False,
#                 errors=serializer.errors,
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def step_two_driver_sub_role(self, request, data):
#         """Step 2a: Driver sub-role selection"""
#         serializer = StepTwoDriverSubRoleSerializer(data=data)
#         if serializer.is_valid():
#             request.session["registration_driver_sub_role"] = serializer.validated_data[
#                 "sub_role"
#             ]
#             return Response(
#                 api_response(
#                     message="Sub-role selected. Please provide information.",
#                     status=True,
#                     data={"next_step": "2b"},
#                 )
#             )
#         return Response(
#             api_response(
#                 message="Invalid sub-role selection",
#                 status=False,
#                 errors=serializer.errors,
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def step_two_driver_info(self, request, data):
#         """Step 2b: Driver information"""
#         # Check if sub-role was selected
#         driver_sub_role = request.session.get("registration_driver_sub_role")
#         if not driver_sub_role:
#             return Response(
#                 api_response(
#                     message="Please select driver or rider sub-role first", status=False
#                 ),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         serializer = StepTwoDriverInfoSerializer(data=data)
#         if serializer.is_valid():
#             # Store driver info and sub-role
#             user_info = serializer.validated_data
#             user_info["driver_sub_role"] = driver_sub_role
#             request.session["registration_user_info"] = user_info
#             request.session["registration_step"] = 2

#             # Send verification email
#             email = serializer.validated_data["email"]
#             verification_code = self.generate_verification_code()
#             request.session["verification_code"] = verification_code
#             request.session["verification_email"] = email

#             # Send email
#             self.send_verification_email(email, verification_code)
#             print(f"{verification_code} for {email}")
#             logger.info(f"{verification_code} for {email}")

#             return Response(
#                 api_response(
#                     message="Driver info saved. Verification code sent.",
#                     status=True,
#                     data={"next_step": 3},
#                 )
#             )

#         return Response(
#             api_response(
#                 message="Invalid driver information",
#                 status=False,
#                 errors=serializer.errors,
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def step_three_email_verification(self, request):
#         """Step 3: Email verification"""
#         status_, data = incoming_request_checks(request)
#         if not status_:
#             return Response(
#                 api_response(message=data, status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         serializer = StepThreeEmailVerificationSerializer(data=data)
#         if serializer.is_valid():
#             email = serializer.validated_data["email"]
#             code = serializer.validated_data["verification_code"]

#             # Check if code matches
#             stored_code = request.session.get("verification_code")
#             stored_email = request.session.get("verification_email")

#             if not stored_code or not stored_email:
#                 return Response(
#                     api_response(
#                         message="Verification session expired. Please start over.",  # noqa
#                         status=False,
#                     ),
#                     status=http_status.HTTP_400_BAD_REQUEST,
#                 )

#             if email != stored_email:
#                 return Response(
#                     api_response(
#                         message="Email does not match verification session",
#                         status=False,
#                     ),
#                     status=http_status.HTTP_400_BAD_REQUEST,
#                 )

#             if code != stored_code:
#                 return Response(
#                     api_response(message="Invalid verification code", status=False),
#                     status=http_status.HTTP_400_BAD_REQUEST,
#                 )

#             # Mark email as verified
#             request.session["email_verified"] = True
#             request.session["registration_step"] = 3

#             # Determine next step based on role
#             role_id = request.session.get("registration_role_id")
#             role = Role.objects.get(id=role_id)

#             next_step = 4 if role.name == "primary_user" else 4

#             return Response(
#                 api_response(
#                     message="Email verified successfully",
#                     status=True,
#                     data={"next_step": next_step},
#                 )
#             )

#         return Response(
#             api_response(
#                 message="Invalid verification data",
#                 status=False,
#                 errors=serializer.errors,
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def step_four_details(self, request):
#         """Step 4: Role-specific details

#         **IMPORTANT:** If this step requires uploading images or files (e.g., license images, selfies, CAC documents, vehicle photos), # noqa
#         you MUST send the request as `multipart/form-data` and include the files as file uploads.
#         Do NOT send images/files as base64 or JSON fields.
#         """
#         role_id = request.session.get("registration_role_id")
#         if not role_id:
#             return Response(
#                 api_response(message="Please select a role first", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         try:
#             role = Role.objects.get(id=role_id)
#         except Role.DoesNotExist:
#             return Response(
#                 api_response(message="Invalid role", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         status_, data = incoming_request_checks(request)
#         if not status_:
#             return Response(
#                 api_response(message=data, status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         # Choose serializer and message based on role
#         if role.name == "primary_user":
#             serializer = StepFourPrimaryUserCarDetailsSerializer(data=data)
#             success_message = "Car details saved"
#             session_key = "registration_car_details"
#         elif role.name == "driver":
#             serializer = StepFourDriverDetailsSerializer(data=data)
#             success_message = "Driver details saved"
#             session_key = "registration_driver_details"
#         elif role.name == "merchant":
#             serializer = StepFourMerchantDetailsSerializer(data=data)
#             success_message = "Merchant details saved"
#             session_key = "registration_merchant_details"
#         elif role.name == "mechanic":
#             serializer = StepFourMechanicDetailsSerializer(data=data)
#             success_message = "Mechanic details saved"
#             session_key = "registration_mechanic_details"
#         else:
#             return Response(
#                 api_response(message="Invalid role for this step", status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         if serializer.is_valid():
#             # Store details in session
#             details = dict(serializer.validated_data)

#             # Persist uploaded files and store only file paths in session to avoid pickling errors # noqa
#             def save_file(value):
#                 try:
#                     if not value:
#                         return value
#                     # Save using original name; storage will handle collisions
#                     path = default_storage.save(getattr(value, "name", "upload"), value)
#                     return path
#                 except Exception:
#                     return value

#             if role.name == "driver":
#                 file_keys = [
#                     "license_front_image",
#                     "license_back_image",
#                     "vehicle_photo_front",
#                     "vehicle_photo_back",
#                     "vehicle_photo_right",
#                     "vehicle_photo_left",
#                 ]
#             elif role.name == "merchant":
#                 file_keys = ["cac_document", "selfie"]
#             elif role.name == "mechanic":
#                 file_keys = [
#                     "cac_document",
#                     "selfie",
#                     "govt_id_type",
#                     "government_id_front",
#                     "government_id_back",
#                 ]
#             else:
#                 file_keys = []

#             for k in file_keys:
#                 if k in details:
#                     details[k] = save_file(details.get(k))

#             request.session[session_key] = details
#             request.session["registration_step"] = 4

#             return Response(
#                 api_response(
#                     message=success_message, status=True, data={"next_step": 5}
#                 )
#             )
#         logger.critical(f"Step four: {serializer.errors}\n {traceback.format_exc()}")

#         return Response(
#             api_response(
#                 message="Invalid details", status=False, errors=serializer.errors
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def step_five_password_setup(self, request):
#         """Step 5: Password setup and account creation"""
#         # Check if all previous steps are complete
#         required_data = [
#             "registration_role_id",
#             "registration_user_info",
#             "email_verified",
#         ]

#         for key in required_data:
#             if not request.session.get(key):
#                 return Response(
#                     api_response(
#                         message="Previous steps not completed. Please start over.",  # noqa
#                         status=False,
#                     ),
#                     status=http_status.HTTP_400_BAD_REQUEST,
#                 )

#         status_, data = incoming_request_checks(request)
#         if not status_:
#             return Response(
#                 api_response(message=data, status=False),
#                 status=http_status.HTTP_400_BAD_REQUEST,
#             )

#         serializer = StepFivePasswordSerializer(data=data)
#         if serializer.is_valid():
#             # Store password in session for account creation
#             request.session["password"] = serializer.validated_data["password"]
#             request.session["registration_step"] = 5

#             try:
#                 # Create user account
#                 user = self.create_user_account(request.session)

#                 # Log the user in after registration
#                 # from django.contrib.auth import login
#                 # login(request, user)

#                 # Generate JWT tokens
#                 refresh = RefreshToken.for_user(user)
#                 access_token = str(refresh.access_token)
#                 refresh_token = str(refresh)

#                 # Clear session data
#                 self.clear_registration_session(request)

#                 return Response(
#                     api_response(
#                         message="Account created successfully! You are now logged in.",  # noqa
#                         status=True,
#                         data={
#                             "access": access_token,
#                             "refresh": refresh_token,
#                             "user_id": str(user.id),
#                             "email": user.email,
#                             "role": user.active_role.name,
#                         },
#                     ),
#                     status=http_status.HTTP_201_CREATED,
#                 )

#             except Exception as e:
#                 return Response(
#                     api_response(
#                         message=f"Error creating account: {str(e)}", status=False
#                     ),
#                     status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
#                 )

#         logger.critical(
#             f"step_five_password_setup: {serializer.errors}\n {traceback.format_exc()}"
#         )  # noqa
#         return Response(
#             api_response(
#                 message="Invalid password data", status=False, errors=serializer.errors
#             ),
#             status=http_status.HTTP_400_BAD_REQUEST,
#         )

#     def generate_verification_code(self):
#         """Generate a 6-digit verification code"""
#         import random

#         return str(random.randint(100000, 999999))

#     def send_verification_email(self, email, code):
#         """Send verification email with code using Celery background task"""
#         import logging

#         logger = logging.getLogger(__name__)
#         try:
#             from .tasks import send_step_by_step_verification_email

#             # Send verification email as background task
#             send_step_by_step_verification_email.delay(email, code)
#             logger.info(
#                 f"Step-by-step verification email task queued for {email}: {code}"
#             )  # noqa
#         except Exception as e:
#             logger.error(f"Failed to queue verification email task: {e}")
#             # Fallback to direct sending if Celery is not available
#             logger.error(f"Failed to queue verification email task: {e}")

#     def create_user_account(self, session_data):
#         """Create the user account with all collected data"""
#         role_id = session_data["registration_role_id"]
#         user_info = session_data["registration_user_info"]
#         password = session_data.get("password")

#         if not password:
#             raise ValueError("Password is required for account creation")

#         # Get role to determine account creation logic
#         role = Role.objects.get(id=role_id)

#         # Check if user with this email already exists
#         email = user_info["email"].lower().strip()
#         existing_user = User.objects.filter(email=email).first()

#         if existing_user:
#             # Check if user already has this role
#             if existing_user.roles.filter(id=role_id).exists():
#                 raise ValueError(
#                     f"User with email {email} already has the {role.name} role"
#                 )  # noqa

#             # User exists but doesn't have this role - add the role
#             user = existing_user
#             user.roles.add(role)

#             # Update user data if needed (merge information)
#             if role.name != "driver" and (
#                 user_info.get("first_name") or user_info.get("last_name")
#             ):  # noqa
#                 if user_info.get("first_name") and not user.first_name:
#                     user.first_name = user_info["first_name"]
#                 if user_info.get("last_name") and not user.last_name:
#                     user.last_name = user_info["last_name"]
#                 user.save()

#             # Set phone number if not already set and phone number provided
#             if user_info.get("phone_number") and not user.phone_number:
#                 try:
#                     from ogamechanic.modules.utils import format_phone_number

#                     formatted_phone = format_phone_number(user_info.get("phone_number"))
#                 except Exception as e:
#                     raise ValueError(
#                         {
#                             "phone_number": f"Invalid phone number format: {str(e)}"  # noqa
#                         }
#                     )
#                 user.phone_number = formatted_phone
#                 user.save()

#             # Add car details if primary user has a car and user doesn't have car details   # noqa
#             # if role.name == 'primary_user':
#             #     car_details = session_data.get('registration_car_details', {})
#             #     if car_details.get('has_car') and not user.car_make:
#             #         user.car_make = car_details.get('car_make', '')
#             #         user.car_model = car_details.get('car_model', '')
#             #         user.car_year = car_details.get('car_year')
#             #         user.license_plate = car_details.get('license_plate', '')
#             #         user.save()
#         else:
#             # Create new user
#             # Prepare basic user data
#             if role.name == "driver":
#                 # For drivers, we only have email, phone, city from step 2
#                 user_data = {
#                     "email": user_info["email"],
#                     "phone_number": user_info["phone_number"],
#                     "is_active": True,
#                     "is_verified": True,
#                 }
#             else:
#                 # For primary_user, merchant, mechanic - we have first_name, last_name  # noqa
#                 user_data = {
#                     "email": user_info["email"],
#                     "first_name": user_info.get("first_name", ""),
#                     "last_name": user_info.get("last_name", ""),
#                     "phone_number": user_info["phone_number"],
#                     "is_active": True,
#                     "is_verified": True,
#                 }

#             # Add car details if primary user has a car
#             # if role.name == 'primary_user':
#             #     car_details = session_data.get('registration_car_details', {})
#             #     if car_details.get('has_car'):
#             #         user_data.update({
#             #             'car_make': car_details.get('car_make', ''),
#             #             'car_model': car_details.get('car_model', ''),
#             #             'car_year': car_details.get('car_year'),
#             #             'license_plate': car_details.get('license_plate', '')
#             #         })

#             # Create user
#             user = User.objects.create_user(password=password, **user_data)

#         # Assign role (only for new users, existing users already had role added above)   # noqa
#         if not existing_user:
#             if role.name == "driver":
#                 # For drivers, determine actual role based on sub_role
#                 driver_sub_role = user_info.get("driver_sub_role", "driver")
#                 if driver_sub_role == "rider":
#                     rider_role, _ = Role.objects.get_or_create(
#                         name=Role.RIDER, defaults={"description": "Rider"}
#                     )
#                     user.roles.add(rider_role)
#                     user.active_role = rider_role
#                 else:
#                     user.roles.add(role)
#                     user.active_role = role
#             else:
#                 user.roles.add(role)
#                 user.active_role = role

#             user.save()
#         else:
#             # For existing users, set the new role as active role
#             user.active_role = role
#             user.save()

#         # Create profile based on role
#         self.create_user_profile(user, session_data, role)

#         return user

#     def create_user_profile(self, user, session_data, role):
#         """Create role-specific profile"""
#         if role.name == "driver" or (
#             role.name == "driver"
#             and session_data["registration_user_info"].get("driver_sub_role")
#             == "driver"
#         ):  # noqa
#             # Create driver profile
#             driver_details = session_data.get("registration_driver_details", {})  # noqa
#             user_info = session_data["registration_user_info"]

#             DriverProfile.objects.create(
#                 user=user,
#                 full_name=driver_details.get("full_name", ""),
#                 phone_number=user_info.get("phone_number", ""),
#                 city=user_info.get("city", ""),
#                 date_of_birth=driver_details.get("date_of_birth"),
#                 gender=driver_details.get("gender"),
#                 address=driver_details.get("address", ""),
#                 location=driver_details.get("location", ""),
#                 license_number=driver_details.get("license_number", ""),
#                 license_issue_date=driver_details.get("license_issue_date"),
#                 license_expiry_date=driver_details.get("license_expiry_date"),
#                 license_front_image=driver_details.get("license_front_image"),
#                 license_back_image=driver_details.get("license_back_image"),
#                 vin=driver_details.get("vin", ""),
#                 vehicle_name=driver_details.get("vehicle_name", ""),
#                 plate_number=driver_details.get("plate_number", ""),
#                 vehicle_model=driver_details.get("vehicle_model", ""),
#                 vehicle_color=driver_details.get("vehicle_color", ""),
#                 vehicle_photo_front=driver_details.get("vehicle_photo_front"),
#                 vehicle_photo_back=driver_details.get("vehicle_photo_back"),
#                 vehicle_photo_right=driver_details.get("vehicle_photo_right"),
#                 vehicle_photo_left=driver_details.get("vehicle_photo_left"),
#                 bank_name=driver_details.get("bank_name", ""),
#                 account_number=driver_details.get("account_number", ""),
#             )

#         elif role.name == "merchant":
#             # Create merchant profile
#             merchant_details = session_data.get(
#                 "registration_merchant_details", {}
#             )  # noqa

#             MerchantProfile.objects.create(
#                 user=user,
#                 location=merchant_details.get("location", ""),
#                 lga=merchant_details.get("lga", ""),
#                 cac_number=merchant_details.get("cac_number", ""),
#                 cac_document=merchant_details.get("cac_document"),
#                 selfie=merchant_details.get("selfie"),
#                 business_address=merchant_details.get("location", ""),
#             )

#         elif role.name == "mechanic":
#             # Create mechanic profile
#             mechanic_details = session_data.get(
#                 "registration_mechanic_details", {}
#             )  # noqa

#             mechanic_profile = MechanicProfile.objects.create(
#                 user=user,
#                 location=mechanic_details.get("location", ""),
#                 lga=mechanic_details.get("lga", ""),
#                 cac_number=mechanic_details.get("cac_number", ""),
#                 cac_document=mechanic_details.get("cac_document"),
#                 selfie=mechanic_details.get("selfie"),
#                 government_id_front=mechanic_details.get("government_id_front"),
#                 government_id_back=mechanic_details.get("government_id_back"),
#                 govt_id_type=mechanic_details.get("govt_id_type"),
#             )

#             # Create vehicle expertise records
#             self.create_mechanic_vehicle_expertise(mechanic_profile, mechanic_details)

#     def create_mechanic_vehicle_expertise(
#         self, mechanic_profile, mechanic_details
#     ):  # noqa
#         """Create vehicle expertise records for mechanic.
#         No longer uses vehicle_make_ids; only expertise_details.
#         """
#         from mechanics.models import VehicleMake, MechanicVehicleExpertise
#         import logging
#         from rest_framework.exceptions import ValidationError

#         expertise_details = mechanic_details.get("expertise_details", [])
#         logger = logging.getLogger(__name__)

#         for detail in expertise_details:
#             vehicle_make_id = detail.get("vehicle_make_id")
#             if not vehicle_make_id:
#                 raise ValidationError(
#                     {
#                         "vehicle_make_id": "Each expertise detail must contain a vehicle_make_id."
#                     }
#                 )
#             try:
#                 vehicle_make = VehicleMake.objects.get(id=vehicle_make_id)
#                 MechanicVehicleExpertise.objects.create(
#                     mechanic=mechanic_profile,
#                     vehicle_make=vehicle_make,
#                     years_of_experience=detail.get("years_of_experience", 0),
#                     certification_level=detail.get("certification_level", "basic"),
#                 )
#             except VehicleMake.DoesNotExist as e:
#                 logger.error(
#                     f"VehicleMake with id {vehicle_make_id} does not exist: {e}"
#                 )
#                 raise ValidationError(
#                     {
#                         "vehicle_make_id": f"Vehicle make with id {vehicle_make_id} does not exist."
#                     }
#                 )

#     def clear_registration_session(self, request):
#         """Clear all registration session data"""
#         keys_to_clear = [
#             "registration_role_id",
#             "registration_user_info",
#             "registration_car_details",
#             "registration_driver_details",
#             "registration_merchant_details",
#             "registration_mechanic_details",
#             "registration_driver_sub_role",
#             "verification_code",
#             "verification_email",
#             "email_verified",
#             "registration_step",
#             "password",
#         ]

#         for key in keys_to_clear:
#             if key in request.session:
#                 del request.session[key]


class PrimaryUserProfileView(APIView):
    """
    API view for managing user profile details.

    This view handles:
    - GET: Retrieve user profile details
    - PUT: Update user profile details
    - PATCH: Partial update of user profile details

    Updatable fields:
    - first_name, last_name
    - phone_number
    - date_of_birth (YYYY-MM-DD)
    - gender (male, female, other)
    - profile_picture (image file)
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [UserRateThrottle]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]

    @swagger_auto_schema(
        operation_summary="Get User Profile",
        operation_description="Retrieve the current user's profile details",
        responses={
            200: openapi.Response(
                description="Profile details retrieved successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "user_id": openapi.Schema(type=openapi.TYPE_STRING),
                                "first_name": openapi.Schema(type=openapi.TYPE_STRING),
                                "last_name": openapi.Schema(type=openapi.TYPE_STRING),
                                "email": openapi.Schema(type=openapi.TYPE_STRING),
                                "phone_number": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),
                                "date_of_birth": openapi.Schema(
                                    type=openapi.TYPE_STRING, format="date"
                                ),
                                "gender": openapi.Schema(type=openapi.TYPE_STRING),
                                "profile_picture": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),
                                "date_joined": openapi.Schema(type=openapi.TYPE_STRING),
                                "is_verified": openapi.Schema(
                                    type=openapi.TYPE_BOOLEAN
                                ),
                                "current_role": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),
                                "all_roles": openapi.Schema(
                                    type=openapi.TYPE_ARRAY,
                                    items=openapi.Schema(type=openapi.TYPE_STRING),
                                ),
                            },
                        ),
                    },
                ),
            ),
            401: "Unauthorized",
        },
    )
    def get(self, request):
        """Get user profile details"""
        try:
            user = request.user

            # Get all user roles
            all_roles = [r.name for r in user.roles.all()]

            # Prepare profile data
            profile_data = {
                "user_id": str(user.id),
                "first_name": user.first_name or "",
                "last_name": user.last_name or "",
                "email": user.email,
                "phone_number": user.phone_number or "",
                "date_of_birth": (
                    user.date_of_birth.isoformat() if user.date_of_birth else None
                ),
                "gender": user.gender or "",
                "profile_picture": (
                    request.build_absolute_uri(user.profile_picture.url)
                    if user.profile_picture
                    else None
                ),
                "date_joined": (
                    user.date_joined.isoformat() if user.date_joined else None
                ),
                "is_verified": user.is_verified,
                "current_role": user.active_role.name if user.active_role else None,
                "all_roles": all_roles,
            }

            return Response(
                api_response(
                    message="Profile retrieved successfully",
                    status=True,
                    data=profile_data,
                ),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(f"Get profile error: {str(e)}\n{traceback.format_exc()}")
            return Response(
                api_response(
                    message=f"Error retrieving profile: {str(e)}", status=False
                ),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @swagger_auto_schema(
        operation_summary="Update User Profile",
        operation_description="""Update the current user's profile details.
        
        All fields are optional - only send fields you want to update.
        
        **Fields:**
        - first_name, last_name
        - phone_number (Nigerian format)
        - date_of_birth (YYYY-MM-DD)
        - gender (male, female, other)
        - profile_picture (image file)
        """,
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "first_name": openapi.Schema(
                    type=openapi.TYPE_STRING, description="First name"
                ),
                "last_name": openapi.Schema(
                    type=openapi.TYPE_STRING, description="Last name"
                ),
                "phone_number": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Phone number (Nigerian format)",
                    example="08012345678",
                ),
                "date_of_birth": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    format="date",
                    description="Date of birth (YYYY-MM-DD)",
                    example="1990-01-15",
                ),
                "gender": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Gender",
                    enum=["male", "female", "other"],
                ),
                "profile_picture": openapi.Schema(
                    type=openapi.TYPE_FILE, description="Profile picture (image file)"
                ),
                "car_make": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Car make (optional)",
                    example="Toyota",
                ),
                "car_model": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Car model (optional)",
                    example="Corolla",
                ),
                "car_year": openapi.Schema(
                    type=openapi.TYPE_INTEGER,
                    description="Car year (optional)",
                    example=2020,
                ),
                "license_plate": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="License plate (optional)",
                    example="ABC123",
                ),
            },
        ),
        responses={
            200: openapi.Response(
                description="Profile updated successfully",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(type=openapi.TYPE_BOOLEAN),
                        "message": openapi.Schema(type=openapi.TYPE_STRING),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "user_id": openapi.Schema(type=openapi.TYPE_STRING),
                                "first_name": openapi.Schema(type=openapi.TYPE_STRING),
                                "last_name": openapi.Schema(type=openapi.TYPE_STRING),
                                "phone_number": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),
                                "date_of_birth": openapi.Schema(
                                    type=openapi.TYPE_STRING
                                ),
                                "gender": openapi.Schema(type=openapi.TYPE_STRING),
                            },
                        ),
                    },
                ),
            ),
            400: "Bad Request - Validation Error",
            401: "Unauthorized",
        },
    )
    def put(self, request):
        """Update user profile details"""
        try:
            user = request.user
            data = request.data

            # Track what was updated
            updated_fields = []

            # Update first_name
            if "first_name" in data:
                first_name = data.get("first_name", "").strip()
                if first_name:
                    user.first_name = first_name
                    updated_fields.append("first_name")

            # Update last_name
            if "last_name" in data:
                last_name = data.get("last_name", "").strip()
                if last_name:
                    user.last_name = last_name
                    updated_fields.append("last_name")

            # Update phone_number with validation
            if "phone_number" in data:
                phone_number = data.get("phone_number", "").strip()
                if phone_number:
                    try:
                        from ogamechanic.modules.utils import format_phone_number

                        formatted_phone = format_phone_number(phone_number)
                        user.phone_number = formatted_phone
                        updated_fields.append("phone_number")
                    except Exception as e:
                        return Response(
                            api_response(
                                message="Invalid phone number format",
                                status=False,
                                errors={"phone_number": [str(e)]},
                            ),
                            status=http_status.HTTP_400_BAD_REQUEST,
                        )

            # Update date_of_birth
            if "date_of_birth" in data:
                dob = data.get("date_of_birth")
                if dob:
                    try:
                        from datetime import datetime

                        if isinstance(dob, str):
                            parsed_date = datetime.strptime(dob, "%Y-%m-%d").date()
                            user.date_of_birth = parsed_date
                            updated_fields.append("date_of_birth")
                    except ValueError:
                        return Response(
                            api_response(
                                message="Invalid date format. Use YYYY-MM-DD",
                                status=False,
                                errors={"date_of_birth": ["Format must be YYYY-MM-DD"]},
                            ),
                            status=http_status.HTTP_400_BAD_REQUEST,
                        )

            # Update gender
            if "gender" in data:
                gender = data.get("gender", "").lower().strip()
                if gender:
                    valid_genders = ["male", "female", "other"]
                    if gender not in valid_genders:
                        return Response(
                            api_response(
                                message="Invalid gender value",
                                status=False,
                                errors={
                                    "gender": [
                                        f"Must be one of: {', '.join(valid_genders)}"
                                    ]
                                },
                            ),
                            status=http_status.HTTP_400_BAD_REQUEST,
                        )
                    user.gender = gender
                    updated_fields.append("gender")

            # Update profile_picture
            if "profile_picture" in request.FILES:
                profile_picture = request.FILES["profile_picture"]
                allowed_extensions = ["jpg", "jpeg", "png"]
                file_ext = profile_picture.name.split(".")[-1].lower()
                if file_ext not in allowed_extensions:
                    return Response(
                        api_response(
                            message="Invalid file type",
                            status=False,
                            errors={
                                "profile_picture": [
                                    f"Only {', '.join(allowed_extensions)} files allowed"
                                ]
                            },
                        ),
                        status=http_status.HTTP_400_BAD_REQUEST,
                    )
                user.profile_picture = profile_picture
                updated_fields.append("profile_picture")

            # Save user
            user.save()

            # Log activity
            try:
                UserActivityLog.objects.create(
                    user=user,
                    action="profile_updated",
                    description=f"Updated fields: {', '.join(updated_fields)}",
                )
            except Exception as e:
                logger.error(f"Failed to log profile update: {e}")

            # Prepare updated profile data
            profile_data = {
                "user_id": str(user.id),
                "first_name": user.first_name or "",
                "last_name": user.last_name or "",
                "phone_number": user.phone_number or "",
                "date_of_birth": user.date_of_birth,
                "gender": user.gender,
            }

            return Response(
                api_response(
                    message=f"Profile updated successfully. Updated: {', '.join(updated_fields)}",
                    status=True,
                    data=profile_data,
                ),
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error(f"Profile update error: {str(e)}\n{traceback.format_exc()}")
            return Response(
                api_response(message=f"Error updating profile: {str(e)}", status=False),
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @swagger_auto_schema(
        operation_summary="Partial Update User Profile",
        operation_description="Partially update the current user's profile details (same as PUT)",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "first_name": openapi.Schema(type=openapi.TYPE_STRING),
                "last_name": openapi.Schema(type=openapi.TYPE_STRING),
                "phone_number": openapi.Schema(type=openapi.TYPE_STRING),
                "date_of_birth": openapi.Schema(
                    type=openapi.TYPE_STRING, format="date"
                ),
                "gender": openapi.Schema(
                    type=openapi.TYPE_STRING, enum=["male", "female", "other"]
                ),
                "profile_picture": openapi.Schema(type=openapi.TYPE_FILE),
            },
        ),
        responses={
            200: "Profile updated successfully",
            400: "Bad Request - Validation Error",
            401: "Unauthorized",
        },
    )
    def patch(self, request):
        """Partial update of user profile details"""
        return self.put(request)


class ContactUsView(APIView):
    """
    API endpoint for users to submit contact messages
    """
    permission_classes = [AllowAny]  # Allow anyone to contact us

    @swagger_auto_schema(
        operation_summary="Submit Contact Message",
        operation_description="""
        **Submit a contact message**

        This endpoint allows users (authenticated or anonymous) to submit contact messages.
        All fields except company_name are required.
        """,
        request_body=ContactMessageCreateSerializer,
        responses={
            201: openapi.Response("Contact message submitted successfully", ContactMessageSerializer),
            400: "Bad Request - Validation Error",
        },
    )
    def post(self, request):
        """
        Create a new contact message
        """
        serializer = ContactMessageCreateSerializer(
            data=request.data,
            context={'request': request}
        )

        if serializer.is_valid():
            contact_message = serializer.save()

            # Log the contact message submission
            logger.info(f"Contact message submitted by {contact_message.email}")

            return Response(
                api_response(
                    message="Thank you for contacting us! We will get back to you soon.",
                    status=True,
                    data=ContactMessageSerializer(contact_message).data
                ),
                status=http_status.HTTP_201_CREATED
            )

        return Response(
            api_response(
                message="Please correct the errors below.",
                status=False,
                errors=serializer.errors
            ),
            status=http_status.HTTP_400_BAD_REQUEST
        )


class SubscribeView(APIView):
    """
    API endpoint for email subscription
    """
    permission_classes = [AllowAny]  # Allow anyone to subscribe

    @swagger_auto_schema(
        operation_summary="Subscribe to Newsletter",
        operation_description="""
        **Subscribe to email newsletter**

        This endpoint allows users to subscribe to the email newsletter.
        Email is required, names are optional.
        """,
        request_body=EmailSubscriptionCreateSerializer,
        responses={
            201: openapi.Response("Successfully subscribed to newsletter", EmailSubscriptionSerializer),
            400: "Bad Request - Validation Error",
        },
    )
    def post(self, request):
        """
        Create a new email subscription
        """
        serializer = EmailSubscriptionCreateSerializer(
            data=request.data,
            context={'request': request}
        )

        if serializer.is_valid():
            subscription = serializer.save()

            # Log the subscription
            logger.info(f"Email subscription created for {subscription.email}")

            return Response(
                api_response(
                    message="Successfully subscribed to our newsletter!",
                    status=True,
                    data=EmailSubscriptionSerializer(subscription).data
                ),
                status=http_status.HTTP_201_CREATED
            )

        return Response(
            api_response(
                message="Please correct the errors below.",
                status=False,
                errors=serializer.errors
            ),
            status=http_status.HTTP_400_BAD_REQUEST
        )

class UserVehicleViewSet(viewsets.ModelViewSet):
    """
    ViewSet for users to manage their vehicles.
    """
    serializer_class = UserVehicleSwaggerSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = (parsers.MultiPartParser, parsers.FormParser)

    def get_queryset(self):
        return UserVehicle.objects.filter(user=self.request.user).prefetch_related('images')

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @swagger_auto_schema(
        operation_description="List all vehicles of the logged-in user",
        responses={200: UserVehicleSerializer(many=True)}
    )
    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response(
            api_response(
                message="Vehicles retrieved successfully.",
                status=True,
                data=serializer.data
            )
        )

    @swagger_auto_schema(
        operation_description="Create a new vehicle for the logged-in user",
        request_body=UserVehicleSwaggerSerializer,
        manual_parameters=[
            openapi.Parameter(
                'uploaded_images',
                openapi.IN_FORM,
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_FILE),
                description="List of vehicle images (multipart/form-data)"
            )
        ],
        responses={201: UserVehicleSwaggerSerializer()},
        consumes=['multipart/form-data']
    )
    def create(self, request, *args, **kwargs):
        serializer = UserVehicleSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            self.perform_create(serializer)
            return Response(
                api_response(
                    message="Vehicle added successfully.",
                    status=True,
                    data=serializer.data
                ),
                status=http_status.HTTP_201_CREATED
            )
        return Response(
            api_response(
                message="Failed to add vehicle.",
                status=False,
                data=serializer.errors
            ),
            status=http_status.HTTP_400_BAD_REQUEST
        )

    @swagger_auto_schema(
        operation_description="Retrieve details of a specific vehicle",
        responses={200: UserVehicleSerializer()}
    )
    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return Response(
            api_response(
                message="Vehicle details retrieved successfully.",
                status=True,
                data=serializer.data
            )
        )

    @swagger_auto_schema(
        operation_description="Update details of a specific vehicle",
        request_body=UserVehicleSwaggerSerializer,
        manual_parameters=[
            openapi.Parameter(
                'uploaded_images',
                openapi.IN_FORM,
                type=openapi.TYPE_ARRAY,
                items=openapi.Items(type=openapi.TYPE_FILE),
                description="List of new vehicle images to append (multipart/form-data)"
            )
        ],
        responses={200: UserVehicleSwaggerSerializer()},
        consumes=['multipart/form-data']
    )
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = UserVehicleSerializer(
            instance, data=request.data, partial=partial, context={'request': request}
        )
        if serializer.is_valid():
            self.perform_update(serializer)
            return Response(
                api_response(
                    message="Vehicle updated successfully.",
                    status=True,
                    data=serializer.data
                )
            )
        return Response(
            api_response(
                message="Failed to update vehicle.",
                status=False,
                data=serializer.errors
            ),
            status=http_status.HTTP_400_BAD_REQUEST
        )

    @swagger_auto_schema(
        operation_description="Delete a specific vehicle",
        responses={200: openapi.Response("Vehicle deleted successfully")}
    )
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self.perform_destroy(instance)
        return Response(
            api_response(
                message="Vehicle deleted successfully.",
                status=True
            ),
            status=http_status.HTTP_200_OK
        )


class UserAccountDeleteView(APIView):
    """
    DELETE /api/v1/users/account/
    Self-service account deletion & PII anonymization for App Store / Play Store compliance.
    """

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Delete Current User Account",
        operation_description=(
            "Permanently deletes and anonymizes the authenticated user's account, "
            "clears personal records, deactivates active listings, and revokes tokens."
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "password": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Current password (optional for Google OAuth users without a password)",
                ),
                "reason": openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Optional reason for account deletion",
                ),
            },
        ),
        responses={
            200: openapi.Response("Account permanently deleted"),
            400: "Validation failed or open obligations exist",
            401: "Unauthorized",
        },
    )
    def delete(self, request):
        from .account_deletion import (
            AccountDeletionBlockedError,
            anonymize_and_delete_user_account,
        )

        raw_data = request.data if isinstance(request.data, dict) else {}
        if (
            "requestType" in raw_data
            and isinstance(raw_data.get("data"), dict)
        ):
            payload = raw_data["data"]
        else:
            payload = raw_data

        password = payload.get("password")
        reason = (payload.get("reason") or "").strip()

        if password and request.user.has_usable_password():
            if not request.user.check_password(password):
                return Response(
                    api_response(
                        message="Incorrect password. Please verify your password and try again.",
                        status=False,
                    ),
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        try:
            anonymize_and_delete_user_account(
                request.user,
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
                message="Your account has been permanently deleted.",
                status=True,
            ),
            status=http_status.HTTP_200_OK,
        )
