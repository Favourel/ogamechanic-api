import logging
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)


class AccountDeletionBlockedError(Exception):
    """Raised when an account has open obligations blocking deletion."""


def anonymize_and_delete_user_account(user, reason="", actor=None):
    """
    Atomically anonymize a user's PII, remove non-financial personal records,
    deactivate active listings/profiles, and revoke active JWT refresh tokens.

    Preserves historical financial/order/repair ledgers for accounting compliance.
    """
    from mechanics.models import RepairRequest
    from products.models import FavoriteProduct, Product, ProductRequest
    from users.models import Device, Transaction, UserVehicle

    if not user.is_active and (user.email or "").startswith("deleted_"):
        raise AccountDeletionBlockedError("This account has already been deleted.")

    # 1. Check for blocking open obligations
    active_repairs = RepairRequest.objects.filter(
        Q(customer=user) | Q(mechanic=user),
        status__in=["in_progress", "in_transit", "arrived"],
    ).exists()
    if active_repairs:
        raise AccountDeletionBlockedError(
            "Cannot delete account while a repair request is actively in progress. "
            "Please complete or cancel active repairs first."
        )

    pending_withdrawals = Transaction.objects.filter(
        wallet__user=user,
        transaction_type="withdrawal",
        status__in=["pending", "processing"],
    ).exists()
    if pending_withdrawals:
        raise AccountDeletionBlockedError(
            "Cannot delete account while a withdrawal request is pending or processing."
        )

    original_email = user.email
    actor_label = actor.email if actor is not None else original_email

    with transaction.atomic():
        # 2. Clean up non-financial personal records
        Device.objects.filter(user=user).delete()
        UserVehicle.objects.filter(user=user).delete()
        FavoriteProduct.objects.filter(user=user).delete()
        ProductRequest.objects.filter(requester=user, status="open").update(
            status="closed"
        )
        Product.objects.filter(merchant=user, is_active=True).update(
            is_active=False
        )

        # Deactivate any provider profiles owned by this user
        for profile_attr in (
            "merchant_profile",
            "mechanic_profile",
            "driver_profile",
            "rider_profile",
            "vehicle_rental_profile",
        ):
            profile = getattr(user, profile_attr, None)
            if profile is not None and hasattr(profile, "is_active"):
                profile.is_active = False
                profile.save(update_fields=["is_active"])

        # 3. Clear profile picture file safely
        if user.profile_picture:
            try:
                user.profile_picture.delete(save=False)
            except Exception as exc:
                logger.warning(
                    f"Failed to delete profile picture for user {user.id}: {exc}"
                )
            user.profile_picture = None

        # 4. Anonymize PII on the User row
        user.email = f"deleted_{user.id}@deleted.ogamechanic.org"
        user.first_name = "Deleted"
        user.last_name = "User"
        user.phone_number = ""
        user.date_of_birth = None
        user.gender = None
        user.is_active = False
        user.is_verified = False
        user.set_unusable_password()
        user.save()

        # 5. Revoke / blacklist all active JWT refresh tokens
        try:
            from rest_framework_simplejwt.token_blacklist.models import (
                BlacklistedToken,
                OutstandingToken,
            )

            for token in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=token)
        except Exception as exc:
            logger.warning(
                f"JWT token revocation skipped/failed for user {user.id}: {exc}"
            )

    logger.info(
        "Account deleted & anonymized | target_user_id=%s | original_email=%s | "
        "actor=%s | reason=%s | timestamp=%s",
        user.id,
        original_email,
        actor_label,
        reason or "(none)",
        timezone.now().isoformat(),
    )
    return {
        "user_id": str(user.id),
        "deleted_at": timezone.now().isoformat(),
    }
