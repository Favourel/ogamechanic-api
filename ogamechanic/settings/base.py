import os
from pathlib import Path
from datetime import timedelta
from celery.schedules import crontab
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(os.path.join(BASE_DIR, '.env'))

LOG_DIR = os.path.join(BASE_DIR, 'logs')
os.makedirs(LOG_DIR, exist_ok=True)

# Application definition
INSTALLED_APPS = [
    'daphne',  # Add this first
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',

    # Third party apps
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'drf_yasg',
    'corsheaders',
    'channels',
    'django_filters',
    "django_celery_beat",

    # Auth & Social Auth
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.google',
    'dj_rest_auth',
    'dj_rest_auth.registration',

    # Local apps    
    'users.apps.UsersConfig',
    'adminpanel.apps.AdminpanelConfig',
    'products.apps.ProductsConfig',
    'rides.apps.RidesConfig',
    'communications.apps.CommunicationsConfig',
    'couriers.apps.CouriersConfig',
    'mechanics.apps.MechanicsConfig',
    'rentals.apps.RentalsConfig',
    'vehicles.apps.VehiclesConfig',
]

MIDDLEWARE = [
    'ogamechanic.modules.middleware.NgrokBypassMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'ogamechanic.modules.middleware.StructuredRequestLoggingMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

AUTHENTICATION_BACKENDS = [
    'users.authentication.LockoutBackend',
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]

ROOT_URLCONF = 'ogamechanic.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'ogamechanic.wsgi.application'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator', # noqa
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', # noqa
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator', # noqa
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator', # noqa
    },
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static'),
]

# Ensure the static directory exists
os.makedirs(STATIC_ROOT, exist_ok=True)
os.makedirs(os.path.join(BASE_DIR, 'static'), exist_ok=True)

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# REST Framework settings
REST_FRAMEWORK = {
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    "DEFAULT_RENDERER_CLASSES": (
        "rest_framework.renderers.JSONRenderer",
    ),
    'DEFAULT_AUTHENTICATION_CLASSES': [
        # 'users.authentication.CsrfExemptSessionAuthentication',
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PAGINATION_CLASS': (
        'rest_framework.pagination.PageNumberPagination'
    ),
    'PAGE_SIZE': 10,
    'DEFAULT_THROTTLE_CLASSES': [
        'users.throttling.AuthRateThrottle',
        'users.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'auth': '30/minute',
        'user': '300/minute',
        'vin_search': '20/hour',
        'vin_payment': '10/hour',
        'product_request_create': '5/day',
        'product_request_reply': '30/day',
    },
    'DEFAULT_PARSER_CLASSES': [
        'rest_framework.parsers.JSONParser',
        'rest_framework.parsers.FormParser',
        'rest_framework.parsers.MultiPartParser',
    ],
    # Disable slash redirects
    'APPEND_SLASH': True,
}
APPEND_SLASH = True
SITE_DOMAIN = 'https://ogamechanic.twopikin.com'

# Swagger settings for drf_yasg
SWAGGER_SETTINGS = {
    'SECURITY_DEFINITIONS': {
        'Bearer': {
            'type': 'apiKey',
            'name': 'Authorization',
            'in': 'header',
            'description': (
                'JWT Authorization header using the Bearer scheme. '
                'Example: "Authorization: Bearer {token}"'
            ),
        },
        'ApiKeyAuth': {
            'type': 'apiKey',
            'name': 'X-Api-Key',
            'in': 'header',
            'description': (
                'Custom API Key header: "X-Api-Key: {api_key}"'
            ),
        },
        # 'RequestId': {
        #     'type': 'apiKey',
        #     'name': 'X-Request-ID',
        #     'in': 'header',
        #     'description': (
        #         'Custom X-Request-ID header: "X-Request-ID: {api_key}"'
        #     ),
        # },
    },
    'USE_SESSION_AUTH': True,
    'JSON_EDITOR': True,
    'PERSIST_AUTH': True,
    'VALIDATOR_URL': None,
    'OPERATIONS_SORTER': None,
    'TAGS_SORTER': None,
    'DOC_EXPANSION': 'none',
    'DEFAULT_MODEL_RENDERING': 'model',
    'DEFAULT_INFO': 'ogamechanic.urls.schema_info',
    'SECURITY': [],
    'SWAGGER_UI_SETTINGS': {
        'deepLinking': True,
        'persistAuthorization': True,
        'displayOperationId': False,
    },
    'SWAGGER_UI_DIST': 'SIDECAR',
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR',
    'REDOC_DIST': 'SIDECAR',
}

# JWT settings
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(days=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=45),
    'ROTATE_REFRESH_TOKENS': False,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,

    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_HEADER_NAME': 'HTTP_AUTHORIZATION',
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'USER_AUTHENTICATION_RULE': 'rest_framework_simplejwt.authentication.default_user_authentication_rule', # noqa

    'AUTH_TOKEN_CLASSES': ('rest_framework_simplejwt.tokens.AccessToken',),
    'TOKEN_TYPE_CLAIM': 'token_type',
    'TOKEN_USER_CLASS': 'rest_framework_simplejwt.models.TokenUser',

    'JTI_CLAIM': 'jti',
}

# Add this setting for django.contrib.sites
SITE_ID = 1

# Custom user model
AUTH_USER_MODEL = 'users.User'

# Django Channels Configuration
ASGI_APPLICATION = 'ogamechanic.asgi.application'

# Channel Layers for WebSocket support
# CHANNEL_LAYERS = {
#     'default': {
#         'BACKEND': 'channels_redis.core.RedisChannelLayer',
#         'CONFIG': {
#             "hosts": [('127.0.0.1', 6379)],
#         },
#     },
# }

# Database Configuration
# Choose your database backend based on environment

# SQLite with SpatiaLite (Development)
# DATABASES = {
#     'default': {
#         'ENGINE': 'django.contrib.gis.db.backends.spatialite',
#         'NAME': BASE_DIR / 'db.sqlite3',
#         'OPTIONS': {
#             'timeout': 20,
#         },
#     }
# }

# # PostgreSQL with PostGIS (Production)
# # Uncomment and configure for production
# # DATABASES = {
# #     'default': {
# #         'ENGINE': 'django.contrib.gis.db.backends.postgis',
# #         'NAME': 'ogamechanic_db',
# #         'USER': 'ogamechanic_user',
# #         'PASSWORD': 'your_secure_password',
# #         'HOST': 'localhost',
# #         'PORT': '5432',
# #         'OPTIONS': {
# #             'sslmode': 'require',
# #         },
# #     }
# # }

# # GeoDjango Configuration
# SPATIALITE_LIBRARY_PATH = 'mod_spatialite'

# print(DATABASES)

# File upload settings
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5MB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 1000

# File Upload Settings
FILE_UPLOAD_PERMISSIONS = 0o644

# Limit the number of data upload fields to prevent DoS via massive POST/GET field counts. # noqa
# See: https://docs.djangoproject.com/en/stable/ref/settings/#data-upload-max-number-fields # noqa
DATA_UPLOAD_MAX_NUMBER_FIELDS = 1000  # Default is 1000; adjust as needed for your forms/APIs # noqa

DATA_UPLOAD_MAX_NUMBER_FILES = 100  # Adjust as per your application's needs; default is 100 # noqa

ADMINS = [
    # ("IT Support", "it-support@example.com"),
    ("Favour", "favourelodimuor16@gmail.com"),
]

# Celery Configuration Options
CELERY_TIMEZONE = 'Africa/Lagos'  # or your actual timezone
CELERY_ENABLE_UTC = False
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 30 * 60

REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')  # noqa
REDIS_PORT = int(os.getenv('REDIS_PORT', 6379))  # noqa

CELERY_BROKER_URL = f'redis://{REDIS_HOST}:{REDIS_PORT}/6'
CELERY_RESULT_BACKEND = f'redis://{REDIS_HOST}:{REDIS_PORT}/6'
CELERY_ACCEPT_CONTENT = ['application/json']
# In settings.py or celery.py

CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TASK_ACKS_LATE = True
CELERY_BROKER_CONNECTION_TIMEOUT = 30
CELERY_BROKER_HEARTBEAT = 10
CELERY_BEAT_DATABASE_SCHEDULER_LOCK = True
CELERY_BEAT_DATABASE_SCHEDULER_LOCK_TIMEOUT = 300
CELERY_WORKER_CONCURRENCY = 4  # Adjust based on CPU cores
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # Prevent overloading workers

CELERY_BEAT_SCHEDULE = {
    'cleanup-expired-tokens': {
        'task': 'cleanup_expired_tokens',
        'schedule': crontab(hour=0, minute=0),  # Run daily at midnight
    },

    'unlock-expired-accounts': {
        'task': 'users.tasks.unlock_expired_accounts',
        'schedule': crontab(minute='*/15'),  # Every 15 minutes
    },
    # Add more periodic tasks here

    'delete-expired-pending-rides': {
        'task': 'rides.tasks.delete_expired_pending_rides',
        'schedule': crontab(minute='*/30'),  # Every 30 minutes
    },

    'auto-close-stale-support-conversations': {
        'task': 'communications.auto_close_stale_conversations',
        'schedule': crontab(hour=2, minute=0),  # Daily at 2 AM
    },

    'expire-stale-product-requests': {
        'task': 'products.expire_stale_product_requests',
        'schedule': crontab(hour=1, minute=0),  # Daily at 1 AM
    },
}

PRODUCT_REQUEST_EXPIRY_DAYS = int(os.getenv('PRODUCT_REQUEST_EXPIRY_DAYS', 14))

CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'

# Social Auth Configuration
ACCOUNT_AUTHENTICATION_METHOD = 'email'
ACCOUNT_EMAIL_REQUIRED = True
ACCOUNT_USERNAME_REQUIRED = False
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = 'none'  # Adjust as needed

REST_AUTH = {
    'USE_JWT': True,
    'JWT_AUTH_COOKIE': 'jwt-auth',
    'JWT_AUTH_REFRESH_COOKIE': 'jwt-refresh-auth',
    'JWT_AUTH_HTTPONLY': False,  # Set to True in production
    'TOKEN_MODEL': None,
}

# Google Authentication Configuration
GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID', '113954419006-ngbls808fq260861rc0inh74hu9v8g0l.apps.googleusercontent.com')
GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET', '')

SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'APP': {
            'client_id': GOOGLE_CLIENT_ID,
            'secret': GOOGLE_CLIENT_SECRET,
            'key': '',
        },
        'APPS': [
            {
                'client_id': GOOGLE_CLIENT_ID,
                'secret': GOOGLE_CLIENT_SECRET,
                'key': '',
            }
        ],
        'SCOPE': [
            'profile',
            'email',
        ],
        'AUTH_PARAMS': {
            'access_type': 'online',
        },
        'OAUTH_PKCE_ENABLED': True,
    }
}
# Expo Push Notification Configuration
EXPO_ACCESS_TOKEN = os.getenv('EXPO_ACCESS_TOKEN', '')

# Didit Identity Verification Configuration
DIDIT_API_KEY = os.getenv('DIDIT_API_KEY', '')
DIDIT_API_URL = os.getenv('DIDIT_API_URL', 'https://verification.didit.me')
DIDIT_MOCK_SUCCESS = os.getenv('DIDIT_MOCK_SUCCESS', 'False').lower() in ('true', '1', 't')

# Repair Request & Settlement Rules
PLATFORM_COMMISSION_PERCENTAGE = int(os.getenv('PLATFORM_COMMISSION_PERCENTAGE', 10))
REPAIR_COST_MAX_VARIANCE_PERCENTAGE = int(os.getenv('REPAIR_COST_MAX_VARIANCE_PERCENTAGE', 30))

# VIN History & VehicleDatabases Configuration
VEHICLE_DATABASES_API_KEY = os.getenv('VEHICLE_DATABASES_API_KEY', '')
VIN_REPORT_PRICE_NGN = int(os.getenv('VIN_REPORT_PRICE_NGN', 3000))
VIN_CACHE_TTL_DAYS = int(os.getenv('VIN_CACHE_TTL_DAYS', 7))

# Structured JSON Logging & Observability
LOGS_DIR = Path(os.getenv("LOGS_DIR", BASE_DIR / "logs"))
LOGS_DIR.mkdir(parents=True, exist_ok=True)
LOG_LEVEL = os.getenv("DJANGO_LOG_LEVEL", "INFO").upper()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "skip_static_media": {
            "()": "ogamechanic.observability.logging.SkipStaticMediaFilter",
        },
        "request_context": {
            "()": "ogamechanic.observability.logging.RequestContextFilter",
        },
        "pii_scrubber": {
            "()": "ogamechanic.observability.logging.SensitiveDataFilter",
        },
    },
    "formatters": {
        "json": {
            "()": "ogamechanic.observability.logging.StructuredJsonFormatter",
            "service_name": "ogamechanic",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["skip_static_media", "request_context", "pii_scrubber"],
        },
        "file_app": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOGS_DIR / "ogamechanic.log"),
            "maxBytes": 10 * 1024 * 1024,
            "backupCount": 10,
            "formatter": "json",
            "filters": ["skip_static_media", "request_context", "pii_scrubber"],
            "encoding": "utf-8",
        },
        "file_http": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOGS_DIR / "http.log"),
            "maxBytes": 10 * 1024 * 1024,
            "backupCount": 10,
            "formatter": "json",
            "filters": ["skip_static_media", "request_context", "pii_scrubber"],
            "encoding": "utf-8",
        },
        "file_error": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOGS_DIR / "error.log"),
            "maxBytes": 10 * 1024 * 1024,
            "backupCount": 10,
            "level": "ERROR",
            "formatter": "json",
            "filters": ["request_context", "pii_scrubber"],
            "encoding": "utf-8",
        },
    },
    "root": {
        "handlers": ["console", "file_app", "file_error"],
        "level": LOG_LEVEL,
    },
    "loggers": {
        "ogamechanic.http": {
            "handlers": ["console", "file_http", "file_error"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "celery": {
            "handlers": ["console", "file_app", "file_error"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "django": {
            "handlers": ["console", "file_app", "file_error"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console", "file_error"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.server": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}

