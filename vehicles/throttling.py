from rest_framework.throttling import UserRateThrottle


class VINSearchThrottle(UserRateThrottle):
    rate = '20/hour'
    scope = 'vin_search'


class VINPaymentThrottle(UserRateThrottle):
    rate = '10/hour'
    scope = 'vin_payment'
