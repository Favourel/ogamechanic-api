import logging
import os
import time

from celery import Celery, signals
from datetime import timedelta  # noqa
from dotenv import load_dotenv

from ogamechanic.observability.logging import (
    bind_request_context,
    clear_request_context,
    clear_task_context,
    get_correlation_id,
    get_request_id,
    set_task_context,
)

load_dotenv()  # Load environment variables from .env file

celery_logger = logging.getLogger("celery.observability")
_task_start_times: dict[str, float] = {}


@signals.before_task_publish.connect
def _propagate_trace_headers_to_celery(headers=None, **kwargs):
    if headers is None:
        return
    rid = get_request_id()
    cid = get_correlation_id() or rid
    if rid:
        headers.setdefault("request_id", rid)
    if cid:
        headers.setdefault("correlation_id", cid)


@signals.task_prerun.connect
def _bind_celery_task_context(task_id=None, task=None, **kwargs):
    req = getattr(task, "request", None)
    headers = getattr(req, "headers", None) or {}
    rid = headers.get("request_id") if isinstance(headers, dict) else None
    cid = (headers.get("correlation_id") if isinstance(headers, dict) else None) or rid
    task_name = getattr(task, "name", None)
    bind_request_context(request_id=rid, correlation_id=cid)
    set_task_context(task_id=task_id, task_name=task_name)
    if task_id:
        _task_start_times[task_id] = time.monotonic()
    celery_logger.info("celery_task_started", extra={"task_id": task_id, "task_name": task_name})


@signals.task_postrun.connect
def _log_celery_task_finished(task_id=None, task=None, state=None, **kwargs):
    started = _task_start_times.pop(task_id, None) if task_id else None
    duration_ms = round((time.monotonic() - started) * 1000.0, 2) if started is not None else None
    celery_logger.info(
        "celery_task_finished",
        extra={
            "task_id": task_id,
            "task_name": getattr(task, "name", None),
            "task_state": state,
            "duration_ms": duration_ms,
        },
    )
    clear_task_context()
    clear_request_context()


@signals.task_failure.connect
def _log_celery_task_failure(task_id=None, exception=None, sender=None, **kwargs):
    started = _task_start_times.pop(task_id, None) if task_id else None
    duration_ms = round((time.monotonic() - started) * 1000.0, 2) if started is not None else None
    celery_logger.error(
        "celery_task_failed",
        extra={
            "task_id": task_id,
            "task_name": getattr(sender, "name", None),
            "duration_ms": duration_ms,
            "error_type": type(exception).__name__ if exception else None,
            "error_message": str(exception) if exception else None,
        },
        exc_info=exception,
    )

# Set the default Django settings module for the 'celery' program.
if os.getenv('env', 'dev') == 'prod':
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ogamechanic.settings.prod') # noqa
else:
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ogamechanic.settings.dev')

app = Celery('ogamechanic')

# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
app.config_from_object('django.conf:settings', namespace='CELERY')

# Explicitly set Redis as broker if not set in settings
if not app.conf.get('broker_url'):
    app.conf.broker_url = 'redis://localhost:6379/5'
if not app.conf.get('result_backend'):
    app.conf.result_backend = 'redis://localhost:6379/5'

# Configure Celery to use Redis
app.conf.update(
    enable_utc=False,
    timezone='Africa/Lagos',                    # ← Most important
    beat_schedule_timezone='Africa/Lagos',      # ← Explicit for Beat
    broker_url='redis://localhost:6379/5',
    result_backend='redis://localhost:6379/5',
    broker_transport_options={'visibility_timeout': 3600},
    result_expires=3600,
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',

    worker_max_tasks_per_child=1000,  # Restart worker after 1000 tasks
    worker_prefetch_multiplier=1,  # Disable prefetching
    task_acks_late=True,  # Only acknowledge tasks after they complete
    task_reject_on_worker_lost=True,  # Requeue tasks if worker dies
    task_track_started=True,  # Track started tasks
    task_time_limit=3600,  # 1 hour max runtime per task
    task_soft_time_limit=3300,  # Soft limit 55 minutes
    # Beat scheduler configuration - use database scheduler
    beat_scheduler='django_celery_beat.schedulers:DatabaseScheduler',
)

# Load task modules from all registered Django app configs.
app.autodiscover_tasks()


@app.task(name='cleanup_expired_tokens')
def cleanup_expired_tokens():
    """Clean up expired tokens from the blacklist."""
    from django.utils import timezone
    from rest_framework_simplejwt.token_blacklist.models import (
        OutstandingToken
    )

    OutstandingToken.objects.filter(
        expires_at__lt=timezone.now()
    ).delete()


# Configure Celery Beat schedule
# app.conf.beat_schedule = {
#     'cleanup-expired-tokens': {
#         'task': 'cleanup_expired_tokens',
#         'schedule': crontab(hour=0, minute=0),  # Run daily at midnight
#     },

#     'unlock-expired-accounts': {
#         'task': 'users.tasks.unlock_expired_accounts',
#         'schedule': crontab(minute='*/15'),  # Every 15 minutes
#     },
#     # Add more periodic tasks here

#     'delete-expired-pending-rides': {
#         'task': 'rides.tasks.delete_expired_pending_rides',
#         'schedule': crontab(minute='*/30'),  # Every 30 minutes
#     },

# }


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    print(f'Request: {self.request!r}')
