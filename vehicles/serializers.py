from rest_framework import serializers
from .models import UserVINReport
from .services import is_valid_vin, normalize_vin


class VINFieldMixin:
    def validate_vin(self, value):
        vin = normalize_vin(value)
        if not is_valid_vin(vin):
            raise serializers.ValidationError(
                'Invalid VIN. Must be 17 alphanumeric characters (excluding I, O, Q).'
            )
        return vin


class VINSearchSerializer(VINFieldMixin, serializers.Serializer):
    vin = serializers.CharField(max_length=17)
    vehicle_title = serializers.CharField(max_length=120, required=False, allow_blank=True)
    make = serializers.CharField(max_length=100, required=False, allow_blank=True)
    model = serializers.CharField(max_length=100, required=False, allow_blank=True)
    year = serializers.IntegerField(required=False, allow_null=True, min_value=1900, max_value=2100)


class VINInitiateSerializer(VINFieldMixin, serializers.Serializer):
    vin = serializers.CharField(max_length=17)


class VINVerifySerializer(VINFieldMixin, serializers.Serializer):
    vin = serializers.CharField(max_length=17)
    reference = serializers.CharField(max_length=100)

    def validate_reference(self, value):
        ref = (value or '').strip()
        if not ref:
            raise serializers.ValidationError('Payment reference is required.')
        return ref


class UserVINReportSerializer(serializers.ModelSerializer):
    paid_report = serializers.JSONField(source='paid_report_snapshot', read_only=True)

    class Meta:
        model = UserVINReport
        fields = [
            'id',
            'vin',
            'vehicle_title',
            'make',
            'model',
            'year',
            'is_paid',
            'amount_paid',
            'paid_at',
            'checked_at',
            'paid_report',
        ]
