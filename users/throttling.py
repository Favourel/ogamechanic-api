from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class AuthRateThrottle(AnonRateThrottle):
    """
    Throttle for unauthenticated users attempting to authenticate.
    """
    rate = '5/minute'  # 7 attempts per minute
    scope = 'auth'


class UserRateThrottle(UserRateThrottle):
    """
    Throttle for authenticated users.
    """
    rate = '300/minute'  # 300 requests per minute
    scope = 'user'


class ProductRequestCreateThrottle(UserRateThrottle):
    """
    Throttle for buyers creating product requests (max 5/day).
    """
    rate = '5/day'
    scope = 'product_request_create'


class ProductRequestReplyThrottle(UserRateThrottle):
    """
    Throttle for sellers replying to product requests (max 30/day).
    """
    rate = '30/day'
    scope = 'product_request_reply'
