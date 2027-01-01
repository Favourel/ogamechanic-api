from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import (
    RepairRequest, TrainingSession, TrainingSessionParticipant,
    VehicleMake, MechanicVehicleExpertise, RepairProblemResolve,
    ServiceType, Settlement, RepairRequestService
)
from users.models import MechanicReview, MechanicProfile
from users.serializers import MechanicProfileSerializer

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    """Basic user serializer for nested representations"""
    class Meta:
        model = User
        fields = ['id', 'email', 'first_name', 'last_name', 'phone_number']
        ref_name = "MechanicsUserSerializer"


class RepairProblemResolveSerializer(serializers.ModelSerializer):
    class Meta:
        model = RepairProblemResolve
        fields = [
            'id', 'description', 'additional_cost', 'status',
            'approved_at', 'rejected_at', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'status', 'approved_at', 'rejected_at', 'created_at', 'updated_at']

    def validate_additional_cost(self, value):
        from decimal import Decimal
        if value is not None and value < Decimal('0.00'):
            raise serializers.ValidationError("Additional cost cannot be negative.")
        return value


import re


ADMIN_DISPATCH_PATTERN = re.compile(
    r"\[Admin Dispatch by ([^\]]+)\](?::\s*(.*))?$"
)


def parse_admin_dispatch_metadata(notes):
    """Extract admin dispatch attribution from RepairRequest.notes."""
    if not notes:
        return {
            "assigned_by_admin": False,
            "assigned_by_admin_name": None,
            "admin_dispatch_note": None,
        }
    for line in reversed(str(notes).splitlines()):
        match = ADMIN_DISPATCH_PATTERN.search(line.strip())
        if match:
            actor = match.group(1).strip()
            note_val = (match.group(2) or "").strip() or None
            return {
                "assigned_by_admin": True,
                "assigned_by_admin_name": actor,
                "admin_dispatch_note": note_val,
            }
    return {
        "assigned_by_admin": False,
        "assigned_by_admin_name": None,
        "admin_dispatch_note": None,
    }


class RepairRequestSerializer(serializers.ModelSerializer):
    customer = UserSerializer(read_only=True)
    mechanic = UserSerializer(read_only=True)
    mechanic_id = serializers.UUIDField(
        write_only=True, required=False, allow_null=True)
    notified_mechanics = UserSerializer(many=True, read_only=True)
    problem_resolutions = RepairProblemResolveSerializer(many=True, required=False)
    service_categories = serializers.PrimaryKeyRelatedField(
        many=True, queryset=ServiceType.objects.all(), required=False
    )
    can_accept = serializers.SerializerMethodField()
    max_allowed_cost = serializers.SerializerMethodField()
    approved_resolutions_cost = serializers.SerializerMethodField()
    assigned_by_admin = serializers.SerializerMethodField()
    assigned_by_admin_name = serializers.SerializerMethodField()
    admin_dispatch_note = serializers.SerializerMethodField()

    class Meta:
        model = RepairRequest
        fields = [
            'id', 'customer', 'mechanic', 'mechanic_id',
            'service_categories', 'service_type',
            'vehicle_make',
            'vehicle_model', 'vehicle_year',
            'vehicle_registration',
            'vehicle_vin',
            'problem_description',
            'problem_resolutions',
            'estimated_cost', 'initial_estimated_cost',
            'max_allowed_cost', 'approved_resolutions_cost',
            'service_address', 'service_latitude',
            'service_longitude', 'schedule', 'preferred_date', 'preferred_time_slot',
            'status',
            'priority',
            'requested_at', 'accepted_at',
            'started_at', 'completed_at', 'cancelled_at',
            'rejected_at',
            'arrived_at',
            'in_transit_at',
            'in_progress_at',
            'user_vehicle',
            'created_at',
            'updated_at',
            'verify_completed_at',
            'notes',
            'cancellation_reason', 'actual_cost', 'is_active',
            'can_be_cancelled', 'notified_mechanics', 'can_accept', 'otp_code',
            'is_otp_verified',
            'payment_method',
            'payment_status',
            'payment_reference',
            'paid_at',
            'platform_commission',
            'net_earnings',
            'assigned_by_admin',
            'assigned_by_admin_name',
            'admin_dispatch_note',
        ]
        read_only_fields = [
            'id', 'customer', 'mechanic',
            'initial_estimated_cost',
            'max_allowed_cost',
            'approved_resolutions_cost',
            'requested_at',
            'accepted_at',
            'started_at',
            'completed_at',
            'cancelled_at',
            'rejected_at',
            'arrived_at',
            'in_transit_at',
            'in_progress_at',
            'created_at',
            'updated_at',
            'verify_completed_at',
            'is_active',
            'can_be_cancelled', 'notified_mechanics', 'can_accept',
            'is_otp_verified',
            'paid_at',
            'platform_commission',
            'net_earnings',
            'payment_reference',
            'assigned_by_admin',
            'assigned_by_admin_name',
            'admin_dispatch_note',
        ]

    def get_assigned_by_admin(self, obj):
        return parse_admin_dispatch_metadata(obj.notes)["assigned_by_admin"]

    def get_assigned_by_admin_name(self, obj):
        return parse_admin_dispatch_metadata(obj.notes)["assigned_by_admin_name"]

    def get_admin_dispatch_note(self, obj):
        return parse_admin_dispatch_metadata(obj.notes)["admin_dispatch_note"]

    def get_can_accept(self, obj):
        """Check if current user (mechanic) can accept this request"""
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            if request.user.roles.filter(name="mechanic").exists():
                return obj.can_mechanic_accept(request.user)
        return False

    def get_max_allowed_cost(self, obj):
        return obj.get_max_allowed_cost()

    def get_approved_resolutions_cost(self, obj):
        return obj.get_total_approved_resolutions_cost()

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        request = self.context.get('request')
        user = getattr(request, 'user', None) if request else None
        if not user:
            user = self.context.get('user')

        # Only reveal OTP if the authenticated user is the customer
        if not (user and getattr(user, 'is_authenticated', False) and instance.customer_id == getattr(user, 'id', None)):
            ret.pop('otp_code', None)
        return ret

    def validate_mechanic_id(self, value):
        if value is not None and not User.objects.filter(id=value).exists():
            raise serializers.ValidationError(
                "Mechanic with this ID does not exist.")
        return value

    def validate(self, attrs):
        from decimal import Decimal
        from django.conf import settings

        is_update = self.instance is not None

        # 1. Service validation
        if not is_update or ('service_categories' in attrs or 'service_type' in attrs):
            service_categories = attrs.get('service_categories')
            service_type = attrs.get('service_type')
            if is_update:
                if 'service_categories' not in attrs:
                    service_categories = self.instance.service_categories.exists()
                if 'service_type' not in attrs:
                    service_type = self.instance.service_type

            if not service_categories and not service_type:
                raise serializers.ValidationError(
                    "Either 'service_categories' (IDs) or 'service_type' (name) must be provided."
                )

        # 2. Cost and Variance Threshold Validation
        if is_update:
            new_status = attrs.get('status')
            new_cost = attrs.get('actual_cost')
            target_cost = new_cost if new_cost is not None else self.instance.actual_cost

            # If transitioning to completed, actual_cost is strictly required and must be > 0
            if new_status == 'completed':
                if target_cost is None or target_cost <= Decimal('0.00'):
                    raise serializers.ValidationError({
                        "actual_cost": "Actual cost must be specified and greater than 0 when completing a repair."
                    })

            # If actual_cost is being set/updated
            if new_cost is not None:
                if new_cost <= Decimal('0.00'):
                    raise serializers.ValidationError({
                        "actual_cost": "Actual cost must be greater than 0."
                    })

                # Validate variance threshold against estimated_cost
                est_cost = self.instance.estimated_cost
                if est_cost and est_cost > Decimal('0.00'):
                    max_allowed = self.instance.get_max_allowed_cost()
                    if max_allowed is not None and new_cost > max_allowed:
                        variance_pct = getattr(settings, 'REPAIR_COST_MAX_VARIANCE_PERCENTAGE', 30)
                        pending_resolutions = self.instance.problem_resolutions.filter(
                            status='pending', additional_cost__gt=Decimal('0.00')
                        )
                        if pending_resolutions.exists():
                            msg = (
                                f"Actual cost ({new_cost} NGN) exceeds the maximum allowed estimate of "
                                f"{max_allowed} NGN (+{variance_pct}% variance threshold). "
                                f"There are itemized add-on problem resolutions waiting for customer approval."
                            )
                        else:
                            msg = (
                                f"Actual cost ({new_cost} NGN) exceeds the maximum allowed estimate of "
                                f"{max_allowed} NGN (+{variance_pct}% variance threshold). "
                                f"Please submit an itemized problem resolution for customer approval before completing the repair at this price."
                            )
                        raise serializers.ValidationError({"actual_cost": msg})

        return attrs

    def create(self, validated_data):
        from django.db import transaction
        
        # The authenticated user is always the customer
        request = self.context.get('request')
        if not request or not hasattr(request, 'user') or not request.user.is_authenticated:
            raise serializers.ValidationError(
                "Authenticated user required to create a repair request."
            )

        customer = request.user
        service_categories = validated_data.pop('service_categories', [])
        mechanic_id = validated_data.pop('mechanic_id', None)
        
        mechanic = None
        if mechanic_id:
            try:
                mechanic = User.objects.get(id=mechanic_id)
            except User.DoesNotExist:
                raise serializers.ValidationError({"mechanic_id": "Mechanic not found."})

        validated_data['customer'] = customer
        if mechanic:
            validated_data['mechanic'] = mechanic

        # Auto-fill vehicle details from user_vehicle or last repair request
        user_vehicle = validated_data.get('user_vehicle')
        if user_vehicle:
            # If user_vehicle is provided, populate missing fields
            if not validated_data.get('vehicle_make'):
                validated_data['vehicle_make'] = user_vehicle.make or ""
            if not validated_data.get('vehicle_model'):
                validated_data['vehicle_model'] = user_vehicle.model or ""
            if not validated_data.get('vehicle_year'):
                validated_data['vehicle_year'] = user_vehicle.year
            if not validated_data.get('vehicle_vin'):
                validated_data['vehicle_vin'] = user_vehicle.vin
            if not validated_data.get('vehicle_registration'):
                validated_data['vehicle_registration'] = user_vehicle.license_plate or ""
        elif not any([validated_data.get('vehicle_make'), validated_data.get('vehicle_model'), validated_data.get('vehicle_vin')]):
            # If no vehicle info provided, try to fetch the last repair request by this user
            last_request = RepairRequest.objects.filter(customer=customer).order_by('-requested_at').first()
            if last_request:
                validated_data['vehicle_make'] = last_request.vehicle_make or ""
                validated_data['vehicle_model'] = last_request.vehicle_model or ""
                validated_data['vehicle_year'] = last_request.vehicle_year
                validated_data['vehicle_vin'] = last_request.vehicle_vin
                validated_data['vehicle_registration'] = last_request.vehicle_registration or ""
                if not validated_data.get('user_vehicle'):
                    validated_data['user_vehicle'] = last_request.user_vehicle

        # Automatically calculate estimated_cost as the sum of base_price of all selected services
        # if estimated_cost was not explicitly provided by the user.
        if not validated_data.get('estimated_cost') and service_categories:
            total_base_price = sum(service.base_price for service in service_categories)
            validated_data['estimated_cost'] = total_base_price

        # Populate service_type charfield for easy reference and notification
        if service_categories and not validated_data.get('service_type'):
            validated_data['service_type'] = ", ".join([s.name for s in service_categories[:3]])
            if len(service_categories) > 3:
                validated_data['service_type'] += "..."

        with transaction.atomic():
            # Create the RepairRequest
            repair_request = RepairRequest.objects.create(**validated_data)
            
            # Create the many-to-many relationships through the through model
            repair_request_services = [
                RepairRequestService(repair_request=repair_request, service_type=service)
                for service in service_categories
            ]
            RepairRequestService.objects.bulk_create(repair_request_services)

        return repair_request

    def update(self, instance, validated_data):
        # Optionally support updating mechanic if mechanic_id provided (write_only) # noqa
        mechanic_id = validated_data.pop('mechanic_id', None)
        if mechanic_id is not None:
            try:
                mechanic = User.objects.get(id=mechanic_id)
                instance.mechanic = mechanic
            except User.DoesNotExist:
                raise serializers.ValidationError(
                    {"mechanic_id": "Mechanic not found."})

        resolutions_data = validated_data.pop('problem_resolutions', None)
        service_categories = validated_data.pop('service_categories', None)

        # Remove otp_code from validated_data to prevent manual overwriting via generic updates
        validated_data.pop('otp_code', None)

        # Handle normal update for other fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # Handle service_categories if provided
        if service_categories is not None:
            from django.db import transaction
            with transaction.atomic():
                # Clear existing relationships
                RepairRequestService.objects.filter(repair_request=instance).delete()
                
                # Create new relationships
                repair_request_services = [
                    RepairRequestService(repair_request=instance, service_type=service)
                    for service in service_categories
                ]
                RepairRequestService.objects.bulk_create(repair_request_services)

                # Update the service_type summary field
                if service_categories:
                    instance.service_type = ", ".join([s.name for s in service_categories[:3]])
                    if len(service_categories) > 3:
                        instance.service_type += "..."
                else:
                    instance.service_type = ""
                instance.save()

        # Handle problem_resolutions if provided
        if resolutions_data is not None:
            from decimal import Decimal
            # Delete pending resolutions, keeping approved ones intact
            instance.problem_resolutions.filter(status='pending').delete()
            for res_data in resolutions_data:
                cost = res_data.get('additional_cost') or Decimal('0.00')
                status = 'approved' if cost <= Decimal('0.00') else 'pending'
                RepairProblemResolve.objects.create(repair_request=instance, status=status, **res_data)

        return instance


class RepairRequestListSerializer(serializers.ModelSerializer):
    customer = UserSerializer(read_only=True)
    mechanic = UserSerializer(read_only=True)
    is_active = serializers.ReadOnlyField()
    can_be_cancelled = serializers.ReadOnlyField()
    problem_resolutions = RepairProblemResolveSerializer(many=True, read_only=True)
    notified_mechanics = UserSerializer(many=True, read_only=True)
    service_categories = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    max_allowed_cost = serializers.SerializerMethodField()
    approved_resolutions_cost = serializers.SerializerMethodField()
    assigned_by_admin = serializers.SerializerMethodField()
    assigned_by_admin_name = serializers.SerializerMethodField()
    admin_dispatch_note = serializers.SerializerMethodField()

    class Meta:
        model = RepairRequest
        fields = [
            'id',
            'customer',
            'mechanic',
            'notified_mechanics',
            'service_categories',
            'service_type',
            'vehicle_make',
            'vehicle_model',
            'vehicle_year',
            'vehicle_registration',
            'vehicle_vin',
            'problem_description',
            'problem_resolutions',
            'estimated_cost',
            'initial_estimated_cost',
            'max_allowed_cost',
            'approved_resolutions_cost',
            'service_address',
            'service_latitude',
            'service_longitude',
            'schedule',
            'preferred_date',
            'preferred_time_slot',
            'status',
            'priority',
            'requested_at',
            'accepted_at',
            'started_at',
            'completed_at',
            'cancelled_at',
            'verify_completed_at',
            'notes',
            'cancellation_reason',
            'actual_cost',
            'is_active',
            'can_be_cancelled',
            'otp_code',
            'is_otp_verified',
            'user_vehicle',
            'payment_method',
            'payment_status',
            'payment_reference',
            'paid_at',
            'platform_commission',
            'net_earnings',
            'assigned_by_admin',
            'assigned_by_admin_name',
            'admin_dispatch_note',
        ]

    def get_assigned_by_admin(self, obj):
        return parse_admin_dispatch_metadata(obj.notes)["assigned_by_admin"]

    def get_assigned_by_admin_name(self, obj):
        return parse_admin_dispatch_metadata(obj.notes)["assigned_by_admin_name"]

    def get_admin_dispatch_note(self, obj):
        return parse_admin_dispatch_metadata(obj.notes)["admin_dispatch_note"]

    def get_max_allowed_cost(self, obj):
        return obj.get_max_allowed_cost()

    def get_approved_resolutions_cost(self, obj):
        return obj.get_total_approved_resolutions_cost()

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        request = self.context.get('request')
        # Only reveal OTP if the authenticated user is the customer
        if not (request and request.user.is_authenticated and instance.customer_id == request.user.id):
            ret.pop('otp_code', None)
        return ret


class RepairRequestStatusUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = RepairRequest
        fields = [
            'status', 'notes', 'actual_cost', 
            'cancellation_reason',]


class TrainingSessionSerializer(serializers.ModelSerializer):
    instructor = UserSerializer(read_only=True)
    instructor_id = serializers.UUIDField(write_only=True, required=True)
    current_participants_count = serializers.ReadOnlyField()
    is_registration_open = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()
    available_spots = serializers.ReadOnlyField()

    class Meta:
        model = TrainingSession
        fields = [
            'id', 'title', 'description', 'session_type', 'instructor',
            'instructor_id', 'max_participants', 'start_date', 'end_date',
            'start_time', 'end_time', 'venue', 'venue_address',
            'venue_latitude', 'venue_longitude', 'cost', 'is_free',
            'registration_deadline', 'status', 'created_at', 'updated_at',
            'materials_provided', 'prerequisites', 'certificate_offered',
            'current_participants_count', 'is_registration_open',
            'is_full', 'available_spots'
        ]
        read_only_fields = [
            'id', 'instructor', 'created_at', 'updated_at',
            'current_participants_count', 'is_registration_open',
            'is_full', 'available_spots'
        ]

    def create(self, validated_data):
        instructor_id = validated_data.pop('instructor_id')
        validated_data['instructor_id'] = instructor_id
        return super().create(validated_data)


class TrainingSessionListSerializer(serializers.ModelSerializer):
    instructor = UserSerializer(read_only=True)
    current_participants_count = serializers.ReadOnlyField()
    is_registration_open = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()
    available_spots = serializers.ReadOnlyField()

    class Meta:
        model = TrainingSession
        fields = [
            'id', 'title', 'session_type', 'instructor', 'start_date',
            'end_date', 'start_time', 'end_time', 'venue', 'cost',
            'is_free', 'status', 'current_participants_count',
            'is_registration_open', 'is_full', 'available_spots'
        ]


class TrainingSessionParticipantSerializer(serializers.ModelSerializer):
    participant = UserSerializer(read_only=True)
    session = TrainingSessionListSerializer(read_only=True)
    participant_id = serializers.UUIDField(write_only=True, required=True)
    session_id = serializers.UUIDField(write_only=True, required=True)

    class Meta:
        model = TrainingSessionParticipant
        fields = [
            'id', 'participant', 'session', 'participant_id', 'session_id',
            'status', 'payment_status', 'payment_amount', 'registered_at',
            'attended_at', 'completed_at', 'certificate_issued',
            'certificate_issued_at', 'rating', 'feedback'
        ]
        read_only_fields = [
            'id', 'participant', 'session', 'registered_at', 'attended_at',
            'completed_at', 'certificate_issued', 'certificate_issued_at'
        ]

    def create(self, validated_data):
        participant_id = validated_data.pop('participant_id')
        session_id = validated_data.pop('session_id')

        validated_data['participant_id'] = participant_id
        validated_data['session_id'] = session_id

        return super().create(validated_data)


class TrainingSessionParticipantListSerializer(serializers.ModelSerializer):
    participant = UserSerializer(read_only=True)
    session = TrainingSessionListSerializer(read_only=True)

    class Meta:
        model = TrainingSessionParticipant
        fields = [
            'id', 'participant', 'session', 'status', 'payment_status',
            'registered_at', 'certificate_issued', 'rating'
        ]


class MechanicReviewSerializer(serializers.ModelSerializer):
    mechanic = MechanicProfileSerializer(read_only=True)
    mechanic_id = serializers.IntegerField(source="mechanic.id", read_only=True)
    request_id = serializers.UUIDField(
        source="repair_request.id", read_only=True, allow_null=True
    )
    user = UserSerializer(read_only=True)

    class Meta:
        model = MechanicReview
        fields = [
            'id', 'mechanic_id', 'request_id', 'mechanic', 'user',
            'rating', 'comment', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'mechanic_id', 'request_id', 'mechanic', 'user',
            'created_at', 'updated_at'
        ]  # noqa
        ref_name = (
            "MechanicsMechanicReviewSerializer"
        )


class VehicleMakeSerializer(serializers.ModelSerializer):
    """Serializer for VehicleMake model"""
    # models = serializers.StringRelatedField(many=True, read_only=True)
    models = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = VehicleMake
        fields = [
            "id", "name", "parent_make", "description",
            "is_active", "models"
        ]

    def get_models(self, obj):
        if obj.parent_make is None:
            return VehicleMakeSerializer(
                obj.models.filter(is_active=True), many=True
            ).data
        return []


class MechanicVehicleExpertiseSerializer(serializers.ModelSerializer):
    """Serializer for MechanicVehicleExpertise model for mechanics (Output)"""
    vehicle_make = VehicleMakeSerializer(read_only=True)
    mechanic = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = MechanicVehicleExpertise
        fields = [
            'id', 'mechanic', 'vehicle_make', 'years_of_experience',
            'certification_level', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'mechanic', 'created_at', 'updated_at']


class MechanicVehicleExpertiseCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating/updating MechanicVehicleExpertise (Input)"""
    vehicle_make_id = serializers.PrimaryKeyRelatedField(
        queryset=VehicleMake.objects.all(),
        source='vehicle_make',
        write_only=True,
        required=True
    )

    class Meta:
        model = MechanicVehicleExpertise
        fields = ['vehicle_make_id', 'years_of_experience', 'certification_level']
        extra_kwargs = {
            'vehicle_make_id': {'required': True}
        }


class AdminMechanicVehicleExpertiseSerializer(serializers.ModelSerializer):
    """Serializer for MechanicVehicleExpertise model for admins (Output)"""
    vehicle_make = VehicleMakeSerializer(read_only=True)
    mechanic = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = MechanicVehicleExpertise
        fields = [
            'id', 'mechanic', 'vehicle_make', 'years_of_experience',
            'certification_level', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'mechanic', 'created_at', 'updated_at']


class AdminMechanicVehicleExpertiseCreateSerializer(serializers.ModelSerializer):
    """Serializer for admins to create/update MechanicVehicleExpertise (Input)"""
    vehicle_make_id = serializers.PrimaryKeyRelatedField(
        queryset=VehicleMake.objects.all(),
        source='vehicle_make',
        write_only=True,
        required=True
    )
    mechanic = serializers.PrimaryKeyRelatedField(
        queryset=MechanicProfile.objects.all(), required=True
    )

    class Meta:
        model = MechanicVehicleExpertise
        fields = ['mechanic', 'vehicle_make_id', 'years_of_experience', 'certification_level']


class ServiceTypeSerializer(serializers.ModelSerializer):
    vehicle_make_name = serializers.CharField(source='vehicle_make.name', read_only=True)
    vehicle_model_name = serializers.CharField(source='vehicle_model.name', read_only=True)

    class Meta:
        model = ServiceType
        fields = '__all__'


class SettlementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Settlement
        fields = '__all__'
        read_only_fields = ['id', 'total_payable', 'created_at', 'updated_at']

