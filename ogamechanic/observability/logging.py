"""
Centralized Structured JSON Logging, Distributed Context Propagation, and PII/Secret Scrubbing
for OgaMechanic (`ogamechanic`).
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import socket
import traceback
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

_HOSTNAME = socket.gethostname()
_PID = os.getpid()

_request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
_correlation_id_ctx: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_user_id_ctx: ContextVar[str | None] = ContextVar("user_id", default=None)
_client_ip_ctx: ContextVar[str | None] = ContextVar("client_ip", default=None)
_task_id_ctx: ContextVar[str | None] = ContextVar("task_id", default=None)
_task_name_ctx: ContextVar[str | None] = ContextVar("task_name", default=None)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "apikey",
    "service_key",
    "client_secret",
    "authorization",
    "private_key",
    "cookie",
    "sessionid",
    "csrf",
    "phone",
    "email",
    "address",
    "account_number",
    "card_number",
    "device_token",
    "latitude",
    "longitude",
    "coordinates",
    "license",
    "otp_code",
    "verification_code",
    "recovery_code",
)

SENSITIVE_TOKEN_WORDS = frozenset(
    {
        "pin",
        "otp",
        "bvn",
        "nin",
        "cvv",
        "cvc",
        "pan",
        "card",
        "totp",
        "dob",
        "fcm",
        "expo",
        "access",
        "refresh",
    }
)

SENSITIVE_EXACT_KEYS = frozenset({"lat", "lng", "bank", "nin", "bvn"})

PAN_VALUE_PATTERN = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
EMAIL_VALUE_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_INLINE_SECRET_PATTERNS = [
    re.compile(r"((?:Bearer|Basic)\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"()eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(
        r"""(["']?(?:password|passwd|pin|otp|bvn|nin|cvv|cvc|pan|token|secret|api_key|service_key|authorization|cookie)["']?\s*[:=]\s*)(?:(?:Bearer|Basic)\s+)?(["'][^"']*["']|[^\s,}&]+)""",
        re.IGNORECASE,
    ),
]

_SILENT_PATH_PREFIXES = ("/media/", "/static/", "/favicon.ico", "/health", "/metrics")
_SERVER_SILENT_RE = re.compile(
    r'"(?:GET|HEAD)\s+/(?:media/|static/|favicon\.ico|health|metrics)', re.IGNORECASE
)

_STANDARD_LOG_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def _validate_or_generate_id(candidate: str | None) -> str:
    val = (candidate or "").strip()
    return val if (val and _SAFE_ID_RE.match(val)) else str(uuid.uuid4())


def get_request_id() -> str | None:
    return _request_id_ctx.get()


def set_request_id(request_id: str | None = None) -> str:
    rid = _validate_or_generate_id(request_id)
    _request_id_ctx.set(rid)
    return rid


def get_correlation_id() -> str | None:
    return _correlation_id_ctx.get()


def set_correlation_id(correlation_id: str | None = None) -> str:
    cid = _validate_or_generate_id(correlation_id or get_request_id())
    _correlation_id_ctx.set(cid)
    return cid


def bind_request_context(
    *,
    request_id: str | None = None,
    correlation_id: str | None = None,
    user_id: str | None = None,
    client_ip: str | None = None,
) -> tuple[str, str]:
    rid = set_request_id(request_id)
    cid = set_correlation_id(correlation_id or rid)
    if user_id is not None:
        _user_id_ctx.set(str(user_id))
    if client_ip is not None:
        _client_ip_ctx.set(str(client_ip))
    return rid, cid


def set_user_context(user_id: str | None) -> None:
    _user_id_ctx.set(str(user_id) if user_id else None)


def clear_request_context() -> None:
    _request_id_ctx.set(None)
    _correlation_id_ctx.set(None)
    _user_id_ctx.set(None)
    _client_ip_ctx.set(None)


def set_task_context(task_id: str | None = None, task_name: str | None = None) -> None:
    _task_id_ctx.set(task_id)
    _task_name_ctx.set(task_name)


def clear_task_context() -> None:
    _task_id_ctx.set(None)
    _task_name_ctx.set(None)


def get_tracing_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    rid = get_request_id()
    cid = get_correlation_id() or rid
    if rid:
        headers["X-Request-ID"] = rid
    if cid:
        headers["X-Correlation-ID"] = cid
    return headers


def _is_sensitive_key(key: Any) -> bool:
    key_lower = str(key).lower()
    if key_lower in SENSITIVE_EXACT_KEYS:
        return True
    if any(sub in key_lower for sub in SENSITIVE_KEY_SUBSTRINGS):
        return True
    tokens = [t for t in re.split(r"[_\-\s.]+", key_lower) if t]
    return any(tok in SENSITIVE_TOKEN_WORDS for tok in tokens)


def scrub_text(text: str) -> str:
    if not text:
        return text
    result = PAN_VALUE_PATTERN.sub("[REDACTED_PAN]", text)
    for pattern in _INLINE_SECRET_PATTERNS:
        result = pattern.sub(r"\1[REDACTED]", result)
    result = EMAIL_VALUE_PATTERN.sub("[REDACTED_EMAIL]", result)
    return result


def scrub_sensitive_value(value: Any, *, _depth: int = 0) -> Any:
    if _depth > 8:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        sanitized: dict[Any, Any] = {}
        for k, v in value.items():
            if _is_sensitive_key(k):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = scrub_sensitive_value(v, _depth=_depth + 1)
        return sanitized
    if isinstance(value, list):
        return [scrub_sensitive_value(item, _depth=_depth + 1) for item in value[:100]]
    if isinstance(value, tuple):
        return tuple(scrub_sensitive_value(item, _depth=_depth + 1) for item in value[:100])
    if isinstance(value, str):
        return scrub_text(value)
    return value


class SkipStaticMediaFilter(logging.Filter):
    """Drop noisy successful (< 400) static, media, and healthcheck access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        status_code = getattr(record, "status_code", None)
        if status_code is not None:
            try:
                if int(status_code) >= 400:
                    return True
            except (TypeError, ValueError):
                pass
        path = getattr(record, "path", None)
        if isinstance(path, str) and path.startswith(_SILENT_PATH_PREFIXES):
            return False
        if record.name == "django.server":
            try:
                msg = record.getMessage()
            except Exception:
                msg = str(record.msg)
            if _SERVER_SILENT_RE.search(msg):
                return False
        return True


class RequestContextFilter(logging.Filter):
    """Enrich every LogRecord with active distributed tracing & actor context."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None) or getattr(record, "request_id", None) == "-":
            record.request_id = _request_id_ctx.get() or "-"
        if not getattr(record, "correlation_id", None) or getattr(record, "correlation_id", None) == "-":
            record.correlation_id = _correlation_id_ctx.get() or record.request_id
        if not getattr(record, "user_id", None):
            uid = _user_id_ctx.get()
            if uid:
                record.user_id = uid
        if not getattr(record, "client_ip", None):
            ip = _client_ip_ctx.get()
            if ip:
                record.client_ip = ip
        if not getattr(record, "task_id", None):
            tid = _task_id_ctx.get()
            if tid:
                record.task_id = tid
        if not getattr(record, "task_name", None):
            tname = _task_name_ctx.get()
            if tname:
                record.task_name = tname
        return True


class SensitiveDataFilter(logging.Filter):
    """Scrub secrets, credentials, and PII from log messages, args, and extras."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, dict):
                record.msg = scrub_sensitive_value(copy.deepcopy(record.msg))
                record.args = None
            else:
                try:
                    formatted = record.getMessage()
                    record.msg = scrub_text(formatted)
                    record.args = None
                except Exception:
                    if isinstance(record.msg, str):
                        record.msg = scrub_text(record.msg)

            if record.stack_info and isinstance(record.stack_info, str):
                record.stack_info = scrub_text(record.stack_info)

            for attr in list(record.__dict__.keys()):
                if attr not in _STANDARD_LOG_RECORD_ATTRS:
                    if _is_sensitive_key(attr):
                        setattr(record, attr, "[REDACTED]")
                    else:
                        val = getattr(record, attr)
                        if isinstance(val, (dict, list, tuple, str)):
                            setattr(record, attr, scrub_sensitive_value(val))
        except Exception:
            return True
        return True


class StructuredJsonFormatter(logging.Formatter):
    """Single-line structured JSON formatter with service metadata & structured exceptions."""

    def __init__(
        self,
        *args: Any,
        service_name: str = "ogamechanic",
        environment: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.service_name = service_name
        self.environment = environment or os.getenv("env") or os.getenv("ENVIRONMENT") or "dev"

    def format(self, record: logging.LogRecord) -> str:
        request_id = getattr(record, "request_id", None) or _request_id_ctx.get() or "-"
        correlation_id = getattr(record, "correlation_id", None) or _correlation_id_ctx.get() or request_id

        message = scrub_text(record.getMessage())

        log_entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "service": self.service_name,
            "env": self.environment,
            "host": _HOSTNAME,
            "pid": _PID,
            "logger": record.name,
            "message": message,
            "request_id": request_id,
            "correlation_id": correlation_id,
            "module": record.module,
            "func": getattr(record, "func", None) or record.funcName,
            "line": record.lineno,
        }

        for ctx_key in ("user_id", "client_ip", "task_id", "task_name"):
            val = getattr(record, ctx_key, None)
            if val and val != "-":
                log_entry[ctx_key] = val

        for key, value in record.__dict__.items():
            if (
                key not in _STANDARD_LOG_RECORD_ATTRS
                and key not in log_entry
                and not key.startswith("_")
                and value is not None
            ):
                log_entry[key] = scrub_sensitive_value(value)

        if record.exc_info and record.exc_info[0] is not None:
            exc_type, exc_val, exc_tb = record.exc_info
            log_entry["exception"] = {
                "type": exc_type.__name__,
                "message": scrub_text(str(exc_val)),
                "traceback": scrub_text(
                    "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
                ),
            }
        elif record.exc_text:
            log_entry["exception"] = {"traceback": scrub_text(record.exc_text)}

        if record.stack_info:
            log_entry["stack_info"] = scrub_text(self.formatStack(record.stack_info))

        return json.dumps(log_entry, default=str, ensure_ascii=False)
