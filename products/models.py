import uuid
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    parent_category = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='models',
        help_text="If this is a sub-category, select its name. Leave blank for namess." # noqa
    )
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ['name', 'parent_category']
        ordering = ['name']
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return self.name


class Product(models.Model):
    # Use uuid.uuid7 if available, else fallback to uuid4
    try:
        id = models.UUIDField(
            primary_key=True,
            default=uuid.uuid7,
            editable=False
        )
    except AttributeError:
        id = models.UUIDField(
            primary_key=True,
            default=uuid.uuid4,
            editable=False
        )

    merchant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='products'
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='products',
        null=True,
        blank=True
    )

    # Car Name / Listing Name
    name = models.CharField(
        max_length=255,
        help_text="Short descriptive name, e.g., '2019 Toyota Corolla LE'"
    )

    # Make, Model, Year
    from mechanics.models import VehicleMake

    make = models.ForeignKey(
        VehicleMake,
        on_delete=models.PROTECT,
        help_text="Car manufacturer, e.g., Toyota, Honda",
        null=True,
        blank=True,
        related_name="products_by_make"
    )
    model = models.ForeignKey(
        VehicleMake,
        on_delete=models.PROTECT,
        help_text="Car model, e.g., Camry, Civic",
        null=True,
        blank=True,
        related_name="products_by_model"
    )
    year = models.PositiveIntegerField(
        help_text="Year of manufacture, e.g., 2019",
        null=True,
        blank=True,
    )

    # VIN (Vehicle Identification Number)
    vin = models.CharField(
        max_length=17,
        blank=True,
        null=True,
        unique=True,
        help_text="Vehicle Identification Number (VIN)"
    )

    # Condition
    CONDITION_CHOICES = [
        ('new', 'New'),
        ('used', 'Used'),
        ('certified', 'Certified Pre-owned'),
        ('other', 'Other'),
    ]
    condition = models.CharField(
        max_length=16,
        choices=CONDITION_CHOICES,
        default='other'
    )

    # Body Type
    BODY_TYPE_CHOICES = [
        ('sedan', 'Sedan'),
        ('suv', 'SUV'),
        ('hatchback', 'Hatchback'),
        ('coupe', 'Coupe'),
        ('truck', 'Truck'),
        ('van', 'Van'),
        ('convertible', 'Convertible'),
        ('wagon', 'Wagon'),
        ('other', 'Other'),
    ]
    body_type = models.CharField(
        max_length=16,
        choices=BODY_TYPE_CHOICES,
        null=True,
        blank=True,
    )

    # Mileage / Odometer
    mileage = models.PositiveIntegerField(
        help_text="Mileage/Odometer reading",
        null=True,
        blank=True,
    )
    MILEAGE_UNIT_CHOICES = [
        ('km', 'Kilometers'),
        ('mi', 'Miles'),
    ]
    mileage_unit = models.CharField(
        max_length=2,
        choices=MILEAGE_UNIT_CHOICES,
        null=True,
        blank=True,
    )

    # Transmission
    TRANSMISSION_CHOICES = [
        ('automatic', 'Automatic'),
        ('manual', 'Manual'),
        ('cvt', 'CVT'),
        ('semi-automatic', 'Semi-automatic'),
        ('other', 'Other'),
    ]
    transmission = models.CharField(
        max_length=16,
        choices=TRANSMISSION_CHOICES,
        null=True,
        blank=True,
    )

    # Fuel Type
    FUEL_TYPE_CHOICES = [
        ('petrol', 'Petrol'),
        ('diesel', 'Diesel'),
        ('electric', 'Electric'),
        ('hybrid', 'Hybrid'),
        ('lpg', 'LPG'),
        ('other', 'Other'),
    ]
    fuel_type = models.CharField(
        max_length=16,
        choices=FUEL_TYPE_CHOICES,
        null=True,
        blank=True,
    )

    # Engine Size / Power
    engine_size = models.CharField(
        max_length=32,
        help_text="e.g., 2.0L, 150hp",
        null=True,
        blank=True,
    )

    # Color (Exterior & Interior)
    exterior_color = models.CharField(
        max_length=32,
        help_text="Exterior color",
        null=True,
        blank=True,
    )
    interior_color = models.CharField(
        max_length=32,
        help_text="Interior color",
        null=True,
        blank=True,
    )

    # Number of Doors & Seats
    number_of_doors = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )
    number_of_seats = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )

    # Features (Dropdowns/Booleans)
    air_conditioning = models.BooleanField(
        default=False,
        help_text="Air Conditioning / Climate Control"
    )
    leather_seats = models.BooleanField(
        default=False,
        help_text="Leather Seats"
    )
    navigation_system = models.BooleanField(
        default=False,
        help_text="Navigation / Infotainment System"
    )
    bluetooth = models.BooleanField(
        default=False,
        help_text="Bluetooth / AUX / USB"
    )
    parking_sensors = models.BooleanField(
        default=False,
        help_text="Parking Sensors / Reverse Camera"
    )
    cruise_control = models.BooleanField(
        default=False,
        help_text="Cruise Control"
    )
    keyless_entry = models.BooleanField(
        default=False,
        help_text="Keyless Entry / Push Start"
    )
    sunroof = models.BooleanField(
        default=False,
        help_text="Sunroof / Panoramic Roof"
    )
    alloy_wheels = models.BooleanField(
        default=False,
        help_text="Alloy Wheels"
    )
    airbags = models.BooleanField(
        default=False,
        help_text="Airbags"
    )
    abs = models.BooleanField(
        default=False,
        help_text="Anti-lock Braking System (ABS)"
    )
    traction_control = models.BooleanField(
        default=False,
        help_text="Traction Control"
    )
    lane_assist = models.BooleanField(
        default=False,
        help_text="Lane Assist"
    )
    blind_spot_monitor = models.BooleanField(
        default=False,
        help_text="Blind Spot Monitor"
    )
    # safety_features = models.TextField(
    #     blank=True,
    #     help_text="Comma-separated list of safety features (e.g., Airbags, ABS, Traction Control, Lane Assist, Blind Spot Monitor, etc.)" # noqa
    # )

    # Description
    description = models.TextField(blank=True)

    # Pricing & Availability
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )
    currency = models.CharField(
        max_length=8,
        default='NGN',
        help_text="Currency code, e.g., NGN, USD"
    )
    negotiable = models.BooleanField(
        default=False,
        help_text="Is the price negotiable?"
    )
    discount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Discount amount, if any"
    )
    AVAILABILITY_CHOICES = [
        ('in_stock', 'In stock'),
        ('reserved', 'Reserved'),
        ('sold', 'Sold'),
    ]
    availability = models.CharField(
        max_length=16,
        choices=AVAILABILITY_CHOICES,
        default='in_stock'
    )

    # Stock (for multiple units, e.g., fleet sales)
    stock = models.PositiveIntegerField(default=1)

    # Rental Option (if applicable)
    is_rental = models.BooleanField(default=False)

    # Pick-up / Delivery Option
    DELIVERY_OPTION_CHOICES = [
        ('pickup', 'Pick-up only'),
        ('nationwide', 'Nationwide delivery'),
        ('international', 'International shipping'),
    ]
    delivery_option = models.CharField(
        max_length=16,
        choices=DELIVERY_OPTION_CHOICES,
        default='pickup'
    )
    contact_info = models.CharField(
        max_length=50,
        null=True,
        blank=True,)
    
    is_active = models.BooleanField(
        default=True,
        help_text="Whether the product is currently visible to customers"
    )

    views_count = models.PositiveIntegerField(
        default=0,
        help_text="Total number of views this product has received"
    )
    unique_views_count = models.PositiveIntegerField(
        default=0,
        help_text="Total number of unique viewers for this product"
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['merchant']),
            models.Index(fields=['name']),
            models.Index(fields=['make']),
            models.Index(fields=['model']),
            models.Index(fields=['year']),
            models.Index(fields=['condition']),
            models.Index(fields=['body_type']),
            models.Index(fields=['price']),
            models.Index(fields=['availability']),
            models.Index(fields=['is_rental']),
            models.Index(fields=['stock']),
            models.Index(fields=['contact_info']),
            models.Index(fields=['views_count']),
            models.Index(fields=['created_at']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.year} {self.make} {self.model}) by {self.merchant.email}" # noqa

    def clean(self):
        if self.model and self.make:
            if self.model.parent_make_id != self.make.id:
                raise ValidationError("Selected model does not belong to the selected make.") # noqa


class ProductVehicleCompatibility(models.Model):
    """
    Model to track which vehicle makes/models a product (especially spare parts) # noqa
    is compatible with. This allows spare parts to be compatible with multiple # noqa
    vehicle makes and models.
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='vehicle_compatibility'
    )
    make = models.ForeignKey(
        'mechanics.VehicleMake',
        on_delete=models.CASCADE,
        related_name='compatible_products_by_make',
        help_text="Vehicle make this product is compatible with"
    )
    model = models.ForeignKey(
        'mechanics.VehicleMake',
        on_delete=models.CASCADE,
        related_name='compatible_products_by_model',
        null=True,
        blank=True,
        help_text="Specific vehicle model (optional). If not specified, "
                  "compatible with all models of the make."
    )
    # year_from = models.PositiveIntegerField(
    #     null=True,
    #     blank=True,
    #     help_text="Starting year of compatibility (optional)"
    # )
    # year_to = models.PositiveIntegerField(
    #     null=True,
    #     blank=True,
    #     help_text="Ending year of compatibility (optional)"
    # )
    notes = models.TextField(
        blank=True,
        help_text="Additional compatibility notes"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = (
            'product', 'make', 'model',
            # 'year_from', 'year_to'
            )
        indexes = [
            models.Index(fields=['product']),
            models.Index(fields=['make']),
            models.Index(fields=['model']),
            # models.Index(fields=['year_from', 'year_to']),
        ]
        ordering = ['make__name', 'model__name']

    def __str__(self):
        if self.model:
            return f"{self.product.name} - {self.make.name} {self.model.name}"
        return f"{self.product.name} - {self.make.name}"

    def clean(self):
        if self.model and self.make:
            if self.model.parent_make_id != self.make.id:
                raise ValidationError(
                    "Selected model does not belong to the selected make.")

        # if self.year_from and self.year_to and self.year_from > self.year_to:
        #     raise ValidationError("Year from cannot be greater than year to.") # noqa


class ProductImage(models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='images'
    )
    image = models.ImageField(upload_to='products/images/')
    ordering = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', 'ordering']
        indexes = [
            models.Index(fields=['product']),
            models.Index(fields=['ordering']),
        ]

    def __str__(self):
        return f"Image for {self.product.name} ({self.product.merchant.email})"

    def get_image_url(self):
        if not self.image:
            return None
        else:
            return self.image.url


ORDER_STATUS_CHOICES = [
    ('pending', 'Pending'),
    ('paid', 'Paid'),
    ('shipped', 'Shipped'),
    ('completed', 'Completed'),
    ('cancelled', 'Cancelled'),
]


PAYMENT_METHOD_CHOICES = [
    ('online', 'Online (Paystack)'),
    ('cash_on_delivery', 'Cash on Delivery'),
]

PAYMENT_STATUS_CHOICES = [
    ('pending', 'Pending'),
    ('paid', 'Paid'),
    ('failed', 'Failed'),
    ('refunded', 'Refunded'),
]


class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='orders'
    )
    status = models.CharField(
        max_length=32,
        choices=ORDER_STATUS_CHOICES,
        default='pending'
    )
    payment_method = models.CharField(
        max_length=32,
        choices=PAYMENT_METHOD_CHOICES,
        default='online'
    )
    payment_status = models.CharField(
        max_length=32,
        choices=PAYMENT_STATUS_CHOICES,
        default='pending'
    )
    payment_reference = models.CharField(
        max_length=128,
        blank=True,
        null=True
    )
    total_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0)
    
    # Timestamps for status changes
    paid_at = models.DateTimeField(blank=True, null=True)
    shipped_at = models.DateTimeField(blank=True, null=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    cancelled_at = models.DateTimeField(blank=True, null=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['customer']),
            models.Index(fields=['status']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f"Order {self.id} by {self.customer.email}"

    def save(self, *args, **kwargs):
        from django.utils import timezone
        if not self._state.adding:
            try:
                old_instance = Order.objects.get(pk=self.pk)
                if old_instance.status != self.status:
                    now = timezone.now()
                    if self.status == 'paid':
                        self.paid_at = now
                    elif self.status == 'shipped':
                        self.shipped_at = now
                    elif self.status == 'completed':
                        self.completed_at = now
                    elif self.status == 'cancelled':
                        self.cancelled_at = now
                
                # Also handle payment_status change to 'paid' if not already handled
                if old_instance.payment_status != self.payment_status and self.payment_status == 'paid':
                    self.paid_at = self.paid_at or timezone.now()
            except Order.DoesNotExist:
                pass

        super().save(*args, **kwargs)


class OrderItem(models.Model):
    order = models.ForeignKey(Order,
                              on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)
    price = models.DecimalField(max_digits=12, decimal_places=2)  # price at time of order # noqa

    class Meta:
        indexes = [
            models.Index(fields=['order']),
            models.Index(fields=['product']),
        ]

    def __str__(self):
        return f"{self.product.name} x{self.quantity} (Order {self.order.id})"


class Cart(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='cart'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Cart for {self.user.email}"


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE,
                             related_name='items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('cart', 'product')
        indexes = [
            models.Index(fields=['cart']),
            models.Index(fields=['product']),
        ]

    def __str__(self):
        return f"{self.product.name} x{self.quantity} (Cart {self.cart.id})"


# PAYMENT choices moved above Order model.

# Timestamps for status changes are already implemented in Order model above.


class ProductReview(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='reviews'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='product_reviews'
    )
    rating = models.PositiveSmallIntegerField(
        choices=[(i, str(i)) for i in range(1, 6)]
    )
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('product', 'user')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product']),
            models.Index(fields=['user']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return (
            f"Review by {self.user.email} for {self.product.name}"
        )


# Add average rating method to Product
setattr(
    Product,
    'average_rating',
    lambda self: self.reviews.aggregate(
        avg=models.Avg('rating')
    )['avg'] or 0
)


class FollowMerchant(models.Model):
    """
    Model to track which merchants a user follows
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='following_merchants'
    )
    merchant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='followers',
        limit_choices_to={'roles__name': 'merchant'}
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'merchant')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['merchant']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f"{self.user.email} follows {self.merchant.email}"


class FavoriteProduct(models.Model):
    """
    Model to track which products a user has favorited
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='favorite_products'
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='favorited_by'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'product')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['product']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f"{self.user.email} favorited {self.product.name}"


class BiddingWindow(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.OneToOneField(
        Product,
        on_delete=models.CASCADE,
        related_name='bidding_window'
    )
    start_time = models.DateTimeField(default=timezone.now)
    duration_days = models.PositiveIntegerField(
        default=1,
        help_text="Duration of the bidding window in days"
    )
    is_closed = models.BooleanField(
        default=False,
        help_text="Merchant can manually close bidding"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def end_time(self):
        from datetime import timedelta
        return self.start_time + timedelta(days=self.duration_days)

    @property
    def is_active(self):
        if self.is_closed:
            return False
        return timezone.now() < self.end_time

    def __str__(self):
        return f"BiddingWindow for {self.product.name}"

    def get_highest_bidder(self):
        """
        Returns the User instance of the highest bidder if the window has ended and bids exist.
        """
        highest_bid = self.bids.filter(status__in=['pending', 'accepted']).order_by('-amount', '-created_at').first()
        return highest_bid.user if highest_bid else None


class Bid(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bidding_window = models.ForeignKey(
        BiddingWindow,
        on_delete=models.CASCADE,
        related_name='bids'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='bids'
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default='pending'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-amount', '-created_at']
        indexes = [
            models.Index(fields=['bidding_window']),
            models.Index(fields=['user']),
            models.Index(fields=['status']),
        ]

    def __str__(self):
        return f"{self.amount} by {self.user.email} on {self.bidding_window.product.name}"

    def clean(self):
        if not self.bidding_window.is_active and self.status == 'pending':
            raise ValidationError("Cannot place or update a pending bid because the bidding window is closed.")

def product_can_be_purchased_by(self, user):
    """
    Check if a product can be purchased by a specific user.
    Rules:
    1. If bidding window is active: NO ONE can purchase.
    2. If bidding window expired:
        a. If there were NO bids: EVERYONE can purchase.
        b. If there WERE bids: ONLY the highest bidder can purchase.
    3. If no bidding window: EVERYONE can purchase.
    """
    if hasattr(self, 'bidding_window'):
        window = self.bidding_window
        if window.is_active:
            return False, "This product is currently in an active bidding window."
        
        # Window has expired or is closed
        highest_bidder = window.get_highest_bidder()
        if highest_bidder:
            if user != highest_bidder:
                return False, "This product is reserved for the highest bidder."
            return True, "Highest bidder allowed."
        else:
            # No bids placed, move to general purchasing phase
            return True, "No bids placed, anyone can purchase."
            
    return True, "Purchase allowed."

# Attach the method to Product model
setattr(Product, 'can_be_purchased_by', product_can_be_purchased_by)


class ProductView(models.Model):
    """
    Model to track product views by registered customers and guest visitors.
    Allows vendors to know who is viewing their products and track view metrics.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='product_views'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='product_views'
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, null=True)
    view_count = models.PositiveIntegerField(
        default=1,
        help_text="Number of times this user/IP has viewed this product"
    )
    first_viewed_at = models.DateTimeField(auto_now_add=True)
    last_viewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-last_viewed_at']
        indexes = [
            models.Index(fields=['product']),
            models.Index(fields=['user']),
            models.Index(fields=['product', 'user']),
            models.Index(fields=['product', 'ip_address']),
            models.Index(fields=['last_viewed_at']),
        ]

    def __str__(self):
        viewer = self.user.email if self.user else f"Guest ({self.ip_address})"
        return f"{viewer} viewed {self.product.name} ({self.view_count} times)"


def default_product_request_expiry():
    """Return default expiry timestamp for a new ProductRequest."""
    from datetime import timedelta
    days = getattr(settings, 'PRODUCT_REQUEST_EXPIRY_DAYS', 14)
    return timezone.now() + timedelta(days=days)


class ProductRequest(models.Model):
    """
    Reverse-marketplace request posted by a buyer when a spare part or
    vehicle is not found in the store.
    """
    CONDITION_CHOICES = [
        ('new', 'New'),
        ('tokunbo', 'Tokunbo'),
        ('used', 'Used'),
        ('any', 'Any'),
    ]

    STATUS_CHOICES = [
        ('open', 'Open'),
        ('fulfilled', 'Fulfilled'),
        ('closed', 'Closed'),
        ('expired', 'Expired'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='product_requests',
    )
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True, default='')
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='product_requests',
    )
    vehicle_make = models.CharField(max_length=80, blank=True, default='')
    vehicle_model = models.CharField(max_length=80, blank=True, default='')
    vehicle_year = models.IntegerField(null=True, blank=True)
    vehicle_vin = models.CharField(max_length=17, blank=True, default='')
    condition = models.CharField(
        max_length=20,
        choices=CONDITION_CHOICES,
        default='any',
    )
    budget_min = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    budget_max = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    location_state = models.CharField(max_length=80, blank=True, default='')
    reference_images = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='open',
        db_index=True,
    )
    expires_at = models.DateTimeField(default=default_product_request_expiry)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'expires_at', 'created_at']),
            models.Index(fields=['requester', 'created_at']),
            models.Index(fields=['category', 'status']),
        ]

    def __str__(self):
        return f"{self.title} ({self.status})"

    @property
    def is_expired(self):
        return self.status == 'expired' or (
            self.status == 'open' and self.expires_at <= timezone.now()
        )


class ProductRequestImage(models.Model):
    """Reference images uploaded by a buyer for a ProductRequest (max 3)."""
    product_request = models.ForeignKey(
        ProductRequest,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='product_requests/images/')
    ordering = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['ordering', 'created_at']
        indexes = [
            models.Index(fields=['product_request']),
        ]

    def __str__(self):
        return f"Image for request {self.product_request_id}"


class ProductRequestReply(models.Model):
    """
    A seller's reply to a ProductRequest linking one of their Marketplace products.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product_request = models.ForeignKey(
        ProductRequest,
        on_delete=models.CASCADE,
        related_name='replies',
    )
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='product_request_replies',
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='request_replies',
    )
    note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['product_request', 'product'],
                name='unique_product_request_reply_product',
            ),
        ]
        indexes = [
            models.Index(fields=['product_request', 'seller']),
        ]

    def __str__(self):
        return f"Reply by {self.seller_id} on {self.product_request_id}"
