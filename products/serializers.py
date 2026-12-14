from rest_framework import serializers
from .models import (Category, Product, ProductImage,
                     ProductVehicleCompatibility, Order, OrderItem, Cart,
                     CartItem, ProductReview, FollowMerchant, FavoriteProduct,
                     BiddingWindow, Bid, ProductRequest, ProductRequestImage,
                     ProductRequestReply)
from users.serializers import MechanicProfileSerializer, UserSerializer
from django.db.models import Avg


class CategorySerializer(serializers.ModelSerializer):
    sub_categories = serializers.SerializerMethodField(read_only=True)
    parent_category_name = serializers.CharField(
        source='parent_category.name', read_only=True, default=None
    )
    products_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Category
        fields = [
            'id', 'name', 'parent_category', 'parent_category_name',
            'sub_categories', 'description', 'products_count',
            'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']
        extra_kwargs = {
            'parent_category': {'required': False, 'allow_null': True}
        }

    def get_sub_categories(self, obj):
        if obj.parent_category is None:
            return CategorySerializer(
                obj.models.all(), many=True
            ).data
        return []

    def get_products_count(self, obj):
        if hasattr(obj, 'product_count'):
            return obj.product_count
        return obj.products.count()


class ProductVehicleCompatibilitySerializer(serializers.Serializer):
    """Serializer for ProductVehicleCompatibility model with array support"""
    make = serializers.IntegerField()
    model = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True
    )
    notes = serializers.CharField(required=False, allow_blank=True)


class ProductVehicleCompatibilityReadSerializer(serializers.ModelSerializer):
    """Serializer for reading ProductVehicleCompatibility model"""
    make_name = serializers.CharField(source='make.name', read_only=True)
    model_name = serializers.CharField(source='model.name', read_only=True)

    class Meta:
        model = ProductVehicleCompatibility
        fields = [
            'id', 'make', 'model', 'make_name', 'model_name',
            'notes', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'created_at', 'updated_at', 'make_name', 'model_name'
        ]


class ProductImageSerializer(serializers.ModelSerializer):
    # For reading: return absolute HTTPS URL; for writing/updating: accept file upload
    image = serializers.ImageField()

    class Meta:
        model = ProductImage
        fields = ['id', 'image', 'ordering', 'created_at']
        read_only_fields = ['id', 'created_at']

    def to_representation(self, instance):
        """
        Override to return absolute HTTPS URL for image field,
        regardless of request scheme.
        """
        representation = super().to_representation(instance)
        request = self.context.get('request', None)
        image_field = instance.image
        if image_field and hasattr(image_field, 'url'):
            image_url = image_field.url

            def force_https(url):
                if url.startswith("http://"):
                    return "https://" + url[len("http://") :]
                return url

            if request is not None:
                abs_url = request.build_absolute_uri(image_url)
                abs_url = force_https(abs_url)
                representation["image"] = abs_url
            else:
                from django.conf import settings

                image_base_url = getattr(settings, "SITE_DOMAIN", None)
                if image_base_url:
                    abs_url = f"{image_base_url}{image_url}"
                    abs_url = force_https(abs_url)
                    representation["image"] = abs_url
                else:
                    # Might be a relative URL
                    representation["image"] = image_url
        else:
            representation['image'] = None
        return representation


class ProductImageUpdateSerializer(serializers.Serializer):
    image_id = serializers.IntegerField()
    ordering = serializers.IntegerField(required=False)
    image = serializers.ImageField(required=False)


class ProductSerializer(serializers.ModelSerializer):
    images = serializers.SerializerMethodField(read_only=True)
    category = serializers.SerializerMethodField(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), source='category', write_only=True,
    )
    sub_category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), source='category', write_only=True,
    )
    make = serializers.CharField(source='make.name', read_only=True)
    model = serializers.CharField(source='model.name', read_only=True)
    merchant_id = serializers.CharField(source='merchant.id', read_only=True)
    merchant_email = serializers.CharField(
        source='merchant.email', read_only=True)
    vehicle_compatibility = ProductVehicleCompatibilityReadSerializer(
        many=True, read_only=True)
    bidding_window = serializers.SerializerMethodField(read_only=True)

    rating = serializers.SerializerMethodField()
    merchant_rating = serializers.SerializerMethodField()
    purchased_count = serializers.IntegerField(
        source="total_purchased", read_only=True)
    is_in_cart = serializers.BooleanField(read_only=True)
    is_in_favorite_list = serializers.BooleanField(read_only=True)
    vin = serializers.CharField(read_only=True)
    repair_history = serializers.SerializerMethodField()

    DELIVERY_OPTION_CHOICES = [
        ('pickup', 'Pick-up only'),
        ('nationwide', 'Nationwide delivery'),
        ('international', 'International shipping'),
    ]
    availability = serializers.ChoiceField(
        choices=Product.AVAILABILITY_CHOICES,
        error_messages={
            "invalid_choice": "Invalid delivery option. Allowed values are: in_stock, reserved, sold." # noqa
        }
    )
    delivery_option = serializers.ChoiceField(
        choices=DELIVERY_OPTION_CHOICES,
        error_messages={
            "invalid_choice": "Invalid delivery option. Allowed values are: pickup, nationwide, international." # noqa
        }
    )
    fuel_type = serializers.ChoiceField(
        choices=Product.FUEL_TYPE_CHOICES,
        required=False,
        error_messages={
            "invalid_choice": (
                "Invalid fuel type. Allowed values are: " +
                ", ".join([c[0] for c in [
                    ('petrol', 'Petrol'),
                    ('diesel', 'Diesel'),
                    ('electric', 'Electric'),
                    ('hybrid', 'Hybrid'),
                    ('lpg', 'LPG'),
                    ('other', 'Other'),
                ]]) + "."
            )
        }
    )
    condition = serializers.ChoiceField(
        choices=Product.CONDITION_CHOICES,
        required=False,
        error_messages={
            "invalid_choice": (
                "Invalid condition. Allowed values are: " +
                ", ".join([c[0] for c in Product.CONDITION_CHOICES]) + "."
            )
        }
    )
    body_type = serializers.ChoiceField(
        choices=Product.BODY_TYPE_CHOICES,
        required=False,
        error_messages={
            "invalid_choice": (
                "Invalid body type. Allowed values are: " +
                ", ".join([c[0] for c in Product.BODY_TYPE_CHOICES]) + "."
            )
        }
    )
    transmission = serializers.ChoiceField(
        choices=Product.TRANSMISSION_CHOICES,
        required=False,
        error_messages={
            "invalid_choice": (
                "Invalid transmission. Allowed values are: " +
                ", ".join([c[0] for c in Product.TRANSMISSION_CHOICES]) + "."
            )
        }
    )
    mileage_unit = serializers.ChoiceField(
        choices=[
            ('km', 'Kilometers'),
            ('mi', 'Miles'),
        ],
        required=False,
        error_messages={
            "invalid_choice": "Invalid mileage unit. Allowed values are: km, mi." # noqa
        }
    )

    class Meta:
        model = Product
        fields = [
            'id',
            'merchant_id',
            'merchant_email',
            'category',
            'category_id',
            'sub_category_id',
            'name',
            'make',
            'make_id',
            'model',
            'model_id',
            'year',
            'condition',
            'body_type',
            'mileage',
            'mileage_unit',
            'transmission',
            'fuel_type',
            'engine_size',
            'exterior_color',
            'interior_color',
            'number_of_doors',
            'number_of_seats',
            'air_conditioning',
            'leather_seats',
            'navigation_system',
            'bluetooth',
            'parking_sensors',
            'cruise_control',
            'keyless_entry',
            'sunroof',
            'alloy_wheels',
            'description',
            'price',
            'currency',
            'negotiable',
            'discount',
            'availability',
            'stock',
            'is_rental',
            'airbags',
            'abs',
            'traction_control',
            'lane_assist',
            'blind_spot_monitor',
            'delivery_option',
            'images',
            'vehicle_compatibility',
            'created_at',
            'updated_at',
            'rating',
            'merchant_rating',
            'purchased_count',
            'contact_info',
            'is_in_cart',
            'is_in_favorite_list',
            'vin',
            'repair_history',
            'is_active',
            'bidding_window',
            'views_count',
            'unique_views_count',
        ]
        read_only_fields = [
            'id',
            'merchant_id',
            'merchant_email',
            'make',
            'model',
            'images',
            'vehicle_compatibility',
            'created_at',
            'updated_at',
            'make_id',
            'model_id',
            'category',
            'rating',
            'merchant_rating',
            'purchased_count',
            'is_in_cart',
            'is_in_favorite_list',
            'bidding_window',
            'views_count',
            'unique_views_count',
        ]
        ref_name = "ProductsProductSerializer"

    def get_images(self, obj):
        request = self.context.get('request', None)
        images = obj.images.all()
        serializer = ProductImageSerializer(
            images, many=True, context={'request': request}
        )
        return serializer.data

    def get_category(self, obj):
        return CategorySerializer(obj.category).data if obj.category else None

    # def get_merchant(self, obj):
    #     return UserSerializer(obj.merchant).data if obj.merchant else None

    def get_rating(self, obj):
        """Return pre-annotated average rating if available"""
        if hasattr(obj, "avg_rating") and obj.avg_rating is not None:
            return round(obj.avg_rating, 1)
        return None

    def get_merchant_rating(self, obj):
        """Efficiently compute average rating for merchant’s products"""
        merchant = obj.merchant
        if not merchant:
            return None
        avg = (
            ProductReview.objects.filter(product__merchant=merchant)
            .aggregate(avg_rating=Avg("rating"))
            .get("avg_rating")
        )
        return round(avg, 1) if avg else None

    def get_repair_history(self, obj):
        """Fetch repair records from mechanics app using VIN"""
        if not obj.vin:
            return []
        from mechanics.models import RepairRequest
        from mechanics.serializers import RepairRequestListSerializer
        
        repairs = RepairRequest.objects.filter(
            vehicle_vin=obj.vin,
            status='completed'
        ).order_by('-requested_at')
        return RepairRequestListSerializer(repairs, many=True, context={'request': self.context.get('request')}).data

    def get_bidding_window(self, obj):
        """Return bidding window data if one exists for this product."""
        try:
            window = obj.bidding_window
            return BiddingWindowSerializer(window).data
        except BiddingWindow.DoesNotExist:
            return None
        except Exception:
            return None


class ProductCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating products with vehicle compatibility support"""
    vehicle_compatibility = ProductVehicleCompatibilitySerializer(
        many=True, required=False
    )
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), source='category', write_only=True,
    )
    # Subcategory is only required (and visible) when creating a Spare Part product  # noqa
    sub_category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), source='category',
        write_only=True, required=False,
    )

    class Meta:
        model = Product
        fields = [
            'category_id', 'sub_category_id', 'name', 'make', 'make_id',
            'model', 'year', 'condition',
            'body_type', 'mileage', 'mileage_unit', 'transmission',
            'fuel_type', 'engine_size', 'exterior_color', 'interior_color',
            'model', 'model_id',
            'number_of_doors', 'number_of_seats', 'air_conditioning',
            'leather_seats', 'navigation_system', 'bluetooth',
            'parking_sensors', 'cruise_control', 'keyless_entry',
            'sunroof', 'alloy_wheels', 'description', 'price', 'currency',
            'negotiable', 'discount', 'availability', 'stock', 'is_rental',
            'airbags', 'abs', 'traction_control', 'lane_assist',
            'blind_spot_monitor', 'delivery_option', 'vehicle_compatibility',
            'contact_info', 'vin', 'is_active'
        ]

    def validate(self, attrs):
        # Category/Subcategory logic
        category = attrs.get('category_id')
        sub_category = attrs.get('sub_category_id', None)

        contact_info = attrs.get('contact_info', None)
        if contact_info:
            try:
                from ogamechanic.modules.utils import format_phone_number
                attrs['contact_info'] = format_phone_number(contact_info)
            except Exception as e:
                raise serializers.ValidationError({
                    "contact_info": f"Invalid phone number format: {str(e)}"
                })

        # Fetch the real category instance if not passed directly
        if isinstance(category, int):
            from .models import Category
            category = Category.objects.filter(id=category).first()

        # If "Spare Part" (or similar) is chosen as the category, sub_category_id is required  # noqa
        # If "Car" is chosen, sub_category_id is not required and should be null or absent  # noqa
        if category is not None:
            if hasattr(category, 'name'):
                name = category.name.lower()
            else:
                name = str(category).lower()
            if name in ['spare part', 'spare parts']:
                if not sub_category:
                    raise serializers.ValidationError({
                        "sub_category_id": "This field is required when Spare Part is selected as the category."  # noqa
                    })
            elif name in ['car', 'cars']:
                attrs['sub_category'] = None

        # Vehicle compatibility validation
        vehicle_compatibility_data = attrs.get('vehicle_compatibility', [])
        if vehicle_compatibility_data:
            from mechanics.models import VehicleMake
            for idx, compatibility_data in enumerate(vehicle_compatibility_data): # noqa
                make_id = compatibility_data.get('make')
                model_ids = compatibility_data.get('model', [])
                # Validate that make_id exists
                try:
                    make_obj = VehicleMake.objects.get(id=make_id)
                except VehicleMake.DoesNotExist:
                    raise serializers.ValidationError({
                        f"vehicle_compatibility[{idx}].make": f"Vehicle make with ID {make_id} does not exist."  # noqa
                    })
                # If models provided, ensure each model belongs to the make
                if model_ids:
                    for model_id in model_ids:
                        try:
                            model_obj = VehicleMake.objects.get(id=model_id)
                        except VehicleMake.DoesNotExist:
                            raise serializers.ValidationError({
                                f"vehicle_compatibility[{idx}].model": f"Vehicle model with ID {model_id} does not exist."  # noqa
                            })
                        # Model's parent_make_id field must match
                        parent_id = getattr(model_obj, 'parent_make_id', None)
                        if parent_id != make_obj.id:
                            raise serializers.ValidationError({
                                f"vehicle_compatibility[{idx}].model": (
                                    f"Model '{model_obj.name}' (ID {model_id}) does not belong to Make '{make_obj.name}' (ID {make_id})."  # noqa
                                )
                            })

        # Subscription and Product Limit Validation
        request = self.context.get('request')
        if not request:
            return attrs

        user = request.user
        active_role = getattr(user, 'active_role', None)
        active_role_name = getattr(active_role, 'name', None) if active_role else None
        
        if active_role_name in ['merchant', 'vehicle_rental']:
            is_active = attrs.get('is_active', True)
            
            # Only check limit if product is being set to active
            if is_active:
                is_subscribed = False
                
                if active_role_name == 'merchant':
                    from users.models import MerchantProfile
                    try:
                        profile = MerchantProfile.objects.get(user=user)
                        is_subscribed = profile.is_subscribed
                        if is_subscribed and profile.subscription_expires_at:
                            from django.utils import timezone
                            if profile.subscription_expires_at < timezone.now():
                                is_subscribed = False
                    except MerchantProfile.DoesNotExist:
                        is_subscribed = False
                
                elif active_role_name == 'vehicle_rental':
                    from users.models import VehicleRentalProfile
                    try:
                        profile = VehicleRentalProfile.objects.get(user=user)
                        is_subscribed = profile.is_subscribed
                        if is_subscribed and profile.subscription_expires_at:
                            from django.utils import timezone
                            if profile.subscription_expires_at < timezone.now():
                                is_subscribed = False
                    except VehicleRentalProfile.DoesNotExist:
                        is_subscribed = False
                
                if not is_subscribed:
                    # Count current active products for this user
                    active_count = Product.objects.filter(
                        merchant=user, 
                        is_active=True
                    ).exclude(id=self.instance.id if self.instance else None).count()
                    
                    if active_count >= 2:
                        role_label = "merchants" if active_role_name == "merchant" else "vehicle rental operators"
                        raise serializers.ValidationError({
                            "is_active": (
                                f"You have reached the limit of 2 active products for non-subscribed {role_label}. "
                                "Please subscribe for unlimited uploads or deactivate an existing product."
                            )
                        })

        return attrs

    def create(self, validated_data):
        vehicle_compatibility_data = validated_data.pop(
            'vehicle_compatibility', []
        )
        sub_category = validated_data.pop('sub_category', None)
        product = Product.objects.create(**validated_data)
        if sub_category:
            product.sub_category = sub_category
            product.save()

        # Create vehicle compatibility entries
        from mechanics.models import VehicleMake
        for compatibility_data in vehicle_compatibility_data:
            make_id = compatibility_data['make']
            model_ids = compatibility_data.get('model', [])
            notes = compatibility_data.get('notes', '')

            # Defensive: ensure make exists
            try:
                make_obj = VehicleMake.objects.get(id=make_id)
            except VehicleMake.DoesNotExist:
                raise serializers.ValidationError({
                    "vehicle_compatibility": f"Vehicle make with ID {make_id} does not exist."  # noqa
                })

            if not model_ids:
                ProductVehicleCompatibility.objects.create(
                    product=product,
                    make=make_obj,
                    notes=notes
                )
            else:
                for model_id in model_ids:
                    try:
                        model_obj = VehicleMake.objects.get(id=model_id)
                    except VehicleMake.DoesNotExist:
                        raise serializers.ValidationError({
                            "vehicle_compatibility": f"Vehicle model with ID {model_id} does not exist."  # noqa
                        })
                    # Defensive: ensure model belongs to make
                    parent_id = getattr(model_obj, 'parent_make_id', None)
                    if parent_id != make_obj.id:
                        raise serializers.ValidationError({
                            "vehicle_compatibility": (
                                f"Model '{model_obj.name}' (ID {model_id}) does not belong to Make '{make_obj.name}' (ID {make_id})."  # noqa
                            )
                        })
                    ProductVehicleCompatibility.objects.create(
                        product=product,
                        make=make_obj,
                        model=model_obj,
                        notes=notes
                    )
        return product

    def update(self, instance, validated_data):
        vehicle_compatibility_data = validated_data.pop(
            'vehicle_compatibility', None)
        sub_category = validated_data.pop('sub_category', None)

        # Update product fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if sub_category is not None:
            instance.sub_category = sub_category
        instance.save()

        if vehicle_compatibility_data is not None:
            from mechanics.models import VehicleMake
            instance.vehicle_compatibility.all().delete()
            for compatibility_data in vehicle_compatibility_data:
                make_id = compatibility_data['make']
                model_ids = compatibility_data.get('model', [])
                notes = compatibility_data.get('notes', '')

                # Defensive: ensure make exists
                try:
                    make_obj = VehicleMake.objects.get(id=make_id)
                except VehicleMake.DoesNotExist:
                    raise serializers.ValidationError({
                        "vehicle_compatibility": f"Vehicle make with ID {make_id} does not exist."  # noqa
                    })

                if not model_ids:
                    ProductVehicleCompatibility.objects.create(
                        product=instance,
                        make=make_obj,
                        notes=notes
                    )
                else:
                    for model_id in model_ids:
                        try:
                            model_obj = VehicleMake.objects.get(id=model_id)
                        except VehicleMake.DoesNotExist:
                            raise serializers.ValidationError({
                                "vehicle_compatibility": f"Vehicle model with ID {model_id} does not exist." # noqa
                            })
                        # Defensive: ensure model belongs to make
                        parent_id = getattr(model_obj, 'parent_make_id', None)
                        if parent_id != make_obj.id:
                            raise serializers.ValidationError({
                                "vehicle_compatibility": (
                                    f"Model '{model_obj.name}' (ID {model_id}) does not belong to Make '{make_obj.name}' (ID {make_id})."  # noqa
                                )
                            })
                        ProductVehicleCompatibility.objects.create(
                            product=instance,
                            make_id=make_id,
                            model_id=model_id,
                            notes=notes
                        )
        return instance

    # def get_rating(self, obj):
    #     reviews = obj.reviews.all()
    #     if not reviews.exists():
    #         return None
    #     avg = reviews.aggregate(avg_rating=Avg('rating'))['avg_rating']
    #     return round(avg, 1) if avg is not None else None

    # def get_merchant_rating(self, obj):
    #     merchant = obj.merchant
    #     if not merchant:
    #         return None
    #     products = Product.objects.filter(merchant=merchant)
    #     reviews = ProductReview.objects.filter(product__in=products)
    #     if not reviews.exists():
    #         return None
    #     avg = reviews.aggregate(avg_rating=Avg('rating'))['avg_rating']
    #     return round(avg, 1) if avg is not None else None

    # def get_purchased_count(self, obj):
    #     from django.db.models import Sum
    #     return (
    #         OrderItem.objects.filter(
    #             product=obj,
    #             order__status='paid'
    #         ).aggregate(
    #             total_purchased=Sum('quantity')
    #         )['total_purchased'] or 0
    #     )

    # def get_is_in_cart(self, obj):
    #     request = self.context.get('request', None)
    #     if request is None or not hasattr(request, "user") or not request.user.is_authenticated:  # noqa
    #         return False
    #     from .models import CartItem, Cart
    #     try:
    #         cart = Cart.objects.get(user=request.user)
    #     except Cart.DoesNotExist:
    #         return False
    #     return CartItem.objects.filter(cart=cart, product=obj).exists()

    # def get_is_in_favorite_list(self, obj):
    #     request = self.context.get('request', None)
    #     if request is None or not hasattr(request, "user") or not request.user.is_authenticated: # noqa
    #         return False
    #     from .models import FavoriteProduct
    #     return FavoriteProduct.objects.filter(product=obj, user=request.user).exists() # noqa


class HomeResponseSerializer(serializers.Serializer):
    mechanics = MechanicProfileSerializer(many=True)
    best_selling_cars = ProductSerializer(many=True)
    best_selling_spare_parts = ProductSerializer(many=True)


class OrderItemSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    product_id = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.all(),
        source='product',
        write_only=True
    )

    class Meta:
        model = OrderItem
        fields = [
            'id', 'product', 'product_id', 'quantity', 'price'
        ]
        read_only_fields = [
            'id', 'product', 'price'
        ]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True)
    customer = serializers.HiddenField(
        default=serializers.CurrentUserDefault()
    )

    class Meta:
        model = Order
        fields = [
            'id', 'customer', 'status', 'total_amount', 'items',
            'created_at', 'updated_at', 'paid_at', 'cancelled_at',
            'shipped_at'
        ]
        read_only_fields = [
            'id', 'customer', 'status', 'total_amount',
            'created_at', 'updated_at', 'paid_at', 'cancelled_at',
            'shipped_at'
        ]

    # def validate_items(self, value):
    #     if not value:
    #         raise serializers.ValidationError(
    #             'Order must have at least one item.'
    #         )
    #     for item in value:
    #         if item['quantity'] < 1:
    #             raise serializers.ValidationError(
    #                 'Quantity must be at least 1.'
    #             )
    #     return value

    # def create(self, validated_data):
    #     items_data = validated_data.pop('items')
    #     customer = self.context['request'].user
    #     order = Order.objects.create(customer=customer)
    #     total = 0
    #     for item in items_data:
    #         product = item['product']
    #         quantity = item['quantity']
    #         price = product.price
    #         total += price * quantity
    #         OrderItem.objects.create(
    #             order=order,
    #             product=product,
    #             quantity=quantity,
    #             price=price
    #         )
    #     order.total_amount = total
    #     order.save()
    #     return order


class CartItemSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    # product_id = serializers.PrimaryKeyRelatedField(
    #     queryset=Product.objects.all(),
    #     source='product',
    #     write_only=True
    # )

    class Meta:
        model = CartItem
        fields = [
            'id',
            'product',
            # 'product_id',
            'quantity', 'added_at'
        ]
        read_only_fields = [
            'id',
            'product',
            'added_at'
        ]


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)
    total_price = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = [
            'id', 'user', 'items', 'total_price',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'user', 'items', 'total_price',
            'created_at', 'updated_at'
        ]

    def get_total_price(self, obj):
        return sum(
            item.product.price * item.quantity
            for item in obj.items.all()
        )


class ProductReviewSerializer(serializers.ModelSerializer):
    user = serializers.StringRelatedField(read_only=True)
    product_id = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.all(),
        source='product',
        write_only=True
    )

    class Meta:
        model = ProductReview
        fields = [
            'id', 'product', 'product_id', 'user', 'rating',
            'comment', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'user', 'created_at', 'updated_at', 'product'
        ]

    def validate(self, attrs):
        request = self.context.get('request')
        if not request:
            return attrs

        user = request.user
        product = attrs.get('product')
        if (
            self.instance is None and
            ProductReview.objects.filter(user=user, product=product).exists()
        ):
            raise serializers.ValidationError(
                'You have already reviewed this product.'
            )
        return attrs


class FollowMerchantSerializer(serializers.ModelSerializer):
    """Serializer for FollowMerchant model"""
    merchant_id = serializers.UUIDField(write_only=True)

    class Meta:
        model = FollowMerchant
        fields = ['id', 'merchant_id', 'created_at']
        read_only_fields = [
            'id', 'created_at', 'merchant_id'
        ]

    def validate_merchant_id(self, value):
        """Validate that the merchant exists and has merchant role"""
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            merchant = User.objects.get(id=value)
            if not merchant.roles.filter(name='merchant').exists():
                raise serializers.ValidationError(
                    "User is not a merchant."
                )
            return value
        except User.DoesNotExist:
            raise serializers.ValidationError(
                "Merchant not found."
            )


class FavoriteProductSerializer(serializers.ModelSerializer):
    """Serializer for FavoriteProduct model"""
    product_id = serializers.UUIDField(write_only=True)

    class Meta:
        model = FavoriteProduct
        fields = [
            'id',
            'product',
            'product_id',
            'created_at'
        ]
        read_only_fields = ['id', 'created_at', 'product']

    def validate_product_id(self, value):
        """Validate that the product exists"""
        try:
            Product.objects.get(id=value)
            return value  # Return the UUID value, not the product object
        except Product.DoesNotExist:
            raise serializers.ValidationError(
                "Product not found."
            )

    def create(self, validated_data):
        """Create FavoriteProduct with product_id mapped to product field"""
        product_id = validated_data.pop('product_id')
        product = Product.objects.get(id=product_id)
        validated_data['product'] = product
        return super().create(validated_data)


class FollowMerchantListSerializer(serializers.ModelSerializer):
    """Serializer for listing followed merchants"""
    merchant = UserSerializer(read_only=True)
    merchant_profile = serializers.SerializerMethodField()

    class Meta:
        model = FollowMerchant
        fields = ['id', 'merchant', 'merchant_profile', 'created_at']

    def get_merchant_profile(self, obj):
        """Get merchant profile information"""
        from users.serializers import MerchantProfileSerializer
        try:
            profile = obj.merchant.merchant_profile
            return MerchantProfileSerializer(profile).data
        except Exception:
            return None


class FavoriteProductListSerializer(serializers.ModelSerializer):
    """Serializer for listing favorite products"""
    product = ProductSerializer(read_only=True)
    is_in_favorite_list = serializers.SerializerMethodField()

    class Meta:
        model = FavoriteProduct
        fields = ['id', 'product', 'created_at', 'is_in_favorite_list']
        read_only_fields = [
            'is_in_favorite_list',
            'id',
            'product',
            'created_at'
        ]

    def get_is_in_favorite_list(self, obj):
        """
        Returns True if the current user has this product
        in their favorite list, else False.
        """
        request = self.context.get('request', None)
        if request is None or not request.user or not request.user.is_authenticated: # noqa
            return False
        # Import here to avoid circular import
        from .models import FavoriteProduct

        return FavoriteProduct.objects.filter(product=obj).exists()


class BiddingWindowSerializer(serializers.ModelSerializer):
    class Meta:
        model = BiddingWindow
        fields = ['id', 'product', 'start_time', 'duration_days', 'is_closed', 'is_active', 'end_time', 'created_at']
        read_only_fields = ['id', 'is_active', 'end_time', 'created_at']

    def validate_product(self, value):
        if BiddingWindow.objects.filter(product=value).exists():
            raise serializers.ValidationError("This product already has a bidding window.")
        return value


class BidSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source='user.email', read_only=True)
    bidder = serializers.SerializerMethodField(read_only=True)
    is_me = serializers.SerializerMethodField(read_only=True)
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )

    class Meta:
        model = Bid
        fields = [
            'id', 'bidding_window', 'user', 'user_email',
            'bidder', 'is_me', 'amount', 'status',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'user', 'user_email', 'bidder', 'is_me',
            'created_at', 'updated_at'
        ]

    def get_is_me(self, obj):
        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user.is_authenticated:
            return obj.user_id == request.user.id
        return False

    def get_bidder(self, obj):
        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user.is_authenticated:
            if obj.user_id == request.user.id:
                return {"label": "me"}
        return {
            "id": str(obj.user.id),
            "email": obj.user.email,
            "first_name": obj.user.first_name,
            "last_name": obj.user.last_name,
        }

    def validate(self, attrs):
        request = self.context.get('request')
        if request and hasattr(request, 'user'):
            attrs['user'] = request.user

        bidding_window = attrs.get('bidding_window')
        if bidding_window and not bidding_window.is_active:
            raise serializers.ValidationError("This bidding window has closed.")

        # Don't allow merchant to bid on their own product
        if bidding_window and request and hasattr(request, 'user'):
            if bidding_window.product.merchant == request.user:
                raise serializers.ValidationError("Merchants cannot bid on their own products.")

        return attrs


class BidUpdateSerializer(serializers.ModelSerializer):
    """Used by merchants to accept/reject bids."""
    class Meta:
        model = Bid
        fields = ['status']

    def validate_status(self, value):
        if value not in ['accepted', 'rejected']:
            raise serializers.ValidationError("Only 'accepted' or 'rejected' statuses are allowed for updates.")
        return value


class ProductViewerCustomerSerializer(serializers.Serializer):
    """
    Serializes registered customer info who viewed a product.
    """
    id = serializers.UUIDField(source='user.id')
    name = serializers.SerializerMethodField()
    email = serializers.EmailField(source='user.email')
    phone_number = serializers.CharField(source='user.phone_number', default=None)
    profile_picture = serializers.SerializerMethodField()
    view_count = serializers.IntegerField()
    first_viewed_at = serializers.DateTimeField()
    last_viewed_at = serializers.DateTimeField()

    def get_name(self, obj):
        user = obj.user
        if not user:
            return "Anonymous"
        full_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
        return full_name or user.email

    def get_profile_picture(self, obj):
        user = obj.user
        if user and getattr(user, 'profile_picture', None) and hasattr(user.profile_picture, 'url'):
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(user.profile_picture.url)
            return user.profile_picture.url
        return None


class ProductViewersResponseSerializer(serializers.Serializer):
    """
    Response schema for product viewers endpoint.
    """
    product_id = serializers.UUIDField()
    product_name = serializers.CharField()
    total_views = serializers.IntegerField()
    unique_viewers_count = serializers.IntegerField()
    registered_customers_count = serializers.IntegerField()
    guest_viewers_count = serializers.IntegerField()
    limit = serializers.IntegerField()
    offset = serializers.IntegerField()
    total_registered_viewers = serializers.IntegerField()
    viewers = ProductViewerCustomerSerializer(many=True)


def _force_https_url(url):
    if url and url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def _build_abs_image_url(image_field, request=None):
    if not image_field or not hasattr(image_field, 'url'):
        return None
    image_url = image_field.url
    if request is not None:
        return _force_https_url(request.build_absolute_uri(image_url))
    from django.conf import settings
    domain = getattr(settings, "SITE_DOMAIN", None)
    if domain:
        return _force_https_url(f"{domain}{image_url}")
    return image_url


class ProductRequestCreateSerializer(serializers.ModelSerializer):
    """Serializer for buyers creating a new ProductRequest."""
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(),
        source='category',
        required=False,
        allow_null=True,
    )

    class Meta:
        model = ProductRequest
        fields = [
            'title', 'description', 'category_id',
            'vehicle_make', 'vehicle_model', 'vehicle_year', 'vehicle_vin',
            'condition', 'budget_min', 'budget_max', 'location_state',
        ]

    def validate_budget_min(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("budget_min cannot be negative.")
        return value

    def validate_budget_max(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("budget_max cannot be negative.")
        return value

    def validate_vehicle_year(self, value):
        if value is not None and (value < 1900 or value > 2100):
            raise serializers.ValidationError("Enter a valid vehicle year.")
        return value

    def validate_vehicle_vin(self, value):
        if value:
            value = value.strip().upper()
            if len(value) > 17:
                raise serializers.ValidationError("VIN cannot exceed 17 characters.")
        return value

    def validate(self, attrs):
        budget_min = attrs.get('budget_min')
        budget_max = attrs.get('budget_max')
        if budget_min is not None and budget_max is not None and budget_min > budget_max:
            raise serializers.ValidationError({
                "budget_max": "budget_max must be greater than or equal to budget_min."
            })
        return attrs


class ProductRequestReplySerializer(serializers.ModelSerializer):
    """Serializer for a seller's ProductRequestReply with seller & product summary."""
    seller = serializers.SerializerMethodField()
    product = serializers.SerializerMethodField()

    class Meta:
        model = ProductRequestReply
        fields = ['id', 'note', 'created_at', 'seller', 'product']

    def get_seller(self, obj):
        seller = obj.seller
        merchant_profile = getattr(seller, 'merchant_profile', None)
        store_name = (
            merchant_profile.store_name
            if merchant_profile and merchant_profile.store_name
            else (seller.get_full_name() or seller.email)
        )
        avg = (
            ProductReview.objects.filter(product__merchant=seller)
            .aggregate(avg_rating=Avg("rating"))
            .get("avg_rating")
        )
        return {
            "id": str(seller.id),
            "store_name": store_name,
            "rating": round(avg, 1) if avg is not None else None,
        }

    def get_product(self, obj):
        product = obj.product
        request = self.context.get('request')
        images = ProductImageSerializer(
            product.images.all(), many=True, context={'request': request}
        ).data
        category = (
            {"id": product.category.id, "name": product.category.name}
            if product.category else None
        )
        return {
            "id": str(product.id),
            "name": product.name,
            "price": str(product.price),
            "images": images,
            "category": category,
            "stock": product.stock,
        }


class ProductRequestListSerializer(serializers.ModelSerializer):
    """Role-aware list serializer for ProductRequest (omits rival replies)."""
    category = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    replies_count = serializers.SerializerMethodField()
    has_my_reply = serializers.SerializerMethodField()
    requester_name = serializers.SerializerMethodField()

    class Meta:
        model = ProductRequest
        fields = [
            'id', 'title', 'description', 'category',
            'vehicle_make', 'vehicle_model', 'vehicle_year', 'vehicle_vin',
            'condition', 'budget_min', 'budget_max', 'location_state',
            'images', 'status', 'replies_count', 'has_my_reply',
            'requester_name', 'expires_at', 'created_at',
        ]

    def get_category(self, obj):
        if obj.category:
            return {"id": obj.category.id, "name": obj.category.name}
        return None

    def get_images(self, obj):
        request = self.context.get('request')
        urls = []
        for img in obj.images.all():
            url = _build_abs_image_url(img.image, request=request)
            if url:
                urls.append(url)
        if obj.reference_images:
            urls.extend(obj.reference_images)
        return urls

    def get_status(self, obj):
        from django.utils import timezone
        if obj.status == 'open' and obj.expires_at <= timezone.now():
            return 'expired'
        return obj.status

    def get_replies_count(self, obj):
        if hasattr(obj, 'replies_count_val'):
            return obj.replies_count_val
        return obj.replies.count()

    def get_has_my_reply(self, obj):
        if hasattr(obj, 'has_my_reply_val'):
            return bool(obj.has_my_reply_val)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            return False
        return obj.replies.filter(seller=user).exists()

    def get_requester_name(self, obj):
        user = obj.requester
        first = (user.first_name or '').strip()
        last = (user.last_name or '').strip()
        if first and last:
            return f"{first} {last[0]}."
        if first:
            return first
        return user.email.split('@')[0]


class ProductRequestDetailSerializer(ProductRequestListSerializer):
    """
    Detail serializer with strict server-side privacy:
    - Requester sees all replies.
    - Seller sees ONLY their own replies (never rival sellers' replies).
    """
    is_owner = serializers.SerializerMethodField()
    replies = serializers.SerializerMethodField()

    class Meta(ProductRequestListSerializer.Meta):
        fields = ProductRequestListSerializer.Meta.fields + ['is_owner', 'replies']

    def get_is_owner(self, obj):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(user and user.is_authenticated and obj.requester_id == user.id)

    def get_replies(self, obj):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            return []
        base_qs = obj.replies.select_related(
            'seller', 'seller__merchant_profile', 'product', 'product__category'
        ).prefetch_related('product__images').order_by('-created_at')
        if obj.requester_id != user.id:
            base_qs = base_qs.filter(seller=user)
        return ProductRequestReplySerializer(
            base_qs, many=True, context=self.context
        ).data


class ProductRequestReplyCreateSerializer(serializers.Serializer):
    """Input serializer for a seller replying to a ProductRequest."""
    product_id = serializers.UUIDField()
    note = serializers.CharField(required=False, allow_blank=True, default='')


class ProductRequestStatusUpdateSerializer(serializers.Serializer):
    """Input serializer for buyer updating a ProductRequest status."""
    status = serializers.ChoiceField(
        choices=[('fulfilled', 'Fulfilled'), ('closed', 'Closed')]
    )

