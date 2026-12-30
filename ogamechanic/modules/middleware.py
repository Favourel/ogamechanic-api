import json
import logging
import os
import time

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings
from django.db import connection
from django.utils.deprecation import MiddlewareMixin

from ogamechanic.observability.logging import (
    bind_request_context,
    clear_request_context,
    scrub_sensitive_value,
    scrub_text,
    set_user_context,
)

http_logger = logging.getLogger("ogamechanic.http")
SLOW_REQUEST_THRESHOLD_MS = float(os.getenv("SLOW_REQUEST_THRESHOLD_MS", "1000"))
SLOW_QUERY_THRESHOLD_MS = float(os.getenv("SLOW_QUERY_THRESHOLD_MS", "100"))
_EXCLUDED_HTTP_LOG_PREFIXES = ("/health", "/metrics", "/static/", "/media/", "/favicon.ico")


def _extract_client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def _extract_user_id(request):
    user = getattr(request, "user", None)
    if user is None or not hasattr(user, "is_authenticated"):
        return None, False
    is_auth = user.is_authenticated() if callable(user.is_authenticated) else bool(user.is_authenticated)
    if not is_auth:
        return None, False
    uid = getattr(user, "pk", None) or getattr(user, "id", None)
    return (str(uid) if uid is not None else "authenticated"), True


def _extract_error_summary(response):
    if getattr(response, "status_code", 200) < 400:
        return None
    try:
        if hasattr(response, "data") and response.data is not None:
            return scrub_text(str(scrub_sensitive_value(response.data)))[:400]
        ctype = response.get("Content-Type", "")
        if "json" in ctype or "text/plain" in ctype:
            raw = response.content.decode("utf-8", errors="ignore")[:600]
            if "json" in ctype:
                try:
                    parsed = json.loads(raw)
                    return scrub_text(json.dumps(scrub_sensitive_value(parsed), default=str))[:400]
                except Exception:
                    pass
            return scrub_text(raw)[:400]
    except Exception:
        return None
    return None


class StructuredRequestLoggingMiddleware:
    """Unified structured JSON HTTP observability & DB query profiling middleware for OgaMechanic."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        client_ip = _extract_client_ip(request)
        incoming_rid = request.META.get("HTTP_X_REQUEST_ID", "")
        incoming_cid = request.META.get("HTTP_X_CORRELATION_ID", "") or incoming_rid

        request_id, correlation_id = bind_request_context(
            request_id=incoming_rid,
            correlation_id=incoming_cid,
            client_ip=client_ip,
        )
        request.request_id = request_id
        request.correlation_id = correlation_id

        start = time.monotonic()
        query_stats = {"count": 0, "duration_ms": 0.0, "slow_count": 0}
        track_queries = bool(getattr(settings, "DEBUG", False)) or (
            os.getenv("LOG_DB_QUERIES", "true").lower() == "true"
        )

        def _query_timer(execute, sql, params, many, context):
            q_start = time.monotonic()
            try:
                return execute(sql, params, many, context)
            finally:
                q_ms = (time.monotonic() - q_start) * 1000.0
                query_stats["count"] += 1
                query_stats["duration_ms"] += q_ms
                if q_ms >= SLOW_QUERY_THRESHOLD_MS:
                    query_stats["slow_count"] += 1
                    http_logger.warning(
                        "slow_db_query",
                        extra={
                            "path": request.path,
                            "db_query_ms": round(q_ms, 2),
                            "sql_preview": scrub_text(str(sql))[:300],
                        },
                    )

        response = None
        exc_raised = None
        try:
            if track_queries:
                with connection.execute_wrapper(_query_timer):
                    response = self.get_response(request)
            else:
                response = self.get_response(request)
            return response
        except Exception as exc:
            exc_raised = exc
            raise
        finally:
            duration_ms = round((time.monotonic() - start) * 1000.0, 2)
            user_id, is_auth = _extract_user_id(request)
            if user_id:
                set_user_context(user_id)

            status_code = getattr(response, "status_code", 500) if response is not None else 500
            path = getattr(request, "path", "/")

            if response is not None and hasattr(response, "__setitem__"):
                response["X-Request-ID"] = request_id
                response["X-Correlation-ID"] = correlation_id
                response["X-Response-Time"] = f"{duration_ms / 1000.0:.3f}s"

            skip_ok = status_code < 400 and path.startswith(_EXCLUDED_HTTP_LOG_PREFIXES)
            if not skip_ok:
                resolver_match = getattr(request, "resolver_match", None)
                route_name = resolver_match.view_name if resolver_match else None
                query_params = (
                    scrub_sensitive_value(dict(request.GET.items()))
                    if getattr(request, "GET", None)
                    else None
                )
                resp_bytes = None
                if response is not None:
                    if response.has_header("Content-Length"):
                        try:
                            resp_bytes = int(response["Content-Length"])
                        except (TypeError, ValueError):
                            resp_bytes = None
                    elif not getattr(response, "streaming", False):
                        try:
                            resp_bytes = len(response.content)
                        except Exception:
                            resp_bytes = None

                is_slow = duration_ms >= SLOW_REQUEST_THRESHOLD_MS
                extra = {
                    "method": getattr(request, "method", "UNKNOWN"),
                    "path": path,
                    "route_name": route_name,
                    "query_params": query_params,
                    "status_code": status_code,
                    "status_class": f"{status_code // 100}xx",
                    "duration_ms": duration_ms,
                    "slow_request": is_slow,
                    "response_bytes": resp_bytes,
                    "content_type": response.get("Content-Type", "").split(";")[0]
                    if response is not None
                    else None,
                    "is_authenticated": is_auth,
                    "user_id": user_id,
                    "client_ip": client_ip,
                    "user_agent": (request.META.get("HTTP_USER_AGENT") or "")[:200] or None,
                    "db_query_count": query_stats["count"] if track_queries else None,
                    "db_duration_ms": round(query_stats["duration_ms"], 2) if track_queries else None,
                    "db_slow_queries": query_stats["slow_count"] if query_stats["slow_count"] else None,
                    "error_summary": _extract_error_summary(response) if response is not None else None,
                }

                if exc_raised is not None or status_code >= 500:
                    http_logger.error(
                        "http_request_error",
                        extra=extra,
                        exc_info=exc_raised is not None,
                    )
                elif status_code >= 400 or is_slow:
                    http_logger.warning("http_request", extra=extra)
                else:
                    http_logger.info("http_request", extra=extra)

            clear_request_context()


# --- NGROK BYPASS MIDDLEWARE ---
class NgrokBypassMiddleware:
    """
    Middleware to bypass the ngrok browser warning page by setting the
    'ngrok-skip-browser-warning' header in the response if not present in the request.
    """
    async_capable = True
    sync_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(self.get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        if iscoroutinefunction(self.get_response):
            return self.__acall__(request)

        response = self.get_response(request)
        if 'ngrok-skip-browser-warning' not in request.headers:
            response['ngrok-skip-browser-warning'] = 'true'
        return response

    async def __acall__(self, request):
        response = await self.get_response(request)
        if 'ngrok-skip-browser-warning' not in request.headers:
            response['ngrok-skip-browser-warning'] = 'true'
        return response


class ResponseTimeMiddleware(MiddlewareMixin):
    """Middleware to track response times and log performance metrics"""

    def process_request(self, request):
        """Start timing the request"""
        request.start_time = time.time()
        return None

    def process_response(self, request, response):
        """Calculate and log response time"""
        if hasattr(request, 'start_time'):
            duration = time.time() - request.start_time

            # Log response time for monitoring
            print(
                f"Response Time: {request.method} {request.path} - "
                f"{duration:.3f}s - Status: {response.status_code}"
            )

            # Add response time header
            response['X-Response-Time'] = f"{duration:.3f}s"

            # Log slow requests (> 1 second)
            if duration > 1.0:
                print(
                    f"Slow Request: {request.method} {request.path} - "
                    f"{duration:.3f}s - Status: {response.status_code}"
                )

        return response


class DatabaseQueryLoggingMiddleware(MiddlewareMixin):
    """Database query logging middleware for development"""

    def process_response(self, request, response):
        """Log database queries in development"""
        if connection.queries:
            query_count = len(connection.queries)
            query_time = sum(float(q['time']) for q in connection.queries)

            print(
                f"Database queries for {request.path}: "
                f"Count: {query_count}, Time: {query_time:.3f}s"
            )

            # Log slow queries
            slow_queries = [
                q for q in connection.queries if float(q['time']) > 0.1]
            if slow_queries:
                print(f"Slow queries detected: {len(slow_queries)}")
                for query in slow_queries:
                    print(
                        f"Slow query ({query['time']}s): {query['sql']}")

        return response


class RequestLoggingMiddleware(MiddlewareMixin):
    """Middleware to log request details for monitoring"""

    def process_request(self, request):
        """Log incoming request details (sync portion via MiddlewareMixin)"""
        if request.path in ['/health/', '/metrics/', '/admin/']:
            return None

        user_str = "Anonymous"
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            user_str = getattr(user, "username", None) or getattr(user, "email", None) or str(user)

        print(
            f"Request: {request.method} {request.path} - "
            f"IP: {self.get_client_ip(request)} - "
            f"User: {user_str}"
        )
        return None

    def get_client_ip(self, request):
        """Get client IP address"""
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0]
        else:
            ip = request.META.get('REMOTE_ADDR')
        return ip

