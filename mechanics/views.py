from rest_framework import status, permissions, viewsets
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.shortcuts import get_object_or_404
from django.utils import timezone

from ogamechanic.modules.utils import (
    get_incoming_request_checks,
    incoming_request_checks,
    api_response,
)
from ogamechanic.modules.paginations import CustomLimitOffsetPagination
from users.models import (
    MechanicProfile, Device, Notification, AreaOfSpecialization
)
from users.services import (
    NotificationService, MechanicNotificationService
)
from .models import (
    RepairRequest, TrainingSession, TrainingSessionParticipant,
    VehicleMake, MechanicVehicleExpertise,
    RepairProblemResolve
)
from .serializers import (
    RepairRequestSerializer,
    RepairRequestListSerializer,
    # RepairRequestStatusUpdateSerializer,
    TrainingSessionSerializer,
    VehicleMakeSerializer,
    TrainingSessionListSerializer,
    TrainingSessionParticipantSerializer,
    TrainingSessionParticipantListSerializer,
    MechanicVehicleExpertiseSerializer,
    RepairProblemResolveSerializer,
    ServiceTypeSerializer, SettlementSerializer
)
from .tasks import find_and_notify_mechanics_task
from users.serializers import MechanicProfileSerializer, AreaOfSpecializationSerializer
from .serializers import (
    MechanicVehicleExpertiseSerializer,
    MechanicVehicleExpertiseCreateSerializer
)
from users.models import User
from users.services import NotificationService
from django.db import models
import logging

logger = logging.getLogger(__name__)


class RepairRequestListView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = CustomLimitOffsetPagination

    @swagger_auto_schema(
        operation_description="List repair requests for the authenticated user",  # noqa
        manual_parameters=[
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by status",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "priority",
                openapi.IN_QUERY,
                description="Filter by priority",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "service_category",
                openapi.IN_QUERY,
                description="Filter by service category IDs (comma-separated)",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={200: RepairRequestListSerializer(many=True)},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Filter based on user's active role
        active_role = getattr(request.user, 'active_role', None)
        active_role_name = active_role.name if active_role else None
        logger.info(f"Active role: {active_role_name} for user {request.user}")

        if active_role_name == "primary_user":
            # Customers see only their own requests
            repair_requests = RepairRequest.objects.filter(
                customer=request.user)
        elif active_role_name == "mechanic":
            # Mechanics can see:
            # 1. Requests assigned to them
            # 2. Requests they were notified about (pending, no mechanic)
            repair_requests = RepairRequest.objects.filter(
                models.Q(mechanic=request.user) |
                models.Q(
                    notified_mechanics=request.user,
                    status="pending",
                    mechanic__isnull=True
                )
            ).distinct()
        else:
            # No active role or unsupported role
            repair_requests = RepairRequest.objects.none()

        # Optimize for Many-to-Many
        repair_requests = repair_requests.prefetch_related('service_categories')

        logger.info(f"Repair requests: {repair_requests}")

        # Apply filters
        status_filter = request.query_params.get("status")
        if status_filter:
            repair_requests = repair_requests.filter(status=status_filter)

        priority_filter = request.query_params.get("priority")
        if priority_filter:
            repair_requests = repair_requests.filter(priority=priority_filter)

        service_category_filter = request.query_params.get("service_category")
        if service_category_filter:
            # Support comma-separated IDs and apply OR logic
            category_ids = [cid.strip() for cid in service_category_filter.split(",") if cid.strip()]
            if category_ids:
                repair_requests = repair_requests.filter(service_categories__id__in=category_ids).distinct()

        # Paginate
        paginator = self.pagination_class()
        paginated_requests = paginator.paginate_queryset(
            repair_requests, request)
        serializer = RepairRequestListSerializer(paginated_requests, many=True, context={'request': self.request})# noqa

        return Response(
            api_response(
                message="Repair requests retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description="Create a new repair request. You can use `/api/v1/mechanics/vehicle-makes/` to get the vehicle makes.", # noqa
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['requestType', 'data'],
            properties={
                'requestType': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Type of request (e.g., 'inbound', 'outbound')"
                ),
                'data': openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    required=[
                        'service_type',
                        'vehicle_make',
                        'vehicle_model',
                        'vehicle_year',
                        'problem_description',
                        'service_address',
                        'service_latitude',
                        'service_longitude',
                    ],
                    properties={
                        'mechanic_id': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            format='uuid',
                            description="UUID of the mechanic (optional)",
                        ),
                        'service_categories': openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Schema(type=openapi.TYPE_STRING, format='uuid'),
                            description="List of service category UUIDs"
                        ),
                        'service_type': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Type of service requested",
                        ),
                        'vehicle_make': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Vehicle make"
                        ),
                        'vehicle_model': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Vehicle model"
                        ),
                        'vehicle_year': openapi.Schema(
                            type=openapi.TYPE_INTEGER,
                            description="Vehicle year"
                        ),
                        'vehicle_registration': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Vehicle registration (optional)"
                        ),
                        'problem_description': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Description of the problem"
                        ),
                        'estimated_cost': openapi.Schema(
                            type=openapi.TYPE_NUMBER,
                            format='decimal',
                            description="Estimated cost (optional). If not provided, it will be calculated from selected services."
                        ),
                        'service_address': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Service address"
                        ),
                        'service_latitude': openapi.Schema(
                            type=openapi.TYPE_NUMBER,
                            format='decimal',
                            description="Latitude"
                        ),
                        'service_longitude': openapi.Schema(
                            type=openapi.TYPE_NUMBER,
                            format='decimal',
                            description="Longitude"
                        ),
                        'schedule': openapi.Schema(
                            type=openapi.TYPE_BOOLEAN,
                            description="Whether customer wants to schedule the service"
                        ),
                        'preferred_date': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            format='date',
                            description="Preferred date"
                        ),
                        'preferred_time_slot': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Preferred time slot",
                            enum=["morning", "afternoon", "evening"]
                        ),
                        'priority': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Priority (optional)"
                        ),
                        'notes': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Additional notes (optional)"
                        ),
                        'cancellation_reason': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            description="Cancellation reason (optional)"
                        ),
                        'actual_cost': openapi.Schema(
                            type=openapi.TYPE_NUMBER,
                            format='decimal',
                            description="Actual cost (optional)"
                        ),
                    }
                )
            },
        ),
        responses={201: RepairRequestSerializer()},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # If mechanic_id was provided, validate it early (fail fast)
        mechanic_id = data.get('mechanic_id')
        mechanic = None
        if mechanic_id:
            try:
                mechanic = User.objects.get(id=mechanic_id)
            except User.DoesNotExist:
                return Response(
                    api_response(
                        message="Provided mechanic_id does not exist.",
                        status=False,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Check if user is trying to assign themselves
            if mechanic == request.user:
                return Response(
                    api_response(
                        message="You cannot assign yourself as the mechanic for your own repair request.",
                        status=False,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Optional: ensure the selected user is actually a mechanic and approved
            if not mechanic.roles.filter(name="mechanic").exists():
                return Response(
                    api_response(
                        message="Provided user is not a mechanic.",
                        status=False,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # If using MechanicProfile/approval, ensure we fetch the correct profile
            from users.models import MechanicProfile

            mechanic_profile = None
            try:
                mechanic_profile = MechanicProfile.objects.get(user=mechanic)
            except MechanicProfile.DoesNotExist:
                return Response(
                    api_response(
                        message="Mechanic profile not found for the given user.",
                        status=False,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if mechanic_profile is None or mechanic_profile.is_approved is not True:
                return Response(
                    api_response(
                        message="Selected mechanic is not approved to receive requests.",
                        status=False,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )

        from django.db import transaction

        serializer = RepairRequestSerializer(
            data=data, context={'request': request}
        )
        if serializer.is_valid():
            with transaction.atomic():
                repair_request = serializer.save()

            # If mechanic was provided and validated above, assign and return
            if mechanic:
                assigned = False
                try:
                    assigned = repair_request.assign_mechanic(mechanic)
                except Exception as e:
                    # Log error if assign_mechanic raises
                    logger.exception(f"Error assigning mechanic {mechanic.id}: {e}")
                    return Response(
                        api_response(
                            message="Failed to assign selected mechanic.",
                            status=False,
                        ),
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )

                if assigned:
                    # Ensure no other mechanics will see this request via notified_mechanics
                    # (this clears any accidental pre-populated entries)
                    repair_request.notified_mechanics.clear()

                    # Notify the assigned mechanic
                    MechanicNotificationService.repair_requested(repair_request)

                    # If you keep track of notification jobs, cancel them here (if possible)
                    # e.g. revoke celery tasks if you stored task IDs on the model

                    return Response(
                        api_response(
                            message=(
                                f"Repair request created and mechanic assigned successfully. "
                                f"Your verification OTP is {repair_request.otp_code}."
                            ),
                            status=True,
                            data=RepairRequestSerializer(
                                repair_request,
                                context={'request': self.request}
                            ).data,
                        ),
                        status=status.HTTP_201_CREATED,
                    )
                else:
                    # assign_mechanic returned False (business rule prevented assignment)
                    return Response(
                        api_response(
                            message="Could not assign the selected mechanic.",
                            status=False,
                        ),
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            # New flow: no mechanic was manually assigned -> notify local mechanics
            if not repair_request.mechanic:
                find_and_notify_mechanics_task.delay(
                    str(repair_request.id),
                    radius_km=20.0
                )

                message = (
                    f"Repair request created successfully. Your verification OTP is {repair_request.otp_code}. "
                    "Searching for mechanics within 10km radius. "
                    "You will be notified when mechanics respond."
                )
            else:
                message = (
                    f"Repair request created and mechanic assigned successfully. "
                    f"Your verification OTP is {repair_request.otp_code}."
                )

            return Response(
                api_response(
                    message=message,
                    status=True,
                    data=RepairRequestSerializer(
                        repair_request,
                        context={'request': self.request}
                    ).data,
                ),
                status=status.HTTP_201_CREATED,
            )

        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )


class RepairRequestDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get details of a repair request",
        responses={200: RepairRequestSerializer()},
    )
    def get(self, request, repair_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )
        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Get user's active role
        active_role = getattr(request.user, 'active_role', None)
        active_role_name = active_role.name if active_role else None

        # Check permissions based on active role
        is_customer = (
            active_role_name == "primary_user" and
            repair_request.customer == request.user
        )
        is_assigned_mechanic = (
            active_role_name == "mechanic" and
            repair_request.mechanic == request.user
        )
        is_notified_mechanic = (
            active_role_name == "mechanic" and
            repair_request.notified_mechanics.filter(
                id=request.user.id
            ).exists() and
            repair_request.status == "pending" and
            repair_request.mechanic is None
        )

        if not (is_customer or is_assigned_mechanic or is_notified_mechanic):
            return Response(
                api_response(message="Access denied.", status=False),
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = RepairRequestSerializer(
            repair_request, context={'request': request}
        )
        return Response(
            api_response(
                message="Repair request details retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description="Update repair request status",
        request_body=RepairRequestSerializer,
        responses={200: RepairRequestSerializer()},
    )
    def put(self, request, repair_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            repair_request = RepairRequest.objects.get(pk=repair_id)
        except RepairRequest.DoesNotExist:
            return Response(
                api_response(
                    message="Repair request not found.", status=False),
                status=status.HTTP_404_NOT_FOUND
            )

        # Get user's active role
        active_role = getattr(request.user, 'active_role', None)
        active_role_name = active_role.name if active_role else None
        logger.info(
            f"PUT request by user {request.user.id} with active_role: "
            f"{active_role_name}"
        )

        # Check permissions based on active role
        user_is_customer = (
            active_role_name == "primary_user" and
            repair_request.customer == request.user
        )
        user_is_mechanic = (
            active_role_name == "mechanic" and
            repair_request.mechanic == request.user
        )

        # Only customer or assigned mechanic can update
        if not (user_is_customer or user_is_mechanic):
            return Response(
                api_response(
                    message="You don't have permission to update this request.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        # Check specific status transitions
        new_status = data.get('status')
        if new_status:
            if user_is_mechanic and new_status in ['in_progress', 'verify_completed']:
                return Response(
                    api_response(
                        message="Mechanics cannot manually transition status to in_progress or verify_completed.",
                        status=False,
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )
            if user_is_customer and new_status not in [repair_request.status, 'verify_completed', 'cancelled']:
                return Response(
                    api_response(
                        message="Customers can only transition status to verify_completed or cancelled.",
                        status=False,
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Restrict customer general updates based on current status
        # Customers can only update if it's not finalized, OR if they are transitioning to verify_completed
        if user_is_customer:
            if repair_request.status in ["verify_completed", "cancelled", "rejected"]:
                return Response(
                    api_response(
                        message="You cannot update this repair request in its current finalized status.",
                        status=False,
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )
            if repair_request.status == "completed":
                if new_status != "verify_completed":
                    return Response(
                        api_response(
                            message="This repair is completed. You can only transition it to 'verify_completed'.",
                            status=False,
                        ),
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if repair_request.payment_status != "paid":
                    return Response(
                        api_response(
                            message="Payment is required before verifying completion. Please initiate payment via the pay endpoint.",
                            status=False,
                        ),
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        serializer = RepairRequestSerializer(
            repair_request, data=data, partial=False,
            context={'request': request}
        )

        if serializer.is_valid():
            logger.info(f"Serializer valid. Validated data: {serializer.validated_data}")
            updated_instance = serializer.save()  # <--- DRF calls update()
            MechanicNotificationService.repair_status_updated(updated_instance)
            logger.info(
                f"Updated instance status: {updated_instance.status}, "
                f"ID: {updated_instance.id}"
            )

            return Response(
                api_response(
                    message="Repair request updated successfully.",
                    status=True,
                    data=RepairRequestSerializer(
                        updated_instance, context={'request': request}).data
                ),
                status=status.HTTP_200_OK
            )
        else:
            logger.error(f"Serializer errors: {serializer.errors}")

        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST
        )

    def patch(self, request, repair_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            repair_request = RepairRequest.objects.get(pk=repair_id)
        except RepairRequest.DoesNotExist:
            return Response(
                api_response(message="Repair request not found.", status=False),
                status=status.HTTP_404_NOT_FOUND
            )

        # Get user's active role
        active_role = getattr(request.user, 'active_role', None)
        active_role_name = active_role.name if active_role else None
        logger.info(
            f"PATCH request by user {request.user.id} with active_role: "
            f"{active_role_name}"
        )

        # Check permissions based on active role
        user_is_customer = (
            active_role_name == "primary_user" and
            repair_request.customer == request.user
        )
        user_is_mechanic = (
            active_role_name == "mechanic" and
            repair_request.mechanic == request.user
        )

        # Only customer or assigned mechanic can update
        if not (user_is_customer or user_is_mechanic):
            return Response(
                api_response(
                    message="You don't have permission to update this request.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        # Check specific status transitions
        new_status = data.get('status')
        if new_status:
            if user_is_mechanic and new_status in ['in_progress', 'verify_completed']:
                return Response(
                    api_response(
                        message="Mechanics cannot manually transition status to in_progress or verify_completed.",
                        status=False,
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )
            if user_is_customer and new_status not in [repair_request.status, 'verify_completed', 'cancelled']:
                return Response(
                    api_response(
                        message="Customers can only transition status to verify_completed or cancelled.",
                        status=False,
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Restrict customer general updates based on current status
        if user_is_customer:
            if repair_request.status in ["verify_completed", "cancelled", "rejected"]:
                return Response(
                    api_response(
                        message="You cannot update this repair request in its current finalized status.",
                        status=False,
                    ),
                    status=status.HTTP_403_FORBIDDEN,
                )
            if repair_request.status == "completed":
                if new_status != "verify_completed":
                    return Response(
                        api_response(
                            message="This repair is completed. You can only transition it to 'verify_completed'.",
                            status=False,
                        ),
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if repair_request.payment_status != "paid":
                    return Response(
                        api_response(
                            message="Payment is required before verifying completion. Please initiate payment via the pay endpoint.",
                            status=False,
                        ),
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        serializer = RepairRequestSerializer(
            repair_request, data=data, partial=True,
            context={'request': request}
        )

        if serializer.is_valid():
            logger.info(
                f"Serializer valid. Validated data: "
                f"{serializer.validated_data}"
            )
            updated_instance = serializer.save()   # <-- calls update()
            MechanicNotificationService.repair_status_updated(updated_instance)
            logger.info(
                f"Updated instance status: {updated_instance.status}, "
                f"ID: {updated_instance.id}"
            )

            return Response(
                api_response(
                    message="Repair request updated successfully.",
                    status=True,
                    data=RepairRequestSerializer(
                        updated_instance, context={'request': request}).data
                ),
                status=status.HTTP_200_OK
            )
        else:
            logger.error(f"Serializer errors: {serializer.errors}")

        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST
        )


class AvailableMechanicsView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get list of available approved mechanics",
        responses={200: MechanicProfileSerializer(many=True)},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        from users.models import MechanicProfile
        from django.db.models import Exists, OuterRef

        mechanics = (
            MechanicProfile.objects
            .select_related('user')
            .filter(is_approved=True)
            .annotate(
                has_active_repair_request=Exists(
                    RepairRequest.objects.filter(
                        mechanic=OuterRef('user'),
                        status__in=['accepted', 'in_progress']
                    )
                )
            )
        )
        serializer = MechanicProfileSerializer(
            mechanics, many=True, context={'request': self.request}
        )

        return Response(
            api_response(
                message="Available mechanics retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )


class MechanicResponseView(APIView):
    """
    Consolidated view for mechanics to respond to repair requests.
    Supports both accepting and declining requests.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description=(
            "Mechanics can accept or decline repair requests they were "
            "notified about. Use 'action' field to specify 'accept' or "
            "'decline'. When declining, an optional 'reason' can be provided."
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['action'],
            properties={
                'action': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Action to perform: 'accept' or 'decline'",
                    enum=['accept', 'decline'],
                ),
                'reason': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description=(
                        "Optional reason for declining the request "
                        "(only used when action is 'decline')"
                    ),
                ),
            },
        ),
        responses={200: RepairRequestSerializer()},
    )
    def post(self, request, repair_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate action parameter
        action = data.get('action')
        if action not in ['accept', 'decline']:
            return Response(
                api_response(
                    message=(
                        "Invalid action. Must be 'accept' or 'decline'."
                    ),
                    status=False
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Only mechanics can respond to requests
        if not request.user.roles.filter(name="mechanic").exists():
            return Response(
                api_response(
                    message=(
                        "Only mechanics can respond to repair requests."
                    ),
                    status=False
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        # Check if mechanic can respond to this request
        # Allow if: mechanic was notified OR is the assigned mechanic
        is_notified = repair_request.notified_mechanics.filter(
            id=request.user.id
        ).exists()
        is_assigned = (
            repair_request.mechanic and
            repair_request.mechanic.id == request.user.id
        )

        if not (is_notified or is_assigned):
            return Response(
                api_response(
                    message=(
                        f"You cannot {action} this request. "
                        f"You were not notified about it."
                    ),
                    status=False
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check if request is still pending and unassigned
        if (repair_request.status != "pending" or
                repair_request.mechanic is not None):
            return Response(
                api_response(
                    message=(
                        "This request has already been accepted by another "
                        "mechanic or is no longer pending."
                    ),
                    status=False
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        mechanic_name = request.user.get_full_name() or request.user.email

        # Handle accept action
        if action == 'accept':
            if repair_request.assign_mechanic(request.user):
                # Notify customer
                NotificationService.create_notification(
                    user=repair_request.customer,
                    title="Mechanic Accepted Your Request",
                    message=(
                        f"{mechanic_name} has accepted your repair request. "
                        f"They will contact you soon. Please provide them with "
                        f"this OTP code to start the repair: {repair_request.otp_code}"
                    ),
                    notification_type='success',
                    related_object=repair_request,
                    related_object_type='RepairRequest'
                )

                return Response(
                    api_response(
                        message="Request accepted successfully.",
                        status=True,
                        data=RepairRequestSerializer(
                            repair_request,
                            context={'request': request}
                        ).data,
                    )
                )
            else:
                return Response(
                    api_response(
                        message="Failed to accept request.",
                        status=False
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Handle decline action
        elif action == 'decline':
            # Remove mechanic from notified list
            repair_request.notified_mechanics.remove(request.user)

            # Optional: Log the decline reason
            decline_reason = data.get('reason', '')
            if decline_reason:
                logger.info(
                    f"Mechanic {request.user.id} declined repair request "
                    f"{repair_request.id}. Reason: {decline_reason}"
                )

            # Notify customer that a mechanic declined
            NotificationService.create_notification(
                user=repair_request.customer,
                title="Mechanic Declined Request",
                message=(
                    f"{mechanic_name} is unable to accept your repair "
                    f"request. We are still searching for available "
                    f"mechanics."
                ),
                notification_type='repair_status',
                related_object=repair_request,
                related_object_type='RepairRequest'
            )

            return Response(
                api_response(
                    message="Request declined successfully.",
                    status=True,
                    data=RepairRequestSerializer(
                        repair_request,
                    ).data,
                )
            )


class VerifyRepairOTPView(APIView):
    """
    Endpoint for a mechanic to submit the OTP to start a repair.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Mechanic submits OTP to start repair. Only the assigned mechanic can perform this action.",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['otp_code'],
            properties={
                'otp_code': openapi.Schema(type=openapi.TYPE_STRING, description="6-digit OTP code provided by the customer")
            }
        ),
        responses={200: RepairRequestSerializer()}
    )
    def post(self, request, repair_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=status.HTTP_400_BAD_REQUEST)

        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Ensure user is fully mechanic
        if not request.user.roles.filter(name="mechanic").exists():
            return Response(
                api_response(message="Only mechanics can perform this action.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )

        # Ensure mechanic is exactly the one assigned
        if repair_request.mechanic != request.user:
            return Response(
                api_response(message="You are not the assigned mechanic for this request.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Check if already verified
        if repair_request.is_otp_verified:
            return Response(
                api_response(message="OTP has already been verified for this request.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )
            
        # Check if status is appropriate
        if repair_request.status in ['in_progress', 'completed', 'cancelled', 'rejected']:
            return Response(
                api_response(message="Repair request cannot be started in its current finalized or active state.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        submitted_otp = data.get('otp_code', '')
        if not submitted_otp or submitted_otp != repair_request.otp_code:
            return Response(
                api_response(message="Invalid OTP code.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        # Valid OTP - lock it in
        repair_request.is_otp_verified = True
        repair_request.status = 'in_progress'
        repair_request.save()

        return Response(
            api_response(
                message="OTP verified successfully. Repair is now in progress.",
                status=True,
                data=RepairRequestSerializer(repair_request, context={'request': request}).data
            ),
            status=status.HTTP_200_OK
        )


class TrainingSessionListView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = CustomLimitOffsetPagination

    @swagger_auto_schema(
        operation_description="List training sessions",
        manual_parameters=[
            openapi.Parameter(
                "session_type",
                openapi.IN_QUERY,
                description="Filter by session type",
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                "status",
                openapi.IN_QUERY,
                description="Filter by status",
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={200: TrainingSessionListSerializer(many=True)},
    )
    def get(self, request):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        training_sessions = TrainingSession.objects.all()

        # Apply filters
        session_type = request.query_params.get("session_type")
        if session_type:
            training_sessions = training_sessions.filter(
                session_type=session_type)

        status_filter = request.query_params.get("status")
        if status_filter:
            training_sessions = training_sessions.filter(status=status_filter)

        # Paginate
        paginator = self.pagination_class()
        paginated_sessions = paginator.paginate_queryset(
            training_sessions, request)
        serializer = TrainingSessionListSerializer(
            paginated_sessions, many=True)

        return Response(
            api_response(
                message="Training sessions retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description="Create a new training session",
        request_body=TrainingSessionSerializer,
        responses={201: TrainingSessionSerializer()},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Only approved mechanics can create training sessions
        if not request.user.roles.filter(name="mechanic").exists():
            return Response(
                api_response(
                    message="Only mechanics can create training sessions.", status=False  # noqa
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = TrainingSessionSerializer(data=request.data)
        if serializer.is_valid():
            training_session = serializer.save(instructor=request.user)
            return Response(
                api_response(
                    message="Training session created successfully.",
                    status=True,
                    data=TrainingSessionSerializer(training_session).data,
                ),
                status=status.HTTP_201_CREATED,
            )
        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )


class TrainingSessionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get details of a training session",
        responses={200: TrainingSessionSerializer()},
    )
    def get(self, request, session_id):
        training_session = get_object_or_404(TrainingSession, id=session_id)
        serializer = TrainingSessionSerializer(training_session)
        return Response(
            api_response(
                message="Training session details retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )


class TrainingSessionParticipantListView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = CustomLimitOffsetPagination

    @swagger_auto_schema(
        operation_description="List participants for a training session",
        responses={200: TrainingSessionParticipantListSerializer(many=True)},
    )
    def get(self, request, session_id):
        status_, data = get_incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        training_session = get_object_or_404(TrainingSession, id=session_id)
        participants = training_session.participants.all()

        # Paginate
        paginator = self.pagination_class()
        paginated_participants = paginator.paginate_queryset(
            participants, request)
        serializer = TrainingSessionParticipantListSerializer(
            paginated_participants, many=True
        )

        return Response(
            api_response(
                message="Training session participants retrieved successfully.",  # noqa
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description="Register for a training session",
        request_body=TrainingSessionParticipantSerializer,
        responses={201: TrainingSessionParticipantSerializer()},
    )
    def post(self, request, session_id):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        training_session = get_object_or_404(TrainingSession, id=session_id)

        # Check if registration is open
        if not training_session.is_registration_open:
            return Response(
                api_response(
                    message="Registration for this session is closed.", status=False  # noqa
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check if session is full
        if training_session.is_full:
            return Response(
                api_response(
                    message="This training session is full.", status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check if user is already registered
        if training_session.participants.filter(participant=request.user).exists():  # noqa
            return Response(
                api_response(
                    message="You are already registered for this session.", status=False  # noqa
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = TrainingSessionParticipantSerializer(data=request.data)
        if serializer.is_valid():
            participant = serializer.save(
                participant=request.user, session=training_session
            )
            return Response(
                api_response(
                    message="Successfully registered for training session.",
                    status=True,
                    data=TrainingSessionParticipantSerializer(
                        participant).data,
                ),
                status=status.HTTP_201_CREATED,
            )
        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )


class VehicleMakeListView(APIView):
    """
    API endpoint to get all available vehicle makes and models for mechanic registration. # noqa

    - GET: List all active vehicle makes (parent_make is null) and their models. # noqa
    - POST: Create a new vehicle make or model (admin only).
    - PATCH: Update a vehicle make or model (admin only).
    - DELETE: Delete a vehicle make or model (admin only).
    """
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(
        operation_summary="Get Available Vehicle Makes and Models",
        operation_description=(
            "Get a list of all available vehicle makes and their models "
            "that mechanics can specialize in. This endpoint is used during "
            "mechanic registration to show available options. Each make includes " # noqa
            "its models as a nested list."
        ),
        responses={
            200: openapi.Response(
                description="List of vehicle makes and models",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'status': openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=True),
                        'message': openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Vehicle makes retrieved successfully"),
                        'data': openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Schema(
                                type=openapi.TYPE_OBJECT,
                                properties={
                                    'id': openapi.Schema(
                                        type=openapi.TYPE_INTEGER, example=1),
                                    'name': openapi.Schema(
                                        type=openapi.TYPE_STRING,
                                        example="Toyota"),
                                    'parent_make': openapi.Schema(
                                        type=openapi.TYPE_INTEGER,
                                        nullable=True,
                                        example=None,
                                        description=(
                                            "ID of parent make if this is a model, else null" # noqa
                                        )
                                    ),
                                    'description': openapi.Schema(
                                        type=openapi.TYPE_STRING,
                                        example="Vehicle make: Toyota"),
                                    'is_active': openapi.Schema(
                                        type=openapi.TYPE_BOOLEAN,
                                        example=True),
                                    'models': openapi.Schema(
                                        type=openapi.TYPE_ARRAY,
                                        items=openapi.Schema(
                                            type=openapi.TYPE_OBJECT,
                                            properties={
                                                'id': openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=10),
                                                'name': openapi.Schema(
                                                    type=openapi.TYPE_STRING,
                                                    example="Corolla"),
                                                'parent_make': openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=1),
                                                'description': openapi.Schema(
                                                    type=openapi.TYPE_STRING,
                                                    example="Toyota Corolla"),
                                                'is_active': openapi.Schema(
                                                    type=openapi.TYPE_BOOLEAN,
                                                    example=True),
                                            }
                                        ),
                                        description="List of models for this make" # noqa
                                    ),
                                }
                            )
                        )
                    }
                )
            )
        }
    )
    def get(self, request):
        """
        Get all active vehicle makes (parent_make is null) and their active models. # noqa
        Uses caching to improve performance.
        """
        from django.core.cache import cache

        CACHE_KEY = "active_vehicle_makes_with_models"
        CACHE_TIMEOUT = 60 * 10  # 10 minutes

        cached_data = cache.get(CACHE_KEY)
        if cached_data is not None:
            return Response(
                api_response(
                    message="Vehicle makes retrieved successfully (cached)",
                    status=True,
                    data=cached_data
                )
            )

        makes = VehicleMake.objects.filter(
            is_active=True, parent_make__isnull=True
        ).order_by('name').prefetch_related('models')
        serializer = VehicleMakeSerializer(makes, many=True)
        cache.set(CACHE_KEY, serializer.data, CACHE_TIMEOUT)
        return Response(
            api_response(
                message="Vehicle makes retrieved successfully",
                status=True,
                data=serializer.data
            )
        )

    @swagger_auto_schema(
        operation_summary="Create a Vehicle Make or Model",
        request_body=VehicleMakeSerializer,
        responses={
            201: VehicleMakeSerializer(),
            400: "Bad Request",
            403: "Forbidden",
        },
    )
    def post(self, request):
        """Create a new vehicle make or model. Admin only."""
        if not request.user.is_authenticated or not request.user.is_staff:
            return Response(
                api_response(
                    message="You do not have permission to perform this action.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = VehicleMakeSerializer(data=request.data)
        if serializer.is_valid():
            vehicle_make = serializer.save()
            return Response(
                api_response(
                    message="Vehicle make/model created successfully.",
                    status=True,
                    data=VehicleMakeSerializer(vehicle_make).data,
                ),
                status=status.HTTP_201_CREATED,
            )
        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )

    @swagger_auto_schema(
        operation_summary="Update a Vehicle Make or Model",
        request_body=VehicleMakeSerializer,
        manual_parameters=[
            openapi.Parameter(
                'id',
                openapi.IN_QUERY,
                description="ID of the vehicle make/model to update",
                type=openapi.TYPE_INTEGER,
                required=True,
            )
        ],
        responses={
            200: VehicleMakeSerializer(),
            400: "Bad Request",
            403: "Forbidden",
            404: "Not Found",
        },
    )
    def patch(self, request):
        """Update a vehicle make or model. Admin only."""
        if not request.user.is_authenticated or not request.user.is_staff:
            return Response(
                api_response(
                    message="You do not have permission to perform this action.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        vehicle_make_id = request.query_params.get('id')
        if not vehicle_make_id:
            return Response(
                api_response(
                    message="Vehicle make/model ID is required.",
                    status=False,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            vehicle_make = VehicleMake.objects.get(id=vehicle_make_id)
        except VehicleMake.DoesNotExist:
            return Response(
                api_response(
                    message="Vehicle make/model not found.",
                    status=False,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = VehicleMakeSerializer(
            vehicle_make,
            data=request.data,
            partial=True,
        )
        if serializer.is_valid():
            updated = serializer.save()
            return Response(
                api_response(
                    message="Vehicle make/model updated successfully.",
                    status=True,
                    data=VehicleMakeSerializer(updated).data,
                ),
                status=status.HTTP_200_OK,
            )
        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )

    @swagger_auto_schema(
        operation_summary="Delete a Vehicle Make or Model",
        manual_parameters=[
            openapi.Parameter(
                'id',
                openapi.IN_QUERY,
                description="ID of the vehicle make/model to delete",
                type=openapi.TYPE_INTEGER,
                required=True,
            )
        ],
        responses={
            204: "No Content",
            400: "Bad Request",
            403: "Forbidden",
            404: "Not Found",
        },
    )
    def delete(self, request):
        """Delete a vehicle make or model. Admin only."""
        if not request.user.is_authenticated or not request.user.is_staff:
            return Response(
                api_response(
                    message="You do not have permission to perform this action.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        vehicle_make_id = request.query_params.get('id')
        if not vehicle_make_id:
            return Response(
                api_response(
                    message="Vehicle make/model ID is required.",
                    status=False,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            vehicle_make = VehicleMake.objects.get(id=vehicle_make_id)
        except VehicleMake.DoesNotExist:
            return Response(
                api_response(
                    message="Vehicle make/model not found.",
                    status=False,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )

        vehicle_make.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MechanicVehicleExpertiseListView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="List My Vehicle Expertise",
        operation_description=(
            "List the authenticated mechanic's vehicle expertise records."
        ),
        responses={200: MechanicVehicleExpertiseSerializer(many=True)},
    )
    def get(self, request):
        user = request.user
        mechanic_profile = getattr(user, "mechanic_profile", None)
        if mechanic_profile is None:
            return Response(
                api_response(
                    message="Mechanic profile not found.",
                    status=False,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )

        queryset = (
            MechanicVehicleExpertise.objects.filter(mechanic=mechanic_profile)
            .select_related("vehicle_make")
            .order_by("-years_of_experience", "vehicle_make__name")
        )
        serializer = MechanicVehicleExpertiseSerializer(queryset, many=True)
        return Response(
            api_response(
                message="Vehicle expertise retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )

    @swagger_auto_schema(
        operation_description=(
            "Create one or more vehicle expertise records for the authenticated mechanic. "
            "Accepts a single object or a list of objects for bulk creation. "
            "One expertise per vehicle make."
        ),
        request_body=MechanicVehicleExpertiseCreateSerializer,
        responses={201: MechanicVehicleExpertiseSerializer()},
    )
    def post(self, request):
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = request.user
        mechanic_profile = getattr(user, "mechanic_profile", None)
        if mechanic_profile is None:
            return Response(
                api_response(message="Mechanic profile not found.", status=False),
                status=status.HTTP_404_NOT_FOUND,
            )

        # Support bulk creation
        is_many = isinstance(data, list)
        serializer = MechanicVehicleExpertiseCreateSerializer(
            data=data, many=is_many
        )
        
        if serializer.is_valid():
            # If bulk, check for duplicates in the input and against database
            if is_many:
                expertises_data = serializer.validated_data
                
                # Filter out items that already exist in the database
                new_expertises_data = []
                already_existing_makes = []
                
                for item in expertises_data:
                    vehicle_make = item["vehicle_make"]
                    if MechanicVehicleExpertise.objects.filter(
                        mechanic=mechanic_profile, vehicle_make=vehicle_make
                    ).exists():
                        already_existing_makes.append(vehicle_make.name)
                    else:
                        new_expertises_data.append(item)
                
                if not new_expertises_data:
                    return Response(
                        api_response(
                            message=f"Vehicle expertise already exists for: {', '.join(already_existing_makes)}",
                            status=False,
                        ),
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                
                # Save only the new ones
                expertise_objects = []
                for item in new_expertises_data:
                    # We create them manually since serializer.save() with many=True 
                    # doesn't easily support filtering out some items after validation
                    obj = MechanicVehicleExpertise.objects.create(
                        mechanic=mechanic_profile,
                        **item
                    )
                    expertise_objects.append(obj)
                
                response_data = MechanicVehicleExpertiseSerializer(expertise_objects, many=True).data
                message = "Vehicle expertise created successfully."
                if already_existing_makes:
                    message += f" (Skipped existing: {', '.join(already_existing_makes)})"
            else:
                # Single object logic
                vehicle_make = serializer.validated_data.get("vehicle_make")
                if MechanicVehicleExpertise.objects.filter(
                    mechanic=mechanic_profile, vehicle_make=vehicle_make
                ).exists():
                    return Response(
                        api_response(
                            message="Vehicle expertise already exists for this make.",
                            status=False,
                        ),
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                expertise = serializer.save(mechanic=mechanic_profile)
                response_data = MechanicVehicleExpertiseSerializer(expertise).data
                message = "Vehicle expertise created successfully."

            return Response(
                api_response(
                    message=message,
                    status=True,
                    data=response_data,
                ),
                status=status.HTTP_201_CREATED,
            )

        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )


class MechanicVehicleExpertiseDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def _get_expertise(self, request, expertise_id):
        mechanic_profile = getattr(request.user, "mechanic_profile", None)
        if mechanic_profile is None:
            return None
        return get_object_or_404(
            MechanicVehicleExpertise,
            id=expertise_id,
            mechanic=mechanic_profile,
        )

    @swagger_auto_schema(
        operation_summary="Get Vehicle Expertise Detail",
        operation_description="Get details of a specific vehicle expertise record.",
        responses={200: MechanicVehicleExpertiseSerializer()},
    )
    def get(self, request, expertise_id):
        expertise = self._get_expertise(request, expertise_id)
        if expertise is None:
            return Response(
                api_response(
                    message="Mechanic profile not found.",
                    status=False,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = MechanicVehicleExpertiseSerializer(expertise)
        return Response(
            api_response(
                message="Vehicle expertise retrieved successfully.",
                status=True,
                data=serializer.data,
            )
        )


class MechanicDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Retrieve mechanic details by mechanic user ID",
        responses={
            200: MechanicProfileSerializer(),
            404: openapi.Response(
                description="Mechanic not found",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Mechanic not found."
                        ),
                    },
                ),
            ),
            400: openapi.Response(
                description="User does not have a mechanic profile",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN, example=False
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="User does not have a mechanic profile.",
                        ),
                    },
                ),
            ),
        },
    )
    def get(self, request, mechanic_id):
        """
        Retrieve mechanic details by passing the mechanic's user ID.
        """
        user = get_object_or_404(User, id=mechanic_id)
        if not user.roles.filter(name="mechanic").exists():
            return Response(
                api_response(
                    message="User is not a mechanic.",
                    status=False,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )
        mechanic_profile = getattr(user, "mechanic_profile", None)
        if not mechanic_profile:
            return Response(
                api_response(
                    message="User does not have a mechanic profile.",
                    status=False,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Annotate with active repair request status for optimization
        from django.db.models import Exists, OuterRef
        from users.models import MechanicProfile

        mechanic_profile = (
            MechanicProfile.objects
            .select_related('user')
            .filter(id=mechanic_profile.id)
            .annotate(
                has_active_repair_request=Exists(
                    RepairRequest.objects.filter(
                        mechanic=OuterRef('user'),
                        status__in=['accepted', 'in_progress']
                    )
                )
            )
        ).first()

        serializer = MechanicProfileSerializer(
            mechanic_profile, context={"request": request}
        )
        return Response(
            api_response(
                message="Mechanic details retrieved successfully.",
                status=True,
                data=serializer.data,
            ),
            status=status.HTTP_200_OK,
        )


class AreaOfSpecializationListView(APIView):
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(
        operation_summary="List All Areas of Specialization",
        operation_description="Returns a list of all available areas of specialization for mechanics.",
        responses={200: AreaOfSpecializationSerializer(many=True)},
    )
    def get(self, request):
        specializations = AreaOfSpecialization.objects.all().order_by("name")
        serializer = AreaOfSpecializationSerializer(specializations, many=True)
        return Response(
            api_response(
                message="Specializations retrieved successfully.",
                status=True,
                data=serializer.data,
            ),
            status=status.HTTP_200_OK,
        )


class MechanicAnalyticsView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Get Mechanic Analytics",
        operation_description=(
            "Returns detailed analytics data for a mechanic, including:\n\n"
            "**High-level metrics**\n"
            "  - Total number of repair requests handled\n"
            "  - Number of completed / cancelled / failed repair requests\n"
            "  - Number of pending / in-progress repair requests\n"
            "  - Distinct customers served\n"
            "  - Distinct vehicle makes and models serviced\n\n"
            "**Ratings & reviews**\n"
            "  - Average rating\n"
            "  - Total number of reviews\n"
            "  - Rating distribution (1–5)\n\n"
            "**Revenue & pricing (if available on RepairRequest)**\n"
            "  - Total revenue\n"
            "  - Average revenue per job\n\n"
            "**Time-based metrics**\n"
            "  - Requests in the last 7 and 30 days\n"
            "  - Completion rate\n\n"
            "**Breakdowns**\n"
            "  - Top vehicle makes serviced\n"
            "  - Top vehicle models serviced\n"
            "  - Requests per status\n"
        ),
        responses={
            200: openapi.Response(
                description="Mechanic analytics payload",
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        "status": openapi.Schema(
                            type=openapi.TYPE_BOOLEAN,
                            example=True,
                        ),
                        "message": openapi.Schema(
                            type=openapi.TYPE_STRING,
                            example="Mechanic analytics retrieved successfully.",
                        ),
                        "data": openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "summary": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "total_repair_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=120,
                                        ),
                                        "completed_repair_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=90,
                                        ),
                                        "pending_repair_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=10,
                                        ),
                                        "in_progress_repair_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=5,
                                        ),
                                        "cancelled_repair_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=8,
                                        ),
                                        "failed_repair_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=7,
                                        ),
                                        "completion_rate": openapi.Schema(
                                            type=openapi.TYPE_NUMBER,
                                            format="float",
                                            example=0.75,
                                            description=(
                                                "Completed / Total, 0–1 float"
                                            ),
                                        ),
                                        "distinct_customers": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=60,
                                        ),
                                        "distinct_vehicle_makes": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=8,
                                        ),
                                        "distinct_vehicle_models": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=15,
                                        ),
                                    },
                                ),
                                "ratings": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "avg_rating": openapi.Schema(
                                            type=openapi.TYPE_NUMBER,
                                            format="float",
                                            example=4.6,
                                        ),
                                        "total_reviews": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=35,
                                        ),
                                        "rating_distribution": openapi.Schema(
                                            type=openapi.TYPE_OBJECT,
                                            properties={
                                                "1": openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=1,
                                                ),
                                                "2": openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=2,
                                                ),
                                                "3": openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=5,
                                                ),
                                                "4": openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=10,
                                                ),
                                                "5": openapi.Schema(
                                                    type=openapi.TYPE_INTEGER,
                                                    example=17,
                                                ),
                                            },
                                        ),
                                    },
                                ),
                                "time_window": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "last_7_days_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=12,
                                        ),
                                        "last_30_days_requests": openapi.Schema(
                                            type=openapi.TYPE_INTEGER,
                                            example=40,
                                        ),
                                    },
                                ),
                                "breakdown": openapi.Schema(
                                    type=openapi.TYPE_OBJECT,
                                    properties={
                                        "requests_by_status": openapi.Schema(
                                            type=openapi.TYPE_OBJECT,
                                            additional_properties=openapi.Schema(
                                                type=openapi.TYPE_INTEGER
                                            ),
                                            example={
                                                "pending": 10,
                                                "in_progress": 5,
                                                "completed": 90,
                                            },
                                        ),
                                        "top_vehicle_makes": openapi.Schema(
                                            type=openapi.TYPE_ARRAY,
                                            items=openapi.Schema(
                                                type=openapi.TYPE_OBJECT,
                                                properties={
                                                    "make": openapi.Schema(
                                                        type=openapi.TYPE_STRING,
                                                        example="Toyota",
                                                    ),
                                                    "count": openapi.Schema(
                                                        type=openapi.TYPE_INTEGER,
                                                        example=40,
                                                    ),
                                                },
                                            ),
                                        ),
                                        "top_vehicle_models": openapi.Schema(
                                            type=openapi.TYPE_ARRAY,
                                            items=openapi.Schema(
                                                type=openapi.TYPE_OBJECT,
                                                properties={
                                                    "model": openapi.Schema(
                                                        type=openapi.TYPE_STRING,
                                                        example="Corolla",
                                                    ),
                                                    "count": openapi.Schema(
                                                        type=openapi.TYPE_INTEGER,
                                                        example=25,
                                                    ),
                                                },
                                            ),
                                        ),
                                    },
                                ),
                            },
                        ),
                    },
                ),
            )
        },
    )
    def get(self, request):
        user = request.user

        # Authorization: must be a mechanic
        if not user.roles.filter(name="mechanic").exists():
            return Response(
                api_response(
                    message="Only mechanics can access mechanic analytics.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        from django.db import models
        from django.db.models import Avg, Count, Q
        from django.utils import timezone
        from users.models import MechanicProfile, MechanicReview

        try:
            mechanic_profile = MechanicProfile.objects.get(user=user)
        except MechanicProfile.DoesNotExist:
            return Response(
                api_response(
                    message="Mechanic profile not found for this user.",
                    status=False,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )

        # Base queryset for all analytics (centralize filters here)
        base_qs = RepairRequest.objects.filter(mechanic=user)

        # High-level counts
        total_repair_requests = base_qs.count()
        completed_repair_requests = base_qs.filter(status="completed").count()
        pending_repair_requests = base_qs.filter(status="pending").count()
        in_progress_repair_requests = base_qs.filter(
            status="in_progress"
        ).count()
        cancelled_repair_requests = base_qs.filter(status="cancelled").count()
        failed_repair_requests = base_qs.filter(status="failed").count()

        # Distinct entities
        distinct_customers = (
            base_qs.values("customer").distinct().count()
        )
        distinct_vehicle_makes = (
            base_qs.exclude(vehicle_make__isnull=True)
            .exclude(vehicle_make__exact="")
            .values("vehicle_make")
            .distinct()
            .count()
        )
        distinct_vehicle_models = (
            base_qs.exclude(vehicle_model__isnull=True)
            .exclude(vehicle_model__exact="")
            .values("vehicle_model")
            .distinct()
            .count()
        )

        # Completion rate
        completion_rate = (
            completed_repair_requests / total_repair_requests
            if total_repair_requests > 0
            else 0.0
        )

        # Ratings & reviews
        reviews_qs = MechanicReview.objects.filter(mechanic=mechanic_profile)
        rating_agg = reviews_qs.aggregate(
            avg=Avg("rating"),
            total=Count("id"),
        )
        raw_avg_rating = rating_agg.get("avg")
        avg_rating = (
            round(raw_avg_rating, 1) if raw_avg_rating is not None else None
        )
        total_reviews = rating_agg.get("total") or 0

        rating_distribution_raw = (
            reviews_qs.values("rating")
            .annotate(count=Count("id"))
            .order_by("rating")
        )
        # Normalize distribution for 1–5 keys
        rating_distribution = {str(i): 0 for i in range(1, 6)}
        for item in rating_distribution_raw:
            key = str(item.get("rating"))
            if key in rating_distribution:
                rating_distribution[key] = item.get("count") or 0

        # Time window metrics
        now = timezone.now()
        last_7_days = now - timezone.timedelta(days=7)
        last_30_days = now - timezone.timedelta(days=30)

        last_7_days_requests = base_qs.filter(
            created_at__gte=last_7_days
        ).count()
        last_30_days_requests = base_qs.filter(
            created_at__gte=last_30_days
        ).count()

        # Requests by status breakdown
        status_counts_qs = (
            base_qs.values("status")
            .annotate(count=Count("id"))
            .order_by()
        )
        requests_by_status = {
            item["status"]: item["count"] for item in status_counts_qs
        }

        # Top vehicle makes
        top_vehicle_makes_qs = (
            base_qs.exclude(vehicle_make__isnull=True)
            .exclude(vehicle_make__exact="")
            .values("vehicle_make")
            .annotate(count=Count("id"))
            .order_by("-count")[:5]
        )
        top_vehicle_makes = [
            {
                "make": item["vehicle_make"],
                "count": item["count"],
            }
            for item in top_vehicle_makes_qs
        ]

        # Top vehicle models
        top_vehicle_models_qs = (
            base_qs.exclude(vehicle_model__isnull=True)
            .exclude(vehicle_model__exact="")
            .values("vehicle_model")
            .annotate(count=Count("id"))
            .order_by("-count")[:5]
        )
        top_vehicle_models = [
            {
                "model": item["vehicle_model"],
                "count": item["count"],
            }
            for item in top_vehicle_models_qs
        ]

        # Assemble payload
        data = {
            "summary": {
                "total_repair_requests": total_repair_requests,
                "completed_repair_requests": completed_repair_requests,
                "pending_repair_requests": pending_repair_requests,
                "in_progress_repair_requests": in_progress_repair_requests,
                "cancelled_repair_requests": cancelled_repair_requests,
                "failed_repair_requests": failed_repair_requests,
                "completion_rate": round(completion_rate, 3),
                "distinct_customers": distinct_customers,
                "distinct_vehicle_makes": distinct_vehicle_makes,
                "distinct_vehicle_models": distinct_vehicle_models,
            },
            "ratings": {
                "avg_rating": avg_rating,
                "total_reviews": total_reviews,
                "rating_distribution": rating_distribution,
            },
            "time_window": {
                "last_7_days_requests": last_7_days_requests,
                "last_30_days_requests": last_30_days_requests,
            },
            "breakdown": {
                "requests_by_status": requests_by_status,
                "top_vehicle_makes": top_vehicle_makes,
                "top_vehicle_models": top_vehicle_models,
            },
        }

        return Response(
            api_response(
                message="Mechanic analytics retrieved successfully.",
                status=True,
                data=data,
            ),
            status=status.HTTP_200_OK,
        )


class RepairProblemResolveView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="List Problem Resolutions for Repair",
        operation_description="Retrieve all problem resolutions/add-ons for a repair request.",
        responses={200: RepairProblemResolveSerializer(many=True)}
    )
    def get(self, request, repair_id):
        repair_request = get_object_or_404(RepairRequest, id=repair_id)
        if repair_request.customer != request.user and repair_request.mechanic != request.user and not request.user.is_staff:
            return Response(
                api_response(message="You don't have permission to view resolutions for this request.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )
        resolutions = repair_request.problem_resolutions.all().order_by('created_at')
        return Response(
            api_response(
                message="Problem resolutions retrieved successfully.",
                status=True,
                data=RepairProblemResolveSerializer(resolutions, many=True).data
            ),
            status=status.HTTP_200_OK
        )

    @swagger_auto_schema(
        operation_summary="Add Problem Resolution or Add-on Item",
        operation_description=(
            "Add a problem resolution or itemized add-on to a repair request.\n"
            "If submitted by the mechanic with additional_cost > 0, status is 'pending' customer approval."
        ),
        request_body=RepairProblemResolveSerializer,
        responses={201: RepairProblemResolveSerializer()},
    )
    def post(self, request, repair_id):
        from decimal import Decimal
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(
                api_response(message=data, status=False),
                status=status.HTTP_400_BAD_REQUEST,
            )
        
        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Check permissions: Only customer or assigned mechanic
        active_role = getattr(request.user, 'active_role', None)
        active_role_name = active_role.name if active_role else None

        user_is_customer = (
            (active_role_name == "primary_user" or repair_request.customer == request.user) and
            repair_request.customer == request.user
        )
        user_is_mechanic = (
            (active_role_name == "mechanic" or repair_request.mechanic == request.user) and
            repair_request.mechanic == request.user
        )

        if not (user_is_customer or user_is_mechanic):
            return Response(
                api_response(
                    message="You don't have permission to add resolutions to this request.",
                    status=False,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = RepairProblemResolveSerializer(data=data)
        if serializer.is_valid():
            additional_cost = serializer.validated_data.get('additional_cost') or Decimal('0.00')

            # Determine initial status
            if user_is_customer or additional_cost <= Decimal('0.00'):
                initial_status = "approved"
            else:
                initial_status = "pending"

            resolution = serializer.save(repair_request=repair_request, status=initial_status)

            # If customer added with cost, update estimated_cost directly
            if user_is_customer and additional_cost > Decimal('0.00'):
                repair_request.estimated_cost = (
                    repair_request.estimated_cost or Decimal('0.00')
                ) + additional_cost
                repair_request.save(update_fields=['estimated_cost'])

            # If mechanic added with cost, notify customer for approval
            if user_is_mechanic and additional_cost > Decimal('0.00'):
                extra_data = {
                    "action": "repair_addon_review",
                    "screen": "repair_addon_review",
                    "repair_id": str(repair_request.id),
                    "resolution_id": str(resolution.id),
                    "additional_cost": str(resolution.additional_cost),
                }
                NotificationService.create_notification(
                    user=repair_request.customer,
                    title="Repair Add-on Approval Required",
                    message=(
                        f"Mechanic added an add-on item: '{resolution.description}' "
                        f"costing {resolution.additional_cost} NGN. Please review and approve."
                    ),
                    notification_type='action_required',
                    related_object=repair_request,
                    related_object_type='RepairRequest',
                    extra_data=extra_data
                )
                try:
                    from channels.layers import get_channel_layer
                    from asgiref.sync import async_to_sync
                    channel_layer = get_channel_layer()
                    if channel_layer:
                        addon_event = {
                            "type": "repair_request.addon_requested",
                            "resolution": RepairProblemResolveSerializer(resolution).data,
                            "repair_id": str(repair_request.id)
                        }
                        async_to_sync(channel_layer.group_send)(
                            f"repair_request_{repair_request.id}",
                            addon_event
                        )
                        if repair_request.customer_id:
                            async_to_sync(channel_layer.group_send)(
                                f"notifications_{repair_request.customer_id}",
                                addon_event
                            )
                except Exception as e:
                    logger.warning(f"Failed to broadcast repair add-on websocket event: {e}")

            return Response(
                api_response(
                    message=(
                        "Problem resolution added and awaiting customer approval."
                        if initial_status == "pending"
                        else "Problem resolution added successfully."
                    ),
                    status=True,
                    data=RepairProblemResolveSerializer(resolution).data,
                ),
                status=status.HTTP_201_CREATED,
            )
        
        return Response(
            api_response(message=serializer.errors, status=False),
            status=status.HTTP_400_BAD_REQUEST,
        )


class RespondProblemResolveView(APIView):
    """
    Customer approves or rejects an itemized add-on / problem resolution.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Approve or Reject Problem Resolution Add-on",
        operation_description=(
            "Customer approves or rejects an itemized problem resolution add-on requested by the mechanic.\n"
            "Approving increases the approved estimated_cost budget."
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['action'],
            properties={
                'action': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=['approve', 'reject'],
                    description="Action: 'approve' or 'reject'"
                )
            }
        ),
        responses={200: openapi.Schema(type=openapi.TYPE_OBJECT)}
    )
    def post(self, request, repair_id, resolve_id):
        from decimal import Decimal
        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=status.HTTP_400_BAD_REQUEST)

        action = data.get('action')
        if action not in ['approve', 'reject']:
            return Response(
                api_response(message="Invalid action. Must be 'approve' or 'reject'.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        repair_request = get_object_or_404(RepairRequest, id=repair_id)
        resolution = get_object_or_404(RepairProblemResolve, id=resolve_id, repair_request=repair_request)

        # Only customer can approve/reject
        if repair_request.customer != request.user:
            return Response(
                api_response(message="Only the customer can approve or reject add-ons.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )

        if resolution.status != 'pending':
            return Response(
                api_response(
                    message=f"This problem resolution has already been {resolution.status}.",
                    status=False
                ),
                status=status.HTTP_400_BAD_REQUEST
            )

        now = timezone.now()
        if action == 'approve':
            resolution.status = 'approved'
            resolution.approved_at = now
            resolution.save(update_fields=['status', 'approved_at'])

            # Increase the approved estimated_cost
            if resolution.additional_cost and resolution.additional_cost > Decimal('0.00'):
                repair_request.estimated_cost = (
                    repair_request.estimated_cost or Decimal('0.00')
                ) + resolution.additional_cost
                repair_request.save(update_fields=['estimated_cost'])

            # Notify mechanic
            if repair_request.mechanic:
                NotificationService.create_notification(
                    user=repair_request.mechanic,
                    title="Add-on Approved",
                    message=(
                        f"Customer approved add-on '{resolution.description}' (+{resolution.additional_cost} NGN). "
                        f"New estimated cost is {repair_request.estimated_cost} NGN."
                    ),
                    notification_type='success',
                    related_object=repair_request,
                    related_object_type='RepairRequest'
                )

            try:
                from channels.layers import get_channel_layer
                from asgiref.sync import async_to_sync
                channel_layer = get_channel_layer()
                if channel_layer:
                    decided_event = {
                        "type": "repair_request.addon_decided",
                        "resolution_id": str(resolution.id),
                        "action": "approve",
                        "new_estimated_cost": str(repair_request.estimated_cost),
                        "max_allowed_cost": str(repair_request.get_max_allowed_cost()),
                        "repair_id": str(repair_request.id)
                    }
                    async_to_sync(channel_layer.group_send)(
                        f"repair_request_{repair_request.id}",
                        decided_event
                    )
                    if repair_request.mechanic_id:
                        async_to_sync(channel_layer.group_send)(
                            f"notifications_{repair_request.mechanic_id}",
                            decided_event
                        )
            except Exception as e:
                logger.warning(f"Failed to broadcast addon approval websocket event: {e}")

            return Response(
                api_response(
                    message="Problem resolution approved successfully. Estimated budget updated.",
                    status=True,
                    data={
                        "resolution": RepairProblemResolveSerializer(resolution).data,
                        "new_estimated_cost": str(repair_request.estimated_cost),
                        "max_allowed_cost": str(repair_request.get_max_allowed_cost())
                    }
                ),
                status=status.HTTP_200_OK
            )
        else:
            resolution.status = 'rejected'
            resolution.rejected_at = now
            resolution.save(update_fields=['status', 'rejected_at'])

            # Notify mechanic
            if repair_request.mechanic:
                NotificationService.create_notification(
                    user=repair_request.mechanic,
                    title="Add-on Declined",
                    message=(
                        f"Customer declined add-on '{resolution.description}' (+{resolution.additional_cost} NGN)."
                    ),
                    notification_type='warning',
                    related_object=repair_request,
                    related_object_type='RepairRequest'
                )

            try:
                from channels.layers import get_channel_layer
                from asgiref.sync import async_to_sync
                channel_layer = get_channel_layer()
                if channel_layer:
                    decided_event = {
                        "type": "repair_request.addon_decided",
                        "resolution_id": str(resolution.id),
                        "action": "reject",
                        "new_estimated_cost": str(repair_request.estimated_cost),
                        "max_allowed_cost": str(repair_request.get_max_allowed_cost()),
                        "repair_id": str(repair_request.id)
                    }
                    async_to_sync(channel_layer.group_send)(
                        f"repair_request_{repair_request.id}",
                        decided_event
                    )
                    if repair_request.mechanic_id:
                        async_to_sync(channel_layer.group_send)(
                            f"notifications_{repair_request.mechanic_id}",
                            decided_event
                        )
            except Exception as e:
                logger.warning(f"Failed to broadcast addon rejection websocket event: {e}")

            return Response(
                api_response(
                    message="Problem resolution rejected.",
                    status=True,
                    data={
                        "resolution": RepairProblemResolveSerializer(resolution).data,
                        "current_estimated_cost": str(repair_request.estimated_cost),
                        "max_allowed_cost": str(repair_request.get_max_allowed_cost())
                    }
                ),
                status=status.HTTP_200_OK
            )


class IsAdminOrReadOnly(permissions.BasePermission):
    """
    Custom permission to only allow admins to edit service types.
    """
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return request.user and request.user.is_authenticated
        return request.user and request.user.is_staff


class ServiceTypeViewSet(viewsets.ModelViewSet):
    """
    API endpoint to list, create, retrieve, update or delete standard service types.
    """
    permission_classes = [IsAdminOrReadOnly]
    serializer_class = ServiceTypeSerializer
    
    def get_queryset(self):
        from .models import ServiceType
        return ServiceType.objects.all()


class SettlementDetailView(APIView):
    """
    API endpoint to retrieve or compute the specific settlement associated with a repair request.
    """
    permission_classes = [IsAuthenticated]
    
    @swagger_auto_schema(
        operation_summary="Get Settlement Details",
        operation_description="Retrieve detailed math breakdown of repair costs.",
        responses={200: SettlementSerializer(), 404: "Settlement not found"}
    )
    def get(self, request, repair_id):
        from .models import Settlement
        repair_request = get_object_or_404(RepairRequest, id=repair_id)
        settlement = get_object_or_404(Settlement, repair_request=repair_request)
        return Response(api_response("Settlement retrieved successfully", True, SettlementSerializer(settlement).data))
        
    @swagger_auto_schema(
        operation_summary="Compute / Formulate Settlement",
        operation_description="Calculate or update settlement math based on base pricing + labor rate.",
        request_body=SettlementSerializer,
        responses={200: SettlementSerializer(), 400: "Invalid data", 403: "Not authorized"}
    )
    def post(self, request, repair_id):
        from .models import Settlement
        repair_request = get_object_or_404(RepairRequest, id=repair_id)
        
        # Authorization check
        is_assigned_mechanic = repair_request.mechanic == request.user and request.user.roles.filter(name="mechanic").exists()
        is_admin = request.user.is_staff
        if not (is_assigned_mechanic or is_admin):
            return Response(api_response("Not authorized to compute settlement", False), status=status.HTTP_403_FORBIDDEN)
            
        data = request.data.copy()
        data['repair_request'] = repair_request.id
        
        # Formulate base amount if missing based on ServiceCategory
        if 'base_amount' not in data and repair_request.service_category:
            data['base_amount'] = repair_request.service_category.base_price
        settlement, created = Settlement.objects.get_or_create(repair_request=repair_request)
        serializer = SettlementSerializer(settlement, data=data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(api_response("Settlement calculated successfully", True, serializer.data), status=status.HTTP_200_OK)
            
        return Response(api_response("Invalid data", False, serializer.errors), status=status.HTTP_400_BAD_REQUEST)


class InitiateRepairPaymentView(APIView):
    """
    Initiate payment for a completed repair request.
    Options:
    - 'online' (Paystack): Initializes Paystack transaction, returns authorization URL.
    - 'cash_on_delivery': Confirms cash payment to mechanic, debits platform commission from mechanic wallet.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Initiate or Confirm Repair Payment",
        operation_description=(
            "Customer initiates payment for a completed repair.\n"
            "- Option 'online': Initializes Paystack payment and returns authorization URL.\n"
            "- Option 'cash_on_delivery': Confirms cash paid in hand, debits platform commission from mechanic wallet, and marks repair verified.\n"
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['payment_method'],
            properties={
                'payment_method': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=['online', 'cash_on_delivery'],
                    description="Payment method: 'online' (Paystack) or 'cash_on_delivery'"
                ),
                'mobile_callback_url': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description="Optional deep link or callback URL for mobile app redirect after online payment"
                )
            }
        ),
        responses={200: openapi.Schema(type=openapi.TYPE_OBJECT)}
    )
    def post(self, request, repair_id):
        import uuid
        import requests
        from decimal import Decimal
        from django.conf import settings

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=status.HTTP_400_BAD_REQUEST)

        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Only customer can pay
        if repair_request.customer != request.user:
            return Response(
                api_response(message="Only the customer who requested this repair can initiate payment.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )

        # Must be in completed status (mechanic finished work and submitted bill)
        if repair_request.status != "completed":
            if repair_request.status == "verify_completed" and repair_request.payment_status == "paid":
                return Response(
                    api_response(message="This repair request has already been paid and verified.", status=False),
                    status=status.HTTP_400_BAD_REQUEST
                )
            return Response(
                api_response(
                    message=f"Cannot initiate payment for repair in '{repair_request.status}' status. Mechanic must mark job 'completed' first.",
                    status=False
                ),
                status=status.HTTP_400_BAD_REQUEST
            )

        # Actual cost must be set
        if not repair_request.actual_cost or repair_request.actual_cost <= Decimal('0.00'):
            return Response(
                api_response(message="Repair final actual_cost has not been submitted by the mechanic yet.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        payment_method = data.get('payment_method')
        if payment_method not in ['online', 'cash_on_delivery']:
            return Response(
                api_response(message="Invalid payment_method. Must be 'online' or 'cash_on_delivery'.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        # --- OPTION B: Cash on Delivery ---
        if payment_method == 'cash_on_delivery':
            repair_request.complete_payment('cash_on_delivery')

            # Notify mechanic & customer
            if repair_request.mechanic:
                NotificationService.create_notification(
                    user=repair_request.mechanic,
                    title="Cash Payment Confirmed",
                    message=(
                        f"Customer confirmed cash payment of {repair_request.actual_cost} NGN for Repair #{str(repair_request.id)[:8]}. "
                        f"Platform commission of {repair_request.platform_commission} NGN has been debited from your wallet."
                    ),
                    notification_type='success',
                    related_object=repair_request,
                    related_object_type='RepairRequest'
                )

            NotificationService.create_notification(
                user=repair_request.customer,
                title="Repair Completed & Verified",
                message=(
                    f"Cash payment of {repair_request.actual_cost} NGN for Repair #{str(repair_request.id)[:8]} confirmed. "
                    f"Your order is verified and completed. Please rate your mechanic!"
                ),
                notification_type='success',
                related_object=repair_request,
                related_object_type='RepairRequest'
            )

            # Trigger real-time status update
            MechanicNotificationService.repair_status_updated(repair_request)

            return Response(
                api_response(
                    message="Cash payment confirmed successfully. Platform commission deducted from mechanic wallet. Order is now verified.",
                    status=True,
                    data=RepairRequestSerializer(repair_request, context={'request': request}).data
                ),
                status=status.HTTP_200_OK
            )

        # --- OPTION A: Online via Paystack ---
        reference = f"REPAIR_{uuid.uuid4().hex[:8].upper()}_{repair_request.id.hex[:8].upper()}"
        repair_request.payment_method = 'online'
        repair_request.payment_reference = reference
        repair_request.save(update_fields=['payment_method', 'payment_reference'])

        paystack_secret = getattr(settings, 'PAYSTACK_SECRET_KEY', '')
        callback_url = getattr(settings, 'PAYSTACK_CALLBACK_URL', '')

        mobile_callback = data.get('mobile_callback_url')
        if mobile_callback:
            callback_url = mobile_callback.format(
                reference=reference,
                repair_id=str(repair_request.id)
            )

        headers = {
            'Authorization': f'Bearer {paystack_secret}',
            'Content-Type': 'application/json',
        }

        payload = {
            'email': repair_request.customer.email,
            'amount': int(Decimal(str(repair_request.actual_cost)) * 100),  # in kobo
            'reference': reference,
            'callback_url': callback_url,
            'metadata': {
                'repair_request_id': str(repair_request.id),
                'customer_id': str(repair_request.customer.id),
                'mechanic_id': str(repair_request.mechanic.id) if repair_request.mechanic else None,
                'payment_type': 'repair_request',
            }
        }

        try:
            resp = requests.post(
                'https://api.paystack.co/transaction/initialize',
                json=payload,
                headers=headers,
                timeout=15
            )
            resp_data = resp.json()
            if resp.status_code == 200 and resp_data.get('status'):
                return Response(
                    api_response(
                        message="Payment initialized successfully.",
                        status=True,
                        data={
                            'authorization_url': resp_data['data']['authorization_url'],
                            'access_code': resp_data['data']['access_code'],
                            'reference': reference,
                            'amount': float(repair_request.actual_cost),
                            'currency': 'NGN',
                            'repair_request_id': str(repair_request.id),
                        }
                    ),
                    status=status.HTTP_200_OK
                )
            else:
                logger.error(f"Paystack initialization failed for Repair {repair_request.id}: {resp.text}")
                return Response(
                    api_response(
                        message=resp_data.get('message', 'Failed to initialize payment with Paystack.'),
                        status=False
                    ),
                    status=status.HTTP_400_BAD_REQUEST
                )
        except Exception as e:
            logger.exception(f"Error initializing Paystack payment: {e}")
            return Response(
                api_response(message="An error occurred while connecting to payment provider.", status=False),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class VerifyRepairPaymentView(APIView):
    """
    Verify Paystack payment for a repair request after customer completes transaction.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Verify Online Repair Payment",
        operation_description="Verify Paystack online payment for repair request, credit net earnings to mechanic wallet (minus commission), and transition status to 'verify_completed'.",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'reference': openapi.Schema(type=openapi.TYPE_STRING, description="Paystack transaction reference (optional if already stored on repair request)")
            }
        ),
        responses={200: RepairRequestSerializer()}
    )
    def post(self, request, repair_id):
        import requests
        from decimal import Decimal
        from django.conf import settings

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=status.HTTP_400_BAD_REQUEST)

        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Check permissions: customer or mechanic or staff
        if request.user not in [repair_request.customer, repair_request.mechanic] and not request.user.is_staff:
            return Response(
                api_response(message="You do not have permission to verify this repair payment.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )

        # Already paid
        if repair_request.payment_status == 'paid' and repair_request.status == 'verify_completed':
            return Response(
                api_response(
                    message="Payment already verified and completed.",
                    status=True,
                    data=RepairRequestSerializer(repair_request, context={'request': request}).data
                ),
                status=status.HTTP_200_OK
            )

        reference = data.get('reference') or repair_request.payment_reference
        if not reference:
            return Response(
                api_response(message="Payment reference is required to verify payment.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        paystack_secret = getattr(settings, 'PAYSTACK_SECRET_KEY', '')
        headers = {
            'Authorization': f'Bearer {paystack_secret}',
            'Content-Type': 'application/json',
        }

        try:
            resp = requests.get(
                f'https://api.paystack.co/transaction/verify/{reference}',
                headers=headers,
                timeout=15
            )
            resp_data = resp.json()

            if resp.status_code == 200 and resp_data.get('status') and resp_data.get('data', {}).get('status') == 'success':
                txn_data = resp_data['data']
                amount_paid = Decimal(str(txn_data.get('amount', 0))) / Decimal('100')
                expected_amount = Decimal(str(repair_request.actual_cost or 0))

                if amount_paid < expected_amount:
                    return Response(
                        api_response(
                            message=f"Amount paid ({amount_paid} NGN) is less than required repair cost ({expected_amount} NGN).",
                            status=False
                        ),
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Execute completion
                repair_request.complete_payment('online', reference=reference)

                # Send notifications
                if repair_request.mechanic:
                    NotificationService.create_notification(
                        user=repair_request.mechanic,
                        title="Repair Earnings Credited",
                        message=(
                            f"Payment received for Repair #{str(repair_request.id)[:8]}. "
                            f"Net earnings of {repair_request.net_earnings} NGN credited to your wallet "
                            f"(10% commission: {repair_request.platform_commission} NGN)."
                        ),
                        notification_type='success',
                        related_object=repair_request,
                        related_object_type='RepairRequest'
                    )

                NotificationService.create_notification(
                    user=repair_request.customer,
                    title="Repair Payment Confirmed",
                    message=(
                        f"Payment of {repair_request.actual_cost} NGN for Repair #{str(repair_request.id)[:8]} completed successfully. "
                        f"Your order is verified and completed. Please rate your mechanic!"
                    ),
                    notification_type='success',
                    related_object=repair_request,
                    related_object_type='RepairRequest'
                )

                # Real-time WebSocket update
                MechanicNotificationService.repair_status_updated(repair_request)

                return Response(
                    api_response(
                        message="Payment verified successfully. Net earnings credited to mechanic wallet. Repair order completed.",
                        status=True,
                        data=RepairRequestSerializer(repair_request, context={'request': request}).data
                    ),
                    status=status.HTTP_200_OK
                )
            else:
                gateway_msg = resp_data.get('data', {}).get('gateway_response') or resp_data.get('message', 'Payment verification failed.')
                return Response(
                    api_response(message=f"Payment verification failed: {gateway_msg}", status=False),
                    status=status.HTTP_400_BAD_REQUEST
                )
        except Exception as e:
            logger.exception(f"Error verifying Paystack payment: {e}")
            return Response(
                api_response(message="An error occurred while verifying payment with provider.", status=False),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class RateMechanicView(APIView):
    """
    Rate and review the mechanic after repair request is verify_completed.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Rate Mechanic for Repair",
        operation_description="Customer submits rating (1-5) and review comment for the mechanic on a completed repair request.",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=['rating'],
            properties={
                'rating': openapi.Schema(type=openapi.TYPE_INTEGER, minimum=1, maximum=5, description="Rating from 1 to 5 stars"),
                'comment': openapi.Schema(type=openapi.TYPE_STRING, description="Optional feedback / review comment")
            }
        ),
        responses={200: openapi.Schema(type=openapi.TYPE_OBJECT)}
    )
    def post(self, request, repair_id):
        from users.models import MechanicReview
        from users.serializers import MechanicReviewSerializer

        status_, data = incoming_request_checks(request)
        if not status_:
            return Response(api_response(message=data, status=False), status=status.HTTP_400_BAD_REQUEST)

        repair_request = get_object_or_404(RepairRequest, id=repair_id)

        # Only customer can rate
        if repair_request.customer != request.user:
            return Response(
                api_response(message="Only the customer can rate the mechanic for this repair.", status=False),
                status=status.HTTP_403_FORBIDDEN
            )

        if not repair_request.mechanic:
            return Response(
                api_response(message="No mechanic assigned to this repair request.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        if repair_request.status not in ['verify_completed', 'completed']:
            return Response(
                api_response(message="You can only rate the mechanic after the repair job is completed.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        mechanic_profile = getattr(repair_request.mechanic, 'mechanic_profile', None)
        if not mechanic_profile:
            return Response(
                api_response(message="Assigned mechanic does not have a mechanic profile.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        rating = data.get('rating')
        if not rating or not str(rating).isdigit() or int(rating) < 1 or int(rating) > 5:
            return Response(
                api_response(message="Rating must be an integer between 1 and 5.", status=False),
                status=status.HTTP_400_BAD_REQUEST
            )

        comment = data.get('comment', '').strip()

        # Create or update review
        review, created = MechanicReview.objects.update_or_create(
            mechanic=mechanic_profile,
            user=request.user,
            defaults={
                'repair_request': repair_request,
                'rating': int(rating),
                'comment': comment
            }
        )

        # Send notification to mechanic
        customer_name = request.user.get_full_name() or request.user.email
        NotificationService.create_notification(
            user=repair_request.mechanic,
            title="New Review Received",
            message=f"{customer_name} rated you {rating} stars for Repair #{str(repair_request.id)[:8]}: '{comment}'",
            notification_type='info',
            related_object=repair_request,
            related_object_type='RepairRequest'
        )

        return Response(
            api_response(
                message="Mechanic rated successfully.",
                status=True,
                data=MechanicReviewSerializer(review, context={'request': request}).data
            ),
            status=status.HTTP_200_OK if not created else status.HTTP_201_CREATED
        )


